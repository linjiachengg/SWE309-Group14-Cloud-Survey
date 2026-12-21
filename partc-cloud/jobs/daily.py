"""Export one MYT day. Retries always use the first stored generation."""
import csv
import hashlib
import io
import json
import os
from collections import Counter
from datetime import datetime, timedelta

from google.api_core.exceptions import PreconditionFailed
from google.cloud import storage

from app import db, survey


def read_version(blob):
    blob.reload()
    version = int(blob.generation)
    data = blob.download_as_bytes(if_generation_match=version)
    if hashlib.sha256(data).hexdigest() != (blob.metadata or {}).get('sha256'):
        raise ValueError('Object digest mismatch')
    return data, version


def publish(bucket, name, data, attrs):
    blob = bucket.blob(name)
    blob.metadata = {**attrs, 'sha256': hashlib.sha256(data).hexdigest()}
    try:
        blob.upload_from_string(data, content_type='text/csv', if_generation_match=0)
    except PreconditionFailed:
        blob = bucket.blob(name)
    return read_version(blob)


def aggregate(raw):
    reader = csv.reader(io.StringIO(raw.decode('utf-8')))
    if next(reader, None) != ['response_id','rating']:
        raise ValueError('Unexpected input schema')
    totals = Counter()
    seen = set()
    ratings = ('Good','OK','Poor')
    for rid, rating in reader:
        if not rid or rid in seen or rating not in ratings:
            raise ValueError('Unexpected response in stored snapshot')
        seen.add(rid)
        totals[rating] += 1
    result = io.StringIO(newline='')
    writer = csv.writer(result, lineterminator='\n')
    writer.writerow(['rating','count','percentage'])
    for label in ratings:
        writer.writerow([label, totals[label], f'{100*totals[label]/max(1,len(seen)):.2f}'])
    return result.getvalue().encode(), len(seen)


def run(pool, raw_bucket, summary_bucket, day, *, demo=False):
    prefix = 'verification/' if demo else ''
    raw_name = f'{prefix}raw/{day}/responses.csv'
    existing = raw_bucket.get_blob(raw_name)
    if existing:
        raw, version = read_version(existing)
    else:
        snap = survey.overview(pool, day)
        data, headers = survey.export_day(pool, day, snap.snapshot)
        raw, version = publish(raw_bucket, raw_name, data, {'snapshot':snap.snapshot})
    summary, n = aggregate(raw)
    name = f'{prefix}summary/{day}/daily_summary.csv'
    saved, generation = publish(summary_bucket, name, summary, {'source_generation':str(version)})
    if saved != summary:
        raise ValueError('Existing summary does not match the raw input')
    print(json.dumps(dict(event='daily_report', day=str(day), rows=n, raw=raw_name, summary=name,
                          source_generation=version, summary_generation=generation)))


if __name__ == '__main__':
    # On-demand verification cannot freeze a partial day under the scheduled key.
    manual = os.getenv('VERIFY_DATE')
    day = survey.parse_day(manual) if manual else datetime.now(survey.MYT).date()-timedelta(days=1)
    client = storage.Client()
    run(db.engine(), client.bucket(os.environ['RAW_BUCKET']), client.bucket(os.environ['SUMMARY_BUCKET']),
        day, demo=bool(manual))

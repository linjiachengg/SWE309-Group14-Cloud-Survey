"""Verify static worked examples against input first, then compare the completed jobs."""
from pathlib import Path
from collections import Counter
import csv
import hashlib
import json
import sys

REF = Path('fixtures/reference')
KEYS = ('Good','OK','Poor')


def table(path):
    with path.open(newline='') as f:
        return list(csv.DictReader(f))


def check_input(name, source):
    trace = table(REF / ('A-trace.csv' if name == 'A' else 'B-tally.csv'))
    assert len(source) == len(trace) == {'A':12,'B':40}[name]
    seen = set()
    counts = Counter()
    for n, (r, original) in enumerate(zip(trace, source, strict=True), 1):
        assert int(r['row']) == n and all(r[k] == v for k,v in original.items()), (name,n)
        code, rating = r['response_id'], r['rating']
        expected = 'invalid_rating' if rating not in KEYS else 'duplicate' if code in seen else 'keep'
        assert r['decision'] == expected, (name,n)
        if expected == 'keep':
            seen.add(code)
            counts[rating] += 1
        if name == 'B':
            assert all(int(r[k]) == counts[k] for k in KEYS), n
        else:
            assert int(r['split']) == (n-1)//4 + 1
            assert r['map_pair'] == (f'({rating}, 1)' if expected == 'keep' else '')
    groups = table(REF / ('A-reduce.csv' if name == 'A' else 'B-groups.csv'))
    assert tuple(r['rating'] for r in groups) == KEYS
    for r in groups:
        label = r['rating']
        kept = [x for x in trace if x['decision']=='keep' and x['rating']==label]
        field, col = ('source_rows','row') if name=='A' else ('retained_ids','response_id')
        assert r[field].split() == [x[col] for x in kept]
        assert int(r['total']) == len(kept) == sum(map(int,r['addition'].split('+')))
        if name=='A':
            assert json.loads(r['grouped_values']) == [1]*len(kept)
    return trace, dict(counts)


def check(out):
    expected = {}
    assert Path('fixtures/B.csv').read_bytes().startswith(Path('fixtures/A.csv').read_bytes())
    for name in 'AB':
        expected[name] = check_input(name, table(Path(f'fixtures/{name}.csv')))
        print(name, 'input and fixed reference agree', expected[name][1])
    if out is None:
        return
    data = out / 'raw/export.csv'
    rows = table(data)
    assert len(set(r['response_id'] for r in rows)) == len(rows) == 3
    expected['local'] = expected['C'] = ([dict(r,decision='keep') for r in rows],dict.fromkeys(KEYS,1))
    checks = []
    for name, (ref, totals) in expected.items():
        paths = sorted((out/'spark'/name).rglob('summary.json'))
        assert len(paths) == (2 if name=='B' else 1)
        for path in paths:
            result = json.loads(path.read_text())
            inp = Path(f'fixtures/{name}.csv') if name in ('A','B') else data
            assert result['input_sha256'] == hashlib.sha256(inp.read_bytes()).hexdigest()
            assert not result['errors'] and result['counts']==totals
            assert result['input_rows']==len(ref) and result['counted_rows']==sum(totals.values())
            assert all(result[k+'_rows']==sum(x['decision']==v for x in ref)
                       for k,v in [('duplicate','duplicate'),('invalid','invalid_rating')])
            for n,(x,y) in enumerate(zip(ref,table(path.with_name('rows.csv')),strict=True),1):
                assert n == int(y['row_number']) and all(x[k]==y[k] for k in ('response_id','rating','decision')), (name,n)
            assert {x['rating']:int(x['count']) for x in table(path.with_name('counts.csv'))}==totals
            if name=='A':
                assert table(path.with_name('map.csv')) == [
                    dict(split=r['split'],response_id=r['response_id'],key=r['rating'],value='1')
                    for r in ref if r['decision']=='keep']
                assert table(path.with_name('shuffle.csv')) == [
                    dict(key=r['rating'],grouped_values=r['grouped_values'],sum=r['total'])
                    for r in table(REF/'A-reduce.csv')]
            checks.append(dict(dataset=name,partitions=len(result['partition_rows']),rows_matched=len(ref),
                reference=totals,spark=result['counts'],delta={k:result['counts'][k]-totals[k] for k in KEYS},
                summary=str(path.relative_to(out))))
    (out/'checks.json').write_text(json.dumps(checks,indent=2)+'\n')
    print('All rows and totals match for A, B (both runs), local and C.')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    check(Path(sys.argv[1]) if len(sys.argv)>1 else None)

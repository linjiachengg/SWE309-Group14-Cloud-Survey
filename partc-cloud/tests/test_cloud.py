"""Local MySQL integration checks. Production uses Cloud SQL and real IAP."""
import csv
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError

from app import db, main
from jobs.daily import aggregate

def client(monkeypatch, role):
    user = 'survey_staff' if role == 'staff' else 'survey_api'
    config = {'DB_USER':user,'DB_SOCKET':Path('.local/socket-path').read_text().strip()+'/db.sock',
              'DB_PASSWORD':json.loads(Path('.local/test-passwords.json').read_text())[user],
              'SERVICE_ROLE':role,'SERVICE_HOSTS':'testserver','IAP_AUDIENCE':'test',
              'STAFF_EMAILS':'staff@example.test'}
    for k,v in config.items():
        monkeypatch.setenv(k,v)
    return TestClient(main.create_app(),base_url='https://testserver')


def test_repeat_submission_and_staff_export(monkeypatch):
    form = {'rating':'Good','submission_key':str(uuid4())}
    route = '/api/v1/responses'
    with client(monkeypatch,'public') as api:
        assert api.get('/admin').status_code==404
        assert api.get('/api/v1/admin/overview').status_code==404
        assert api.post(route,json={**form,'rating':'good'}).status_code==422
        assert api.post(route,json=form,headers={'Origin':'https://wrong.test'}).status_code==403
        with ThreadPoolExecutor(5) as threads:
            replies=list(threads.map(lambda _:api.post(route,json=form),range(5)))
        assert sorted(r.status_code for r in replies)==[200,200,200,200,201]
        rid=replies[0].json()['response_id']
        assert {r.json()['response_id'] for r in replies}=={rid}
        assert api.post(route,json={**form,'rating':'Poor'}).status_code==409

    with client(monkeypatch,'staff') as staff:
        assert staff.post(route,json=form).status_code==404
        assert staff.get('/admin').status_code==401
        staff.headers['x-goog-iap-jwt-assertion']='not-a-valid-assertion'
        identity={'iss':'https://cloud.google.com/iap','sub':'test','email':'staff@example.test'}
        with patch('app.access.id_token.verify_token',side_effect=ValueError):
            assert staff.get('/admin').status_code==401
        with patch('app.access.id_token.verify_token',return_value={**identity,'email':'other@example.test'}):
            assert staff.get('/admin').status_code==403
        with patch('app.access.id_token.verify_token',return_value=identity):
            url='/api/v1/admin/'
            assert staff.get(url+'responses/'+rid).json()['rating']=='Good'
            snap=staff.get(url+'overview').json()
            data=staff.get(url+'export.csv',params={'date':snap['business_date'],'snapshot':snap['snapshot']})
            rows=list(csv.reader(io.StringIO(data.text)))
            assert rows[0]==['response_id','rating'] and [rid,'Good'] in rows[1:]
            assert len(rows)-1==snap['total']
            assert aggregate(data.content)[1]==snap['total']
        pool=db.engine()
        with pytest.raises(DBAPIError),pool.begin() as conn:
            conn.exec_driver_sql("SELECT submission_key FROM responses LIMIT 1")
        pool.dispose()


def test_daily_integrity():
    raw=b'response_id,rating\na,Good\nb,OK\nc,Good\nd,Poor\ne,Good\nf,OK\n'
    assert aggregate(raw)==(b'rating,count,percentage\nGood,3,50.00\nOK,2,33.33\nPoor,1,16.67\n',6)
    for invalid in [b'a,Good\n',b'g,Gd\n']:
        with pytest.raises(ValueError):
            aggregate(raw+invalid)

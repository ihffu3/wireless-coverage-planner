import pytest
from test_analysis_groups import client


def test_summary_http_empty_shape_and_legacy_array_remain(client):
 response=client.get('/api/experiment-summaries');assert response.status_code==200
 assert response.json()['items']==[] and response.json()['nextCursor'] is None
 assert response.json()['snapshotAt'];assert client.get('/api/experiments').json()==[]

@pytest.mark.parametrize('query',['limit=0','limit=101','limit=true','cursor=invalid','projectId=../bad','kind=wrong'])
def test_invalid_summary_queries_are_422(client,query):
 assert client.get('/api/experiment-summaries?'+query).status_code==422


@pytest.mark.parametrize('max_row_id,expected_status',[(2**63-1,200),(2**63,422),(10**100,422)])
def test_summary_cursor_row_snapshot_obeys_sqlite_integer_range(client,max_row_id,expected_status):
 import base64,json
 from fastapi.testclient import TestClient
 payload={'version':1,'snapshotAt':'2026-10-02T00:00:00+00:00','maxRowId':max_row_id,
          'createdAt':'2026-10-02T00:00:00+00:00','id':'boundary','projectId':None,'kind':None}
 raw=json.dumps(payload,ensure_ascii=True,allow_nan=False,sort_keys=True,separators=(',',':')).encode('ascii')
 cursor=base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')
 response=TestClient(client.app,raise_server_exceptions=False).get('/api/experiment-summaries',params={'cursor':cursor})
 assert response.status_code==expected_status

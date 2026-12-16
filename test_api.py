import os
os.environ.setdefault('OMR_API_TOKEN', 'test-token-at-least-24-characters')
from fastapi.testclient import TestClient
from backend_api.app import app, TOKEN, jobs

client = TestClient(app)
headers = {'Authorization': f'Bearer {TOKEN}'}


def test_token_required():
    assert client.get('/health').status_code == 401
    assert client.get('/health', headers=headers).json() == {'status': 'ok'}


def test_origin_preflight():
    response = client.options('/jobs', headers={'Origin': 'http://localhost:5173',
        'Access-Control-Request-Method': 'POST', 'Access-Control-Request-Headers': 'authorization'})
    assert response.status_code == 200
    assert response.headers['access-control-allow-origin'] == 'http://localhost:5173'
    response = client.options('/jobs', headers={'Origin': 'https://untrusted.example',
        'Access-Control-Request-Method': 'POST'})
    assert 'access-control-allow-origin' not in response.headers


def test_reject_invalid_input_and_release_slot():
    response = client.post('/jobs', headers=headers, data={'template': 'Standard_Template', 'dpi': '200'},
                           files={'pdf': ('scan.pdf', b'not a PDF', 'application/pdf')})
    assert response.status_code == 400
    assert not any(j['status'] == 'running' for j in jobs.values())
    response = client.post('/jobs', headers=headers, data={'template': '../outside', 'dpi': '200'},
                           files={'pdf': ('scan.pdf', b'%PDF-', 'application/pdf')})
    assert response.status_code == 400


def test_job_lifecycle(monkeypatch):
    def fake_execute(job_id, template, dpi):
        jobs[job_id].update(status='completed', rows=[{'page': 1, 'responses': {'Roll_no': '0001', 'q1': 'B'}, 'error': None}])
    monkeypatch.setattr('backend_api.app.execute', fake_execute)
    response = client.post('/jobs', headers=headers, data={'template': 'Standard_Template', 'dpi': '200'},
                           files={'pdf': ('scan.pdf', b'%PDF-test', 'application/pdf')})
    assert response.status_code == 202
    job_id = response.json()['id']
    result = client.get(f'/jobs/{job_id}', headers=headers).json()
    assert 'folder' not in result
    assert result['rows'][0]['responses']['Roll_no'] == '0001'
    assert client.get(f'/jobs/{job_id}/pages/1/invalid', headers=headers).status_code == 400
    assert client.delete(f'/jobs/{job_id}', headers=headers).status_code == 200
    assert client.get(f'/jobs/{job_id}', headers=headers).status_code == 404

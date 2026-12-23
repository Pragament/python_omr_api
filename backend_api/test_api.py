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


def preflight(origin):
    return client.options('/jobs', headers={'Origin': origin, 'Access-Control-Request-Method': 'POST',
                                            'Access-Control-Request-Headers': 'authorization'})


def test_default_origins_allow_hosted_web_omr_only_exactly():
    for origin in ['https://omr.technikh.com', 'https://omr.dev.technikh.com', 'https://pragament.github.io']:
        response = preflight(origin)
        assert response.status_code == 200
        assert response.headers['access-control-allow-origin'] == origin
    for origin in ['http://omr.technikh.com', 'https://omr.technikh.com.evil.example', 'https://evil-omr.technikh.com',
                   'https://evil-technikh.com', 'https://other.github.io', 'https://omr.technikh.com:8443']:
        assert 'access-control-allow-origin' not in preflight(origin).headers, origin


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


def test_template_catalog():
    names = client.get('/templates', headers=headers).json()
    assert {'120q', 'pragathi_200q', 'Standard_Template', 'omr_template_data_100'} <= set(names)
    for name in names:
        response = client.get(f'/templates/{name}', headers=headers)
        assert response.status_code == 200
        assert 'fieldBlocks' in response.json()
    assert client.get('/templates/120q').status_code == 401
    assert client.get('/templates/missing', headers=headers).status_code == 404


def test_blank_sheet_requires_authentication_and_a_known_printable_template():
    url = '/templates/pragathi_200q/blank'
    assert client.get(url).status_code == 401
    response = client.get(url, headers=headers)
    assert response.status_code == 200
    assert response.headers['content-type'] == 'image/png'
    assert client.get('/templates/120q/blank', headers=headers).status_code == 404


def test_image_uploads_use_magic_bytes_and_return_blank_warning():
    from io import BytesIO
    from PIL import Image

    for fmt in ('JPEG', 'PNG'):
        # Render the public blank 200q template reference as a single image upload.
        with Image.open('templates/pragathi_200q/reference.png') as reference:
            data = BytesIO()
            reference.convert('L').save(data, format=fmt)
        response = client.post('/jobs', headers=headers, data={'template': 'pragathi_200q'},
                               files={'pdf': ('misleading.pdf', data.getvalue(), 'application/pdf')})
        assert response.status_code == 202
        job_id = response.json()['id']
        try:
            job = client.get(f'/jobs/{job_id}', headers=headers).json()
            assert job['status'] == 'completed'
            row, = job['rows']
            assert row['error'] is None
            assert row['warnings'] == ['More than half of the answers are blank.']
            for kind in ('page', 'marked'):
                assert client.get(f'/jobs/{job_id}/pages/1/{kind}', headers=headers).status_code == 200
        finally:
            client.delete(f'/jobs/{job_id}', headers=headers)

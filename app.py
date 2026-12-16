"""Run from repository root: uvicorn backend_api.app:app --host 127.0.0.1."""
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

ROOT = Path(__file__).resolve().parents[1]
TOKEN = os.environ.get('OMR_API_TOKEN', '')
if len(TOKEN) < 24:
    raise RuntimeError('Set OMR_API_TOKEN to a random string of at least 24 characters')
ORIGINS = os.environ.get('OMR_ALLOWED_ORIGINS', 'http://localhost:5173').split(',')
app = FastAPI(title='Local OMR API')
app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=['GET', 'POST', 'DELETE'],
                   allow_headers=['Authorization', 'Content-Type'])
# Browser local-network permission requests still require user permission in supporting browsers.
@app.middleware('http')
async def private_network(request, call_next):
    response = await call_next(request)
    if request.headers.get('origin') in ORIGINS:
        response.headers['Access-Control-Allow-Private-Network'] = 'true'
    return response


def authorize(authorization: str = Header(default='')):
    if not secrets.compare_digest(authorization, f'Bearer {TOKEN}'):
        raise HTTPException(401, 'Invalid local API token')


jobs = {}
lock = Lock()
work = tempfile.TemporaryDirectory(prefix='omr-api-')


def templates():
    return {p.parent.name: p for p in (ROOT / 'samples').glob('*/template.json')}


@app.get('/health', dependencies=[Depends(authorize)])
def health():
    return {'status': 'ok'}


@app.get('/templates', dependencies=[Depends(authorize)])
def list_templates():
    return list(templates())


def execute(job_id, template, dpi):
    job = jobs[job_id]
    folder = job['folder']
    try:
        with (folder / 'worker.log').open('w') as log:
            result = subprocess.run([sys.executable, '-m', 'backend_api.worker', str(folder / 'input.pdf'),
                                     str(template), str(folder), str(dpi)], cwd=ROOT,
                                    stdout=log, stderr=log, timeout=900,
                                    env={**os.environ, 'MPLBACKEND': 'Agg', 'OMR_HEADLESS': '1',
                                         'MPLCONFIGDIR': str(Path(work.name) / 'matplotlib')})
        if result.returncode:
            raise ValueError('OMR engine failed; inspect local worker.log at ' + str(folder))
        job.update(json.loads((folder / 'result.json').read_text()), status='completed')
    except Exception as error:
        job.update(status='failed', error=str(error))


@app.post('/jobs', dependencies=[Depends(authorize)], status_code=202)
async def create_job(background: BackgroundTasks, pdf: UploadFile = File(...),
                     template: str = Form(...), dpi: int = Form(200)):
    if template not in templates() or not 100 <= dpi <= 300:
        raise HTTPException(400, 'Select an available template and DPI between 100 and 300')
    with lock:
        if any(j['status'] == 'running' for j in jobs.values()):
            raise HTTPException(409, 'A batch is already running')
        job_id = str(uuid4())
        folder = Path(work.name) / job_id
        folder.mkdir()
        jobs[job_id] = {'status': 'running', 'folder': folder}
    try:
        size = 0
        with (folder / 'input.pdf').open('wb') as target:
            while chunk := await pdf.read(1024 * 1024):
                size += len(chunk)
                if size > 50 * 1024 * 1024:
                    raise HTTPException(413, 'PDF exceeds 50 MB')
                target.write(chunk)
        with (folder / 'input.pdf').open('rb') as source:
            if source.read(5) != b'%PDF-':
                raise HTTPException(400, 'Upload a PDF')
    except Exception:
        jobs[job_id]['status'] = 'failed'
        raise
    finally:
        await pdf.close()
    background.add_task(execute, job_id, templates()[template], dpi)
    return {'id': job_id}


def get_job(job_id):
    if job_id not in jobs:
        raise HTTPException(404, 'Job not found; API restart clears temporary jobs')
    return jobs[job_id]


@app.get('/jobs/{job_id}', dependencies=[Depends(authorize)])
def status(job_id: str):
    return {k: v for k, v in get_job(job_id).items() if k != 'folder'}


@app.get('/jobs/{job_id}/pages/{page}/{kind}', dependencies=[Depends(authorize)])
def image(job_id: str, page: int, kind: str):
    if kind not in ('page', 'marked') or not 1 <= page <= 200:
        raise HTTPException(400, 'Invalid image')
    path = get_job(job_id)['folder'] / f'{kind}_{page}.png'
    if not path.is_file():
        raise HTTPException(404, 'Image unavailable')
    return FileResponse(path, media_type='image/png')


@app.delete('/jobs/{job_id}', dependencies=[Depends(authorize)])
def delete_job(job_id: str):
    import shutil
    job = get_job(job_id)
    if job['status'] == 'running':
        raise HTTPException(409, 'Wait for processing to finish')
    shutil.rmtree(job['folder'])
    del jobs[job_id]
    return {'deleted': True}

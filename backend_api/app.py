"""Run from repository root: uvicorn backend_api.app:app --host 127.0.0.1 --port 8000."""
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from backend_api.worker import DEFAULT_DPI, upload_format

ROOT = Path(__file__).resolve().parents[1]
TOKEN = os.environ.get('OMR_API_TOKEN', '')
if len(TOKEN) < 24:
    raise RuntimeError('Set OMR_API_TOKEN to a random string of at least 24 characters')
# Exact browser origins allowed to call this local API: the local web OMR dev server and the hosted live and dev web OMR.
# https://pragament.github.io stays until the old GitHub Pages address is confirmed retired.
DEFAULT_ORIGINS = 'http://localhost:5173,https://omr.technikh.com,https://omr.dev.technikh.com,https://pragament.github.io'
ORIGINS = [o.strip() for o in os.environ.get('OMR_ALLOWED_ORIGINS', DEFAULT_ORIGINS).split(',') if o.strip()]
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
    catalog = {p.parent.name: p for p in (ROOT / 'samples').glob('*/template.json')}
    catalog.update({p.parent.name: p for p in (ROOT / 'templates').glob('*/template.json')})
    return catalog


@app.get('/health', dependencies=[Depends(authorize)])
def health():
    return {'status': 'ok'}


@app.get('/templates', dependencies=[Depends(authorize)])
def list_templates():
    return sorted(templates())


@app.get('/templates/{name}', dependencies=[Depends(authorize)])
def get_template(name: str):
    path = templates().get(name)
    if path is None:
        raise HTTPException(404, 'Template not found')
    return FileResponse(path, media_type='application/json')


@app.get('/templates/{name}/blank', dependencies=[Depends(authorize)])
def get_blank_sheet(name: str):
    template = templates().get(name)
    if template is not None:
        for filename in ('blank.pdf', 'blank.png', 'blank.jpg'):
            path = template.with_name(filename)
            if path.is_file():
                return FileResponse(path)
        # The bundled Pragathi reference was verified as a blank in the API tests.
        if name == 'pragathi_200q' and template.with_name('reference.png').is_file():
            return FileResponse(template.with_name('reference.png'), media_type='image/png')
    raise HTTPException(404, 'No printable blank sheet is embedded for this template')


def execute(job_id, template, dpi):
    job = jobs[job_id]
    folder = job['folder']
    try:
        with (folder / 'worker.log').open('w') as log:
            result = subprocess.run([sys.executable, '-m', 'backend_api.worker', str(folder / 'input'),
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
                     template: str = Form(...), dpi: int = Form(DEFAULT_DPI)):
    template_path = templates().get(template)
    if template_path is None or not 100 <= dpi <= 300:
        raise HTTPException(400, 'Select an available template and DPI between 100 and 300')
    with lock:
        if any(j['status'] == 'running' for j in jobs.values()):
            raise HTTPException(409, 'A batch is already running')
        job_id = str(uuid4())
        folder = Path(work.name) / job_id
        folder.mkdir()
        jobs[job_id] = {'status': 'running', 'folder': folder}
    try:
        header = await pdf.read(8)
        if upload_format(header) is None:
            raise HTTPException(400, 'Upload a PDF, JPEG, or PNG')
        await pdf.seek(0)
        size = 0
        with (folder / 'input').open('wb') as target:
            while chunk := await pdf.read(1024 * 1024):
                size += len(chunk)
                if size > 50 * 1024 * 1024:
                    raise HTTPException(413, 'Upload exceeds 50 MB')
                target.write(chunk)
    except BaseException:
        with lock:
            del jobs[job_id]
        shutil.rmtree(folder)
        raise
    finally:
        await pdf.close()
    background.add_task(execute, job_id, template_path, dpi)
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
    job = get_job(job_id)
    if job['status'] == 'running':
        raise HTTPException(409, 'Wait for processing to finish')
    shutil.rmtree(job['folder'])
    del jobs[job_id]
    return {'deleted': True}

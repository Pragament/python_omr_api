# Local Python API (no UI)

This API uses the existing `src/` OMR engine directly, in an isolated subprocess per PDF. It never imports Tkinter, Firestore, or the desktop application. Keep this folder in the repository alongside `src/` and `samples/`.

## Run

From the repository root:

```bash
python3 -m venv backend_api/.venv
source backend_api/.venv/bin/activate
pip install -r backend_api/requirements.txt
export OMR_API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export OMR_ALLOWED_ORIGINS='http://localhost:5173,https://YOUR-ACCOUNT.github.io'
# Copy the token into the frontend's local settings. It is not a Supabase key.
printf '%s\n' "$OMR_API_TOKEN"
uvicorn backend_api.app:app --host 127.0.0.1 --port 8000
```

Use a stable token in your local shell configuration if you want browser settings to keep working across API restarts. Bind to loopback. Do not expose the service publicly without a deployment-specific authentication/TLS design.

## API

Every endpoint requires `Authorization: Bearer <local-token>`.

- `GET /health`: connection check.
- `GET /templates`: template names found in `samples/*/template.json`.
- `POST /jobs`: multipart `pdf`, `template`, and `dpi` (100–300); returns job ID, HTTP 202.
- `GET /jobs/{id}`: running/completed/failed state; completed rows contain page number, named responses, multiple-mark flag, and any error.
- `GET /jobs/{id}/pages/{page}/page`: original rendered page.
- `GET /jobs/{id}/pages/{page}/marked`: annotated OMR image when available.
- `DELETE /jobs/{id}`: delete a finished batch's temporary files.

One job runs at a time. Limits: 50 MB PDF, 200 pages, 30 megapixels per rendered page, 15-minute worker timeout. Pages with alignment/recognition failures are returned for exclusion; they cannot be uploaded by the frontend. Every PDF page is a student sheet; there is no first-page answer-key fallback. Scoring happens in the Supabase import RPC against the selected quiz.

The browser sends processing settings per request. The API does not store settings in Supabase and has no Supabase credentials. PDF/images/results are temporary local files, cleared on normal shutdown or explicit deletion. Job IDs are held in memory and do not survive restarts. Delete batches after use; an abnormal process termination may leave operating-system temporary files.

## GitHub Pages connection

Set `OMR_ALLOWED_ORIGINS` to the exact Pages origin (scheme and hostname, without repository path). Local API access from an HTTPS page depends on the browser's loopback/local-network policy and permission. Allow local-network access if prompted. If blocked, use a trusted HTTPS endpoint for this local service or run the frontend locally. CORS alone cannot override a browser network restriction.

Worker logs stay on the local machine. Real-sheet accuracy depends on using the matching physical template; test with your scanner and sheets before relying on a batch.

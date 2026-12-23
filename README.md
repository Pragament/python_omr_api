# OMR API

Reads scanned answer sheets for the web OMR (`Pragament/web_omr`). This repository runs on its own: the API is in `backend_api/`, the OMR engine in `src/`, and the sheet layouts in `templates/`. Each upload runs in a separate worker that needs no screen. It has no Supabase or Firestore connection.

## Run

You need Python 3.12 or newer. From a fresh clone, in the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend_api/requirements.txt
read -rsp 'Local API token (at least 24 characters): ' OMR_API_TOKEN
printf '\n'
export OMR_API_TOKEN
uvicorn backend_api.app:app --host 127.0.0.1 --port 8000
```

Use a randomly generated token and enter the same value in the client settings. The local API URL is `http://127.0.0.1:8000`. The API works with one Uvicorn process and keeps job state in memory.

Bind to `127.0.0.1` only: do not expose this service publicly without a deployment-specific security review.

The hosted web OMR is at `https://omr.technikh.com`, and the dev site at `https://omr.dev.technikh.com`. With the default `OMR_ALLOWED_ORIGINS` it can reach this API on the same computer: in its settings, set the scanner URL to `http://127.0.0.1:8000` and the same token, and when Chrome asks to allow access to devices on the local network, choose Allow.

| Environment variable | Purpose |
| --- | --- |
| `OMR_API_TOKEN` | Required bearer token with at least 24 characters. |
| `OMR_ALLOWED_ORIGINS` | Comma-separated exact browser origins. Defaults to `http://localhost:5173,https://omr.technikh.com,https://omr.dev.technikh.com,https://pragament.github.io` (local web OMR dev server, hosted live and dev web OMR, and the old GitHub Pages address until it is retired). Setting it replaces the default, so list every origin you use. |
| `OMR_HEADLESS` | Set to `1` for command-line engine runs without a display. API workers set it automatically. |
| `TMPDIR` | Optional temporary directory for uploads, previews, and results. The API uses the system temporary directory by default. |

## Endpoints

Send `Authorization: Bearer <local-token>` on each request.

| Endpoint | Result |
| --- | --- |
| `GET /health` | Readiness status. |
| `GET /templates` | Names of installed templates. |
| `GET /templates/{name}` | Template JSON; unknown names return 404. |
| `POST /jobs` | Submit multipart fields `pdf` (PDF, JPEG, or PNG), `template`, and optional `dpi`. Returns HTTP 202 with the job ID. |
| `GET /jobs/{id}` | Job status and, on completion, page rows with `responses`, `multiple_marks`, `warnings`, and `error`. |
| `GET /jobs/{id}/pages/{page}/page` | Original grayscale PNG preview for a 1-based page. |
| `GET /jobs/{id}/pages/{page}/marked` | Annotated PNG preview. |
| `DELETE /jobs/{id}` | Remove a finished job and its temporary files. |

The API recognizes file formats by their signatures. Images produce one page. A PDF can contain 1–200 unencrypted pages. The optional PDF DPI ceiling is 100–300 and defaults to 200. PDF pages target a longest side of 2,000 pixels at or below the ceiling. Rendered PDF pages and decoded image uploads have a 30-megapixel limit. Uploads are limited to 50 MiB. One job can run at a time, with a 15-minute worker timeout.

A page with more than half its multiple-choice fields empty has a message in `warnings`. Identifier fields do not count toward that threshold. Each page, including a potential answer key, is recognized independently. Multiple selections are preserved in option order, for example `"AC"`. The API does not score the results. Delete finished jobs to clear their local inputs, previews, and results.

## Templates

The API loads `templates/<name>/template.json`. It also reads an optional `samples/` folder; when names overlap, `templates/` takes precedence. Keep the template's alignment assets beside its JSON.

- `120q` uses the 120-question template and marker.
- `pragathi_200q` uses four printed square markers, with feature-based alignment as a fallback.
- `Standard_Template` and `omr_template_data_100` are the existing desktop layouts.

## Tests

```bash
python -m pip install -r requirements-dev.txt
OMR_HEADLESS=1 python -m pytest
```

- `backend_api/test_sample_sheets.py` fills the blank 200-question form in `templates/pragathi_200q` with known answers: 20 sheets with light pencil marks, turned up to 3 degrees. Every answer must be read correctly, directly and as a PDF through the API.
- `backend_api/test_api.py` and `backend_api/test_worker.py` check the API, its limits and its warnings.
- `src/tests/` checks the engine.

Never commit real student sheets: this repository is public.

## Where this code comes from

The engine, templates and API were copied from `Pragament/python_omr_ui` at `d7310e7`. The desktop app stays there. `pdf_darken.py` is in the root because the engine's `DarkenBubbles` step imports it.

## Paper quiz review

Completed scan rows include `multiple_mark_fields` alongside the existing
page-wide `multiple_marks` flag. It lists the detected fields with overlapping
marks, including a digit field whose answer was reduced to the darkest choice.
The web review can then apply the quiz's multi-answer rule without hiding
identifier conflicts.

Use authenticated `GET /templates/{name}/blank` for a printable blank asset
bundled with the template. Available assets include the blank
`pragathi_200q` reference. For `120q`, use the school's matching blank PDF.

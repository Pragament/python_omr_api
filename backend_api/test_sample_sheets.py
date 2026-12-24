"""Read generated sample sheets with known answers, directly and through the API. No real student sheets."""
import os
from pathlib import Path
from random import Random

import cv2
import pymupdf
import pytest

os.environ.setdefault('OMR_API_TOKEN', 'test-token-at-least-24-characters')
from fastapi.testclient import TestClient

from backend_api.app import TOKEN, app
from backend_api.worker import load_template, read_page
from src.utils.parsing import get_concatenated_response

FOLDER = Path(__file__).resolve().parents[1] / 'templates' / 'pragathi_200q'
SHEETS = 20
MAX_TURN = 3  # degrees, like a sheet fed slightly crooked
PENCIL = 110  # grey level of a light pencil mark, 0 is black


@pytest.fixture(scope='module')
def template():
    return load_template(FOLDER / 'template.json')


def blank_sheet():
    return cv2.imread(str(FOLDER / 'reference.png'), cv2.IMREAD_GRAYSCALE)


def filled_sheets(template, count):
    """The blank 200-question form with one random bubble filled in every field, turned a little."""
    rng = Random(200)
    width, height = template.page_dimensions
    aligned = template.image_instance_ops.apply_preprocessors('blank.png', blank_sheet(), template)
    form = cv2.resize(aligned, (width, height))
    for _ in range(count):
        sheet, answers = form.copy(), {}
        for block in template.field_blocks:
            w, h = block.bubble_dimensions
            for bubbles in block.traverse_bubbles:
                chosen = rng.choice(bubbles)
                cv2.circle(sheet, (chosen.x + w // 2, chosen.y + h // 2), round(min(w, h) * 0.40), PENCIL, -1, cv2.LINE_AA)
                answers[chosen.field_label] = chosen.field_value
        turn = cv2.getRotationMatrix2D((width / 2, height / 2), rng.uniform(-MAX_TURN, MAX_TURN), 1)
        yield cv2.warpAffine(sheet, turn, (width, height), borderValue=255), get_concatenated_response(answers, template)


def test_blank_sheet_has_no_answers(template):
    row, _ = read_page(template, blank_sheet(), 'blank.png')
    assert len(row['responses']) == 203
    assert set(row['responses'].values()) == {''}
    assert row['warnings'] == ['More than half of the answers are blank.']


def test_every_answer_on_the_sample_sheets_is_read(template):
    questions = 0
    for number, (sheet, answers) in enumerate(filled_sheets(template, SHEETS), start=1):
        row, _ = read_page(template, sheet, f'sheet_{number}.png')
        assert row['responses'] == answers, f'sheet {number}'
        assert row['multiple_mark_fields'] == [] and row['warnings'] == []
        questions += sum(name.startswith('q') for name in answers)
    assert questions == SHEETS * 200


def test_a_pdf_of_sample_sheets_through_the_running_api(template):
    sheets = list(filled_sheets(template, 3))
    with pymupdf.open() as pdf:
        for image, _ in sheets:
            page = pdf.new_page(width=595.276, height=595.276 * image.shape[0] / image.shape[1])
            page.insert_image(page.rect, stream=cv2.imencode('.png', image)[1].tobytes())
        data = pdf.tobytes()
    client, headers = TestClient(app), {'Authorization': f'Bearer {TOKEN}'}
    response = client.post('/jobs', headers=headers, data={'template': 'pragathi_200q'},
                           files={'pdf': ('sheets.pdf', data, 'application/pdf')})
    assert response.status_code == 202
    job_id = response.json()['id']
    try:
        job = client.get(f'/jobs/{job_id}', headers=headers).json()
        assert job['status'] == 'completed'
        assert [row['error'] for row in job['rows']] == [None] * 3
        assert [row['responses'] for row in job['rows']] == [answers for _, answers in sheets]
    finally:
        client.delete(f'/jobs/{job_id}', headers=headers)

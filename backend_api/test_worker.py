import pymupdf
import pytest

from backend_api.worker import MAX_PIXELS, read_page, render_pdf_page
from src.utils import interaction


@pytest.mark.parametrize('headless,monitor_mode,expected', [
    ('1', 'raises', (1920, 1080)),
    ('0', 'raises', (1920, 1080)),
    ('0', 'empty', (1920, 1080)),
    ('0', 'available', (1366, 768)),
])
def test_monitor_size(monkeypatch, headless, monitor_mode, expected):
    from types import SimpleNamespace

    def monitors():
        assert headless != '1', 'Headless mode should skip monitor enumeration'
        if monitor_mode == 'raises':
            raise interaction.ScreenInfoError('No monitor')
        if monitor_mode == 'empty':
            return []
        return [SimpleNamespace(width=1366, height=768)]

    monkeypatch.setenv('OMR_HEADLESS', headless)
    monkeypatch.setattr(interaction, 'get_monitors', monitors)
    assert interaction.monitor_size() == expected


@pytest.mark.parametrize('width,height,dpi,long_side', [
    (612, 792, 100, 1100),
    (612, 792, 200, 2000),
    (612, 792, 300, 2000),
    (5000, 6000, 300, 2000),
])
def test_pdf_render_uses_dpi_as_an_upper_bound(width, height, dpi, long_side):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=width, height=height)
        image = render_pdf_page(page, dpi)
    assert image.ndim == 2
    assert abs(max(image.shape) - long_side) <= 1
    assert image.size <= MAX_PIXELS
    assert image.shape[0] <= height * dpi / 72 + 1
    assert image.shape[1] <= width * dpi / 72 + 1


@pytest.mark.parametrize('answers,warns', [
    ({'q1': '-', 'q2': 'AB', 'q3': 'D', 'q4': '-', 'id': ''}, False),
    ({'q1': '-', 'q2': 'AB', 'q3': '-', 'q4': '-', 'id': '1'}, True),
])
def test_blank_warning_excludes_ids_and_counts_multiple_marks_as_answered(answers, warns):
    from types import SimpleNamespace

    ops = SimpleNamespace(
        reset_all_save_img=lambda: None,
        apply_preprocessors=lambda name, image, template: image,
        read_omr_response=lambda template, image, name: (answers, image, True, False),
    )
    def field_block(field_type, empty, labels):
        strips = [[SimpleNamespace(field_type=field_type, field_label=label)] for label in labels]
        return SimpleNamespace(empty_val=empty, traverse_bubbles=strips)

    template = SimpleNamespace(
        image_instance_ops=ops,
        field_blocks=[
            field_block('QTYPE_MCQ4', '-', ['q1', 'q2', 'q3', 'q4']),
            field_block('QTYPE_INT', '', ['id']),
        ],
        custom_labels={},
        non_custom_labels=answers.keys(),
    )
    template.image_instance_ops.multiple_mark_fields = {'r1', 'q1'}
    row, _ = read_page(template, object(), 'page_1.png')
    assert row['multiple_mark_fields'] == ['q1', 'r1']
    assert bool(row['warnings']) == warns
    assert row['responses']['q2'] == 'AB'


def test_square_corner_alignment_calls_feature_fallback_when_markers_missing(monkeypatch):
    from pathlib import Path

    import cv2
    import numpy as np

    from backend_api.worker import load_template
    from src.processors.FeatureBasedAlignment import FeatureBasedAlignment

    path = Path(__file__).resolve().parents[1] / 'templates' / 'pragathi_200q' / 'template.json'
    template = load_template(path)
    processor, = template.pre_processors
    reference = cv2.imread(str(processor.ref_path), cv2.IMREAD_GRAYSCALE)
    assert processor.find_corners(reference).shape == (4, 2)
    blank = np.full_like(reference, 255)
    assert template.image_instance_ops.apply_preprocessors('missing.png', blank, template) is None

    calls = []

    def fallback(self, image, name):
        calls.append((image.shape, name))
        return image

    monkeypatch.setattr(FeatureBasedAlignment, 'apply_filter', fallback)
    template.image_instance_ops.apply_preprocessors('missing.png', blank, template)
    assert calls == [(processor.ref_img.shape, 'missing.png')]

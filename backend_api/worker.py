"""Process one upload in isolation from the desktop UI."""

import json
import sys
from copy import deepcopy
from math import sqrt
from pathlib import Path

DEFAULT_DPI = 200
TARGET_LONG_SIDE = 2000
MAX_PIXELS = 30_000_000


def upload_format(header):
    if header.startswith(b'%PDF-'):
        return 'PDF'
    if header.startswith(b'\xff\xd8\xff'):
        return 'JPEG'
    if header.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'PNG'
    return None


def render_pdf_page(page, dpi):
    import numpy as np
    import pymupdf as fitz

    width, height = page.rect.width, page.rect.height
    if width <= 0 or height <= 0:
        raise ValueError('PDF page dimensions must be positive')
    scale = min(dpi / 72, TARGET_LONG_SIDE / max(width, height),
                sqrt(MAX_PIXELS / (width * height)))
    matrix = fitz.Matrix(scale, scale)
    bounds = (page.rect * matrix).irect
    if not 0 < bounds.width * bounds.height <= MAX_PIXELS:
        raise ValueError('PDF page dimensions are outside the rendering limit')
    pix = page.get_pixmap(matrix=matrix, colorspace=fitz.csGRAY)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)


def load_image(source, image_format):
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(source, formats=[image_format]) as image:
        if image.width * image.height > MAX_PIXELS:
            raise ValueError('Image exceeds the 30 megapixel limit')
        image = ImageOps.exif_transpose(image)
        if 'A' in image.getbands() or 'transparency' in image.info:
            rgba = image.convert('RGBA')
            image = Image.alpha_composite(Image.new('RGBA', rgba.size, 'white'), rgba)
        return np.asarray(image.convert('L'))


def load_template(template_path):
    from src.defaults import CONFIG_DEFAULTS
    from src.template import Template

    config = deepcopy(CONFIG_DEFAULTS)
    config.outputs.show_image_level = 0
    config.outputs.save_image_level = 0
    return Template(template_path, config)


def read_page(template, image, name):
    from src.utils.parsing import get_concatenated_response

    ops = template.image_instance_ops
    ops.reset_all_save_img()
    aligned = ops.apply_preprocessors(name, image, template)
    if aligned is None:
        raise ValueError('Alignment failed. Inspect the scan and selected template.')
    answers, marked, multiple, _ = ops.read_omr_response(template, aligned, name)
    question_fields = [
        (strip[0].field_label, block.empty_val)
        for block in template.field_blocks
        for strip in block.traverse_bubbles
        if strip and strip[0].field_type.startswith('QTYPE_MCQ')
    ]
    blanks = sum(answers[label] == empty for label, empty in question_fields)
    warnings = []
    if 2 * blanks > len(question_fields):
        warnings.append('More than half of the answers are blank.')
    return {
        'responses': get_concatenated_response(answers, template),
        'multiple_marks': bool(multiple),
        'multiple_mark_fields': sorted(ops.multiple_mark_fields),
        'warnings': warnings,
    }, marked


def process(upload: Path, template_path: Path, output: Path, dpi: int):
    import cv2
    import pymupdf as fitz

    template = load_template(template_path)
    rows = []

    def process_page(number, get_image):
        row = {'page': number, 'responses': {}, 'error': None, 'warnings': []}
        original = output / f'page_{number}.png'
        try:
            image = get_image()
            if not cv2.imwrite(str(original), image):
                raise OSError('Could not save page preview')
            result, marked = read_page(template, image, original.name)
            if not cv2.imwrite(str(output / f'marked_{number}.png'), marked):
                raise OSError('Could not save marked page preview')
            row.update(result)
        except Exception as error:
            row['error'] = str(error)
        rows.append(row)

    with upload.open('rb') as source:
        image_format = upload_format(source.read(8))
    if image_format == 'PDF':
        with fitz.open(filename=upload, filetype='pdf') as doc:
            if doc.is_encrypted or not 1 <= len(doc) <= 200:
                raise ValueError('PDF must contain 1–200 unencrypted pages')
            for i, page in enumerate(doc, start=1):
                process_page(i, lambda: render_pdf_page(page, dpi))
    elif image_format in {'JPEG', 'PNG'}:
        process_page(1, lambda: load_image(upload, image_format))
    else:
        raise ValueError('Upload a PDF, JPEG, or PNG')
    (output / 'result.json').write_text(json.dumps({'rows': rows}))


if __name__ == '__main__':
    process(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]))

"""One isolated process per PDF; never imports the desktop UI."""
import json
import sys
from copy import deepcopy
from pathlib import Path


def process(pdf: Path, template_path: Path, output: Path, dpi: int):
    import cv2
    import pymupdf as fitz
    from src.defaults import CONFIG_DEFAULTS
    from src.template import Template
    from src.utils.parsing import get_concatenated_response

    config = deepcopy(CONFIG_DEFAULTS)
    config.outputs.show_image_level = 0
    config.outputs.save_image_level = 0
    template = Template(template_path, config)
    rows = []
    with fitz.open(pdf) as doc:
        if doc.is_encrypted or not 1 <= len(doc) <= 200:
            raise ValueError('PDF must contain 1–200 unencrypted pages')
        for i, page in enumerate(doc):
            row = {'page': i + 1, 'responses': {}, 'error': None}
            try:
                if page.rect.width * page.rect.height * (dpi / 72) ** 2 > 30_000_000:
                    raise ValueError('Page exceeds 30 megapixel rendering limit')
                pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
                original = output / f'page_{i + 1}.png'
                pix.save(original)
                image = cv2.imread(str(original), cv2.IMREAD_GRAYSCALE)
                template.image_instance_ops.reset_all_save_img()
                aligned = template.image_instance_ops.apply_preprocessors(str(original), image, template)
                if aligned is None:
                    raise ValueError('Alignment failed: inspect scan and selected template')
                answers, marked, multiple, _ = template.image_instance_ops.read_omr_response(
                    template, aligned, original.name)
                row['responses'] = get_concatenated_response(answers, template)
                row['multiple_marks'] = bool(multiple)
                cv2.imwrite(str(output / f'marked_{i + 1}.png'), marked)
            except Exception as error:
                row['error'] = str(error)
            rows.append(row)
    (output / 'result.json').write_text(json.dumps({'rows': rows}))


if __name__ == '__main__':
    process(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]))

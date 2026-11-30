"""Small UI adapter; all document composition remains in the existing engine."""
from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import warnings

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from certificate_studio.models import Template
from certificate_studio.core.layout import mm_to_pt
from certificate_studio.core.renderer import render

ROOT = Path(__file__).resolve().parents[2]


def editable_layout(config: dict) -> dict:
    """Give signature roles independent controls without changing old templates."""
    result = deepcopy(config)
    for name, path in result.get('fonts', {}).items():
        pdfmetrics.registerFont(TTFont(name, str(ROOT / 'templates' / path)))
    for field in result['fields']:
        if field['type'] == 'signature' and 'role_style' not in field:
            size = field.get('role_size', 9)
            field['role_style'] = {
                'x_mm': field['x_mm'],
                'y_mm': field['y_mm'] + 7 + (
                    field['font_size'] + size - pdfmetrics.getAscent(field['font'], size)
                ) / mm_to_pt(1),
                'width_mm': field['width_mm'], 'font': field['font'],
                'font_size': size, 'min_font_size': size,
                'align': field.get('align', 'center'),
                'color': field.get('color', '#18394B'),
            }
    return result


def load_layout(payload: bytes, directory: Path = ROOT / 'templates') -> dict:
    config = json.loads(payload.decode('utf-8-sig'))
    Template.from_config(config, directory)
    return config


def save_layout(config: dict) -> bytes:
    Template.from_config(config, ROOT / 'templates')
    return (json.dumps(config, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


@dataclass(frozen=True)
class Preview:
    pdf: bytes
    png: bytes
    notices: tuple[str, ...]


def generate_preview(config: dict, data: dict, background: bytes | None = None) -> Preview:
    """Temporary per-call files; no shared cache containing recipient data."""
    template = Template.from_config(config, ROOT / 'templates')
    with TemporaryDirectory(prefix='certificate-studio-') as folder:
        root = Path(folder)
        art = None
        if background:
            art = root / 'background'
            art.write_bytes(background)
        with warnings.catch_warnings(record=True) as captured:
            warnings.simplefilter('always')
            pdf, png = render(template, data, root / 'certificate.pdf', art)
        return Preview(pdf.read_bytes(), png.read_bytes(), tuple(str(w.message) for w in captured))

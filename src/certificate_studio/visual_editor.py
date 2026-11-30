"""SVG scene and editor events using the PDF engine's point/mm geometry."""
from base64 import b64encode
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite
from pathlib import Path

from reportlab.pdfbase import pdfmetrics

from .core.adaptive import boxes, page_image
from .core.layout import mm_to_pt
from .core.typography import fit_font_size
from .models import Template

PT_MM = 25.4/72
FAMILIES = {'Helvetica': 'Arial, sans-serif', 'Times': '"Times New Roman", serif',
            'Courier': '"Courier New", monospace'}


def element_options(config):
    result = []
    for i, field in enumerate(config['fields']):
        result.append((field['key'], i, False))
        if 'role_style' in field:
            result.append((field['role_key'], i, True))
    return result


def locate(config, key):
    for name, index, role in element_options(config):
        if key == name:
            field = config['fields'][index]
            return field, field['role_style'] if role else field, role
    raise ValueError('Unknown editor element')


def viewport_delta(dx, dy, width, height):
    if any(not isinstance(v, (float, int)) or not isfinite(v) for v in (dx, dy, width, height)) or min(width, height) <= 0:
        raise ValueError('Invalid viewport coordinates')
    return dx*297/width, dy*210/height


def move_element(config, data, key, dx, dy, directory):
    if any(not isinstance(v, (float, int)) or not isfinite(v) for v in (dx, dy)):
        raise ValueError('Invalid editor movement')
    result = deepcopy(config)
    field, _, _ = locate(result, key)
    field['x_mm'] += dx
    field['y_mm'] += dy
    if 'role_style' in field:
        field['role_style']['x_mm'] += dx
        field['role_style']['y_mm'] += dy
    for _, (x, y, w, h), _ in boxes({**result, 'fields': [field]}, data):
        if x < -.0001 or y < -.0001 or x+w > 297.0001 or y+h > 210.0001:
            raise ValueError('Movimento excede os limites da página.')
    Template.from_config(result, directory)
    return result


def scene_revision(config, data, identity):
    return sha256(json.dumps([config, data, identity], sort_keys=True).encode('utf-8')).hexdigest()


def apply_event(config, data, event, expected_revision, directory):
    if not isinstance(event, dict) or event.get('revision') != expected_revision:
        raise ValueError('Evento desatualizado; repita a seleção ou o movimento.')
    key = event.get('selected')
    locate(config, key)
    dx, dy = event.get('dx', 0), event.get('dy', 0)
    return move_element(config, data, key, dx, dy, directory) if dx or dy else deepcopy(config), key


@lru_cache(maxsize=12)
def background_uri(background, mode):
    if background is None:
        return ''
    buf = BytesIO()
    page_image(background, mode).save(buf, format='PNG')
    return 'data:image/png;base64,'+b64encode(buf.getvalue()).decode('ascii')


@lru_cache(maxsize=16)
def font_uri(path, modified):
    return 'data:font/ttf;base64,'+b64encode(Path(path).read_bytes()).decode('ascii')


def text_lines(style, text, key, signature=False, custom_fonts=()):
    font = style['font']
    size = fit_font_size(text, font, style['font_size'], style.get('min_font_size', style['font_size']), mm_to_pt(style['width_mm']))
    base = next((k for k in FAMILIES if font.startswith(k)), 'Helvetica')
    family = f'cs_{sha256(font.encode()).hexdigest()[:12]}' if font in custom_fonts else FAMILIES[base]
    lines = []
    for i, line in enumerate(text.split('\n')):
        width = pdfmetrics.stringWidth(line, font, size)*PT_MM
        start = style['x_mm']+{'left': 0, 'center': (style['width_mm']-width)/2,
                               'right': style['width_mm']-width}[style.get('align', 'center')]
        baseline = (style['y_mm']+5+size*PT_MM if signature else
                    style['y_mm']+pdfmetrics.getAscent(font, size)*PT_MM+i*style.get('leading', size*1.3)*PT_MM)
        positions = []
        for ch in line:
            positions.append(start)
            start += pdfmetrics.stringWidth(ch, font, size)*PT_MM
        lines.append({'key': key, 'text': line, 'x': positions, 'y': baseline, 'size': size*PT_MM,
                      'family': family, 'weight': 'bold' if font not in custom_fonts and 'bold' in font.lower() else 'normal',
                      'style': 'italic' if font not in custom_fonts and any(s in font.lower() for s in ('italic', 'oblique')) else 'normal',
                      'color': style.get('color', '#18394B')})
    return lines


def build_scene(config, data, background, identity, selected, directory):
    measured = {key: box for key, box, _ in boxes(config, data)}
    groups, fonts = [], []
    for name, relative in config.get('fonts', {}).items():
        path = (directory / relative).resolve()
        fonts.append({'family': f'cs_{sha256(name.encode()).hexdigest()[:12]}',
                      'src': font_uri(str(path), path.stat().st_mtime_ns)})
    for field in config['fields']:
        key = field['key']
        group = {'key': key, 'box': measured[key], 'hits': [{'key': key, 'box': measured[key]}],
                 'lines': text_lines(field, data[key], key, field['type'] == 'signature', config.get('fonts', {}))}
        if field['type'] == 'signature':
            group['rule'] = [field['x_mm'], field['y_mm'], field['width_mm']]
            if 'role_style' in field:
                role_key = field['role_key']
                group['hits'].append({'key': role_key, 'box': measured[role_key]})
                group['lines'] += text_lines(field['role_style'], data[role_key], role_key, custom_fonts=config.get('fonts', {}))
                # Include independently positioned roles when clamping the group.
                x, y, w, h = group['box']
                u, v, s, t = measured[role_key]
                group['box'] = [min(x, u), min(y, v), max(x+w, u+s)-min(x, u), max(y+h, v+t)-min(y, v)]
            else:
                raise ValueError('Convert signatures with editable_layout before editing')
        groups.append(group)
    return {'groups': groups, 'fonts': fonts, 'background': background_uri(background, config.get('background_fit', 'contain')),
            'selected': selected, 'revision': scene_revision(config, data, identity), 'safe': config['safe_area_mm']}


@lru_cache(maxsize=1)
def component():
    import streamlit as st
    js = Path(__file__).with_name('visual_editor.js').read_text(encoding='utf-8')
    return st.components.v2.component('certificate_studio.visual_editor',
        html='<div class="certificate-editor"></div>', js=js,
        css='\n.certificate-editor svg{display:block;width:100%;height:auto;touch-action:none;background:#fffefa;border:1px solid #bbb}\n.certificate-editor text{user-select:none;font-kerning:none;font-variant-ligatures:none}\n.certificate-editor [data-group]{cursor:move}\n.certificate-editor .status{font:12px sans-serif}\n')

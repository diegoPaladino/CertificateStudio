"""Deterministic spatial analysis, independent of Streamlit and PDF output.

Texture/edge scoring and spatial search adapted from Lucimar-Portifólio
8284f5d, src/template_editor/editor.js (smartLayout). No project data reused.
"""
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from math import ceil, floor, sqrt

from PIL import Image, ImageDraw, ImageOps, ImageStat
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from .layout import image_rect, mm_to_pt
from .typography import fit_font_size

PT_MM = 25.4 / 72
PAGE = (594, 420)  # two analysis pixels per millimeter


def page_image(background: bytes, mode: str) -> Image.Image:
    with Image.open(BytesIO(background)) as raw:
        if raw.format not in ('PNG', 'JPEG'):
            raise ValueError('Background must be PNG or JPEG')
        art = ImageOps.exif_transpose(raw).convert('RGB')
    x, y, w, h = image_rect(*art.size, *PAGE, mode)
    # Match renderer's centered contain/cover, including its page color.
    page = Image.new('RGB', PAGE, '#FFFEFA')
    art = art.resize((max(1, round(w)), max(1, round(h))), Image.Resampling.LANCZOS)
    page.paste(art, (round(x), round(y)))
    return page


def luminance(rgb):
    channels = [v / 255 for v in rgb]
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels]
    return sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))


@dataclass(frozen=True)
class Cell:
    luminance: float
    saturation: float
    contrast: float
    texture: float
    edges: float
    low: float
    high: float
    occupied: bool


@dataclass(frozen=True)
class Analysis:
    columns: int
    rows: int
    cells: tuple[Cell, ...]

    def indices(self, box):
        x, y, w, h = box
        for row in range(max(0, floor(y / 210 * self.rows)), min(self.rows, ceil((y+h) / 210 * self.rows))):
            for col in range(max(0, floor(x / 297 * self.columns)), min(self.columns, ceil((x+w) / 297 * self.columns))):
                yield row * self.columns + col

    def free(self, box):
        return all(not self.cells[i].occupied for i in self.indices(box))


@lru_cache(maxsize=12)
def analyze(background: bytes, mode='contain', columns=60, rows=42) -> Analysis:
    """Cache by immutable artwork bytes, fit and grid, never recipient data."""
    if not 4 <= columns <= PAGE[0] or not 4 <= rows <= PAGE[1]:
        raise ValueError('Invalid analysis grid')
    page = page_image(background, mode)
    cells = []
    for row in range(rows):
        for col in range(columns):
            tile = page.crop((col*PAGE[0]//columns, row*PAGE[1]//rows,
                              (col+1)*PAGE[0]//columns, (row+1)*PAGE[1]//rows))
            gray = tile.convert('L')
            stats = ImageStat.Stat(gray)
            pixels = list(gray.get_flattened_data())
            differences = []
            for y in range(tile.height):
                for x in range(tile.width):
                    p = pixels[y*tile.width+x]
                    if x+1 < tile.width:
                        differences.append(abs(p-pixels[y*tile.width+x+1]))
                    if y+1 < tile.height:
                        differences.append(abs(p-pixels[(y+1)*tile.width+x]))
            texture = sqrt(stats.var[0]) / 255
            edges = sum(d > 22 for d in differences) / max(1, len(differences))
            contrast = (max(pixels)-min(pixels)) / 255
            sat = ImageStat.Stat(tile.convert('HSV')).mean[1] / 255
            lum = [luminance(p) for p in tile.get_flattened_data()]
            # Saturation alone never excludes a flat colored region.
            occupied = (texture > .095 and (edges > .035 or contrast > .35)) or edges > .16
            cells.append(Cell(sum(lum)/len(lum), sat, contrast, texture, edges,
                              min(lum), max(lum), occupied))
    return Analysis(columns, rows, tuple(cells))


def text_height(style, text):
    size = fit_font_size(text, style['font'], style['font_size'],
                         style.get('min_font_size', style['font_size']), mm_to_pt(style['width_mm']))
    ascent, descent = pdfmetrics.getAscentDescent(style['font'], size)
    return (ascent-descent + (len(text.split('\n'))-1)*style.get('leading', size*1.3))*PT_MM


def boxes(config, data):
    result = []
    for f in config['fields']:
        if f['type'] == 'text':
            result.append((f['key'], (f['x_mm'], f['y_mm'], f['width_mm'], text_height(f, data[f['key']])), f))
        else:
            size = fit_font_size(data[f['key']], f['font'], f['font_size'],
                                 f.get('min_font_size', f['font_size']), mm_to_pt(f['width_mm']))
            bottom = f['y_mm']+5+(size-pdfmetrics.getDescent(f['font'], size))*PT_MM
            if 'role_style' in f:
                role = f['role_style']
                bottom = max(bottom, role['y_mm']+text_height(role, data[f['role_key']]))
                result.append((f['role_key'], (role['x_mm'], role['y_mm'], role['width_mm'], text_height(role, data[f['role_key']])), role))
            else:
                role_size = f.get('role_size', 9)
                fit_font_size(data[f['role_key']], f['font'], role_size, role_size, mm_to_pt(f['width_mm']))
                bottom += 2+(role_size-pdfmetrics.getDescent(f['font'], role_size))*PT_MM
            # Signature envelope includes 12 mm of blank handwriting space.
            result.append((f['key'], (f['x_mm'], f['y_mm']-12, f['width_mm'], bottom-f['y_mm']+12), f))
    return result


def overlaps(a, b):
    x, y, w, h = a
    u, v, s, t = b
    return x < u+s and u < x+w and y < v+t and v < y+h


def diagnostics(config, data, analysis):
    notices = []
    measured = boxes(config, data)
    sx, sy, sw, sh = config['safe_area_mm']
    for key, box, style in measured:
        x, y, w, h = box
        if x < sx or y < sy or x+w > sx+sw+.001 or y+h > sy+sh+.001:
            notices.append(f'{key}: excede as margens seguras.')
        if not analysis.free(box):
            notices.append(f'{key}: possível colisão com decoração.')
        color = style.get('color', '#18394B').lstrip('#')
        ink = luminance(tuple(int(color[i:i+2], 16) for i in (0, 2, 4)))
        for i in analysis.indices(box):
            cell = analysis.cells[i]
            # Worst contrast over the cell luminance range.
            nearest = min(max(ink, cell.low), cell.high)
            ratio = (max(ink, nearest)+.05)/(min(ink, nearest)+.05)
            if ratio < 3:
                notices.append(f'{key}: contraste insuficiente (mínimo 3:1).')
                break
    for i, (key, box, style) in enumerate(measured):
        for other, rect, other_style in measured[i+1:]:
            if style.get('role_key') == other or other_style.get('role_key') == key:
                continue  # role lies inside its own signature envelope
            if overlaps(box, rect):
                notices.append(f'{key} / {other}: sobreposição de blocos.')
    return tuple(dict.fromkeys(notices))


def adapt_layout(config, data, analysis, font_directory):
    """Return an independent proposal, or raise without mutating manual settings.

    Search wide free composition rectangles. Keep font hierarchy and alignment;
    do not silently shrink typography or partially apply an insufficient layout.
    """
    for name, path in config.get('fonts', {}).items():
        pdfmetrics.registerFont(TTFont(name, str(font_directory / path)))
    sx, sy, sw, sh = config['safe_area_mm']
    signatures = [f for f in config['fields'] if f['type'] == 'signature']
    if len(signatures) != 3:
        raise ValueError('A adaptação requer exatamente três assinaturas.')
    if any('\n' in data[f[key]] for f in signatures for key in ('key', 'role_key')):
        raise ValueError('Nomes e cargos das assinaturas devem ter uma única linha.')
    # Wider rectangles first; then grid-aligned positions within existing margins.
    for width in (sw, sw*.9, sw*.8, sw*.7, sw*.6):
        draft = deepcopy(config)
        fs = [f for f in draft['fields'] if f['type'] == 'text']
        ss = [f for f in draft['fields'] if f['type'] == 'signature']
        try:
            heights = []
            for f in fs:
                f['width_mm'] = width
                heights.append(text_height(f, data[f['key']]))
            sig_width = (width-12)/3
            for f in ss:
                f.update(x_mm=0, y_mm=12, width_mm=sig_width)
                role = f.get('role_style')
                if role:
                    role.update(x_mm=0, width_mm=sig_width)
                    role['y_mm'] = 12+7+(f['font_size']+role['font_size']-pdfmetrics.getAscent(role['font'], role['font_size']))*PT_MM
            sig_height = max(b[1][3] for b in boxes({**draft, 'fields': ss}, data) if b[0] in {f['key'] for f in ss})
        except ValueError:
            continue
        gap = 4
        required = sum(heights)+gap*max(0, len(fs)-1)+8+sig_height
        if required > sh:
            continue
        dx, dy = 297/analysis.columns, 210/analysis.rows
        xs = sorted({sx, sx+(sw-width)/2, sx+sw-width} |
                    {sx+i*dx for i in range(ceil((sw-width)/dx))}, key=lambda x: abs(x+width/2-(sx+sw/2)))
        for y in [sy+i*dy for i in range(floor((sh-required)/dy)+1)]:
            for x in xs:
                if x+width > sx+sw+.001 or not analysis.free((x, y, width, required)):
                    continue
                cursor = y
                for f, height in zip(fs, heights):
                    f.update(x_mm=x, y_mm=cursor)
                    cursor += height+gap
                sig_top = y+required-sig_height
                for i, f in enumerate(ss):
                    old_y = f['y_mm']
                    f.update(x_mm=x+i*(sig_width+6), y_mm=sig_top+12)
                    if 'role_style' in f:
                        f['role_style']['x_mm'] = f['x_mm']
                        f['role_style']['y_mm'] += f['y_mm']-old_y
                if not diagnostics(draft, data, analysis):
                    return draft
    raise ValueError('Espaço livre ou contraste insuficiente para os textos e três assinaturas. Ajuste manualmente ou escolha outro background.')


def occupancy_preview(background, mode, analysis, config=None, data=None):
    page = page_image(background, mode).convert('RGBA')
    overlay = Image.new('RGBA', PAGE)
    draw = ImageDraw.Draw(overlay)
    for row in range(analysis.rows):
        for col in range(analysis.columns):
            cell = analysis.cells[row*analysis.columns+col]
            rect = (col*PAGE[0]/analysis.columns, row*PAGE[1]/analysis.rows,
                    (col+1)*PAGE[0]/analysis.columns, (row+1)*PAGE[1]/analysis.rows)
            draw.rectangle(rect, fill=(230, 35, 35, 100) if cell.occupied else (25, 180, 80, 50))
    if config is not None:
        for _, (x, y, w, h), _ in boxes(config, data):
            draw.rectangle((x*2, y*2, (x+w)*2, (y+h)*2), outline=(20, 70, 230, 255), width=2)
    output = BytesIO()
    Image.alpha_composite(page, overlay).convert('RGB').save(output, format='PNG')
    return output.getvalue()

"""Structured, privacy-safe layout checks and deduplicated local events."""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite
from pathlib import Path

from PIL import Image, ImageOps
from reportlab.pdfbase import pdfmetrics

from .core.adaptive import analyze, boxes, luminance, overlaps
from .core.layout import image_rect, mm_to_pt
from .core.typography import fit_font_size

LABELS = {'collision': 'Colisão', 'contrast': 'Contraste', 'resolution': 'Resolução efetiva',
          'safe_area': 'Fora da área segura', 'space': 'Espaço insuficiente', 'invalid': 'Texto ou estilo inválido'}


@dataclass(frozen=True)
class Issue:
    element: str
    code: str
    severity: str
    coordinates: tuple[float, ...]
    value: float | None = None


def thresholds(config):
    settings = config.get('diagnostic_settings', {})
    values = (settings.get('small_contrast', 4.5), settings.get('large_contrast', 3.0))
    if any(not isinstance(v, (int, float)) or not isfinite(v) or not 1 <= v <= 21 for v in values):
        raise ValueError('Contrast references must be between 1 and 21')
    return values


def collect_issues(config, data, background=None, analysis=None):
    small, large = thresholds(config)
    measured, issues = [], []
    sx, sy, sw, sh = config['safe_area_mm']
    for field in config['fields']:
        try:
            keys = [field['key']]+([field['role_key']] if field['type'] == 'signature' else [])
            if any(not isinstance(data.get(key), str) or not data[key].strip() for key in keys):
                raise ValueError('Missing text')
            measured.extend(boxes({**config, 'fields': [field]}, data))
        except (ValueError, KeyError, TypeError) as exc:
            code = 'space' if 'does not fit' in str(exc) else 'invalid'
            issues.append(Issue(field['key'], code, 'error',
                                (field['x_mm'], field['y_mm'], field['width_mm'], 0)))
    if background and analysis is None:
        analysis = analyze(background, config.get('background_fit', 'contain'))
    for key, box, style in measured:
        x, y, w, h = box
        coords = tuple(round(float(v), 3) for v in box)
        if x < sx or y < sy or x+w > sx+sw+.001 or y+h > sy+sh+.001:
            issues.append(Issue(key, 'safe_area', 'error', coords))
        if w > sw or h > sh:
            issues.append(Issue(key, 'space', 'error', coords))
        if analysis is None:
            continue
        if not analysis.free(box):
            issues.append(Issue(key, 'collision', 'error', coords))
        color = style.get('color', '#18394B').lstrip('#')
        ink = luminance(tuple(int(color[i:i+2], 16) for i in (0, 2, 4)))
        size = fit_font_size(data[key], style['font'], style['font_size'],
                             style.get('min_font_size', style['font_size']), mm_to_pt(style['width_mm']))
        bold = 'bold' in style['font'].lower()
        target = large if size >= 18 or (bold and size >= 14) else small
        ratios = []
        for i in analysis.indices(box):
            cell = analysis.cells[i]
            near = min(max(ink, cell.low), cell.high)
            ratios.append((max(ink, near)+.05)/(min(ink, near)+.05))
        if ratios and min(ratios)+.001 < target:
            issues.append(Issue(key, 'contrast', 'warning', coords, round(min(ratios), 2)))
    for i, (key, box, style) in enumerate(measured):
        for other, rect, other_style in measured[i+1:]:
            if style.get('role_key') == other or other_style.get('role_key') == key:
                continue
            if overlaps(box, rect):
                issues.append(Issue(key, 'collision', 'error', tuple(round(v, 3) for v in box)))
                issues.append(Issue(other, 'collision', 'error', tuple(round(v, 3) for v in rect)))
    if background:
        with Image.open(BytesIO(background)) as raw:
            art = ImageOps.exif_transpose(raw)
            _, _, w, h = image_rect(*art.size, *config['page_mm'], config.get('background_fit', 'contain'))
            dpi = min(art.width/(w/25.4), art.height/(h/25.4))
        if dpi < 300:
            issues.append(Issue('background', 'resolution', 'warning', (0, 0, 297, 210), round(dpi)))
    return tuple(dict.fromkeys(issues))


def grouped_issues(issues):
    result = defaultdict(list)
    for issue in issues:
        result[issue.element].append(issue)
    return {key: sorted(entries, key=lambda i: (i.severity != 'error', i.code))
            for key, entries in result.items()}


def summary(issues):
    return dict(Counter(i.code for i in issues))


class DiagnosticLogger:
    def __init__(self, root):
        self.path = Path(root) / 'logs' / 'layout_diagnostics.jsonl'
        self.seen = set()
        if self.path.is_file():
            with self.path.open('rb') as stream:
                stream.seek(max(0, self.path.stat().st_size-65536))
                for line in stream.read().splitlines():
                    try:
                        self.seen.add(json.loads(line)['fingerprint'])
                    except (ValueError, KeyError):
                        pass

    def record(self, identity, issues):
        events = []
        for issue in issues:
            event = {'background': identity, **asdict(issue)}
            fingerprint = sha256(json.dumps(event, sort_keys=True).encode('utf-8')).hexdigest()
            if fingerprint in self.seen:
                continue
            event.update(fingerprint=fingerprint, timestamp=datetime.now(timezone.utc).isoformat())
            events.append(event)
        if events:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open('a', encoding='utf-8') as stream:
                for event in events:
                    stream.write(json.dumps(event, ensure_ascii=False)+'\n')
                    self.seen.add(event['fingerprint'])
        return len(events)


def adaptive_proposal(config, data, background, directory):
    from .core.adaptive import adapt_layout
    result = adapt_layout(config, data, analyze(background, config.get('background_fit', 'contain')), directory)
    issues = collect_issues(result, data, background)
    if any(i.code != 'resolution' for i in issues):
        raise ValueError('A proposta ainda apresenta colisões, contraste ou espaço insuficiente. Ajuste manualmente.')
    return result

"""Reusable photo regions in millimeters; content stays in runtime data."""
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path
from PIL import Image, ImageDraw
from .photos import PhotoStyle, process
from .roster import local_photo, file_hash, normalize

COMPOSITION_VERSION = 'faculty-gallery-v2'

LAYER_KEYS = {'key', 'kind', 'x_mm', 'y_mm', 'width_mm', 'height_mm', 'cell_width_mm',
              'cell_height_mm', 'gap_mm', 'style', 'order'}


def validate_layers(config):
    layers = config.get('photo_layers', [])
    if not isinstance(layers, list):
        raise ValueError('photo_layers must be a list')
    keys = {f['key'] for f in config['fields']}
    for layer in layers:
        if not isinstance(layer, dict) or set(layer)-LAYER_KEYS:
            raise ValueError('Invalid photo layer properties')
        if layer.get('kind') not in {'portrait', 'gallery', 'faculty'}:
            raise ValueError('Invalid photo layer kind')
        key = layer.get('key')
        if not isinstance(key, str) or not key or key in keys:
            raise ValueError('Duplicate or invalid photo layer key')
        keys.add(key)
        values = [layer.get(k) for k in ('x_mm', 'y_mm', 'width_mm', 'height_mm')]
        if any(not isinstance(v, (float, int)) or not math.isfinite(v) for v in values):
            raise ValueError('Invalid photo geometry')
        x, y, w, h = values
        sx, sy, sw, sh = config['safe_area_mm']
        if min(w, h) <= 0 or x < sx or y < sy or x+w > sx+sw or y+h > sy+sh:
            raise ValueError('Photo region outside safe area')
        PhotoStyle(**layer.get('style', {})).validate()
        grid(layer, 1)
    for i, a in enumerate(layers):
        for b in layers[i+1:]:
            if overlaps((a['x_mm'],a['y_mm'],a['width_mm'],a['height_mm']),
                        (b['x_mm'],b['y_mm'],b['width_mm'],b['height_mm'])):
                raise ValueError('Photo regions overlap')


def overlaps(a, b):
    x,y,w,h = a
    u,v,s,t = b
    return x < u+s-.01 and u < x+w-.01 and y < v+t-.01 and v < y+h-.01


def grid(layer, count):
    if count < 1:
        raise ValueError('Photo region has no people')
    w, h = layer['width_mm'], layer['height_mm']
    if layer['kind'] == 'portrait':
        if count != 1:
            raise ValueError('Portrait needs exactly one photograph')
        return [(0, 0, w, h)]
    cw, ch, gap = (layer.get(k, d) for k, d in [('cell_width_mm', 18), ('cell_height_mm', 23), ('gap_mm', 2)])
    if any(not isinstance(v, (int,float)) or not math.isfinite(v) for v in (cw,ch,gap)) or min(cw,ch) < 12 or gap < 0:
        raise ValueError('Gallery cells must be at least 12 mm, with nonnegative gaps')
    columns = int((w+gap)//(cw+gap))
    if columns < 1:
        raise ValueError('Photo region too narrow')
    rows = math.ceil(count/columns)
    if rows*ch+(rows-1)*gap > h+.001:
        raise ValueError('Too many photographs for a legible gallery; enlarge the region')
    result = []
    for row in range(rows):
        n = min(columns, count-row*columns)
        start = (w-(n*cw+(n-1)*gap))/2
        result.extend((start+col*(cw+gap), row*(ch+gap), cw, ch) for col in range(n))
    return result


def premium(config):
    result = deepcopy(config)
    result['composition'] = 'ornamental-premium'
    result['photo_layers'] = [
        dict(key='portrait', kind='portrait', x_mm=20, y_mm=20, width_mm=43, height_mm=53, order=0),
        dict(key='faculty', kind='faculty', x_mm=234, y_mm=20, width_mm=43, height_mm=53,
             cell_width_mm=19, cell_height_mm=24, gap_mm=2, order=1),
        dict(key='gallery', kind='gallery', x_mm=20, y_mm=121, width_mm=257, height_mm=48,
             cell_width_mm=18, cell_height_mm=22, gap_mm=2, order=2),
    ]
    positions = {'institution': (68,24,161), 'title': (68,39,161), 'subtitle': (68,56,161),
                 'introduction': (68,72,161), 'recipient': (26,88,245),
                 'recognition': (26,106,245), 'place_date': (26,171,245)}
    for field in result['fields']:
        if field['key'] in positions:
            field['x_mm'], field['y_mm'], field['width_mm'] = positions[field['key']]
        if field['type'] == 'signature':
            delta = 184-field['y_mm']
            field['y_mm'] = 184
            if 'role_style' in field:
                field['role_style']['y_mm'] += delta
    return result


def layer_asset(root, layer, people, cache, adjustments=None, allow_missing=False):
    positions = grid(layer, len(people))
    paths = []
    for person in people:
        if allow_missing and not person.photo:
            paths.append(None)
            continue
        source = local_photo(root, person.photo)
        parameters = {**layer.get('style', {}), **(adjustments or {}).get(person.id, {})}
        paths.append(process(source, cache, PhotoStyle(**parameters)))
    key = sha256(json.dumps({'assets': [file_hash(p) if p else None for p in paths], 'positions': positions,
                              'size': [layer['width_mm'], layer['height_mm']], 'version': 1}, sort_keys=True).encode()).hexdigest()
    target = Path(cache) / f'group-{key}.png'
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        try:
            with Image.open(target) as image:
                image.verify()
            return target
        except OSError:
            pass
    # 10 pixels/mm, with fixed gallery positions shared by every recipient.
    image = Image.new('RGBA', (round(layer['width_mm']*10), round(layer['height_mm']*10)))
    for path, (x,y,w,h) in zip(paths, positions):
        if path is None:
            ImageDraw.Draw(image).rounded_rectangle((round(x*10),round(y*10),round((x+w)*10)-1,round((y+h)*10)-1),
                                                     radius=12,fill='#E2E8F0',outline='#64748B',width=2)
            continue
        with Image.open(path) as photo:
            photo.thumbnail((round(w*10),round(h*10)), Image.Resampling.LANCZOS)
            image.alpha_composite(photo, (round(x*10+(w*10-photo.width)/2), round(y*10+(h*10-photo.height)/2)))
    image.save(target)
    return target


def photo_data(root, roster, student, config, adjustments=None):
    roster.validate()
    result = {}
    support = sorted((p for p in roster.people if p.role == 'support'),
                     key=lambda person: normalize(person.name))
    for layer in config.get('photo_layers', []):
        people = {'portrait': [student], 'gallery': [*roster.students, *support],
                  'faculty': [p for p in roster.people if p.role == 'lead']}[layer['kind']]
        result[layer['key']] = str(layer_asset(root, layer, people, Path(root)/'private/cache', adjustments))
    return result


def preview_photo_data(root, roster, student, config, adjustments=None):
    """Keep missing slots and all classmates; strict photo_data remains for export."""
    support = sorted((p for p in roster.people if p.role == 'support'),key=lambda p:normalize(p.name))
    result = {}
    for layer in config.get('photo_layers', []):
        people = {'portrait':[student] if student else [],
                  'faculty':[p for p in roster.people if p.role == 'lead'],
                  'gallery':[*roster.students,*support]}[layer['kind']]
        if people:
            grid(layer,len(people))
        if people and any(p.photo for p in people):
            result[layer['key']] = str(layer_asset(root,layer,people,Path(root)/'private/cache',adjustments,allow_missing=True))
    return result

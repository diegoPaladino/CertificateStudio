"""Reusable photo regions in millimeters; content stays in runtime data."""
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path
from PIL import Image, ImageDraw
from .photos import PhotoStyle, process
from .roster import local_photo, file_hash, normalize

COMPOSITION_VERSION = 'faculty-gallery-v3'

LAYER_KEYS = {'key', 'kind', 'x_mm', 'y_mm', 'width_mm', 'height_mm', 'cell_width_mm',
              'cell_height_mm', 'gap_mm', 'style', 'order', 'columns', 'adaptive',
              'max_per_row', 'captions', 'caption_height_mm', 'caption_font_size', 'min_caption_width_mm'}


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
        if any(k in layer and not isinstance(layer[k],bool) for k in ('adaptive','captions')):
            raise ValueError('Adaptive and captions flags must be boolean')
        if layer.get('captions') and not layer.get('adaptive'):
            raise ValueError('Captions require adaptive distribution')
        if layer.get('captions'):
            from .photo_layout import caption_min_width
            caption_min_width([],layer.get('caption_font_size',7),layer.get('caption_height_mm',0))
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
    if layer['kind'] in {'portrait','faculty'}:
        if count != 1:
            raise ValueError('Portrait needs exactly one photograph')
        return [(0, 0, w, h)]
    if layer.get('adaptive'):
        from .photo_layout import distribute
        return distribute(layer,count)
    cw, ch, gap = (layer.get(k, d) for k, d in [('cell_width_mm', 18), ('cell_height_mm', 23), ('gap_mm', 2)])
    if any(not isinstance(v, (int,float)) or not math.isfinite(v) for v in (cw,ch,gap)) or min(cw,ch) < 12 or gap < 0:
        raise ValueError('Gallery cells must be at least 12 mm, with nonnegative gaps')
    columns = layer.get('columns', int((w+gap+.00001)//(cw+gap)))
    if not isinstance(columns,int) or isinstance(columns,bool) or columns < 1 or columns*cw+(columns-1)*gap > w+.001:
        raise ValueError('Invalid gallery columns or horizontal overflow')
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


def adaptive_proposal(config, count, max_per_row=0, captions=False, caption_height_mm=6, caption_font_size=7, people=None):
    result = deepcopy(config)
    layer = next((p for p in result.get('photo_layers',[]) if p['kind']=='gallery'),None)
    if layer is None:
        raise ValueError('Select Ornamental Premium first')
    layer.update(adaptive=True,max_per_row=max_per_row,captions=captions,
                 caption_height_mm=caption_height_mm,caption_font_size=caption_font_size)
    if captions:
        from .photo_layout import caption_min_width
        layer['min_caption_width_mm'] = caption_min_width(people or [],caption_font_size,caption_height_mm)
    grid(layer,count)
    return result


def premium(config, count=24):
    """Create a new composition; legacy Python calls retain 24-cell capacity.

    UI callers pass the actual class count (or 27 before a roster is loaded).
    Existing configurations must use the explicit gallery_proposal operation.
    """
    result = deepcopy(config)
    result['composition'] = 'ornamental-premium'
    result['photo_layers'] = [
        dict(key='portrait', kind='portrait', x_mm=20, y_mm=20, width_mm=43, height_mm=53, order=0),
        dict(key='faculty', kind='faculty', x_mm=234, y_mm=20, width_mm=43, height_mm=53, order=1),
        dict(key='gallery', kind='gallery', x_mm=20, y_mm=113, width_mm=257, height_mm=56,
             cell_width_mm=18, cell_height_mm=22, gap_mm=2, order=2),
    ]
    positions = {'institution': (68,24,161), 'title': (68,39,161), 'subtitle': (68,56,161),
                 'introduction': (68,69,161), 'recipient': (26,83,245),
                 'recognition': (26,99,245), 'place_date': (26,171,245)}
    for field in result['fields']:
        if field['key'] in positions:
            field['x_mm'], field['y_mm'], field['width_mm'] = positions[field['key']]
        if field['type'] == 'signature':
            delta = 184-field['y_mm']
            field['y_mm'] = 184
            if 'role_style' in field:
                field['role_style']['y_mm'] += delta
    return gallery_proposal(result, max(1,count))


def gallery_proposal(config, count):
    """Explicit proposal within the existing region, never move custom text/artwork."""
    if not isinstance(count,int) or isinstance(count,bool) or count < 1:
        raise ValueError('Gallery count must be positive')
    result = deepcopy(config)
    layer = next((p for p in result.get('photo_layers', []) if p['kind']=='gallery'),None)
    if layer is None:
        raise ValueError('Select Ornamental Premium first')
    layer['adaptive'] = False
    layer['captions'] = False
    w,h,gap = layer['width_mm'],layer['height_mm'],layer.get('gap_mm',2)
    aspect = layer.get('cell_width_mm',18)/layer.get('cell_height_mm',22)
    if not math.isfinite(aspect) or aspect<=0 or gap<0:
        raise ValueError('Invalid gallery proportions')
    maximum = int((w+gap)//(12+gap))
    if maximum < 1:
        raise ValueError('Gallery is too narrow for a 12 mm cell')
    preferred = min(12 if count <= 24 else 9,count,maximum)
    for columns in [preferred,*range(preferred+1,maximum+1)]:
        rows = math.ceil(count/columns)
        height = min(22, (h-(rows-1)*gap)/rows, (w-(columns-1)*gap)/columns/aspect)
        width = height*aspect
        if min(width,height) < 12-.00001:
            continue
        layer.update(columns=columns,cell_width_mm=width,cell_height_mm=height)
        grid(layer,count)
        return result
    raise ValueError('Gallery cannot fit this class at the 12 mm minimum; enlarge the region explicitly')


def layer_asset(root, layer, people, cache, adjustments=None, allow_missing=False):
    positions = grid(layer, len(people))
    paths = []
    for person,(_,_,cell_w,cell_h) in zip(people,positions):
        if allow_missing and not person.photo:
            paths.append(None)
            continue
        settings = (adjustments or {}).get(person.id, {})
        scoped = settings.get('miniature' if layer['kind']=='gallery' else 'portrait',{})
        parameters = {**layer.get('style', {}), **{k:v for k,v in settings.items() if k not in {'portrait','miniature'}}, **scoped}
        try:
            source = local_photo(root, person.photo)
            paths.append(process(source, cache, PhotoStyle(**{**parameters,'target_mm':(cell_w,cell_h)})))
        except (OSError, ValueError, TypeError):
            if not allow_missing:
                raise
            paths.append(None)
    key = sha256(json.dumps({'assets': [file_hash(p) if p else None for p in paths], 'positions': positions,
                              'size': [layer['width_mm'], layer['height_mm']], 'version': 3, 'pixels_per_mm':12}, sort_keys=True).encode()).hexdigest()
    target = Path(cache) / f'group-{key}.png'
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        try:
            with Image.open(target) as image:
                image.verify()
            return target
        except OSError:
            pass
    # Print-resolution composition; low-resolution originals are never enlarged in the derived cache.
    # Slot compositing alone interpolates to this common raster to retain identical physical dimensions.
    ppm = 12  # 304.8 DPI; exact aspect ratio for integer-mm regions, above the 300 DPI target.
    image = Image.new('RGBA', (round(layer['width_mm']*ppm), round(layer['height_mm']*ppm)))
    for path, (x,y,w,h) in zip(paths, positions):
        if path is None:
            ImageDraw.Draw(image).rounded_rectangle((round(x*ppm),round(y*ppm),round((x+w)*ppm)-1,round((y+h)*ppm)-1),
                                                     radius=12,fill='#E2E8F0',outline='#64748B',width=2)
            continue
        with Image.open(path) as photo:
            from PIL import ImageOps
            fitted = ImageOps.contain(photo,(max(1,round(w*ppm)),max(1,round(h*ppm))),Image.Resampling.LANCZOS)
            image.alpha_composite(fitted, (round(x*ppm+(w*ppm-fitted.width)/2), round(y*ppm+(h*ppm-fitted.height)/2)))
    image.save(target,compress_level=6)
    return target


def photo_data(root, roster, student, config, adjustments=None):
    roster.validate()
    result = {}
    support = sorted((p for p in roster.people if p.role == 'support'),
                     key=lambda person: normalize(person.name))
    for layer in config.get('photo_layers', []):
        people = {'portrait': [student], 'gallery': [*roster.students, *support],
                  'faculty': [p for p in roster.people if p.role == 'lead']}[layer['kind']]
        from .photo_layout import captions
        captions(layer,people)
        result[layer['key']] = str(layer_asset(root, layer, people, Path(root)/'private/cache', adjustments))
    return result


def photo_caption_data(roster, config, errors=None):
    from .photo_layout import captions
    support = sorted((p for p in roster.people if p.role=='support'),key=lambda p:normalize(p.name))
    result = {}
    for layer in config.get('photo_layers',[]):
        if not layer.get('captions'):
            continue
        try:
            result[layer['key']] = captions(layer,[*roster.students,*support])
        except ValueError:
            if errors is None:
                raise
            errors.append(layer['key'])
    return result


def preview_photo_data(root, roster, student, config, adjustments=None, errors=None, cache=None):
    """Keep missing slots and all classmates; strict photo_data remains for export."""
    support = sorted((p for p in roster.people if p.role == 'support'),key=lambda p:normalize(p.name))
    result = {}
    for layer in config.get('photo_layers', []):
        people = {'portrait':[student] if student else [],
                  'faculty':[p for p in roster.people if p.role == 'lead'],
                  'gallery':[*roster.students,*support]}[layer['kind']]
        try:
            signature = json.dumps([layer, [(p.id,p.name,p.photo,
                ((local_photo(root,p.photo).stat().st_mtime_ns, local_photo(root,p.photo).stat().st_size)
                 if p.photo and (Path(root)/p.photo).is_file() else None),
                (adjustments or {}).get(p.id, {})) for p in people]], sort_keys=True)
            previous = cache.get(layer['key']) if cache is not None else None
            if previous and previous[0] == signature and Path(previous[1]).is_file():
                result[layer['key']] = previous[1]
                continue
            if people:
                grid(layer,len(people))
            if people and any(p.photo for p in people):
                result[layer['key']] = str(layer_asset(root,layer,people,Path(root)/'private/cache',adjustments,allow_missing=True))
                if cache is not None:
                    cache[layer['key']] = (signature, result[layer['key']])
        except (ValueError, OSError, TypeError):
            if errors is not None:
                errors.append(layer['key'])
    return result

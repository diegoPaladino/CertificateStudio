"""Local decorative assets and shared painter order, independent of the UI."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import math
from pathlib import Path
from uuid import uuid4
from PIL import Image

DECORATIVE_KEYS = {'key', 'asset', 'x_mm', 'y_mm', 'width_mm', 'height_mm',
                   'rotation', 'opacity', 'locked'}


def import_asset(root, content):
    with Image.open(BytesIO(content)) as image:
        if image.format != 'PNG' or 'A' not in image.getbands():
            raise ValueError('Use PNG with an alpha channel')
        image.verify()
    identity = sha256(content).hexdigest()
    folder = Path(root) / 'assets/decorative'
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (identity + '.png')
    if not target.exists():
        target.write_bytes(content)
    return identity


def asset_path(root, identity):
    import re
    if not isinstance(identity, str) or not re.fullmatch('[0-9a-f]{64}', identity):
        raise ValueError('Invalid decorative asset identifier')
    folder = (Path(root) / 'assets/decorative').resolve()
    path = folder / (identity + '.png')
    if path.resolve().parent != folder or path.is_symlink():
        raise ValueError('Unsafe decorative asset path')
    if sha256(path.read_bytes()).hexdigest() != identity:
        raise ValueError('Decorative asset hash mismatch')
    return path


def decorative_image(root, item):
    with Image.open(asset_path(root, item['asset'])) as raw:
        image = raw.convert('RGBA')
    image.putalpha(image.getchannel('A').point(lambda a: round(a * item.get('opacity', 1))))
    return image.rotate(item.get('rotation', 0), resample=Image.Resampling.BICUBIC, expand=True)


def add_asset(config, root, identity):
    with Image.open(asset_path(root, identity)) as image:
        width, height = image.size
    scale = 30 / max(width, height)
    item = dict(key='decoration_' + uuid4().hex, asset=identity,
                x_mm=config['safe_area_mm'][0], y_mm=config['safe_area_mm'][1],
                width_mm=width*scale, height_mm=height*scale, rotation=0, opacity=1, locked=False)
    config.setdefault('decorative_layers', []).append(item)
    config['layer_order'] = [*layer_keys(config)[:-1], item['key']]
    return item['key']


def layer_keys(config):
    defaults = [p['key'] for p in sorted(config.get('photo_layers', []), key=lambda p:p.get('order', 0))]
    defaults += [f['key'] for f in config['fields']]
    defaults += [d['key'] for d in config.get('decorative_layers', [])]
    requested = config.get('layer_order', [])
    return [k for k in requested if k in defaults] + [k for k in defaults if k not in requested]


def reorder(config, key, action):
    order = layer_keys(config)
    index = order.index(key)
    order.remove(key)
    target = {'front':len(order), 'back':0, 'forward':min(index+1,len(order)), 'backward':max(0,index-1)}[action]
    order.insert(target, key)
    config['layer_order'] = order


def delete_asset(config, key):
    item = next((d for d in config.get('decorative_layers', []) if d['key'] == key), None)
    if item is None:
        raise ValueError('Only decorative objects can be deleted')
    if item.get('locked'):
        raise ValueError('Unlock the object first')
    config['decorative_layers'].remove(item)
    config['layer_order'] = [k for k in layer_keys(config) if k != key]


def duplicate_asset(config, key):
    item = deepcopy(next(d for d in config.get('decorative_layers', []) if d['key'] == key))
    item.update(key='decoration_'+uuid4().hex, locked=False)
    config.setdefault('decorative_layers', []).append(item)
    reorder(config, item['key'], 'front')
    return item['key']


def validate_composition(config):
    keys = [f['key'] for f in config['fields']] + [p['key'] for p in config.get('photo_layers', [])]
    sx,sy,sw,sh = config['safe_area_mm']
    for item in config.get('decorative_layers', []):
        if set(item) - DECORATIVE_KEYS:
            raise ValueError('Invalid decorative properties')
        key = item.get('key')
        if not isinstance(key,str) or not key or key in keys:
            raise ValueError('Invalid decorative key')
        keys.append(key)
        import re
        if not re.fullmatch('[0-9a-f]{64}', item.get('asset', '')):
            raise ValueError('Invalid decorative asset')
        values = [item.get(k) for k in ('x_mm','y_mm','width_mm','height_mm')]
        values += [item.get('opacity',1), item.get('rotation',0)]
        if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in values):
            raise ValueError('Invalid decorative geometry')
        x,y,w,h,opacity,rotation = values
        if min(w,h)<=0 or x<sx or y<sy or x+w>sx+sw or y+h>sy+sh or not 0<=opacity<=1:
            raise ValueError('Decorative object outside safe area or invalid opacity')
    order = config.get('layer_order', [])
    if not isinstance(order,list) or len(set(order)) != len(order) or any(k not in keys for k in order):
        raise ValueError('Invalid layer order')

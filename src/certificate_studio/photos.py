"""Deterministic Pillow processing. No networks, model downloads or face synthesis."""
from dataclasses import dataclass, asdict
from hashlib import sha256
from pathlib import Path
import json
import math
import PIL
from PIL import Image, ImageOps, ImageDraw, ImageFilter
from .roster import file_hash

ALGORITHM = 'photo-v1'


@dataclass(frozen=True)
class PhotoStyle:
    width: int = 360
    height: int = 420
    scale: float = 1.0
    position_x: float = .5
    position_y: float = .5
    radius: int = 24
    contours: tuple = ((3, '#FFFFFF'), (5, '#99702E'))
    shadow: int = 5
    remove_background: bool = False

    def validate(self):
        if not (16 <= self.width <= 2400 and 16 <= self.height <= 2400):
            raise ValueError('Photo dimensions out of range')
        if not all(math.isfinite(v) for v in (self.scale, self.position_x, self.position_y)):
            raise ValueError('Invalid crop parameters')
        if not 1 <= self.scale <= 5 or not all(0 <= v <= 1 for v in (self.position_x, self.position_y)):
            raise ValueError('Invalid crop parameters')
        if not 0 <= self.radius <= min(self.width, self.height)//2 or not 0 <= self.shadow <= 30:
            raise ValueError('Invalid frame')
        if len(self.contours) > 8 or any(not 1 <= width <= 30 for width, _ in self.contours):
            raise ValueError('Invalid contours')
        if self.remove_background:
            raise ValueError('Background removal unavailable: use a prepared transparent PNG')


def process(source, cache, style=PhotoStyle()):
    style.validate()
    metadata = {'algorithm': ALGORITHM, 'pillow': PIL.__version__, 'model': None,
                'source_sha256': file_hash(source), 'parameters': asdict(style)}
    key = sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest()
    cache = Path(cache)
    target = cache / f'{key}.png'
    manifest = cache / f'{key}.json'
    if target.exists() and manifest.exists():
        try:
            saved = json.loads(manifest.read_text(encoding='utf-8'))
            if saved.get('output_sha256') == file_hash(target):
                return target
        except (OSError, ValueError):
            pass
    cache.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as raw:
        photo = ImageOps.exif_transpose(raw).convert('RGBA')
    w, h = style.width, style.height
    crop_w = min(photo.width, photo.height*w/h) / style.scale
    crop_h = crop_w*h/w
    left = (photo.width-crop_w)*style.position_x
    top = (photo.height-crop_h)*style.position_y
    photo = photo.crop((left, top, left+crop_w, top+crop_h)).resize((w, h), Image.Resampling.LANCZOS)
    mask = Image.new('L', (w, h))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w-1, h-1), radius=style.radius, fill=255)
    from PIL import ImageChops
    photo.putalpha(ImageChops.multiply(photo.getchannel('A'), mask))
    padding = sum(width for width, _ in style.contours) + style.shadow*4
    size = (w+padding*2, h+padding*2)
    alpha = Image.new('L', size)
    alpha.paste(photo.getchannel('A'), (padding, padding))
    result = Image.new('RGBA', size)
    if style.shadow:
        shadow = Image.new('L', size)
        shadow.paste(alpha, (0, style.shadow))
        shadow = shadow.filter(ImageFilter.GaussianBlur(style.shadow)).point(lambda p: p//2)
        result.putalpha(shadow)
    accumulated = 0
    layers = []
    for width, color in style.contours:
        accumulated += width
        layers.append((accumulated, color))
    for width, color in reversed(layers):
        layer = Image.new('RGBA', size, color)
        layer.putalpha(alpha.filter(ImageFilter.MaxFilter(2*width+1)))
        result.alpha_composite(layer)
    result.alpha_composite(photo, (padding, padding))
    temporary = target.with_suffix('.tmp')
    result.save(temporary, format='PNG')
    temporary.replace(target)
    metadata['output_sha256'] = file_hash(target)
    manifest.write_text(json.dumps(metadata, sort_keys=True, indent=2), encoding='utf-8')
    return target

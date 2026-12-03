"""Deterministic Pillow processing. No networks, model downloads or face synthesis."""
from dataclasses import dataclass, asdict, replace, field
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
    preserve_alpha: bool = False
    target_mm: tuple | None = field(default=None,compare=False)
    print_dpi: int = 300
    png_compression: int = 6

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


def process(source, cache, style=PhotoStyle(), *, target_mm=None, dpi=None, compression=None):
    style.validate()
    target_mm = target_mm if target_mm is not None else style.target_mm
    dpi = dpi if dpi is not None else style.print_dpi
    compression = compression if compression is not None else style.png_compression
    if not isinstance(dpi,(int,float)) or not math.isfinite(dpi) or not 72<=dpi<=600:
        raise ValueError('Print DPI must be between 72 and 600')
    if not isinstance(compression,int) or isinstance(compression,bool) or not 0<=compression<=9:
        raise ValueError('PNG compression must be between 0 and 9')
    if target_mm is not None and (len(target_mm)!=2 or any(not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0 for v in target_mm)):
        raise ValueError('Target dimensions must be positive millimeters')
    metadata = {'algorithm': ALGORITHM, 'processing': 'native-print-v3', 'pillow': PIL.__version__, 'model': None,
                'source_sha256': file_hash(source), 'parameters': asdict(style),
                'target_mm':target_mm, 'dpi':dpi, 'compression':compression}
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
        original = raw.size
        oriented = original[::-1] if raw.getexif().get(274) in (5,6,7,8) else original
        padding = sum(width for width,_ in style.contours)+style.shadow*4
        requested = min(target_mm[0]*dpi/25.4/(style.width+padding*2),
                        target_mm[1]*dpi/25.4/(style.height+padding*2)) if target_mm else 1
        def native_factor(size):
            return (max(size[0]/style.width,size[1]/style.height) if style.preserve_alpha else
                    min(size[0]/style.width,size[1]/style.height)/style.scale)
        factor = min(requested,native_factor(oriented),2400/max(style.width,style.height))
        # JPEG decoder reduction avoids materializing a full-resolution source for a thumbnail.
        raw.draft('RGB',(max(1,math.ceil(style.width*factor*style.scale*2)),
                         max(1,math.ceil(style.height*factor*style.scale*2))))
        ImageOps.exif_transpose(raw,in_place=True)
        decoded_size = raw.size
        factor = min(factor,native_factor(raw.size))
        scaled_padding = round(padding*factor)
        style = replace(style,width=max(1,int(style.width*factor)),height=max(1,int(style.height*factor)),
            radius=max(0,round(style.radius*factor)),shadow=max(0,round(style.shadow*factor)),
            contours=tuple((max(1,round(width*factor)),color) for width,color in style.contours))
        w, h = style.width, style.height
        if style.preserve_alpha:
            fitted = ImageOps.contain(raw,(w,h),Image.Resampling.LANCZOS).convert('RGBA')
            photo = Image.new('RGBA',(w,h))
            photo.alpha_composite(fitted,(round((w-fitted.width)*style.position_x),round((h-fitted.height)*style.position_y)))
        else:
            crop_w = min(raw.width, raw.height*w/h) / style.scale
            crop_h = crop_w*h/w
            left = (raw.width-crop_w)*style.position_x
            top = (raw.height-crop_h)*style.position_y
            photo = raw.crop((left, top, left+crop_w, top+crop_h)).resize((w, h), Image.Resampling.LANCZOS).convert('RGBA')
    mask = Image.new('L', (w, h))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w-1, h-1), radius=style.radius, fill=255)
    from PIL import ImageChops
    if not style.preserve_alpha:
        photo.putalpha(ImageChops.multiply(photo.getchannel('A'), mask))
    padding = max(scaled_padding,sum(width for width, _ in style.contours) + style.shadow*4)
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
    result.save(temporary, format='PNG', compress_level=compression)
    temporary.replace(target)
    metadata['output_sha256'] = file_hash(target)
    metadata['metrics'] = dict(source_pixels=list(original),oriented_pixels=list(oriented),
        decoded_pixels=list(decoded_size),derived_pixels=list(result.size),
        source_bytes=Path(source).stat().st_size,derived_bytes=target.stat().st_size,
        source_rgba_bytes=original[0]*original[1]*4,
        derived_rgba_bytes=result.width*result.height*4,
        content_pixels=[w,h],effective_content_dpi=(max(result.width/target_mm[0],result.height/target_mm[1])*25.4 if target_mm else None))
    manifest.write_text(json.dumps(metadata, sort_keys=True, indent=2), encoding='utf-8')
    return target

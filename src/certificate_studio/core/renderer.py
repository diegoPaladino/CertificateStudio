"""Compose vector text over optional raster art, then rasterize a preview."""
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
import warnings
from PIL import Image, ImageOps
import pymupdf
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from .layout import mm_to_pt, image_rect
from .typography import fit_font_size
from ..models import Template

logger = logging.getLogger(__name__)

class BackgroundResolutionWarning(UserWarning):
    """Effective background resolution is below the requested print target."""

def render(template: Template, data: dict, output: Path, background: Path | None = None,
           fit: str | None = None) -> tuple[Path, Path]:
    if not isinstance(data,dict):
        raise ValueError('Certificate data must be a JSON object')
    c=template.config
    mode=fit or c.get('background_fit','contain')
    if mode not in ('contain','cover'):
        raise ValueError('Unknown background fit')
    for name,path in c.get('fonts',{}).items():
        pdfmetrics.registerFont(TTFont(name,str(template.directory / path)))
    pw,ph=map(mm_to_pt,c['page_mm'])
    sx,sy,sw,sh=c['safe_area_mm']
    # Preflight every text before opening the destination PDF.
    prepared=[]
    fields = []
    for field in c['fields']:
        fields.append(field)
        if 'role_style' in field:
            fields.append({**field['role_style'], 'type': 'text', 'key': field['role_key']})
    for f in fields:
        separate_role = f['type'] == 'signature' and 'role_style' in f
        keys=[f['key']] + ([f['role_key']] if f['type']=='signature' and not separate_role else [])
        values=[]
        for key in keys:
            value=data.get(key)
            if not isinstance(value,str) or not value.strip():
                raise ValueError(f'Missing or invalid text: {key}')
            if any(ord(ch)<32 and ch!='\n' for ch in value):
                raise ValueError(f'Unsupported control character: {key}')
            values.append(value)
        font=f['font']
        font_obj=pdfmetrics.getFont(font)
        for value in values:
            for ch in value:
                if ch=='\n': continue
                if hasattr(font_obj,'face') and hasattr(font_obj.face,'charToGlyph'):
                    supported=ord(ch) in font_obj.face.charToGlyph
                else:
                    try: ch.encode('cp1252'); supported=True
                    except UnicodeEncodeError: supported=False
                if not supported: raise ValueError(f'Unsupported glyph in {f["key"]}: {ch!r}')
        size=fit_font_size(values[0],font,f['font_size'],f.get('min_font_size',f['font_size']),mm_to_pt(f['width_mm']))
        leading=f.get('leading',size*1.3)
        lines=values[0].split('\n')
        ascent,descent=pdfmetrics.getAscentDescent(font,size)
        top=mm_to_pt(f['y_mm'])
        if f['type']=='signature':
            if len(lines)!=1 or (not separate_role and '\n' in values[1]): raise ValueError('Signature fields must be single line')
            top+=mm_to_pt(5)
            role_size=f.get('role_size',9)
            if not separate_role:
                fit_font_size(values[1],font,role_size,role_size,mm_to_pt(f['width_mm']))
            bottom = (top + size - descent if separate_role else
                      top+size+mm_to_pt(2)+role_size-pdfmetrics.getDescent(font,role_size))
        else:
            bottom=top+ascent+(len(lines)-1)*leading-descent
        if bottom > mm_to_pt(sy+sh):
            raise ValueError(f'Field exceeds safe area vertically: {f["key"]}')
        prepared.append((f,values,size,leading))
    photo_assets = []
    if c.get('photo_layers'):
        from ..ornamental import overlaps
        from .adaptive import boxes
        text_boxes = [box for _, box, _ in boxes(c, data)]
        for layer in sorted(c['photo_layers'], key=lambda item: item.get('order', 0)):
            rect = tuple(layer[k] for k in ('x_mm','y_mm','width_mm','height_mm'))
            if any(overlaps(rect, box) for box in text_boxes):
                raise ValueError('Photo region overlaps text or signature')
            path = data.get('_photos', {}).get(layer['key'])
            if not path:
                raise ValueError('Missing photograph region: '+layer['key'])
            with Image.open(path) as raw:
                raw.verify()
            photo_assets.append((layer, Path(path)))
            for label in data.get('_photo_labels',{}).get(layer['key'],[]):
                prepared.append((dict(label,type='text',key=layer['key']),[label['text']],label['font_size'],label['leading']))
    from ..composition import decorative_image, layer_keys
    decorative_assets = [(item, decorative_image(template.directory.parent, item))
                         for item in c.get('decorative_layers', [])]
    art=None
    if background:
        with Image.open(background) as raw:
            if raw.format not in ('PNG','JPEG'): raise ValueError('Background must be PNG or JPEG')
            art=ImageOps.exif_transpose(raw).convert('RGB')
        rect=image_rect(*art.size,pw,ph,mode)
        dpi=min(art.width/(rect[2]/72),art.height/(rect[3]/72))
        if dpi < 300:
            warnings.warn(f'Background effective resolution {dpi:.0f} DPI; target 300 DPI',BackgroundResolutionWarning,stacklevel=2)
    output=Path(output)
    if output.suffix.lower()!='.pdf': raise ValueError('Output must have .pdf extension')
    output.parent.mkdir(parents=True,exist_ok=True)
    preview=output.with_suffix('.png')
    with TemporaryDirectory(dir=output.parent) as folder:
        pdf=Path(folder)/'document.pdf'
        canvas=Canvas(str(pdf),pagesize=(pw,ph),pageCompression=1)
        canvas.setTitle('Certificate Studio - Demonstration')
        canvas.setFillColor(HexColor('#FFFEFA')); canvas.rect(0,0,pw,ph,fill=1,stroke=0)
        if art:
            canvas.saveState()
            clip=canvas.beginPath(); clip.rect(0,0,pw,ph); canvas.clipPath(clip,stroke=0)
            canvas.drawImage(ImageReader(art),*rect,mask='auto')
            canvas.restoreState()
        order = layer_keys(c)
        parents = {f.get('role_key'):f['key'] for f in c['fields'] if 'role_style' in f}
        operations = [(layer['key'], 'image', (layer, image)) for layer,image in photo_assets+decorative_assets]
        operations += [(parents.get(f['key'], f['key']), 'text', (f,values,size,leading))
                       for f,values,size,leading in prepared]
        for _, kind, payload in sorted(operations, key=lambda op:order.index(op[0])):
            if kind == 'image':
                layer, image = payload
                canvas.drawImage(ImageReader(str(image) if isinstance(image,Path) else image), mm_to_pt(layer['x_mm']),
                                 ph-mm_to_pt(layer['y_mm']+layer['height_mm']),
                                 mm_to_pt(layer['width_mm']), mm_to_pt(layer['height_mm']),
                                 mask='auto', preserveAspectRatio=True, anchor='c')
                continue
            f,values,size,leading = payload
            x=mm_to_pt(f['x_mm']); top=mm_to_pt(f['y_mm']); width=mm_to_pt(f['width_mm'])
            align=f.get('align','center')
            anchor=x+({'left':0,'center':width/2,'right':width}[align])
            draw={'left':canvas.drawString,'center':canvas.drawCentredString,'right':canvas.drawRightString}[align]
            canvas.setFillColor(HexColor(f.get('color','#18394B')))
            canvas.setStrokeColor(HexColor(f.get('color','#18394B')))
            canvas.setFont(f['font'],size)
            if f['type']=='signature':
                canvas.setLineWidth(0.5); canvas.line(x,ph-top,x+width,ph-top)
                baseline=ph-top-mm_to_pt(5)-size
                draw(anchor,baseline,values[0])
                if 'role_style' not in f:
                    role=f.get('role_size',9); canvas.setFont(f['font'],role)
                    draw(anchor,baseline-mm_to_pt(2)-role,values[1])
            else:
                baseline=ph-top-pdfmetrics.getAscent(f['font'],size)
                for i,line in enumerate(values[0].split('\n')):
                    draw(anchor,baseline-i*leading,line)
        canvas.showPage(); canvas.save()
        with pymupdf.open(pdf) as doc:
            if len(doc)!=1 or not doc[0].get_text().strip(): raise ValueError('Invalid PDF output')
            doc[0].get_pixmap(dpi=120).save(str(Path(folder)/'preview.png'))
        pdf.replace(output)
        (Path(folder)/'preview.png').replace(preview)
    logger.info('Generated PDF and preview: %s',output)
    return output,preview

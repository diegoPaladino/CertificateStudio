"""Deterministic gallery packing and vector captions, in mm and points."""
from math import ceil, isfinite
from reportlab.pdfbase import pdfmetrics


def distribute(layer, count):
    if not isinstance(count,int) or isinstance(count,bool) or count < 1:
        raise ValueError('Gallery count must be positive')
    width,height,gap = layer['width_mm'],layer['height_mm'],layer.get('gap_mm',2)
    cell_width,cell_height = layer.get('cell_width_mm',18),layer.get('cell_height_mm',22)
    if any(not isinstance(v,(int,float)) or not isfinite(v) or v<=0 for v in (cell_width,cell_height)):
        raise ValueError('Invalid photo aspect ratio')
    aspect = cell_width/cell_height
    caption = layer.get('caption_height_mm',0) if layer.get('captions',False) else 0
    limit = layer.get('max_per_row',0)
    if not isinstance(limit,int) or isinstance(limit,bool) or limit<0:
        raise ValueError('Maximum per row must be a nonnegative integer')
    if any(not isinstance(v,(int,float)) or not isfinite(v) for v in (width,height,gap,aspect,caption)) or min(width,height,aspect)<=0 or min(gap,caption)<0:
        raise ValueError('Invalid adaptive gallery geometry')
    constraint = layer.get('min_caption_width_mm',12) if caption else 12
    if not isinstance(constraint,(int,float)) or not isfinite(constraint) or constraint<0:
        raise ValueError('Invalid caption width constraint')
    minimum = max(12,constraint)
    maximum = min(count,int((width+gap)//(minimum+gap)),limit or count)
    best = None
    visited = set()
    for columns in range(1,maximum+1):
        rows = ceil(count/columns)
        if rows*(12+caption)+(rows-1)*gap>height+.00001:
            continue
        greedy = (columns,)*(count//columns)+((count%columns,) if count%columns else ())
        balanced = tuple(count//rows+int(i<count%rows) for i in range(rows))
        for counts in (greedy,balanced):
            if counts in visited:
                continue
            visited.add(counts)
            cw = min((width-(max(counts)-1)*gap)/max(counts),
                     (height-(rows-1)*gap-rows*caption)/rows*aspect)
            ch = cw/aspect
            if cw<minimum-.00001 or ch<12-.00001:
                continue
            variance = sum((n-count/rows)**2 for n in counts)/rows
            score = (round(count*cw*ch,6),-variance,-rows)
            if best is None or score>best[0]:
                best = score,counts,cw,ch
    if best is None:
        raise ValueError('No legible adaptive distribution fits; enlarge the region or revise captions/maximum per row')
    _,counts,cw,ch = best
    y = (height-len(counts)*(ch+caption)-(len(counts)-1)*gap)/2
    positions = []
    for n in counts:
        x = (width-n*cw-(n-1)*gap)/2
        positions.extend((x+i*(cw+gap),y,cw,ch) for i in range(n))
        y += ch+caption+gap
    return positions


def caption_min_width(people, size, height):
    """Persist a numeric fit constraint, never recipient names, in a layout."""
    if not isinstance(size,(int,float)) or not isfinite(size) or not 6<=size<=24:
        raise ValueError('Caption font must be between 6 and 24 points')
    lines = int(height/(size*1.2*25.4/72))
    if lines<1:
        raise ValueError('Caption area is too short')
    required = 0
    for person in people:
        words = person.name.split()
        if not words:
            raise ValueError('Invalid caption text')
        def line_count(width):
            count,used = 1,0
            for word in words:
                term = pdfmetrics.stringWidth(word,'Helvetica',size)
                gap = pdfmetrics.stringWidth(' ','Helvetica',size) if used else 0
                if used+gap+term>width+1e-8:
                    count,used = count+1,term
                else:
                    used += gap+term
            return count
        low = max(pdfmetrics.stringWidth(word,'Helvetica',size) for word in words)
        high = pdfmetrics.stringWidth(' '.join(words),'Helvetica',size)
        for _ in range(32):
            mid = (low+high)/2
            if line_count(mid)>lines:
                low = mid
            else:
                high = mid
        required = max(required,(high+1e-5)*25.4/72)
    return required


def captions(layer, people):
    """Recipient text exists only in runtime data, never in layout JSON/cache."""
    if not layer.get('captions') or layer['kind']!='gallery':
        return []
    from .ornamental import grid
    height = layer.get('caption_height_mm',0)
    size = layer.get('caption_font_size',7)
    if not isinstance(size,(int,float)) or not isfinite(size) or size<6 or size>24:
        raise ValueError('Caption font must be between 6 and 24 points')
    leading = size*1.2
    max_lines = int(height/(leading*25.4/72))
    if max_lines<1:
        raise ValueError('Caption area is too short for a readable name')
    result = []
    for person,(x,y,w,h) in zip(people,grid(layer,len(people))):
        name = person.name
        try:
            name.encode('cp1252')
        except UnicodeEncodeError as exc:
            raise ValueError('Unsupported caption glyph') from exc
        if any(ord(ch)<32 for ch in name) or not name.strip():
            raise ValueError('Invalid caption text')
        lines,current = [],''
        for word in name.split():
            if pdfmetrics.stringWidth(word,'Helvetica',size)>w*72/25.4:
                raise ValueError('Caption word exceeds its slot; enlarge the region or change the caption settings')
            candidate = (current+' '+word).strip()
            if pdfmetrics.stringWidth(candidate,'Helvetica',size)>w*72/25.4:
                lines.append(current)
                current = word
            else:
                current = candidate
        lines.append(current)
        if len(lines)>max_lines:
            raise ValueError('Caption name exceeds its reserved area')
        result.append(dict(text='\n'.join(lines),x_mm=layer['x_mm']+x,
            y_mm=layer['y_mm']+y+h,width_mm=w,font='Helvetica',font_size=size,
            leading=leading,align='center',color='#18394B'))
    return result

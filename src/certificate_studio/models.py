"""Validated JSON template configuration; certificate data stays separate."""
from dataclasses import dataclass
from pathlib import Path
import json
import re
from .core.layout import number

@dataclass(frozen=True)
class Template:
    config: dict
    directory: Path

    @classmethod
    def load(cls, path: Path) -> 'Template':
        path = Path(path)
        c = json.loads(path.read_text(encoding='utf-8'))
        return cls.from_config(c, path.resolve().parent)

    @classmethod
    def from_config(cls, c: dict, directory: Path) -> 'Template':
        """Validate in-memory editor configuration using the JSON schema rules."""
        if not isinstance(c, dict) or c.get('version') != 1:
            raise ValueError('Template version must be 1')
        if c.get('page_mm') != [297, 210]:
            raise ValueError('This version requires A4 landscape: [297, 210]')
        safe = c.get('safe_area_mm')
        if not isinstance(safe, list) or len(safe) != 4:
            raise ValueError('safe_area_mm must be [x, y, width, height]')
        x,y,w,h = [number(v, 'safe area') for v in safe]
        if min(x,y) < 0 or min(w,h) <= 0 or x+w > 297 or y+h > 210:
            raise ValueError('Safe area lies outside page')
        if c.get('background_fit', 'contain') not in ('contain','cover'):
            raise ValueError('Unknown background fit')
        if not isinstance(c.get('fonts', {}), dict):
            raise ValueError('fonts must map names to TTF paths')
        fields = c.get('fields')
        if not isinstance(fields,list) or not fields:
            raise ValueError('Template needs fields')
        for f in fields:
            if not isinstance(f,dict) or f.get('type') not in ('text','signature'):
                raise ValueError('Unknown field type')
            if 'role_style' in f:
                if f['type'] != 'signature' or not isinstance(f['role_style'], dict):
                    raise ValueError('role_style requires a signature and a text style object')
                role = {**f['role_style'], 'type': 'text', 'key': f.get('role_key')}
                role.pop('role_style', None)
                cls.from_config({**c, 'fields': [role], 'layer_order': [], 'decorative_layers': []}, directory)
            for key in ('x_mm','y_mm','width_mm','font_size'):
                number(f.get(key), key, key in ('width_mm','font_size'))
            minimum = number(f.get('min_font_size',f['font_size']), 'min_font_size', True)
            if minimum > f['font_size']:
                raise ValueError('Minimum font size exceeds maximum')
            if f.get('align','center') not in ('left','center','right'):
                raise ValueError('Invalid alignment')
            if not re.fullmatch(r'#[0-9a-fA-F]{6}', f.get('color','#18394B')):
                raise ValueError('Color must be #RRGGBB')
            if not isinstance(f.get('font'),str) or not f['font']:
                raise ValueError('Font name required')
            if not isinstance(f.get('key'), str) or not f['key']:
                raise ValueError('Data key required')
            if f['type'] == 'signature' and not isinstance(f.get('role_key'),str):
                raise ValueError('Signature role_key required')
            for key in ('leading','role_size'):
                if key in f: number(f[key],key,True)
            fx,fy,fw=f['x_mm'],f['y_mm'],f['width_mm']
            if fx < x or fy < y or fx+fw > x+w or fy > y+h:
                raise ValueError('Field lies outside safe area')
        from .ornamental import validate_layers
        validate_layers(c)
        from .composition import validate_composition
        validate_composition(c)
        return cls(c, Path(directory))

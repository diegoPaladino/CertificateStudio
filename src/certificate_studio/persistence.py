"""Content-addressed layout storage. Recipient content never enters this API."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .backgrounds import background_id
from .models import Template

STYLE_KEYS = {'x_mm', 'y_mm', 'width_mm', 'font', 'font_size', 'min_font_size',
              'align', 'color', 'leading'}
FIELD_KEYS = STYLE_KEYS | {'type', 'key', 'role_key', 'role_size'}
TOP_KEYS = {'version', 'page_mm', 'safe_area_mm', 'background_fit', 'fonts', 'composition', 'layer_order'}


def diagram_only(config):
    result = {k: deepcopy(v) for k, v in config.items() if k in TOP_KEYS}
    if 'decorative_layers' in config:
        from .composition import DECORATIVE_KEYS
        result['decorative_layers'] = [{k:deepcopy(v) for k,v in item.items() if k in DECORATIVE_KEYS}
                                       for item in config['decorative_layers']]
    if 'photo_layers' in config:
        from .ornamental import LAYER_KEYS
        result['photo_layers'] = [{k: deepcopy(v) for k, v in layer.items() if k in LAYER_KEYS}
                                  for layer in config['photo_layers']]
    result['fields'] = []
    for field in config['fields']:
        clean = {k: deepcopy(v) for k, v in field.items() if k in FIELD_KEYS}
        if 'role_style' in field:
            clean['role_style'] = {k: deepcopy(v) for k, v in field['role_style'].items() if k in STYLE_KEYS}
        result['fields'].append(clean)
    if 'diagnostic_settings' in config:
        result['diagnostic_settings'] = {
            k: config['diagnostic_settings'][k] for k in ('small_contrast', 'large_contrast')
            if k in config['diagnostic_settings']
        }
    return result


def layout_bytes(config):
    return (json.dumps(diagram_only(config), ensure_ascii=False, sort_keys=True, indent=2)+'\n').encode('utf-8')


def layout_digest(config):
    return sha256(layout_bytes(config)).hexdigest()


class LayoutStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.folder = self.root / 'templates' / 'layouts'

    def path(self, identity):
        if not re.fullmatch('[0-9a-f]{64}', identity):
            raise ValueError('Invalid background identifier')
        path = self.folder / f'{identity}.json'
        if path.is_symlink():
            raise ValueError('Layout symlinks are not supported')
        return path

    def load(self, identity):
        path = self.path(identity)
        if not path.exists():
            return None
        config = json.loads(path.read_text(encoding='utf-8-sig'))
        Template.from_config(config, self.root / 'templates')
        return diagram_only(config)

    def save(self, identity, config):
        path = self.path(identity)
        clean = diagram_only(config)
        Template.from_config(clean, self.root / 'templates')
        self.folder.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with NamedTemporaryFile(dir=self.folder, suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(layout_bytes(clean))
            temporary.replace(path)
        finally:
            if temporary and temporary.exists():
                temporary.unlink()


class LayoutSession:
    """Keep unsaved drafts across background switches; only explicit save writes."""
    def __init__(self, root, default):
        self.store = LayoutStore(root)
        self.default = deepcopy(default)
        self.drafts = {'none': deepcopy(default)}
        self.saved = {'none': layout_digest(default)}
        self.active = 'none'
        self.origins = {'none': 'Padrão'}
        self.notice = ''
        self.notices = {}

    @property
    def layout(self):
        return self.drafts[self.active]

    @layout.setter
    def layout(self, config):
        self.drafts[self.active] = deepcopy(config)

    @property
    def dirty(self):
        return self.saved.get(self.active) != layout_digest(self.layout)

    def activate(self, background, data):
        from .editor import editable_layout
        from .layout_diagnostics import adaptive_proposal
        identity = background_id(background) if background else 'none'
        self.notice = ''
        if identity not in self.drafts:
            saved = self.store.load(identity)
            if saved is not None:
                self.drafts[identity] = editable_layout(saved)
                self.saved[identity] = layout_digest(self.drafts[identity])
                self.origins[identity] = 'Diagramação recuperada'
            else:
                initial = deepcopy(self.default)
                try:
                    initial = adaptive_proposal(initial, data, background, self.store.root / 'templates')
                    self.origins[identity] = 'Proposta inicial — confira antes de salvar'
                except ValueError:
                    self.notice = 'Espaço ou contraste insuficiente para uma proposta automática. Ajuste manualmente.'
                    self.origins[identity] = 'Padrão — adaptação inicial indisponível'
                self.drafts[identity] = initial
        self.active = identity
        if self.notice:
            self.notices[identity] = self.notice
        self.notice = self.notices.get(identity, '')
        return self.layout

    def save_current(self):
        if self.active == 'none':
            raise ValueError('Selecione um background para associar a diagramação.')
        self.store.save(self.active, self.layout)
        self.saved[self.active] = layout_digest(self.layout)
        self.origins[self.active] = 'Diagramação salva'

    def save_all(self):
        count = 0
        for identity, config in self.drafts.items():
            if identity == 'none':
                continue
            self.store.save(identity, config)
            self.saved[identity] = layout_digest(config)
            self.origins[identity] = 'Diagramação salva'
            count += 1
        return count

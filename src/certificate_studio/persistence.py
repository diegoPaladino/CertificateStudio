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


class WorkspaceStore:
    """Private project checkpoint, separate from recipient-free artwork layouts."""
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / 'private/workspace.json'
        self.blocked = False
        self.notice = ''

    def asset(self, relative):
        path = (self.root / relative).resolve()
        if Path(relative).is_absolute() or not path.is_relative_to(self.root.resolve()):
            raise ValueError('Asset reference must be relative to the project')
        return path

    def load(self):
        if not self.path.exists():
            return None
        try:
            payload = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(payload, dict) or not isinstance(payload.get('session'), dict):
                raise ValueError('Invalid workspace structure')
            if payload['version'] != 1:
                raise ValueError('Unsupported workspace version')
            session = payload['session']
            if any(not isinstance(session.get(key), dict) for key in ('drafts','saved','origins')):
                raise ValueError('Invalid layout session')
            if session['active'] not in session['drafts']:
                raise ValueError('Missing active layout')
            if session['active'] not in session['origins']:
                raise ValueError('Missing layout origin')
            for config in session['drafts'].values():
                Template.from_config(config, self.root / 'templates')
            for identity, mode, config in payload.get('composition_drafts', []):
                if not isinstance(identity,str) or not isinstance(mode,bool):
                    raise ValueError('Invalid composition draft')
                Template.from_config(config, self.root / 'templates')
            if not isinstance(payload['data'], dict) or not isinstance(payload['photo_adjustments'], dict):
                raise ValueError('Invalid workspace content')
            from .roster import Roster, Person
            roster = payload['roster']
            Roster(roster['id'], roster['name'], roster['year'], [Person(**p) for p in roster['people']])
            for person in roster['people']:
                if person.get('photo'):
                    self.asset(person['photo'])
            if payload.get('background'):
                self.asset(payload['background'])
            return payload
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.blocked = True
            self.notice = f'Sessão não recuperada; arquivo original preservado e AutoSave suspenso: {exc}'
            if self.path.name == 'workspace.json':
                previous = WorkspaceStore(self.root)
                previous.path = self.path.with_suffix('.previous.json')
                recovered = previous.load()
                if recovered is not None:
                    self.notice = 'Última sessão válida recuperada da cópia anterior. Arquivo corrompido preservado; AutoSave suspenso.'
                    return recovered
            return None

    def restore(self, state):
        payload = self.load()
        if payload is None:
            return
        from .roster import Roster, Person
        session = payload['session']
        for key in ('drafts', 'saved', 'active', 'origins'):
            setattr(state.workspace, key, session[key])
        state.layout = deepcopy(state.workspace.layout)
        state.data = payload['data']
        roster = payload['roster']
        state.roster = Roster(roster['id'], roster['name'], roster['year'], [Person(**p) for p in roster['people']])
        state.photo_adjustments = payload['photo_adjustments']
        state.honoree = payload.get('honoree')
        state.recipient_bound = payload.get('recipient_bound', False)
        state.selected = payload.get('selected', state.selected)
        state.composition_drafts = {(identity, mode):config for identity,mode,config in payload.get('composition_drafts', [])}
        state.background_name = payload.get('background_name', 'Sem background')
        if payload.get('background'):
            path = self.asset(payload['background'])
            if path.is_file():
                state.background = path.read_bytes()
                if background_id(state.background) != session['active']:
                    self.blocked = True
                    self.notice = 'Background modificado desde o último salvamento. Sessão preservada; AutoSave suspenso.'
                if payload['background'].startswith('private/'):
                    state.source_preference = 'Upload temporário'
                    state.temporary_background = state.background
                    state.temporary_name = state.background_name
                else:
                    state.library_selection = Path(payload['background'])
            else:
                self.blocked = True
                self.notice = f'Background ausente: {path}. Sessão preservada; AutoSave suspenso.'

    def save(self, state):
        from dataclasses import asdict
        if self.blocked:
            raise ValueError(self.notice)
        for config in state.workspace.drafts.values():
            Template.from_config(config, self.root / 'templates')
        for person in state.roster.people:
            if person.photo:
                self.asset(person.photo)
        background = None
        if state.background:
            # Uploaded artwork becomes one content-addressed local asset; photos stay references.
            identity = background_id(state.background)
            library = state.get('library_selection')
            candidate = self.asset(str(library)) if library else None
            if candidate and candidate.is_file() and candidate.read_bytes() == state.background:
                background = candidate.relative_to(self.root.resolve()).as_posix()
            else:
                background = f'private/assets/{identity}.image'
                target = self.asset(background)
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    target.write_bytes(state.background)
        payload = dict(version=1, session={key: deepcopy(getattr(state.workspace, key))
                       for key in ('drafts', 'saved', 'active', 'origins')},
                       data={k:v for k,v in state.data.items() if not k.startswith('_')},
                       roster=asdict(state.roster), photo_adjustments=state.photo_adjustments,
                       honoree=state.get('honoree'), recipient_bound=state.get('recipient_bound', False),
                       selected=state.selected,
                       composition_drafts=[[identity, mode, config] for (identity, mode), config
                                           in state.get('composition_drafts', {}).items()],
                       background=background, background_name=state.background_name)
        content = (json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)+'\n').encode('utf-8')
        if self.path.exists() and self.path.read_bytes() == content:
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            if self.path.exists():
                with NamedTemporaryFile(dir=self.path.parent, suffix='.tmp', delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(self.path.read_bytes())
                temporary.replace(self.path.with_suffix('.previous.json'))
            with NamedTemporaryFile(dir=self.path.parent, suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(content)
            temporary.replace(self.path)
        finally:
            if temporary and temporary.exists():
                temporary.unlink()
        return True

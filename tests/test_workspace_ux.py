"""Synthetic workspace and portrait editing acceptance checks."""
from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

from certificate_studio.editor import ROOT, editable_layout, generate_preview
from certificate_studio.models import Template
from certificate_studio.persistence import LayoutSession, WorkspaceStore
from certificate_studio.roster import Roster, associate, discover, import_names
from certificate_studio.ornamental import premium, preview_photo_data
from certificate_studio.visual_editor import apply_event, build_scene
from certificate_studio.visual_editor import scene_revision
from certificate_studio.history import History
from certificate_studio.backgrounds import background_id


class State(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__


@pytest.fixture
def project(tmp_path):
    config = editable_layout(Template.load(ROOT/'templates/early_childhood.json').config)
    data = json.loads((ROOT/'examples/demo_data.json').read_text(encoding='utf-8'))
    (tmp_path/'templates').mkdir()
    (tmp_path/'examples').mkdir()
    (tmp_path/'templates/early_childhood.json').write_text(json.dumps(config), encoding='utf-8')
    (tmp_path/'examples/demo_data.json').write_text(json.dumps(data), encoding='utf-8')
    roster = Roster.create('Synthetic', '2030')
    roster.import_entries(import_names(b'Zoe\nAna\nTeacher,lead\nSupport,support', '.txt'))
    folder = tmp_path/'imagens-dos-alunos'
    folder.mkdir()
    for person in roster.people:
        Image.new('RGB', (30,40), '#547693').save(folder/f'{person.name}.png')
    associate(roster, discover(tmp_path))
    roster.save(tmp_path)
    return tmp_path, config, data, roster


def test_project_atomic_roundtrip_change_detection_and_corruption(project):
    root, config, data, roster = project
    state = State(workspace=LayoutSession(root, config), data=data, roster=roster,
                  photo_adjustments={}, honoree=roster.students[-1].id,
                  selected='recipient', background=None, background_name='Sem background')
    state.layout = premium(config, 3)
    state.workspace.layout = state.layout
    store = WorkspaceStore(root)
    assert store.save(state)
    timestamp = store.path.stat().st_mtime_ns
    assert not store.save(state)
    assert store.path.stat().st_mtime_ns == timestamp
    restored = State(workspace=LayoutSession(root,config), selected='recipient')
    store.restore(restored)
    assert restored.layout == state.layout
    assert asdict(restored.roster) == asdict(roster)
    assert restored.honoree == state.honoree
    assert restored.data == data
    assert all(not Path(p.photo).is_absolute() for p in restored.roster.people)
    store.path.write_text('{broken', encoding='utf-8')
    broken = WorkspaceStore(root)
    assert broken.load() is None and broken.blocked
    with pytest.raises(ValueError):
        broken.save(state)
    assert store.path.read_text() == '{broken'


def test_automatic_association_selection_and_restart(project):
    root, config, data, roster = project
    from certificate_studio.photo_panels import initialize
    roster.people[0].photo = None
    roster.save(root)
    state = State()
    initialize(root,state)
    assert all(p.photo for p in state.roster.people)
    # New library entries are automatically reconsidered; ambiguity stays unresolved.
    newcomer = state.roster.add('New')
    Image.new('RGB',(30,40)).save(root/'imagens-dos-alunos/New.png')
    Image.new('RGB',(30,40)).save(root/'imagens-dos-alunos/New.jpg')
    initialize(root,state)
    assert newcomer.photo is None
    newcomer.photo = 'imagens-dos-alunos/New.jpg'
    initialize(root,state)
    assert newcomer.photo.endswith('.jpg')
    roster = state.roster
    roster.save(root)
    with patch('certificate_studio.ui.ROOT', root), patch('certificate_studio.ui.component', return_value=lambda **kw:None):
        app = AppTest.from_string('from certificate_studio.ui import main\nmain()', default_timeout=30).run()
        assert not app.exception and not app.error
        selector = next(s for s in app.selectbox if s.label == 'Homenageado')
        assert selector.options == ['Ana','New','Zoe']
        assert app.session_state['honoree'] == roster.students[0].id
        selector.select(roster.students[-1].id).run()
        app.radio[0].set_value('Tipografia').run()
        assert app.session_state['honoree'] == roster.students[-1].id
        restored = AppTest.from_string('from certificate_studio.ui import main\nmain()', default_timeout=30).run()
        assert not restored.exception and not restored.error
        assert restored.session_state['honoree'] == roster.students[-1].id


def test_lean_manual_recipient_and_explicit_binding_survive_restart(project):
    root, config, data, roster = project
    source = 'from certificate_studio.ui import main\nmain()'
    with patch('certificate_studio.ui.ROOT', root), patch('certificate_studio.ui.component', return_value=lambda **kw:None):
        app = AppTest.from_string(source, default_timeout=30).run()
        assert app.session_state['data']['recipient'] == data['recipient']
        app.radio[0].set_value('Tipografia').run()
        next(s for s in app.selectbox if s.label == 'Elemento textual').select('recipient').run()
        app.text_area[0].set_value('Nome Manual Sintético').run()
        restored = AppTest.from_string(source, default_timeout=30).run()
        assert not restored.exception and not restored.error
        assert restored.session_state['data']['recipient'] == 'Nome Manual Sintético'
        next(s for s in restored.selectbox if s.label == 'Homenageado').select(roster.students[-1].id).run()
        assert restored.session_state['data']['recipient'] == roster.students[-1].name
        bound = AppTest.from_string(source, default_timeout=30).run()
        assert bound.session_state['recipient_bound'] is True
        assert bound.session_state['data']['recipient'] == roster.students[-1].name
        # Premium binds automatically even without a deliberate selection.
        bound.session_state['recipient_bound'] = False
        next(s for s in bound.selectbox if s.label == 'Composição visual').select('Ornamental Premium').run()
        assert not bound.exception and not bound.error
        assert bound.session_state['data']['recipient'] == roster.students[-1].name


def test_resize_history_validation_and_pdf(project):
    root, config, data, roster = project
    config = premium(config, 3)
    history = History()
    history.record('none', config)
    layer = next(p for p in config['photo_layers'] if p['kind']=='portrait')
    box = [layer['x_mm'],layer['y_mm'],layer['width_mm']-2,layer['height_mm']-2]
    resized, selected = apply_event(config,data,dict(action='resize',selected=layer['key'],box=box,revision='r'),'r',root/'templates')
    history.record('none',resized)
    assert len(history.layouts['none'][0]) == 2
    assert history.restore('none',-1)[0] == config
    assert history.restore('none',1)[0] == resized
    assert resized['photo_layers'][-1] == config['photo_layers'][-1]
    for bad in ([0,0,-1,20],[0,0,400,20],[0,0,float('nan'),20]):
        with pytest.raises(ValueError):
            apply_event(config,data,dict(action='resize',selected=selected,box=bad,revision='r'),'r',root/'templates')
    with pytest.raises(ValueError):
        apply_event(config,data,dict(action='resize',selected='gallery',box=box,revision='r'),'r',root/'templates')
    data['_photos'] = preview_photo_data(root,roster,roster.students[0],resized)
    scene = build_scene(resized,data,None,'none',selected,root/'templates')
    assert next(g for g in scene['groups'] if g['key']==selected)['box'] == box
    assert not next(g for g in scene['groups'] if g['key']=='gallery')['resizable']
    preview = generate_preview(resized,data)
    assert preview.pdf.startswith(b'%PDF') and preview.png.startswith(b'\x89PNG')


def test_gallery_and_faculty_not_rebuilt_on_honoree_change(project):
    root, config, data, roster = project
    config = premium(config,3)
    cache = {}
    first = preview_photo_data(root,roster,roster.students[0],config,cache=cache)
    from certificate_studio.ornamental import layer_asset
    with patch('certificate_studio.ornamental.layer_asset', wraps=layer_asset) as render:
        second = preview_photo_data(root,roster,roster.students[-1],config,cache=cache)
        assert [call.args[1]['kind'] for call in render.call_args_list] == ['portrait']
    assert first['gallery'] == second['gallery'] and first['faculty'] == second['faculty']


@pytest.mark.parametrize('extension,content', [('.txt', b'Aaron\nNew teacher,support'),
                                             ('.csv', b'name,role\nAaron,student\nNew teacher,support')])
def test_import_immediately_refreshes_options_and_preserves_selection(project, extension, content):
    import streamlit as st
    root, config, data, roster = project
    uploaded = SimpleNamespace(name='synthetic'+extension, getvalue=lambda:content)
    original = st.file_uploader
    def uploader(label, *args, **kwargs):
        return uploaded if label == 'Cadastro TXT/CSV' else original(label,*args,**kwargs)
    Image.new('RGB',(30,40)).save(root/'imagens-dos-alunos/Aaron.png')
    with patch('certificate_studio.ui.ROOT',root), patch('certificate_studio.ui.component',return_value=lambda **kw:None), patch('streamlit.file_uploader',side_effect=uploader):
        app = AppTest.from_string('from certificate_studio.ui import main\nmain()', default_timeout=30).run()
        next(s for s in app.selectbox if s.label=='Homenageado').select(roster.students[-1].id).run()
        app.radio[0].set_value('Alunos e equipe').run()
        next(b for b in app.button if b.label=='Importar cadastro').click().run()
        assert not app.exception and not app.error
        assert next(s for s in app.selectbox if s.label=='Homenageado').options == ['Aaron','Ana','Zoe']
        assert app.session_state['honoree'] == roster.students[-1].id
        assert next(p for p in app.session_state['roster'].people if p.name=='Aaron').photo.endswith('Aaron.png')


def test_previous_valid_checkpoint_and_missing_background(project):
    root, config, data, roster = project
    state = State(workspace=LayoutSession(root,config), data=data, roster=roster,
                  photo_adjustments={}, selected='recipient', background=None, background_name='Synthetic')
    store = WorkspaceStore(root)
    store.save(state)
    state.data = {**data,'recipient':'Synthetic changed'}
    store.save(state)
    store.path.write_text('{broken',encoding='utf-8')
    recovery = WorkspaceStore(root)
    assert recovery.load()['data'] == data and recovery.blocked
    # A missing artwork must not replace the last project with a blank background.
    store.path.unlink()
    state.background = (root/'imagens-dos-alunos/Ana.png').read_bytes()
    store.save(state)
    relative = json.loads(store.path.read_text(encoding='utf-8'))['background']
    (root/relative).unlink()
    restored = State(workspace=LayoutSession(root,config),selected='recipient')
    missing = WorkspaceStore(root)
    missing.restore(restored)
    assert missing.blocked and 'ausente' in missing.notice


def test_resize_release_synchronizes_sidebar_undo_and_restart(project):
    root, config, data, roster = project
    config = premium(config,3)
    (root/'templates/early_childhood.json').write_text(json.dumps(config),encoding='utf-8')
    source = '''
import streamlit as st
from certificate_studio.ui import main, handle_visual_event
def release():
    st.session_state.visual_editor = {'edit':st.session_state.pending_release}
    handle_visual_event()
st.button('Synthetic release',on_click=release)
main()
'''
    with patch('certificate_studio.ui.ROOT',root), patch('certificate_studio.ui.component',return_value=lambda **kw:None), patch('certificate_studio.ui.generate_preview') as renderer:
        app = AppTest.from_string(source,default_timeout=30).run()
        app.radio[0].set_value('Fotografias e efeitos').run()
        before = deepcopy(app.session_state['layout'])
        layer = before['photo_layers'][0]
        box = [layer['x_mm'],layer['y_mm'],layer['width_mm']-3,layer['height_mm']-3]
        history_before = len(app.session_state['history'].layouts['none'][0])
        app.session_state['pending_release'] = dict(action='resize',selected=layer['key'],box=box,
            revision=scene_revision(before,app.session_state['data'],'none'))
        next(b for b in app.button if b.label=='Synthetic release').click().run()
        assert not app.exception and not app.error
        assert next(n for n in app.number_input if n.label=='Largura (mm)').value == box[2]
        assert next(n for n in app.number_input if n.label=='Altura (mm)').value == box[3]
        assert len(app.session_state['history'].layouts['none'][0]) == history_before+1
        next(b for b in app.button if b.label=='Desfazer').click().run()
        assert app.session_state['layout'] == before
        next(b for b in app.button if b.label=='Refazer').click().run()
        resized = deepcopy(app.session_state['layout'])
        assert resized['photo_layers'][-1] == before['photo_layers'][-1]
        assert not renderer.called
        restored = AppTest.from_string(source,default_timeout=30).run()
        assert not restored.exception and not restored.error
        assert restored.session_state['layout'] == resized


@pytest.mark.parametrize('library',[False,True])
def test_background_and_typography_restore_without_user_selection(project,library):
    root, config, data, roster = project
    background = (root/'imagens-dos-alunos/Ana.png').read_bytes()
    config['fields'][0]['font_size'] = 18
    data['institution'] = 'Instituição sintética restaurada'
    session = LayoutSession(root,config)
    session.active = background_id(background)
    session.drafts[session.active] = deepcopy(config)
    session.origins[session.active] = 'Synthetic'
    state = State(workspace=session,data=data,roster=roster,photo_adjustments={},
                  honoree=roster.students[-1].id,selected='recipient',background=background,background_name='Synthetic.png')
    if library:
        (root/'backgrounds').mkdir()
        (root/'backgrounds/Synthetic.png').write_bytes(background)
        state.library_selection = Path('backgrounds/Synthetic.png')
    WorkspaceStore(root).save(state)
    with patch('certificate_studio.ui.ROOT',root), patch('certificate_studio.ui.component',return_value=lambda **kw:None):
        app = AppTest.from_string('from certificate_studio.ui import main\nmain()',default_timeout=30).run()
        assert not app.exception and not app.error
        assert app.session_state['background'] == background
        assert app.session_state['workspace'].active == session.active
        assert app.session_state['layout'] == config
        assert app.session_state['data']['institution'] == data['institution']

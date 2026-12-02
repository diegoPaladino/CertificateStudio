"""Persistence, editor geometry and diagnostics use only synthetic fixtures."""
from copy import deepcopy
from io import BytesIO
import json
from unittest.mock import patch
from types import SimpleNamespace

from PIL import Image
import pymupdf
import pytest
from streamlit.testing.v1 import AppTest

from certificate_studio.backgrounds import background_id, discover_backgrounds, import_backgrounds, read_background
from certificate_studio.editor import ROOT, editable_layout, generate_preview
from certificate_studio.layout_diagnostics import DiagnosticLogger, Issue, collect_issues, grouped_issues, summary
from certificate_studio.models import Template
from certificate_studio.persistence import LayoutSession, LayoutStore
from certificate_studio.visual_editor import apply_event, build_scene, move_element, scene_revision, viewport_delta


def artwork(color='white', fmt='PNG'):
    stream = BytesIO()
    Image.new('RGB', (594, 420), color).save(stream, format=fmt)
    return stream.getvalue()


@pytest.fixture
def content():
    config = editable_layout(Template.load(ROOT / 'templates/early_childhood.json').config)
    data = json.loads((ROOT / 'examples/demo_data.json').read_text(encoding='utf-8'))
    return config, data


@pytest.fixture
def app_root(tmp_path, content):
    (tmp_path / 'templates').mkdir()
    (tmp_path / 'examples').mkdir()
    (tmp_path / 'templates/early_childhood.json').write_text(json.dumps(content[0]), encoding='utf-8')
    (tmp_path / 'examples/demo_data.json').write_text(json.dumps(content[1]), encoding='utf-8')
    return tmp_path


def test_multiple_import_preserves_files_and_names(tmp_path):
    original, other = artwork(), artwork('lightblue', 'JPEG')
    first = import_backgrounds(tmp_path, [('Original.png', original), ('Other.JPEG', other)])
    assert [p.name for p in first] == ['Original.png', 'Other.JPEG']
    collision = import_backgrounds(tmp_path, [('Original.png', other), ('Original.png', original)])
    assert collision[0].name.startswith('Original__')
    assert collision[1] == first[0]
    assert (tmp_path / first[0]).read_bytes() == original
    assert (tmp_path / collision[0]).read_bytes() == other
    assert len(discover_backgrounds(tmp_path)) == 3
    assert read_background(tmp_path / first[0]) == original
    with pytest.raises((ValueError, OSError)):
        import_backgrounds(tmp_path, [('bad.png', b'not an image')])
    assert import_backgrounds(tmp_path, [('../Safe.png', original)])[0].as_posix() == 'backgrounds/Safe.png'


def test_independent_drafts_saved_recovery_and_privacy(app_root, content):
    config, data = content
    a, b = artwork(), artwork('#FFFEFA')
    session = LayoutSession(app_root, config)
    session.activate(a, data)
    assert session.dirty
    session.layout['fields'][0]['y_mm'] = 26
    manual = deepcopy(session.layout)
    session.activate(b, data)
    assert session.layout != manual
    session.layout['fields'][0]['y_mm'] = 32
    other = deepcopy(session.layout)
    session.activate(a, data)
    assert session.layout == manual
    assert session.save_all() == 2
    assert not session.dirty
    new_session = LayoutSession(app_root, config)
    assert new_session.activate(a, data) == manual
    assert not new_session.dirty
    assert new_session.activate(b, data) == other
    assert new_session.origins[new_session.active] == 'Diagramação recuperada'
    for file in (app_root / 'templates/layouts').glob('*.json'):
        text = file.read_text(encoding='utf-8')
        assert all(value not in text for value in data.values())
        assert 'image/png' not in text
    new_session.layout['fields'][0]['y_mm'] += 1
    assert new_session.dirty


def test_store_whitelist_rejects_invalid_and_does_not_change_saved(app_root, content):
    config, _ = content
    store = LayoutStore(app_root)
    identity = background_id(artwork())
    config['recipient_text'] = 'SYNTHETIC PRIVATE VALUE'
    config['fields'][0]['text'] = 'SYNTHETIC PRIVATE VALUE'
    store.save(identity, config)
    assert 'SYNTHETIC PRIVATE VALUE' not in store.path(identity).read_text()
    before = store.path(identity).read_bytes()
    config['fields'][0]['x_mm'] = 999
    with pytest.raises(ValueError):
        store.save(identity, config)
    assert store.path(identity).read_bytes() == before
    with pytest.raises(ValueError):
        store.load('../invalid')


@pytest.mark.parametrize('width,height', [(594, 420), (1188, 840), (891, 630)])
def test_coordinate_conversion_independent_of_preview(width, height):
    assert viewport_delta(width/10, height/10, width, height) == pytest.approx((29.7, 21))
    with pytest.raises(ValueError):
        viewport_delta(1, 1, 0, height)


def test_selection_move_signature_group_and_stale_events(content):
    config, data = content
    before = deepcopy(config)
    revision = scene_revision(config, data, 'none')
    selected, key = apply_event(config, data, {'selected': 'title', 'revision': revision}, revision, ROOT/'templates')
    assert selected == before and key == 'title'
    moved, key = apply_event(config, data, {'selected': 'role_1', 'dx': 1, 'dy': -1, 'revision': revision}, revision, ROOT/'templates')
    old, new = config['fields'][-3], moved['fields'][-3]
    assert new['x_mm'] == old['x_mm']+1
    assert new['role_style']['y_mm'] == old['role_style']['y_mm']-1
    assert new['font'] == old['font'] and new['align'] == old['align']
    assert config == before
    with pytest.raises(ValueError, match='desatualizado'):
        apply_event(moved, data, {'selected': 'title', 'revision': revision}, scene_revision(moved, data, 'none'), ROOT/'templates')
    for delta in [(500, 0), (0, -500), (float('nan'), 0)]:
        with pytest.raises(ValueError):
            move_element(config, data, 'title', *delta, ROOT/'templates')


def test_svg_geometry_matches_vector_pdf(content):
    config, data = content
    config = move_element(config, data, 'recipient', 1, 2, ROOT/'templates')
    scene = build_scene(config, data, None, 'none', 'recipient', ROOT/'templates')
    preview = generate_preview(config, data)
    with pymupdf.open(stream=preview.pdf, filetype='pdf') as doc:
        spans = [s for b in doc[0].get_text('dict')['blocks'] if 'lines' in b
                 for line in b['lines'] for s in line['spans']]
        for group in scene['groups']:
            for line in group['lines']:
                span = next(s for s in spans if s['text'] == line['text'])
                assert span['origin'][0]*25.4/72 == pytest.approx(line['x'][0], abs=.015)
                assert span['origin'][1]*25.4/72 == pytest.approx(line['y'], abs=.015)
                assert span['size']*25.4/72 == pytest.approx(line['size'], abs=.001)
    assert len(scene['groups']) == 10
    assert 'data-selection' not in preview.pdf.decode('latin1')


def test_custom_ttf_is_embedded_in_svg(content):
    import reportlab
    from pathlib import Path
    config, data = content
    font = Path(reportlab.__file__).parent / 'fonts' / 'Vera.ttf'
    config['fonts'] = {'FixtureFont': str(font)}
    config['fields'][1]['font'] = 'FixtureFont'
    config = editable_layout(config)
    scene = build_scene(config, data, None, 'none', 'title', ROOT/'templates')
    assert scene['fonts'][0]['src'].startswith('data:font/ttf;base64,')
    assert scene['groups'][1]['lines'][0]['family'] == scene['fonts'][0]['family']


def test_visual_callback_synchronizes_selection_and_sidebar(app_root, content):
    from certificate_studio.ui import handle_visual_event
    config, data = content
    workspace = LayoutSession(app_root, config)
    event = {'selected': 'role_1', 'dx': 1, 'dy': -1,
             'revision': scene_revision(config, data, 'none')}
    state = SimpleNamespace(layout=config, data=data, workspace=workspace, revision=0,
                            module='Background', visual_editor={'edit': event})
    state.get = lambda key, default=None: getattr(state, key, default)
    with patch('certificate_studio.ui.st.session_state', state):
        handle_visual_event()
        assert state.selected == 'role_1' and state.module == 'Assinaturas'
        assert state.layout['fields'][-3]['x_mm'] == config['fields'][-3]['x_mm']+1
        assert state.workspace.layout == state.layout
        assert state.revision == 1
        before = deepcopy(state.layout)
        handle_visual_event()  # stale revision cannot apply a drag twice
        assert state.editor_error and state.layout == before


@pytest.mark.parametrize('initial_module', ['Assinaturas', 'Tipografia', 'Diagramação', 'Background'])
def test_global_selection_properties_drag_and_persistence(app_root, initial_module):
    """Exercise real sidebar reruns; inject only the browser's release event."""
    from certificate_studio.visual_editor import element_options, locate
    source = '''
import streamlit as st
from certificate_studio.ui import main, handle_visual_event
def release():
    st.session_state.visual_editor = {'edit': st.session_state.pending_release}
    handle_visual_event()
st.button('Synthetic pointer release', on_click=release)
main()
'''
    paths = import_backgrounds(app_root, [('Fixture.png', artwork())])
    with patch('certificate_studio.ui.ROOT', app_root), \
         patch('certificate_studio.ui.component', return_value=lambda **kwargs: None), \
         patch('certificate_studio.ui.generate_preview') as render:
        app = AppTest.from_string(source, default_timeout=30).run()
        next(s for s in app.selectbox if s.label == 'Biblioteca de backgrounds').select(paths[0]).run()
        switch(app, initial_module)
        for key in ['signer_1', 'recipient', 'institution', 'title', 'signer_1']:
            state = app.session_state
            before = deepcopy(state['layout'])
            state['pending_release'] = {
                'selected': key, 'dx': 0, 'dy': 0,
                'revision': scene_revision(before, state['data'], state['workspace'].active),
            }
            next(b for b in app.button if b.label == 'Synthetic pointer release').click().run()
            assert not app.exception and not app.error
            assert state['selected'] == key
            assert state['module'] == ('Assinaturas' if key.startswith('signer_') else 'Diagramação')
            assert next(s for s in app.selectbox if s.label == 'Elemento textual').value == key
            style = locate(before, key)[1]
            assert next(n for n in app.number_input if n.label == 'X (mm)').value == style['x_mm']
            for element, _, _ in element_options(before):
                old_style = locate(before, element)[1]
                new_style = locate(state['layout'], element)[1]
                assert (new_style['x_mm'], new_style['y_mm']) == (old_style['x_mm'], old_style['y_mm'])
        # Manual coordinates remain authoritative, then a drag consolidates once.
        next(n for n in app.number_input if n.label == 'X (mm)').set_value(31.).run()
        state = app.session_state
        before = deepcopy(state['layout'])
        state['pending_release'] = {
            'selected': 'signer_1', 'dx': 1, 'dy': -1,
            'revision': scene_revision(before, state['data'], state['workspace'].active),
        }
        next(b for b in app.button if b.label == 'Synthetic pointer release').click().run()
        assert not app.exception and not app.error
        assert locate(state['layout'], 'signer_1')[1]['x_mm'] == 32.
        assert locate(state['layout'], 'signer_1')[1]['y_mm'] == locate(before, 'signer_1')[1]['y_mm']-1
        moved = deepcopy(state['layout'])
        switch(app, 'Templates')
        next(b for b in app.button if b.label == 'Salvar diagramação').click().run()
        assert state['selected'] == 'signer_1'
        assert state['workspace'].store.load(state['workspace'].active) == moved
        switch(app, 'Assinaturas')
        assert state['selected'] == 'signer_1' and state['layout'] == moved
        assert render.call_count == 0


def test_grouped_diagnostics_thresholds_and_log_dedup(app_root, content):
    config, data = content
    config['fields'][0]['color'] = '#888888'  # ~3.54:1, insufficient for small text
    issues = collect_issues(config, data, artwork())
    assert any(i.code == 'contrast' for i in grouped_issues(issues)['institution'])
    config['diagnostic_settings'] = {'small_contrast': 3., 'large_contrast': 3.}
    assert not any(i.element == 'institution' and i.code == 'contrast' for i in collect_issues(config, data, artwork()))
    config['fields'][1]['y_mm'] = config['fields'][0]['y_mm']
    config['fields'][2]['x_mm'] = 1
    problems = collect_issues(config, data, artwork())
    assert summary(problems)['collision'] >= 2
    assert summary(problems)['safe_area'] >= 1
    logger = DiagnosticLogger(app_root)
    identity = background_id(artwork())
    assert logger.record(identity, problems) == len(problems)
    assert logger.record(identity, problems) == 0
    assert DiagnosticLogger(app_root).record(identity, problems) == 0
    events = [json.loads(line) for line in logger.path.read_text(encoding='utf-8').splitlines()]
    assert all(set(['background', 'element', 'severity', 'coordinates', 'code']) <= set(e) for e in events)
    assert all(value not in logger.path.read_text(encoding='utf-8') for value in data.values())


def switch(app, module):
    next(r for r in app.radio if r.label == 'Módulo').set_value(module).run()
    assert not app.exception and not app.error


def test_modular_ui_persistence_and_background_selection(app_root):
    paths = import_backgrounds(app_root, [('First.png', artwork()), ('Second.png', artwork('#FFFEFA'))])
    with patch('certificate_studio.editor.ROOT', app_root):
        app = AppTest.from_file(str(ROOT/'src/certificate_studio/ui.py'), default_timeout=30).run()
        assert not app.exception and not app.error
        assert not app.text_area  # background controls only
        next(s for s in app.selectbox if s.label == 'Biblioteca de backgrounds').select(paths[0]).run()
        switch(app, 'Diagramação')
        next(n for n in app.number_input if n.label == 'Y (mm)').set_value(27).run()
        switch(app, 'Templates')
        next(b for b in app.button if b.label == 'Salvar diagramação').click().run()
        assert not app.session_state['workspace'].dirty
        switch(app, 'Background')
        assert app.session_state['background'] == artwork()
        next(s for s in app.selectbox if s.label == 'Biblioteca de backgrounds').select(paths[1]).run()
        switch(app, 'Background')
        next(s for s in app.selectbox if s.label == 'Biblioteca de backgrounds').select(paths[0]).run()
        assert app.session_state['layout']['fields'][0]['y_mm'] == 27
        assert not app.exception and not app.error
        assert 'preview' not in app.session_state
        restored = AppTest.from_file(str(ROOT/'src/certificate_studio/ui.py'), default_timeout=30).run()
        next(s for s in restored.selectbox if s.label == 'Biblioteca de backgrounds').select(paths[0]).run()
        assert restored.session_state['layout']['fields'][0]['y_mm'] == 27
        assert not restored.session_state['workspace'].dirty
        switch(restored, 'Diagnóstico')
        next(n for n in restored.number_input if n.label == 'Contraste mínimo — textos pequenos').set_value(3.).run()
        assert restored.session_state['layout']['diagnostic_settings']['small_contrast'] == 3.
        assert restored.session_state['workspace'].dirty
        assert not restored.exception and not restored.error


def test_library_explicitly_overrides_old_manual_upload(app_root):
    paths = import_backgrounds(app_root, [('First.png', artwork())])
    with patch('certificate_studio.editor.ROOT', app_root):
        app = AppTest.from_file(str(ROOT/'src/certificate_studio/ui.py'), default_timeout=30).run()
        app.session_state['temporary_background'] = artwork('#FFFEFA')
        app.session_state['temporary_name'] = 'manual.png'
        next(r for r in app.radio if r.label == 'Origem do background').set_value('Upload temporário').run()
        assert app.session_state['background'] == artwork('#FFFEFA')
        next(r for r in app.radio if r.label == 'Origem do background').set_value('Biblioteca').run()
        next(s for s in app.selectbox if s.label == 'Biblioteca de backgrounds').select(paths[0]).run()
        assert app.session_state['background'] == artwork()
        switch(app, 'Tipografia')
        assert app.text_area
        switch(app, 'Background')
        assert app.session_state['background'] == artwork()

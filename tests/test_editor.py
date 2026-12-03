"""Editor adapters and interactive session checks, with real PDF rendering."""
from io import BytesIO
import json
from unittest.mock import patch

from PIL import Image
import pymupdf
import pytest
from streamlit.testing.v1 import AppTest

from certificate_studio.editor import (
    ROOT, editable_layout, generate_preview, load_layout, save_layout,
)
from certificate_studio.models import Template


@pytest.fixture
def editor_state():
    config = editable_layout(Template.load(ROOT / 'templates/early_childhood.json').config)
    data = json.loads((ROOT / 'examples/demo_data.json').read_text(encoding='utf-8'))
    return config, data


def test_layout_round_trip_and_independent_role(editor_state):
    config, data = editor_state
    role = config['fields'][-1]['role_style']
    role.update(x_mm=205, y_mm=191, width_mm=65, font='Helvetica-Bold',
                font_size=9, min_font_size=7, color='#FF0000', align='right')
    assert load_layout(save_layout(config)) == config
    preview = generate_preview(config, data)
    with pymupdf.open(stream=preview.pdf, filetype='pdf') as doc:
        for value in data.values():
            for line in value.splitlines():
                assert line in doc[0].get_text()
        spans = [s for block in doc[0].get_text('dict')['blocks'] if 'lines' in block
                 for line in block['lines'] for s in line['spans']]
        role_span = next(s for s in spans if s['text'] == data['role_3'])
        assert role_span['color'] == 0xFF0000
        assert 'Bold' in role_span['font']
    Image.open(BytesIO(preview.png)).verify()


@pytest.mark.parametrize('fmt', ['PNG', 'JPEG'])
def test_replace_and_remove_background(editor_state, fmt):
    config, data = editor_state
    art = BytesIO()
    Image.new('RGB', (600, 400), 'lightblue').save(art, format=fmt)
    for background in [art.getvalue(), None]:
        preview = generate_preview(config, data, background)
        with pymupdf.open(stream=preview.pdf, filetype='pdf') as doc:
            assert bool(doc[0].get_images()) == bool(background)
        assert bool(preview.notices) == bool(background)


def test_invalid_uploads_and_role_validation(editor_state):
    config, data = editor_state
    with pytest.raises(ValueError):
        load_layout(b'not json')
    config['fields'][-1]['role_style']['x_mm'] = 400
    with pytest.raises(ValueError, match='safe area'):
        save_layout(config)
    with pytest.raises(OSError):
        generate_preview(editor_state[0] | {'fields': editor_state[0]['fields'][:7]}, data, b'invalid image')


def test_ui_edit_preview_staleness_and_no_automatic_render(isolated_ui_workspace):
    app = AppTest.from_file(str(ROOT / 'src/certificate_studio/ui.py'), default_timeout=30)
    from certificate_studio.editor import generate_preview as real_generate
    with patch('certificate_studio.editor.generate_preview', wraps=real_generate) as generate:
        app.run()
        assert not app.exception
        assert app.session_state['workspace'].store.root == isolated_ui_workspace
        assert app.session_state['project_store'].path == isolated_ui_workspace / 'private/workspace.json'
        assert generate.call_count == 0
        next(r for r in app.radio if r.label == 'Módulo').set_value('Tipografia').run()
        next(s for s in app.selectbox if s.label == 'Elemento textual').select('recipient').run()
        app.text_area[0].set_value('João de Souza').run()
        assert generate.call_count == 0
        next(r for r in app.radio if r.label == 'Módulo').set_value('Exportação').run()
        next(b for b in app.button if b.label == 'Atualizar prévia').click().run()
        assert not app.exception and not app.error
        assert generate.call_count == 1
        preview = app.session_state['preview']
        with pymupdf.open(stream=preview.pdf, filetype='pdf') as doc:
            assert 'João de Souza' in doc[0].get_text()
        next(r for r in app.radio if r.label == 'Módulo').set_value('Tipografia').run()
        app.text_area[0].set_value('Maria Exemplo').run()
        assert generate.call_count == 1
        next(r for r in app.radio if r.label == 'Módulo').set_value('Exportação').run()
        assert any('pendentes' in warning.value for warning in app.warning)
        next(r for r in app.radio if r.label == 'Módulo').set_value('Assinaturas').run()
        next(s for s in app.selectbox if s.label == 'Elemento textual').select('role_3').run()
        assert not app.exception
        assert app.text_area[0].value == 'Diretora'
        next(n for n in app.number_input if n.label == 'X (mm)').set_value(400).run()
        next(r for r in app.radio if r.label == 'Módulo').set_value('Exportação').run()
        next(b for b in app.button if b.label == 'Atualizar prévia').click().run()
        assert app.error
        assert app.session_state['preview'].pdf == preview.pdf

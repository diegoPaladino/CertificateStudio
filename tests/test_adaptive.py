"""Synthetic artwork only; no school records or user artwork."""
from copy import deepcopy
from io import BytesIO
import json
from unittest.mock import patch

from PIL import Image, ImageDraw
import pytest
from streamlit.testing.v1 import AppTest

from certificate_studio.backgrounds import discover_backgrounds
from certificate_studio.core.adaptive import (
    analyze, adapt_layout, boxes, diagnostics, occupancy_preview, page_image,
)
from certificate_studio.editor import ROOT, editable_layout, load_layout, save_layout, generate_preview
from certificate_studio.models import Template


def art(color='white', decoration=False, size=(594, 420)):
    im = Image.new('RGB', size, color)
    if decoration:
        draw = ImageDraw.Draw(im)
        for y in range(0, 420, 4):
            draw.rectangle((0, y, 100, y+1), fill='black')
    buf = BytesIO()
    im.save(buf, format='PNG')
    return buf.getvalue()


@pytest.fixture
def content():
    config = editable_layout(Template.load(ROOT / 'templates/early_childhood.json').config)
    data = json.loads((ROOT / 'examples/demo_data.json').read_text(encoding='utf-8'))
    return config, data


def test_discovery_relative_sorted_and_refresh(tmp_path):
    assert discover_backgrounds(tmp_path) == ()
    folder = tmp_path / 'backgrounds'
    folder.mkdir()
    for name in ['z.JPEG', 'b.jpg', 'A.png', 'ignore.txt']:
        (folder / name).write_bytes(b'fixture')
    (folder / 'directory.png').mkdir()
    assert [p.as_posix() for p in discover_backgrounds(tmp_path)] == ['backgrounds/A.png', 'backgrounds/b.jpg', 'backgrounds/z.JPEG']
    (folder / 'c.PNG').write_bytes(b'fixture')
    assert len(discover_backgrounds(tmp_path)) == 4


def test_metrics_free_color_and_cache():
    image = art('lightblue', decoration=True)
    first = analyze(image)
    assert first is analyze(image)
    assert not first.free((0, 0, 40, 210))
    assert first.free((70, 20, 200, 150))
    assert any(c.saturation > .1 and not c.occupied for c in first.cells)
    assert any(c.edges > .1 and c.texture > .1 for c in first.cells)
    assert first != analyze(image, columns=30, rows=21)


def test_effective_contain_cover_and_aspect_ratio():
    image = art('red', size=(200, 200))
    contain = page_image(image, 'contain')
    cover = page_image(image, 'cover')
    assert contain.getpixel((0, 210)) == (255, 254, 250)
    assert contain.getpixel((297, 210)) == (255, 0, 0)
    assert cover.getpixel((0, 210)) == (255, 0, 0)
    # A circular shape remains circular after actual page transformation.
    im = Image.new('RGB', (200, 200), 'white')
    ImageDraw.Draw(im).ellipse((50, 50, 150, 150), fill='black')
    buf = BytesIO(); im.save(buf, format='PNG')
    for mode in ['contain', 'cover']:
        page = page_image(buf.getvalue(), mode)
        bbox = page.convert('L').point(lambda p: 255 if p < 100 else 0).getbbox()
        assert abs((bbox[2]-bbox[0])-(bbox[3]-bbox[1])) <= 1
    assert analyze(image, 'contain') != analyze(image, 'cover')


def test_adaptation_collision_signatures_persistence_and_render(content):
    config, data = content
    original = deepcopy(config)
    background = art(decoration=True)
    analysis = analyze(background)
    adapted = adapt_layout(config, data, analysis, ROOT / 'templates')
    assert config == original
    assert not diagnostics(adapted, data, analysis)
    signatures = [f for f in adapted['fields'] if f['type'] == 'signature']
    assert len({f['y_mm'] for f in signatures}) == 1
    x = [f['x_mm'] for f in signatures]
    assert x[1]-x[0] == pytest.approx(x[2]-x[1])
    assert all(analysis.free(box) for _, box, _ in boxes(adapted, data))
    assert [f['font_size'] for f in adapted['fields']] == [f['font_size'] for f in original['fields']]
    adapted['fields'][0]['y_mm'] += 1
    assert load_layout(save_layout(adapted)) == adapted
    preview = generate_preview(adapted, data, background)
    assert preview.pdf.startswith(b'%PDF')
    assert occupancy_preview(background, 'contain', analysis, adapted, data).startswith(b'\x89PNG')


def test_insufficient_space_contrast_and_collision(content):
    config, data = content
    before = deepcopy(config)
    for background in [art('black'), art(decoration=True)]:
        small = deepcopy(config)
        small['safe_area_mm'] = [20, 18, 35, 25]
        with pytest.raises(ValueError, match='insuficiente'):
            adapt_layout(small, data, analyze(background), ROOT / 'templates')
    with pytest.raises(ValueError, match='insuficiente'):
        adapt_layout(config, data, analyze(art('black')), ROOT / 'templates')
    assert config == before
    config['fields'][1]['y_mm'] = config['fields'][0]['y_mm']
    assert any('sobreposição' in n for n in diagnostics(config, data, analyze(art())))
    assert any('contraste' in n for n in diagnostics(config, data, analyze(art('black'))))


def test_ui_manual_edits_survive_library_refresh():
    app = AppTest.from_file(str(ROOT / 'src/certificate_studio/ui.py'), default_timeout=30).run()
    assert not app.exception
    next(r for r in app.radio if r.label == 'Módulo').set_value('Diagramação').run()
    next(n for n in app.number_input if n.label == 'X (mm)').set_value(30).run()
    manual = deepcopy(app.session_state['layout'])
    next(r for r in app.radio if r.label == 'Módulo').set_value('Background').run()
    next(b for b in app.button if b.label == 'Atualizar biblioteca de backgrounds').click().run()
    assert not app.exception
    assert app.session_state['layout'] == manual
    next(r for r in app.radio if r.label == 'Módulo').set_value('Diagramação').run()
    assert next(b for b in app.button if b.label == 'Adaptar diagramação ao background').disabled


def test_ui_explicit_adaptation_and_post_adaptation_edits(tmp_path):
    image = tmp_path / 'synthetic.png'
    image.write_bytes(art())
    with patch('certificate_studio.ui_panels.discover_backgrounds', return_value=(image,)):
        app = AppTest.from_file(str(ROOT / 'src/certificate_studio/ui.py'), default_timeout=30).run()
        original = deepcopy(app.session_state['layout'])
        next(s for s in app.selectbox if s.label == 'Biblioteca de backgrounds').select(image).run()
        assert app.session_state['layout'] != original  # initial proposal for a new background
        next(r for r in app.radio if r.label == 'Módulo').set_value('Diagramação').run()
        next(b for b in app.button if b.label == 'Adaptar diagramação ao background').click().run()
        assert not app.exception and not app.error
        assert app.session_state['layout'] != original
        next(n for n in app.number_input if n.label == 'Y (mm)').set_value(30).run()
        assert app.session_state['layout']['fields'][0]['y_mm'] == 30
        next(r for r in app.radio if r.label == 'Módulo').set_value('Background').run()
        next(b for b in app.button if b.label == 'Atualizar biblioteca de backgrounds').click().run()
        assert app.session_state['layout']['fields'][0]['y_mm'] == 30

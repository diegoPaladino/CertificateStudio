"""Synthetic composition acceptance: shared order, history and visible Premium UI."""
from copy import deepcopy
from io import BytesIO
import json
from unittest.mock import patch
import pymupdf
import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest
from certificate_studio.editor import ROOT, editable_layout
from certificate_studio.models import Template
from certificate_studio.ornamental import premium
from certificate_studio.history import History
from certificate_studio.composition import (import_asset, add_asset, reorder, layer_keys,
    duplicate_asset, delete_asset, decorative_image)
from certificate_studio.persistence import diagram_only, LayoutStore
from certificate_studio.visual_editor import build_scene, move_element, apply_event, scene_revision
from certificate_studio.core.renderer import render
from certificate_studio.ornamental import preview_photo_data, photo_data
from certificate_studio.roster import Roster


@pytest.fixture
def composition(tmp_path):
    config = editable_layout(Template.load(ROOT/'templates/early_childhood.json').config)
    data = json.loads((ROOT/'examples/demo_data.json').read_text(encoding='utf-8'))
    (tmp_path/'templates').mkdir()
    stream = BytesIO()
    Image.new('RGBA',(80,40),'#ed231aff').save(stream,format='PNG')
    identity = import_asset(tmp_path,stream.getvalue())
    return tmp_path,config,data,identity


def test_history_limit_redo_privacy_and_isolation(composition):
    _,config,_,_=composition
    h=History()
    for n in range(61):
        config['fields'][0]['y_mm']=n
        config['recipient']='must not enter history'
        h.record('a',config,{'synthetic-id':{'radius':n}})
    assert len(h.layouts['a'][0]) == 51
    previous,effects=h.restore('a',-1)
    assert previous['fields'][0]['y_mm']==59 and effects['synthetic-id']['radius']==59
    assert 'recipient' not in previous
    assert h.available('a',1)
    h.record('b',config)
    assert not h.available('b',-1) and h.available('a',1)
    previous['fields'][0]['y_mm']=4
    h.record('a',previous,effects)
    assert not h.available('a',1)
    h.record('a',previous,effects)
    assert len(h.layouts['a'][0])==51


def test_asset_identity_properties_persistence_and_lock(composition):
    root,config,data,identity=composition
    key=add_asset(config,root,identity)
    item=config['decorative_layers'][0]
    assert item['width_mm']/item['height_mm']==2
    item.update(rotation=90,opacity=.5)
    image=decorative_image(root,item)
    assert image.size==(40,80) and image.getpixel((10,10))[3]==128
    moved=move_element(config,data,key,10,10,root/'templates')
    assert moved['decorative_layers'][0]['x_mm']==item['x_mm']+10
    copied=duplicate_asset(config,key)
    reorder(config,key,'front')
    assert layer_keys(config)[-1]==key
    reorder(config,key,'back')
    assert layer_keys(config)[0]==key
    store=LayoutStore(root)
    store.save('a'*64,config)
    assert store.load('a'*64)==diagram_only(config)
    config['decorative_layers'][0]['locked']=True
    with pytest.raises(ValueError,match='locked'):
        move_element(config,data,key,1,0,root/'templates')
    with pytest.raises(ValueError):
        delete_asset(config,key)
    delete_asset(config,copied)
    assert copied not in layer_keys(config)
    with pytest.raises(ValueError):
        move_element(moved,data,key,400,0,root/'templates')


def test_shared_scene_pdf_order_and_delete_event(composition):
    root,config,data,identity=composition
    a=add_asset(config,root,identity)
    stream=BytesIO()
    Image.new('RGBA',(80,40),'blue').save(stream,format='PNG')
    b=add_asset(config,root,import_asset(root,stream.getvalue()))
    for key in (a,b):
        item=next(d for d in config['decorative_layers'] if d['key']==key)
        item.update(x_mm=100,y_mm=130,width_mm=40,height_mm=20)
    for front,expected in [(a,(237,35,26)),(b,(0,0,255))]:
        reorder(config,front,'front')
        scene=build_scene(config,data,None,'none',front,root/'templates')
        assert [g['key'] for g in scene['groups']]==layer_keys(config)
        pdf,png=render(Template.from_config(config,root/'templates'),data,root/f'{front}.pdf')
        with pymupdf.open(pdf) as doc:
            assert 'CERTIFICADO' in doc[0].get_text()
            pix=doc[0].get_pixmap(matrix=pymupdf.Matrix(1,1))
            assert pix.pixel(round(120*72/25.4),round(140*72/25.4))==expected
        assert png.exists()
    updated,selected=apply_event(config,data,dict(selected=b,action='delete',revision=scene_revision(config,data,'none')),
                                  scene_revision(config,data,'none'),root/'templates')
    assert b not in layer_keys(updated) and selected==config['fields'][0]['key']


def test_visible_premium_switch_placeholders_undo_and_lean(composition):
    root,config,data,_=composition
    (root/'examples').mkdir()
    (root/'templates/early_childhood.json').write_text(json.dumps(config),encoding='utf-8')
    (root/'examples/demo_data.json').write_text(json.dumps(data),encoding='utf-8')
    scenes=[]
    with patch('certificate_studio.ui.ROOT',root), \
         patch('certificate_studio.ui.component',return_value=lambda **kwargs:scenes.append(kwargs['data'])), \
         patch('certificate_studio.ui.generate_preview') as renderer:
        app=AppTest.from_string('from certificate_studio.ui import main\nmain()',default_timeout=30).run()
        assert not app.exception and not app.error
        next(s for s in app.selectbox if s.label=='Composição visual').select('Ornamental Premium').run()
        assert not app.exception and not app.error
        assert len([g for g in scenes[-1]['groups'] if g.get('placeholder')])==3
        next(b for b in app.button if b.label=='Desfazer').click().run()
        assert not app.session_state['layout'].get('photo_layers')
        next(b for b in app.button if b.label=='Refazer').click().run()
        assert len(app.session_state['layout']['photo_layers'])==3
        next(s for s in app.selectbox if s.label=='Composição visual').select('Lean').run()
        assert not app.session_state['layout'].get('photo_layers')
        assert not app.exception and not app.error and not renderer.called


def test_invalid_assets_and_order_rejected(composition):
    root,config,_,identity=composition
    with pytest.raises(Exception):
        import_asset(root,b'not a PNG')
    add_asset(config,root,identity)
    config['layer_order']=['background']
    with pytest.raises(ValueError,match='layer order'):
        Template.from_config(config,root/'templates')


def test_partial_photos_keep_slots_but_export_remains_strict(composition):
    root,config,data,identity=composition
    roster=Roster.create('Synthetic','2030')
    a=roster.add('A')
    b=roster.add('B')
    lead=roster.add('Teacher','lead')
    folder=root/'imagens-dos-alunos'
    folder.mkdir()
    Image.new('RGBA',(80,100),'red').save(folder/'A.png')
    a.photo='imagens-dos-alunos/A.png'
    config=premium(config)
    assets=preview_photo_data(root,roster,a,config)
    assert set(assets)=={'portrait','gallery'}
    data['_photos']=assets
    scene=build_scene(config,data,None,'none','portrait',root/'templates')
    assert next(g for g in scene['groups'] if g['key']=='faculty')['placeholder']
    with pytest.raises(ValueError,match='Missing photographs'):
        photo_data(root,roster,a,config)
    with pytest.raises(ValueError,match='Only decorative'):
        delete_asset(config,'recipient')


def test_ornament_sidebar_actions_and_template_toolbar(composition):
    root,config,data,_=composition
    (root/'examples').mkdir()
    (root/'templates/early_childhood.json').write_text(json.dumps(config),encoding='utf-8')
    (root/'examples/demo_data.json').write_text(json.dumps(data),encoding='utf-8')
    with patch('certificate_studio.ui.ROOT',root), \
         patch('certificate_studio.ui.component',return_value=lambda **kwargs:None), \
         patch('certificate_studio.ui.generate_preview') as renderer:
        app=AppTest.from_string('from certificate_studio.ui import main\nmain()',default_timeout=30).run()
        app.radio[0].set_value('Ornamentos').run()
        next(b for b in app.button if b.label=='Inserir objeto').click().run()
        assert not app.exception and not app.error
        first=app.session_state['selected']
        next(b for b in app.button if b.label=='Duplicar ornamento').click().run()
        second=app.session_state['selected']
        assert first!=second
        assert next(s for s in app.selectbox if s.label=='Ornamento selecionado').value==second
        next(c for c in app.checkbox if c.label=='Bloqueado').check().run()
        assert next(b for b in app.button if b.label=='Excluir ornamento').disabled
        next(b for b in app.button if b.label=='Desfazer').click().run()
        assert not next(b for b in app.button if b.label=='Excluir ornamento').disabled
        next(b for b in app.button if b.label=='Excluir ornamento').click().run()
        assert len(app.session_state['layout']['decorative_layers'])==1
        app.radio[0].set_value('Camadas').run()
        next(b for b in app.button if b.label=='Trazer para frente').click().run()
        assert not app.exception and not app.error
        app.radio[0].set_value('Templates').run()
        assert not app.exception and not app.error and not renderer.called

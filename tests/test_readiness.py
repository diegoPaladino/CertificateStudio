"""Production readiness acceptance uses synthetic names, images and local ledgers."""
from copy import deepcopy
from io import BytesIO
import json
from unittest.mock import patch
import pymupdf
import pytest
from PIL import Image, ImageDraw
from streamlit.testing.v1 import AppTest
from certificate_studio.editor import ROOT, editable_layout
from certificate_studio.models import Template
from certificate_studio.roster import (Roster, import_names, discover, associate,
                                      association_summary, file_hash)
from certificate_studio.ornamental import (premium, gallery_proposal, grid, photo_data,
                                          preview_photo_data, overlaps)
from certificate_studio.core.adaptive import boxes
from certificate_studio.core.renderer import render
from certificate_studio.photos import PhotoStyle, process
from certificate_studio.production import Production
from certificate_studio.visual_editor import build_scene


@pytest.fixture
def base():
    config=editable_layout(Template.load(ROOT/'templates/early_childhood.json').config)
    data=json.loads((ROOT/'examples/demo_data.json').read_text(encoding='utf-8'))
    return config,data


@pytest.mark.parametrize('content,extension',[
    ('Ana\nBia\n','.txt'),
    ('\ufeff Ana \n Bia \n','.txt'),
    (' Ana , student \n Bia , support \n Titular , lead \n','.txt'),
    ('\ufeff name , role \n Ana , student \n Titular , lead \n','.csv'),
    ('name,role\nAna,student\nTitular,lead\n','.csv'),
    ('name;role\n Ana ; student \n Titular ; lead \n','.csv'),
])
def test_roster_formats_idempotence_and_stable_associations(tmp_path,content,extension):
    roster=Roster.create('Synthetic','2030')
    a=roster.add('Ana')
    a.photo='imagens-dos-alunos/confirmed.png'
    entries=import_names(content.encode('utf-8'),extension)
    roster.import_entries(entries)
    snapshot=deepcopy(roster)
    assert roster.import_entries(entries)==0
    assert roster==snapshot and roster.people[0].id==a.id and roster.people[0].photo==a.photo
    roster.save(tmp_path)
    assert Roster.load(tmp_path)==snapshot


@pytest.mark.parametrize('content,extension',[
    ('Ana,student\nBia,invalid','.txt'),('Ana,student\nAna,lead','.txt'),
    ('name,role\nAna,student\nBia,teacher','.csv'),
    ('name,role\nAna,student\n,lead','.csv'),
    ('name,role\nAna,student,extra','.csv'),('', '.txt'),
])
def test_invalid_import_is_atomic(content,extension):
    roster=Roster.create('Synthetic','2030')
    roster.add('Existing')
    before=deepcopy(roster)
    with pytest.raises(ValueError):
        roster.import_entries(import_names(content.encode(),extension))
    assert roster==before
    with pytest.raises(ValueError):
        roster.import_entries([('New','student'),('Existing','lead')])
    assert roster==before


def test_confirmed_correction_deletion_and_issued_record_protection(tmp_path,base):
    config,data=base
    roster=Roster.create('Synthetic','2030')
    a=roster.add('A')
    b=roster.add('B')
    roster.add('Teacher','lead')
    with pytest.raises(ValueError,match='confirmation'):
        roster.remove(b.id)
    roster.correct(b.id,'Corrected','support',confirmed=True)
    assert b.name=='Corrected' and b.role=='support'
    service=Production(tmp_path)
    try:
        service.generate(roster,a,Template.from_config(config,ROOT/'templates'),data)
        protected=service.protected_ids(roster)
        assert a.id in protected
        with pytest.raises(ValueError,match='issued'):
            roster.remove(a.id,confirmed=True,protected=protected)
        with pytest.raises(ValueError,match='issued'):
            roster.correct(a.id,'Changed',confirmed=True,protected=protected)
        roster.remove(b.id,confirmed=True,protected=protected)
        assert b not in roster.people and len(service.report(roster))==1
    finally:
        service.close()


@pytest.fixture
def classroom(tmp_path,base):
    roster=Roster.create('Synthetic class','2030')
    folder=tmp_path/'imagens-dos-alunos'
    folder.mkdir()
    entries=[(f'Student {i:02d}','student') for i in reversed(range(26))]
    entries += [('Lead teacher','lead'),('Support teacher','support')]
    for index,(name,role) in enumerate(entries):
        roster.add(name,role)
        image=Image.new('RGBA',(90,120),'#DDE9F1')
        draw=ImageDraw.Draw(image)
        draw.ellipse((25,12,65,52),fill='#9DB5C7')
        draw.rectangle((15,60,75,120),fill=['#176A70','#99702E','#5174A1'][index%3])
        image.save(folder/f'{name}.png')
    associate(roster,discover(tmp_path))
    config=premium(base[0],count=27)
    for layer in config['photo_layers']:
        layer['style']=dict(width=120,height=150,radius=6,contours=[[1,'#FFFFFF']],shadow=0)
    return tmp_path,roster,config,base[1]


@pytest.mark.parametrize('students,supports',[(1,0),(8,2),(24,0),(26,1),(26,3),(35,2),(44,4)])
def test_proposal_counts_and_legacy_capacity(base,students,supports):
    count=students+supports
    config=premium(base[0],count=count)
    gallery=config['photo_layers'][-1]
    cells=grid(gallery,count)
    assert len(cells)==count and all(min(w,h)>=12-.00001 for x,y,w,h in cells)
    assert max(y+h for x,y,w,h in cells)<=gallery['height_mm']+.001
    if count==27:
        assert gallery['columns']==9 and len({round(y,5) for x,y,w,h in cells})==3
    assert grid(config['photo_layers'][1],1)==[(0,0,43,53)]
    legacy=premium(base[0])
    with pytest.raises(ValueError,match='Too many photographs'):
        grid(legacy['photo_layers'][-1],25)
    before=deepcopy(legacy)
    proposal=gallery_proposal(legacy,count)
    assert legacy==before and proposal['fields']==legacy['fields']
    with pytest.raises(ValueError):
        gallery_proposal(legacy,1000)


def test_real_pdf_27_gallery_two_full_portraits_and_no_collisions(classroom):
    root,roster,config,data=classroom
    assert len(roster.students)==26
    data['_photos']=photo_data(root,roster,roster.students[0],config)
    again=photo_data(root,roster,roster.students[-1],config)
    assert data['_photos']['gallery']==again['gallery']
    assert data['_photos']['faculty']==again['faculty']
    for layer in config['photo_layers']:
        rect=tuple(layer[k] for k in ('x_mm','y_mm','width_mm','height_mm'))
        assert not any(overlaps(rect,box) for _,box,_ in boxes(config,data))
    pdf,png=render(Template.from_config(config,ROOT/'templates'),data,root/'demonstration.pdf')
    with pymupdf.open(pdf) as document:
        assert len(document[0].get_images())==3 and document[0].get_text().strip()
        faculty=next(info['bbox'] for info in document[0].get_image_info() if abs(info['bbox'][0]*25.4/72-234)<.01)
        assert (faculty[2]-faculty[0])*25.4/72==pytest.approx(43,abs=.01)
        assert (faculty[3]-faculty[1])*25.4/72==pytest.approx(53,abs=.01)
    assert png.exists()
    # Faculty and support order stays explicit, with every student included.
    captured=[]
    with patch('certificate_studio.ornamental.layer_asset',side_effect=lambda root,layer,people,cache,adjustments:captured.append((layer['kind'],[p.id for p in people])) or root/'synthetic.png'):
        photo_data(root,roster,roster.students[0],config)
    gallery=next(ids for kind,ids in captured if kind=='gallery')
    assert gallery==[p.id for p in roster.students]+[next(p.id for p in roster.people if p.role=='support')]


def test_partial_preview_isolates_region_and_exposes_missing_slots(classroom):
    root,roster,config,data=classroom
    legacy=deepcopy(config)
    legacy['photo_layers'][-1].update(height_mm=48,cell_width_mm=18,cell_height_mm=22,columns=12)
    errors=[]
    assets=preview_photo_data(root,roster,roster.students[0],legacy,errors=errors)
    assert set(assets)=={'portrait','faculty'} and errors==['gallery']
    for person in roster.people:
        person.photo=None
    data['_photo_counts']={'portrait':1,'faculty':1,'gallery':27}
    scene=build_scene(config,data,None,'none','gallery',ROOT/'templates')
    gallery=next(g for g in scene['groups'] if g['key']=='gallery')
    assert len(gallery['slots'])==27
    faculty=next(g for g in scene['groups'] if g['key']=='faculty')
    assert faculty['slots']==[[234,20,43,53]]


def test_associations_survive_restart_and_manual_ambiguity_resolution(classroom):
    root,roster,config,data=classroom
    paths=discover(root)
    assert association_summary(roster,paths)['associated']==28
    roster.save(root)
    loaded=Roster.load(root)
    assert loaded==roster
    first=loaded.students[0]
    duplicate=root/first.photo
    Image.open(duplicate).save(duplicate.with_suffix('.jpg'),format='PNG')
    first.photo=None
    assert associate(loaded,discover(root))[first.id]=='ambiguous'
    first.photo=next(p.photo for p in roster.students if p.id==first.id)
    assert first.id not in associate(loaded,discover(root))
    loaded.save(root)
    assert Roster.load(root).people==loaded.people


def test_silhouette_and_scoped_styles_preserve_original(classroom):
    root,roster,config,data=classroom
    source=root/'cutout.png'
    image=Image.new('RGBA',(40,100))
    ImageDraw.Draw(image).polygon([(0,0),(39,0),(20,99)],fill='red')
    image.save(source)
    before=file_hash(source)
    output=process(source,root/'cache',PhotoStyle(width=100,height=100,preserve_alpha=True,radius=45,contours=(),shadow=0))
    with Image.open(output) as processed:
        assert processed.getpixel((30,0))[3]>200  # top silhouette tip survives; no rounded rectangle mask
        assert processed.getpixel((0,0))[3]==0
        assert processed.getbbox()[3]==100
    assert file_hash(source)==before
    person=roster.students[0]
    original=photo_data(root,roster,person,config)
    scoped=photo_data(root,roster,person,config,{person.id:{'miniature':{'radius':0,'contours':[]}}})
    assert original['portrait']==scoped['portrait'] and original['gallery']!=scoped['gallery']


def test_pending_batch_excludes_issued_and_printed_from_consolidation(tmp_path,base):
    config,data=base
    roster=Roster.create('Synthetic','2030')
    students=[roster.add(f'Unique {i}') for i in range(3)]
    roster.add('Teacher','lead')
    template=Template.from_config(config,ROOT/'templates')
    service=Production(tmp_path)
    try:
        first=service.batch(roster,students[:2],template,data)
        assert all(row['outcome']=='generated' for row in first)
        service.confirm_printed(first[0]['record']['id'])
        result=service.batch(roster,students,template,data,pending_only=True)
        assert [row['outcome'] for row in result]==['ignored','ignored','generated']
        path=service.consolidate(result,tmp_path/'pending.pdf')
        with pymupdf.open(path) as document:
            assert len(document)==1
            assert students[2].name in document[0].get_text()
            assert all(p.name not in document[0].get_text() for p in students[:2])
        assert all(row['outcome']=='reused' for row in service.batch(roster,students,template,data))
        skipped=service.batch(roster,students,template,data,pending_only=True)
        with pytest.raises(ValueError,match='No successful'):
            service.consolidate(skipped,tmp_path/'empty.pdf')
        assert len(service.report(roster))==3
    finally:
        service.close()


def test_ui_explicit_gallery_proposal_and_persistent_association(classroom):
    root,roster,config,data=classroom
    (root/'templates').mkdir()
    (root/'examples').mkdir()
    config['photo_layers'][-1].update(y_mm=121,height_mm=48,cell_width_mm=18,cell_height_mm=22,columns=12)
    (root/'templates/early_childhood.json').write_text(json.dumps(config),encoding='utf-8')
    (root/'examples/demo_data.json').write_text(json.dumps(data),encoding='utf-8')
    roster.save(root)
    with patch('certificate_studio.ui.ROOT',root),patch('certificate_studio.ui.component',return_value=lambda **kwargs:None):
        app=AppTest.from_string('from certificate_studio.ui import main\nmain()',default_timeout=30).run()
        app.radio[0].set_value('Fotografias e efeitos').run()
        assert not app.exception and not app.error
        assert app.session_state['layout']['photo_layers'][-1]['columns']==12
        assert set(app.session_state['data']['_photos'])=={'portrait','faculty'}
        button=next(b for b in app.button if b.label=='Aplicar nova proposta de galeria')
        assert button.disabled
        next(c for c in app.checkbox if c.label.startswith('Confirmo substituir')).check().run()
        next(b for b in app.button if b.label=='Aplicar nova proposta de galeria').click().run()
        assert not app.exception and not app.error
        assert app.session_state['layout']['photo_layers'][-1]['columns']==9
        assert set(app.session_state['data']['_photos'])=={'portrait','faculty','gallery'}
        assert app.session_state['layout']['fields']==config['fields']
        app.radio[0].set_value('Alunos e equipe').run()
        next(b for b in app.button if b.label=='Associar nomes inequívocos').click().run()
        assert Roster.load(root)==roster
        assert not app.exception and not app.error


def test_ui_new_pending_batch_invalidates_previous_download(tmp_path,base):
    config,data=base
    (tmp_path/'templates').mkdir()
    (tmp_path/'examples').mkdir()
    (tmp_path/'templates/early_childhood.json').write_text(json.dumps(config),encoding='utf-8')
    (tmp_path/'examples/demo_data.json').write_text(json.dumps(data),encoding='utf-8')
    roster=Roster.create('Synthetic','2030')
    student=roster.add('Only student')
    roster.add('Teacher','lead')
    roster.save(tmp_path)
    service=Production(tmp_path)
    try:
        service.generate(roster,student,Template.from_config(config,ROOT/'templates'),data)
    finally:
        service.close()
    with patch('certificate_studio.ui.ROOT',tmp_path),patch('certificate_studio.ui.component',return_value=lambda **kwargs:None):
        app=AppTest.from_string('from certificate_studio.ui import main\nmain()',default_timeout=30).run()
        app.radio[0].set_value('Produção').run()
        app.session_state['consolidated_pdf']=b'old synthetic download'
        next(s for s in app.selectbox if s.label=='Escopo').select('Somente pendentes').run()
        next(b for b in app.button if b.label=='Gerar certificados').click().run()
        assert 'consolidated_pdf' not in app.session_state
        assert app.session_state['batch_results'][0]['outcome']=='ignored'
        assert next(b for b in app.button if b.label=='Exportar PDF consolidado').disabled
        assert not app.exception and not app.error

"""Synthetic-only photo composition and production acceptance tests."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
from unittest.mock import patch
import pymupdf
import pytest
from PIL import Image
from certificate_studio.editor import ROOT, editable_layout
from certificate_studio.models import Template
from certificate_studio.roster import Roster, associate, normalize, discover, import_names, import_photos
from certificate_studio.photos import PhotoStyle, process
from certificate_studio.ornamental import premium, grid, photo_data
from certificate_studio.persistence import diagram_only, LayoutStore
from certificate_studio.production import Production
from certificate_studio.visual_editor import move_element, build_scene


@pytest.fixture
def setup(tmp_path):
    roster = Roster.create('Synthetic class', '2030')
    folder = tmp_path/'imagens-dos-alunos'
    folder.mkdir()
    for name,role,color in [('Student A','student','red'),('Student B','student','blue'),('Teacher X','lead','green')]:
        person = roster.add(name, role)
        path = folder/f'{name}.png'
        Image.new('RGBA',(90,120),color).save(path)
    associate(roster,discover(tmp_path))
    config = premium(editable_layout(Template.load(ROOT/'templates/early_childhood.json').config))
    data = json.loads((ROOT/'examples/demo_data.json').read_text(encoding='utf-8'))
    return tmp_path, roster, config, data


def test_roster_matching_roles_and_roundtrip(setup):
    root,roster,_,_ = setup
    assert len(roster.students)==2
    assert normalize('  Ána  DE Sá ')== 'ana de sa'
    roster.validate()
    roster.save(root)
    assert Roster.load(root)==roster
    assert all(p.role=='student' for p in roster.students)


def test_ambiguous_duplicate_and_missing():
    roster = Roster.create('A','2030')
    a=roster.add('Ána')
    assert associate(roster,['Ana.png','ana.jpg'])[a.id]=='ambiguous'
    assert a.photo is None
    b=roster.add('Ana')
    c=roster.add('Missing')
    assert associate(roster,['Ana.png'])=={a.id:'duplicate',b.id:'duplicate',c.id:'missing'}
    with pytest.raises(ValueError):
        roster.validate()


def test_imports_and_preserve_originals(tmp_path):
    stream=BytesIO()
    Image.new('RGB',(20,20),'red').save(stream,format='PNG')
    import_photos(tmp_path,[('Test.png',stream.getvalue())])
    assert discover(tmp_path)==['imagens-dos-alunos/Test.png']
    with pytest.raises(ValueError):
        import_photos(tmp_path,[('Test.png',b'invalid')])
    assert import_names(b'name,role\nA,student\nT,lead\n','.csv')==[('A','student'),('T','lead')]
    assert import_names(b'A\nB\n','.txt')==[('A','student'),('B','student')]


@pytest.mark.parametrize('count',[1,2,12,13,24])
def test_gallery_fixed_legible_centered(setup,count):
    layer=setup[2]['photo_layers'][-1]
    cells=grid(layer,count)
    assert len(cells)==count
    last_y=cells[-1][1]
    last=[r for r in cells if r[1]==last_y]
    assert last[0][0]==pytest.approx(layer['width_mm']-last[-1][0]-last[-1][2])
    with pytest.raises(ValueError):
        grid(layer,1000)


def test_cache_alpha_invalidation_and_corruption(setup):
    root,roster,_,_=setup
    source=root/roster.students[0].photo
    first=process(source,root/'private/cache')
    timestamp=first.stat().st_mtime_ns
    assert process(source,root/'private/cache')==first
    assert first.stat().st_mtime_ns==timestamp
    first.with_suffix('.json').write_text('{broken', encoding='utf-8')
    assert process(source,root/'private/cache') == first
    with Image.open(first) as image:
        assert image.mode=='RGBA' and image.getpixel((0,0))[3]==0
    assert process(source,root/'private/cache',PhotoStyle(scale=2))!=first
    first.write_bytes(b'bad')
    assert process(source,root/'private/cache')==first
    with Image.open(first) as image:
        image.verify()
    Image.new('RGB',(80,80),'yellow').save(source)
    assert process(source,root/'private/cache')!=first
    with pytest.raises(ValueError):
        process(source,root/'private/cache',PhotoStyle(remove_background=True))


def test_layer_persistence_editor_and_private_content(setup):
    root,roster,config,data=setup
    config['recipient']='SECRET'
    clean=diagram_only(config)
    assert 'SECRET' not in json.dumps(clean)
    store=LayoutStore(root)
    store.save('a'*64,config)
    assert store.load('a'*64)['photo_layers']==config['photo_layers']
    moved=move_element(config,data,'portrait',1,0,ROOT/'templates')
    assert moved['photo_layers'][0]['x_mm']==21
    with pytest.raises(ValueError):
        move_element(config,data,'portrait',-100,0,ROOT/'templates')
    data['_photos']=photo_data(root,roster,roster.students[0],config)
    scene=build_scene(config,data,None,'none','portrait',ROOT/'templates')
    assert scene['groups'][0]['image'].startswith('data:image/png;base64,')


def test_batch_pdf_reuse_revisions_print_and_consolidation(setup):
    root,roster,config,data=setup
    template=Template.from_config(config,ROOT/'templates')
    service=Production(root)
    try:
        first=service.batch(roster,[*roster.students,roster.students[0]],template,data)
        assert len(first)==2 and all('record' in item for item in first), first
        assert all(item['reused'] for item in service.batch(roster,roster.students,template,data))
        selected_content = {**data, 'recipient':'Another selected recipient', '_photos':{'portrait':'temporary-cache-path'}}
        assert service.state(roster,roster.students[0],template,selected_content)[0]=='generated'
        path=service.consolidate(first,root/'output/consolidated.pdf')
        with pymupdf.open(path) as doc:
            assert len(doc)==2
            assert roster.students[0].name in doc[0].get_text()
            assert len(doc[0].get_images())==3
        galleries=[]
        for student in roster.students:
            galleries.append(photo_data(root,roster,student,config)['gallery'])
        assert galleries[0]==galleries[1]
        service.confirm_printed(first[0]['record']['id'])
        assert service.state(roster,roster.students[0],template,data)[0]=='printed'
        changed={**data,'title':'Changed'}
        assert service.state(roster,roster.students[0],template,changed)[0]=='review'
        with pytest.raises(ValueError,match='review'):
            service.generate(roster,roster.students[0],template,changed)
        row,reused=service.generate(roster,roster.students[0],template,changed,reissue=True)
        assert row['revision']==2 and not reused
        assert len(service.report(roster))==3
        assert service.db.execute('SELECT count(*) FROM events').fetchone()[0]==4
    finally:
        service.close()


def test_partial_failure_resume_and_integrity(setup):
    root,roster,config,data=setup
    service=Production(root)
    template=Template.from_config(config,ROOT/'templates')
    import certificate_studio.production as module
    original=module.render
    calls=[]
    def fail_once(*args,**kwargs):
        calls.append(1)
        if len(calls)==1:
            raise ValueError('synthetic failure')
        return original(*args,**kwargs)
    try:
        with patch.object(module,'render',side_effect=fail_once):
            results=service.batch(roster,roster.students,template,data)
        assert 'error' in results[0] and 'record' in results[1]
        retried=service.batch(roster,roster.students,template,data,pending_only=True)
        assert all('record' in row for row in retried)
        assert retried[1]['reused']
        path=root/retried[0]['record']['path']
        path.write_bytes(b'broken')
        assert service.state(roster,roster.students[0],template,data)[0]=='invalid'
        with pytest.raises(ValueError):
            service.consolidate(retried,root/'output/bad.pdf')
    finally:
        service.close()


def test_reject_photo_text_overlap(setup):
    root,roster,config,data=setup
    config['photo_layers'][0]['y_mm']=85
    config['photo_layers'][0]['height_mm']=25
    service=Production(root)
    try:
        with pytest.raises(ValueError,match='overlap'):
            service.generate(roster,roster.students[0],Template.from_config(config,ROOT/'templates'),data)
        assert not service.report(roster)
    finally:
        service.close()


def test_lean_still_works(setup):
    root,roster,_,data=setup
    service=Production(root)
    template=Template.load(ROOT/'templates/early_childhood.json')
    try:
        row,reused=service.generate(roster,roster.students[0],template,data)
        assert not reused
        with pymupdf.open(root/row['path']) as doc:
            assert roster.students[0].name in doc[0].get_text()
    finally:
        service.close()


def test_photo_modules_ui_and_drag_without_pdf(setup):
    from streamlit.testing.v1 import AppTest
    from certificate_studio.persistence import LayoutSession
    from certificate_studio.visual_editor import scene_revision
    root,roster,config,data=setup
    (root/'templates').mkdir()
    (root/'examples').mkdir()
    (root/'templates/early_childhood.json').write_text(json.dumps(config),encoding='utf-8')
    (root/'examples/demo_data.json').write_text(json.dumps(data),encoding='utf-8')
    roster.save(root)
    source = '''
import streamlit as st
from certificate_studio.ui import main, handle_visual_event
def release():
    st.session_state.visual_editor = {'edit':st.session_state.pending_release}
    handle_visual_event()
st.button('Synthetic release',on_click=release)
main()
'''
    with patch('certificate_studio.ui.ROOT',root), \
         patch('certificate_studio.ui.component',return_value=lambda **kwargs:None), \
         patch('certificate_studio.ui.generate_preview') as renderer:
        app=AppTest.from_string(source,default_timeout=30).run()
        app.radio[0].set_value('Alunos e equipe').run()
        assert not app.exception and not app.error
        assert app.session_state['honoree']==roster.students[0].id
        app.radio[0].set_value('Fotografias e efeitos').run()
        assert not app.exception and not app.error
        before=deepcopy(app.session_state['layout'])
        app.session_state['pending_release']={'selected':'portrait','dx':1,'dy':0,
            'revision':scene_revision(before,app.session_state['data'],'none')}
        next(b for b in app.button if b.label=='Synthetic release').click().run()
        assert not app.exception and not app.error
        assert app.session_state['layout']['photo_layers'][0]['x_mm']==21
        assert app.session_state['honoree']==roster.students[0].id
        assert not renderer.called
        app.radio[0].set_value('Produção').run()
        assert not app.exception and not app.error
        next(b for b in app.button if b.label=='Gerar certificados').click().run()
        assert not app.exception and not app.error
        assert 'record' in app.session_state['batch_results'][0]
        app.radio[0].set_value('Exportação').run()
        assert not app.exception and not app.error
        assert '_photos' in app.session_state['data']
        assert not renderer.called


@pytest.mark.parametrize('support_count', [0, 1, 3, 11])
def test_faculty_placement_and_total_gallery_geometry(setup, support_count):
    root, roster, config, _ = setup
    # Insert support teachers in reverse alphabetical order deliberately.
    for index in reversed(range(support_count)):
        person = roster.add(f'Support {index:02d}', 'support')
        person.photo = f'imagens-dos-alunos/Support {index:02d}.png'
    roster.people.reverse()
    captured = []
    def capture(root, layer, people, cache, adjustments):
        captured.append((layer['kind'], [p.id for p in people], grid(layer, len(people))))
        return Path('synthetic-region.png')
    with patch('certificate_studio.ornamental.layer_asset', side_effect=capture):
        for student in roster.students:
            photo_data(root, roster, student, config)
    first, second = captured[:3], captured[3:]
    regions = {kind: (ids, positions) for kind, ids, positions in first}
    lead = next(p for p in roster.people if p.role == 'lead')
    support = sorted((p for p in roster.people if p.role == 'support'), key=lambda p: normalize(p.name))
    expected = [p.id for p in [*roster.students, *support]]
    assert regions['portrait'][0] == [roster.students[0].id]
    assert regions['faculty'][0] == [lead.id]
    assert regions['gallery'][0] == expected
    assert len(regions['gallery'][1]) == 2 + support_count
    assert lead.id not in regions['gallery'][0]
    assert first[1:] == second[1:]  # Fixed teacher/gallery positions across honorees.
    last_row = [cell for cell in regions['gallery'][1] if cell[1] == regions['gallery'][1][-1][1]]
    assert last_row[0][0] == pytest.approx(257-last_row[-1][0]-last_row[-1][2])
    assert [p.id for p in roster.students] == expected[:2]


def test_support_gallery_frames_cache_and_student_only_production(setup):
    from certificate_studio.photos import process as real_process
    root, roster, config, data = setup
    for index in range(2):
        person = roster.add(f'Support {index}', 'support')
        path = root/f'imagens-dos-alunos/Support {index}.png'
        Image.new('RGBA', (90,120), ['yellow','purple'][index]).save(path)
        person.photo = path.relative_to(root).as_posix()
    for layer in config['photo_layers']:
        layer['style'] = dict(width=36, height=42, radius=2, contours=[[1,'#FFFFFF'],[1,'#99702E']], shadow=1)
    gallery_layer = config['photo_layers'][-1]
    old_gallery = deepcopy(gallery_layer)
    seen = []
    def capture(source, cache, style):
        seen.append((Path(source).stem, style))
        return real_process(source, cache, style)
    with patch('certificate_studio.ornamental.process', side_effect=capture):
        assets = photo_data(root,roster,roster.students[0],config)
    gallery_calls = seen[-4:]
    assert [name for name,_ in gallery_calls] == ['Student A','Student B','Support 0','Support 1']
    assert all(style == PhotoStyle(**gallery_layer['style']) for _,style in gallery_calls)
    timestamp = Path(assets['gallery']).stat().st_mtime_ns
    second = photo_data(root,roster,roster.students[1],config)
    assert assets['gallery'] == second['gallery']
    assert Path(second['gallery']).stat().st_mtime_ns == timestamp
    assert config['photo_layers'][-1] == old_gallery
    support = next(p for p in roster.people if p.role == 'support')
    Image.new('RGBA',(90,120),'orange').save(root/support.photo)
    changed = photo_data(root,roster,roster.students[0],config)
    assert changed['gallery'] != assets['gallery']
    assert changed['faculty'] == assets['faculty']
    service = Production(root)
    template = Template.from_config(config, ROOT/'templates')
    try:
        for teacher in (p for p in roster.people if p.role != 'student'):
            with pytest.raises(ValueError, match='enrolled student'):
                service.generate(roster,teacher,template,data)
        results = service.batch(roster,roster.students,template,data)
        assert len(results) == 2 and all('record' in item for item in results)
        assert {row['student_id'] for row in service.report(roster)} == {p.id for p in roster.students}
        assert all(item['reused'] for item in service.batch(roster,roster.students,template,data))
    finally:
        service.close()


def test_support_count_participates_in_gallery_overflow(setup):
    root,roster,config,_ = setup
    for index in range(23):
        person = roster.add(f'Support {index:02d}', 'support')
        person.photo = f'imagens-dos-alunos/Support {index:02d}.png'
    def geometry_only(root,layer,people,cache,adjustments):
        grid(layer,len(people))
        return Path('synthetic-region.png')
    with patch('certificate_studio.ornamental.layer_asset',side_effect=geometry_only):
        with pytest.raises(ValueError,match='Too many photographs'):
            photo_data(root,roster,roster.students[0],config)


def test_legacy_photo_composition_requires_review_but_lean_hash_unchanged(setup):
    from hashlib import sha256
    root,roster,config,data = setup
    service = Production(root)
    template = Template.from_config(config, ROOT/'templates')
    try:
        # Reconstruct the pre-006.1 fingerprint from the same canonical payload.
        with patch('certificate_studio.production.sha256', wraps=sha256) as digest:
            current = service.fingerprint(roster,roster.students[0],template,data,None,None)
            value = json.loads(digest.call_args.args[0])
        legacy = sha256(json.dumps(value[:-1],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        assert current != legacy
        row,_ = service.generate(roster,roster.students[0],template,data)
        with service.db:
            service.db.execute('UPDATE certificates SET fingerprint=? WHERE id=?',(legacy,row['id']))
        assert service.state(roster,roster.students[0],template,data)[0] == 'review'
        with pytest.raises(ValueError,match='explicitly reissue'):
            service.generate(roster,roster.students[0],template,data)
        reissued,_ = service.generate(roster,roster.students[0],template,data,reissue=True)
        assert reissued['revision'] == 2
        lean = Template.load(ROOT/'templates/early_childhood.json')
        baseline = service.fingerprint(roster,roster.students[0],lean,data,None,None)
        with patch('certificate_studio.production.COMPOSITION_VERSION','future-photo-rule'):
            assert service.fingerprint(roster,roster.students[0],lean,data,None,None) == baseline
    finally:
        service.close()

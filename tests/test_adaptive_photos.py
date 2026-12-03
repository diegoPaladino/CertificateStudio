"""Synthetic geometry, native-resolution processing, performance and AFDP checks."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import json
import os
from pathlib import Path
import shutil
import subprocess
from time import perf_counter
from unittest.mock import patch
import pymupdf
import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest
from certificate_studio.editor import ROOT,editable_layout
from certificate_studio.models import Template
from certificate_studio.ornamental import (premium,adaptive_proposal,grid,overlaps,photo_data,photo_caption_data)
from certificate_studio.photo_layout import captions
from certificate_studio.photos import PhotoStyle,process
from certificate_studio.photo_metrics import image_metrics,memory_snapshot
from certificate_studio.roster import Roster,file_hash
from certificate_studio.persistence import diagram_only
from certificate_studio.visual_editor import build_scene
from certificate_studio.core.renderer import render


@pytest.fixture
def base():
    config=editable_layout(Template.load(ROOT/'templates/early_childhood.json').config)
    data=json.loads((ROOT/'examples/demo_data.json').read_text(encoding='utf-8'))
    return config,data


def row_counts(cells):
    rows={}
    for x,y,w,h in cells:
        rows.setdefault(round(y,6),[]).append((x,y,w,h))
    return list(rows.values())


@pytest.mark.parametrize('count',[1,2,3,7,16,25,26,27,48])
def test_adaptive_bounds_uniformity_centering_and_order(base,count):
    config=adaptive_proposal(premium(base[0]),count)
    layer=config['photo_layers'][-1]
    cells=grid(layer,count)
    assert len(cells)==count and len({(w,h) for x,y,w,h in cells})==1
    for x,y,w,h in cells:
        assert x>=-1e-6 and y>=-1e-6 and min(w,h)>=12-1e-6
        assert x+w<=layer['width_mm']+1e-6 and y+h<=layer['height_mm']+1e-6
    for i,a in enumerate(cells):
        assert not any(overlaps(a,b) for b in cells[i+1:])
    for row in row_counts(cells):
        assert row[0][0]==pytest.approx(layer['width_mm']-row[-1][0]-row[-1][2])
        for first,second in zip(row,row[1:]):
            assert second[0]-first[0]-first[2]==pytest.approx(layer['gap_mm'])
    assert [(round(y,6),x) for x,y,w,h in cells]==sorted((round(y,6),x) for x,y,w,h in cells)


def test_distribution_explores_candidates_balances_rows_and_respects_manual_limit(base):
    original=premium(base[0],count=27)
    before=deepcopy(original)
    adaptive=adaptive_proposal(original,27)
    assert original==before
    old=grid(original['photo_layers'][-1],27)
    new=grid(adaptive['photo_layers'][-1],27)
    assert sum(w*h for x,y,w,h in new)>sum(w*h for x,y,w,h in old)
    limited=grid(adaptive_proposal(original,25,max_per_row=10)['photo_layers'][-1],25)
    assert [len(row) for row in row_counts(limited)]==[9,8,8]
    sixteen=grid(adaptive_proposal(original,16,max_per_row=9)['photo_layers'][-1],16)
    assert [len(row) for row in row_counts(sixteen)]==[8,8]
    with pytest.raises(ValueError):
        adaptive_proposal(original,1000)
    with pytest.raises(ValueError):
        adaptive_proposal(original,25,max_per_row=1)


@pytest.mark.parametrize('size',[(40,60),(300,400),(4096,3072)])
def test_resolution_cache_and_original_preservation(tmp_path,size):
    source=tmp_path/'original.jpg'
    Image.new('RGB',size,'#245678').save(source,quality=95)
    original=file_hash(source)
    style=PhotoStyle(contours=(),shadow=0)
    target=process(source,tmp_path/'cache',style,target_mm=(18,22))
    metrics=json.loads(target.with_suffix('.json').read_text(encoding='utf-8'))['metrics']
    assert max(metrics['content_pixels'])<=max(size)
    assert metrics['derived_pixels'][0]<=213 and metrics['derived_pixels'][1]<=260
    if size[0]>1000:
        assert metrics['decoded_pixels'][0]*metrics['decoded_pixels'][1]<size[0]*size[1]/2
    assert file_hash(source)==original
    stamp=target.stat().st_mtime_ns
    with patch('certificate_studio.photos.Image.open',side_effect=AssertionError('Cache hit must not decode')):
        assert process(source,tmp_path/'cache',style,target_mm=(18,22))==target
    assert target.stat().st_mtime_ns==stamp
    assert image_metrics(source,(18,22))['rgba_bytes']==size[0]*size[1]*4


def test_lossless_compression_and_profile_cache_keys(tmp_path):
    source=tmp_path/'source.png'
    Image.linear_gradient('L').resize((600,800)).convert('RGB').save(source)
    a=process(source,tmp_path/'cache',target_mm=(18,22),compression=0)
    b=process(source,tmp_path/'cache',target_mm=(18,22),compression=9)
    assert a!=b and b.stat().st_size<a.stat().st_size
    with Image.open(a) as first,Image.open(b) as second:
        assert first.tobytes()==second.tobytes()
    assert process(source,tmp_path/'cache',target_mm=(43,53))!=b
    manifest=json.loads(b.with_suffix('.json').read_text(encoding='utf-8'))
    # Integer contour/shadow widths can add a few raster pixels around a 300-DPI target.
    assert 295<=manifest['metrics']['effective_content_dpi']<=310


@pytest.fixture
def classroom(tmp_path,base):
    roster=Roster.create('Synthetic','2030')
    folder=tmp_path/'imagens-dos-alunos'
    folder.mkdir()
    for i in range(10):
        person=roster.add(f'Érica {i:02d}' if i<8 else 'Titular' if i==8 else 'Apoio',
                          'student' if i<8 else 'lead' if i==8 else 'support')
        person.photo=f'imagens-dos-alunos/synthetic-{i}.jpg'
        Image.new('RGB',(96,128),['#176A70','#99702E'][i%2]).save(tmp_path/person.photo)
    config=adaptive_proposal(premium(base[0]),9,captions=True,people=roster.people)
    return tmp_path,roster,config,base[1]


def test_names_are_reserved_vector_text_and_private_runtime_content(classroom):
    root,roster,config,data=classroom
    layer=config['photo_layers'][-1]
    assert 'Érica' not in json.dumps(diagram_only(config),ensure_ascii=False)
    people=[*roster.students,*[p for p in roster.people if p.role=='support']]
    labels=captions(layer,people)
    cells=grid(layer,len(people))
    for label,(x,y,w,h) in zip(labels,cells):
        assert label['y_mm']==pytest.approx(layer['y_mm']+y+h)
        assert label['y_mm']+layer['caption_height_mm']<=layer['y_mm']+layer['height_mm']+1e-6
    data['_photos']=photo_data(root,roster,roster.students[0],config)
    data['_photo_labels']=photo_caption_data(roster,config)
    scene=build_scene(config,data,None,'none','gallery',ROOT/'templates')
    assert next(g for g in scene['groups'] if g['key']=='gallery')['lines']
    pdf,png=render(Template.from_config(config,ROOT/'templates'),data,root/'demo.pdf')
    with pymupdf.open(pdf) as document:
        assert all(p.name in document[0].get_text() for p in people)
        assert len(document[0].get_image_info())==3  # identical synthetic portraits may share a PDF XObject
    assert png.exists()
    before=deepcopy(config)
    with pytest.raises(ValueError):
        adaptive_proposal(config,9,captions=True,caption_height_mm=1,people=people)
    assert config==before


def test_render_performance_and_cached_work(classroom):
    root,roster,config,data=classroom
    start=perf_counter()
    data['_photos']=photo_data(root,roster,roster.students[0],config)
    stamps={p:Path(p).stat().st_mtime_ns for p in data['_photos'].values()}
    for _ in range(3):
        assert photo_data(root,roster,roster.students[0],config)==data['_photos']
    assert all(Path(p).stat().st_mtime_ns==stamp for p,stamp in stamps.items())
    data['_photo_labels']=photo_caption_data(roster,config)
    render(Template.from_config(config,ROOT/'templates'),data,root/'performance.pdf')
    # Broad smoke ceiling; cache reuse/no decoding is the deterministic performance contract.
    assert perf_counter()-start<30
    assert memory_snapshot()['peak_working_set_bytes']>0


def test_adaptive_ui_keeps_legacy_action_and_manual_settings(classroom):
    root,roster,config,data=classroom
    config=premium(config)
    (root/'templates').mkdir()
    (root/'examples').mkdir()
    (root/'templates/early_childhood.json').write_text(json.dumps(config),encoding='utf-8')
    (root/'examples/demo_data.json').write_text(json.dumps(data),encoding='utf-8')
    roster.save(root)
    with patch('certificate_studio.ui.ROOT',root),patch('certificate_studio.ui.component',return_value=lambda **kwargs:None):
        app=AppTest.from_string('from certificate_studio.ui import main\nmain()',default_timeout=30).run()
        app.radio[0].set_value('Fotografias e efeitos').run()
        next(n for n in app.number_input if n.label.startswith('Máximo de fotografias')).set_value(5).run()
        next(c for c in app.checkbox if c.label.startswith('Confirmo substituir')).check().run()
        next(c for c in app.checkbox if c.label=='Incluir nomes nas miniaturas').check().run()
        next(b for b in app.button if b.label=='Aplicar distribuição adaptativa').click().run()
        assert not app.exception and not app.error
        gallery=app.session_state['layout']['photo_layers'][-1]
        assert gallery['adaptive'] and gallery['max_per_row']==5 and gallery['captions']
        assert app.session_state['data']['_photo_labels']['gallery']


@pytest.mark.parametrize('explicit_root',[True,False])
def test_afdp_fresh_report_and_stale_evidence_rejection(tmp_path,explicit_root):
    executable=shutil.which('powershell.exe')
    if not executable:
        pytest.skip('PowerShell AFDP runner is Windows-specific')
    report=tmp_path/'DEV_FEEDBACK.md'
    report.write_text('OLD REPORT',encoding='utf-8')
    evidence=tmp_path/'evidence.json'
    payload=dict(project='Synthetic Certificate Studio',increment='AFDP fixture',
        started_utc=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat(),
        changes=['Synthetic change'],tests=['Synthetic test'],errors=[],warnings=[],blockers=[],artifacts=[])
    evidence.write_text(json.dumps(payload),encoding='utf-8')
    script=ROOT/'scripts/finish_increment.ps1'
    if not explicit_root:
        (tmp_path/'scripts').mkdir()
        copied=tmp_path/'scripts/finish_increment.ps1'
        shutil.copyfile(script,copied)
        script=copied
    command=[executable,'-NoProfile','-ExecutionPolicy','Bypass','-File',str(script),
             '-EvidencePath',str(evidence),'-SkipOpen']
    if explicit_root:
        command += ['-ProjectRoot',str(tmp_path)]
    result=subprocess.run(command,capture_output=True,text=True,check=True)
    outcome=json.loads(result.stdout)
    assert outcome['run_id'] in report.read_text(encoding='utf-8')
    assert 'OLD REPORT' not in report.read_text(encoding='utf-8')
    assert not outcome['opening_requested'] and Path(outcome['report'])==report
    previous=report.read_bytes()
    old=(datetime.now(timezone.utc)-timedelta(hours=2)).timestamp()
    os.utime(evidence,(old,old))
    result=subprocess.run(command,capture_output=True,text=True)
    assert result.returncode!=0 and report.read_bytes()==previous

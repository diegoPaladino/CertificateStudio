import copy
import json
from pathlib import Path
import pytest
import pymupdf
from PIL import Image
from reportlab.pdfbase import pdfmetrics
from certificate_studio.models import Template
from certificate_studio.core.layout import mm_to_pt, image_rect
from certificate_studio.core.typography import fit_font_size, TextOverflowWarning
from certificate_studio.core.renderer import render, BackgroundResolutionWarning

ROOT=Path(__file__).resolve().parents[1]
@pytest.fixture
def template(): return Template.load(ROOT/'templates/early_childhood.json')
@pytest.fixture
def data(): return json.loads((ROOT/'examples/demo_data.json').read_text(encoding='utf-8'))

def test_millimeters():
    assert mm_to_pt(25.4)==pytest.approx(72)

def test_pdf_text_dimensions_and_preview(template,data,tmp_path):
    pdf,png=render(template,data,tmp_path/'demo.pdf')
    with pymupdf.open(pdf) as doc:
        assert len(doc)==1 and not doc.is_repaired
        assert tuple(doc[0].rect)[2:]==pytest.approx((mm_to_pt(297),mm_to_pt(210)),abs=.001)
        content=doc[0].get_text()
        for value in data.values():
            for line in value.splitlines(): assert line in content
    with Image.open(png) as image: assert image.width>image.height

def test_fit_uses_glyph_width():
    wide=fit_font_size('W'*20,'Helvetica',35,5,300)
    narrow=fit_font_size('i'*20,'Helvetica',35,5,300)
    assert wide<narrow
    assert pdfmetrics.stringWidth('W'*20,'Helvetica',wide)<=300.00001

def test_long_name_fits(template,data,tmp_path):
    data['recipient']='Maria Eduarda de Souza Albuquerque Fernandes'
    f=template.config['fields'][4]
    size=fit_font_size(data['recipient'],f['font'],35,20,mm_to_pt(f['width_mm']))
    assert 20<=size<35
    pdf,_=render(template,data,tmp_path/'long.pdf')
    with pymupdf.open(pdf) as doc: assert data['recipient'] in doc[0].get_text()

def test_overflow_explicit_and_preserves_existing_output(template,data,tmp_path):
    output=tmp_path/'existing.pdf'; output.write_bytes(b'previous')
    data['recipient']='W'*300
    with pytest.warns(TextOverflowWarning), pytest.raises(ValueError,match='does not fit'):
        render(template,data,output)
    assert output.read_bytes()==b'previous'

@pytest.mark.parametrize('mode',['contain','cover'])
def test_background_geometry(mode):
    x,y,w,h=image_rect(1000,500,297,210,mode)
    assert w/h==pytest.approx(2)
    assert x+w/2==pytest.approx(297/2)
    assert y+h/2==pytest.approx(210/2)
    if mode=='contain': assert w<=297 and h<=210
    else: assert w>=297 and h>=210

@pytest.mark.parametrize('mode',['contain','cover'])
@pytest.mark.parametrize('extension',['png','jpg'])
def test_background_pdf(template,data,tmp_path,mode,extension):
    art=tmp_path/f'art.{extension}'; Image.new('RGB',(600,200),'lightblue').save(art)
    with pytest.warns(BackgroundResolutionWarning):
        pdf,_=render(template,data,tmp_path/'art.pdf',art,mode)
    with pymupdf.open(pdf) as doc:
        info=doc[0].get_image_info()[0]
        transform=info['transform']
        assert abs(transform[0]/transform[3])==pytest.approx(3)
        assert data['recipient'] in doc[0].get_text()

@pytest.mark.parametrize('change',[
    {'version':2},{'page_mm':[210,297]},{'safe_area_mm':[0,0,400,210]},
    {'fields':[]},{'background_fit':'stretch'}, {'safe_area_mm':[0,0,float('nan'),10]},
])
def test_invalid_templates(template,tmp_path,change):
    c=copy.deepcopy(template.config); c.update(change)
    path=tmp_path/'bad.json'; path.write_text(json.dumps(c))
    with pytest.raises(ValueError): Template.load(path)

@pytest.mark.parametrize('key,value', [('recipient',''),('recipient',123),('recipient','Name \U0001f600')])
def test_bad_data(template,data,tmp_path,key,value):
    data[key]=value
    with pytest.raises(ValueError): render(template,data,tmp_path/'bad.pdf')

def test_missing_background(template,data,tmp_path):
    with pytest.raises(FileNotFoundError): render(template,data,tmp_path/'bad.pdf',tmp_path/'missing.png')

def test_invalid_json(tmp_path):
    p=tmp_path/'bad.json'; p.write_text('{')
    with pytest.raises(ValueError): Template.load(p)

def test_vertical_overflow(template,data,tmp_path):
    data['recognition']='line\n'*30
    with pytest.raises(ValueError,match='vertically'): render(template,data,tmp_path/'bad.pdf')

def test_external_ttf(template,data,tmp_path):
    import reportlab
    source=Path(reportlab.__file__).parent/'fonts/Vera.ttf'
    c=copy.deepcopy(template.config); c['fonts']={'ExternalVera':str(source)}
    c['fields'][4]['font']='ExternalVera'
    pdf,_=render(Template(c,template.directory),data,tmp_path/'ttf.pdf')
    with pymupdf.open(pdf) as doc:
        assert data['recipient'] in doc[0].get_text()
        assert any('Vera' in f[3] for f in doc[0].get_fonts())

"""Deterministic, synthetic single-certificate composition demonstration."""
from io import BytesIO
import json
from PIL import Image, ImageDraw
from certificate_studio.editor import ROOT, editable_layout
from certificate_studio.models import Template
from certificate_studio.roster import Roster
from certificate_studio.ornamental import premium, photo_data
from certificate_studio.composition import import_asset, add_asset, reorder
from certificate_studio.core.renderer import render


def main():
    root = ROOT/'output/composition-demo'
    folder = root/'imagens-dos-alunos'
    folder.mkdir(parents=True,exist_ok=True)
    roster = Roster.create('Synthetic class','2030')
    for i in range(15):
        person = roster.add(f'Synthetic {i:02d}', 'lead' if i==14 else 'support' if i==13 else 'student')
        image = Image.new('RGBA',(180,220),'#DFEAF1')
        draw = ImageDraw.Draw(image)
        draw.ellipse((55,25,125,95),fill='#A8BDCF')
        draw.rounded_rectangle((25,105,155,240),radius=35,fill=['#176A70','#99702E','#5174A1'][i%3])
        person.photo=f'imagens-dos-alunos/synthetic-{i}.png'
        image.save(root/person.photo)
    config=premium(editable_layout(Template.load(ROOT/'templates/early_childhood.json').config))
    data=json.loads((ROOT/'examples/demo_data.json').read_text(encoding='utf-8'))
    data['_photos']=photo_data(root,roster,roster.students[0],config)
    image=Image.new('RGBA',(180,180))
    draw=ImageDraw.Draw(image)
    draw.regular_polygon((90,90,80),5,rotation=-90,fill='#D5AD50')
    draw.ellipse((65,65,115,115),fill='#FFF2BF')
    stream=BytesIO()
    image.save(stream,format='PNG')
    key=add_asset(config,root,import_asset(root,stream.getvalue()))
    config['decorative_layers'][0].update(x_mm=245,y_mm=80,width_mm=17,height_mm=17,rotation=18,opacity=.8)
    reorder(config,key,'front')
    pdf,png=render(Template.from_config(config,root/'templates'),data,root/'demonstration.pdf')
    print(pdf)
    print(png)


if __name__=='__main__':
    main()



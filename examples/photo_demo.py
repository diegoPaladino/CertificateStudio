"""Generate a private synthetic photo-composition demonstration without AI."""
from pathlib import Path
import json
from PIL import Image, ImageDraw
from certificate_studio.editor import ROOT, editable_layout
from certificate_studio.models import Template
from certificate_studio.roster import Roster, discover, associate
from certificate_studio.ornamental import premium
from certificate_studio.production import Production


def main():
    root = ROOT/'output/photo-demo'
    folder = root/'imagens-dos-alunos'
    folder.mkdir(parents=True,exist_ok=True)
    try:
        roster = Roster.load(root)
    except FileNotFoundError:
        roster = Roster.create('Demonstration class','2030')
        for i in range(15):
            name = f'Synthetic {i+1:02d}'
            roster.add(name, 'lead' if i==14 else 'student')
            image = Image.new('RGBA',(360,420),'#DCEEF1')
            draw = ImageDraw.Draw(image)
            draw.ellipse((105,45,255,195),fill='#B4CFDB')
            draw.rounded_rectangle((65,215,295,450),radius=70,fill=['#176A70','#99702E','#5174A1'][i%3])
            draw.text((15,15),f'DEMO {i+1:02d}',fill='#18394B')
            image.save(folder/f'{name}.png')
        associate(roster,discover(root))
        roster.save(root)
    config = premium(editable_layout(Template.load(ROOT/'templates/early_childhood.json').config))
    data = json.loads((ROOT/'examples/demo_data.json').read_text(encoding='utf-8'))
    service = Production(root)
    try:
        results = service.batch(roster,roster.students[:2],Template.from_config(config,ROOT/'templates'),data)
        if any('error' in result for result in results):
            raise RuntimeError('Synthetic demonstration failed')
        output = service.consolidate(results,root/'demonstration.pdf')
        import pymupdf
        with pymupdf.open(output) as document:
            document[0].get_pixmap(dpi=120).save(root/'demonstration.png')
        print(f'Synthetic demonstration: {output}')
    finally:
        service.close()


if __name__ == '__main__':
    main()

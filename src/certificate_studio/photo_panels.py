"""Compact private photo and production panels, backed by UI-independent services."""
from copy import deepcopy
import json
from pathlib import Path
import streamlit as st
from .roster import Roster, discover, import_photos, import_names, associate, local_photo
from .photos import PhotoStyle, process
from .ornamental import premium, photo_data, preview_photo_data
from .models import Template
from .production import Production

MODULES = ['Alunos e equipe', 'Fotografias e efeitos', 'Produção']


def initialize(root, state):
    if 'roster' not in state:
        try:
            state.roster = Roster.load(root)
        except FileNotFoundError:
            state.roster = Roster.create('Turma', '2026')
        path = root/'private/photo-settings.json'
        state.photo_adjustments = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def selected_student(state):
    return next((p for p in state.roster.students if p.id == state.get('honoree')), None)


def composition_panel(root, state, config, data):
    initialize(root, state)
    current = bool(config.get('photo_layers'))
    mode = st.selectbox('Composição visual', ['Lean', 'Ornamental Premium'],
                        index=int(current), key=f'composition_{state.workspace.active}_{state.revision}')
    if (mode == 'Ornamental Premium') != current:
        drafts = state.setdefault('composition_drafts', {})
        drafts[(state.workspace.active, current)] = deepcopy(config)
        updated = deepcopy(drafts.get((state.workspace.active, not current)))
        if updated is None:
            updated = premium(config) if not current else deepcopy(state.workspace.default)
        config.clear()
        config.update(updated)
    if config.get('photo_layers'):
        st.caption('Retrato à esquerda · titular à direita · galeria · assinaturas. Arraste as áreas na prévia.')
    if state.roster.students:
        st.selectbox('Homenageado', [p.id for p in state.roster.students], key='honoree',
                     format_func=lambda identifier, names={p.id:p.name for p in state.roster.students}: names[identifier])
    if config.get('photo_layers'):
        st.caption(f'{len(discover(root))} fotografias locais. Associe-as no módulo Alunos e equipe.')


def panel(root, state, config, data):
    initialize(root, state)
    roster = state.roster
    if state.module == 'Alunos e equipe':
        roster.name = st.text_input('Turma', roster.name)
        roster.year = st.text_input('Ano letivo', roster.year)
        st.caption('Fotos não criam alunos. Cadastre a equipe explicitamente; CSV: name,role (student/lead/support).')
        uploaded = st.file_uploader('Cadastro TXT/CSV', type=['txt','csv'])
        if st.button('Importar cadastro', disabled=not uploaded):
            entries = import_names(uploaded.getvalue(), Path(uploaded.name).suffix)
            for name, role in entries:
                roster.add(name, role)
            roster.save(root)
        name = st.text_input('Nome para cadastrar')
        role = st.selectbox('Papel', ['student','lead','support'], format_func=lambda r: {'student':'Aluno','lead':'Titular','support':'Apoio'}[r])
        if st.button('Cadastrar pessoa', disabled=not name.strip()):
            roster.add(name, role)
            roster.save(root)
        if roster.people:
            person = st.selectbox('Pessoa / correção de papel', roster.people, format_func=lambda p:p.name)
            person.name = st.text_input('Grafia do nome', person.name, key=f'name_{person.id}')
            person.role = st.selectbox('Papel confirmado', ['student','lead','support'], index=['student','lead','support'].index(person.role), key=f'role_{person.id}')
            paths = discover(root)
            if st.button('Associar nomes inequívocos'):
                issues = associate(roster, paths)
                st.info(f'{len(issues)} associação(ões) requer(em) revisão.')
            options = [None, *paths]
            person.photo = st.selectbox('Fotografia confirmada', options,
                index=options.index(person.photo) if person.photo in options else 0,
                format_func=lambda p: Path(p).name if p else 'Ausente', key=f'photo_{person.id}')
        if st.button('Salvar cadastro local'):
            roster.save(root)
            st.success('Cadastro salvo em pasta privada.')
    elif state.module == 'Fotografias e efeitos':
        uploads = st.file_uploader('Importar fotografias', type=['png','jpg','jpeg'], accept_multiple_files=True)
        if st.button('Importar fotos', disabled=not uploads):
            import_photos(root, [(u.name,u.getvalue()) for u in uploads])
            st.success('Fotos importadas sem sobrescrever originais.')
        if config.get('photo_layers'):
            keys = [item['key'] for item in config['photo_layers']]
            chosen = st.selectbox('Camada fotográfica', keys,
                                  index=keys.index(state.selected) if state.selected in keys else 0,
                                  key=f'photo_layer_{state.revision}')
            state.selected = chosen
            layer = next(item for item in config['photo_layers'] if item['key'] == chosen)
            for key,label in [('x_mm','X (mm)'),('y_mm','Y (mm)'),('width_mm','Largura (mm)'),('height_mm','Altura (mm)')]:
                layer[key] = st.number_input(label, value=float(layer[key]), min_value=0., key=f"{layer['key']}_{key}_{state.revision}")
            if layer['kind'] != 'portrait':
                for key,default in [('cell_width_mm',18),('cell_height_mm',23),('gap_mm',2)]:
                    layer[key] = st.number_input(key+' (mm)', value=float(layer.get(key, default)), min_value=0., key=f"{layer['key']}_{key}_{state.revision}")
        if roster.people:
            person = st.selectbox('Efeitos da pessoa', roster.people, format_func=lambda p:p.name)
            settings = state.photo_adjustments.setdefault(person.id, {})
            for key,label,low,high,default in [('scale','Escala',1.,5.,1.),('position_x','Enquadramento X',0.,1.,.5),('position_y','Enquadramento Y',0.,1.,.5)]:
                settings[key] = st.slider(label, low, high, float(settings.get(key, default)), key=f'{state.revision}_{person.id}_{key}')
            settings['radius'] = st.slider('Arredondamento (px)',0,100,int(settings.get('radius',24)),key=f'{state.revision}_{person.id}_radius')
            settings['shadow'] = st.slider('Sombra (px)',0,30,int(settings.get('shadow',5)),key=f'{state.revision}_{person.id}_shadow')
            inner = st.color_picker('Contorno interno', settings.get('contours',[[3,'#FFFFFF'],[5,'#99702E']])[0][1], key=f'{state.revision}_{person.id}_inner_color')
            outer = st.color_picker('Contorno externo', settings.get('contours',[[3,'#FFFFFF'],[5,'#99702E']])[-1][1], key=f'{state.revision}_{person.id}_outer_color')
            contours = settings.get('contours', [[3,inner],[5,outer]])
            inner_width = st.slider('Espessura interna (px)',1,12,int(contours[0][0]),key=f'{state.revision}_{person.id}_inner_width')
            outer_width = st.slider('Espessura externa (px)',1,12,int(contours[-1][0]),key=f'{state.revision}_{person.id}_outer_width')
            settings['contours'] = [[inner_width,inner],[outer_width,outer]]
            if person.photo and st.button('Prévia da fotografia'):
                st.image(str(process(local_photo(root, person.photo), root/'private/cache', PhotoStyle(**settings))))
            if st.button('Salvar efeitos'):
                (root/'private').mkdir(exist_ok=True)
                (root/'private/photo-settings.json').write_text(json.dumps(state.photo_adjustments),encoding='utf-8')
        st.caption('Remoção automática de fundo indisponível. PNG transparente preparado é aceito. Nenhum modelo é baixado.')
    elif state.module == 'Produção':
        if not roster.students:
            st.info('Cadastre alunos e selecione a equipe primeiro.')
            return
        template = Template.from_config(config, root/'templates')
        background = None
        if state.background:
            background = root/'private/production-background'
            background.parent.mkdir(exist_ok=True)
            background.write_bytes(state.background)
        service = Production(root)
        try:
            statuses = [service.state(roster,p,template,data,background,state.photo_adjustments)[0] for p in roster.students]
            st.caption(f'Cadastrados: {len(statuses)} · Pendentes: {statuses.count("pending")} · Gerados: {statuses.count("generated")} · Impressos: {statuses.count("printed")} · Revisão/inválidos: {statuses.count("review")+statuses.count("invalid")}')
            chosen = st.multiselect('Alunos selecionados', [p.id for p in roster.students],
                default=[state.honoree] if state.get('honoree') in {p.id for p in roster.students} else [],
                format_func=lambda identifier:next(p.name for p in roster.students if p.id == identifier))
            scope = st.selectbox('Escopo', ['Selecionados','Somente pendentes','Todos'])
            reissue = st.checkbox('Reemissão explícita: dados e layout revisados')
            if st.button('Gerar certificados', type='primary'):
                students = roster.students if scope != 'Selecionados' else [p for p in roster.students if p.id in chosen]
                state.batch_results = service.batch(roster,students,template,data,background,state.photo_adjustments,
                                                   pending_only=scope=='Somente pendentes',reissue=reissue)
            results = state.get('batch_results', [])
            if results:
                st.write(f'Sucessos/reutilizados: {sum("record" in r for r in results)} · Falhas: {sum("error" in r for r in results)}')
                st.json(results)
                if st.button('Exportar PDF consolidado'):
                    target = service.consolidate(results, root/'output/production/consolidated.pdf')
                    state.consolidated_pdf = target.read_bytes()
            if state.get('consolidated_pdf'):
                st.download_button('Baixar consolidado', state.consolidated_pdf,'certificates.pdf','application/pdf')
            report = service.report(roster)
            st.download_button('Relatório de produção (JSON)', json.dumps(report, ensure_ascii=False,indent=2),'production.json','application/json')
            if report:
                row = st.selectbox('Certificado gerado', report, format_func=lambda r:f"{r['student_name']} · revisão {r['revision']} · {r['status']}")
                if st.button('Confirmar impressão manual'):
                    service.confirm_printed(row['id'])
                    st.success('Impressão confirmada no histórico.')
                path = root/row['path']
                if path.exists():
                    st.download_button('Baixar certificado individual',path.read_bytes(),'certificate.pdf','application/pdf')
        finally:
            service.close()


def refresh_photos(root, state, config, data):
    student = selected_student(state) if 'roster' in state else None
    if student:
        data['recipient'] = student.name
    if config.get('photo_layers'):
        data['_photos'] = preview_photo_data(root, state.roster, student, config, state.photo_adjustments)
    else:
        data.pop('_photos', None)

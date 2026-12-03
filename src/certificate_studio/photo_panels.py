"""Compact private photo and production panels, backed by UI-independent services."""
from copy import deepcopy
import json
from pathlib import Path
import streamlit as st
from .roster import Roster, discover, import_photos, import_names, associate, local_photo, association_summary
from .photos import PhotoStyle, process
from .ornamental import (premium, photo_data, preview_photo_data, gallery_proposal, grid,
                         adaptive_proposal, photo_caption_data)
from .models import Template
from .production import Production

MODULES = ['Alunos e equipe', 'Fotografias e efeitos', 'Produção']


def initialize(root, state):
    if 'roster' not in state:
        try:
            state.roster = Roster.load(root)
        except FileNotFoundError:
            state.roster = Roster.create('Turma', '2026')
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError('Cadastro local inválido; arquivo preservado. Corrija-o antes de continuar.') from exc
        path = root/'private/photo-settings.json'
        if 'photo_adjustments' not in state:
            state.photo_adjustments = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    paths = discover(root)
    signature = (tuple(paths), tuple((p.id,p.name,p.role,p.photo) for p in state.roster.people))
    if signature != state.get('association_signature'):
        before = [p.photo for p in state.roster.people]
        associate(state.roster, paths)
        if before != [p.photo for p in state.roster.people]:
            state.roster.save(root)
        state.association_signature = (tuple(paths), tuple((p.id,p.name,p.role,p.photo) for p in state.roster.people))


def selected_student(state):
    return next((p for p in state.roster.students if p.id == state.get('honoree')), None)


def bind_recipient():
    """Only a deliberate roster selection binds the Lean recipient."""
    st.session_state.recipient_bound = True


def composition_panel(root, state, config, data):
    initialize(root, state)
    if state.pop('clear_honoree', False):
        state.pop('honoree', None)
    current = bool(config.get('photo_layers'))
    mode = st.selectbox('Composição visual', ['Lean', 'Ornamental Premium'],
                        index=int(current), key=f'composition_{state.workspace.active}_{state.revision}')
    if (mode == 'Ornamental Premium') != current:
        drafts = state.setdefault('composition_drafts', {})
        drafts[(state.workspace.active, current)] = deepcopy(config)
        updated = deepcopy(drafts.get((state.workspace.active, not current)))
        if updated is None:
            count = len(state.roster.students)+sum(p.role=='support' for p in state.roster.people)
            try:
                updated = premium(config, count or 27) if not current else deepcopy(state.workspace.default)
            except ValueError:
                st.error('A turma excede a capacidade legível da proposta inicial. A diagramação anterior foi preservada; revise a quantidade ou planeje outra região.')
                return
        config.clear()
        config.update(updated)
    if config.get('photo_layers'):
        st.caption('Retrato à esquerda · titular à direita · galeria · assinaturas. Arraste as áreas na prévia.')
    if state.roster.students:
        ids = [p.id for p in state.roster.students]
        if state.get('honoree') not in ids:
            state.honoree = ids[0]
        st.selectbox('Homenageado', [p.id for p in state.roster.students], key='honoree',
                     on_change=bind_recipient,
                     format_func=lambda identifier, names={p.id:p.name for p in state.roster.students}: names[identifier])
    if config.get('photo_layers'):
        counts = association_summary(state.roster, discover(root))
        st.caption(f"Fotos associadas: {counts['associated']} · Faltantes: {counts['missing']} · Ambíguas: {counts['ambiguous']}")


def panel(root, state, config, data):
    initialize(root, state)
    roster = state.roster
    if state.module == 'Alunos e equipe':
        roster.name = st.text_input('Turma', roster.name)
        roster.year = st.text_input('Ano letivo', roster.year)
        st.caption('Fotos não criam alunos. Cadastre a equipe explicitamente; CSV: name,role (student/lead/support).')
        st.download_button('Modelo TXT', 'Aluno Exemplo, student\nProfessora Exemplo, lead\nApoio Exemplo, support\n',
                           'modelo-cadastro.txt', 'text/plain')
        st.download_button('Modelo CSV', 'name,role\nAluno Exemplo,student\nProfessora Exemplo,lead\nApoio Exemplo,support\n',
                           'modelo-cadastro.csv', 'text/csv')
        uploaded = st.file_uploader('Cadastro TXT/CSV', type=['txt','csv'])
        if st.button('Importar cadastro', disabled=not uploaded):
            entries = import_names(uploaded.getvalue(), Path(uploaded.name).suffix)
            added = roster.import_entries(entries)
            associate(roster, discover(root))
            roster.save(root)
            st.rerun()
        with st.expander('Cadastro manual'):
            name = st.text_input('Nome para cadastrar')
            role = st.selectbox('Papel', ['student','lead','support'], format_func=lambda r: {'student':'Aluno','lead':'Titular','support':'Apoio'}[r])
            if st.button('Cadastrar pessoa', disabled=not name.strip()):
                roster.import_entries([(name, role)])
                associate(roster, discover(root))
                roster.save(root)
                st.rerun()
        paths = discover(root)
        if st.button('Atualizar biblioteca de fotografias'):
            paths = discover(root)
            associate(roster, paths)
            roster.save(root)
            state.photo_library_revision = state.get('photo_library_revision',0)+1
        if st.button('Associar nomes inequívocos', disabled=not roster.people):
            issues = associate(roster, paths)
            roster.save(root)
            state.photo_library_revision = state.get('photo_library_revision',0)+1
            st.info(f'{len(issues)} associação(ões) requer(em) revisão. Associações salvas localmente.')
        counts = association_summary(roster, paths)
        st.caption(f"Alunos: {counts['students']} · Titular: {counts['lead']} · Apoios: {counts['support']}")
        st.caption(f"Fotos detectadas: {counts['detected']} · Associadas: {counts['associated']} · Faltantes: {counts['missing']} · Ambíguas: {counts['ambiguous']}")
        if counts['lead'] != 1 or counts['duplicates'] or not counts['students']:
            st.warning(f"Inconsistências: titular deve ser única; alunos são obrigatórios; duplicidades: {counts['duplicates']}.")
        if roster.people:
            identifiers = [p.id for p in roster.people]
            chosen = st.selectbox('Pessoa / correção de papel', identifiers,
                                 format_func=lambda identifier, names={p.id:p.name for p in roster.people}:names[identifier])
            person = next(p for p in roster.people if p.id==chosen)
            new_name = st.text_input('Grafia do nome', person.name, key=f'name_{person.id}')
            new_role = st.selectbox('Papel confirmado', ['student','lead','support'], index=['student','lead','support'].index(person.role), key=f'role_{person.id}')
            service = Production(root)
            try:
                protected = service.protected_ids(roster)
            finally:
                service.close()
            if person.id in protected:
                st.caption('Registro protegido por certificado emitido. O histórico não será apagado ou desvinculado.')
            confirmed = st.checkbox('Confirmo a correção ou exclusão deste registro', key=f'confirm_{person.id}')
            if st.button('Aplicar correção', disabled=not confirmed or person.id in protected):
                roster.correct(person.id,new_name,new_role,confirmed=confirmed,protected=protected)
                roster.save(root)
                st.rerun()
            if st.button('Excluir registro', disabled=not confirmed or person.id in protected):
                roster.remove(person.id,confirmed=confirmed,protected=protected)
                roster.save(root)
                if state.get('honoree')==person.id:
                    # The widget is already mounted; reset it on the next run.
                    state.clear_honoree = True
                st.rerun()
            options = [None, *paths]
            photo = st.selectbox('Fotografia confirmada', options,
                index=options.index(person.photo) if person.photo in options else 0,
                format_func=lambda p: Path(p).name if p else 'Ausente',
                key=f"photo_{person.id}_{state.get('photo_library_revision',0)}")
            if st.button('Confirmar associação fotográfica'):
                if photo and any(p.id!=person.id and p.photo==photo for p in roster.people):
                    raise ValueError('Esta fotografia já está associada a outra pessoa.')
                person.photo = photo
                roster.save(root)
                st.success('Associação confirmada e salva.')
        if st.button('Salvar cadastro local'):
            roster.save(root)
            st.success('Cadastro salvo em pasta privada.')
    elif state.module == 'Fotografias e efeitos':
        uploads = st.file_uploader('Importar fotografias', type=['png','jpg','jpeg'], accept_multiple_files=True)
        if st.button('Importar fotos', disabled=not uploads):
            import_photos(root, [(u.name,u.getvalue()) for u in uploads])
            associate(roster, discover(root))
            roster.save(root)
            state.photo_library_revision = state.get('photo_library_revision',0)+1
            st.rerun()
        if config.get('photo_layers'):
            keys = [item['key'] for item in config['photo_layers']]
            chosen = st.selectbox('Camada fotográfica', keys,
                                  index=keys.index(state.selected) if state.selected in keys else 0,
                                  key=f'photo_layer_{state.revision}')
            state.selected = chosen
            layer = next(item for item in config['photo_layers'] if item['key'] == chosen)
            for key,label in [('x_mm','X (mm)'),('y_mm','Y (mm)'),('width_mm','Largura (mm)'),('height_mm','Altura (mm)')]:
                layer[key] = st.number_input(label, value=float(layer[key]), min_value=0., key=f"{layer['key']}_{key}_{state.revision}")
            if layer['kind'] == 'gallery':
                for key,default in [('cell_width_mm',18),('cell_height_mm',23),('gap_mm',2)]:
                    layer[key] = st.number_input(key+' (mm)', value=float(layer.get(key, default)), min_value=0., key=f"{layer['key']}_{key}_{state.revision}")
        if config.get('photo_layers'):
            count = len(roster.students)+sum(p.role=='support' for p in roster.people)
            confirmed = st.checkbox('Confirmo substituir a geometria da galeria por uma nova proposta')
            gallery = next(p for p in config['photo_layers'] if p['kind']=='gallery')
            maximum = st.number_input('Máximo de fotografias por linha (0 = automático)',min_value=0,
                max_value=100,value=int(gallery.get('max_per_row',0)),key=f'maximum_{state.revision}')
            names = st.checkbox('Incluir nomes nas miniaturas',value=gallery.get('captions',False),key=f'captions_{state.revision}')
            height = st.number_input('Altura reservada aos nomes (mm)',min_value=3.,max_value=30.,
                value=float(gallery.get('caption_height_mm',6)),key=f'caption_height_{state.revision}')
            font = st.number_input('Tamanho dos nomes (pt)',min_value=6.,max_value=24.,
                value=float(gallery.get('caption_font_size',7)),key=f'caption_size_{state.revision}')
            adaptive = st.button('Aplicar distribuição adaptativa',disabled=not confirmed or count<1)
            legacy = st.button('Aplicar nova proposta de galeria', disabled=not confirmed or count<1)
            if adaptive or legacy:
                people = [*roster.students,*sorted((p for p in roster.people if p.role=='support'),key=lambda p:p.name.casefold())]
                proposal = (adaptive_proposal(config,count,int(maximum),names,height,font,people) if adaptive
                            else gallery_proposal(config,count))
                photo_caption_data(roster,proposal)
                Template.from_config(proposal,root/'templates')
                from .core.adaptive import boxes
                from .ornamental import overlaps
                gallery = next(p for p in proposal['photo_layers'] if p['kind']=='gallery')
                rect = tuple(gallery[k] for k in ('x_mm','y_mm','width_mm','height_mm'))
                if any(overlaps(rect,box) for _,box,_ in boxes(proposal,data)):
                    raise ValueError('A galeria encontra texto ou assinaturas; ajuste a região antes de aplicar.')
                config.clear()
                config.update(proposal)
                state.composition_refresh = True
                cells = grid(gallery,count)
                rows = {}
                for x,y,w,h in cells:
                    rows[round(y,6)] = rows.get(round(y,6),0)+1
                st.success('Distribuição: '+' + '.join(map(str,rows.values()))+'. Demais áreas preservadas.')
        if roster.people:
            person = st.selectbox('Efeitos da pessoa', roster.people, format_func=lambda p:p.name)
            scope = st.selectbox('Estilo fotográfico', ['portrait','miniature'],
                format_func=lambda value:'Retrato principal' if value=='portrait' else 'Miniaturas')
            person_settings = state.photo_adjustments.setdefault(person.id, {})
            if scope not in person_settings:
                person_settings[scope] = {k:v for k,v in person_settings.items() if k not in {'portrait','miniature'}}
            settings = person_settings[scope]
            settings['preserve_alpha'] = st.checkbox('Preservar silhueta do PNG transparente',
                value=settings.get('preserve_alpha',False), key=f'{state.revision}_{person.id}_{scope}_alpha')
            for key,label,low,high,default in [('scale','Escala',1.,5.,1.),('position_x','Enquadramento X',0.,1.,.5),('position_y','Enquadramento Y',0.,1.,.5)]:
                settings[key] = st.slider(label, low, high, float(settings.get(key, default)), key=f'{state.revision}_{person.id}_{scope}_{key}',
                                          disabled=settings['preserve_alpha'] and key=='scale')
            settings['radius'] = st.slider('Arredondamento (px)',0,100,int(settings.get('radius',24)),key=f'{state.revision}_{person.id}_{scope}_radius',
                                           disabled=settings['preserve_alpha'])
            settings['shadow'] = st.slider('Sombra (px)',0,30,int(settings.get('shadow',5)),key=f'{state.revision}_{person.id}_{scope}_shadow')
            inner = st.color_picker('Contorno interno', settings.get('contours',[[3,'#FFFFFF'],[5,'#99702E']])[0][1], key=f'{state.revision}_{person.id}_{scope}_inner_color')
            outer = st.color_picker('Contorno externo', settings.get('contours',[[3,'#FFFFFF'],[5,'#99702E']])[-1][1], key=f'{state.revision}_{person.id}_{scope}_outer_color')
            contours = settings.get('contours', [[3,inner],[5,outer]])
            inner_width = st.slider('Espessura interna (px)',1,12,int(contours[0][0]),key=f'{state.revision}_{person.id}_{scope}_inner_width')
            outer_width = st.slider('Espessura externa (px)',1,12,int(contours[-1][0]),key=f'{state.revision}_{person.id}_{scope}_outer_width')
            settings['contours'] = [[inner_width,inner],[outer_width,outer]]
            if person.photo and st.button('Prévia da fotografia'):
                st.image(str(process(local_photo(root, person.photo), root/'private/cache', PhotoStyle(**settings))))
            if st.button('Salvar efeitos'):
                (root/'private').mkdir(exist_ok=True)
                (root/'private/photo-settings.json').write_text(json.dumps(state.photo_adjustments),encoding='utf-8')
        st.caption('Remoção automática de fundo indisponível. PNG transparente preparado é aceito. Nenhum modelo é baixado.')
        st.caption('Habilitação futura: rembg, ONNX Runtime CPU, modelo ONNX local e integração validada. A produção atual não depende deles.')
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
                state.pop('consolidated_pdf',None)
                state.batch_results = []
                students = roster.students if scope != 'Selecionados' else [p for p in roster.students if p.id in chosen]
                state.batch_results = service.batch(roster,students,template,data,background,state.photo_adjustments,
                                                   pending_only=scope=='Somente pendentes',reissue=reissue)
            results = state.get('batch_results', [])
            if results:
                st.write(' · '.join(f'{label}: {sum(r.get("outcome")==value for r in results)}'
                    for label,value in [('Gerados','generated'),('Reutilizados','reused'),('Ignorados','ignored'),('Falhas','failed')]))
                st.json(results)
                eligible = any('record' in row and not row.get('ignored') for row in results)
                if st.button('Exportar PDF consolidado', disabled=not eligible):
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
    if student and (config.get('photo_layers') or state.get('recipient_bound', False)):
        data['recipient'] = student.name
    if config.get('photo_layers'):
        errors = []
        data['_photo_counts'] = {'portrait':int(student is not None),
            'faculty':sum(p.role=='lead' for p in state.roster.people),
            'gallery':len(state.roster.students)+sum(p.role=='support' for p in state.roster.people)}
        data['_photos'] = preview_photo_data(root, state.roster, student, config, state.photo_adjustments, errors,
                                            cache=state.setdefault('photo_region_cache', {}))
        data['_photo_labels'] = photo_caption_data(state.roster,config,errors)
        if errors:
            st.warning('Regiões fotográficas pendentes: '+', '.join(errors)+'. As demais imagens foram preservadas.')
    else:
        data.pop('_photos', None)
        data.pop('_photo_counts', None)
        data.pop('_photo_labels', None)

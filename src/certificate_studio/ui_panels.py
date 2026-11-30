"""Compact sidebar modules; services remain independent of Streamlit."""
import streamlit as st

from .backgrounds import discover_backgrounds, import_backgrounds, read_background
from .editor import editable_layout, load_layout, save_layout
from .layout_diagnostics import LABELS as ISSUE_LABELS, adaptive_proposal, grouped_issues
from .persistence import diagram_only
from .visual_editor import element_options

MODULES = ['Background', 'Tipografia', 'Diagramação', 'Assinaturas', 'Diagnóstico', 'Templates', 'Exportação']
LABELS = {'institution': 'Instituição', 'title': 'Título', 'subtitle': 'Subtítulo',
          'introduction': 'Introdução', 'recipient': 'Homenageado', 'recognition': 'Reconhecimento',
          'place_date': 'Local e data', **{f'signer_{i}': f'Signatário {i} — nome' for i in range(1, 4)},
          **{f'role_{i}': f'Signatário {i} — cargo' for i in range(1, 4)}}
FONTS = ['Times-Roman', 'Times-Bold', 'Times-Italic', 'Helvetica', 'Helvetica-Bold',
         'Helvetica-Oblique', 'Courier', 'Courier-Bold']


def number(label, value, key, minimum=0.):
    return st.number_input(label, min_value=float(minimum), value=float(value), step=.5, key=key)


def background_panel(root, state):
    sources = ['Biblioteca', 'Upload temporário']
    source = st.radio('Origem do background', sources,
                      index=sources.index(state.get('source_preference', sources[0])), key='background_source')
    state.source_preference = source
    if source == 'Biblioteca':
        st.button('Atualizar biblioteca de backgrounds')
        library = discover_backgrounds(root)
        choices = [None, *library]
        previous = state.get('library_selection')
        selected = st.selectbox('Biblioteca de backgrounds', choices,
                                index=choices.index(previous) if previous in choices else 0,
                                format_func=lambda p: p.name if p else 'Sem background', key='background_choice')
        state.library_selection = selected
        background = read_background(root / selected) if selected else None
        name = selected.name if selected else 'Sem background'
        uploads = st.file_uploader('Importar backgrounds para a biblioteca', type=['png', 'jpg', 'jpeg'], accept_multiple_files=True)
        if st.button('Importar imagens', disabled=not uploads):
            imported = import_backgrounds(root, [(u.name, u.getvalue()) for u in uploads])
            st.success(f'{len(imported)} imagem(ns) disponível(is). Atualize a biblioteca para selecionar.')
        st.caption('Arquivos locais. Nomes em conflito recebem um sufixo; o original é preservado.')
    else:
        upload_key = f'temporary_art_{state.get("temporary_epoch", 0)}'
        def remember_upload():
            art = state.get(upload_key)
            state.temporary_background = art.getvalue() if art else None
            state.temporary_name = art.name if art else 'Sem background'
        st.file_uploader('Background PNG ou JPG', type=['png', 'jpg', 'jpeg'], key=upload_key, on_change=remember_upload)
        background = state.get('temporary_background')
        name = state.get('temporary_name', 'Sem background')
        if st.button('Remover upload temporário'):
            state.temporary_background, state.temporary_name = None, 'Sem background'
            # Clear the widget through a new key on the next render.
            state.temporary_epoch = state.get('temporary_epoch', 0)+1
            st.rerun()
        st.caption('Upload temporário ativo. Selecione Biblioteca para usar as imagens persistentes.')
    return background, name


def element_panel(config, data, state, module):
    options = [o for o in element_options(config)
               if module != 'Assinaturas' or config['fields'][o[1]]['type'] == 'signature']
    keys = [o[0] for o in options]
    if not keys:
        st.info('Nenhum elemento disponível neste módulo.')
        return
    selection = state.selected if state.selected in keys else keys[0]
    chosen = st.selectbox('Elemento textual', keys, index=keys.index(selection),
                          format_func=lambda k: LABELS.get(k, k), key=f'element_{state.revision}_{module}')
    state.selected = chosen
    _, index, role = next(o for o in options if o[0] == chosen)
    field = config['fields'][index]
    style = field['role_style'] if role else field
    prefix = f'{state.revision}_{chosen}_{module}'
    if module in ('Tipografia', 'Assinaturas'):
        data[chosen] = st.text_area('Texto', value=data.get(chosen, ''), key=f'text_{prefix}')
        fonts = list(dict.fromkeys(FONTS+list(config.get('fonts', {}))+[style['font']]))
        style['font'] = st.selectbox('Fonte', fonts, index=fonts.index(style['font']), key=f'font_{prefix}')
        style['font_size'] = number('Tamanho máximo (pt)', style['font_size'], f'size_{prefix}', 1)
        style['min_font_size'] = number('Tamanho mínimo (pt)', style.get('min_font_size', style['font_size']), f'min_{prefix}', 1)
        style['color'] = st.color_picker('Cor', style.get('color', '#18394B'), key=f'color_{prefix}')
    if module in ('Diagramação', 'Assinaturas'):
        old_x, old_y = style['x_mm'], style['y_mm']
        style['x_mm'] = number('X (mm)', old_x, f'x_{prefix}')
        style['y_mm'] = number('Y (mm)', old_y, f'y_{prefix}')
        if field['type'] == 'signature' and not role:
            field['role_style']['x_mm'] += style['x_mm']-old_x
            field['role_style']['y_mm'] += style['y_mm']-old_y
            st.caption('Y posiciona a linha. Mover o nome também move o cargo; arrastar move o grupo completo.')
        style['width_mm'] = number('Largura máxima (mm)', style['width_mm'], f'width_{prefix}', 1)
    alignments = ['left', 'center', 'right']
    style['align'] = st.selectbox('Alinhamento', alignments, index=alignments.index(style.get('align', 'center')), key=f'align_{prefix}')
    if field['type'] != 'signature' or role:
        style['leading'] = number('Entrelinha (pt)', style.get('leading', style['font_size']*1.3), f'leading_{prefix}', 1)


def adaptation_panel(config, data, background, state, root):
    if st.button('Adaptar diagramação ao background', disabled=background is None):
        proposal = adaptive_proposal(config, data, background, root / 'templates')
        state.layout = proposal
        state.workspace.layout = proposal
        state.workspace.notice = ''
        state.workspace.notices.pop(state.workspace.active, None)
        state.revision += 1
        st.rerun()


def templates_panel(config, state, root):
    uploaded = st.file_uploader('Carregar diagramação salva (JSON)', type=['json'])
    st.caption('Restaura posições, fontes e estilos. Textos e background são separados; salvar associa ao background ativo.')
    if st.button('Aplicar layout JSON', disabled=uploaded is None):
        state.layout = editable_layout(diagram_only(load_layout(uploaded.getvalue(), root / 'templates')))
        state.workspace.layout = state.layout
        state.revision += 1
        st.rerun()
    state.workspace.layout = config
    if st.button('Salvar diagramação', disabled=state.workspace.active == 'none'):
        state.workspace.save_current()
        st.success('Diagramação salva para este background.')
    if st.button('Salvar todas as diagramações', disabled=len(state.workspace.drafts) <= 1):
        count = state.workspace.save_all()
        st.success(f'{count} diagramação(ões) salva(s), incluindo os rascunhos visitados.')
    st.download_button('Salvar layout JSON', save_layout(diagram_only(config)), 'layout.json', 'application/json')


def diagnostic_panel(config, state):
    settings = config.setdefault('diagnostic_settings', {})
    settings['small_contrast'] = st.number_input('Contraste mínimo — textos pequenos', min_value=1., max_value=21.,
                                                value=float(settings.get('small_contrast', 4.5)), step=.1)
    settings['large_contrast'] = st.number_input('Contraste mínimo — textos grandes', min_value=1., max_value=21.,
                                                value=float(settings.get('large_contrast', 3.)), step=.1)
    st.caption('Grandes: ≥18 pt ou ≥14 pt em negrito. Referências configuráveis de legibilidade.')
    state.show_map = st.checkbox('Exibir mapa de ocupação', value=state.show_map)


def show_diagnostic_details(issues):
    for element, entries in grouped_issues(issues).items():
        with st.expander(f'{LABELS.get(element, element)} · {len(entries)} aviso(s)'):
            previous = None
            for issue in entries:
                level = 'Erro' if issue.severity == 'error' else 'Atenção'
                if issue.severity != previous:
                    st.caption(level)
                    previous = issue.severity
                value = f' ({issue.value:g})' if issue.value is not None else ''
                st.write(f'{ISSUE_LABELS[issue.code]}{value} · mm {issue.coordinates}')

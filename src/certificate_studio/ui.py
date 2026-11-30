"""Run with: python -m streamlit run src/certificate_studio/ui.py"""
from copy import deepcopy
import json

import streamlit as st

from certificate_studio.backgrounds import background_id
from certificate_studio.core.adaptive import analyze, occupancy_preview
from certificate_studio.editor import ROOT, editable_layout, generate_preview
from certificate_studio.layout_diagnostics import DiagnosticLogger, Issue, LABELS, collect_issues, summary
from certificate_studio.models import Template
from certificate_studio.persistence import LayoutSession, layout_digest
from certificate_studio.ui_panels import (
    MODULES, adaptation_panel, background_panel, diagnostic_panel, element_panel,
    show_diagnostic_details, templates_panel,
)
from certificate_studio.visual_editor import apply_event, build_scene, component, scene_revision


def handle_visual_event():
    state = st.session_state
    value = state.get('visual_editor')
    event = value.get('edit') if isinstance(value, dict) else getattr(value, 'edit', None)
    if event is None:
        return
    try:
        revision = scene_revision(state.layout, state.data, state.workspace.active)
        updated, selected = apply_event(state.layout, state.data, event, revision, ROOT / 'templates')
        state.layout, state.selected = updated, selected
        state.workspace.layout = updated
        state.workspace.notice = ''
        state.workspace.notices.pop(state.workspace.active, None)
        if state.module not in ('Tipografia', 'Diagramação', 'Assinaturas'):
            state.module = 'Assinaturas' if selected.startswith(('signer_', 'role_')) else 'Diagramação'
        state.revision += 1
        state.editor_error = ''
    except (ValueError, KeyError, TypeError):
        state.editor_error = 'Movimento inválido ou desatualizado. Confira os limites e repita a ação.'


def main():
    st.set_page_config(page_title='Certificate Studio', layout='wide')
    st.title('Certificate Studio')
    state = st.session_state
    if 'workspace' not in state:
        config = editable_layout(Template.load(ROOT / 'templates/early_childhood.json').config)
        state.workspace = LayoutSession(ROOT, config)
        state.layout = config
        state.data = json.loads((ROOT / 'examples/demo_data.json').read_text(encoding='utf-8'))
        state.revision, state.selected = 0, config['fields'][0]['key']
        state.background, state.background_name = None, 'Sem background'
        state.show_map, state.editor_error = False, ''
        state.logger = DiagnosticLogger(ROOT)
    with st.sidebar:
        st.radio('Módulo', MODULES, key='module')
        if state.module == 'Background':
            try:
                background, name = background_panel(ROOT, state)
                identity = background_id(background) if background else 'none'
                if identity != state.workspace.active:
                    state.workspace.layout = state.layout
                    config = state.workspace.activate(background, state.data)
                    state.layout = editable_layout(config)
                    state.workspace.layout = state.layout
                    state.revision += 1
                    state.editor_error = ''
                state.background, state.background_name = background, name
            except Exception:
                st.error('Não foi possível carregar ou importar o background. Verifique o arquivo e as permissões locais.')
        config, data = deepcopy(state.layout), deepcopy(state.data)
        try:
            if state.module == 'Background':
                config['background_fit'] = st.selectbox('Preenchimento', ['contain', 'cover'],
                    index=['contain', 'cover'].index(config.get('background_fit', 'contain')), key=f'fit_{state.revision}')
            elif state.module in ('Tipografia', 'Diagramação', 'Assinaturas'):
                element_panel(config, data, state, state.module)
                if state.module == 'Diagramação':
                    adaptation_panel(config, data, state.background, state, ROOT)
            elif state.module == 'Templates':
                templates_panel(config, state, ROOT)
            elif state.module == 'Diagnóstico':
                diagnostic_panel(config, state)
        except Exception as exc:
            st.error(f'Não foi possível aplicar: {exc}')
        if layout_digest(config) != layout_digest(state.layout) or data != state.data:
            state.workspace.notice = ''
            state.workspace.notices.pop(state.workspace.active, None)
        state.layout, state.data = config, data
        state.workspace.layout = config
        st.caption(f'Background: {state.background_name}')
        st.caption(state.workspace.origins[state.workspace.active])
        dirty_count = sum(state.workspace.saved.get(k) != layout_digest(v)
                          for k, v in state.workspace.drafts.items() if k != 'none')
        st.caption('Alterações não salvas' if state.workspace.dirty else 'Diagramação sem alterações pendentes')
        if dirty_count:
            st.caption(f'{dirty_count} background(s) com diagramação não salva.')
    if state.workspace.notice:
        st.info(state.workspace.notice)
    if state.editor_error:
        st.warning(state.editor_error)
    try:
        issues = collect_issues(config, data, state.background)
        if state.workspace.notice:
            issues += (Issue('layout', 'space', 'error', tuple(config['safe_area_mm'])),)
        state.logger.record(state.workspace.active, issues)
        counts = summary(issues)
        st.caption('Diagnóstico: '+(' · '.join(f'{LABELS[k]}: {v}' for k, v in counts.items()) if counts else 'sem problemas detectados'))
        if state.module == 'Diagnóstico':
            with st.sidebar:
                show_diagnostic_details(issues)
    except Exception:
        issues = ()
        st.warning('Diagnóstico indisponível. Confira o texto, as fontes e o background.')
    try:
        scene = build_scene(config, data, state.background, state.workspace.active, state.selected, ROOT / 'templates')
        component()(data=scene, key='visual_editor', on_edit_change=handle_visual_event)
        st.caption('Editor interativo em mm. Use Exportação para conferir a prévia fiel do PDF antes de imprimir.')
    except Exception:
        st.error('Não foi possível compor o editor. Verifique fontes, textos e larguras no painel lateral.')
    if state.show_map and state.background:
        try:
            st.image(occupancy_preview(state.background, config.get('background_fit', 'contain'),
                     analyze(state.background, config.get('background_fit', 'contain')), config, data),
                     caption='Mapa: verde = baixa ocupação; vermelho = textura/bordas; azul = blocos. Não integra o PDF.')
        except Exception:
            st.warning('Mapa indisponível para esta configuração.')
    if state.module == 'Exportação':
        signature = scene_revision(config, data, state.workspace.active)
        if st.button('Atualizar prévia', type='primary'):
            try:
                state.preview = generate_preview(config, data, state.background)
                state.preview_signature = signature
            except Exception as exc:
                st.error(f'Não foi possível gerar: {exc}')
        if 'preview' in state:
            current = state.get('preview_signature') == signature
            if not current:
                st.warning('Há alterações pendentes. Atualize a prévia para exportar o certificado atual.')
            if state.preview.notices:
                with st.expander('Avisos do motor PDF'):
                    for notice in state.preview.notices:
                        st.write(notice)
            st.image(state.preview.png, caption='Prévia fiel do PDF — A4 horizontal', width='stretch')
            st.download_button('Exportar PDF', state.preview.pdf, 'certificate.pdf', 'application/pdf', disabled=not current)
        else:
            st.info('Clique em Atualizar prévia para gerar o PDF vetorial com o motor existente.')


if __name__ == '__main__':
    main()

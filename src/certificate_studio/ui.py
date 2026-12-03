"""Run with: python -m streamlit run src/certificate_studio/ui.py"""
from copy import deepcopy
import json

import streamlit as st

from certificate_studio import photo_panels, composition_panels
from certificate_studio.history import History
from certificate_studio.backgrounds import background_id
from certificate_studio.core.adaptive import analyze, occupancy_preview
from certificate_studio.editor import ROOT, editable_layout, generate_preview
from certificate_studio.layout_diagnostics import DiagnosticLogger, Issue, LABELS, collect_issues, summary
from certificate_studio.models import Template
from certificate_studio.persistence import LayoutSession, WorkspaceStore, layout_digest
from certificate_studio.ui_panels import (
    MODULES, adaptation_panel, background_panel, diagnostic_panel, element_panel,
    show_diagnostic_details, templates_panel,
)
from certificate_studio.visual_editor import apply_event, build_scene, component, locate, scene_revision


def history_action(action):
    state = st.session_state
    try:
        if action == 'save':
            if state.workspace.active != 'none':
                state.workspace.save_current()
            state.project_store.save(state)
        else:
            state.layout, state.photo_adjustments = state.history.restore(
                state.workspace.active, -1 if action == 'undo' else 1)
            state.workspace.layout = state.layout
            state.revision += 1
            try:
                locate(state.layout, state.selected)
            except ValueError:
                state.selected = state.layout['fields'][0]['key']
        state.editor_error = ''
    except ValueError as exc:
        state.editor_error = str(exc)


def handle_visual_event():
    state = st.session_state
    value = state.get('visual_editor')
    event = value.get('edit') if isinstance(value, dict) else getattr(value, 'edit', None)
    if event is None:
        return
    try:
        if state.get('history') is None:
            state.history = History()
            state.history.record(state.workspace.active, state.layout, state.get('photo_adjustments', {}))
        revision = scene_revision(state.layout, state.data, state.workspace.active)
        if event.get('revision') != revision:
            raise ValueError('Stale event')
        if event.get('action') in ('undo','redo','save'):
            history_action(event['action'])
            return
        updated, selected = apply_event(state.layout, state.data, event, revision, ROOT / 'templates')
        state.layout, state.selected = updated, selected
        state.workspace.layout = updated
        state.history.record(state.workspace.active, updated, state.get('photo_adjustments', {}))
        state.workspace.notice = ''
        state.workspace.notices.pop(state.workspace.active, None)
        field, _, _ = locate(updated, selected)
        state.module = ('Ornamentos' if field.get('asset') else 'Fotografias e efeitos' if field.get('kind') else
                        'Assinaturas' if field['type'] == 'signature' else 'Diagramação')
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
        state.project_store = WorkspaceStore(ROOT)
        state.project_store.restore(state)
    # Keep the selection when a module hides its selectbox (widget cleanup).
    state.selected = state.selected
    if state.get('honoree'):
        state.honoree = state.honoree
    try:
        photo_panels.initialize(ROOT, state)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        st.error(f'Dados privados não carregados; arquivos preservados: {exc}')
        return
    if 'history' not in state:
        state.history = History()
    state.history.record(state.workspace.active, state.layout, state.photo_adjustments)
    with st.sidebar:
        st.radio('Módulo', [*MODULES, *photo_panels.MODULES, *composition_panels.MODULES], key='module')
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
        state.history.record(state.workspace.active, state.layout, state.photo_adjustments)
        config, data = deepcopy(state.layout), deepcopy(state.data)
        previous_effects = deepcopy(state.photo_adjustments)
        photo_panels.composition_panel(ROOT, state, config, data)
        try:
            if state.module in photo_panels.MODULES:
                photo_panels.panel(ROOT, state, config, data)
            elif state.module in composition_panels.MODULES:
                composition_panels.panel(ROOT, state, config)
            elif state.module == 'Background':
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
        try:
            if state.module in [*photo_panels.MODULES, *composition_panels.MODULES] or config.get('composition') != state.layout.get('composition'):
                Template.from_config(config, ROOT/'templates')
        except (ValueError, TypeError, KeyError) as exc:
            st.error(f'Alteração rejeitada: {exc}')
            config = deepcopy(state.layout)
            state.photo_adjustments = previous_effects
        if layout_digest(config) != layout_digest(state.layout) or data != state.data:
            state.workspace.notice = ''
            state.workspace.notices.pop(state.workspace.active, None)
        try:
            photo_panels.refresh_photos(ROOT, state, config, data)
        except (ValueError, OSError, TypeError) as exc:
            data.pop('_photos', None)
            st.warning(f'Fotografias pendentes: {exc}')
        state.layout, state.data = config, data
        state.workspace.layout = config
        state.history.record(state.workspace.active, config, state.photo_adjustments)
        try:
            state.project_store.save(state)
        except (OSError, ValueError, TypeError) as exc:
            st.warning(f'Projeto não salvo: {exc}')
        st.caption(f'Background: {state.background_name}')
        st.caption(state.workspace.origins[state.workspace.active])
        dirty_count = sum(state.workspace.saved.get(k) != layout_digest(v)
                          for k, v in state.workspace.drafts.items() if k != 'none')
        st.caption('Alterações não salvas' if state.workspace.dirty else 'Diagramação sem alterações pendentes')
        if dirty_count:
            st.caption(f'{dirty_count} background(s) com diagramação não salva.')
    if state.pop('composition_refresh', False):
        state.revision += 1
        st.rerun()
    if state.workspace.notice:
        st.info(state.workspace.notice)
    if state.editor_error:
        st.warning(state.editor_error)
    undo, redo, save = st.columns(3)
    undo.button('Desfazer', disabled=not state.history.available(state.workspace.active,-1),
                on_click=history_action, args=('undo',))
    redo.button('Refazer', disabled=not state.history.available(state.workspace.active,1),
                on_click=history_action, args=('redo',))
    save.button('Salvar projeto', key='editor_save_layout',
                on_click=history_action, args=('save',))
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
                export_data = deepcopy(data)
                if config.get('photo_layers'):
                    student = photo_panels.selected_student(state)
                    if student is None:
                        raise ValueError('Selecione o homenageado e confirme o cadastro e as fotografias.')
                    export_data['_photos'] = photo_panels.photo_data(ROOT, state.roster, student, config, state.photo_adjustments)
                    export_data['_photo_labels'] = photo_panels.photo_caption_data(state.roster,config)
                state.preview = generate_preview(config, export_data, state.background)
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

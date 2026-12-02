"""Compact controls for the local ornament library and global painter order."""
import streamlit as st
from .composition import (import_asset, add_asset, duplicate_asset, delete_asset,
                          layer_keys, reorder)

MODULES = ['Ornamentos', 'Camadas']


def panel(root, state, config):
    if state.module == 'Ornamentos':
        uploads = st.file_uploader('PNG transparentes', type=['png'], accept_multiple_files=True)
        if st.button('Importar ornamentos', disabled=not uploads):
            for upload in uploads:
                import_asset(root, upload.getvalue())
        paths = sorted((root/'assets/decorative').glob('**/*.png'))
        category = st.selectbox('Categoria / estilo', ['Todos', *sorted({p.parent.relative_to(root/'assets/decorative').as_posix() for p in paths})])
        paths = [p for p in paths if category == 'Todos' or p.parent.relative_to(root/'assets/decorative').as_posix() == category]
        if paths:
            columns = st.columns(3)
            for index, chosen in enumerate(paths):
                with columns[index % 3]:
                    st.image(str(chosen), width='stretch')
                    if st.button('Inserir objeto', key='insert_'+str(chosen)):
                        identity = import_asset(root, chosen.read_bytes())
                        state.selected = add_asset(config, root, identity)
                        state.composition_refresh = True
        else:
            st.caption('Importe PNGs locais para começar.')
        items = config.get('decorative_layers', [])
        if not items:
            return
        keys = [d['key'] for d in items]
        selected = st.selectbox('Ornamento selecionado', keys,
            index=keys.index(state.selected) if state.selected in keys else 0, key=f'decoration_{state.revision}')
        state.selected = selected
        item = next(d for d in items if d['key'] == selected)
        prefix = f'{selected}_{state.revision}'
        item['locked'] = st.checkbox('Bloqueado', item.get('locked',False), key=prefix+'_locked')
        if not item['locked']:
            for k,label in [('x_mm','X (mm)'),('y_mm','Y (mm)')]:
                item[k] = st.number_input(label, value=float(item[k]), min_value=0., key=prefix+k)
            width = st.number_input('Largura proporcional (mm)', value=float(item['width_mm']), min_value=.1, key=prefix+'width')
            item['height_mm'] *= width/item['width_mm']
            item['width_mm'] = width
            item['rotation'] = st.slider('Rotação (graus)', -180.,180.,float(item.get('rotation',0)),key=prefix+'rotation')
            st.caption('A imagem girada mantém a proporção dentro da área do objeto.')
            item['opacity'] = st.slider('Opacidade', 0.,1.,float(item.get('opacity',1)),key=prefix+'opacity')
        if st.button('Duplicar ornamento'):
            state.selected = duplicate_asset(config, selected)
            state.composition_refresh = True
        if st.button('Excluir ornamento', disabled=item['locked']):
            delete_asset(config, selected)
            state.selected = config['fields'][0]['key']
            state.composition_refresh = True
    else:
        st.caption('Background protegido · lista do fundo para a frente')
        keys = layer_keys(config)
        selected = st.selectbox('Camada selecionada', keys,
            index=keys.index(state.selected) if state.selected in keys else 0, key=f'layer_{state.revision}')
        state.selected = selected
        for label,action in [('Trazer para frente','front'),('Avançar camada','forward'),
                             ('Recuar camada','backward'),('Enviar para trás','back')]:
            if st.button(label):
                reorder(config, selected, action)
        st.caption(' → '.join(layer_keys(config)))

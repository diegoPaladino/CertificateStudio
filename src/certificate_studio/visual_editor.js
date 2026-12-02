export default function(component) {
  const {parentElement, data, setTriggerValue} = component;
  const root = parentElement.querySelector('.certificate-editor');
  const NS = 'http://www.w3.org/2000/svg';
  const make = (tag, attrs={}, parent=null) => {
    const node = document.createElementNS(NS, tag);
    for (const [k,v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (parent) parent.appendChild(node);
    return node;
  };
  if (!root._svg) {
    root._svg = make('svg', {viewBox:'0 0 297 210', role:'application', 'aria-label':'Editor visual do certificado', tabindex:0}, root);
    root._image = make('image', {x:0,y:0,width:297,height:210}, root._svg);
    root._layers = make('g', {}, root._svg);
    root._status = document.createElement('div'); root._status.className='status'; root.appendChild(root._status);
  }
  const svg=root._svg;
  // Background node persists across text edits; its URI changes only with artwork/fit.
  if (root._image.getAttribute('href') !== data.background) root._image.setAttribute('href', data.background);
  for (const font of data.fonts) {
    const known = root._fonts ??= new Set();
    if (!known.has(font.family)) {
      const face = new FontFace(font.family, `url(${font.src})`);
      face.load().then(f => document.fonts.add(f)).catch(()=>{root._status.textContent='Fonte não carregada no navegador. Confira a prévia PDF.';});
      known.add(font.family);
    }
  }
  root._layers.replaceChildren();
  let selected=data.selected, drag=null;
  const point=e=>{
    const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse());
    return {x:p.x,y:p.y};
  };
  const highlight=()=>{
    root._layers.querySelectorAll('[data-selection]').forEach(rect=>{
      const group=data.groups.find(g=>g.key===rect.dataset.selection);
      rect.setAttribute('visibility',group.hits.some(h=>h.key===selected)?'visible':'hidden');
    });
  };
  for (const group of data.groups) {
    const node=make('g', {'data-group':group.key}, root._layers);
    for (const hit of group.hits) {
      const [x,y,width,height]=hit.box;
      make('rect',{x,y,width,height:Math.max(height,1),fill:'transparent','data-element':hit.key},node);
    }
    if(group.image) {
      const [x,y,width,height]=group.box;
      make('image',{x,y,width,height,href:group.image,'data-element':group.key},node);
    }
    if(group.placeholder) {
      const [x,y,width,height]=group.box;
      make('rect',{x,y,width,height,fill:'#edf2f7',stroke:'#64748b','stroke-width':.3,'stroke-dasharray':'2 1','data-element':group.key},node);
      const label=make('text',{x:x+width/2,y:y+height/2,'text-anchor':'middle','font-size':3,fill:'#475569','data-element':group.key},node);
      label.textContent=group.placeholder;
    }
    if(group.rule) {
      const [x,y,w]=group.rule;
      make('line',{x1:x,y1:y,x2:x+w,y2:y,stroke:group.lines[0].color,'stroke-width':25.4/72*.5,'data-element':group.key},node);
    }
    for(const line of group.lines) {
      const text=make('text',{x:line.x.join(' '),y:line.y,'font-size':line.size,
        'font-family':line.family,'font-weight':line.weight,'font-style':line.style,
        fill:line.color,'xml:space':'preserve','data-element':line.key},node);
      text.textContent=line.text;
    }
    const [x,y,width,height]=group.box;
    make('rect',{x,y,width,height,fill:'none',stroke:'#2563eb','stroke-width':.4,
      'stroke-dasharray':'1.5 1','pointer-events':'none','data-selection':group.key},node);
    node.onpointerdown=e=>{
      if(e.button!==0)return;
      e.preventDefault();
      selected=e.target.closest('[data-element]')?.dataset.element||group.key;
      highlight();
      if(group.locked) {
        svg.focus();
        setTriggerValue('edit',{selected,revision:data.revision});
        return;
      }
      drag={group,node,start:point(e),dx:0,dy:0,pointer:e.pointerId};
      svg.setPointerCapture(e.pointerId);
      svg.focus();
    };
  }
  highlight();
  svg.onpointermove=e=>{
    if(!drag)return;
    const p=point(e), [x,y,w,h]=drag.group.box, [sx,sy,sw,sh]=data.safe;
    // SVG CTM gives millimeters at every zoom and rendered size.
    drag.dx=Math.max(sx-x,Math.min(sx+sw-x-w,p.x-drag.start.x));
    drag.dy=Math.max(sy-y,Math.min(sy+sh-y-h,p.y-drag.start.y));
    drag.node.setAttribute('transform',`translate(${drag.dx} ${drag.dy})`);
    root._status.textContent=`ΔX ${drag.dx.toFixed(2)} mm · ΔY ${drag.dy.toFixed(2)} mm`;
  };
  const finish=e=>{
    if(!drag)return;
    const event={selected,dx:drag.dx,dy:drag.dy,revision:data.revision};
    drag=null;
    if(svg.hasPointerCapture(e.pointerId))svg.releasePointerCapture(e.pointerId);
    // Only one backend event on release, never during pointermove.
    setTriggerValue('edit',event);
  };
  svg.onpointerup=finish;
  svg.onpointercancel=e=>{
    if(drag)drag.node.removeAttribute('transform');
    drag=null;
    if(svg.hasPointerCapture(e.pointerId))svg.releasePointerCapture(e.pointerId);
  };
  svg.onkeydown=e=>{
    if(e.target.matches('input,textarea,select,[contenteditable="true"]'))return;
    const mod=e.ctrlKey||e.metaKey;
    const key=e.key.toLowerCase();
    const action=mod&&key==='z'?(e.shiftKey?'redo':'undo'):
      mod&&key==='y'?'redo':mod&&key==='s'?'save':e.key==='Delete'?'delete':null;
    if(action) {
      e.preventDefault();
      setTriggerValue('edit',{selected,action,revision:data.revision});
      return;
    }
    const steps={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};
    if(!steps[e.key]||!selected)return;
    e.preventDefault();
    const [dx,dy]=steps[e.key],scale=e.shiftKey?1:.1;
    setTriggerValue('edit',{selected,dx:dx*scale,dy:dy*scale,revision:data.revision});
  };
  root._status.textContent='Clique para selecionar · arraste para mover · setas: 0,1 mm · Shift+setas: 1 mm';
  return ()=>{svg.onpointermove=null;svg.onpointerup=null;svg.onpointercancel=null;svg.onkeydown=null;};
}

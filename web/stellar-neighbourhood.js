/* The system's neighbours, seen in the catalogue frame. Distances are
   light years. The planar chart keeps radial distance and right ascension. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasStellarNeighbourhood = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function neighbourhood() {
  'use strict';
  const t = (key, values={}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values) ??
    key.replace(/\{(\w+)\}/g, (_,name)=>values[name]);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  const colour = {O:'#97caff', B:'#a6cfff', A:'#c1deff', F:'#fff1d0', G:'#ffda81', K:'#ffaa72',
    M:'#ff8066', D:'#e3f6ff', L:'#cd8c64'};
  const rad = Math.PI/180;
  const clamp = (x,min,max) => Math.max(min,Math.min(max,x));
  const fmt = x => {
    const value=(Math.abs(x)<.05?0:x).toFixed(1);
    return globalThis.AtlasFormatting?.localDecimal?.(value) ?? value;
  };
  const distance = row => t('{distance} ly',{distance:fmt(row.ly)});
  const spectral = row => row.kind+(row.companion?' + '+row.companion:'');
  const label = row => [row.name, spectral(row), distance(row)].join(' · ');
  const sorted = rows => [...rows].sort((a,b)=>a.ly-b.ly || a.id.localeCompare(b.id));

  function position(row, flat, yaw, pitch) {
    const a = row.ra*rad + (flat ? 0 : yaw);
    const b = flat ? 0 : row.dec*rad;
    const x = Math.cos(a)*Math.cos(b)*row.ly;
    const y = Math.sin(a)*Math.cos(b)*row.ly;
    const z = Math.sin(b)*row.ly;
    return flat ? [x,-y,0] : [x, -Math.sin(pitch)*y-Math.cos(pitch)*z,
      Math.sin(pitch)*z-Math.cos(pitch)*y];
  }

  // A fixed-size, vector print sheet. Keys follow distance order and are
  // displaced independently of the dots, so even coincident stars stay put.
  function chart(rows) {
    const width=2020, height=1320, cx=602, cy=671, scale=10.6;
    const stars=sorted(rows).map((row,i)=>{
      const [x,y]=position(row,true,0,0);
      return {x:cx+x*scale,y:cy+y*scale,row,number:i+1};
    });
    const title=t('Stellar neighbourhood');
    const svg=[`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">
      <title>${esc(title)}</title><rect width="100%" height="100%" fill="#fffdf7"/>
      <g font-family="sans-serif" fill="#213447">
      <text x="52" y="64" font-size="38" font-weight="bold">${esc(title)}</text>
      <text x="52" y="101" font-size="21">${esc(t('Distance and right ascension from home'))}</text>`];
    for (let r=10;r<=50;r+=10) {
      svg.push(`<circle cx="${cx}" cy="${cy}" r="${r*scale}" stroke="#93a5ae" fill="none"/>
        <text x="${cx+6}" y="${cy-r*scale-6}" font-size="16">${esc(distance({ly:r}))}</text>`);
    }
    for(let i=0;i<12;i++) {
      const a=i*Math.PI/6;
      svg.push(`<path d="M${cx} ${cy}l${530*Math.cos(a)} ${-530*Math.sin(a)}" stroke="#bac5c9" stroke-dasharray="3 6"/>
        <text text-anchor="middle" x="${cx+567*Math.cos(a)}" y="${cy+6-567*Math.sin(a)}" font-size="17">${i*30}°</text>`);
    }
    const blocked=stars.map(({x,y})=>[x,y]);
    for(let i=1;i<=5;i++) blocked.push([cx+15,cy-i*106-14],[cx+44,cy-i*106-14]);
    const count=Math.ceil(stars.length/2);
    for (const {x,y,row,number} of stars) {
      let px=x,py=y;
      for(let i=0;i<200;i++){
        const a=i*2.4, radius=23+6*Math.floor(i/5);
        px=x+Math.cos(a)*radius;py=y+Math.sin(a)*radius;
        if(px>22 && px<1170 && py>115 && py<1250 &&
           !blocked.some(([u,v])=>Math.abs(u-px)<29 && Math.abs(v-py)<23)) break;
      }
      blocked.push([px,py]);
      const tx=1192+410*Math.floor((number-1)/count), ty=145+Math.min(43,1100/count)*((number-1)%count);
      const name=[...row.name];
      const length=name.length>17?' textLength="191" lengthAdjust="spacingAndGlyphs"':'';
      svg.push(`<path d="M${x} ${y}L${px} ${py}" stroke="#455b67"/>
        <circle cx="${x}" cy="${y}" r="${number===1?10:6}" fill="${colour[row.kind]}" stroke="#25374a" stroke-width="2"/>
        <text x="${px}" y="${py+6}" font-size="18" font-weight="bold" text-anchor="middle" paint-order="stroke" stroke="#fffdf7" stroke-width="5">${number}</text>
        <g font-size="19"><text x="${tx}" y="${ty}" fill="#566b7e">${number}</text>
        <text x="${tx+38}" y="${ty}"${length}>${esc(row.name)}</text>
        <text x="${tx+246}" y="${ty}">${esc(spectral(row))}</text>
        <text text-anchor="end" x="${tx+384}" y="${ty}">${esc(distance(row))}</text></g>`);
    }
    svg.push(`<text x="1192" y="90" font-size="23" font-weight="bold">${esc(t('Systems by distance'))}</text>
      <text x="52" y="1290" font-size="20">${esc(t('D · White dwarf   L · Brown dwarf   + · Binary system'))}</text></g></svg>`);
    return svg.join('');
  }

  async function download(rows, png) {
    const source = URL.createObjectURL(new Blob([chart(rows)],{type:'image/svg+xml;charset=utf-8'}));
    let url=source;
    try {
      const a=document.createElement('a');
      a.download=`${t('stellar-neighbourhood')}.svg`;
      if(png){
        const img=new Image();
        img.src=source;
        await img.decode();
        const canvas=document.createElement('canvas');
        canvas.width=img.naturalWidth;canvas.height=img.naturalHeight;
        canvas.getContext('2d').drawImage(img,0,0);
        const image=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
        if(!image) throw Error(t('The chart could not be drawn.'));
        url=URL.createObjectURL(image);
        a.download=`${t('stellar-neighbourhood')}.png`;
      }
      a.href=url;a.click();
    } finally {
      setTimeout(()=>{ URL.revokeObjectURL(source);if(url!==source) URL.revokeObjectURL(url); },30000);
    }
  }

  function map(canvas, choose) {
    const ctx=canvas.getContext('2d');
    const camera=()=>({yaw:.2,pitch:.54,zoom:1,dx:0,dy:0});
    let view=camera(), flat=false, selected='home', rows=[], dots=[], hits=[], drag=null, hover=null;
    function draw(){
      const {width:w,height:h}=canvas.getBoundingClientRect();
      if(!w || !h || !rows.length)return;
      const dpr=Math.min(2,globalThis.devicePixelRatio||1);
      if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){
        canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);
      }
      ctx.setTransform(dpr,0,0,dpr,0,0);
      const size=Math.min(w,h), s=(size-48)*view.zoom/100;
      const cx=w/2+view.dx, cy=h/2+view.dy;
      const project=row=>{
        const [x,y,z]=position(row,flat,view.yaw,view.pitch);
        return {row,x:cx+x*s,y:cy+y*s,z};
      };
      dots=rows.map(project).sort((a,b)=>a.z-b.z);
      const bg=ctx.createRadialGradient(w/2,h/2,0,w/2,h/2,Math.max(w,h)*.65);
      bg.addColorStop(0,'#152c43');bg.addColorStop(1,'#09121f');
      ctx.fillStyle=bg;ctx.fillRect(0,0,w,h);
      ctx.font='11px sans-serif';
      for(let ly=10;ly<=50;ly+=10){
        ctx.strokeStyle='rgba(162,195,219,.35)';
        ctx.beginPath();ctx.ellipse(cx,cy,s*ly,s*ly*(flat?1:Math.abs(Math.sin(view.pitch))),0,0,Math.PI*2);ctx.stroke();
        ctx.fillStyle='#afc6d5';
        ctx.fillText(String(ly),cx+ly*s-7,cy+15);
      }
      if(!flat) for(const dot of dots) {
        const p=project({...dot.row,ly:dot.row.ly*Math.cos(dot.row.dec*rad),dec:0});
        ctx.strokeStyle='rgba(151,191,214,.23)';
        ctx.beginPath();ctx.moveTo(dot.x,dot.y);ctx.lineTo(p.x,p.y);ctx.stroke();
      }
      const occupied=Array.from({length:5},(_,i)=>[cx+(i+1)*s*10-8,cy+3,16,14]);
      hits=[];
      const priority=row=>row.id===selected?6:row.id==='home'?5:row.inhabited?3:row.visible?2:1;
      for(const {x,y,z,row} of dots) {
        const r=row.id==='home'?6:(row.visible?3.7:2.6)*(1+z/190);
        const fill=colour[row.kind];
        const enabled=row.id===selected || row.id===hover;
        ctx.beginPath();ctx.arc(x,y,r,0,2*Math.PI);
        ctx.shadowBlur=enabled?14:row.visible?9:3;ctx.shadowColor=fill;
        ctx.fillStyle=fill;ctx.fill();ctx.shadowBlur=0;
        if(row.companion){
          ctx.fillStyle=colour[row.companion];ctx.beginPath();ctx.arc(x+r+3,y-2,r*.62,0,2*Math.PI);ctx.fill();
        }
        if(row.inhabited || enabled) {
          ctx.beginPath();ctx.arc(x,y,r+6,0,2*Math.PI);
          ctx.strokeStyle=row.inhabited?'#69e3bc':'#f1f7ff';ctx.lineWidth=enabled?2:1;ctx.stroke();ctx.lineWidth=1;
        }
        occupied.push([x-6,y-6,12,12]);
      }
      const labels=[...dots].sort((a,b)=>priority(b.row)-priority(a.row)||a.row.ly-b.row.ly);
      // Faint stars can always be inspected. Leave room around the named ones.
      const budget=Math.max(6,Math.floor(w*h/16000));
      for (const {x,y,row} of labels) {
        if(hits.length>=budget && priority(row)===1 && row.id!==hover)continue;
        if (x<0||x>w||y<0||y>h) continue;
        const strong=priority(row)>=4 || row.id===hover;
        ctx.font=(strong?'bold 12':'11')+'px sans-serif';
        const short=[...row.name].length>18?[...row.name].slice(0,17).join('')+'…':row.name;
        const text=label({...row,name:short});
        const len=ctx.measureText(text).width+8;
        const places=[[x+11,y-21],[x-len-11,y-21],[x+11,y+4],[x-len-11,y+4],[x-len/2,y-34],[x-len/2,y+16]];
        if(strong) places.push([clamp(x-len/2,3,w-len-3),clamp(y-28,3,h-21)]);
        for(const [i,[u,v]] of places.entries()){
          if(u<2||v<2||u+len>w-2||v+18>h-2)continue;
          if((i<6 || row.id!==selected) && occupied.some(([a,b,c,d])=>a<u+len && a+c>u && b<v+19 && b+d>v))continue;
          occupied.push([u,v,len,19]);hits.push({u,v,len,row});
          ctx.fillStyle=strong?'#223f55':'rgba(10,22,36,.84)';ctx.fillRect(u,v,len,18);
          ctx.fillStyle=row.inhabited?'#83e7c5':strong?'#fff4d7':'#c9dae9';
          ctx.fillText(text,u+4,v+13);break;
        }
      }
    }
    function at(event){
      const box=canvas.getBoundingClientRect(),x=event.clientX-box.left,y=event.clientY-box.top;
      const closest=dots.map(p=>({row:p.row,d:Math.hypot(p.x-x,p.y-y)})).sort((a,b)=>a.d-b.d)[0];
      if(closest?.d<=10)return closest.row;
      return hits.find(p=>p.u<=x&&p.u+p.len>=x&&p.v<=y&&p.v+18>=y)?.row;
    }
    const rotate=(dx,dy)=>{view.yaw+=dx;view.pitch=clamp(view.pitch+dy,-1.56,1.56);draw();};
    function zoom(factor,anchor) {
      const {width:w,height:h}=canvas.getBoundingClientRect();
      const p=anchor || dots.find(d=>d.row.id===selected);
      const next=clamp(view.zoom*factor,.72,5), ratio=next/view.zoom;
      if(next<=1){view.dx=0;view.dy=0;}
      else if(p){
        view.dx=(p.x-w/2)*(1-ratio)+view.dx*ratio;
        view.dy=(p.y-h/2)*(1-ratio)+view.dy*ratio;
      }
      view.zoom=next;draw();
    }
    canvas.onpointerdown=e=>{
      if(e.button!==0)return;
      canvas.setPointerCapture(e.pointerId);
      drag={x:e.clientX,y:e.clientY,moved:false,row:at(e)};hover=null;
    };
    canvas.onpointermove=e=>{
      if(!drag) {
        const row=at(e);
        if(row?.id!==hover){
          hover=row?.id;canvas.title=row?label(row):flat?t('Distance and right ascension from home'):t('Drag to rotate. Use the wheel to zoom.');
          canvas.style.cursor=row?'pointer':flat?'default':'grab';draw();
        }
        return;
      }
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
      if(!drag.moved && Math.hypot(dx,dy)<4)return;
      drag={x:e.clientX,y:e.clientY,moved:true};
      if(!flat)rotate(dx*.009,dy*.009);
      else if(view.zoom>1){
        view.dx+=dx;view.dy+=dy;draw();
      }
    };
    canvas.onpointerup=()=>{const row=drag&&!drag.moved&&drag.row;drag=null;if(row)choose(row.id);};
    canvas.onlostpointercapture=()=>{drag=null;};
    canvas.onpointerleave=()=>{hover=null;draw();};
    canvas.onwheel=e=>{e.preventDefault();zoom(Math.exp(-e.deltaY*.001),{x:e.offsetX,y:e.offsetY});};
    canvas.onkeydown=e=>{
      const keys={ArrowLeft:[-.14,0],ArrowRight:[.14,0],ArrowUp:[0,-.14],ArrowDown:[0,.14]};
      if(keys[e.key]&&!flat)rotate(...keys[e.key]);
      else if(['+','='].includes(e.key))zoom(1.2);
      else if(e.key==='-')zoom(1/1.2);
      else if(e.key==='Home')view=camera();
      else return;
      e.preventDefault();draw();
    };
    const observer=new ResizeObserver(draw);
    observer.observe(canvas);
    return {
      update(items,id){
        const changed=selected!==id;
        rows=items;selected=id;draw();
        const point=dots.find(d=>d.row.id===id);
        if(changed && point && view.zoom>1){
          view.dx+=canvas.clientWidth/2-point.x;view.dy+=canvas.clientHeight/2-point.y;draw();
        }
      },
      mode(twoD){flat=twoD;view=camera();draw();},
      reset(){view=camera();draw();},zoom,
      stop(){observer.disconnect();}
    };
  }

  function open(host, model, context) {
    const $=s=>host.querySelector(s);
    const action=key=>$('[data-near="'+key+'"]');
    const field=key=>$('[data-near-field="'+key+'"]');
    let draft={rows:[model.home,...model.systems],edits:model.edits,id:'home'};
    let saved=JSON.stringify(draft.edits), revision=model.revision;
    let editing=null, busy=false, closed=false, flat=false, scene;
    const history=[];
    const current=()=>draft.rows.find(r=>r.id===draft.id);
    const dirty=()=>JSON.stringify(draft.edits)!==saved;
    const invalid=()=>$('.near-fields :invalid');
    const button=(key,name,help,style='secondary')=>`<button type="button" class="btn btn-sm btn-${style}"
      data-near="${key}" title="${esc(t(help))}">${esc(t(name))}</button>`;
    const option=(key,text,value)=>`<option value="${esc(key)}" ${value===key?'selected':''}>${esc(text)}</option>`;
    const text=(key,name,row,min,max)=>`<label title="${esc(t(name))}"><span>${esc(t(name))}</span>
      <input data-near-field="${key}" value="${esc(row[key])}" required
      ${min==null?'type="text" maxlength="80" pattern=".*\\S.*"':`type="number" step="any" min="${min}" max="${max}"`}></label>`;
    const kind=(key,name,row)=>`<label title="${esc(t(name))}">${esc(t(name))}
      <select data-near-field="${key}">${key==='companion'?option('',t('None'),row[key]||''):''}
        ${Object.keys(model.classes).map(k=>option(k,({D:t('White dwarf'),L:t('Brown dwarf')})[k]||k,row[key])).join('')}
      </select></label>`;
    const note=message=>{$('[data-near-status]').textContent=message;};
    function remember(){
      history.push(structuredClone(draft));
      if(history.length>60)history.shift();
    }
    function pick(id){
      if(busy||invalid())return;
      draft.id=id;form();
    }
    function controls(){
      const row=current();
      const bad=invalid();
      const picker=$('[data-near-pick]');
      picker.innerHTML=sorted(draft.rows).map(r=>option(r.id,(r.inhabited?'◆ ':'')+label(r),row.id)).join('');
      picker.disabled=busy||!!bad;
      action('undo').disabled=busy||!history.length;
      action('add').disabled=busy||!!bad||draft.rows.filter(r=>r.id.startsWith('a')).length>=model.max_added;
      action('save').disabled=busy||!!bad||!dirty();
      for(const k of ['png','svg','home','sky']) if(action(k)) action(k).disabled=busy||!!bad;
      if(bad)note(t('Enter a value')+' · '+bad.closest('label').textContent.trim()+
        (bad.min?' ('+bad.min+'–'+bad.max+')':''));
      else note(dirty()?t('Unsaved form edits'):t('{count} {count|one:neighbouring system|other:neighbouring systems}',{count:draft.rows.length-1}));
      const card=$('[data-near-info]');
      const klass=k=>({D:t('White dwarf'),L:t('Brown dwarf')})[k]||k;
      const parts=[[t('Spectral class'),[klass(row.kind),klass(row.companion)].filter(Boolean).join(' + ')],
        [t('Distance'),distance(row)]];
      if(row.ly)parts.push([t('Apparent magnitude'),fmt(row.magnitude)],
        [t('From home'),row.visible?t('Visible to the naked eye'):t('Telescope needed')]);
      if(row.id.startsWith('s'))parts.push([t('Right ascension'),fmt(row.ra)+'°'],[t('Declination'),fmt(row.dec)+'°']);
      card.innerHTML=parts.map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('');
      scene.update(draft.rows,draft.id);
    }
    function visibleList(){
      const nearby=draft.rows.filter(r=>r.visible).sort((a,b)=>a.magnitude-b.magnitude);
      if(!nearby.length)return '';
      return `<section class="near-visible"><h3>${esc(t('Visible to the naked eye'))}</h3>
        ${nearby.map(r=>`<button class="btn btn-ghost btn-sm" type="button" data-select-near="${r.id}" title="${esc(label(r))}">
        <span>${esc(r.name)}</span><span>${esc(spectral(r))}</span><span>${esc(distance(r))}</span></button>`).join('')}</section>`;
    }
    function form(focus=false) {
      editing=null;
      const row=current(), added=row.id.startsWith('a');
      $('.near-fields').innerHTML=`<dl class="near-info" data-near-info></dl>`+
        (row.id==='home'?`<p class="system-period">${esc(t('Your home system follows the orrery.'))}</p>
          ${button('home','Edit star system','Edit the stars, planets and moons in the orrery.')}${visibleList()}`:
        `<div class="sky-fields">${text('name','Name',row)}
          ${added?kind('kind','Spectral class',row)+kind('companion','Companion star',row)+
            text('ly','Distance (ly)',row,.1,model.radius)+text('ra','Right ascension (°)',row,0,360)+text('dec','Declination (°)',row,-90,90):''}</div>
          <label class="near-inhabited" title="${esc(t('Mark this system with a green ring.'))}">
            <input type="checkbox" data-near-field="inhabited" ${row.inhabited?'checked':''}>${esc(t('Inhabited'))}</label>
          <label class="near-note" title="${esc(t('Lore note'))}">${esc(t('Lore note'))}
            <textarea rows="3" data-near-field="note" maxlength="1000">${esc(row.note)}</textarea></label>
          ${button('remove','Remove star','Remove this system from the neighbourhood.')}`);
      $('.system-controls').scrollTop=0;
      if(focus){field('name').focus();field('name').select();}
      controls();
    }
    function record(row) {
      const {name,note,inhabited,kind,companion,ly,ra,dec}=row;
      draft.edits[row.id]={name,note,inhabited};
      if(!row.id.startsWith('a'))return;
      Object.assign(draft.edits[row.id],{kind,companion,ly,ra,dec});
      const absolute=model.classes[kind];
      const pair=companion?2.5*Math.log10(1+10**(.4*(absolute-model.classes[companion]))):0;
      row.magnitude=absolute-pair+5*Math.log10(ly/(model.parsec*10));
      row.visible=row.magnitude<=model.limit;
    }
    function add(){
      let i=1;
      while(draft.edits['a'+i])i++;
      const row={id:'a'+i,name:t('Star')+' '+i,kind:'G',companion:null,ly:10+i,ra:137*i%360,
        dec:(i*29)%120-60,inhabited:false,note:''};
      draft.rows.push(row);draft.id=row.id;record(row);form(true);
    }
    function toggleMap(){
      action('mode').textContent=flat?t('3D view'):t('2D chart');
      action('mode').title=flat?t('Rotate the neighbourhood in three dimensions.'):t('Distance and right ascension from home');
      $('[data-near-guide]').textContent=flat?t('Distance and right ascension from home'):
        t('Drag to rotate. Use the wheel to zoom.');
      $('canvas').title=$('[data-near-guide]').textContent;
      scene.mode(flat);
    }
    async function run(key){
      if(busy||closed)return;
      if(['back','home','sky'].includes(key)){
        if((dirty()||invalid())&&!await context.confirm({title:t('Discard changes?'),description:t('Unsaved form edits'),
          confirmLabel:t('Discard')}))return;
        if(!closed)context.back(key);
      } else if(key==='undo'){
        if(history.length){draft=history.pop();form();}
      } else if(key==='add'){remember();add();}
      else if(key==='remove'){
        remember();
        if(draft.id.startsWith('a'))delete draft.edits[draft.id];
        else draft.edits[draft.id]=null;
        draft.rows=draft.rows.filter(r=>r.id!==draft.id);
        draft.id='home';form();
      } else if(key==='mode'){flat=!flat;toggleMap();}
      else if(key==='fit')scene.reset();
      else if(key==='in'||key==='out')scene.zoom(key==='in'?1.25:.8);
      else if(key==='save'){
        busy=true;$('.system-controls').inert=true;controls();note(t('Saving…'));
        try{
          const result=await context.save({revision,edits:draft.edits});
          if(closed)return;
          revision=result.revision;
          draft.rows=[result.home,...result.systems];draft.edits=result.edits;
          saved=JSON.stringify(result.edits);
        } finally {
          busy=false;
          if(!closed){$('.system-controls').inert=false;form();}
        }
        note(t('Saved'));
      } else if(key==='png'||key==='svg')await download(draft.rows,key==='png');
    }
    function draw(){
      scene?.stop();
      host.hidden=false;
      host.setAttribute('aria-label',t('Stellar neighbourhood'));
      host.innerHTML=`<div class="near-stage">
        <div class="system-actions">
          ${button('mode','2D chart','Distance and right ascension from home')}
          ${button('out','−','Zoom out') }${button('in','+','Zoom in')}
          ${button('fit','Reset view','Reset view')}
        </div>
        <canvas tabindex="0" role="img" aria-label="${esc(t('Stellar neighbourhood'))}" aria-describedby="near-guide"></canvas>
        <p class="system-period" id="near-guide" data-near-guide></p>
        <div class="system-actions">
          ${button('png','PNG','Download the projected chart with its distance rings and key.')}
          ${button('svg','SVG','Download the projected chart with its distance rings and key.')}
          ${button('sky','Night sky','Label visible neighbours in the night sky.')}
        </div>
      </div>
      <div class="system-controls"><label class="system-picker"><span>${esc(t('Stellar neighbourhood'))}</span>
        <select data-near-pick title="${esc(t('Select a star'))}"></select></label>
        ${button('add','Add star','Add a nearby system to this world.')}
        <div class="near-fields"></div>
        <p class="system-period">${esc(t('D · White dwarf   L · Brown dwarf   + · Binary system'))}</p>
      </div>
      <div class="system-actions system-foot">
        ${button('back','Back','Return to Sky & planet.','ghost')}
        <span role="status" data-near-status></span>
        ${button('undo','Undo','Undo the last system edit.')}
        ${button('save','Save','Save changes to the stellar neighbourhood.','primary')}
      </div>`;
      scene=map($('canvas'),pick);
      $('[data-near-pick]').onchange=e=>pick(e.target.value);
      const fields=$('.near-fields');
      fields.onfocusout=()=>{editing=null;};
      fields.oninput=event=>{
        const el=event.target,key=el.dataset.nearField;
        if(busy||!key)return;
        if(el!==editing){remember();editing=el;}
        const row=current();
        if(el.validity.valid){
          row[key]=el.type==='number'?el.valueAsNumber:el.type==='checkbox'?el.checked:
            key==='companion'?el.value||null:el.value;
          record(row);
        }
        controls();
      };
      form();toggleMap();
    }
    host.onclick=e=>{
      const selection=e.target.closest('[data-select-near]')?.dataset.selectNear;
      if(selection){pick(selection);$('[data-near-pick]').focus();return;}
      const key=e.target.closest('[data-near]')?.dataset.near;
      if(key)run(key).catch(err=>{if(!closed)note(err.message);});
    };
    draw();$('[data-near-pick]').focus();
    return {requestClose:()=>run('back'),translate:draw,close(){
      closed=true;scene.stop();host.onclick=null;host.hidden=true;host.replaceChildren();
      host.setAttribute('aria-label',t('Edit star system'));
    }};
  }
  return {open,position,chart};
}));

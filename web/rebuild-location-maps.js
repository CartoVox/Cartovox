/* Geographic evidence is a preview, never an identity decision. */
'use strict';
(() => {
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
  const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const NS='http://www.w3.org/2000/svg', colors={before:'#ffcc70',after:'#75e1ff'};
  function valid(point){return Array.isArray(point)&&point.length===2&&point.every(Number.isFinite)&&Math.abs(point[0])<=90&&Math.abs(point[1])<=180;}
  function near(x,center){return x+360*Math.round((center-x)/360);}
  function project(lines,center){return lines.map(line=>{let previous=center;return line.filter(valid).map(point=>{const x=near(point[1],previous);previous=x;return [x,-point[0]];});}).filter(line=>line.length);}
  function fit(lines){
    const points=lines.flat().filter(valid);if(!points.length)return [-180,-90,360,180];
    const longitudes=points.map(point=>(point[1]+360)%360).sort((a,b)=>a-b);
    let gap=-1,start=longitudes[0];
    for(let i=0;i<longitudes.length;i++){const next=longitudes[(i+1)%longitudes.length]+(i===longitudes.length-1?360:0);if(next-longitudes[i]>gap){gap=next-longitudes[i];start=next%360;}}
    const xs=longitudes.map(x=>x<start?x+360:x),ys=points.map(p=>-p[0]);
    let x=(Math.min(...xs)+Math.max(...xs))/2; x=near(x,0);
    const y=(Math.min(...ys)+Math.max(...ys))/2;
    // A long route can travel outside the smallest longitude arc containing
    // its vertices. Include its continuous traced path when choosing the view.
    const traced=project(lines,x).flat().map(point=>point[0]);
    const span=Math.max(...traced)-Math.min(...traced);
    if(span>360-gap+0.000001)x=near((Math.min(...traced)+Math.max(...traced))/2,0);
    const width=Math.min(360,Math.max(points.length===1?10:2,Math.max(360-gap,span)*1.4,(Math.max(...ys)-Math.min(...ys))*2.8));
    return [x-width/2,Math.max(-90,Math.min(90-width/2,y-width/4)),width,width/2];
  }
  // Flat snapshots use frame degrees to register paths against the saved pixels.
  // Keep every vertex on the open sheet. On a torus, continue each segment
  // across the nearest copy in both axes, then clip it at the picture edges.
  function sheetPaths(lines, wraps) {
    const result=[];
    for(const line of lines) {
      const points=line.filter(valid);
      for(let i=0;i<points.length;i++) {
        if(i===0 && points.length>1) continue;
        const [lat,lon]=points[Math.max(0,i-1)], [nextLat,nextLon]=points[i];
        const x=wraps?near(nextLon,lon):nextLon;
        const y=wraps?nextLat+180*Math.round((lat-nextLat)/180):nextLat;
        const xs=x>180?[-360,0]:x< -180?[0,360]:[0];
        const ys=y>90?[-180,0]:y< -90?[0,180]:[0];
        for(const dx of xs) for(const dy of ys) {
          const segment=[[lon+dx,-lat-dy]];
          if(i>0) segment.push([x+dx,-y-dy]);
          result.push(segment);
        }
      }
    }
    return result;
  }
  function fitSheet(lines) {
    const points=lines.flat().filter(valid);
    if(!points.length) return [-180,-90,360,180];
    const xs=points.map(p=>p[1]), ys=points.map(p=>-p[0]);
    const left=Math.min(...xs), right=Math.max(...xs), top=Math.min(...ys), bottom=Math.max(...ys);
    const width=Math.min(360,Math.max(10,(right-left)*1.4,(bottom-top)*2.8));
    return [Math.max(-180,Math.min(180-width,(left+right-width)/2)),
      Math.max(-90,Math.min(90-width/2,(top+bottom-width/2)/2)),width,width/2];
  }
  function element(tag,attributes={},text){const node=document.createElementNS(NS,tag);for(const [key,value] of Object.entries(attributes))node.setAttribute(key,String(value));if(text!==undefined)node.textContent=text;return node;}
  function add(host,tag,text){const node=document.createElement(tag);node.textContent=text;host.append(node);return node;}
  function geometry(snapshot,row,side){
    const record=row[side];if(!record)return {lines:[],reason:'No record on this side.'};
    if(row.category==='settlement')return valid(record.position)?{lines:[[record.position]]}:{lines:[],reason:'Saved coordinates unavailable.'};
    const value=snapshot?.[side]?.routes?.records?.[`route:${record.tier}:${record.id}`];
    return value&&Array.isArray(value.lines)&&value.lines.every(line=>Array.isArray(line)&&line.every(valid))&&value.lines.some(line=>line.length>=2)?{...value,lines:value.lines.filter(line=>line.length>=2)}:{lines:[],reason:'Saved route path unavailable or excluded by preview limits. No endpoint shortcut is drawn.'};
  }
  function render(host,snapshot,row,state={}){
    if(snapshot?.version!==1)snapshot=null;
    const signature=JSON.stringify([row.category,row.before,row.after]);
    if(state.signature!==signature){delete state.view;state.signature=signature;}
    const detail=document.createElement('details');detail.className='continuity-location-maps';detail.open=!!state.open;host.append(detail);
    add(detail,'summary',t('Compare locations on maps'));
    let built=false;
    function build(){
      if(built)return;built=true;
      const shapes={before:geometry(snapshot,row,'before'),after:geometry(snapshot,row,'after')};
      add(detail,'p',snapshot?.version===1?snapshot.notice:t('This older report has no saved land or route previews. Available settlement coordinates are shown on a geographic grid; build a new comparison for complete map evidence.'));
      for(const side of ['before','after']){const routes=snapshot?.[side]?.routes;if(routes&&(routes.omitted||routes.invalid))add(detail,'p',t(side==='before'?'Original route coverage: {omitted} paths unavailable or over preview limits; {invalid} malformed records excluded.':'Rebuilt route coverage: {omitted} paths unavailable or over preview limits; {invalid} malformed records excluded.',{omitted:routes.omitted||0,invalid:routes.invalid||0}));}
      const legend=add(detail,'p',t('● Original — gold   ■ Rebuilt — blue'));legend.className='location-map-legend';
      add(detail,'p',t('Both maps use the same view. Drag to pan, or focus a map and use arrow keys. + / − zoom; Home fits the locations.'));
      const controls=document.createElement('div');controls.className='btn-row';detail.append(controls);
      const sheet=snapshot?.projection==='flat';
      const shifts=sheet?[0]:[-360,0,360];
      const views=[],fitView=(sheet?fitSheet:fit)([...shapes.before.lines,...shapes.after.lines]);let view=state.view?.slice()||fitView.slice();
      const download=add(detail,'a',t('Download location comparison SVG'));download.className='btn btn-ghost btn-sm';download.download='location-comparison.svg';
      const description=add(detail,'p','');description.setAttribute('role','status');description.setAttribute('aria-label',t('Location map view'));
      function button(label,action){const node=add(controls,'button',t(label));node.type='button';node.className='btn btn-ghost btn-sm';node.addEventListener('click',action);return node;}
      function zoom(factor){const width=Math.max(0.1,Math.min(360,view[2]*factor));view=[view[0]+(view[2]-width)/2,view[1]+(view[3]-width/2)/2,width,width/2];draw();}
      button('Fit locations',()=>{view=fitView.slice();draw();});button('Whole world',()=>{view=[-180,-90,360,180];draw();});button('Zoom in',()=>zoom(0.5));button('Zoom out',()=>zoom(2));
      for(const side of ['before','after']){
        const figure=document.createElement('figure');detail.insertBefore(figure,download);
        const label=side==='before'?t('Original geography'):t('Rebuilt geography');
        const svg=element('svg',{role:'img',tabindex:'0','aria-label':t('{label}. Original and rebuilt locations. Use arrow keys to pan, plus or minus to zoom, Home to fit.',{label}),preserveAspectRatio:'xMidYMid meet'});figure.append(svg);
        add(figure,'figcaption',label);views.push({svg,side});
        const record=row[side];add(figure,'p',record?`${t(side==='before'?'Original: {name} ({id})':'Rebuilt: {name} ({id})',{name:record.name,id:record.id})}${valid(record.position)?` · ${record.position[0]}°, ${record.position[1]}°`:''}`:t('No record on this side.'));
        if(shapes[side].reason)add(figure,'p',shapes[side].reason);
        if(shapes[side].simplified)add(figure,'p',t('Route preview simplified from {count} saved points; bends may be omitted. Identity comparison uses the complete path fingerprint.',{count:shapes[side].source_points}));
        if(!snapshot?.[side]?.land_png)add(figure,'p',t('Land backdrop unavailable. Grid only.'));
        svg.addEventListener('keydown',event=>{
          if(event.key==='Home'){view=fitView.slice();}
          else if(event.key==='+'||event.key==='='){event.preventDefault();zoom(0.5);return;}
          else if(event.key==='-'){event.preventDefault();zoom(2);return;}
          else if(['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(event.key)){view=view.slice();view[event.key==='ArrowLeft'||event.key==='ArrowRight'?0:1]+=(event.key==='ArrowLeft'||event.key==='ArrowUp'?-1:1)*view[2]/8;}
          else return;
          event.preventDefault();draw();
        });
        let drag=null;
        svg.addEventListener('pointerdown',event=>{if(event.button!==0)return;drag={x:event.clientX,y:event.clientY,view:view.slice()};svg.setPointerCapture(event.pointerId);});
        svg.addEventListener('pointermove',event=>{if(!drag)return;const box=svg.getBoundingClientRect();view=[drag.view[0]-(event.clientX-drag.x)*drag.view[2]/box.width,drag.view[1]-(event.clientY-drag.y)*drag.view[3]/box.height,...drag.view.slice(2)];draw();});
        svg.addEventListener('pointerup',()=>{drag=null;});svg.addEventListener('pointercancel',()=>{if(drag){view=drag.view;drag=null;draw();}});
      }
      function draw(){
        view[0]=sheet?Math.max(-180,Math.min(180-view[2],view[0])):near(view[0]+view[2]/2,0)-view[2]/2;view[1]=Math.max(-90,Math.min(90-view[3],view[1]));state.view=view.slice();
        for(const {svg,side} of views){
          svg.replaceChildren();svg.setAttribute('viewBox',view.join(' '));
          svg.append(element('rect',{x:view[0],y:view[1],width:view[2],height:view[3],fill:'#1b2b3b'}));
          const png=snapshot?.[side]?.land_png;
          for(const shift of shifts){
            if(typeof png==='string'&&png.startsWith('data:image/png;base64,'))svg.append(element('image',{href:png,x:-180+shift,y:-90,width:360,height:180,preserveAspectRatio:'none'}));
            for(let x=-180;x<=180;x+=30)svg.append(element('line',{x1:x+shift,y1:-90,x2:x+shift,y2:90,stroke:'#cbd5df','stroke-opacity':0.18,'stroke-width':view[2]/700}));
          }
          for(let y=-90;y<=90;y+=30)svg.append(element('line',{x1:view[0],y1:y,x2:view[0]+view[2],y2:y,stroke:'#cbd5df','stroke-opacity':0.18,'stroke-width':view[2]/700}));
          for(const name of ['before','after'])for(const line of (sheet ? sheetPaths(shapes[name].lines,snapshot.wraps) : project(shapes[name].lines,view[0]+view[2]/2))){
            for(const shift of shifts){
              if(row.category==='route')svg.append(element('polyline',{points:line.map(p=>`${p[0]+shift},${p[1]}`).join(' '),fill:'none',stroke:colors[name],'stroke-width':view[2]/(name==='before'?80:130),'stroke-dasharray':name==='before'?`${view[2]/40} ${view[2]/70}`:'none','stroke-linejoin':'round','data-location-side':name}));
              else {const [x,y]=line[0],size=view[2]/45;svg.append(name==='before'?element('circle',{cx:x+shift,cy:y,r:size,fill:'none',stroke:colors[name],'stroke-width':size/3,'data-location-side':name}):element('rect',{x:x+shift-size/2,y:y-size/2,width:size,height:size,fill:colors[name],'data-location-side':name}));}
            }
          }
        }
        description.textContent=t('Shared view: {longitude}° longitude × {latitude}° latitude. Map proximity does not confirm identity.',{longitude:decimalText(view[2].toFixed(2)),latitude:decimalText(view[3].toFixed(2))});
        const exported=element('svg',{xmlns:NS,width:960,height:370,viewBox:'0 0 960 370'});
        exported.append(element('title',{},t('Location comparison: {before} / {after}',{before:row.before?.name||t('No original record'),after:row.after?.name||t('No rebuilt record')})));
        exported.append(element('rect',{width:960,height:370,fill:'#1b2b3b'}));
        views.forEach(({svg,side},index)=>{const clone=svg.cloneNode(true);clone.removeAttribute('tabindex');clone.setAttribute('x',String(index*480));clone.setAttribute('y','40');clone.setAttribute('width','480');clone.setAttribute('height','240');exported.append(clone);exported.append(element('text',{x:index*480+12,y:24,fill:'white','font-size':15},t(side==='before'?'Original: {name}':'Rebuilt: {name}',{name:(row[side]?.name||t('No record')).slice(0,48)+((row[side]?.name||'').length>48?'…':'')})));});
        views.forEach(({side},index)=>exported.append(element('text',{x:index*480+12,y:291,fill:'white','font-size':12},shapes[side].reason?t('Location geometry unavailable'):shapes[side].simplified?t('Simplified route preview'):t('Saved location geometry'))));
        exported.append(element('text',{x:12,y:310,fill:'white','font-size':14},t('Original: gold circle / dashed path. Rebuilt: blue square / solid path. North at top.')));
        exported.append(element('text',{x:12,y:335,fill:'white','font-size':14},t('Saved comparison evidence. Land downsampled; routes may be simplified. Proximity is not identity.')));
        exported.append(element('text',{x:12,y:357,fill:'white','font-size':12},t('View center: {latitude}° latitude, {longitude}° longitude. Span: {width}° × {height}°.',{latitude:decimalText(unsignedZero((-view[1]-view[3]/2).toFixed(2))),longitude:decimalText(unsignedZero(near(view[0]+view[2]/2,0).toFixed(2))),width:decimalText(view[2].toFixed(2)),height:decimalText(view[3].toFixed(2))})));
        download.href='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(exported));
      }
      draw();
    }
    detail.addEventListener('toggle',()=>{state.open=detail.open;if(detail.open)build();});if(detail.open)build();
    return detail;
  }
  if(typeof module!=='undefined')module.exports={fit,project,valid,sheetPaths,fitSheet};
  if(typeof window!=='undefined')window.AtlasRebuildLocationMaps={render,geometry};
})();

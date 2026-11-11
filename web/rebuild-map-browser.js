/* Map navigation chooses a review record; the existing review owns all writes. */
'use strict';
(() => {
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const NS='http://www.w3.org/2000/svg',SIZE=20;
  function near(x,center){return x+360*Math.round((center-x)/360);}
  function cluster(entries,view){
    const bins=new Map();
    for(const entry of entries){
      const x=(near(entry.point[1],view[0]+view[2]/2)-view[0])/view[2]*600,y=(-entry.point[0]-view[1])/view[3]*300;
      if(x<0||x>600||y<0||y>300)continue;
      const key=`${Math.min(11,Math.floor(x/50))}:${Math.min(5,Math.floor(y/50))}`;
      if(!bins.has(key))bins.set(key,{x:0,y:0,entries:[]});
      const bin=bins.get(key);bin.x+=x;bin.y+=y;bin.entries.push(entry);
    }
    return [...bins.values()].map(bin=>({...bin,x:bin.x/bin.entries.length,y:bin.y/bin.entries.length}));
  }
  function add(host,tag,text){const node=document.createElement(tag);if(text!==undefined)node.textContent=text;host.append(node);return node;}
  function svgNode(tag,attrs={},text){const node=document.createElementNS(NS,tag);for(const [key,value] of Object.entries(attrs))node.setAttribute(key,String(value));if(text!==undefined)node.textContent=text;return node;}
  function create(host,options){
    const section=add(host,'details');section.className='continuity-map-browser';add(section,'summary',options.candidates?t('Pick a candidate on the map'):t('Browse results on the map'));
    let rows=[],snapshot=null,entries=[],view=[-180,-90,360,180],picked=[],pickPage=0,ready=false,disabled=false,selected=null,drag=null;
    add(section,'p',options.candidates?t('Choose a marker, then a candidate to fill the preview. Pairing and identity confirmation are separate actions.'):t('Choose a marker, then a record to open its review. This map follows all filtered results, including other list pages.'));
    const coverage=add(section,'p');coverage.setAttribute('role','status');coverage.setAttribute('aria-label',t('Map result coverage'));
    const controls=add(section,'div');controls.className='btn-row';
    const sideLabel=add(section,'label',t('Map geography')),side=add(sideLabel,'select');side.setAttribute('aria-label',t('Map geography'));
    for(const [value,label] of [['after','Rebuilt locations'],['before','Original locations']])add(side,'option',t(label)).value=value;
    sideLabel.hidden=!!options.candidates;
    const svg=svgNode('svg',{viewBox:'0 0 600 300',tabindex:'0',role:'group','aria-label':options.candidates?t('Candidate map. Arrow keys pan; plus and minus zoom; Home shows the world.'):t('Result map. Arrow keys pan; plus and minus zoom; Home shows the world.')});section.append(svg);
    const help=add(section,'details');add(help,'summary',t('Map symbols and controls'));
    add(help,'p',(options.candidates?(options.origin?.position?t('The gold ring shows the original settlement; blue markers show rebuilt candidates.'):t('Blue markers show rebuilt candidates.')):t('Gold markers show original locations; blue markers show rebuilt locations.'))+' '+t('Circles show settlements. Diamonds mark a saved point near the middle of a route preview, not its full path. Numbers group nearby records; zoom in or choose from the list. Drag to pan; arrow keys and +/− work when the map is focused.'));
    const status=add(section,'p',t('Choose a map marker to see its records.'));status.setAttribute('role','status');status.setAttribute('aria-label',t('Map selection'));
    const choices=add(section,'div');choices.className='map-browser-choices';
    const nav=add(section,'div');nav.className='btn-row';
    function button(host,label,action){const node=add(host,'button',t(label));node.type='button';node.className='btn btn-ghost btn-sm';node.addEventListener('click',action);return node;}
    function zoom(factor){const w=Math.max(.1,Math.min(360,view[2]*factor));view=[view[0]+(view[2]-w)/2,view[1]+(view[3]-w/2)/2,w,w/2];clearPick();draw();}
    button(controls,'Whole world',()=>{view=[-180,-90,360,180];clearPick();draw();});
    button(controls,'Zoom in',()=>zoom(.5));button(controls,'Zoom out',()=>zoom(2));
    const back=button(nav,'Previous map records',()=>{pickPage--;drawChoices();}),next=button(nav,'Next map records',()=>{pickPage++;drawChoices();});
    function clearPick(){picked=[];pickPage=0;drawChoices();}
    function drawChoices(){
      choices.replaceChildren();pickPage=Math.max(0,Math.min(pickPage,Math.ceil(picked.length/SIZE)-1));
      const range={count:picked.length,first:pickPage*SIZE+1,last:Math.min(picked.length,(pickPage+1)*SIZE)};
      status.textContent=picked.length?(options.candidates?t('{count} records at this marker · {first}–{last} shown. Choose one to preview.',range):t('{count} records at this marker · {first}–{last} shown. Choose one to review.',range)):selected?t('Last map choice: {name}. No identity decision was made by the map.',{name:selected.name}):t('Choose a map marker to see its records.');
      for(const entry of picked.slice(pickPage*SIZE,(pickPage+1)*SIZE)){
        const node=button(choices,t(options.candidates?'Preview {name} · {id} · {tier}':'Review {name} · {id} · {tier}',{name:entry.name,id:entry.id,tier:entry.tier}),()=>{if(disabled)return;selected={key:entry.key,name:entry.name};options.onChoose(entry.key);});node.dataset.mapRecord=entry.key;node.disabled=disabled;
      }
      back.disabled=disabled||pickPage===0;next.disabled=disabled||(pickPage+1)*SIZE>=picked.length;nav.hidden=!picked.length;
    }
    function collect(){
      entries=[];let missing=0;
      for(const row of rows){
        const record=row[side.value];if(!record||!row.review_key){missing++;continue;}
        const shape=window.AtlasRebuildLocationMaps.geometry(snapshot,row,side.value),points=shape.lines.flat();
        if(!points.length){missing++;continue;}
        entries.push({key:row.review_key,name:record.name,id:record.id,tier:record.tier,category:row.category,point:points[Math.floor(points.length/2)]});
      }
      const backdrop=snapshot?.[side.value]?.land_png;
      const counts={located:entries.length,count:rows.length,missing};
      coverage.textContent=(options.candidates
        ?(missing?t('{located} of {count} filtered candidates have locations on this side; {missing} unavailable here.',counts):t('{located} of {count} filtered candidates have locations on this side.',counts))
        :(missing?t('{located} of {count} filtered results have locations on this side; {missing} unavailable here.',counts):t('{located} of {count} filtered results have locations on this side.',counts)))
        +` ${backdrop?t('Saved land preview.'):t('No land backdrop; geographic grid only.')} ${t('Route markers use bounded saved previews.')}`;
    }
    function draw(){
      if(!ready)return;
      view[0]=near(view[0]+view[2]/2,0)-view[2]/2;view[1]=Math.max(-90,Math.min(90-view[3],view[1]));
      svg.replaceChildren();svg.dataset.geoView=view.join(' ');
      svg.append(svgNode('rect',{width:600,height:300,fill:'#1b2b3b'}));
      const png=snapshot?.[side.value]?.land_png;
      for(const shift of [-360,0,360]){
        if(typeof png==='string'&&png.startsWith('data:image/png;base64,'))svg.append(svgNode('image',{href:png,x:(-180+shift-view[0])/view[2]*600,y:(-90-view[1])/view[3]*300,width:360/view[2]*600,height:180/view[3]*300,preserveAspectRatio:'none'}));
        for(let lon=-180;lon<=180;lon+=30){const x=(lon+shift-view[0])/view[2]*600;svg.append(svgNode('line',{x1:x,y1:0,x2:x,y2:300,stroke:'#cbd5df','stroke-opacity':.2}));}
      }
      for(let lat=-90;lat<=90;lat+=30){const y=(lat-view[1])/view[3]*300;svg.append(svgNode('line',{x1:0,y1:y,x2:600,y2:y,stroke:'#cbd5df','stroke-opacity':.2}));}
      const origin=options.origin?.position;
      if(Array.isArray(origin)&&origin.every(Number.isFinite)){const x=(near(origin[1],view[0]+view[2]/2)-view[0])/view[2]*600,y=(-origin[0]-view[1])/view[3]*300;svg.append(svgNode('circle',{cx:x,cy:y,r:18,fill:'none',stroke:'#ffcc70','stroke-width':4}));}
      for(const bin of cluster(entries,view)){
        const label=bin.entries.length===1?bin.entries[0].name:t('{count} nearby records',{count:bin.entries.length});
        const group=svgNode('g',{role:'button',tabindex:disabled?'-1':'0','aria-label':label,'aria-disabled':String(disabled),'data-map-marker':bin.entries.map(e=>e.key).join(' ')});
        const x=Math.max(24,Math.min(576,bin.x)),y=Math.max(24,Math.min(276,bin.y));
        group.append(svgNode('circle',{cx:x,cy:y,r:24,fill:'transparent'}));
        if(bin.entries.length===1&&bin.entries[0].category==='route')group.append(svgNode('path',{d:`M ${x} ${y-12} L ${x+12} ${y} L ${x} ${y+12} L ${x-12} ${y} Z`,fill:side.value==='before'?'#ffcc70':'#75e1ff'}));
        else group.append(svgNode('circle',{cx:x,cy:y,r:bin.entries.length>1?19:10,fill:side.value==='before'?'#ffcc70':'#75e1ff'}));
        if(bin.entries.length>1)group.append(svgNode('text',{x,y:y+6,'text-anchor':'middle','font-size':18,fill:'#12202c','pointer-events':'none'},bin.entries.length));
        group.append(svgNode('title',{},label));
        function choose(){if(disabled)return;picked=bin.entries;pickPage=0;drawChoices();choices.querySelector('button')?.focus();}
        group.addEventListener('click',()=>{if(!svg.suppressClick)choose();});group.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();event.stopPropagation();choose();}});svg.append(group);
      }
    }
    side.addEventListener('change',()=>{clearPick();collect();draw();});
    svg.addEventListener('keydown',event=>{if(event.target!==svg)return;if(event.key==='Home')view=[-180,-90,360,180];else if(event.key==='+'||event.key==='='){event.preventDefault();zoom(.5);return;}else if(event.key==='-'){event.preventDefault();zoom(2);return;}else if(['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(event.key)){view=view.slice();view[event.key==='ArrowLeft'||event.key==='ArrowRight'?0:1]+=(event.key==='ArrowLeft'||event.key==='ArrowUp'?-1:1)*view[2]/8;}else return;event.preventDefault();clearPick();draw();});
    svg.addEventListener('pointerdown',event=>{if(event.button!==0)return;svg.suppressClick=false;drag={x:event.clientX,y:event.clientY,view:view.slice(),pointerId:event.pointerId};});
    svg.addEventListener('pointermove',event=>{if(!drag)return;const dx=event.clientX-drag.x,dy=event.clientY-drag.y;if(Math.hypot(dx,dy)<5)return;svg.suppressClick=true;if(!svg.hasPointerCapture(drag.pointerId))svg.setPointerCapture(drag.pointerId);const box=svg.getBoundingClientRect();view=[drag.view[0]-dx*drag.view[2]/box.width,drag.view[1]-dy*drag.view[3]/box.height,...drag.view.slice(2)];clearPick();draw();});
    svg.addEventListener('pointerup',()=>{drag=null;});svg.addEventListener('pointercancel',()=>{if(drag){view=drag.view;drag=null;draw();}});
    section.addEventListener('toggle',()=>{if(section.open){ready=true;collect();draw();}});
    return {update(data,values,busy=false){snapshot=data?.version===1?data:null;rows=values;disabled=busy;if(selected&&!rows.some(row=>row.review_key===selected.key))selected=null;clearPick();if(ready){collect();draw();}controls.querySelectorAll('button').forEach(node=>node.disabled=busy);side.disabled=busy;},section};
  }
  if(typeof module!=='undefined')module.exports={cluster};
  if(typeof window!=='undefined')window.AtlasRebuildMapBrowser={create};
})();

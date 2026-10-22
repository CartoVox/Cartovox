/* Size proposals remain read-only until the author applies their dimensions. */
(function(root,factory) {
  const api=Object.freeze(factory());
  if(typeof module!=='undefined' && module.exports)module.exports=api;
  if(root)root.AtlasBriefSizing=api;
}(typeof globalThis!=='undefined'?globalThis:this,function() {
  'use strict';
  const fields=['mode','measure','unit','distance','height','width','percent'];
  const copy=value=>JSON.parse(JSON.stringify(value));
  function create(context={}) {
    const drafts=new Map();let active=true;
    const esc=context.escapeHtml || (value=>String(value ?? '').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[char])));
    const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t(key,values)
      ?? key.replace(/\{(\w+)\}/g,(_match,key)=>String(values[key]));
    const current=id=>(context.rows?.() || []).find(row=>row.region.id===id);
    function draft(id) {
      if(!drafts.has(id))drafts.set(id,{mode:'set',measure:'radius',unit:'km',
        distance:String(current(id)?.region.radius_km || 500),height:'1000',width:'1000',percent:'100',token:0});
      return drafts.get(id);
    }
    function markup(region,open=false) {
      if(!['circle','rect'].includes(region.shape))return '';
      const row=draft(region.id),circle=region.shape==='circle';
      const input=(field,label,value)=>`<label><span data-i18n="${esc(label)}">${esc(label)}</span><input type="number" data-sizing-field="${field}" value="${esc(value)}" min="${field==='percent'?'10':'0'}" ${field==='percent'?'max="1000"':''} step="any"></label>`;
      return `<details class="thesis-place-sizing" ${open?'open':''}><summary data-i18n="Size in distance units">Size in distance units</summary>
        <div class="thesis-place-fields">
          <label><span data-i18n="Sizing method">Sizing method</span><select data-sizing-field="mode"><option value="set" ${row.mode==='set'?'selected':''} data-i18n="Set dimensions">Set dimensions</option><option value="scale" ${row.mode==='scale'?'selected':''} data-i18n="Scale current area">Scale current area</option></select></label>
          ${circle?`<label><span data-i18n="Circle measurement">Circle measurement</span><select data-sizing-field="measure"><option value="radius" ${row.measure==='radius'?'selected':''} data-i18n="Radius">Radius</option><option value="diameter" ${row.measure==='diameter'?'selected':''} data-i18n="Diameter">Diameter</option></select></label>${input('distance','Requested circle distance',row.distance)}`:
            input('height','Requested height',row.height)+input('width','Requested width',row.width)}
          <label><span data-i18n="Size distance unit">Size distance unit</span><select data-sizing-field="unit"><option value="km" ${row.unit==='km'?'selected':''}>km</option><option value="miles" ${row.unit==='miles'?'selected':''} data-i18n="Miles">Miles</option></select></label>
          ${input('percent','Scale of current size (%)',row.percent)}
        </div>
        <div class="thesis-place-actions"><button type="button" class="btn btn-ghost btn-sm" data-sizing-calculate data-i18n="Calculate size">Calculate size</button><button type="button" class="btn btn-ghost btn-sm" data-sizing-apply data-i18n="Apply size">Apply size</button></div>
        <p class="side-note" data-sizing-status role="status"></p>
        <p class="side-note" data-i18n="Calculate, review, then Apply size. Rectangle height follows a meridian; width follows the centre parallel on your planet. Scaling multiplies the current radius or both angular spans. Bounds and pole crossings are checked. Coordinates, descriptions, effects and ground controls stay as supplied.">Calculate, review, then Apply size. Rectangle height follows a meridian; width follows the centre parallel on your planet. Scaling multiplies the current radius or both angular spans. Bounds and pole crossings are checked. Coordinates, descriptions, effects and ground controls stay as supplied.</p>
      </details>`;
    }
    function capture(id) {
      const area=current(id)?.region,row=draft(id);
      if(!area || !['circle','rect'].includes(area.shape))throw Error(t('Choose a circular or rectangular area.'));
      const number=field=>{
        const value=Number(row[field]);
        if(!String(row[field]).trim() || !Number.isFinite(value) || value<=0
          || field==='percent' && (value<10 || value>1000))throw Error(t('Enter positive distances, or a scale from 10% to 1,000%.'));
        return value;
      };
      const region=copy(area);
      const sizing={region,mode:row.mode};
      if(row.mode==='scale')sizing.percent=number('percent');
      else Object.assign(sizing,{unit:row.unit},area.shape==='circle'
        ?{measure:row.measure,distance:number('distance')}:{height:number('height'),width:number('width')});
      return {...copy(context.inputs?.() || {}),sizing};
    }
    const signature=id=>JSON.stringify(capture(id));
    function sync(host) {
      for(const node of host?.querySelectorAll?.('[data-place-id]') || []) {
        const id=node.dataset.placeId,row=draft(id),panel=node.querySelector('.thesis-place-sizing');
        if(!panel)continue;
        for(const field of fields) {
          const input=panel.querySelector(`[data-sizing-field="${field}"]`);
          if(input)input.disabled=row.busy || (field==='percent'?row.mode!=='scale':field!=='mode' && row.mode==='scale');
        }
        let valid=false;
        try{valid=Boolean(row.result && row.signature===signature(id));}catch(_error){/* Calculate reports validation. */}
        panel.querySelector('[data-sizing-apply]').disabled=!valid || row.busy;
        panel.querySelector('[data-sizing-calculate]').disabled=!context.fetch || row.busy;
        const message=row.result?.radius_km!=null
          ?t('Calculated radius: {radius} km. Apply size to accept.',{radius:Number(row.result.radius_km.toFixed(3))})
          :t('Calculated height: {height}°, width: {width}°. Apply size to accept.',{
            height:Number(row.result?.lat_span_deg?.toFixed(6)),width:Number(row.result?.lon_span_deg?.toFixed(6))});
        panel.querySelector('[data-sizing-status]').textContent=row.error || (valid?message
          :row.applied?t('Size applied.'):row.result?t('Area or setup changed. Calculate size again.'):'');
      }
    }
    function change(event) {
      const field=event.target?.dataset?.sizingField;
      if(!fields.includes(field))return false;
      const id=event.target.closest('[data-place-id]')?.dataset.placeId;
      if(!current(id))return true;
      const row=draft(id);Object.assign(row,{[field]:event.target.value,result:null,error:'',applied:false});
      row.token++;sync(context.host?.());return true;
    }
    async function calculate(id) {
      const row=draft(id),token=++row.token;
      Object.assign(row,{busy:true,result:null,error:'',applied:false});sync(context.host?.());
      try {
        const payload=capture(id),key=JSON.stringify(payload);
        const response=await context.fetch('/api/brief/sizing',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
        const result=await response.json();
        if(!active || token!==row.token || !current(id))return;
        if(!response.ok)throw Error(result.error || t('Could not calculate the size.'));
        if(key!==signature(id))throw Error(t('Area or setup changed. Calculate size again.'));
        const keys=payload.sizing.region.shape==='circle'?['radius_km']:['lat_span_deg','lon_span_deg'];
        const bounds={radius_km:[10,2500],lat_span_deg:[.1,90],lon_span_deg:[.1,180]};
        if(result.shape!==payload.sizing.region.shape || keys.some(key=>typeof result.sizes?.[key]!=='number'
          || !Number.isFinite(result.sizes[key]) || result.sizes[key]<bounds[key][0] || result.sizes[key]>bounds[key][1]))throw Error(t('Could not calculate the size.'));
        row.result=Object.fromEntries(keys.map(key=>[key,result.sizes[key]]));row.signature=key;
      }catch(error){if(active && token===row.token && current(id))row.error=String(error.message || error);}
      finally{if(active && current(id)){row.busy=false;sync(context.host?.());}}
    }
    function click(event) {
      const calculateButton=event.target?.closest?.('[data-sizing-calculate]'),apply=event.target?.closest?.('[data-sizing-apply]');
      if(!calculateButton && !apply)return false;
      const id=event.target.closest('[data-place-id]')?.dataset.placeId,row=draft(id);
      if(calculateButton){if(!row.busy)context.trackWork?.(()=>calculate(id),{control:calculateButton,notice:false});}
      else try{
        if(!row.busy && row.result && row.signature===signature(id)) {
          context.apply?.(current(id),copy(row.result));row.result=null;row.applied=true;row.error='';context.render?.();
        }else{row.error=t('Area or setup changed. Calculate size again.');sync(context.host?.());}
      }catch(error){row.error=String(error.message || error);sync(context.host?.());}
      return true;
    }
    return {markup,sync,change,click,calculate,init:()=>{active=true;},dispose:()=>{active=false;drafts.clear();}};
  }
  return {create};
}));

/* Reviewed area positioning; all geographic calculations belong to the server. */
(function attach(root,factory) {
  const api=Object.freeze(factory());
  if (typeof module!=='undefined' && module.exports) module.exports=api;
  if (root) root.AtlasBriefPositioning=api;
}(typeof globalThis!=='undefined'?globalThis:this,function factory() {
  'use strict';
  const copy=value=>JSON.parse(JSON.stringify(value));
  const fields=['mode','origin','target','distance','unit','bearing','fraction','preserve'];
  function create(context={}) {
    const drafts=new Map();
    const esc=context.escapeHtml || (value=>String(value ?? '').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[char])));
    const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t(key,values)
      ?? key.replace(/\{(\w+)\}/g,(_match,name)=>String(values[name]));
    let active=true;
    function references(id) {
      const rows=[];
      const add=(key,label,point)=>{
        if (typeof point?.lat==='number' && typeof point?.lon==='number'
            && Number.isFinite(point.lat) && Number.isFinite(point.lon) && Math.abs(point.lat)<=90 && Math.abs(point.lon)<=180) {
          rows.push({key,label,lat:point.lat,lon:point.lon});
        }
      };
      for (const [index,row] of (context.areas?.() || []).entries()) {
        if (row.id!==id && row.name?.trim()) add(`area:${row.id}`,t('Area {number}: {name}',{number:index+1,name:row.name}),row);
      }
      for (const [index,row] of (context.homelands?.() || []).entries()) {
        if (row.name?.trim()) add(`realm:${index}:${row.id || ''}`,t('Realm {number}: {name}',{number:index+1,name:row.name}),row.homeland);
      }
      add('current',t('This area’s current centre'),currentRow(id)?.region);
      return rows;
    }
    function draft(id) {
      const refs=references(id);
      if (!drafts.has(id)) drafts.set(id,{mode:'offset',origin:'',target:'',distance:'1000',unit:'km',bearing:'90',fraction:'50',preserve:false,token:0});
      const row=drafts.get(id);
      if (!row.origin && refs.length) row.origin=refs[0].key;
      if (!row.target) row.target=refs.find(ref=>ref.key!==row.origin)?.key || '';
      return row;
    }
    function markup(region,open=false) {
      if (!['circle','rect'].includes(region.shape)) return '';
      const row=draft(region.id),refs=references(region.id);
      const options=chosen=>'<option value="" data-i18n="Choose a reference place">Choose a reference place</option>'
        +refs.map(ref=>`<option value="${esc(ref.key)}" ${ref.key===chosen?'selected':''}>${esc(ref.label)}</option>`).join('');
      return `<details class="thesis-place-position" ${open?'open':''}><summary data-i18n="Position from reference places">Position from reference places</summary>
        <p class="side-note" data-i18n="Calculate a position, review its coordinates, then apply it. Applied positions stay fixed when reference places move.">Calculate a position, review its coordinates, then apply it. Applied positions stay fixed when reference places move.</p>
        <div class="thesis-place-fields">
          <label class="thesis-position-method"><span data-i18n="Position method">Position method</span><select data-position-field="mode"><option value="offset" ${row.mode==='offset'?'selected':''} data-i18n="Distance and bearing">Distance and bearing</option><option value="at" ${row.mode==='at'?'selected':''} data-i18n="At a reference place">At a reference place</option><option value="between" ${row.mode==='between'?'selected':''} data-i18n="Along a route">Along a route</option></select></label>
          <label><span data-i18n="Reference place">Reference place</span><select data-position-field="origin">${options(row.origin)}</select></label>
          <label><span data-i18n="Second reference place">Second reference place</span><select data-position-field="target">${options(row.target)}</select></label>
          <label><span data-i18n="Way along route (%)">Way along route (%)</span><input type="number" data-position-field="fraction" value="${esc(row.fraction)}" min="0" max="100" step="1"></label>
          <label><span data-i18n="Distance">Distance</span><input type="number" data-position-field="distance" value="${esc(row.distance)}" min="0" step="1"></label>
          <label><span data-i18n="Distance unit">Distance unit</span><select data-position-field="unit"><option value="km" ${row.unit==='km'?'selected':''}>km</option><option value="miles" ${row.unit==='miles'?'selected':''} data-i18n="Miles">Miles</option></select></label>
          <label><span data-i18n="Bearing from north (°)">Bearing from north (°)</span><input type="number" data-position-field="bearing" value="${esc(row.bearing)}" min="0" max="360" step="1"></label>
        </div>
        ${region.shape==='rect'?`<label class="thesis-position-preserve"><input type="checkbox" data-position-field="preserve" ${row.preserve?'checked':''}><span data-i18n="Keep rectangle dimensions in distance units">Keep rectangle dimensions in distance units</span></label><p class="side-note" data-i18n="Keep the current meridian height and centre-parallel width when moving. Longitude span may change with latitude. Calculate position reviews both coordinates and dimensions; pole crossings and size bounds still apply.">Keep the current meridian height and centre-parallel width when moving. Longitude span may change with latitude. Calculate position reviews both coordinates and dimensions; pole crossings and size bounds still apply.</p>`:''}
        <div class="thesis-place-actions"><button type="button" class="btn btn-ghost btn-sm" data-position-calculate data-i18n="Calculate position">Calculate position</button><button type="button" class="btn btn-ghost btn-sm" data-position-apply data-i18n="Apply position">Apply position</button></div>
        <p class="side-note" data-i18n="Bearings run clockwise from north: 0° north, 90° east. Routes follow the shorter great-circle arc; 50% is halfway. Names may repeat in this picker because you choose an explicit reference.">Bearings run clockwise from north: 0° north, 90° east. Routes follow the shorter great-circle arc; 50% is halfway. Names may repeat in this picker because you choose an explicit reference.</p>
        <p class="thesis-position-status" data-position-status role="status"></p>
      </details>`;
    }
    function capture(id) {
      const row=draft(id),refs=references(id);
      const origin=refs.find(ref=>ref.key===row.origin),target=refs.find(ref=>ref.key===row.target);
      if (!origin || row.mode==='between' && !target) throw new Error(t('Choose located reference places before calculating.'));
      const number=field=>{
        if (String(row[field]).trim()==='' || !Number.isFinite(Number(row[field]))) throw new Error(t('Enter a valid number in each active position field.'));
        return Number(row[field]);
      };
      const placement={mode:row.mode,origin:{lat:origin.lat,lon:origin.lon}};
      if (row.mode==='offset') Object.assign(placement,{distance:number('distance'),unit:row.unit,bearing:number('bearing')});
      if (row.mode==='between') Object.assign(placement,{target:{lat:target.lat,lon:target.lon},fraction:number('fraction')/100});
      const area=currentRow(id)?.region;
      if (row.preserve && area?.shape==='rect') Object.assign(placement,{preserve_distances:true,region:copy(area)});
      return {...copy(context.inputs?.() || {}),placement};
    }
    function currentRow(id) {return (context.rows?.() || []).find(row=>row.region.id===id);}
    function signature(id) {return JSON.stringify({payload:capture(id),region:currentRow(id)?.region});}
    function sync(host) {
      for (const node of host?.querySelectorAll?.('[data-place-id]') || []) {
        const id=node.dataset.placeId,row=draft(id),panel=node.querySelector('.thesis-place-position');
        if (!panel) continue;
        const refs=references(id),labels=new Map(refs.map(ref=>[ref.key,ref.label]));
        for (const field of fields) {
          const input=panel.querySelector(`[data-position-field="${field}"]`);
          if (input) input.disabled=field==='origin'? !refs.length
            : ['target','fraction'].includes(field)?row.mode!=='between'
            : ['distance','unit','bearing'].includes(field)?row.mode!=='offset':false;
          if (['origin','target'].includes(field)) {
            for (const option of input?.options || []) {
              const label=labels.get(option.value);
              if (label && option.textContent!==label) option.textContent=label;
            }
          }
        }
        let validResult=false;
        try {validResult=Boolean(row.result && row.signature===signature(id));} catch (_error) { /* visible validation runs on Calculate */ }
        panel.querySelector('[data-position-apply]').disabled=!validResult || row.busy;
        panel.querySelector('[data-position-calculate]').disabled=!context.fetch || !references(id).length || row.busy;
        const message=row.result?.lat_span_deg!=null
          ?t('Calculated position: {lat}°, {lon}°. Rectangle height: {height}°, width: {width}°. Apply position to accept.',{
            ...row.result,height:Number(row.result.lat_span_deg.toFixed(6)),width:Number(row.result.lon_span_deg.toFixed(6))})
          :t('Calculated position: {lat}°, {lon}°. Apply position to move this area.',row.result || {});
        panel.querySelector('[data-position-status]').textContent=row.error || (validResult
          ? message
          : row.applied?t('Position applied.'):row.result?t('References or setup changed. Calculate again.'):'');
      }
    }
    function change(event) {
      const field=event.target?.dataset?.positionField;
      if (!fields.includes(field)) return false;
      const id=event.target.closest('[data-place-id]')?.dataset.placeId;
      if (!currentRow(id)) return true;
      Object.assign(draft(id),{[field]:field==='preserve'?event.target.checked:event.target.value,result:null,error:'',applied:false});
      draft(id).token++;sync(context.host?.());return true;
    }
    async function calculate(id) {
      const row=draft(id),token=++row.token;
      row.busy=true;row.result=null;row.error='';row.applied=false;sync(context.host?.());
      try {
        const payload=capture(id),key=signature(id);
        const response=await context.fetch('/api/brief/placement',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
        const result=await response.json();
        if (!active || token!==row.token || !currentRow(id)) return;
        if (!response.ok) throw new Error(result.error || t('Could not calculate the position.'));
        if (key!==signature(id)) throw new Error(t('References or setup changed. Calculate again.'));
        if (typeof result.lat!=='number' || typeof result.lon!=='number' || !Number.isFinite(result.lat) || !Number.isFinite(result.lon) || Math.abs(result.lat)>90 || Math.abs(result.lon)>180) throw new Error(t('Could not calculate the position.'));
        const dimensions={};
        if (payload.placement.preserve_distances) {
          const bounds={lat_span_deg:[.1,90],lon_span_deg:[.1,180]};
          for (const [field,[low,high]] of Object.entries(bounds)) {
            const value=result.sizes?.[field];
            if (typeof value!=='number' || !Number.isFinite(value) || value<low || value>high)throw Error(t('Could not calculate the position.'));
            dimensions[field]=value;
          }
          if (Math.abs(result.lat)+dimensions.lat_span_deg/2>90+1e-9)throw Error(t('Could not calculate the position.'));
        }
        row.result={lat:result.lat,lon:result.lon,...dimensions};row.signature=key;
      } catch (error) {if (active && token===row.token && currentRow(id)) row.error=String(error.message || error);}
      finally {if (active && currentRow(id)) {row.busy=false;sync(context.host?.());}}
    }
    function click(event) {
      const calculateButton=event.target?.closest?.('[data-position-calculate]');
      const apply=event.target?.closest?.('[data-position-apply]');
      if (!calculateButton && !apply) return false;
      const id=event.target.closest('[data-place-id]')?.dataset.placeId,row=draft(id);
      if (calculateButton) {
        if (!row.busy) context.trackWork?.(()=>calculate(id),{control:calculateButton,notice:false});
      } else {
        try {
          if (!row.busy && row.result && row.signature===signature(id)) {
            context.apply?.(currentRow(id),copy(row.result));row.result=null;row.applied=true;row.error='';
            context.render?.();
          } else {row.error=t('References or setup changed. Calculate again.');sync(context.host?.());}
        } catch (error) {row.error=String(error.message || error);sync(context.host?.());}
      }
      return true;
    }
    return {markup,sync,change,click,calculate,references,
      init:()=>{active=true;},dispose:()=>{active=false;drafts.clear();}};
  }
  return {create};
}));

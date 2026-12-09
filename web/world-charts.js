/* Read-only charts for the Compendium. Only saved numeric values are plotted;
   unknown population is never inferred from settlement suitability or tier. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCharts = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const numeric = value => (typeof value === 'number' || typeof value === 'string' && value.trim())
    && Number.isFinite(Number(value)) && Number(value)>=0 ? Number(value) : null;
  // In the reader's language (web/formatting.js); English keeps the device's own.
  const fmt = value => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(Number(value), {maximumFractionDigits:2}, null);
  const colours = ['#4e91d0','#d4a334','#9f71c1','#42a394','#da7359','#849944','#c66c9f','#778bb5','#91704e','#d28d3a','#89919d','#754f9e'];
  function series(records = [], field, name = 'name') {
    const included = records.filter(row=>numeric(row[field])!==null);
    return {rows:included.map(row=>({label:String(row[name] || row.id || 'Unnamed'),value:numeric(row[field])})),missing:records.length-included.length};
  }
  // Keep the visual readable while preserving the full total and table.
  function compact(rows, limit = 12) {
    const sorted = rows.slice().sort((a,b)=>b.value-a.value || a.label.localeCompare(b.label));
    return sorted.length>limit ? sorted.slice(0,limit-1).concat([{label:t('Other {count} entries',{count:sorted.length-limit+1}),value:sorted.slice(limit-1).reduce((sum,row)=>sum+row.value,0)}]) : sorted;
  }
  function chart(rows, type, title) {
    const visible=compact(rows),total=rows.reduce((sum,row)=>sum+row.value,0);
    if(!visible.length)return '<p class="side-note" data-i18n="No saved values for this metric.">No saved values for this metric.</p>';
    if(type==='pie') {
      if(total===0)return '<p class="side-note" data-i18n="All saved values are zero; a pie chart has no slices.">All saved values are zero; a pie chart has no slices.</p>';
      let angle=-Math.PI/2;
      const slices=visible.map((row,index)=>{
        const share=row.value/total,next=angle+share*Math.PI*2;
        let shape='';
        if(share===1)shape='<circle cx="130" cy="130" r="105"';
        else if(share>0)shape=`<path d="M130 130 L${130+105*Math.cos(angle)} ${130+105*Math.sin(angle)} A105 105 0 ${share>.5?1:0} 1 ${130+105*Math.cos(next)} ${130+105*Math.sin(next)} Z"`;
        angle=next;
        return shape ? `${shape} fill="${colours[index%colours.length]}"><title>${esc(row.label)}: ${fmt(row.value)} (${fmt(share*100)}%)</title></${share===1?'circle':'path'}>` : '';
      }).join('');
      return `<div class="world-pie"><svg viewBox="0 0 260 260" role="img" aria-label="${esc(title)}">${slices}</svg><ul>${visible.map((row,i)=>`<li><i style="background:${colours[i%colours.length]}"></i>${esc(row.label)} · ${fmt(row.value/total*100)}%</li>`).join('')}</ul></div>`;
    }
    const max=Math.max(1,...visible.map(row=>row.value));
    return `<ol class="world-bars" aria-label="${esc(title)}">${visible.map((row,index)=>`<li><span>${esc(row.label)}</span><div><i style="width:${row.value/max*100}%;background:${colours[index%colours.length]}"></i></div><strong>${fmt(row.value)}</strong></li>`).join('')}</ol>`;
  }
  function table(rows, title) {
    const total=rows.reduce((sum,row)=>sum+row.value,0);
    return `<details class="chart-values"><summary>${esc(t('All {count} saved values',{count:rows.length}))}</summary><div class="data-table-scroll"><table><caption>${esc(title)}</caption><thead><tr><th scope="col" data-i18n="Entry">Entry</th><th scope="col" data-i18n="Value">Value</th><th scope="col" data-i18n="Share of saved total">Share of saved total</th></tr></thead><tbody>${rows.slice().sort((a,b)=>b.value-a.value).map(row=>`<tr><th scope="row">${esc(row.label)}</th><td>${fmt(row.value)}</td><td>${fmt(total ? row.value/total*100 : 0)}%</td></tr>`).join('')}</tbody></table></div></details>`;
  }
  const metrics = [
    {id:'population',label:'Settlement population',field:'population',source:'settlements',note:'Saved settlement populations only. The total covers entries with a known population, not everyone in the world.'},
    {id:'settlements',label:'Settlements by tier',source:'tiers',note:'Counts of saved settlements, grouped by their recorded tier.'},
    {id:'realms',label:'Realm land share (%)',field:'territory_share_pct',source:'realms',note:'Saved realm territory shares, of the world\'s land outside lakes. Shares in the chart are relative to the included entries.'},
    {id:'faiths',label:'Religion believers',field:'believers',source:'religions',note:'Saved believer counts only. Missing counts stay unknown.'},
    {id:'landmasses',label:'Landmass area (km²)',field:'area_km2',source:'landmasses',note:'Areas of saved landmasses, including islands.'},
  ];
  function create({document:doc,state,fetch:request,host:hostOf,headingLevel=1}) {
    const level=Math.min(6,Math.max(1,Number(headingLevel)||1)),heading='h'+level;
    let generation=0;
    async function render() {
      const host=hostOf();if(!host)return;
      const token=++generation,id=state.activeWorldId;
      if(!id){host.innerHTML='<p data-i18n="Open a world to see its data.">Open a world to see its data.</p>';return;}
      const world=state.activeWorldData || {};
      const records={settlements:[],realms:world.lore?.realms || [],religions:world.lore?.religions || [],landmasses:world.summary?.landmasses || world.summary?.stats?.landmasses || []};
      host.innerHTML='<section class="world-data-views world-chart-page"><'+heading+' data-i18n="World charts">World charts</'+heading+'><div class="data-view-controls"><label data-i18n="Data">Data <select id="world-chart-metric">'+metrics.map(row=>`<option value="${row.id}">${esc(t(row.label))}</option>`).join('')+'</select></label><label data-i18n="Chart">Chart <select id="world-chart-type"><option value="bar" data-i18n="Bars">Bars</option><option value="pie" data-i18n="Pie">Pie</option></select></label></div><div id="world-chart-output" role="region" aria-label="World chart" data-i18n-attrs="aria-label"></div><p id="world-chart-status" role="status" data-i18n="Reading saved settlements…">Reading saved settlements…</p></section>';
      const shell=host.firstElementChild,output=shell.querySelector('#world-chart-output'),status=shell.querySelector('#world-chart-status');
      const valid=()=>token===generation && state.activeWorldId===id && host.firstElementChild===shell;
      let reading=true,failed=false;
      function paint() {
        if(!valid())return;
        const metric=metrics.find(row=>row.id===shell.querySelector('#world-chart-metric').value),type=shell.querySelector('#world-chart-type').value;
        let values;
        if(metric.source==='tiers') {
          const tiers=new Map();records.settlements.forEach(row=>tiers.set(row.tier || 'Unspecified',(tiers.get(row.tier || 'Unspecified') || 0)+1));
          values={rows:[...tiers].map(([label,value])=>({label,value})),missing:0};
        } else values=series(records[metric.source],metric.field);
        if(reading && ['settlements','tiers'].includes(metric.source)){output.innerHTML='<p class="side-note" data-i18n="Reading saved values…">Reading saved values…</p>';return;}
        const label=t(metric.label);
        output.innerHTML=`<h2>${esc(label)}</h2><p class="side-note">${esc(t(metric.note))}</p><p>${esc(t('{known} known · {missing} missing · saved total {total}',{known:values.rows.length,missing:values.missing,total:fmt(values.rows.reduce((sum,row)=>sum+row.value,0))}))}</p>${chart(values.rows,type,label)}${table(values.rows,label)}`;
      }
      shell.querySelectorAll('select').forEach(select=>select.addEventListener('change',paint));
      paint();
      try {
        let offset=0,total=Infinity;
        while(offset<total) {
          const response=await request(`/api/worlds/${encodeURIComponent(id)}/settlement-catalog?offset=${offset}&limit=100`);
          if(!response.ok)throw new Error(t('Could not read saved settlement data.'));
          const data=await response.json();if(!valid())return;
          const batch=data.settlements || [];records.settlements.push(...batch);total=Number(data.total)||0;offset+=batch.length;
          if(!batch.length && offset<total)throw new Error(t('Settlement data was incomplete.'));
        }
      } catch(error) {if(!valid())return;failed=true;status.textContent=error.message;records.settlements=[];}
      if(!valid())return;
      reading=false;paint();
      if(failed){const retry=doc.createElement('button');retry.type='button';retry.textContent=t('Retry');retry.addEventListener('click',render);status.append(' ',retry);}
      else status.textContent=t('Charts read the saved world. The values table lists every included entry; large charts group smaller entries as Other.');
    }
    return {render};
  }
  return {numeric,series,compact,chart,table,create};
}));

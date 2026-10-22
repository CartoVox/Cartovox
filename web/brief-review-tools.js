/* Readable setup guidance and focused review of the brief's suggestions. */
(function(root,factory){
  const api=Object.freeze(factory());
  if(typeof module!=='undefined' && module.exports)module.exports=api;
  if(root)root.AtlasBriefReviewTools=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const escape=value=>String(value).replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const t=key=>globalThis.AtlasInterfaceLanguage?.t(key) ?? key;
  function setupMarkup(raw){
    const rows=Array.isArray(raw)?raw.slice(0,32):[];
    if(!rows.length)return '';
    return `<section class="thesis-setup-checks" aria-label="${escape(t('Setup checks'))}">
      <strong>${escape(t('Setup checks'))}</strong>
      <p>${escape(t('Pending checks include Advanced suggestions only. Planet and brief suggestions are checked after you apply them.'))}</p>
      <ul>${rows.map(row=>{
        const field=Array.isArray(row.fields)?row.fields.find(key=>typeof key==='string' && /^[a-z][a-z_0-9]{0,60}$/.test(key)):null;
        return `<li data-setup-check="${escape(row.code)}" class="brief-message ${row.level==='warning'?'warning':'info'}">
          <strong>${escape(t(row.scope==='proposed'?'With pending Advanced suggestions':'Current setup'))}</strong>
          <p>${escape(t(row.message || ''))}</p>
          ${row.resolved_by_suggestions?`<p>${escape(t('Pending Advanced suggestions address this check.'))}</p>`:''}
          ${field?`<button type="button" class="text-btn" data-setup-review-setting="${escape(field)}">${escape(t('Review related controls'))}</button>`:''}
        </li>`;
      }).join('')}</ul>
    </section>`;
  }
  return {setupMarkup};
}));

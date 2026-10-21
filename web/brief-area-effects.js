/* Explicit area effects use the server's existing-model catalog. */
(function(root,factory) {
  const api=Object.freeze(factory());
  if (typeof module!=='undefined' && module.exports) module.exports=api;
  if (root) root.AtlasBriefAreaEffects=api;
}(typeof globalThis!=='undefined'?globalThis:this,function() {
  'use strict';
  function create(context) {
    const esc=context.escapeHtml;
    const catalog=()=>context.catalog?.() || [];
    const rowFor=target=>(context.rows?.() || []).find(row=>row.region.id===target?.closest?.('[data-place-id]')?.dataset.placeId);
    function markup(region,open=false) {
      if (!catalog().length) return '';
      return `<details class="thesis-place-effects" ${open?'open':''}><summary data-i18n="Choose area effects">Choose area effects</summary>
        <p class="side-note" data-i18n="Each effect follows the description until you choose it here. No request removes only this area's instruction; natural generation and other areas still apply. Your description stays as written.">Each effect follows the description until you choose it here. No request removes only this area's instruction; natural generation and other areas still apply. Your description stays as written.</p>
        <div class="thesis-place-fields">${catalog().map(item=>`<label><span data-i18n="${esc(item.label)}">${esc(item.label)}</span><select data-area-effect-field="${esc(item.field)}">${item.choices.map(choice=>`<option value="${esc(choice.value)}" data-i18n="${esc(choice.label)}" ${choice.value===(region.effects?.[item.field] || '')?'selected':''}>${esc(choice.label)}</option>`).join('')}</select></label>`).join('')}</div>
        <p class="side-note" data-i18n="Ground controls below tune the selected ground shape. Trees and wetlands still need suitable climate; surface material appears on open, dry ground. Fantasy coloring respects land and sea. Delta requests need a suitable river mouth.">Ground controls below tune the selected ground shape. Trees and wetlands still need suitable climate; surface material appears on open, dry ground. Fantasy coloring respects land and sea. Delta requests need a suitable river mouth.</p>
        <button type="button" class="text-btn" data-place-effect-reset data-i18n="Use description for all effects">Use description for all effects</button>
      </details>`;
    }
    function sync(host) {
      for (const node of host?.querySelectorAll?.('[data-place-id]') || []) {
        const row=rowFor(node),button=node.querySelector('[data-place-effect-reset]');
        if (button) button.disabled=!Object.keys(row?.region.effects || {}).length;
      }
    }
    function change(event) {
      const field=event.target?.dataset?.areaEffectField;
      if (!field) return false;
      const row=rowFor(event.target),item=catalog().find(item=>item.field===field);
      if (!row || !item?.choices.some(choice=>choice.value===event.target.value)) return true;
      const region={...row.region,effects:{...row.region.effects}};
      if (event.target.value) region.effects[field]=event.target.value;
      else delete region.effects[field];
      if (!Object.keys(region.effects).length) delete region.effects;
      context.save(row,region);sync(context.host?.());return true;
    }
    function click(event) {
      if (!event.target?.closest?.('[data-place-effect-reset]')) return false;
      const row=rowFor(event.target);
      if (row) {
        const region={...row.region};delete region.effects;
        context.save(row,region);context.render();
      }
      return true;
    }
    return {markup,change,click,sync};
  }
  return {create};
}));

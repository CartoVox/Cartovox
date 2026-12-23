/* Full rebuild review is independent of the current map's sculpt draft. */
'use strict';
(() => {
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
  const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
  // Interface text in the reader's language (web/interface-language.js).
  const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const node = id => document.getElementById(id);
  const panel = node('rebuild-drafts-panel');
  if (!panel) return;
  let epoch = 0, refreshSequence = 0, busy = false, timer, retrySubmission = null;
  let pendingHandover = null;
  let openRepairId = null;
  // A rebuilt copy saved in the background: the status line says how it
  // ended, not "Saving…" for ever (a failed save leaves the draft ready).
  let pendingSave = null;
  const renderKeys = new WeakMap();
  const flatMap = () => window.AtlasFlatWorldMap?.instance;
  const owner = () => flatMap()?.worldId?.() || window.mapEditor?.currentWorldId;
  const submissionFor = () => flatMap()?.comparisonSubmission?.() || window.mapEditor.rebuildSubmission();
  const sheetHost = node('flat-rebuild-drafts-host');
  function placePanel() {
    if (!sheetHost) return;
    if (flatMap()?.worldId?.()) {
      if (panel.parentNode !== sheetHost) sheetHost.append(panel);
      panel.hidden = false;
    } else if (panel.parentNode === sheetHost) {
      node('sculpt-rebuild-drafts-place').after(panel);
      panel.open = false;
    }
  }
  const message = text => {node('rebuild-draft-status').textContent = text;};
  const trackWork = (task, options) => window.AtlasHelpers.trackWork(task, options);
  const current = (world, ticket) => owner() === world && epoch === ticket;
  async function api(world, body = null) {
    const signal = AbortSignal.timeout(30000);
    const response = body
      ? await fetch(`/api/worlds/${world}/rebuild-drafts`, {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify(body), signal})
      : await fetch(`/api/worlds/${world}/rebuild-drafts`, {method: 'GET', signal});
    const data = await response.json();
    const unavailable = window.AtlasHelpers?.notOnFlatWorld?.(data);
    if (unavailable) return {drafts:[], unavailable};
    if (!response.ok) {const error=Error(data.error || uiText('The draft request failed.')); error.serverResponse=true; throw error;}
    return data;
  }
  function button(host, text, action, disabled = false) {
    const el = document.createElement('button'); el.type = 'button'; el.className = 'btn btn-ghost btn-sm'; el.textContent = text; el.disabled = disabled;
    el.addEventListener('click', action); host.append(el); return el;
  }
  function paragraph(host, text) {const el = document.createElement('p'); el.textContent = text; host.append(el);}
  // A field the server wrote, in the reader's language (world/ui_text.py), or its English.
  function said(record, field) {
    const english = record?.[field] ?? '';
    return globalThis.AtlasInterfaceLanguage?.say(record?.i18n?.[field], english) ?? english;
  }
  function localRegenerationReview(card, boundary, draftId, report) {
    if(!boundary)return;
    const details=document.createElement('details');details.className='local-regeneration-review';
    const execution=boundary.execution||{},reasons=execution.blockers||[];
    const summary=document.createElement('summary');
    summary.textContent=execution.current_mode==='resume_at_stage' ? said(execution,'statement')
      : execution.current_mode==='local_rebuild' ? uiText('Local rebuild boundary · solves the area around the edit')
      : execution.current_mode==='resume_at_peoples' ? uiText('Local rebuild boundary · starts at the peoples')
      : execution.selective_available ? uiText('Local rebuild boundary · starts at the names')
      : uiText('Local rebuild boundary · full-world rebuild required');
    details.append(summary);
    const footprint=boundary.requested_footprint||{},bounds=footprint.bounds;
    const shapedWorld=Boolean(report?.continuity?.sheet || report?.continuity?.disc);
    paragraph(details,bounds?(shapedWorld?uiText('Authored footprint: {area} km² across {cells} saved cells.',{area:deviceNumber(Math.round(footprint.area_km2||0)),cells:deviceNumber((footprint.cells||0))}):uiText(bounds.crosses_antimeridian?'Authored footprint: {area} km² across {cells} saved cells. Latitude {south}° to {north}°; longitude {west}° to {east}° across the date line.':'Authored footprint: {area} km² across {cells} saved cells. Latitude {south}° to {north}°; longitude {west}° to {east}°.',{area:deviceNumber(Math.round(footprint.area_km2||0)),cells:deviceNumber((footprint.cells||0)),south:decimalText(unsignedZero(bounds.south.toFixed(1))),north:decimalText(unsignedZero(bounds.north.toFixed(1))),west:decimalText(unsignedZero(bounds.west.toFixed(1))),east:decimalText(unsignedZero(bounds.east.toFixed(1)))})):uiText('The changed batch has no complete saved-grid footprint. Review its missing geometry before a partial solve.'));
    paragraph(details,said(boundary.dependency_boundary,'statement'));
    // How Apply carries the batch, from the local rebuild's own decision.
    if(execution.current_mode!=='resume_at_stage')paragraph(details,said(execution,'statement'));
    if(reasons.length){
      const blockerDetails=document.createElement('details'),blockerSummary=document.createElement('summary'),blockers=document.createElement('ul');
      blockers.className='local-regeneration-blockers';
      const count=reasons.length,heading='Why this edit rebuilds the whole world · {count}';
      blockerSummary.textContent=globalThis.AtlasInterfaceLanguage?.t(heading,{count})??heading.replace('{count}',String(count));
      blockerDetails.append(blockerSummary);
      for(const item of reasons){const row=document.createElement('li'),title=document.createElement('strong'),description=document.createElement('span');title.textContent=said(item,'title');description.textContent=said(item,'detail');row.append(title,description);blockers.append(row);}
      blockerDetails.append(blockers);details.append(blockerDetails);
    }
    if(execution.fallback)paragraph(details,said(execution,'fallback'));
    if(boundary.keeps?.statement)paragraph(details,said(boundary.keeps,'statement'));
    const systems=(boundary.dependency_boundary?.systems||[]).map(item=>item.name);
    paragraph(details,uiText('Affected systems ({count}): {systems}.',{count:systems.length,systems:systems.join(', ')||uiText('derived project files only')}));
    paragraph(details,`${uiText('Protected elevation overlaps {count} footprint cells.',{count:deviceNumber((boundary.protections?.terrain?.overlap_cells||0))})} ${said(boundary.protections,'statement')}`);
    paragraph(details,uiText('Evidence {id} · {algorithm}.',{id:boundary.review_id,algorithm:boundary.provenance?.algorithm||uiText('boundary contract')}));
    const download=button(details,uiText('Download boundary evidence'),()=>{
      window.AtlasHelpers.saveBlob(new Blob([JSON.stringify(boundary,null,2)],{type:'application/json'}),`rebuild-${draftId}-boundary.json`,{attach:false});
    });download.dataset.tip=uiText('Save the reviewed footprint, dependencies, blockers, protection overlap and saved-world provenance.');
    card.append(details);
  }
  function canonDescription(impact) {
    const counts=impact?.canon_transfer_counts||{},entries=Object.entries(counts);
    if(!impact?.canon_transfer_count)return '';
    const coordinated=impact.canon_coordinated_count?`${uiText('Occupied canon slots are vacated and refilled atomically as one reviewed plan.')} `:'';
    if(entries.length===1&&counts.realms){return `${uiText('{count} realm canon transfers are included. Ruler and motto fields move to your chosen realms; lore and exports rebuild in one temporary world copy.',{count:impact.canon_transfer_count})} ${coordinated}${uiText('Realm identity and boundaries are not transferred.')} `;}
    const names={realms:['1 realm','{count} realms'],cultures:['1 culture','{count} cultures'],religions:['1 faith','{count} faiths'],places_of_power:['1 place of power','{count} places of power']};
    const detail=entries.map(([bucket,total])=>names[bucket]?uiText(names[bucket][total===1?0:1],{count:total}):`${total} ${bucket}`).join(', ');
    return `${uiText('{count} reviewed canon transfers are included: {detail}. Only the listed authored fields move; generated and measured anchors stay with their entities. Lore, Compendium pages and exports rebuild in one temporary world copy.',{count:impact.canon_transfer_count,detail})} ${coordinated}`;
  }
  // The Save-as-new-world question, sentence by sentence in the reader's language.
  function acceptDescription(impact) {
    const selected=impact?.selection_count||0,names=impact?.name_transfer_count||0,released=impact?.name_release_count||0;
    let text=`${uiText('The original world stays unchanged. This creates a separate world with the rebuilt results and copied project files. Existing scene links still point to the original. Your pending sculpt edits remain on the original. Only confirmed correspondence pairs retain their identity in the copy; unreviewed and rejected pairs get separate identities.')} `;
    text+=`${names||impact?.canon_transfer_count?uiText('{count} selected saved reference records will be applied.',{count:selected}):uiText('{count} selected campaign/regional reference changes will be applied.',{count:selected})} `;
    if(names)text+=`${released?uiText('{count} settlement name changes are included.',{count:names}):names===1?uiText('1 settlement name transfer is included.'):uiText('{count} settlement name transfers are included.',{count:names})} ${uiText('Name transfers need one temporary full-world copy and time to rebuild lore, city plans and exports; rendered map labels need refresh.')} `;
    if(released)text+=`${released===1?uiText('1 included name release archives the copied authored records, including locks and notes, before assigning incoming names.'):uiText('{count} included name releases archive the copied authored records, including locks and notes, before assigning incoming names.',{count:released})} ${uiText('Released records remain in this copy’s reconciliation archive and its backups.')} `;
    return text+canonDescription(impact)+uiText('Other references still need review.');
  }
  async function act(world, row, action, control = null) {
    if (busy || pendingHandover || owner() !== world) return;
    const ticket = epoch;
    const adopted = row.status === 'accepted' && row.adopted;
    const confirmations = {
      adopt: {title: 'Replace this world with its rebuilt draft?',
        description: 'The world keeps its name, its place in the Library and every identity that still matches, so your notes, links and mentions keep pointing at the same places; only places that are new or gone change. The current world is kept beside the draft, so you can put it back until you edit the new one or let the original go.',
        confirmLabel: 'Replace this world'},
      'restore-original': {title: 'Put the original world back?',
        description: 'The world returns exactly as it was before it was replaced, and the rebuilt version is removed. This is only possible while the rebuilt world is unchanged.',
        confirmLabel: 'Put the original back'},
      release: {title: 'Let the original world go?',
        description: 'The copy of the world as it was before it was replaced is deleted to free its space. The rebuilt world stays.',
        confirmLabel: 'Let the original go'},
    };
    const extra = confirmations[action === 'discard' && adopted ? 'release' : action];
    if (extra) {
      const accepted = await window.AtlasEditorBridge?.requestConfirmation?.(extra);
      if (!accepted || !current(world, ticket)) return;
    } else if (action === 'accept' || action === 'discard') {
      const accepted = await window.AtlasEditorBridge?.requestConfirmation?.({
        title: action === 'accept' ? 'Save this rebuilt copy as a new world?' : 'Discard this comparison draft?',
        description: action === 'accept' ? acceptDescription(row.report?.continuity?.reference_impact) : uiText('Remove this draft and its comparison files. Your original world and pending sculpt edits remain available.'),
        confirmLabel: action === 'accept' ? 'Save rebuilt copy' : 'Discard draft'});
      if (!accepted || !current(world, ticket)) return;
    }
    busy = true; refreshSequence++; message(uiText('Updating draft…'));
    // The card's own button carries the spinner; the status line below says what is happening.
    const working={accept:'Saving…',adopt:'Replacing…','restore-original':'Restoring…',cancel:'Cancelling…',discard:'Discarding…'}[action]||'Working…';
    const swapsFiles = ['adopt','restore-original'].includes(action);
    let resumeDrawing;
    try {
      // Cancel old-revision tiles before the server swaps files, and keep them
      // paused until the new catalogue is loaded. Starting reload without
      // awaiting it lets automatic sharpening request the vanished revision.
      if (swapsFiles) resumeDrawing = window.AtlasEditorBridge?.pauseMapDrawing?.();
      const result=await trackWork(()=>api(world, {action, id:row.id}),{control,working,notice:{title:action==='accept'?'Still saving the rebuilt copy':action==='adopt'?'Still replacing the world':'Still updating the draft',detail:'The draft files are being handed over. This finishes on its own; you can keep working elsewhere.'}});
      if (current(world,ticket) && swapsFiles && ['started','queued'].includes(result.status)) {
        // Name/canon rebuilding can outlive the request. Poll its completion
        // even with this disclosure closed; changing worlds releases the pause.
        pendingHandover = {world,ticket,id:row.id,resume:resumeDrawing};
        resumeDrawing = null;
      }
      if (current(world,ticket) && action === 'accept' && ['started','queued'].includes(result.status)) {
        pendingSave = {world,ticket,id:row.id};
      }
      if (current(world,ticket) && swapsFiles && !['started','queued'].includes(result.status)) {
        await window.AtlasEditorBridge?.reloadWorld?.(world);
      }
      if (current(world,ticket)) message(action === 'accept' ? ['started','queued'].includes(result.status)?uiText('Saving the rebuilt copy in the background. Keep Atlas running while names, lore and exports are prepared.'):uiText('Rebuilt copy saved. Open it from this draft or the World Library.')
      : action === 'adopt' ? ['started','queued'].includes(result.status)?uiText('Replacing the world in the background. Keep Atlas running while names, lore and exports are prepared.'):uiText('World replaced by its rebuilt draft. The original is kept until you let it go.')
      : action === 'restore-original' ? uiText('The original world is back.') : uiText('Draft updated.'));}
    catch(error) {if(current(world,ticket)) message(error.message);}
    finally {
      busy = false;
      try {if(current(world,ticket)) await refresh(false);}
      finally {resumeDrawing?.();}
    }
  }
  // Both the grid summary and a picked cell can open inside a narrow
  // Sculpt dock. Reuse the translated column names beside stacked values.
  function comparisonTable(table, labels) {
    const head = table.createTHead().insertRow();
    for (const label of labels) {
      const th = document.createElement('th');
      th.scope = 'col';
      th.textContent = label;
      head.append(th);
    }
    for (const cell of table.querySelectorAll('tbody td')) {
      if (cell.colSpan === 1 && cell.textContent) cell.dataset.measure = labels[cell.cellIndex];
    }
    const scroll = document.createElement('div');
    scroll.className = 'rebuild-measures';
    scroll.append(table);
    return scroll;
  }

  function spatialReview(card, report, draftId) {
    const section=document.createElement('details'); section.className='rebuild-change-maps';
    const title=document.createElement('summary'); title.textContent=uiText('Where did things change?'); section.append(title);
    const maps=report.change_maps || [];
    if(!maps.length) {
      paragraph(section,uiText('Spatial maps are unavailable for this saved comparison. New comparison drafts include them; you can still review the measured table and before/after thumbnails.'));
      card.append(section); return;
    }
    const label=document.createElement('label'); label.textContent=uiText('Map changes in');
    const select=document.createElement('select'); select.id=`rebuild-change-field-${draftId}`; label.htmlFor=select.id;
    for(const map of maps) {const option=document.createElement('option'); option.value=map.key; option.textContent=uiText(map.label); select.append(option);}
    section.append(label,select);
    const status=document.createElement('p'); status.setAttribute('role','status'); section.append(status);
    const sheet = report.continuity?.sheet;
    const disc = report.continuity?.disc || globalThis.AtlasContinentMaps?.instance?.disc?.() || null;
    const onDisc = Boolean(!sheet && disc && Number(disc.globe_radius_km) > 0);
    const figure=document.createElement('figure'); const img=document.createElement('img'); const caption=document.createElement('figcaption'); caption.textContent=sheet ? uiText('Sheet') : onDisc ? uiText('The disc') : uiText('North at top · Longitude −180° to +180° · Click a place to read it'); figure.append(img,caption); section.append(figure);
    const legend=document.createElement('ul'); legend.className='rebuild-change-legend'; section.append(legend);
    const note=document.createElement('p'); section.append(note);
    const download=document.createElement('a'); download.className='btn btn-ghost btn-sm'; download.textContent=uiText('Download change map PNG'); section.append(download);
    // Pick a cell: click the map, or give a latitude and longitude, and read
    // every compared field there before and after, from the draft's own pair.
    const probe=document.createElement('form'); probe.className='rebuild-cell-probe';
    const place=(text,min,max)=>{const field=document.createElement('label'); field.textContent=text; const input=document.createElement('input'); input.type='number'; input.step='0.1'; input.min=String(min); input.max=String(max); input.required=true; field.append(input); probe.append(field); return input;};
    const extentY = sheet ? sheet.height_km / 2 : 90, extentX = sheet ? sheet.width_km / 2 : 180;
    const latInput=place(onDisc ? uiText('Distance from the hub in km') : sheet ? uiText('North') + ' (km)' : uiText('Latitude'), onDisc ? 0 : -extentY, onDisc ? Number(disc.rim_km) || extentY : extentY);
    const lonInput=place(onDisc ? uiText('Bearing (0–359°)') : sheet ? uiText('East') + ' (km)' : uiText('Longitude'), onDisc ? 0 : -extentX, onDisc ? 359 : extentX);
    const discReading=(lat,lon)=>{
      const plane=globalThis.AtlasContinentMaps?.discPlane;
      if(plane?.reading) return plane.reading(disc, lat, lon);
      const back=disc.face==='back';
      const arc=back?90+lat:90-lat;
      const rho=2*Number(disc.globe_radius_km)*Math.sin(arc*Math.PI/360);
      const turn=lon*Math.PI/180;
      const x=back?-rho*Math.sin(turn):rho*Math.sin(turn);
      const y=back?-rho*Math.cos(turn):-rho*Math.cos(turn);
      return {distance_km:Math.hypot(x,y), bearing_deg:(Math.atan2(x,y)*180/Math.PI+360)%360};
    };
    const discLatLon=(distance,bearing)=>{
      const plane=globalThis.AtlasContinentMaps?.discPlane;
      const turn=Number(bearing)*Math.PI/180, far=Math.max(0, Number(distance));
      const x=far*Math.sin(turn), y=far*Math.cos(turn);
      if(plane?.inverse) return plane.inverse(disc, x, y);
      const back=disc.face==='back', rho=Math.hypot(x,y);
      const arc=2*Math.asin(Math.min(1, rho/(2*Number(disc.globe_radius_km))));
      return {lat:back?arc*180/Math.PI-90:90-arc*180/Math.PI, lon:Math.atan2(back?-x:x, back?y:-y)*180/Math.PI};
    };
    const read=document.createElement('button'); read.type='submit'; read.className='btn btn-ghost btn-sm'; read.textContent=uiText('Read this cell'); probe.append(read);
    const readout=document.createElement('div'); readout.className='rebuild-cell-readout'; readout.setAttribute('role','status'); readout.setAttribute('aria-live','polite');
    section.append(probe,readout);
    const shown=value=>typeof value==='boolean'?(value?'yes':'no'):typeof value==='number'?deviceNumber(value,{signDisplay:'negative'}):String(value??'—');
    async function readCell(row,col) {
      const world=owner(), ticket=epoch;
      readout.textContent=uiText('Reading the cell…');
      try {
        const cell=await api(world,{action:'cell',id:draftId,row,col});
        if(!current(world,ticket)) return;
        const head=document.createElement('p');
        const shaped=globalThis.AtlasMapGeometry?.shapedPointText?.({lat:cell.lat,lon:cell.lon})
          || (onDisc ? (globalThis.AtlasContinentMaps?.discPlane?.where?.(disc, cell.lat, cell.lon)
            || uiText('{distance} km from the hub, bearing {bearing}°',{distance:deviceNumber(Math.round(discReading(cell.lat, cell.lon).distance_km)),bearing:Math.round(discReading(cell.lat, cell.lon).bearing_deg)%360})) : null);
        head.textContent=(sheet ? [cell.x_km,cell.y_km].map(n=>deviceNumber(n)+' km').join(', ') : shaped ? uiText('Cell {col}, {row} · {place}',{col:cell.col,row:cell.row,place:shaped}) : uiText('Cell {col}, {row} · {lat}° {ns}, {lon}° {ew}',{col:cell.col,row:cell.row,lat:decimalText(Math.abs(cell.lat).toFixed(1)),ns:cell.lat>=0?'N':'S',lon:decimalText(Math.abs(cell.lon).toFixed(1)),ew:cell.lon>=0?'E':'W'}))
          +(cell.inside_protection===true?uiText(' · inside protected ground'):cell.inside_protection===false?uiText(' · outside protected ground'):'')
          +` · ${cell.changed.length?uiText('changed: {fields}',{fields:cell.changed.join(', ')}):uiText('nothing measured changed here')}`;
        const table=document.createElement('table'); table.className='rebuild-cell-table';
        const body=table.createTBody();
        for(const field of cell.fields){
          const tr=body.insertRow(); const th=document.createElement('th'); th.scope='row'; th.textContent=field.label; tr.append(th);
          if(!field.available){const td=tr.insertCell(); td.colSpan=3; td.textContent=uiText('Not saved in both copies'); continue;}
          const unit=field.unit?` ${field.unit}`:'';
          tr.insertCell().textContent=shown(field.before)+(typeof field.before==='number'?unit:'');
          tr.insertCell().textContent=shown(field.after)+(typeof field.after==='number'?unit:'');
          tr.insertCell().textContent=field.changed?(Number.isFinite(field.delta)?`${deviceNumber(field.delta,{signDisplay:'exceptZero'})}${unit}`:uiText('changed')):'';
        }
        readout.replaceChildren(head, comparisonTable(table, [
          uiText('Field'), uiText('Before'), uiText('After'), uiText('Delta'),
        ]));
      } catch(error) { if(current(world,ticket)) readout.textContent=error.message; }
    }
    probe.addEventListener('submit',event=>{
      event.preventDefault();
      const map=maps.find(item=>item.key===select.value) || maps[0];
      let lat=Number(latInput.value), lon=Number(lonInput.value);
      if(!Number.isFinite(lat)||!Number.isFinite(lon)) return;
      if(onDisc){const point=discLatLon(lat, lon); lat=point.lat; lon=point.lon;}
      const row=Math.min(map.source_height-1,Math.max(0,Math.floor((extentY-lat)/(2*extentY)*map.source_height)));
      const col=Math.min(map.source_width-1,Math.max(0,Math.floor((lon+extentX)/(2*extentX)*map.source_width)));
      readCell(row,col);
    });
    img.addEventListener('click',event=>{
      const box=img.getBoundingClientRect(); if(!box.width||!box.height) return;
      const fx=(event.clientX-box.left)/box.width, fy=(event.clientY-box.top)/box.height;
      if(fx<0||fx>1||fy<0||fy>1) return;
      const lat=extentY*(1-2*fy), lon=extentX*(2*fx-1);
      if(onDisc){const at=discReading(lat, lon); latInput.value=unsignedZero(at.distance_km.toFixed(1)); lonInput.value=unsignedZero((Math.round(at.bearing_deg)%360).toFixed(1));}
      else {latInput.value=unsignedZero(lat.toFixed(1)); lonInput.value=unsignedZero(lon.toFixed(1));}
      probe.requestSubmit();
    });
    img.classList.add('is-pickable');
    function update() {
      const map=maps.find(item=>item.key===select.value) || maps[0];
      status.textContent=Number.isFinite(map.changed_inside_protection)
        ?uiText('{label}: {count} source cells changed ({percent}%), {inside} of them inside protected ground.',{label:uiText(map.label),count:deviceNumber(map.changed_cells),percent:decimalText(map.percent.toFixed(2)),inside:deviceNumber(map.changed_inside_protection)})
        :uiText('{label}: {count} source cells changed ({percent}%).',{label:uiText(map.label),count:deviceNumber(map.changed_cells),percent:decimalText(map.percent.toFixed(2))});
      img.src=map.preview_png || map.png; img.alt=uiText('{label} change map, north at top. {status} Full colour legend follows.',{label:uiText(map.label),status:status.textContent});
      legend.replaceChildren();
      for(const item of map.legend) {const li=document.createElement('li'); const swatch=document.createElement('span'); swatch.className='rebuild-change-swatch'; swatch.style.backgroundColor=item.color; swatch.setAttribute('aria-hidden','true'); li.append(swatch,Number.isFinite(item.cells) ? uiText('{label}: {count} source cells',{label:item.label,count:deviceNumber(item.cells)}) : `${item.label}`); legend.append(li);}
      note.textContent=map.note;
      download.href=map.png; download.download=`rebuild-${draftId}-${map.key}-changes.png`;
    }
    // Loading one figure at a time avoids decoding every field before it is wanted.
    section.addEventListener('toggle',()=>{if(section.open && !img.getAttribute('src')) update();});
    select.addEventListener('change',update);
    card.append(section);
  }
  const repairAllowed = row => row.report?.warning_repair?.safe_to_apply !== false;
  function render(world, rows) {
    const host = node('rebuild-draft-list'); const focused=host.contains(document.activeElement) ? document.activeElement : null; const previous=new Map([...host.children].map(el=>[el.dataset.id,el])); const content=document.createDocumentFragment();
    for (const row of rows.filter(row => row.status !== 'discarded')) {
      const prior=previous.get(row.id), key=JSON.stringify(row);
      if(prior && renderKeys.get(prior)===key) {content.append(prior); continue;}
      const card = document.createElement('details'); card.className = 'rebuild-draft-card'; card.dataset.id=row.id; renderKeys.set(card,key); card.open=prior?.open || row.id === openRepairId;
      const summary = document.createElement('summary'); summary.textContent = `${row.name} · ${row.status}${row.stale ? uiText(' · source changed') : ''}`; card.append(summary);
      const created = new Date(row.created_at * 1000);
      const started = document.createElement('p');
      const time = document.createElement('time');
      time.dateTime = created.toISOString();
      time.textContent = uiText('Started {time}', {time:created.toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.())});
      started.append(time);
      card.append(started);
      if (row.error) paragraph(card, row.error);
      if (row.stale) paragraph(card, uiText('The source changed since this draft began. It cannot be accepted; build a fresh draft to compare the current world.'));
      if (['queued','building','saving'].includes(row.status)) paragraph(card, row.step || uiText('Building the isolated draft…'));
      localRegenerationReview(card,row.local_regeneration,row.id,row.report);
      if (row.report) {
        const repair = row.report.warning_repair;
        if (repair) {
          const biome = repair.check === 'ecology.biome_speckle';
          const metric = biome ? uiText('Isolated biome cells') : uiText('Inland sea circularity');
          const reading = number => Number.isFinite(number)
            ? (biome ? `${deviceNumber(number * 100, {maximumFractionDigits: 2})}%`
              : deviceNumber(number, {maximumFractionDigits: 3})) : uiText('Unavailable');
          paragraph(card, repair.cleared
            ? uiText('{metric}: {before} → warning cleared', {metric, before: reading(repair.before)})
            : uiText('{metric}: {before} → {after}', {metric, before: reading(repair.before), after: reading(repair.after)}));
          if (repair.planned_cells) {
            paragraph(card, uiText('The shore stroke covers {count} cells before the rebuild.', {
              count: deviceNumber(repair.planned_cells),
            }));
          }
          paragraph(card, uiText('Exact footprint: {ground} elevation cells and {biomes} biome cells changed.', {
            ground: deviceNumber(repair.elevation_cells), biomes: deviceNumber(repair.biome_cells || 0),
          }));
          if (!repair.safe_to_apply) paragraph(card, said(repair, 'reason'));
        }
        paragraph(card, row.report.notice);
        const table = document.createElement('table');
        const caption = document.createElement('caption'); caption.textContent = uiText('Measured changes across the saved grid'); table.append(caption);
        const body = table.createTBody();
        for(const field of row.report.fields) {
          const tr=body.insertRow();
          const system = document.createElement('th');
          system.scope = 'row';
          system.textContent = uiText(field.label);
          tr.append(system);
          const values=[field.available ? `${deviceNumber(field.changed_cells)} (${decimalText(field.percent.toFixed(2))}%)` : uiText('Unavailable'),
            field.available && field.unit ? uiText('{minimum} to {maximum} {unit}; tolerance {tolerance}',{minimum:decimalText(unsignedZero(field.minimum.toFixed(2))),maximum:decimalText(unsignedZero(field.maximum.toFixed(2))),unit:field.unit,tolerance:field.tolerance}) : field.available ? uiText('Cells with a different classification') : uiText('Missing or incompatible saved field')];
          values.forEach(text=>{const td=tr.insertCell(); td.textContent=text;});
        }
        card.append(comparisonTable(table, [
          uiText('System'), uiText('Changed cells'), uiText('Range / detail'),
        ]));
        spatialReview(card,row.report,row.id);
        window.AtlasRebuildContinuity.render(card,row.report,row.id,{
          editable:row.status==='ready' && !row.stale,
          accepted:row.status==='accepted',
          save:async payload=>{
            if(busy || owner()!==world) throw Error(uiText('Another draft action is in progress, or the active world changed.'));
            const ticket=epoch; busy=true; refreshSequence++;
            try {
              const updated=await api(world,{...payload,action:payload.action==='review-reference'?'review-reference':'review-identity',id:row.id});
              if(!current(world,ticket)) throw Error(uiText('The active world changed. Reopen this draft to see its saved decision.'));
              Object.assign(row,updated);
              const accept=card.querySelector('.rebuild-accept');if(accept)accept.disabled=row.stale || !repairAllowed(updated) || !!updated.report.continuity?.reference_impact?.blocked_count;
              renderKeys.set(card,JSON.stringify(updated));
              return updated.report.continuity;
            } finally {busy=false;}
          }
        });
        // A refresh can replace this draft after a saved decision. Keep the
        // review sections the author was reading open in the new report.
        if (prior) {
          for (const selector of ['.rebuild-continuity', '.rebuild-reference-impact']) {
            const section = card.querySelector(selector);
            if (section && prior.querySelector(selector)?.open) section.open = true;
          }
        }
        for(const record of row.report.records) paragraph(card, `${record.label}: ${record.available ? record.changed ? uiText('saved collection changed') : uiText('unchanged') : uiText('comparison unavailable')}`);
        const maps=document.createElement('details'); const title=document.createElement('summary'); title.textContent=uiText('Compare map thumbnails'); maps.append(title);
        for(const pair of row.report.images) {
          const group=document.createElement('div'); group.className='rebuild-draft-images';
          for(const side of ['before','after']) {const figure=document.createElement('figure'); const img=document.createElement('img'); img.src=pair[side]; img.alt=side==='before'?uiText('{label} — original',{label:pair.label}):uiText('{label} — rebuilt draft',{label:pair.label}); const label=document.createElement('figcaption'); label.textContent=img.alt; figure.append(img,label); group.append(figure);}
          maps.append(group);
        }
        card.append(maps);
      }
      const actions=document.createElement('div'); actions.className='btn-row';
      const blocked=row.stale || !repairAllowed(row) || !!row.report?.continuity?.reference_impact?.blocked_count;
      if(row.status === 'ready') {
        button(actions,uiText('Save rebuilt copy'),event=>act(world,row,'accept',event.currentTarget),blocked).classList.add('rebuild-accept');
        button(actions,uiText('Replace this world'),event=>act(world,row,'adopt',event.currentTarget),blocked).classList.add('rebuild-adopt');
      }
      if(row.status === 'accepted' && row.adopted) {
        paragraph(card, row.original_kept
          ? uiText('This world was replaced by the rebuilt draft. The original is kept beside the draft until you let it go.')
          : uiText('This world was replaced by the rebuilt draft.'));
        if(row.original_kept) {
          button(actions,uiText('Put the original back'),event=>act(world,row,'restore-original',event.currentTarget)).classList.add('rebuild-restore');
          button(actions,uiText('Let the original go'),event=>act(world,row,'discard',event.currentTarget));
        }
      }
      else if(row.status === 'accepted') {const link=document.createElement('a'); link.className='btn btn-ghost btn-sm'; link.href='/?scene_world='+encodeURIComponent(row.target_id); link.textContent=uiText('Open rebuilt copy'); actions.append(link);}
      else if(['building','queued'].includes(row.status)) button(actions,uiText('Cancel draft build'),event=>act(world,row,'cancel',event.currentTarget));
      else if(!['saving','restored'].includes(row.status)) button(actions,uiText('Discard draft'),event=>act(world,row,'discard',event.currentTarget));
      card.append(actions); content.append(card);
    }
    host.replaceChildren(content);
    if(focused?.isConnected) focused.focus({preventScroll:true});
    if(!host.children.length) paragraph(host,uiText('No comparison drafts yet. Your pending edits stay on the original until you choose what to keep.'));
  }
  async function refresh(clearMessage = true) {
    clearTimeout(timer); const world=owner(), ticket=epoch, sequence=++refreshSequence;
    if(!world || (!panel.open && !pendingHandover) || busy) return;
    if(clearMessage) message(uiText('Updating draft…'));
    try {
      const data=await api(world);
      if(!current(world,ticket) || sequence!==refreshSequence) return;
      if(data.unavailable){render(world,[]);message(data.unavailable);return;}
      const handover = pendingHandover;
      if (handover && current(handover.world,handover.ticket)) {
        const completed = data.drafts.find(row=>row.id===handover.id);
        if (!completed || completed.error || !['ready','saving','queued','building'].includes(completed.status)) {
          try {
            if (completed?.adopted && completed.status==='accepted') {
              await window.AtlasEditorBridge?.reloadWorld?.(world);
              if(current(world,ticket)) message(uiText('World replaced by its rebuilt draft. The original is kept until you let it go.'));
            } else if(current(world,ticket)) {
              message(completed?.error || uiText('Replacement did not finish. Refresh drafts to review its state.'));
            }
          } finally {
            if(pendingHandover===handover) {pendingHandover=null;handover.resume?.();}
          }
          if(!current(world,ticket) || sequence!==refreshSequence) return;
          clearMessage=false;
        }
      }
      const saving = pendingSave;
      if (saving && current(saving.world,saving.ticket)) {
        const row = data.drafts.find(item=>item.id===saving.id);
        if (!row || row.error || !['saving','queued'].includes(row.status)) {
          pendingSave = null;
          message(row?.status==='accepted' && !row.error ? uiText('Rebuilt copy saved. Open it from this draft or the World Library.')
            : uiText('The rebuilt copy was not saved: {reason} The draft is still here to retry.',{reason:row?.error || uiText('the save stopped before it finished.')}));
          clearMessage = false;
        }
      }
      render(world,data.drafts);
      if(clearMessage && !pendingHandover) message(uiText('Drafts refreshed. The original world is unchanged.'));
      if(pendingHandover || pendingSave || data.drafts.some(row=>['building','queued','saving'].includes(row.status))) timer=setTimeout(()=>refresh(false),2500);
    } catch(error) {
      if(current(world,ticket) && sequence===refreshSequence) {
        message(uiText('Could not refresh drafts: {message} Use Refresh drafts to retry.',{message:error.message}));
        if(pendingHandover) timer=setTimeout(()=>refresh(false),2500);
      }
    }
  }
  async function startDraft(readSubmission, control) {
    if (busy || !owner()) return;
    const submission = readSubmission(), world = owner(), ticket = epoch;
    const key = JSON.stringify(submission);
    const repair = Boolean(submission.repair_check);
    const approved = await window.AtlasEditorBridge?.requestConfirmation?.({
      title: repair ? uiText('Build a verified repair comparison?') : 'Build a separate comparison draft?',
      description: repair
        ? uiText('Try this warning’s repair on a separate copy. Review the measured changes before replacing the saved world. Pending Sculpt edits stay separate.')
        : 'This runs the full simulation and copies the project files, which needs additional time and disk space. The original world stays unchanged. You will review completed results before saving a separate world.',
      confirmLabel: repair ? uiText('Build repair comparison') : 'Build comparison draft',
    });
    if (!approved || !current(world, ticket)) return;
    if (key !== JSON.stringify(readSubmission())) {
      message(uiText('The edits changed during confirmation. Review them and try again.'));
      return;
    }
    if (repair) {
      if (!node('editor-toolbar').open) node('btn-open-sculptor')?.click();
      node('sculpt-open-edits')?.click();
      panel.hidden = false;
      panel.open = true;
      panel.scrollIntoView({block: 'nearest'});
    }
    busy = true;
    refreshSequence++;
    node('btn-build-draft').disabled = true;
    message(uiText('Starting isolated rebuild…'));
    if (!retrySubmission || retrySubmission.key !== key) {
      retrySubmission = {key, id: crypto.randomUUID().replaceAll('-', '')};
    }
    try {
      const id = retrySubmission.id;
      const result = await trackWork(() => api(world, {...submission, action: 'start', id}), {
        control, working: 'Starting…', notice: {title: 'Still starting the comparison draft',
          detail: 'The world is being copied so the rebuild can run beside it. The draft list updates once it starts.'},
      });
      retrySubmission = null;
      if (current(world, ticket)) {
        if (repair) openRepairId = id;
        message(['started', 'queued', 'building'].includes(result.status)
          ? uiText('Draft started. Pending edits remain on your original world.')
          : uiText('Previous request found. Review its status below; use Build comparison draft again for a new run.'));
      }
    } catch (error) {
      if (error.serverResponse) retrySubmission = null;
      if (current(world, ticket)) message(error.serverResponse ? error.message
        : uiText('{message} Refresh drafts before retrying; the build may already have started.', {message: error.message}));
    } finally {
      busy = false;
      node('btn-build-draft').disabled = false;
      if (current(world, ticket)) await refresh(false);
    }
  }
  node('btn-build-draft').addEventListener('click', event => startDraft(submissionFor, event.currentTarget));
  /* With nothing pending the panel steps aside unless a draft is listed
     (sculpt-workspace.js syncCompare), and its list is read only once it is
     open: a world that already holds drafts would never show them. The
     closed panel looks for drafts when the world opens and when the Edits
     tab is chosen, and lists any it finds. */
  async function peek() {
    const world=owner(), ticket=epoch;
    if(!world || panel.open || busy) return;
    try {
      const data=await api(world);
      if(!current(world,ticket) || panel.open || !data.drafts.some(row=>row.status!=='discarded')) return;
      render(world,data.drafts);
      panel.hidden=false;
    } catch(_error) { /* Opening the panel reads the list again and says what failed. */ }
  }
  node('btn-refresh-drafts').addEventListener('click',()=>trackWork(()=>refresh(),{control:node('btn-refresh-drafts'),notice:false}));
  panel.addEventListener('toggle',()=>{if(panel.open) refresh(); else if(!pendingHandover) clearTimeout(timer);});
  node('sculpt-open-edits')?.addEventListener('click',()=>peek());
  window.AtlasRebuildDrafts={placePanel,
    startRepair(checkId, control) {
      return startDraft(() => ({active_revision: submissionFor().active_revision, repair_check: checkId}), control);
    },
    worldChanged(){epoch++; openRepairId=null; clearTimeout(timer); retrySubmission=null; pendingSave=null; const handover=pendingHandover;pendingHandover=null;handover?.resume?.(); node('rebuild-draft-list').replaceChildren(); message(''); setTimeout(()=>panel.open ? refresh() : peek(),0);}};
  placePanel();
})();

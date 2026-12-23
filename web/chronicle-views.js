/* Dated views of the saved Chronicle. Dates are local years and one-based days;
   no browser Date objects or Earth calendar assumptions enter this module. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasChronicleViews = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const finite = value => typeof value === 'number' && Number.isFinite(value);
  /* The character pages' born and died years (world/manuscript/links.py
     lifelines), by folded name and alias, for the ages beside an event's
     participants. Set by create() once read; empty until then. */
  let people = new Map();
  const fold = value => String(value ?? '').trim().toLocaleLowerCase();
  function peopleBy(list = []) {
    const out = new Map();
    for (const person of list) {
      for (const name of [person.id, person.name, ...(person.aliases || [])]) {
        if (fold(name) && !out.has(fold(name))) out.set(fold(name), person);
      }
    }
    return out;
  }
  // A character's age in a year: none before the birth or after the death.
  function ageIn(person, year) {
    if (!person || !Number.isInteger(person.born) || !finite(year)) return null;
    const at = Math.floor(year);
    if (at < person.born || (Number.isInteger(person.died) && at > person.died)) return null;
    return at - person.born;
  }
  function participantAges(row) {
    return (row.event.participants || []).map(name => {
      const age = ageIn(people.get(fold(name)), row.start);
      return age === null ? '' : t('{name}, aged {age}', {name, age});
    }).filter(Boolean).join(', ');
  }
  // A sentence of a history record, its years in the world's calendar.
  const told = (row, field) => globalThis.AtlasWorldCalendar?.told?.(row, field) ?? String(row?.[field] ?? '');
  function rows(eras = [], query = '') {
    const search = query.trim().toLocaleLowerCase();
    return eras.flatMap(era => (era.events || []).map(event => ({event, era,
      start: finite(event.year) ? event.year : finite(era.start_year) ? era.start_year : null,
      end: finite(event.end_year) ? event.end_year : null,
      inherited: !finite(event.year) && finite(era.start_year)})))
      .filter(row => !search || [row.event.title, told(row.event, 'title'), row.era.title, row.event.type,
        ...(row.event.participants || [])].join(' ').toLocaleLowerCase().includes(search))
      .sort((a, b) => (a.start ?? Infinity) - (b.start ?? Infinity)
        || (a.event.day_of_year ?? Infinity) - (b.event.day_of_year ?? Infinity)
        || String(a.event.title).localeCompare(String(b.event.title)));
  }
  const cal = year => globalThis.AtlasWorldCalendar?.year?.(year) ?? year;
  const eraTitle = title => globalThis.AtlasWorldCalendar?.eraTitle?.(title) ?? title;
  function date(row) {
    if (row.start === null) return t('Undated');
    // Told by its last year, as the Read list tells it: an end year is the
    // first year the event no longer holds.
    const years = row.end !== null && row.end - 1 > row.start
      ? t('Year {start}–{end}', {start: cal(row.start), end: cal(row.end - 1)}) : t('Year {year}', {year: cal(row.start)});
    return `${years}${finite(row.event.day_of_year) ? ` · ${t('day {day}', {day: row.event.day_of_year})}` : ''}${row.inherited ? ` · ${t('era start')}` : ''}`;
  }
  /* The Gantt's own unit is the year the Chronicle dates every event in, so
     a dragged event lands on a whole year and never between two. */
  function ganttYearAt(fraction, min, max) {
    if (!finite(fraction) || !finite(min) || !finite(max)) return null;
    return Math.round(min + Math.min(1, Math.max(0, fraction)) * (max - min));
  }
  /* An event moved to a new start year keeps its length: an end year moves
     with it. An event with no year of its own takes the year it is left at. */
  function movedYears(event, start, year) {
    const to = Math.round(year);
    const from = finite(event?.year) ? event.year : finite(start) ? start : to;
    return {year: to, end_year: finite(event?.end_year) ? event.end_year + (to - from) : null};
  }
  function button(row, movable = false) {
    const status = row.event.canon_status || 'author_canon';
    const provenance = esc(status.startsWith('generated_') ? t('Suggested') : status === 'measured_foundation' ? t('Measured') : t('Canon'));
    const ages = participantAges(row);
    const keys = movable ? ' aria-keyshortcuts="ArrowLeft ArrowRight"' : '';
    return `<div class="date-event-entry"><button type="button" class="date-event" data-tip="Read this event, or edit it while Edit is open." data-chronicle-edit-event="${esc(row.event.id)}"${keys}><strong>${esc(told(row.event, 'title'))}</strong><small>${esc(date(row))} · ${esc(eraTitle(row.era.title))} · ${provenance}</small>${ages ? `<small class="date-event-ages">${esc(ages)}</small>` : ''}</button><button type="button" class="text-btn chronicle-connect-event" data-tip="Read the places and writing linked to this event." data-chronicle-connect-event="${esc(row.event.id)}" aria-label="${esc(t('Places and writing for {title}', {title: told(row.event, 'title')}))}" data-i18n="Places &amp; writing ↗">Places &amp; writing ↗</button></div>`;
  }
  function timeline(list) {
    if (!list.length) return '<p class="side-note" data-i18n="No matching events. Add an event in the Chronicle editor.">No matching events. Add an event in the Chronicle editor.</p>';
    return `<ol class="date-timeline">${list.map(row => `<li>${button(row)}</li>`).join('')}</ol>`;
  }
  function gantt(list) {
    const dated = list.filter(row => row.start !== null);
    if (!dated.length) return timeline(list);
    const min = Math.min(...dated.map(row => row.start));
    const max = Math.max(min + 1, ...dated.map(row => row.end ?? row.start + 1));
    const width = max - min;
    const plotted = dated.map(row => {
      const left = (row.start - min) / width * 100;
      const right = ((row.end ?? row.start) - min) / width * 100;
      return `<li>${button(row, true)}<div class="gantt-track" aria-hidden="true" data-gantt-min="${min}" data-gantt-max="${max}"><i class="${row.end === null ? 'gantt-point' : 'gantt-bar'}" data-chronicle-gantt-event="${esc(row.event.id)}" style="left:${left}%;width:${Math.max(0, right-left)}%"></i></div></li>`;
    }).join('');
    return `<p class="side-note">${esc(t('Years {min}–{max}. Bars show how long events lasted; dots mark events with no end year. Lasting effects stay noted in each event.', {min: cal(min), max: cal(max)}))}</p><p class="side-note gantt-hint">${esc(t('Drag an event along the years to move it in time. With an event focused, press Left or Right.'))}</p><ol class="date-gantt">${plotted}</ol>${list.some(row => row.start === null) ? `<h4 data-i18n="Undated">Undated</h4>${timeline(list.filter(row => row.start === null))}` : ''}`;
  }
  /* One bar per character from birth to death (to the last dated year for
     the living), with a dot at each Chronicle event they take part in and
     each dated scene they are in. Filtered by house. */
  function lifelinesMarkup(list, data, house = '') {
    const all = (data?.people || []).filter(person => Number.isInteger(person.born));
    const houses = [...new Set(all.map(person => person.house).filter(Boolean))].sort((a, b) => a.localeCompare(b));
    const shown = all.filter(person => !house || person.house === house)
      .sort((a, b) => a.born - b.born || String(a.name).localeCompare(String(b.name)));
    const filter = houses.length ? `<div class="data-view-controls"><label><span data-i18n="House">House</span> <select data-lifelines-house><option value="" data-i18n="Every house">Every house</option>${houses.map(name => `<option value="${esc(name)}"${name === house ? ' selected' : ''}>${esc(name)}</option>`).join('')}</select></label></div>` : '';
    if (!data) return `<p class="side-note" role="status">${esc(t('Reading the character pages…'))}</p>`;
    if (!shown.length) return `${filter}<p class="side-note" data-i18n="Give a character page a Born year to draw their lifeline.">Give a character page a Born year to draw their lifeline.</p>`;
    const touches = person => {
      const names = new Set([person.id, person.name, ...(person.aliases || [])].map(fold));
      return list.filter(row => row.start !== null && (row.event.participants || []).some(name => names.has(fold(name))));
    };
    const scenes = person => (data.scenes || []).filter(scene => (scene.people || []).includes(person.id));
    const years = shown.flatMap(person => [person.born, person.died ?? person.born,
      ...touches(person).map(row => row.start), ...scenes(person).map(scene => scene.year)])
      .concat(list.filter(row => row.start !== null).map(row => row.start)).filter(finite);
    const min = Math.min(...years);
    const max = Math.max(min + 1, ...years);
    const at = year => (year - min) / (max - min) * 100;
    const plotted = shown.map(person => {
      const end = Number.isInteger(person.died) ? person.died : max;
      const dots = touches(person).map(row => `<i class="lifeline-event" style="left:${at(row.start)}%" title="${esc(t('{name}, aged {age}', {name: told(row.event, 'title'), age: ageIn(person, row.start) ?? '—'}))}"></i>`)
        .concat(scenes(person).map(scene => `<i class="lifeline-scene" style="left:${at(scene.year)}%" title="${esc(t('{name}, aged {age}', {name: scene.title || scene.chapter_title, age: ageIn(person, scene.year) ?? '—'}))}"></i>`)).join('');
      const span = Number.isInteger(person.died) ? t('Year {start}–{end}', {start: person.born, end: person.died}) : t('Born year {year}', {year: person.born});
      // The bar is drawn for the eye; a screen reader hears its dots' words.
      const heard = touches(person).map(row => t('{name}, aged {age}', {name: told(row.event, 'title'), age: ageIn(person, row.start) ?? '—'}))
        .concat(scenes(person).map(scene => t('{name}, aged {age}', {name: scene.title || scene.chapter_title, age: ageIn(person, scene.year) ?? '—'})));
      const roles = {parents: t('Parents'), children: t('Children'), spouses: t('Partners'), siblings: t('Brothers and sisters')};
      const family = (person.family || []).map(link => [roles[link.role], link.name,
        globalThis.AtlasFamilyChart?.label(link.status) || link.status, link.secret ? t('Secret') : ''].filter(Boolean).join(' · ')).join('\n');
      return `<li><div class="lifeline-who"><strong${family ? ` title="${esc(family)}"` : ''}>${esc(person.name)}</strong><small>${esc(span)}${person.house ? ` · ${esc(person.house)}` : ''}</small>${heard.length ? `<span class="sr-only">${esc(heard.join('; '))}</span>` : ''}</div><div class="gantt-track lifeline-track" aria-hidden="true"><i class="gantt-bar${Number.isInteger(person.died) ? '' : ' lifeline-living'}" style="left:${at(person.born)}%;width:${Math.max(0, at(end) - at(person.born))}%"></i>${dots}</div></li>`;
    }).join('');
    return `${filter}<p class="side-note">${esc(t('Years {min}–{max}. Each bar runs from birth to death; round dots are Chronicle events, square dots are dated scenes.', {min: cal(min), max: cal(max)}))}</p><ol class="date-gantt date-lifelines">${plotted}</ol>`;
  }
  function monthBlocks(calendar) {
    const length = Number(calendar?.year?.days);
    if (!Number.isFinite(length) || length <= 0) return [];
    // A final fractional day occupies one calendar cell. Very long years
    // stay browsable one block at a time instead of allocating a giant grid.
    const days = Math.ceil(length);
    const period = Number(calendar?.month?.synodic_days);
    const natural = Number.isFinite(period) && period > 0;
    const step = natural ? Math.max(1, period) : 30;
    const blocks = [];
    for (let index = 0; index < Math.ceil(days / step); index++) {
      const start = Math.ceil(index * step) + 1;
      const end = Math.min(days, Math.ceil((index + 1) * step));
      if (start <= end) blocks.push({start, end, label: natural ? t('Month {number}', {number: index + 1}) : t('Days {start}–{end}', {start, end})});
    }
    return blocks;
  }
  /* The festivals of a culture's calendar (world/calendar_designer.py) on a
     one-based day of the year: yearly ones on their day, monthly ones on the
     same day of every moon. */
  function festivalsOn(design, calendar, day) {
    const synodic = Number(calendar?.month?.synodic_days);
    const today = day - 1;
    return (design?.festivals || []).filter(feast => {
      const at = Number(feast.day_of_year);
      if (feast.recurrence === 'monthly' && synodic > 0) {
        const offset = at % synodic, k = Math.floor((today - offset) / synodic);
        return [k, k + 1].some(j => Math.floor(offset + j * synodic) === today);
      }
      return Math.floor(at) === today;
    }).map(feast => feast.name);
  }
  function calendarMarkup(list, calendar, year, blockIndex = 0) {
    const design = calendar.design || null;
    const blocks = monthBlocks(calendar).map((row, index) => (design?.months?.[index]?.name && calendar.month
      ? {...row, label: design.months[index].name} : row));
    if (!blocks.length) return '<p class="side-note" data-i18n="The world calendar is unavailable.">The world calendar is unavailable.</p>';
    const block = blocks[Math.max(0, Math.min(blocks.length-1, blockIndex))];
    const annual = list.filter(row => row.start === year);
    const days = annual.filter(row => Number.isInteger(row.event.day_of_year) && row.event.day_of_year >= 1 && row.event.day_of_year <= Math.ceil(calendar.year.days));
    const without = annual.filter(row => !days.includes(row));
    const selected = days.filter(row => row.event.day_of_year >= block.start && row.event.day_of_year <= block.end);
    const grouped = new Map();
    selected.forEach(row => {const day = row.event.day_of_year; if (!grouped.has(day)) grouped.set(day, []); grouped.get(day).push(row);});
    // Page at most 60 days even on a world with a very long lunar month.
    const offset = Math.max(0, Math.min(block.end-block.start, Number(calendar.pageOffset) || 0));
    const start = block.start + offset, end = Math.min(block.end, start + 59);
    const cells = Array.from({length:end-start+1}, (_, index) => {
      const day = start + index;
      const feasts = design ? festivalsOn(design, calendar, day) : [];
      return `<li><span class="calendar-day">${esc(t('Day {day}', {day}))}</span>${feasts.map(name => `<span class="calendar-festival">${esc(name)}</span>`).join('')}${(grouped.get(day) || []).map(button).join('')}</li>`;
    }).join('');
    return `<p class="side-note">${esc(calendar.day?.per_turn
      ? t('{count} {count|one:day|other:days} of 24 hours per year.', {count: calendar.year.days})
      : t('{count} {count|one:local day|other:local days} per year.', {count: calendar.year.days}))} ${esc(calendar.month ? t('Months follow this world’s moon.') : t('No lunar months; shown in blocks of 30 days.'))} ${esc(t('This calendar places event starts; durations are in Gantt.'))}</p><div class="data-view-controls">${(calendar.choices || []).length ? `<label><span data-i18n="Culture’s calendar">Culture’s calendar</span> <select data-calendar-culture><option value="" data-i18n="The world’s own days">The world’s own days</option>${calendar.choices.map(([id, label]) => `<option value="${esc(id)}"${design?.id === id ? ' selected' : ''}>${esc(label)}</option>`).join('')}</select></label>` : ''}<label data-i18n="Month / day block">Month / day block <select data-calendar-block>${blocks.map((row,i)=>`<option value="${i}" ${row===block?'selected':''}>${esc(row.label)}</option>`).join('')}</select></label>${block.end-block.start >= 60 ? `<button type="button" data-calendar-page="-60" ${offset===0?'disabled':''} data-i18n="Previous days">Previous days</button><span>${esc(t('Days {start}–{end}', {start, end}))}</span><button type="button" data-calendar-page="60" ${end===block.end?'disabled':''} data-i18n="Next days">Next days</button>` : ''}</div><ol class="event-calendar">${cells}</ol><h4 data-i18n="Year-only events / dates outside this calendar">Year-only events / dates outside this calendar</h4>${without.length ? timeline(without) : '<p class="side-note" data-i18n="No year-only events.">No year-only events.</p>'}${list.some(row=>row.start===null)?`<h4 data-i18n="Undated">Undated</h4>${timeline(list.filter(row=>row.start===null))}`:''}`;
  }
  function create({document:doc, state, fetch:request, onSelect = () => {}, onConnections = () => {},
                   onMove = async () => false}) {
    let world = null, calendar = null, pending = null, error = '', block = 0, pageOffset = 0, chosenYear = null;
    // The character pages' lifelines, read once a world, and the house shown.
    let lives = null, house = '';
    // The cultures' calendars, read once a world, and the one shown.
    let designs = null, culture = '';
    // The rows last drawn, so a drag or a key press can name its event.
    let lastRows = [];
    // One move at a time: the view is drawn again after each save.
    let moving = false, drag = null;
    let active = false;
    const listeners = [];
    const el = id => doc.getElementById(id);
    const listen = (node, type, fn) => {if(node?.addEventListener){node.addEventListener(type,fn);listeners.push([node,type,fn]);}};
    function load() {
      const id = state.activeWorldId;
      if (id !== world) {world=id;calendar=null;pending=null;error='';block=0;pageOffset=0;chosenYear=null;designs=null;culture='';lives=null;house='';people=new Map();if(id)loadLives(id);}
      if (!id || calendar || pending || error) return;
      const captured = id;
      pending = request(`/api/worlds/${encodeURIComponent(id)}/calendar`).then(async response => {
        if (!response.ok) throw new Error(t('Could not read the world calendar.'));
        const result = await response.json();
        if (world===captured && state.activeWorldId===captured) {calendar=result;pending=null;render();}
      }).catch(reason=>{if(world===captured && state.activeWorldId===captured){error=reason.message;pending=null;render();}});
      loadDesigns(captured);
    }
    function loadLives(captured) {
      request(`/api/worlds/${encodeURIComponent(captured)}/manuscript/lifelines`).then(response => (response.ok ? response.json() : null)).then(result => {
        if (world===captured) {lives=result||{people:[],scenes:[]};people=peopleBy(lives.people);render();}
      }).catch(()=>{if(world===captured){lives={people:[],scenes:[]};render();}});
    }
    function loadDesigns(captured) {
      request(`/api/worlds/${encodeURIComponent(captured)}/calendars`).then(response => (response.ok ? response.json() : null)).then(result => {
        if (world===captured && result) {designs=result.calendars||[];render();}
      }).catch(()=>{});
    }
    function render() {
      const host = el('chronicle-date-content');
      if (!host || el('chronicle-date-views')?.open === false) return;
      load();
      const view = el('chronicle-date-view')?.value || 'timeline';
      el('chronicle-calendar-year-field').hidden = view !== 'calendar';
      const list = rows(state.historicalMapData?.eras, el('chronicle-date-search')?.value || '');
      lastRows = list;
      if (chosenYear===null) chosenYear = finite(state.chronicleYear) ? state.chronicleYear : list.find(row=>row.start!==null)?.start ?? 0;
      if (doc.activeElement !== el('chronicle-calendar-year')) el('chronicle-calendar-year').value = chosenYear;
      if (calendar && el('chronicle-event-day')) el('chronicle-event-day').max = Math.ceil(calendar.year.days);
      const say = globalThis.AtlasInterfaceLanguage?.say;
      const choices = (designs || []).map(row => [row.id, `${row.culture_name ? `${row.culture_name} · ` : ''}${say ? say(row.i18n?.name, row.name) : row.name}`]);
      const design = (designs || []).find(row => row.id === culture) || null;
      host.innerHTML = view === 'calendar' ? (calendar ? calendarMarkup(list,{...calendar,pageOffset,choices,design},chosenYear,block)
        : `<p class="side-note" role="status">${esc(error || t('Reading world calendar…'))}</p>${error ? '<button type="button" data-calendar-retry data-i18n="Retry">Retry</button>' : ''}`)
        : view === 'gantt' ? gantt(list) : view === 'lifelines' ? lifelinesMarkup(list, lives, house) : timeline(list);
    }
    /* The date the dragged event would have, in the years this timeline
       dates events in: no save is made until the pointer lets go. */
    function dragDate(row, year) {
      const end = row.end === null ? null : row.end + (year - row.start);
      return end === null ? t('Year {year}', {year: cal(year)}) : t('Year {start}–{end}', {start: cal(year), end: cal(end)});
    }
    /* Move the event a step along the years (the keyboard's way), saving it
       the same as an edit of its date does; focus stays on it. */
    async function moveRow(row, year, entry = null) {
      if (!row || row.start === null || moving || !Number.isFinite(Number(year))) return false;
      const target = Math.round(Number(year));
      if (target === row.start) return false;
      moving = true;
      try {
        const moved = await onMove(row.event.id, target);
        if (moved && entry) {
          const id = String(row.event.id);
          const escaped = globalThis.CSS?.escape ? globalThis.CSS.escape(id) : id;
          el('chronicle-date-content')?.querySelector?.(
            `.date-gantt [data-chronicle-edit-event="${escaped}"]`)?.focus?.();
        }
        return moved;
      } finally { moving = false; }
    }
    function drawDrag(year) {
      if (!drag) return;
      const {row, marker, label, box, min, max} = drag;
      const span = Math.max(1, max - min);
      const snapped = Math.min(max, Math.max(min, Math.round(year)));
      const fraction = (snapped - min) / span;
      marker.style.left = `${(fraction * 100).toFixed(2)}%`;
      label.textContent = dragDate(row, snapped);
      // The date never leaves the track it is being read against.
      const half = Math.min(box.width / 2, Math.max(28, (label.offsetWidth || 56) / 2));
      const x = Math.max(half, Math.min(box.width - half, fraction * box.width));
      label.style.left = `${x.toFixed(1)}px`;
      drag.year = snapped;
    }
    function startDrag(event) {
      if (drag || event.button > 0 || !event.target?.closest) return;
      const marker = event.target.closest('[data-chronicle-gantt-event]');
      const track = marker?.closest('.gantt-track');
      if (!marker || !track) return;
      const row = lastRows.find(item => item.event.id === marker.dataset.chronicleGanttEvent);
      if (!row || row.start === null) return;
      const box = track.getBoundingClientRect();
      const min = Number(track.dataset.ganttMin), max = Number(track.dataset.ganttMax);
      if (!(box.width > 0) || !Number.isFinite(min) || !Number.isFinite(max)) return;
      event.preventDefault();
      marker.setPointerCapture?.(event.pointerId);
      const label = doc.createElement('span');
      label.className = 'gantt-drag-date';
      label.setAttribute('aria-hidden', 'true');
      track.append(label);
      marker.classList.add('is-dragging');
      drag = {row, marker, label, box, min, max, pointerId: event.pointerId,
        grabbed: ganttYearAt((event.clientX - box.left) / box.width, min, max) ?? row.start,
        year: row.start};
      drawDrag(row.start);
    }
    function moveDrag(event) {
      if (!drag || event.pointerId !== drag.pointerId) return;
      event.preventDefault();
      const at = ganttYearAt((event.clientX - drag.box.left) / drag.box.width, drag.min, drag.max);
      if (at === null) return;
      drawDrag(drag.row.start + (at - drag.grabbed));
    }
    function finishDrag(event) {
      if (!drag || (event?.pointerId !== undefined && event.pointerId !== drag.pointerId)) return;
      const {row, year, marker, label, pointerId} = drag;
      const commit = event?.type !== 'pointercancel';
      drag = null;
      marker.classList.remove('is-dragging');
      label.remove();
      try { marker.releasePointerCapture?.(pointerId); } catch (error) { /* already released */ }
      if (commit && Number.isFinite(year) && year !== row.start) moveRow(row, year);
    }
    function keyMove(event) {
      if (drag || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
      const entry = event.target?.closest?.('.date-gantt [data-chronicle-edit-event]');
      if (!entry) return;
      const row = lastRows.find(item => item.event.id === entry.dataset.chronicleEditEvent);
      if (!row || row.start === null) return;
      event.preventDefault();
      moveRow(row, row.start + (event.key === 'ArrowLeft' ? -1 : 1), entry);
    }
    function init() {
      if(active)return;active=true;
      listen(doc, 'cartovox:dossier-saved', event => {
        if (event.detail?.family && event.detail.worldId === world) loadLives(world);
      });
      listen(el('chronicle-date-views'),'toggle',render);
      listen(el('chronicle-date-view'),'change',render);
      listen(el('chronicle-date-search'),'input',render);
      listen(el('chronicle-calendar-year'),'change',()=>{const value=el('chronicle-calendar-year').value; if(value.trim() && Number.isInteger(Number(value)))chosenYear=Number(value);render();});
      // A Gantt event is dragged along the years, or nudged with the arrows.
      listen(el('chronicle-date-content'),'pointerdown',startDrag);
      listen(doc,'pointermove',moveDrag);
      listen(doc,'pointerup',finishDrag);
      listen(doc,'pointercancel',finishDrag);
      listen(el('chronicle-date-content'),'keydown',keyMove);
      listen(el('chronicle-date-content'),'change',event=>{if(event.target.matches('[data-calendar-block]')){block=Number(event.target.value);pageOffset=0;render();}
        // The select is drawn again with the view: the focus goes back to it.
        if(event.target.matches('[data-calendar-culture]')){culture=event.target.value;render();el('chronicle-date-content')?.querySelector('[data-calendar-culture]')?.focus();}
        if(event.target.matches('[data-lifelines-house]')){house=event.target.value;render();el('chronicle-date-content')?.querySelector('[data-lifelines-house]')?.focus();}});
      // A calendar saved in the designer is read again.
      listen(doc,'atlas:calendars-changed',()=>{if(world)loadDesigns(world);});
      listen(el('chronicle-date-content'),'click',event=>{
        const connect=event.target.closest('[data-chronicle-connect-event]');if(connect){onConnections(connect.dataset.chronicleConnectEvent);return;}
        const entry=event.target.closest('[data-chronicle-edit-event]');if(entry){onSelect(entry.dataset.chronicleEditEvent);return;}
        const page=event.target.closest('[data-calendar-page]');if(page){pageOffset=Math.max(0,pageOffset+Number(page.dataset.calendarPage));render();}
        if(event.target.closest('[data-calendar-retry]')){error='';render();}
      });
    }
    function dispose(){active=false;world=null;calendar=null;pending=null;lives=null;listeners.splice(0).forEach(([node,type,fn])=>node.removeEventListener(type,fn));}
    return {init,render,dispose};
  }
  // For tests: the people the ages are read from.
  const setPeople = list => { people = peopleBy(list); };

  /* Chronicle event titles share one placement pass. Measure the actual
     SVG lettering when the map is shown so that wide glyphs, larger text
     and the outline all have room in the sheet's coordinate space. */
  const LABEL = Object.freeze({font: 10.5, lineHeight: 1.3, charWidth: 0.64, gap: 3, pad: 3});

  function labelMetrics(overlay, points, layout) {
    const doc = overlay?.ownerDocument;
    if (!doc?.createElementNS || !doc.defaultView) return layout({});
    const group = doc.createElementNS('http://www.w3.org/2000/svg', 'g');
    group.setAttribute('visibility', 'hidden');
    const probes = new Map();
    for (const point of points) {
      for (const line of wrapLabel(point.text, point.maxChars, point.maxLines)) {
        if (probes.has(line)) continue;
        const probe = doc.createElementNS('http://www.w3.org/2000/svg', 'text');
        probe.setAttribute('class', 'chronicle-event-label');
        probe.textContent = line;
        group.appendChild(probe);
        probes.set(line, probe);
      }
    }
    if (!probes.size) return layout({});
    // Attach all lettering before the first geometry read. Interleaving a
    // text change with each measurement forces a full SVG layout per line.
    overlay.appendChild(group);
    try {
      const style = doc.defaultView.getComputedStyle(group.firstChild);
      const widths = new Map();
      for (const [line, probe] of probes) {
        widths.set(line, Math.max(probe.getComputedTextLength(), probe.getBBox().width));
      }
      return layout({
        font: parseFloat(style.fontSize) || LABEL.font,
        pad: Math.max(LABEL.pad, (parseFloat(style.strokeWidth) || 0) / 2 + 2),
        measure: line => widths.get(line),
      });
    } finally {
      group.remove();
    }
  }

  function wrapLabel(text, maxChars = 24, maxLines = 3) {
    const words = String(text ?? '').trim().split(/\s+/).filter(Boolean);
    const lines = [];
    for (const word of words) {
      const last = lines[lines.length - 1];
      if (last !== undefined && (last + ' ' + word).length <= maxChars) lines[lines.length - 1] = `${last} ${word}`;
      else lines.push(word);
    }
    // Too many lines at this width: a wider measure, never a cut.
    return lines.length > maxLines && maxChars < 40 ? wrapLabel(text, maxChars + 8, maxLines) : lines;
  }

  function placeLabels(points, {width = 1000, height = 500, font = LABEL.font,
                                pad = LABEL.pad, measure} = {}) {
    const line = font * LABEL.lineHeight;
    const overlaps = (a, b) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
    // Every dot is ground no label may cover.
    const taken = points.map(point => {
      const r = (Number(point.radius) || 7) + 1;
      return {x0: point.x - r, x1: point.x + r, y0: point.y - r, y1: point.y + r};
    });
    return points.map((point, index) => {
      const lines = wrapLabel(point.text, point.maxChars, point.maxLines);
      if (!lines.length) return null;
      const w = Math.max(...lines.map(row => measure?.(row) || row.length * font * LABEL.charWidth)) + pad * 2;
      const h = lines.length * line + pad * 2;
      const radius = Number(point.radius) || 7;
      const {x, y} = point;
      // Try the eight nearby spots first, then step away from a cluster.
      // Each displaced label points back to its own dot.
      for (const offset of [0, line * 1.5, line * 3, line * 5]) {
        const r = radius + LABEL.gap + offset;
        const spots = [
          [x + r, y - h / 2, 'start'], [x - r - w, y - h / 2, 'end'],
          [x - w / 2, y - r - h, 'middle'], [x - w / 2, y + r, 'middle'],
          [x + r * 0.7, y - r * 0.7 - h, 'start'], [x + r * 0.7, y + r * 0.7, 'start'],
          [x - r * 0.7 - w, y - r * 0.7 - h, 'end'], [x - r * 0.7 - w, y + r * 0.7, 'end'],
        ];
        for (const [left, top, anchor] of spots) {
          const box = {x0: left, x1: left + w, y0: top, y1: top + h};
          if (box.x0 < 0 || box.y0 < 0 || box.x1 > width || box.y1 > height) continue;
          if (taken.some(other => overlaps(box, other))) continue;
          taken.push(box);
          const textX = anchor === 'start' ? left + pad : anchor === 'end' ? left + w - pad : left + w / 2;
          const endX = Math.max(box.x0, Math.min(x, box.x1));
          const endY = Math.max(box.y0, Math.min(y, box.y1));
          const distance = Math.hypot(endX - x, endY - y);
          const leader = offset && distance > radius
            ? [x + (endX - x) * radius / distance, y + (endY - y) * radius / distance, endX, endY]
            : null;
          return {index, lines, anchor, x: textX, y: top + pad + font * 0.85, lineHeight: line, box, leader};
        }
      }
      return null;
    });
  }

  function labelMarkup(placed, className = 'chronicle-event-label') {
    if (!placed) return '';
    const x = placed.x.toFixed(1);
    const spans = placed.lines.map((row, at) =>
      `<tspan x="${x}"${at ? ` dy="${placed.lineHeight.toFixed(1)}"` : ''}>${esc(row)}</tspan>`).join('');
    const leader = placed.leader
      ? `<line class="chronicle-event-leader${className.includes('is-persistent') ? ' is-persistent' : ''}" ${placed.leader.map((value, i) => `${['x1', 'y1', 'x2', 'y2'][i]}="${value.toFixed(1)}"`).join(' ')}></line>` : '';
    return leader + `<text class="${esc(className)}" x="${x}" y="${placed.y.toFixed(1)}" text-anchor="${placed.anchor}">${spans}</text>`;
  }

  return {rows,date,ganttYearAt,movedYears,timeline,gantt,lifelinesMarkup,ageIn,setPeople,monthBlocks,calendarMarkup,festivalsOn,create,
    wrapLabel,labelMetrics,placeLabels,labelMarkup};
}));

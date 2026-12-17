/* A private Living History preview. Simulation runs in the job queue.
   Scrubbing applies dated changes only and never edits the open world. */
(function (root) {
  'use strict';
  const kinds = {
    capital: ['Capital', '#932b34'], port: ['Port', '#236993'],
    break_of_bulk: ['Transfer town', '#8b4aa2'], checkpoint: ['Checkpoint', '#755039'],
    frontier: ['Frontier town', '#9b550d'], extraction: ['Extraction town', '#595b62'],
    processing: ['Processing town', '#21785f'], market_hub: ['Market hub', '#ae7112'],
    waystation: ['Waystation', '#586f32'],
  };
  const routes = ['', '#903d20', '#006a9b', '#24222d', '#007875'];
  const works = {harbour: 'Great harbour', market: 'Great market hall', granary: 'Great granary',
    sanctuary: 'Great sanctuary', foundry: 'Great foundry'};
  const forms = ['Chiefdom', 'Crown', 'Merchant republic', 'Federation', 'Theocracy'];
  const marks = {work: '#6d3f8f', ruin: '#6b6259', wild: '#3f6b35', raid: '#b3261e'};
  const t = (key, values) => root.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const local = () => root.AtlasContinentMaps?.instance;
  // A history year as the world's calendar writes it (web/world-calendar.js).
  const calendarYear = year => root.AtlasWorldCalendar?.year?.(year) ?? year;

  function atYear(run, year) {
    const modes = run.edges.map(edge => edge[2]);
    const roles = new Map();
    const upgrades = new Set();
    const stocks = run.final.ceilings.map(row => row.map(n => n > 0 ? 4 : -1));
    // Empire life (ES-2). An older preview has none and draws as before.
    const life = run.empire;
    const wild = life ? life.start_wild.slice() : [];
    const ties = new Map((life?.start_ties || []).map(([a, b, s]) => [a + ':' + b, s]));
    const rule = new Map((life?.start_forms || []).map((form, r) => [r, form]));
    const raids = new Map();
    for (const changes of run.changes) {
      if (changes.year > year) break;
      for (const [edge, mode] of changes.links) modes[edge] = mode;
      for (const edge of changes.upgrades || []) upgrades.add(edge);
      for (const [town, role] of changes.roles) roles.set(town, role);
      for (const [i, p, level] of changes.stocks) stocks[i][p] = level;
      for (const [p, band] of changes.wild || []) wild[p] = band;
      for (const [a, b, s] of changes.ties || []) ties.set(a + ':' + b, s);
      for (const [r, form] of changes.forms || []) rule.set(r, form);
      for (const [edge, until] of changes.raids || []) raids.set(edge, until);
    }
    const towns = run.final.towns.filter(town => (town.founded == null || town.founded <= year)
      && (town.ended == null || town.ended > year));
    const built = (life?.works || []).filter(w => w.started <= year && (w.ended == null || w.ended > year))
      .map(w => ({...w, done: w.completed != null && w.completed <= year}));
    const ruins = (life?.ruins || []).filter(row => row[3] <= year && (row[4] == null || row[4] > year));
    for (const [edge, until] of [...raids]) if (until < year) raids.delete(edge);
    return {year, modes, roles, stocks, towns, upgrades, wild, ties, rule, raids, works: built, ruins};
  }

  function create({document: doc, state, fetch, switchTab, annotations, escapeHtml, listen, redraw, filed, requestConfirmation}) {
    const get = key => doc.getElementById('trade-' + key);
    const panel = get('panel');
    if (!panel) return null;
    const field = key => doc.getElementById('chronicle-history-' + key);
    let run, frame, world, focus, region, continent, overlay, bar, token = 0, running = false;
    let lastMapFrame, animation, applying = false;
    const current = ticket => token === ticket && world === state.activeWorldId;
    const active = () => world === state.activeWorldId && Boolean(frame && panel.open);
    const url = suffix => '/api/worlds/' + encodeURIComponent(world) + '/history/' + suffix;
    const status = text => { get('status').textContent = text; };
    const setBusy = value => {
      running = value;
      get('stop').hidden = !value || applying;
      for (const control of ['apply', 'discard']) get(control).disabled = value;
      get('run').disabled = value || Boolean(run);
      get('seed').disabled = value || Boolean(run);
    };
    async function json(path, method, body) {
      const reply = await fetch(path, method ? {method, headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)} : {cache: 'no-store'});
      if (!reply.ok) throw new Error((await reply.json()).error || String(reply.status));
      return reply.json();
    }

    function markup(project, onMap = false) {
      if (!active()) return '';
      const parts = [];
      const scale = onMap ? 1.5 : 1;
      const circle = (point, radius, color, title, opacity = 1) => {
        if (!point || !Number.isFinite(point.x + point.y)) return;
        parts.push(`<circle cx="${point.x}" cy="${point.y}" r="${radius*scale}" fill="${color}" opacity="${opacity}"><title>${escapeHtml(title)}</title></circle>`);
      };
      run.points.forEach((p, index) => {
        if (frame.wild[index] >= 2) circle(project(...p), 2 + frame.wild[index], marks.wild, t('Wild ground'), .06 + frame.wild[index]*.05);
        const levels = frame.stocks.map(row => row[index]).filter(n => n >= 0);
        const depleted = levels.length ? 4 - Math.min(...levels) : 0;
        if (depleted) circle(project(...p), 1.4 + depleted, '#bd6226', t('Resource wear'), .13 + depleted*.08);
      });
      frame.modes.forEach((mode, i) => {
        if (!mode) return;
        const [a, b, old] = run.edges[i];
        const line = run.courses?.[i]?.points || [run.points[a], run.points[b]];
        const segments = onMap && run.local ? [line.map(p => project(...p))] : annotations.segments(line, project);
        for (const segment of segments) {
          if (segment.length < 2 || segment.some(p => !p || !Number.isFinite(p.x+p.y))) continue;
          const d = 'M' + segment.map(p => p.x + ',' + p.y).join('L');
          const raided = frame.raids.has(i);
          parts.push(`<path data-mode="${mode}"${raided ? ' data-raided="1"' : ''} d="${d}" stroke="${raided ? marks.raid : routes[mode]}" stroke-width="${frame.upgrades.has(i) ? 2.5 : old ? 1 : 1.7}" stroke-dasharray="${raided ? '1 2' : mode === 4 ? '1 3' : mode === 2 ? '5 3' : mode === 3 ? '2 1' : 'none'}">${raided ? `<title>${escapeHtml(t('Raided route'))}</title>` : ''}</path>`);
        }
      });
      for (const [, id, name] of frame.ruins) {
        const town = run.final.towns.find(row => row.id === id);
        const point = town && project(...town.at);
        if (point && Number.isFinite(point.x + point.y)) parts.push(`<path class="trade-ruin" d="M${point.x-3*scale},${point.y-3*scale}l${6*scale},${6*scale}m0,${-6*scale}l${-6*scale},${6*scale}" stroke="${marks.ruin}" stroke-width="1.4"><title>${escapeHtml(name+' · '+t('Ruin'))}</title></path>`);
      }
      for (const work of frame.works) {
        const point = project(...work.at);
        if (!point || !Number.isFinite(point.x + point.y)) continue;
        const r = 4.2*scale;
        const label = t(works[work.kind]) + ' · ' + work.town + (work.done ? '' : ' · ' + t('under construction'));
        parts.push(`<path class="trade-work" data-kind="${work.kind}" d="M${point.x},${point.y-r}L${point.x+r},${point.y}L${point.x},${point.y+r}L${point.x-r},${point.y}Z" fill="${work.done ? marks.work : 'none'}" stroke="${marks.work}" stroke-width="1.4"><title>${escapeHtml(label)}</title></path>`);
      }
      for (const town of frame.towns) {
        const kind = kinds[frame.roles.get(town.id)];
        if (kind) circle(project(...town.at), town.founded == null ? 2.4 : 3.6, kind[1], town.name+' · '+t(kind[0]));
      }
      if (focus) circle(project(...focus), 6, 'none', t('Grow trade from here'));
      return `<g class="trade-layer" data-year="${frame.year}">${parts.join('')}</g>`;
    }

    function closeMap() {
      root.cancelAnimationFrame?.(animation);
      lastMapFrame = null;
      overlay?.remove();
      bar?.remove();
      overlay = bar = null;
      state.tradeMapPaint = null;
    }
    function paintMap() {
      if (!overlay) return;
      if (!active()) { closeMap(); return; }
      const box = overlay.getBoundingClientRect();
      if (!box.width || !box.height) return;
      const here = local()?.current();
      if (run.region ? here?.region !== run.region[0] || here.level !== run.region[1]
        : continent ? here?.number !== continent : here) {
        closeMap();
        return;
      }
      const point = state.tradePoint;
      if (!point) return;
      const project = (lon, lat) => {
        const p = here ? local().screenAt(lat, lon) : point(lat, lon);
        return p && {x: p.x-box.left, y: p.y-box.top};
      };
      overlay.setAttribute('viewBox', `0 0 ${box.width} ${box.height}`);
      overlay.innerHTML = markup(project, true);
    }
    function setYear(year, notify = true) {
      if (!run || state.activeWorldId !== world) return;
      const slider = get('year');
      slider.value = String(year);
      frame = atYear(run, Number(slider.value));
      state.tradeYear = {id: run.run_id, year: frame.year};
      get('date').textContent = t('Year {year}', {year: calendarYear(frame.year)});
      if (bar) {
        bar.querySelector('input').value = slider.value;
        bar.querySelector('output').textContent = get('date').textContent;
        paintMap();
      }
      const links = frame.modes.filter((m, i) => m && !run.edges[i][2]).length;
      const towns = frame.towns.filter(town => town.founded != null).length;
      get('summary').textContent = t('New connections {links} · New towns {towns}', {links, towns});
      empire();
      if (focus) {
        const distance = town => {
          const [x, y] = town.at;
          const dx = ((x-focus[0]+540)%360-180)*Math.cos(focus[1]*Math.PI/180);
          return dx*dx + (y-focus[1])**2;
        };
        const nearest = frame.towns.reduce((near, town) => !near || distance(town) < distance(near) ? town : near, null);
        if (nearest) get('summary').textContent += ' · ' + nearest.name;
      }
      if (notify) redraw(frame.year);
    }
    async function showMap() {
      await switchTab('studio');
      if (!active()) return;
      closeMap();
      const viewport = doc.getElementById('map-viewport');
      overlay = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
      overlay.id = 'trade-overlay';
      bar = doc.createElement('div');
      bar.id = 'trade-bar';
      const year = get('year').cloneNode();
      year.removeAttribute('id');
      const back = doc.createElement('button');
      back.type = 'button';
      back.className = 'btn btn-ghost btn-sm';
      back.textContent = t('Chronicle');
      back.onclick = async () => {
        closeMap();
        await switchTab('chronicle');
        doc.getElementById('chronicle-context-run')?.click();
        get('year').focus();
      };
      bar.onpointerdown = bar.onclick = event => event.stopPropagation();
      year.oninput = () => setYear(year.value);
      bar.append(doc.createElement('output'), year, back);
      viewport.append(overlay, bar);
      state.tradeMapPaint = paintMap;
      // The closer map owns its camera. Reproject when it pans or zooms,
      // including inertial movement after the pointer has been released.
      if (run.local) {
        const follow = () => {
          if (!overlay) return;
          const camera = JSON.stringify(local()?.camera());
          if (lastMapFrame !== camera) { lastMapFrame = camera; paintMap(); }
          animation = root.requestAnimationFrame(follow);
        };
        follow();
      }
      setYear(frame.year, false);
      year.focus();
    }
    function empire() {
      const life = run.empire;
      const box = get('empire');
      const chart = get('trend');
      box.hidden = chart.hidden = !life;
      if (!life) return;
      const count = list => list.length;
      const stances = [...frame.ties.values()];
      const ties = t('Trade ties: {friendly} friendly · {wary} wary · {hostile} hostile · {war} at war', {
        friendly: count(stances.filter(s => s >= 4)), wary: count(stances.filter(s => s === 3)),
        hostile: count(stances.filter(s => s === 1 || s === 2)), war: count(stances.filter(s => s === 0))});
      const tally = forms.map(() => 0);
      life.realm_years.forEach(([founded, ended], r) => {
        if ((founded == null || founded <= frame.year) && (ended == null || ended > frame.year)) tally[frame.rule.get(r)] += 1;
      });
      const rule = t('Forms of rule: {forms}', {forms: tally.map((n, i) => n ? t(forms[i]) + ' ' + n : '').filter(Boolean).join(' · ')});
      const done = frame.works.filter(w => w.done).length;
      const lines = [ties, rule, t('Great works {built} · building {building} · ruins {ruins}',
        {built: done, building: frame.works.length - done, ruins: frame.ruins.length})];
      box.replaceChildren(...lines.flatMap((line, i) => i ? [doc.createElement('br'), line] : [line]));
      const series = life.series;
      if (!series.length) { chart.replaceChildren(); return; }
      const top = Math.max(...series.map(row => row[1]), 1e-9);
      const x = year => 200*(year - series[0][0])/Math.max(1, series.at(-1)[0] - series[0][0]);
      const d = 'M' + series.map(row => x(row[0]).toFixed(1) + ',' + (38 - 36*row[1]/top).toFixed(1)).join('L');
      chart.innerHTML = `<path d="${d}"/><line x1="${x(frame.year)}" x2="${x(frame.year)}" y1="0" y2="40"/>`;
    }
    function review(rows) {
      const titles = {road: 'Road', railway: 'Railway', sea_lane: 'Sea lane',
        river_service: 'River service', settlement: 'Town', upgrade: 'Road upgrades', great_work: 'Great works'};
      const groups = new Map();
      for (const row of rows) {
        const key = row.action === 'keep' ? 'upgrade' : row.kind;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(row);
      }
      const blocks = [];
      for (const [key, items] of groups) {
        const group = doc.createElement('details');
        const summary = doc.createElement('summary');
        summary.textContent = t(kinds[key]?.[0] || titles[key]) + ' (' + items.length + ')';
        const list = doc.createElement('ol');
        for (const item of items) {
          const entry = doc.createElement('li');
          entry.textContent = item.name || item.points.map(p => p.map(n => n.toFixed(2)+'°').join(', ')).join(' → ');
          list.append(entry);
        }
        group.append(summary, list);
        blocks.push(group);
      }
      get('review').replaceChildren(...blocks);
    }
    function install(result) {
      run = result;
      frame = null;
      setBusy(false);
      get('result').hidden = !run;
      if (!run) { closeMap(); redraw(); return; }
      get('apply').hidden = run.stale;
      get('advice').textContent = run.stale ? t('The world changed. Discard this preview and try again.')
        : t('Save trade and its Chronicle entry together. One Chronicle undo removes both.');
      review(run.review);
      const slider = get('year');
      slider.min = String(run.params.start_year);
      slider.max = String(run.params.start_year+run.params.span-1);
      get('seed').value = run.run_seed;
      focus ||= run.focus;
      region = run.region;
      continent = run.geometry.scope.continent;
      get('key').replaceChildren(...[...Object.values(kinds), ['Roads', routes[1]],
        ['Sea lanes', routes[2]], ['Railways', routes[3]], ['River services', routes[4]], ['Resource wear', '#bd6226'],
        ...(run.empire ? [['Wild ground', marks.wild], ['Raided route', marks.raid], ['Great work', marks.work], ['Ruin', marks.ruin]] : [])].map(([name, color]) => {
        const item = doc.createElement('span');
        item.style.setProperty('--trade-dot', color);
        item.textContent = t(name);
        return item;
      }));
      setYear(state.tradeYear?.id === run.run_id ? state.tradeYear.year : Number(slider.max));
    }
    async function load(ticket) {
      try {
        const data = await json(url('trade'));
        if (current(ticket)) install(data.preview);
      } catch {
        if (current(ticket)) { setBusy(false); status(t('Trade preview failed')); }
      }
    }
    function enter() {
      const target = state.tradeFocus;
      if (world !== state.activeWorldId) {
        token++;
        world = state.activeWorldId;
        focus = region = continent = run = frame = null;
        get('result').hidden = true;
        closeMap();
        setBusy(false);
        status('');
      }
      if (target?.world === world && world) {
        state.tradeFocus = null;
        focus = target.point;
        region = target.region;
        continent = target.continent;
        panel.open = true;
        get('run').scrollIntoView({block: 'nearest'});
        if (run) setYear(frame.year);
      }
      const here = local()?.current();
      if (!focus && !run) {
        region = here?.region ? [here.region, here.level] : null;
        continent = here && !region ? here.number : null;
      }
      get('scope').textContent = [region ? t('Region') : continent ? t('Continent') : t('World map'),
        focus?.map(x => x.toFixed(2)+'°').join(', ')].filter(Boolean).join(' · ');
      if (!world) { get('run').disabled = true; return; }
      setBusy(running);
      if (!running && panel.open && !run) load(++token);
    }
    async function start(apply = false) {
      if (running || Boolean(run) !== apply || world !== state.activeWorldId || !world) return;
      if (apply) {
        const preview = run;
        const ok = await requestConfirmation({
          title: t('Accept trade'),
          description: get('advice').textContent,
          confirmLabel: t('Accept trade'),
        });
        if (!ok || preview !== run || running || world !== state.activeWorldId) return;
      }
      applying = apply;
      const seed = get('seed');
      if (!seed.value || !seed.checkValidity()) { status(t('Check the trade settings.')); return; }
      const ticket = ++token;
      setBusy(true);
      const message = apply ? t('Saving…') : t('Growing trade…');
      status(message);
      try {
        if (apply) {
          const job = await json('/api/generate/status?world_id='+encodeURIComponent(world)+'&since=0');
          if (!current(ticket)) return;
          if (['queued', 'running'].includes(job.status)) {
            status(t("Wait for this world's current job to finish before accepting trade."));
            return;
          }
        }
        await json(url('run'), 'POST', apply ? {mode: 'trade_apply', run_id: run.run_id} : {mode: 'trade', span: Number(field('span').value),
          start_year: Number(field('start').value), tempo: field('tempo').value,
          run_seed: Number(seed.value), focus, region, continent});
        while (current(ticket)) {
          await new Promise(resolve => root.setTimeout(resolve, 400));
          if (!current(ticket)) return;
          const job = await json('/api/generate/status?world_id='+encodeURIComponent(world)+'&since=0');
          if (!current(ticket)) return;
          if (job.kind !== (apply ? 'trade_accept' : 'trade_history')) throw new Error();
          if (['queued', 'running'].includes(job.status)) {
            status(message+' '+Number(job.progress || 0)+'%');
            continue;
          }
          if (job.status === 'completed') {
            if (apply) {
              install(null);
              status(t('Filed in Chronicle'));
              await filed();
            } else {
              status(t('Trade preview ready'));
              await load(ticket);
              if (current(ticket)) get('year').focus();
            }
          } else if (job.status === 'cancelled') status(t('Trade preview stopped'));
          else if (apply) status(t("Could not file the run. Check the current world and branch."));
          else status(job.error === 'Choose a smaller built region for trade'
            ? t('Choose a smaller built region for trade') : t('Trade preview failed'));
          break;
        }
      } catch (error) {
        if (current(ticket)) status(apply ? error.message : t('Trade preview failed'));
      } finally { if (current(ticket)) setBusy(false); }
    }

    listen(panel, 'toggle', () => {
      if (panel.open) enter();
      else { closeMap(); redraw(); }
    });
    listen(get('year'), 'input', () => setYear(get('year').value));
    listen(root, 'cartovox:world-calendar-changed', () => { if (run && frame) setYear(frame.year, false); });
    // The year's words are written by script, so a new language rewrites them.
    if (doc.defaultView) listen(doc.defaultView, 'atlas:interface-language-changed', () => { if (run && frame) setYear(frame.year, false); });
    // The freight chart is a picture of the slider: a click picks that year.
    listen(get('trend'), 'click', event => {
      if (!run?.empire?.series.length) return;
      const box = get('trend').getBoundingClientRect();
      const slider = get('year');
      const share = Math.min(1, Math.max(0, (event.clientX - box.left)/Math.max(1, box.width)));
      setYear(Math.round(Number(slider.min) + share*(Number(slider.max) - Number(slider.min))));
    });
    listen(get('map'), 'click', showMap);
    listen(get('run'), 'click', () => start());
    listen(get('apply'), 'click', () => start(true));
    listen(get('stop'), 'click', async () => {
      if (!running || world !== state.activeWorldId) return;
      try {
        const job = await json('/api/generate/status?world_id='+encodeURIComponent(world)+'&since=0');
        if (running && job.kind === 'trade_history' && world === state.activeWorldId)
          await json('/api/generate/cancel', 'POST', {world_id: world});
      } catch { status(t('Trade preview failed')); }
    });
    listen(get('discard'), 'click', async () => {
      if (!run || world !== state.activeWorldId) return;
      const ticket = ++token;
      try {
        await json(url('trade'), 'PATCH', {action: 'discard', run_id: run.run_id});
        if (current(ticket)) { status(''); install(null); get('run').focus(); }
      } catch { if (current(ticket)) load(ticket); }
    });
    return {enter, markup, active, range: () => active()
      ? {min: Number(get('year').min), max: Number(get('year').max)} : null,
      sync: year => { if (active() && year !== frame.year) setYear(year, false); },
      dispose: () => { token++; closeMap(); }};
  }
  root.AtlasTradeHistory = {create, atYear};
}(globalThis));

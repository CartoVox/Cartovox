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
  const routes = ['', '#903d20', '#006a9b', '#24222d'];
  const t = (key, values) => root.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const local = () => root.AtlasContinentMaps?.instance;

  function atYear(run, year) {
    const modes = run.edges.map(edge => edge[2]);
    const roles = new Map();
    const stocks = run.final.ceilings.map(row => row.map(n => n > 0 ? 4 : -1));
    for (const changes of run.changes) {
      if (changes.year > year) break;
      for (const [edge, mode] of changes.links) modes[edge] = mode;
      for (const [town, role] of changes.roles) roles.set(town, role);
      for (const [i, p, level] of changes.stocks) stocks[i][p] = level;
    }
    const towns = run.final.towns.filter(town => (town.founded == null || town.founded <= year)
      && (town.ended == null || town.ended > year));
    return {year, modes, roles, stocks, towns};
  }

  function create({document: doc, state, fetch, switchTab, annotations, escapeHtml, listen, redraw, filed, requestConfirmation}) {
    const get = key => doc.getElementById('trade-' + key);
    const panel = get('panel');
    if (!panel) return null;
    const field = key => doc.getElementById('chronicle-history-' + key);
    let run, frame, world, focus, region, overlay, bar, token = 0, running = false;
    let lastMapFrame, animation, applying = false;
    const current = ticket => token === ticket && world === state.activeWorldId;
    const active = () => world === state.activeWorldId && Boolean(frame && panel.open);
    const url = suffix => '/api/worlds/' + encodeURIComponent(world) + '/history/' + suffix;
    const status = text => { get('status').textContent = text; };
    const setBusy = value => {
      running = value;
      get('stop').hidden = !value || applying;
      for (const control of ['apply', 'file', 'discard']) get(control).disabled = value;
      get('run').disabled = value || Boolean(run);
      get('seed').disabled = value || Boolean(run);
    };
    async function json(path, method, body) {
      const reply = await fetch(path, method ? {method, headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)} : {cache: 'no-store'});
      if (!reply.ok) throw new Error(String(reply.status));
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
        const levels = frame.stocks.map(row => row[index]).filter(n => n >= 0);
        const depleted = levels.length ? 4 - Math.min(...levels) : 0;
        if (depleted) circle(project(...p), 1.4 + depleted, '#bd6226', t('Resource wear'), .13 + depleted*.08);
      });
      frame.modes.forEach((mode, i) => {
        if (!mode) return;
        const [a, b, old] = run.edges[i];
        const line = [run.points[a], run.points[b]];
        const segments = onMap && run.region ? [line.map(p => project(...p))] : annotations.segments(line, project);
        for (const segment of segments) {
          if (segment.length < 2 || segment.some(p => !p || !Number.isFinite(p.x+p.y))) continue;
          const d = 'M' + segment.map(p => p.x + ',' + p.y).join('L');
          parts.push(`<path d="${d}" stroke="${routes[mode]}" stroke-width="${old ? 1 : 1.7}" stroke-dasharray="${mode === 2 ? '5 3' : mode === 3 ? '2 1' : 'none'}"/>`);
        }
      });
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
      if (run.region ? here?.region !== run.region[0] || here.level !== run.region[1] : here) {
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
      get('date').textContent = t('Year {year}', {year: frame.year});
      if (bar) {
        bar.querySelector('input').value = slider.value;
        bar.querySelector('output').textContent = get('date').textContent;
        paintMap();
      }
      const links = frame.modes.filter((m, i) => m && !run.edges[i][2]).length;
      const towns = frame.towns.filter(town => town.founded != null).length;
      get('summary').textContent = t('New connections {links} · New towns {towns}', {links, towns});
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
      if (run.region) {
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
    function applyAdvice() {
      return run.region
        ? 'Add the final towns and routes to this region only. File the run separately.'
        : 'Rebuild with the final towns and routes. File the run separately.';
    }
    function install(result, next) {
      run = result;
      frame = null;
      setBusy(false);
      get('result').hidden = !run;
      if (!run) { closeMap(); redraw(); return; }
      get('apply').hidden = next !== 'apply';
      get('file').hidden = next !== 'file';
      const advice = {
        apply: applyAdvice(),
        file: 'Chronicle undo removes the entry. Manage towns and routes in Applied edits.',
        changed: 'The world changed. Discard this preview and try again.',
        incomplete: 'Some edits could not be built. Review Applied edits before continuing.',
      };
      get('advice').textContent = t(advice[next]);
      get('discard').textContent = t(next === 'file' || next === 'incomplete' ? 'Close preview' : 'Discard preview');
      const slider = get('year');
      slider.min = String(run.params.start_year);
      slider.max = String(run.params.start_year+run.params.span-1);
      get('seed').value = run.run_seed;
      focus ||= run.focus;
      region = run.region;
      get('key').replaceChildren(...[...Object.values(kinds), ['Roads', routes[1]],
        ['Sea lanes', routes[2]], ['Railways', routes[3]], ['Resource wear', '#bd6226']].map(([name, color]) => {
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
        if (current(ticket)) install(data.preview, data.next);
      } catch {
        if (current(ticket)) { setBusy(false); status(t('Trade preview failed')); }
      }
    }
    function enter() {
      const target = state.tradeFocus;
      if (world !== state.activeWorldId) {
        token++;
        world = state.activeWorldId;
        focus = region = run = frame = null;
        get('result').hidden = true;
        closeMap();
        setBusy(false);
        status('');
      }
      if (target?.world === world && world) {
        state.tradeFocus = null;
        focus = target.point;
        region = target.region;
        panel.open = true;
        get('run').scrollIntoView({block: 'nearest'});
        if (run) setYear(frame.year);
      }
      const here = local()?.current();
      const blocked = state.activeWorldData?.flat_world || state.activeWorldData?.region_world?.disc || here?.disc || (here && !here.region);
      if (!focus && !run) region = here?.region ? [here.region, here.level] : null;
      get('scope').textContent = blocked ? t('Not yet available for this world shape')
        : [region ? t('Region') : t('World map'), focus?.map(x => x.toFixed(2)+'°').join(', ')].filter(Boolean).join(' · ');
      if (!world || blocked) { get('run').disabled = true; return; }
      setBusy(running);
      if (!running && panel.open && !run) load(++token);
    }
    async function start(apply = false) {
      if (running || Boolean(run) !== apply || world !== state.activeWorldId || !world) return;
      if (apply) {
        const preview = run;
        const ok = await requestConfirmation({
          title: t('Add the towns and roads'),
          description: t(applyAdvice()),
          confirmLabel: t('Add the towns and roads'),
        });
        if (!ok || preview !== run || running || world !== state.activeWorldId) return;
      }
      applying = apply;
      const seed = get('seed');
      if (!seed.value || !seed.checkValidity()) { status(t('Check the trade settings.')); return; }
      const ticket = ++token;
      setBusy(true);
      const message = apply ? t(run.region ? 'Saving…' : 'Rebuilding saved world…') : t('Growing trade…');
      status(message);
      try {
        if (apply && run.region) {
          await json(url('trade'), 'PATCH', {action: 'add_to_region', run_id: run.run_id});
          if (current(ticket)) {
            status(t('Saved'));
            await load(ticket);
          }
          return;
        }
        await json(url('run'), 'POST', apply ? {mode: 'trade_apply', run_id: run.run_id} : {mode: 'trade', span: Number(field('span').value),
          start_year: Number(field('start').value), tempo: field('tempo').value,
          run_seed: Number(seed.value), focus, region});
        while (current(ticket)) {
          await new Promise(resolve => root.setTimeout(resolve, 400));
          if (!current(ticket)) return;
          const job = await json('/api/generate/status?world_id='+encodeURIComponent(world)+'&since=0');
          if (!current(ticket)) return;
          if (job.kind !== (apply ? 'resimulate' : 'trade_history')) throw new Error();
          if (['queued', 'running'].includes(job.status)) {
            status(message+' '+Number(job.progress || 0)+'%');
            continue;
          }
          if (job.status === 'completed') {
            status(t(apply ? 'Rebuild complete' : 'Trade preview ready'));
            await load(ticket);
            if (current(ticket)) get('year').focus();
          } else if (job.status === 'cancelled') status(t('Trade preview stopped'));
          else status(job.error === 'Choose a smaller built region for trade'
            ? t('Choose a smaller built region for trade') : t('Trade preview failed'));
          break;
        }
      } catch {
        if (current(ticket)) status(t('Trade preview failed'));
      } finally { if (current(ticket)) setBusy(false); }
    }

    listen(panel, 'toggle', () => {
      if (panel.open) enter();
      else { closeMap(); redraw(); }
    });
    listen(get('year'), 'input', () => setYear(get('year').value));
    listen(get('map'), 'click', showMap);
    listen(get('run'), 'click', () => start());
    listen(get('apply'), 'click', () => start(true));
    listen(get('file'), 'click', async () => {
      if (running || !run || world !== state.activeWorldId) return;
      const ticket = ++token;
      applying = true;
      setBusy(true);
      try {
        await json(url('trade'), 'PATCH', {action: 'file', run_id: run.run_id, title: t('Trade & empire growth')});
        if (!current(ticket)) return;
        install(null);
        status(t('Filed in Chronicle'));
        await filed();
      } catch {
        if (current(ticket)) status(t('Could not file the run. Check the current world and branch.'));
      } finally {
        if (current(ticket)) setBusy(false);
      }
    });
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

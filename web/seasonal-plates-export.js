/* Twelve monthly satellite-look seasonal plates and a looping GIF (world/seasonal_plates.py). */
(function attachSeasonalPlatesExport(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasSeasonalPlatesExport = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function seasonalPlatesExportModule() {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english) ?? english ?? '';
  const jobCosts = () => globalThis.AtlasJobCosts;

  const DOWNLOAD_RE = /^\/api\/worlds\/[^/]+\/seasonal-plates\/download\?id=seasonal_[a-f0-9]{32}&file=(seasonal_plates\.zip|seasonal_year\.gif|seasonal_plates\.json)$/;

  let bound = false;
  let activeWorldId = null;
  let returnFocus = null;
  let latestPlan = null;
  let planToken = 0;
  let activeJob = null;
  let pollTimer = null;
  let pollToken = 0;

  function doc() { return globalThis.document; }
  function byId(id) { return doc()?.getElementById?.(id) || null; }

  function sessionToken() {
    return doc()?.querySelector?.('meta[name="atlas-session-token"]')?.content || '';
  }

  async function apiRequest(url, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    const headers = new Headers(options.headers || {});
    if (method !== 'GET' && method !== 'HEAD') {
      const token = sessionToken();
      if (token && !headers.has('X-Atlas-Session')) headers.set('X-Atlas-Session', token);
    }
    const response = await globalThis.fetch(url, { ...options, method, headers });
    let body = {};
    try { body = await response.json(); } catch (_) { body = {}; }
    return { ok: response.ok, status: response.status, body };
  }

  function currentOptions() {
    const width = Number(byId('seasonal-plates-width')?.value || 1280);
    const fps = Number(byId('seasonal-plates-fps')?.value || 2);
    const captions = Boolean(byId('seasonal-plates-captions')?.checked ?? true);
    const projection = byId('seasonal-plates-projection')?.value || 'equal-earth';
    const face = byId('seasonal-plates-face')?.value || 'front';
    return { width, fps, captions, projection, face };
  }

  function clearTimer() {
    if (pollTimer !== null) {
      globalThis.clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function setBusy(running) {
    const start = byId('seasonal-plates-start');
    const stop = byId('seasonal-plates-stop');
    const dialog = byId('seasonal-plates-dialog');
    if (dialog) dialog.dataset.exportState = running ? 'running' : (dialog.dataset.exportState === 'completed' ? 'completed' : 'idle');
    if (start) {
      start.disabled = running || Boolean(latestPlan && latestPlan.fits === false) || !latestPlan;
    }
    if (stop) {
      stop.hidden = !running;
      stop.disabled = !running;
    }
    for (const id of ['seasonal-plates-width', 'seasonal-plates-projection', 'seasonal-plates-face',
      'seasonal-plates-fps', 'seasonal-plates-captions']) {
      const control = byId(id);
      if (control) control.disabled = running;
    }
  }

  function clearDownloads() {
    const box = byId('seasonal-plates-downloads');
    if (box) box.hidden = true;
    for (const id of ['seasonal-plates-download-zip', 'seasonal-plates-download-gif', 'seasonal-plates-download-info']) {
      const link = byId(id);
      if (link) {
        link.hidden = true;
        link.removeAttribute('href');
        link.removeAttribute('download');
      }
    }
  }

  function setStatus(message, { progress = null, showProgress = false, isError = false } = {}) {
    const box = byId('seasonal-plates-progress-box');
    const bar = byId('seasonal-plates-progress');
    const status = byId('seasonal-plates-status');
    if (box) box.hidden = !message && !showProgress;
    if (bar) {
      bar.hidden = !showProgress;
      if (typeof progress === 'number' && Number.isFinite(progress)) {
        bar.value = Math.max(0, Math.min(100, Math.round(progress * 100)));
      }
    }
    if (status) {
      status.textContent = message || '';
      status.classList.toggle('is-error', Boolean(isError));
    }
  }

  function renderPlan(planned) {
    latestPlan = planned;
    const pair = byId('seasonal-pair');
    if (pair && planned.preview) {
      pair.replaceChildren();
      for (const frame of planned.preview) {
        const figure = doc().createElement('figure');
        const caption = doc().createElement('figcaption');
        caption.textContent = t('Month {number}', {number: frame.month});
        const image = doc().createElement('img');
        image.alt = '';
        image.src = 'data:image/png;base64,' + frame.png;
        figure.append(image, caption);
        pair.append(figure);
      }
    }
    const projField = byId('seasonal-plates-projection-field');
    const projSelect = byId('seasonal-plates-projection');
    const faceField = byId('seasonal-plates-face-field');
    const steady = byId('seasonal-plates-steady-note');
    const summary = byId('seasonal-plates-summary');
    const sourcesList = byId('seasonal-plates-sources-list');
    const estimate = byId('seasonal-plates-estimate');

    const isPlanet = planned.world_shape === 'planet';
    if (projField) projField.hidden = !isPlanet;
    if (isPlanet && projSelect && Array.isArray(planned.projections) && planned.projections.length) {
      const chosen = planned.projection || projSelect.value || 'equal-earth';
      projSelect.innerHTML = planned.projections
        .map(row => `<option value="${row.id}"${row.id === chosen ? ' selected' : ''}>${t(row.label)}</option>`)
        .join('');
    }
    if (faceField) faceField.hidden = !planned.two_sided_disc;

    if (steady) {
      if (planned.steady_climate && planned.steady_note) {
        steady.textContent = say(planned.i18n?.steady_note, planned.steady_note);
        steady.hidden = false;
      } else {
        steady.textContent = '';
        steady.hidden = true;
      }
    }

    if (summary) {
      summary.textContent = t('{width} × {height} px · 12 monthly PNGs and a looping GIF', {
        width: planned.width,
        height: planned.height,
      });
    }

    if (sourcesList) {
      const modes = planned.source_modes || {};
      const snowText = modes.snow === 'saved'
        ? t('Snow cover: saved seasonal snow reflection grids')
        : modes.snow === 'annual'
          ? t('Snow cover: held at the saved annual snow grid')
          : t('Snow cover: derived from saved monthly temperatures and precipitation');
      const wetText = modes.wetness === 'saved'
        ? t('Ground wetness: saved seasonal soil-water storage')
        : t('Ground wetness: derived from saved monthly rain, snowmelt and evaporation');
      const iceText = t('Sea ice: derived from saved temperatures via the freezing-degree-day cycle');
      const lagDays = Math.round(Number(planned.lag_days || 43));
      const vegText = t('Vegetation greening: lagged about six weeks ({days} days) behind warmth, wetness and snow melt', {
        days: lagDays,
      });
      sourcesList.replaceChildren(...[snowText, wetText, iceText, vegText].map(line => {
        const li = doc().createElement('li');
        li.textContent = line;
        return li;
      }));
    }

    if (estimate) {
      const cost = planned.cost;
      const fits = cost?.fits !== false;
      const text = fits
        ? (jobCosts()?.text?.(cost, 'text') || cost?.text || '')
        : (jobCosts()?.text?.(cost, 'error') || cost?.error || t('This export will not fit in free memory on this machine.'));
      estimate.textContent = text;
      estimate.classList.toggle('is-refused', !fits);
      estimate.hidden = !text;
    }

    if (!activeJob) setBusy(false);
  }

  async function refreshPlan() {
    if (!activeWorldId) return;
    const token = ++planToken;
    const opts = currentOptions();
    const params = new URLSearchParams({
      width: String(opts.width),
      fps: String(opts.fps),
      captions: opts.captions ? 'true' : 'false',
      projection: opts.projection,
      face: opts.face,
    });
    const pair = byId('seasonal-pair');
    if (pair && byId('seasonal-compare')?.open) {
      params.set('preview_month', byId('seasonal-compare-month').value);
      pair.textContent = t('Drawing…');
    }
    const estimate = byId('seasonal-plates-estimate');
    if (estimate && !latestPlan) {
      estimate.textContent = t('Estimating memory and time…');
      estimate.classList.remove('is-refused');
      estimate.hidden = false;
    }
    const { ok, body } = await apiRequest(
      `/api/worlds/${encodeURIComponent(activeWorldId)}/seasonal-plates/plan?${params.toString()}`
    );
    if (token !== planToken) return;
    if (pair && !body.preview) pair.replaceChildren();
    if (!ok) {
      latestPlan = null;
      if (estimate) {
        estimate.textContent = say(body.i18n?.error, body.error) || t('Seasonal plates could not be planned for this world.');
        estimate.classList.add('is-refused');
        estimate.hidden = false;
      }
      if (!activeJob) setBusy(false);
      return;
    }
    renderPlan(body);
  }

  function showDownloads(record) {
    if (!record || !DOWNLOAD_RE.test(record.zip_url || '') || !DOWNLOAD_RE.test(record.gif_url || '')) {
      throw new Error(t('The export returned no verified seasonal plates download.'));
    }
    const zipLink = byId('seasonal-plates-download-zip');
    const gifLink = byId('seasonal-plates-download-gif');
    const infoLink = byId('seasonal-plates-download-info');
    if (zipLink) {
      zipLink.href = record.zip_url;
      if (record.zip_name) zipLink.download = record.zip_name;
      zipLink.hidden = false;
    }
    if (gifLink) {
      gifLink.href = record.gif_url;
      if (record.gif_name) gifLink.download = record.gif_name;
      gifLink.hidden = false;
    }
    if (infoLink && DOWNLOAD_RE.test(record.info_url || '')) {
      infoLink.href = record.info_url;
      infoLink.download = (record.zip_name || 'seasonal_plates.zip').replace(/\.zip$/i, '.json');
      infoLink.hidden = false;
    }
    const box = byId('seasonal-plates-downloads');
    if (box) box.hidden = false;
  }

  async function pollStatus(token, job) {
    clearTimer();
    const { ok, body } = await apiRequest(`/api/generate/status?world_id=${encodeURIComponent(job.exportId)}`);
    if (token !== pollToken || !activeJob || activeJob.exportId !== job.exportId) return;
    if (!ok) {
      activeJob = null;
      setBusy(false);
      setStatus(say(body.i18n?.error, body.error) || t('Export progress is unavailable. Retry from this dialog.'), { isError: true });
      return;
    }
    if (body.status === 'completed') {
      try {
        showDownloads(body.outputs?.seasonal_plates);
        const dialog = byId('seasonal-plates-dialog');
        if (dialog) dialog.dataset.exportState = 'completed';
        setStatus(t('Ready · 12 monthly plates and looping GIF'), { progress: 1, showProgress: false });
      } catch (error) {
        setStatus(error.message, { isError: true });
      }
      activeJob = null;
      setBusy(false);
      return;
    }
    if (body.status === 'failed' || body.status === 'cancelled') {
      const step = say(body.i18n?.current_step, body.current_step);
      const message = say(body.i18n?.error, body.error) || step
        || (body.status === 'cancelled'
          ? t('Seasonal plates export stopped. Previous exports are kept.')
          : t('Seasonal plates export failed.'));
      activeJob = null;
      setBusy(false);
      setStatus(message, { isError: body.status === 'failed' });
      return;
    }
    if (body.status === 'idle') {
      activeJob = null;
      setBusy(false);
      setStatus(t('This export is no longer running. Start a fresh export.'), { isError: true });
      return;
    }
    const step = say(body.i18n?.current_step, body.current_step);
    const label = body.status === 'queued'
      ? t('Queued; starts when other work finishes.')
      : (step || t('Exporting…'));
    setStatus(label, { progress: typeof body.progress === 'number' ? body.progress : 0.05, showProgress: true });
    const stop = byId('seasonal-plates-stop');
    if (stop) stop.disabled = body.cancellable === false;
    pollTimer = globalThis.setTimeout(() => pollStatus(token, job), 350);
  }

  async function startExport(event) {
    event?.preventDefault?.();
    if (!activeWorldId || activeJob) return;
    const dialog = byId('seasonal-plates-dialog');
    if (dialog) dialog.dataset.exportState = 'running';
    clearDownloads();
    setBusy(true);
    setStatus(t('Checking memory and starting export…'), { progress: 0.02, showProgress: true });
    const opts = currentOptions();
    const payload = {
      width: opts.width,
      fps: opts.fps,
      captions: opts.captions,
      projection: opts.projection,
      face: opts.face,
    };
    const { ok, status, body } = await apiRequest(
      `/api/worlds/${encodeURIComponent(activeWorldId)}/seasonal-plates/export`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }
    );
    if (!ok) {
      if (status === 409 && body.cost) {
        const estimate = byId('seasonal-plates-estimate');
        const msg = jobCosts()?.text?.(body.cost, 'error') || say(body.i18n?.error, body.error) || body.error;
        if (estimate) {
          estimate.textContent = msg;
          estimate.classList.add('is-refused');
          estimate.hidden = false;
        }
        setStatus(msg, { isError: true });
      } else {
        setStatus(say(body.i18n?.error, body.error) || t('Seasonal plates export could not start.'), { isError: true });
      }
      setBusy(false);
      return;
    }
    const exportId = body.export_id || body.world_id;
    activeJob = { worldId: activeWorldId, exportId };
    pollStatus(++pollToken, activeJob);
  }

  async function stopExport() {
    if (!activeJob) return;
    const stop = byId('seasonal-plates-stop');
    if (stop) stop.disabled = true;
    const { ok, body } = await apiRequest('/api/generate/cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ world_id: activeJob.exportId }),
    });
    if (!ok) {
      setStatus(say(body.i18n?.error, body.error) || t('The export could not be stopped.'), { isError: true });
      if (stop) stop.disabled = false;
      return;
    }
    setStatus(t('Stop requested; finishing the current plate…'), { showProgress: true });
  }

  function bindOnce() {
    if (bound) return;
    const dialog = byId('seasonal-plates-dialog');
    if (!dialog) return;
    bound = true;
    byId('seasonal-compare')?.addEventListener('toggle', event => {
      if (event.target.open && dialog.open) refreshPlan();
    });
    byId('seasonal-compare-month')?.addEventListener('change', refreshPlan);
    byId('seasonal-plates-close')?.addEventListener('click', () => dialog.close());
    byId('seasonal-plates-form')?.addEventListener('submit', startExport);
    byId('seasonal-plates-stop')?.addEventListener('click', stopExport);
    for (const id of ['seasonal-plates-width', 'seasonal-plates-projection', 'seasonal-plates-face',
      'seasonal-plates-fps', 'seasonal-plates-captions']) {
      byId(id)?.addEventListener('change', () => {
        clearDownloads();
        if (!activeJob) setStatus('');
        refreshPlan();
      });
    }
    dialog.addEventListener('close', () => {
      planToken++;
      const preview = byId('seasonal-compare');
      if (preview) preview.open = false;
      byId('seasonal-pair')?.replaceChildren();
      clearTimer();
      pollToken += 1;
      activeJob = null;
      returnFocus?.focus?.({ preventScroll: true });
      returnFocus = null;
    });
    globalThis.addEventListener('atlas:interface-language-changed', () => {
      if (dialog.open && latestPlan) renderPlan(latestPlan);
    });
  }

  function open({ worldId, projection = null, face = null, trigger = null } = {}) {
    bindOnce();
    const dialog = byId('seasonal-plates-dialog');
    if (!dialog || !worldId) return false;
    activeWorldId = String(worldId);
    returnFocus = trigger || doc()?.activeElement || null;
    latestPlan = null;
    activeJob = null;
    clearTimer();
    pollToken += 1;
    clearDownloads();
    setStatus('');
    dialog.dataset.exportState = 'idle';

    const projSelect = byId('seasonal-plates-projection');
    if (projSelect && projection && [...projSelect.options].some(opt => opt.value === projection)) {
      projSelect.value = projection;
    }
    const faceSelect = byId('seasonal-plates-face');
    if (faceSelect && (face === 'front' || face === 'back')) {
      faceSelect.value = face;
    }
    setBusy(false);
    if (!dialog.open) dialog.showModal();
    refreshPlan();
    return true;
  }

  return { open, refreshPlan };
}));

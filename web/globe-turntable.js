/* Export › Spinning globe: the Planet card's globe turned once round as a
   seamless loop, in MP4, WebM, GIF or WebP.

   The globe draws every frame in the page with the renderer the planet
   picture uses (globe.js turntable); each is sent to the export job as it
   is drawn (POST /api/animations/frame) and encoded there as it arrives
   (world/animation_exports.py), so a few frames are held at a time, never
   the whole turn. Frame i is turned i/N of the way round at one steady
   step, so the frame after the last would be the first: the loop has no
   seam. Stop ends the drawing and the job; nothing is published.

   Markup and requests only: the World map's Export menu (map-exports.js)
   opens it over the map. */
(function attachGlobeTurntable(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasGlobeTurntable = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function globeTurntableModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (_match, name) => String(values[name] ?? ''));
  // A server message in the reader's language when it carries its key.
  const say = (i18n, english) => globalThis.AtlasInterfaceLanguage?.say?.(i18n, english) ?? english;

  /* world/animation_exports.py TURNTABLE_SIZES, TURNTABLE_FPS, TURNTABLE_SECONDS. */
  const SIZES = Object.freeze([
    { value: '720p', label: '720p · 1280 × 720', width: 1280, height: 720 },
    { value: '1080p', label: '1080p · 1920 × 1080', width: 1920, height: 1080 },
    { value: 'square', label: 'Square · 1080 × 1080', width: 1080, height: 1080 },
    { value: '4k', label: '4K · 3840 × 2160', width: 3840, height: 2160 },
  ]);
  const FORMATS = Object.freeze([
    { value: 'mp4', label: 'MP4 video' },
    { value: 'webm', label: 'WebM video' },
    { value: 'gif', label: 'GIF' },
    { value: 'webp', label: 'Animated WebP' },
  ]);
  const RATES = Object.freeze([24, 30]);
  const SECONDS = Object.freeze([4, 20]);
  // Only these keep a clear sky; 4K is written as video only.
  const CLEAR_FORMATS = Object.freeze(['gif', 'webp']);
  const VIDEO_FORMATS = Object.freeze(['mp4', 'webm']);
  const STATUS_POLL_MS = 600;

  /* The turn of frame `index` of `frames`, in radians from the first:
     the same step every frame, eastward positive. Frame `frames` would be
     a whole turn, the first again. */
  function angle(index, frames, direction = 1) {
    return (direction < 0 ? -1 : 1) * 2 * Math.PI * index / frames;
  }

  function frameCount(seconds, fps) {
    return Math.round(seconds * fps);
  }

  /* The choices as the server takes them, mended where one rules out
     another: a clear sky is GIF or WebP; 4K is MP4 or WebM. */
  function normalise(choice) {
    const format = FORMATS.some(row => row.value === choice.format) ? choice.format : 'mp4';
    let size = SIZES.some(row => row.value === choice.size) ? choice.size : '1080p';
    if (size === '4k' && !VIDEO_FORMATS.includes(format)) size = '1080p';
    const background = choice.background === 'transparent' && CLEAR_FORMATS.includes(format)
      ? 'transparent' : 'space';
    const seconds = Math.max(SECONDS[0], Math.min(SECONDS[1], Math.round(Number(choice.seconds) || 8)));
    const fps = RATES.includes(Number(choice.fps)) ? Number(choice.fps) : 30;
    return {
      format, size, background, seconds, fps,
      direction: choice.direction === 'west' ? 'west' : 'east',
      tilt: choice.tilt !== false, clouds: choice.clouds !== false, night: Boolean(choice.night),
      title: String(choice.title || '').trim().slice(0, 120),
    };
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, character => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[character]);
  }

  function blobBase64(blob, win) {
    return new Promise((resolve, reject) => {
      const reader = new win.FileReader();
      reader.onload = () => resolve(String(reader.result).split(',', 2)[1] || '');
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(blob);
    });
  }

  /* `globe()` is the Planet card's PlanetGlobe; `worldId()` the open world;
     `request` is fetch. */
  function createPanel({ doc, win, host, globe, worldId, worldName, request, id = 'globe-turntable' }) {
    let panel = null;
    let running = null;
    let downloadUrl = '';

    const el = selector => panel?.querySelector(selector);
    const wait = ms => new Promise(resolve => win.setTimeout(resolve, ms));

    function options(rows, chosen, label = row => row.label) {
      return rows.map(row => `<option value="${escapeHtml(row.value)}"${row.value === chosen ? ' selected' : ''}>${escapeHtml(t(label(row)))}</option>`).join('');
    }

    function build() {
      if (panel) return panel;
      panel = doc.createElement('aside');
      panel.id = id;
      panel.className = 'continent-panel continent-export';
      panel.hidden = true;
      panel.setAttribute('aria-labelledby', `${id}-title`);
      const rates = RATES.map(rate => ({ value: String(rate), label: '{rate} frames a second', rate }));
      panel.innerHTML = `<header class="continent-panel-head">
          <div class="continent-panel-title">
            <span class="continent-panel-kind">${escapeHtml(t('Export'))}</span>
            <h3 id="${id}-title">${escapeHtml(t('Spinning globe'))}</h3>
          </div>
          <button type="button" class="continent-panel-close" data-panel-close data-turntable-close aria-label="${escapeHtml(t('Close spinning globe'))}">×</button>
        </header>
        <div class="continent-panel-body">
          <p class="continent-export-intro">${escapeHtml(t('The planet turning once round, as the Planet card shows it: a loop that plays without a seam.'))}</p>
          <label class="continent-export-field"><span>${escapeHtml(t('Length in seconds'))}</span>
            <input type="number" data-turntable="seconds" min="${SECONDS[0]}" max="${SECONDS[1]}" step="1" value="8"></label>
          <label class="continent-export-field"><span>${escapeHtml(t('Size'))}</span>
            <select data-turntable="size">${options(SIZES, '1080p')}</select></label>
          <label class="continent-export-field"><span>${escapeHtml(t('Frame rate'))}</span>
            <select data-turntable="fps">${rates.map(row => `<option value="${row.value}"${row.rate === 30 ? ' selected' : ''}>${escapeHtml(t(row.label, { rate: row.rate }))}</option>`).join('')}</select></label>
          <label class="continent-export-field"><span>${escapeHtml(t('Format'))}</span>
            <select data-turntable="format">${options(FORMATS, 'mp4')}</select></label>
          <label class="continent-export-field"><span>${escapeHtml(t('Background'))}</span>
            <select data-turntable="background">
              <option value="space">${escapeHtml(t('Starfield'))}</option>
              <option value="transparent">${escapeHtml(t('Clear (GIF and WebP)'))}</option>
            </select></label>
          <label class="continent-export-field"><span>${escapeHtml(t('Turning'))}</span>
            <select data-turntable="direction">
              <option value="east">${escapeHtml(t('Eastward, as Earth turns'))}</option>
              <option value="west">${escapeHtml(t('Westward'))}</option>
            </select></label>
          <label class="continent-export-check"><input type="checkbox" data-turntable="tilt" checked> ${escapeHtml(t('Tipped by its axial tilt'))}</label>
          <label class="continent-export-check"><input type="checkbox" data-turntable="clouds" checked> ${escapeHtml(t('Clouds'))}</label>
          <label class="continent-export-check"><input type="checkbox" data-turntable="night"> ${escapeHtml(t('Night side, with town lights'))}</label>
          <label class="continent-export-field"><span>${escapeHtml(t('Title strap'))}</span>
            <input type="text" data-turntable="title" maxlength="120" placeholder="${escapeHtml(t('None'))}"></label>
          <p class="continent-export-estimate" data-turntable-note role="status" aria-live="polite"></p>
          <div class="continent-panel-actions">
            <button type="button" class="btn btn-primary btn-sm" data-turntable-start>${escapeHtml(t('Export spinning globe'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-turntable-stop hidden>${escapeHtml(t('Stop'))}</button>
          </div>
          <progress data-turntable-progress max="1" value="0" hidden></progress>
          <p class="continent-export-result" data-turntable-status role="status" aria-live="polite"></p>
          <a class="continent-export-download" data-turntable-download href="#" hidden></a>
        </div>`;
      host.appendChild(panel);
      panel.addEventListener('change', sync);
      panel.addEventListener('click', event => {
        if (event.target.closest('[data-turntable-close]')) close();
        else if (event.target.closest('[data-turntable-start]')) start();
        else if (event.target.closest('[data-turntable-stop]')) stop();
      });
      return panel;
    }

    function field(name) { return el(`[data-turntable="${name}"]`); }

    function choice() {
      return normalise({
        seconds: field('seconds')?.value, size: field('size')?.value, fps: field('fps')?.value,
        format: field('format')?.value, background: field('background')?.value,
        direction: field('direction')?.value, tilt: Boolean(field('tilt')?.checked),
        clouds: Boolean(field('clouds')?.checked), night: Boolean(field('night')?.checked),
        title: field('title')?.value,
      });
    }

    /* Offer only what goes together, and say what the planet cannot show. */
    function sync() {
      if (!panel) return;
      const format = field('format').value;
      const video = VIDEO_FORMATS.includes(format);
      const fourK = field('size').querySelector('option[value="4k"]');
      fourK.disabled = !video;
      if (!video && field('size').value === '4k') field('size').value = '1080p';
      const clear = field('background').querySelector('option[value="transparent"]');
      clear.disabled = video;
      if (video && field('background').value === 'transparent') field('background').value = 'space';
      const planet = globe();
      const realistic = Boolean(planet?.sky?.realistic);
      const clouds = Boolean(planet?.cloudShell?.material?.uniforms?.clouds?.value);
      field('clouds').disabled = !clouds;
      field('night').disabled = !realistic;
      if (!realistic) field('night').checked = false;
      const picked = choice();
      const frames = frameCount(picked.seconds, picked.fps);
      const notes = [t('{frames} frames', { frames })];
      if (!realistic) notes.push(t('Clouds and the night side show in the Satellite look.'));
      else if (!clouds) notes.push(t('This map shows no clouds.'));
      el('[data-turntable-note]').textContent = notes.join(' · ');
    }

    function status(text) {
      const node = el('[data-turntable-status]');
      if (node) node.textContent = text;
    }

    function busy(value) {
      el('[data-turntable-start]').disabled = value;
      el('[data-turntable-stop]').hidden = !value;
      el('[data-turntable-progress]').hidden = !value;
      for (const input of panel.querySelectorAll('[data-turntable]')) input.disabled = value;
      if (!value) sync();
    }

    function progress(fraction) {
      el('[data-turntable-progress]').value = Math.max(0, Math.min(1, fraction));
    }

    async function json(url, init) {
      const response = await request(url, init);
      let body = {};
      try { body = await response.json(); } catch (_error) { body = {}; }
      return { ok: response.ok, status: response.status, body };
    }

    function post(url, body) {
      return json(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    }

    async function jobStatus(job) {
      const { ok, body } = await json(`/api/generate/status?world_id=${encodeURIComponent(job)}`);
      if (!ok) throw new Error(say(body.i18n?.error, body.error) || t('Export progress is unavailable. Retry from this view.'));
      return body;
    }

    function failed(body) {
      const step = body.current_step ? say(body.i18n?.current_step, body.current_step) : '';
      return new Error(say(body.i18n?.error, body.error) || step || t('Export stopped. Previous exports are kept.'));
    }

    async function start() {
      if (running) return null;
      const world = worldId();
      const title = worldName?.() || world;
      const planet = globe();
      if (!world || !planet?.turntable) {
        status(t('Open a saved world with its Planet card before exporting a spinning globe.'));
        return null;
      }
      const picked = choice();
      const size = SIZES.find(row => row.value === picked.size);
      const frames = frameCount(picked.seconds, picked.fps);
      const run = running = { stopped: false, job: null, session: null };
      el('[data-turntable-download]').hidden = true;
      if (downloadUrl) win.URL?.revokeObjectURL?.(downloadUrl);
      downloadUrl = '';
      busy(true);
      progress(0);
      status(t('Preparing the export…'));
      try {
        const launched = await post('/api/animations', { kind: 'turntable', world_id: world, ...picked });
        if (!launched.ok) throw new Error(say(launched.body.i18n?.error, launched.body.error) || t('Animation export could not start.'));
        run.job = launched.body.world_id;
        // A job queued behind other work starts by itself; the frames wait.
        for (;;) {
          const body = await jobStatus(run.job);
          if (body.status === 'running') break;
          if (['failed', 'cancelled', 'idle', 'completed'].includes(body.status)) throw failed(body);
          if (run.stopped) return null;
          status(t('Queued; starts when other work finishes.'));
          await wait(STATUS_POLL_MS);
        }
        const tilt = picked.tilt ? Number(launched.body.axial_tilt_deg) || 0 : 0;
        run.session = await planet.turntable({
          width: size.width, height: size.height, tilt, clouds: picked.clouds, night: picked.night,
          clear: picked.background === 'transparent', title: picked.title,
        });
        if (!run.session) throw new Error(t('This graphics device cannot draw frames this large. Choose a smaller size.'));
        const direction = picked.direction === 'west' ? -1 : 1;
        for (let index = 0; index < frames; index += 1) {
          if (run.stopped) break;
          const blob = await run.session.frame(angle(index, frames, direction));
          if (!blob) throw new Error(t('The globe could not draw this frame.'));
          const sent = await post('/api/animations/frame', {
            id: run.job, index, image: await blobBase64(blob, win),
          });
          if (!sent.ok) {
            // A job stopped or failed says why in its own status.
            if (sent.status === 410) throw failed(await jobStatus(run.job));
            throw new Error(say(sent.body.i18n?.error, sent.body.error) || t('The frame could not be sent.'));
          }
          progress((index + 1) / frames * 0.9);
          status(t('Drawing frame {number} of {total}', { number: index + 1, total: frames }));
        }
        run.session.finish();
        if (run.stopped) return null;
        for (;;) {
          const body = await jobStatus(run.job);
          if (body.status === 'completed') return finished(body.outputs, picked, title);
          if (['failed', 'cancelled', 'idle'].includes(body.status)) throw failed(body);
          progress(0.9 + 0.1 * (Number(body.progress) || 0));
          status(t('Checking the animation…'));
          await wait(STATUS_POLL_MS);
        }
      } catch (error) {
        if (running === run) status(run.stopped ? t('Stopped; nothing was saved.') : error.message);
        return null;
      } finally {
        run.session?.finish();
        if (running === run) {
          running = null;
          busy(false);
        }
      }
    }

    function finished(outputs, picked, world) {
      const url = outputs?.animation || '';
      if (!/^\/api\/animations\/download\?id=animation_[a-f0-9]{32}&file=animation\.(gif|webp|mp4|webm)$/.test(url)) {
        throw new Error(t('The export returned no verified animation download.'));
      }
      const link = el('[data-turntable-download]');
      const name = `${String(world).replace(/[^\p{L}\p{N}._-]+/gu, '-')}-spinning-globe.${picked.format}`;
      // The server names the file (its Content-Disposition outranks this
      // link's download name), so the name goes with the address.
      link.href = `${url}&name=${encodeURIComponent(name)}`;
      link.download = name;
      link.textContent = t('Download {name}', { name });
      link.hidden = false;
      progress(1);
      status(outputs.codec === 'mp4v'
        ? t('Ready · {frames} frames · MPEG-4 video; use GIF for wider player support', { frames: outputs.frames })
        : t('Ready · {frames} frames', { frames: outputs.frames }));
      return outputs;
    }

    async function stop() {
      const run = running;
      if (!run) return;
      run.stopped = true;
      run.session?.finish();
      status(t('Stopping…'));
      if (run.job) {
        try {
          await post('/api/generate/cancel', { world_id: run.job });
        } catch (_error) { /* the job stops itself when the frames stop */ }
      }
    }

    function open() {
      build();
      panel.hidden = false;
      sync();
      el('[data-turntable="seconds"]')?.focus?.();
      return panel;
    }

    /* Closing leaves an export running; the panel shows it on reopening. */
    function close() {
      if (panel) panel.hidden = true;
    }

    return Object.freeze({ open, close, start, stop, element: () => panel, choice });
  }

  return Object.freeze({ angle, frameCount, normalise, createPanel, SIZES, FORMATS, RATES, SECONDS });
}));

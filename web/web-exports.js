/* A web map or a world website made in the background (world/web_exports.py):
   its progress, the time left, a way to stop it, and the file when it is done.
   The dialog that started it may be closed meanwhile; the file still saves. */
(function attachWebExports(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWebExports = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function webExportsModule(root) {
  'use strict';
  const t = (key, values = {}) => root.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const said = body => root.AtlasInterfaceLanguage?.say?.(body?.i18n?.error, body?.error) || body?.error || '';

  /* `nodes`: the dialog's bar, status, start and stop buttons, and the link
     that saves the finished file again. `finished(title)` tells the author
     when the dialog is closed. */
  function createExport({ nodes, finished = () => {}, win = root, poll = 700 }) {
    let run = null;
    const request = async (url, body) => {
      const response = await win.fetch(url, body === undefined ? {} : {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      return { ok: response.ok, body: await response.json().catch(() => ({})) };
    };

    function show(text, { value = null, going = false } = {}) {
      if (nodes.status) nodes.status.textContent = text;
      if (nodes.bar) {
        nodes.bar.hidden = !going;
        nodes.bar.max = 100;
        if (value === null) nodes.bar.removeAttribute('value');
        else nodes.bar.value = value;
      }
      if (nodes.start) nodes.start.disabled = going;
      if (nodes.stop) {
        nodes.stop.hidden = !going;
        nodes.stop.disabled = !going || Boolean(run?.stopping);
      }
    }

    function offer(file) {
      const link = nodes.link;
      if (!link) return;
      link.hidden = !file;
      if (!file) { link.removeAttribute('href'); return; }
      link.href = file.url;
      link.download = file.name;
      link.textContent = t('Download {name}', { name: file.name });
    }

    function progressText(job) {
      const words = win.AtlasJobPresentation;
      const step = words?.stepText?.(job) || job.current_step || t('Exporting…');
      const eta = Number(job.eta);
      if (job.eta === null || job.eta === undefined || !Number.isFinite(eta)) {
        return `${step} · ${t('Measuring how long this will take')}`;
      }
      return `${step} · ${words?.plainTimeLeft?.(job) || ''}`;
    }

    async function follow(mine) {
      let missed = 0;
      while (run === mine) {
        let answer = null;
        try {
          answer = await request(`/api/generate/status?world_id=${encodeURIComponent(mine.id)}`);
        } catch (_) { /* the server is busy or gone: asked again below */ }
        if (run !== mine) return;
        const job = answer?.body || {};
        if (!answer?.ok || job.status === 'idle') {
          missed += 1;
          if (missed > 10) {
            run = null;
            show(t('This export is no longer running. Start a fresh export.'));
            return;
          }
        } else {
          missed = 0;
          if (job.status === 'completed') {
            run = null;
            const file = job.outputs?.web_export;
            offer(file);
            show(t('Ready. The file is saved where your downloads go.'), { value: 100 });
            nodes.link?.click?.();
            finished('completed', file?.name || '');
            return;
          }
          if (job.status === 'failed' || job.status === 'cancelled') {
            run = null;
            const why = job.status === 'cancelled'
              ? t('Export stopped. Map tiles already drawn are kept, so the next one is quicker.')
              : said(job) || t('The export could not be finished.');
            show(why);
            finished(job.status, why);
            return;
          }
          if (!mine.stopping) show(progressText(job), { value: Number(job.progress) || 0, going: true });
        }
        await new Promise(resolve => win.setTimeout(resolve, poll));
      }
    }

    async function start(worldId, body) {
      if (run) return false;
      const mine = run = { id: '', stopping: false };
      offer(null);
      show(t('Starting the export…'), { going: true });
      let answer;
      try {
        answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/web-exports`, body);
      } catch (error) {
        answer = { ok: false, body: { error: error.message } };
      }
      if (!answer.ok) {
        run = null;
        show(said(answer.body) || t('The export could not start.'));
        return false;
      }
      mine.id = answer.body.export_id;
      // Stop, pressed before the export had a name to stop.
      if (mine.stopping) cancel(mine);
      await follow(mine);
      return true;
    }

    async function stop() {
      const mine = run;
      if (!mine || mine.stopping) return;
      mine.stopping = true;
      show(t('Stopping…'), { going: true });
      if (mine.id) await cancel(mine);
    }

    async function cancel(mine) {
      let ok = false;
      try {
        ({ ok } = await request('/api/generate/cancel', { world_id: mine.id }));
      } catch (_) { /* said below */ }
      if (!ok && run === mine) mine.stopping = false;
    }

    nodes.stop?.addEventListener('click', stop);
    return { start, stop, running: () => Boolean(run), forget: () => { if (!run) offer(null); } };
  }

  /* "About 2 to 8 min on this machine.", and why the first time is longer. */
  function timeText(estimate) {
    const time = root.AtlasInterfaceLanguage?.say?.(estimate?.i18n?.time, estimate?.time) || estimate?.time || '';
    if (!time) return '';
    return Number(estimate.undrawn_tiles) > 0
      ? `${time} ${t('Most of it is drawing map tiles for the first time; they are kept, so the next export is quicker.')}` : time;
  }

  return { createExport, timeText };
}));

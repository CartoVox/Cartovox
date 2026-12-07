/* "Your world so far", drawn from this brief.

   The column beside the description showed a stock picture of the chosen
   land shape whatever was written, so the words changed nothing you could
   see until a search. Now, about 600 ms after the reading settles (the
   description read and its words applied, world-brief.js
   onReadingSettled), the land picture is redrawn as a quick map of the
   seed in the seed field with everything the brief now says -- the same
   /api/preview request Advanced's preview and Choose use, on the same small simulation grid, drawn for the picture’s size.
   One request at a time; anything older than the latest brief is dropped,
   and a map that cannot be drawn leaves the last one in place. A brief
   that settles while Create is out of sight (opening a world resets the
   sheet) is drawn when the picture comes into view: drawn at once, it took
   0.3-2 s of the server beside the opening world's map reads. */
(function attachAtlasBriefLivePreview(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasBriefLivePreview = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  //: How long after the reading settles the map is redrawn.
  const DELAY_MS = 600;
  //: The seed drawn when the seed field is empty.
  const DEFAULT_SEED = 60613;
  const IMAGE = 'brief-reading-land-img';
  const NOTE = 'brief-reading-live-note';

  function create(context = {}) {
    const doc = context.document;
    const request = context.fetch || null;
    const later = context.setTimeout || setTimeout;
    const cancel = context.clearTimeout || clearTimeout;
    let initialized = false;
    let timer = null;
    let wanted = null;
    let shown = null;
    let busy = false;
    let watcher = null;

    const node = id => doc?.getElementById?.(id) || null;

    /* True when the picture is on the page but not on screen (another
       workspace is open): it is drawn once it shows. Without
       IntersectionObserver it is drawn at once. */
    function waitForScreen() {
      const image = node(IMAGE);
      const Observer = context.IntersectionObserver ?? globalThis.IntersectionObserver;
      if (!image || typeof Observer !== 'function'
          || typeof image.getClientRects !== 'function' || image.getClientRects().length) return false;
      if (!watcher) {
        watcher = new Observer(entries => {
          if (!entries.some(entry => entry.isIntersecting)) return;
          watcher.disconnect();
          watcher = null;
          pump();
        });
        watcher.observe(image);
      }
      return true;
    }

    function body() {
      const raw = Number(context.seed?.());
      const seed = Number.isInteger(raw) && raw >= 0 ? raw : DEFAULT_SEED;
      return {
        ...(context.inputs?.() || {}),
        seed,
        preset: context.preset?.() || 'balanced',
        width: 240,
        height: 120,
      };
    }

    function note(text, state = '') {
      let line = node(NOTE);
      const image = node(IMAGE);
      const holder = image?.closest?.('.brief-reading-pictures');
      if (!line && holder && doc.createElement) {
        line = doc.createElement('p');
        line.id = NOTE;
        line.className = 'side-note brief-reading-live-note';
        line.setAttribute?.('role', 'status');
        // Said again in the new language when the reader switches
        // (web/interface-language.js resay).
        line.setAttribute?.('data-i18n-live', '');
        holder.insertAdjacentElement?.('afterend', line);
      }
      if (!line) return;
      line.textContent = text;
      if (line.dataset) line.dataset.state = state;
    }

    async function pump() {
      if (busy) return;
      busy = true;
      try {
        while (initialized && wanted && wanted.key !== shown) {
          const next = wanted;
          note(t('Drawing a map of your brief'), 'loading');
          let data = null;
          try {
            const imageWidth = node(IMAGE)?.clientWidth || 0;
            const pictureWidth = Math.round(imageWidth * (globalThis.devicePixelRatio || 1));
            const response = await request('/api/preview', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              // Keep the ordinary 480px picture for smaller panels; only
              // ask for a wider render when the existing one would upscale.
              body: pictureWidth > 480
                ? JSON.stringify({ ...next.payload, picture_width: pictureWidth }) : next.key,
            });
            data = await response.json();
            if (!response.ok || typeof data?.thumbnail !== 'string'
                || !data.thumbnail.startsWith('data:image/')) data = null;
          } catch (_error) {
            data = null;
          }
          if (wanted !== next) continue;
          if (!data) {
            note(t('Could not draw this map'), 'failed');
            wanted = null;
            break;
          }
          const image = node(IMAGE);
          if (image) {
            image.setAttribute('src', data.thumbnail);
            if (image.dataset) image.dataset.live = '1';
            image.alt = t('Seed {seed}, drawn with your brief', { seed: next.seed });
            image.closest?.('.brief-reading-picture')?.classList?.remove('is-empty');
          }
          doc.getElementById?.('brief-reading')?.setAttribute?.('data-live-preview', '1');
          note(t('Seed {seed}, drawn from your brief as it stands.', { seed: next.seed }), 'ready');
          shown = next.key;
        }
      } finally {
        busy = false;
      }
    }

    /* Called each time the reading settles; the map follows after a pause. */
    function schedule() {
      if (!initialized || !request) return;
      if (timer) cancel(timer);
      timer = later(() => {
        timer = null;
        const payload = body();
        wanted = { key: JSON.stringify(payload), seed: payload.seed, payload };
        if (!waitForScreen()) pump();
      }, DELAY_MS);
    }

    function init() {
      initialized = Boolean(doc);
      return controller;
    }

    function dispose() {
      if (timer) cancel(timer);
      timer = null;
      wanted = null;
      watcher?.disconnect();
      watcher = null;
      initialized = false;
    }

    const controller = Object.freeze({ init, dispose, schedule, DELAY_MS });
    return controller;
  }

  return { create, DELAY_MS, DEFAULT_SEED };
}));

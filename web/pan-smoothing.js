/* Settings › Performance › Smoothing while the map moves (FK-10).

   A continent or region map is drawn from tiles. At rest they are resampled
   at the canvas's best ('high'); while the map pans or zooms they used to be
   drawn with the cheaper bilinear filter ('low'), so the picture softened
   and then snapped sharp when it stopped. Most computers can afford 'high'
   while moving; a software canvas cannot (mip levels for every tile, every
   frame). This decides which, per computer:

   * Always smooth: 'high' while moving, whatever it costs.
   * Fast: 'low' while moving, as before.
   * Auto (the default): 'low' at once where the drawing is known to be slow
     (a software renderer such as SwiftShader, llvmpipe or Windows' basic
     render driver, Safe graphics, or the Quiet map pace). Elsewhere it is
     measured: the first moving frames are drawn at 'high' and timed; if they
     keep pace the map stays smooth, and if they do not, the next frames are
     drawn at 'low' and timed too, and 'low' is kept only when it is really
     quicker. The answer is remembered for this renderer and screen, so it is
     measured once, and Settings says what it found.

   Drawing quality never changes a world or anything saved with it. */
(function attachPanSmoothing(root) {
  'use strict';
  const FIELD = 'panSmoothing';
  const CHOICES = Object.freeze(['auto', 'smooth', 'fast']);
  const STORE = 'cartovox.panSmoothing';
  // Moving frames timed at each quality before Auto decides.
  const TRIAL_FRAMES = 24;
  // A moving frame that takes no longer than this keeps up (45 frames a second).
  const BUDGET_MS = 22;
  // 'low' is kept only when it is at least this much quicker than 'high'.
  const QUICKER = 0.85;
  // Two drawn frames further apart than this are not one continuous move.
  const GAP_MS = 120;
  const SOFTWARE = /SwiftShader|llvmpipe|lavapipe|softpipe|software|Basic Render Driver|\bWARP\b|Mesa OffScreen/i;
  // Windows' Direct3D 9 path draws a canvas without the GPU's texture
  // filtering help; it is treated as a software canvas.
  const WEAK = /Direct3D9|D3D9\b/i;

  const t = (key, values = {}) => root.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function settings() { return root.atlasAppSettings || null; }

  /* The author's choice: auto, smooth or fast. */
  function choice() {
    const value = settings()?.get?.()?.workspace?.[FIELD];
    return CHOICES.includes(value) ? value : 'auto';
  }

  let rendererName = null;
  function renderer() {
    if (rendererName !== null) return rendererName;
    rendererName = '';
    try {
      const canvas = root.document?.createElement?.('canvas');
      const gl = canvas?.getContext?.('webgl2') || canvas?.getContext?.('webgl');
      if (gl) {
        const debug = gl.getExtension('WEBGL_debug_renderer_info');
        rendererName = String(gl.getParameter(debug ? debug.UNMASKED_RENDERER_WEBGL : gl.RENDERER) || '');
        gl.getExtension('WEBGL_lose_context')?.loseContext?.();
      } else {
        rendererName = 'none';
      }
    } catch (_error) {
      rendererName = 'none';
    }
    return rendererName;
  }

  // The map pace (Settings › Performance, world/performance.py) and Safe
  // graphics, read once and followed as they change.
  let pace = null;
  let safe = false;
  let asked = false;
  function ask() {
    if (asked) return;
    asked = true;
    try {
      root.fetch?.('/api/performance', { cache: 'no-store' })
        .then(response => (response.ok ? response.json() : null))
        .then(value => { if (value?.map_pace) { pace = value.map_pace; changed(); } })
        .catch(() => {});
    } catch (_error) { /* no server: the pace stays unknown */ }
    try {
      Promise.resolve(root.pywebview?.api?.graphics_settings?.())
        .then(answer => { if (answer?.safe) { safe = true; changed(); } })
        .catch(() => {});
    } catch (_error) { /* not the desktop app */ }
  }

  /* Why Auto draws fast without measuring, or null when it measures. */
  function fixedReason() {
    if (safe) return 'safe';
    if (pace === 'quiet') return 'quiet';
    const name = renderer();
    if (name === 'none') return 'software';
    if (SOFTWARE.test(name) || WEAK.test(name)) return 'software';
    return null;
  }

  /* What was measured is kept for this renderer and screen. */
  function machineKey() {
    return `${renderer()}|${Math.round((root.devicePixelRatio || 1) * 100)}`;
  }
  // Read once a page (it is asked for on every moving frame).
  let held;
  function remembered() {
    if (held !== undefined) return held;
    try {
      const saved = JSON.parse(root.localStorage?.getItem(STORE) || 'null');
      held = saved && saved.key === machineKey() && (saved.quality === 'high' || saved.quality === 'low') ? saved : null;
    } catch (_error) {
      held = null;
    }
    return held;
  }
  function remember(value) {
    held = { key: machineKey(), ...value };
    try { root.localStorage?.setItem(STORE, JSON.stringify(held)); } catch (_error) { /* private mode */ }
  }

  // The trial: frames timed at 'high', then (if they were slow) at 'low'.
  let trial = { high: [], low: [] };
  let last = null;

  function median(values) {
    if (!values.length) return null;
    const sorted = [...values].sort((a, b) => a - b);
    return sorted[Math.floor(sorted.length / 2)];
  }

  /* The pure rule: given the frame times measured at each quality, the
     quality to keep, or null while more frames are needed. */
  function decide(high, low, { frames = TRIAL_FRAMES, budget = BUDGET_MS, quicker = QUICKER } = {}) {
    if (high.length < frames) return null;
    const atHigh = median(high);
    if (atHigh <= budget) return { quality: 'high', high_ms: atHigh, low_ms: null };
    if (low.length < frames) return null;
    const atLow = median(low);
    return { quality: atLow < atHigh * quicker ? 'low' : 'high', high_ms: atHigh, low_ms: atLow };
  }

  /* What Auto, or the author's choice, draws with while the map moves:
     {quality, source, reason?, high_ms?, low_ms?}. */
  function state() {
    const chosen = choice();
    if (chosen === 'smooth') return { quality: 'high', source: 'smooth' };
    if (chosen === 'fast') return { quality: 'low', source: 'fast' };
    ask();
    const reason = fixedReason();
    if (reason) return { quality: 'low', source: 'auto', reason };
    const saved = remembered();
    if (saved) return { quality: saved.quality, source: 'auto', reason: 'measured', high_ms: saved.high_ms, low_ms: saved.low_ms };
    const measuring = trial.high.length < TRIAL_FRAMES ? 'high' : 'low';
    return { quality: measuring, source: 'auto', reason: 'measuring' };
  }

  /* The quality to draw a moving frame with. */
  function movingQuality() { return state().quality; }

  /* A moving frame has been drawn at `quality`, its drawing taking `cost`
     ms and starting at `at` (performance.now()). The time a frame takes is
     the longer of its own drawing and the time since the frame before it,
     while the two belong to one move. */
  function record({ quality, cost, at }) {
    const now = Number(at);
    const previous = last;
    last = { quality, at: now };
    const current = state();
    if (current.source !== 'auto' || current.reason !== 'measuring' || quality !== current.quality) return;
    if (!Number.isFinite(now) || !Number.isFinite(cost)) return;
    // The first frame of a move has no frame before it; its drawing alone counts.
    const gap = previous && previous.quality === quality && now - previous.at <= GAP_MS ? now - previous.at : 0;
    trial[quality].push(Math.max(Number(cost) || 0, gap));
    const verdict = decide(trial.high, trial.low);
    if (verdict) {
      remember({ ...verdict, measured_at: Date.now() });
      trial = { high: [], low: [] };
      changed();
    }
  }

  /* Measure again (a new screen, or the author asked). */
  function forget() {
    held = null;
    try { root.localStorage?.removeItem(STORE); } catch (_error) { /* private mode */ }
    trial = { high: [], low: [] };
    last = null;
    changed();
  }

  /* -- Settings › Performance: what Auto found ---------------------------- */
  function describe(value = state()) {
    if (value.source === 'smooth') return t('The map stays smooth while it moves, whatever this computer can afford.');
    if (value.source === 'fast') return t('The map is drawn faster while it moves and sharpens when it stops.');
    if (value.reason === 'safe') return t('Auto draws faster while the map moves: Safe graphics is on.');
    if (value.reason === 'quiet') return t('Auto draws faster while the map moves: the map pace is Quiet.');
    if (value.reason === 'software') return t('Auto draws faster while the map moves: this computer draws without a graphics processor.');
    if (value.reason === 'measuring') return t('Auto is measuring: pan a continent or region map and it decides from the first moves.');
    return value.quality === 'high'
      ? t('Auto keeps the map smooth while it moves: about {ms} ms a frame on this computer.', { ms: Math.round(value.high_ms) })
      : t('Auto draws faster while the map moves: smooth frames took about {ms} ms here.', { ms: Math.round(value.high_ms) });
  }

  function syncNote() {
    const note = root.document?.getElementById?.('settings-pan-smoothing-status');
    if (!note) return;
    const value = state();
    note.textContent = describe(value);
    note.dataset.quality = value.quality;
    note.dataset.reason = value.reason || value.source;
    const again = root.document.getElementById('btn-settings-pan-smoothing-measure');
    if (again) again.hidden = value.source !== 'auto' || value.reason !== 'measured';
  }

  function changed() { syncNote(); }

  root.addEventListener?.('atlas:settings-mounted', syncNote);
  root.addEventListener?.('atlas:preferences-changed', syncNote);
  root.addEventListener?.('cartovox:performance-changed', event => {
    if (event.detail?.map_pace) { pace = event.detail.map_pace; syncNote(); }
  });
  root.addEventListener?.('cartovox:graphics-changed', event => {
    if (event.detail && 'safe' in event.detail) { safe = Boolean(event.detail.safe); syncNote(); }
  });
  root.document?.addEventListener?.('change', event => {
    const target = event.target;
    if (target?.id === 'settings-map-pace-select') { pace = target.value; syncNote(); }
    if (target?.name === 'pan-smoothing') root.setTimeout?.(syncNote, 0);
  });
  root.document?.addEventListener?.('click', event => {
    if (event.target?.closest?.('#btn-settings-pan-smoothing-measure')) forget();
  });

  const api = { CHOICES, TRIAL_FRAMES, BUDGET_MS, choice, state, movingQuality, record, forget, decide, describe,
                renderer, fixedReason, _reset() { held = undefined; rendererName = null; pace = null; safe = false; asked = false; trial = { high: [], low: [] }; last = null; } };
  root.AtlasPanSmoothing = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
}(typeof window !== 'undefined' ? window : globalThis));

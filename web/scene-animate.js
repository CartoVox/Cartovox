/* An animated battle map: the scene's picture as an eight-second loop.
 *
 * The scene is drawn once, by the server, as it is for every tabletop
 * export; this file only moves what moves on a table lit by fire. Each lamp
 * of the scene's lighting, and each brazier, campfire and fireplace standing
 * on it, flickers; water on the floor shimmers; a mist may drift across.
 * Every motion is a sum of whole turns over the loop, so the last frame
 * runs into the first without a seam, and each lamp's flicker is seeded by
 * its place, so the same scene films the same loop. A MediaRecorder films
 * the canvas, in WebM where the window can (Foundry takes a WebM as a scene
 * background) and MP4 where it can only do that (macOS web views). */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSceneAnimate = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const LOOP_SECONDS = 8;
  const FPS = 30;
  const RECORD_TYPES = Object.freeze(['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm', 'video/mp4']);

  /* A number from a lamp's place, the same every time. */
  function hash(...parts) {
    let h = 2166136261;
    for (const char of parts.join(':')) { h ^= char.charCodeAt(0); h = Math.imul(h, 16777619); }
    return (h >>> 0) / 4294967296;
  }

  /* How bright a flame is at `t` seconds: about 1, dipping and flaring on
     three whole-turn harmonics of the loop, so t and t + 8 are the same. */
  function flicker(t, seed) {
    const turn = 2 * Math.PI * t / LOOP_SECONDS;
    let value = 0;
    [[5, .06], [11, .045], [23, .03]].forEach(([k, amplitude], index) => {
      value += amplitude * Math.sin(k * turn + 2 * Math.PI * hash(seed, index));
    });
    return 1 + value;
  }

  /* What the server's tabletop plan says moves (world/vtt_export.py
     scene_plan "animate"), checked: flames in percent of the sheet with a
     radius in percent of its width, and water outlines in percent. */
  function validate(raw) {
    const number = (value, lo, hi) => Number.isFinite(value) && value >= lo && value <= hi;
    const flames = (raw?.flames || []).filter(row => number(row?.x, -10, 110) && number(row?.y, -10, 110)
      && number(row?.radius, 0, 100) && /^#[0-9a-fA-F]{6}$/.test(row?.color || '')).slice(0, 200);
    const water = (raw?.water || []).filter(ring => Array.isArray(ring) && ring.length >= 3
      && ring.every(point => Array.isArray(point) && number(point[0], -10, 110) && number(point[1], -10, 110))).slice(0, 200);
    return {flames, water};
  }

  function rgb(hex) {
    const value = parseInt(hex.slice(1), 16);
    return [(value >> 16) & 255, (value >> 8) & 255, value & 255];
  }

  /* One frame at `t` seconds over the scene's picture `base`. */
  function drawFrame(ctx, base, plan, t, options = {}) {
    const {width, height} = ctx.canvas;
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = 1;
    ctx.drawImage(base, 0, 0, width, height);
    // Water: bright bands drifting across it, clipped to its outline.
    const turn = 2 * Math.PI * t / LOOP_SECONDS;
    for (const ring of plan.water) {
      ctx.save();
      ctx.beginPath();
      ring.forEach(([x, y], index) => ctx[index ? 'lineTo' : 'moveTo'](x / 100 * width, y / 100 * height));
      ctx.closePath();
      ctx.clip();
      ctx.globalCompositeOperation = 'screen';
      const step = width / 40;
      for (let band = -2; band < 44; band++) {
        const shift = (t / LOOP_SECONDS) * step * 2;
        const x = band * step + shift + Math.sin(turn * 2 + band) * step * .15;
        ctx.globalAlpha = .07 + .05 * Math.sin(turn * 3 + band * 1.7);
        ctx.fillStyle = '#d8f0ff';
        ctx.fillRect(x, 0, step * .35, height);
      }
      ctx.restore();
    }
    // Flames: warm light that breathes with each fire's own flicker.
    ctx.globalCompositeOperation = 'lighter';
    for (const flame of plan.flames) {
      const x = flame.x / 100 * width, y = flame.y / 100 * height;
      const radius = Math.max(4, flame.radius / 100 * width) * (0.92 + .08 * flicker(t, `${flame.x}:${flame.y}:r`));
      const [r, g, b] = rgb(flame.color);
      const glow = ctx.createRadialGradient(x, y, 0, x, y, radius);
      const strength = Math.max(0, Math.min(1, (flame.intensity ?? 1))) * .32 * flicker(t, `${flame.x}:${flame.y}`);
      glow.addColorStop(0, `rgba(${r},${g},${b},${strength.toFixed(3)})`);
      glow.addColorStop(1, `rgba(${r},${g},${b},0)`);
      ctx.globalAlpha = 1;
      ctx.fillStyle = glow;
      ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2);
    }
    // Mist: soft banks drifting one sheet-width each loop, wrapping round.
    if (options.mist) {
      ctx.globalCompositeOperation = 'source-over';
      for (let index = 0; index < 7; index++) {
        const lane = hash('mist', index);
        const x = ((lane + t / LOOP_SECONDS) % 1) * (width * 1.4) - width * .2;
        const y = (.1 + .8 * hash('mist-y', index)) * height;
        const radius = (.18 + .12 * hash('mist-r', index)) * width;
        const bank = ctx.createRadialGradient(x, y, 0, x, y, radius);
        bank.addColorStop(0, 'rgba(235,238,240,0.22)');
        bank.addColorStop(1, 'rgba(235,238,240,0)');
        ctx.fillStyle = bank;
        ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2);
      }
    }
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = 1;
  }

  function recordingType(Recorder) {
    if (!Recorder || typeof Recorder.isTypeSupported !== 'function') return null;
    return RECORD_TYPES.find(type => Recorder.isTypeSupported(type)) || null;
  }

  /* Films one loop of `base` (a loaded image) and answers {blob, type}.
     Rejects when this window cannot film a canvas. */
  function record({doc, win, base, plan, options = {}, width = 1600}) {
    const Recorder = win?.MediaRecorder;
    const type = recordingType(Recorder);
    const canvas = doc.createElement('canvas');
    if (!type || typeof canvas.captureStream !== 'function') {
      return Promise.reject(new Error(uiText('This window cannot film the loop.')));
    }
    canvas.width = Math.min(width, base.naturalWidth || base.width);
    canvas.height = Math.round(canvas.width * (base.naturalHeight || base.height) / (base.naturalWidth || base.width));
    const ctx = canvas.getContext('2d');
    drawFrame(ctx, base, plan, 0, options);
    return new Promise((resolve, reject) => {
      let recorder;
      try {
        recorder = new Recorder(canvas.captureStream(FPS), {mimeType: type, videoBitsPerSecond: 4000000});
      } catch (error) { reject(new Error(uiText('This window cannot film the loop.'))); return; }
      const chunks = [];
      let frame = null;
      recorder.ondataavailable = event => { if (event.data?.size) chunks.push(event.data); };
      recorder.onerror = () => { if (frame !== null) win.cancelAnimationFrame(frame); reject(new Error(uiText('This window cannot film the loop.'))); };
      recorder.onstop = () => {
        if (!chunks.length) { reject(new Error(uiText('This window cannot film the loop.'))); return; }
        resolve({blob: new Blob(chunks, {type: type.split(';')[0]}), type: type.split(';')[0]});
      };
      const started = win.performance.now();
      const paint = now => {
        const t = (now - started) / 1000;
        if (t >= LOOP_SECONDS) { recorder.stop(); return; }
        drawFrame(ctx, base, plan, t, options);
        frame = win.requestAnimationFrame(paint);
      };
      recorder.start(1000);
      frame = win.requestAnimationFrame(paint);
    });
  }

  return {LOOP_SECONDS, FPS, flicker, validate, drawFrame, record, recordingType};
}));

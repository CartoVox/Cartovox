/* Hearing a name: a tongue's pronunciation said aloud, made on this device.

   The server reads the name as its tongue says it (world/tongue_voice.py,
   GET tongues/voice): the IPA, the stressed syllable, and every sound as a
   plan with its length, formants and pitch. This file turns the plan into
   speech with a small formant synthesiser in the manner of Klatt's: a
   glottal pulse at the plan's pitch, shaped by three moving resonances for
   the vowel and two fixed ones above them; noise through a band for s, sh,
   f and the bursts of stops; breath noise for h and the puff after p, t
   and k. Nothing is recorded, downloaded or sent anywhere, and the same
   name in the same tongue always sounds the same.

   Any button with data-tongue-voice="<the words>" says them when clicked
   (data-tongue-voice-tongue names the tongue, by key or label,
   data-tongue-voice-realm a realm whose tongue to use, and
   data-tongue-voice-ipa a pronunciation already written). The app's "All
   sounds" setting silences it, as it does the tabletop's ambience. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.CartoVoxTongueVoice = api;
  if (root && root.document && typeof root.document.addEventListener === 'function') api.install(root);
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const SAMPLE_RATE = 22050;
  const FRAME_MS = 5;
  // The two resonances above the vowel's three, and their widths (Hz).
  const HIGH = Object.freeze([[3300, 250], [3850, 300]]);
  const VOWEL_WIDTHS = Object.freeze([60, 90, 150]);
  const NASAL_WIDTHS = Object.freeze([100, 300, 400]);
  // How loud the noise sources are beside the voice (set by ear and by
  // measuring an "s" against an "a"; tests/test_tongue_voice.py holds it).
  const FRIC_LEVEL = 0.03;
  const ASP_LEVEL = 0.12;
  const CACHE_SIZE = 60;
  const clamp = (value, lo, hi) => Math.min(hi, Math.max(lo, value));
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{([A-Za-z][A-Za-z0-9_]*)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* A seeded generator, so a name's breath and jitter are the same each time. */
  function seeded(seed) {
    let value = seed >>> 0;
    return () => {
      value = (value + 0x6D2B79F5) >>> 0;
      let mixed = Math.imul(value ^ (value >>> 15), 1 | value);
      mixed ^= mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed);
      return ((mixed ^ (mixed >>> 14)) >>> 0) / 4294967296;
    };
  }
  function hash(text) {
    let value = 2166136261;
    for (const ch of String(text || '')) value = Math.imul(value ^ ch.codePointAt(0), 16777619) >>> 0;
    return value;
  }

  /* The plan as a track of parameters every FRAME_MS: voicing, breath and
     noise loudness, pitch, the three formants and their widths, and the
     noise band. Formants glide between sounds, as a mouth moves. */
  function frames(plan) {
    const segments = Array.isArray(plan?.segments) ? plan.segments : [];
    const out = [];
    const nextFormants = index => {
      for (let i = index + 1; i < segments.length; i += 1) {
        if (segments[i].kind === 'vowel') return segments[i].f;
        if (segments[i].kind === 'pause') break;
      }
      return segments[index].f;
    };
    let last = [500, 1500, 2500];
    segments.forEach((segment, index) => {
      const count = Math.max(1, Math.round((Number(segment.ms) || 0) / FRAME_MS));
      const gain = Number(segment.gain) || .75;
      const voice = (Number(segment.voice) || 0) * gain;
      const f0 = Number(segment.f0) || 120;
      const breath = Number(segment.breath) || 0;
      const own = Array.isArray(segment.f) ? segment.f.map(Number) : last;
      for (let k = 0; k < count; k += 1) {
        const ms = k * FRAME_MS;
        const u = count > 1 ? k / (count - 1) : 0;
        const frame = {av: voice, ah: 0, af: 0, f0, F: own.slice(), B: VOWEL_WIDTHS.slice(), ff: 3000, fb: 2000};
        switch (segment.kind) {
          case 'vowel':
            if (Array.isArray(segment.to)) {
              // A gliding vowel holds its start a little, then moves.
              const move = clamp((u - .25) / .6, 0, 1);
              frame.F = own.map((value, i) => value + (Number(segment.to[i]) - value) * move);
            }
            frame.ah = breath * voice;
            break;
          case 'pause':
            frame.av = 0;
            frame.F = last.slice();
            break;
          case 'fric':
            frame.af = (Number(segment.fric) || 0) * gain;
            frame.ff = segment.ff; frame.fb = segment.fb;
            break;
          case 'aspirate':
            frame.ah = (Number(segment.asp) || 0) * gain;
            frame.F = nextFormants(index).slice();
            break;
          case 'stop':
          case 'affricate': {
            const closure = Number(segment.closure) || 40;
            frame.ff = segment.ff; frame.fb = segment.fb;
            if (ms < closure) {
              // Lips or tongue shut: silence, or the low hum of a voiced stop.
              frame.F = [200, own[1], own[2]];
            } else if (segment.kind === 'affricate') {
              frame.af = (Number(segment.fric) || 0) * gain;
            } else if (ms < closure + 12) {
              frame.af = (Number(segment.burst) || 0) * gain;
              frame.av = voice ? voice * 2.5 : 0;
            } else {
              // The puff of breath before the next vowel's voice starts.
              frame.av = voice ? voice * 3 : 0;
              frame.ah = voice ? 0 : .55 * gain;
              frame.F = nextFormants(index).slice();
            }
            break;
          }
          case 'nasal':
            frame.B = NASAL_WIDTHS.slice();
            break;
          case 'liquid':
            if (segment.trill) frame.av = voice * (.55 + .45 * Math.cos(2 * Math.PI * ms / 40));
            break;
          default:
            break;
        }
        out.push(frame);
      }
      if (segment.kind !== 'pause') last = own;
    });
    smooth(out, frame => frame.F, 7);
    smooth(out, frame => frame.B, 3);
    smoothScalar(out, 'av', 3);
    smoothScalar(out, 'ah', 3);
    smoothScalar(out, 'af', 2);
    smoothScalar(out, 'f0', 15);
    return out;
  }

  function smooth(track, pick, width) {
    if (track.length < 2) return;
    const values = track.map(frame => pick(frame).slice());
    const half = Math.floor(width / 2);
    for (let i = 0; i < track.length; i += 1) {
      const target = pick(track[i]);
      for (let j = 0; j < target.length; j += 1) {
        let sum = 0, n = 0;
        for (let k = Math.max(0, i - half); k <= Math.min(track.length - 1, i + half); k += 1) { sum += values[k][j]; n += 1; }
        target[j] = sum / n;
      }
    }
  }
  function smoothScalar(track, key, width) {
    const values = track.map(frame => frame[key]);
    const half = Math.floor(width / 2);
    for (let i = 0; i < track.length; i += 1) {
      let sum = 0, n = 0;
      for (let k = Math.max(0, i - half); k <= Math.min(track.length - 1, i + half); k += 1) { sum += values[k]; n += 1; }
      track[i][key] = sum / n;
    }
  }

  /* A two-pole resonance (Klatt's resonator), unity gain at 0 Hz. */
  function resonator(rate) {
    let a = 1, b = 0, c = 0, y1 = 0, y2 = 0;
    return {
      set(frequency, width) {
        const r = Math.exp(-Math.PI * width / rate);
        c = -r * r;
        b = 2 * r * Math.cos(2 * Math.PI * Math.min(frequency, rate * .45) / rate);
        a = 1 - b - c;
      },
      step(x) { const y = a * x + b * y1 + c * y2; y2 = y1; y1 = y; return y; },
    };
  }
  /* A band of noise with its peak at unity (the cookbook band-pass). */
  function band(rate) {
    let b0 = 0, b2 = 0, a1 = 0, a2 = 0, x1 = 0, x2 = 0, y1 = 0, y2 = 0;
    return {
      set(frequency, width) {
        const w = 2 * Math.PI * Math.min(frequency, rate * .45) / rate;
        const alpha = Math.sin(w) / (2 * Math.max(.3, frequency / Math.max(1, width)));
        const a0 = 1 + alpha;
        b0 = alpha / a0; b2 = -alpha / a0; a1 = -2 * Math.cos(w) / a0; a2 = (1 - alpha) / a0;
      },
      step(x) { const y = b0 * x + b2 * x2 - a1 * y1 - a2 * y2; x2 = x1; x1 = x; y2 = y1; y1 = y; return y; },
    };
  }

  /* The plan said: mono samples at ``sampleRate``, peaking a little under
     full scale, faded in and out so it never clicks. */
  function render(plan, {sampleRate = SAMPLE_RATE} = {}) {
    const track = frames(plan);
    const perFrame = Math.round(sampleRate * FRAME_MS / 1000);
    const total = track.length * perFrame;
    const out = new Float32Array(total);
    if (!total) return out;
    const random = seeded(hash(`${plan?.tongue || ''}\u001f${plan?.text || ''}`));
    const cascade = [0, 1, 2].map(() => resonator(sampleRate));
    const high = HIGH.map(([frequency, width]) => {
      const node = resonator(sampleRate);
      node.set(frequency, width);
      return node;
    });
    const noiseBand = band(sampleRate);
    let phase = 0, period = 1, tilt = 0, dcX = 0, dcY = 0;
    for (let f = 0; f < track.length; f += 1) {
      const frame = track[f];
      const next = track[Math.min(f + 1, track.length - 1)];
      frame.F.forEach((value, i) => cascade[i].set(value, frame.B[i]));
      noiseBand.set(frame.ff, frame.fb);
      for (let s = 0; s < perFrame; s += 1) {
        const u = s / perFrame;
        const av = frame.av + (next.av - frame.av) * u;
        const ah = frame.ah + (next.ah - frame.ah) * u;
        const af = frame.af + (next.af - frame.af) * u;
        const f0 = frame.f0 + (next.f0 - frame.f0) * u;
        // The glottal pulse: the derivative of a rounded opening that
        // snaps shut, so each closing excites the resonances.
        phase += f0 * period / sampleRate;
        if (phase >= 1) {
          phase -= 1;
          period = 1 + (random() - .5) * .02;
        }
        const x = phase / .6;
        const pulse = x < 1 ? 2 * x - 3 * x * x : 0;
        tilt += .5 * (pulse - tilt);
        const noise = random() * 2 - 1;
        let voiced = tilt * av + noise * ah * ASP_LEVEL * (x < 1 ? 1 : .5);
        for (const node of cascade) voiced = node.step(voiced);
        for (const node of high) voiced = node.step(voiced);
        const hiss = noiseBand.step(noise) * af * FRIC_LEVEL;
        const sample = voiced * .012 + hiss;
        // A gentle high-pass keeps the hum of a closure from thumping.
        dcY = sample - dcX + .995 * dcY;
        dcX = sample;
        out[f * perFrame + s] = dcY;
      }
    }
    let peak = 0;
    for (let i = 0; i < total; i += 1) peak = Math.max(peak, Math.abs(out[i]));
    const scale = peak > 0 ? .85 / peak : 0;
    const fade = Math.min(Math.round(sampleRate * .006), Math.floor(total / 2));
    for (let i = 0; i < total; i += 1) {
      let envelope = 1;
      if (i < fade) envelope = i / fade;
      else if (i >= total - fade) envelope = (total - 1 - i) / fade;
      out[i] *= scale * envelope;
    }
    return out;
  }

  /* Whether the app's "All sounds" setting lets anything play. */
  function soundsAllowed(win = globalThis) {
    try {
      const settings = win.AtlasAppSettings;
      const prefs = settings?.read?.(win.localStorage);
      return prefs?.workspace?.sounds !== false;
    } catch (_error) {
      return true;
    }
  }

  const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const ICON = '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" focusable="false"><path d="M2 6h3l4-3v10l-4-3H2z" fill="currentColor"/><path d="M11 5.5a3.5 3.5 0 0 1 0 5M12.8 3.6a6 6 0 0 1 0 8.8" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>';

  /* A speaker button that says ``text`` in ``tongue`` (or the tongue the
     realm speaks) when clicked; '' for nothing to say. */
  function buttonHtml({text, tongue = '', realm = '', ipa = '', name = ''} = {}) {
    const words = String(text || '').trim();
    if (!words) return '';
    const label = t('Hear {name} said aloud', {name: name || words});
    const attrs = [['tongue', tongue], ['realm', realm], ['ipa', ipa]]
      .filter(([, value]) => value).map(([key, value]) => ` data-tongue-voice-${key}="${escapeHtml(value)}"`).join('');
    return `<button type="button" class="tongue-voice-btn" data-tongue-voice="${escapeHtml(words)}"${attrs} aria-label="${escapeHtml(label)}" title="${escapeHtml(t('Play the pronunciation in this tongue.'))}">${ICON}</button>`;
  }

  /* The click side: fetch the plan, synthesise, play. One voice at a time;
     a second click on the speaking button stops it. */
  function install(win) {
    if (win.__cartovoxTongueVoice) return win.__cartovoxTongueVoice;
    const cache = new Map();
    let context = null, playing = null;
    const worldOf = button => button.dataset.tongueVoiceWorld
      || win.AtlasHelpers?.appState?.()?.activeWorldId || '';
    function stop() {
      if (!playing) return;
      try { playing.source.stop(); } catch (_error) { /* already ended */ }
      playing.button.classList.remove('is-speaking');
      playing.button.removeAttribute('aria-pressed');
      playing = null;
    }
    async function planFor(worldId, button) {
      const query = new URLSearchParams({text: button.dataset.tongueVoice || ''});
      if (button.dataset.tongueVoiceTongue) query.set('tongue', button.dataset.tongueVoiceTongue);
      if (button.dataset.tongueVoiceRealm) query.set('realm', button.dataset.tongueVoiceRealm);
      if (button.dataset.tongueVoiceIpa) query.set('ipa', button.dataset.tongueVoiceIpa);
      const url = `/api/worlds/${encodeURIComponent(worldId)}/tongues/voice?${query}`;
      if (cache.has(url)) return cache.get(url);
      const response = await win.fetch(url);
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error || String(response.status));
      cache.set(url, body);
      if (cache.size > CACHE_SIZE) cache.delete(cache.keys().next().value);
      return body;
    }
    function say(button, message) {
      const label = button.dataset.tongueVoiceLabel || button.getAttribute('aria-label') || '';
      button.dataset.tongueVoiceLabel = label;
      button.title = message;
      win.setTimeout?.(() => { button.title = label; }, 4000);
    }
    async function speak(button) {
      if (playing?.button === button) { stop(); return null; }
      stop();
      if (!soundsAllowed(win)) { say(button, t('All sounds are off in Settings, so nothing plays here.')); return null; }
      const Context = win.AudioContext || win.webkitAudioContext;
      const worldId = worldOf(button);
      if (!Context || !worldId) return null;
      if (button.getAttribute('aria-busy') === 'true') return null;
      // The audio is started inside the click, as browsers require.
      context = context || new Context();
      context.resume?.();
      button.setAttribute('aria-busy', 'true');
      try {
        const plan = await planFor(worldId, button);
        const samples = render(plan, {sampleRate: SAMPLE_RATE});
        if (!samples.length) return plan;
        const buffer = context.createBuffer(1, samples.length, SAMPLE_RATE);
        buffer.getChannelData(0).set(samples);
        const source = context.createBufferSource();
        source.buffer = buffer;
        const level = context.createGain();
        level.gain.value = .9;
        source.connect(level);
        level.connect(context.destination);
        playing = {source, button};
        button.classList.add('is-speaking');
        button.setAttribute('aria-pressed', 'true');
        source.onended = () => { if (playing?.source === source) stop(); };
        source.start();
        return plan;
      } catch (_error) {
        say(button, t('The name could not be said.'));
        return null;
      } finally {
        button.removeAttribute('aria-busy');
      }
    }
    const onClick = event => {
      const button = event.target?.closest?.('[data-tongue-voice]');
      if (!button) return;
      event.preventDefault();
      event.stopPropagation();
      speak(button);
    };
    win.document.addEventListener('click', onClick, true);
    win.__cartovoxTongueVoice = Object.freeze({speak, stop});
    return win.__cartovoxTongueVoice;
  }

  return Object.freeze({SAMPLE_RATE, FRAME_MS, frames, render, soundsAllowed, buttonHtml, install});
}));

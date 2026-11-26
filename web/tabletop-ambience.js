/* The tabletop's ambience: sound made on each device from a few numbers.

   The game master's desk reads the scene (world/tabletop_ambience.py: its
   place's biome, coast and river, the map's fires and doors, the day's
   weather) and chooses how loud each layer plays (chooseLayers, mix). Only
   that choice travels over the table's own channel (message; the server
   checks it in world/tabletop.py ambience): every device, the desk, the
   player window and the players' own phones, synthesises the sound itself
   with the Web Audio API (createEngine). Nothing is recorded or downloaded:
   wind and water are filtered noise, birds, crickets, owls, drips, bells
   and crackles are short notes scheduled a little ahead of the clock.

   Levels move by slow crossfades, and the whole mix passes a compressor and
   a limiter, so a storm arriving or a change of scene never clicks or clips. */
(function () {
  'use strict';
  const LAYERS = Object.freeze(['wind', 'rain', 'surf', 'river', 'birds', 'night', 'cave', 'city', 'fire']);
  const RAIN_KINDS = Object.freeze(['none', 'light', 'heavy', 'storm']);
  // A layer's manual setting, and the level each one plays at.
  const OVERRIDES = Object.freeze({auto: null, off: 0, low: .3, medium: .6, high: .9});
  // What the game master may say the weather is, over the simulated day's.
  const WEATHERS = Object.freeze(['auto', 'clear', 'windy', 'rain', 'heavy', 'storm', 'snow']);
  const TIMES = Object.freeze(['auto', 'day', 'night']);
  // Birdsong by the place's ground (world/battle_ground.py _family).
  const BIRDS = Object.freeze({forest: .6, woodland: .55, marsh: .5, grass: .42, dry: .28, sand: .1, tundra: .16, ice: 0});
  // Wind on a day with no weather year to read, by the ground.
  const CALM_WIND = Object.freeze({ice: 8, tundra: 7, sand: 6, grass: 5, dry: 5, marsh: 4, woodland: 4, forest: 3});
  // Wind speed (m/s) for each weather the game master may choose.
  const CHOSEN_WIND = Object.freeze({clear: 3, windy: 14, rain: 7, heavy: 10, storm: 20, snow: 8});
  const RAIN_LEVEL = Object.freeze({none: 0, light: .35, heavy: .62, storm: .82});
  // Settlements big enough to roar, and small enough only to murmur.
  const CITIES = Object.freeze(['city', 'metropolis', 'capital', 'regional centre']);
  const HAMLETS = Object.freeze(['hamlet', 'village']);
  const clamp = (value, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, value));
  const round = value => Math.round(clamp(value) * 1000) / 1000;

  /* The weather that plays: the kind of rain, the wind in m/s and whether
     it is freezing, from the game master's choice or the day's reading. */
  function weatherOf(reading, choice) {
    const family = reading?.place?.family || 'grass';
    if (choice && choice !== 'auto') {
      const rain = {rain: 'light', heavy: 'heavy', storm: 'storm'}[choice] || 'none';
      return {rain, wind: CHOSEN_WIND[choice], freezing: choice === 'snow'};
    }
    const day = reading?.weather;
    if (!day) return {rain: 'none', wind: CALM_WIND[family] ?? 4, freezing: false};
    const wind = Number.isFinite(day.wind_ms) ? day.wind_ms : CALM_WIND[family] ?? 4;
    let rain = 'none';
    if (day.condition === 'storm') rain = 'storm';
    else if (day.condition === 'rain') rain = (day.rain ?? 0) >= .75 ? 'heavy' : 'light';
    return {rain, wind, freezing: day.condition === 'snow' || (day.temperature_c ?? 10) <= 0};
  }

  /* Each layer's level (0-1) for a scene's reading (world/tabletop_ambience.py
     read) and the game master's choice of weather and time of day. */
  function chooseLayers(reading, {weather = 'auto', time = 'auto'} = {}) {
    const scene = reading?.scene || {}, place = reading?.place || null;
    const night = time === 'night' || (time === 'auto' && Boolean(scene.night));
    const cave = Boolean(scene.cave) || Boolean(scene.below);
    const settled = place?.settlement || '';
    const town = Boolean(scene.city) || (scene.town || 0) >= 3 || Boolean(settled);
    // Walls and a door with no town round them: inside a building.
    const indoor = !cave && (scene.doors || 0) > 0 && !scene.city && (scene.town || 0) < 3;
    const outside = !cave && !indoor;
    const sky = weatherOf(reading, weather);
    const family = place?.family || 'grass', canopy = clamp(place?.canopy ?? 0);
    const layers = Object.fromEntries(LAYERS.map(name => [name, 0]));
    // Wind: its strength from the weather, softened under trees and walls.
    let wind = .08 + .72 * clamp(sky.wind / 18);
    wind *= 1 - .35 * canopy;
    layers.wind = cave ? wind * .12 : indoor ? wind * .3 : wind;
    // Rain: on the roof inside, unheard in a cave; snow falls quietly.
    const rain = sky.freezing && sky.rain !== 'storm' ? 'none' : sky.rain;
    layers.rain = cave ? 0 : RAIN_LEVEL[rain] * (indoor ? .45 : 1);
    if (place?.coastal) layers.surf = (.5 + clamp(sky.wind / 40, 0, .3)) * (cave ? .15 : indoor ? .3 : 1);
    if (place?.river || place?.wetland || scene.water) layers.river = (place?.river || scene.water ? .45 : .25) * (cave ? .3 : indoor ? .2 : 1);
    else if (place?.lake) layers.river = outside ? .2 : 0;
    const wet = {none: 1, light: .6, heavy: .25, storm: .1}[rain];
    if (outside && place) {
      const life = (BIRDS[family] ?? .4) * (.8 + .4 * canopy) * wet * (sky.freezing ? .3 : 1) * (town && !HAMLETS.includes(settled) ? .4 : 1);
      if (night) layers.night = life * .9;
      else layers.birds = life;
    } else if (outside && !night) layers.birds = .2 * wet;
    else if (outside) layers.night = .2 * wet;
    if (cave) layers.cave = .6;
    if (town) layers.city = (CITIES.includes(settled) ? .6 : HAMLETS.includes(settled) ? .3 : .48) * (night ? .4 : 1) * (indoor ? .5 : 1) * (rain === 'heavy' || rain === 'storm' ? .6 : 1);
    else if (indoor && (scene.fire || 0) > 0) layers.city = .3; // a hall or a tavern's talk
    if ((scene.fire || 0) > 0) layers.fire = clamp(.5 + .08 * (scene.fire - 1), 0, .75);
    for (const name of LAYERS) layers[name] = round(layers[name]);
    return {layers, rain: layers.rain > 0 ? rain : 'none', night, indoor, cave};
  }

  /* The game master's manual settings laid over the chosen levels: a layer
     set to off, low, medium or high plays at that; auto keeps the choice.
     Rain turned up by hand with no rain falling is a shower. */
  function mix(chosen, overrides = {}) {
    const layers = {...chosen.layers};
    for (const name of LAYERS) {
      const set = overrides[name];
      if (Object.hasOwn(OVERRIDES, set || '') && OVERRIDES[set] !== null) layers[name] = OVERRIDES[set];
    }
    let rain = chosen.rain;
    if (layers.rain <= 0) rain = 'none';
    else if (rain === 'none') rain = layers.rain >= .6 ? 'heavy' : 'light';
    return {layers, rain};
  }

  /* What the desk sends the players, exactly the shape world/tabletop.py
     ambience accepts; null for anything else. */
  function message(value) {
    if (!value || typeof value !== 'object' || typeof value.on !== 'boolean' || !RAIN_KINDS.includes(value.rain)
        || !Number.isFinite(value.volume) || !value.layers || typeof value.layers !== 'object') return null;
    const layers = {};
    for (const name of LAYERS) {
      const level = value.layers[name];
      if (!Number.isFinite(level)) return null;
      layers[name] = round(level);
    }
    return {on: value.on, volume: round(value.volume), layers, rain: value.rain};
  }

  /* Seconds of noise, white, pink (Paul Kellet's filter) and brown, made
     once per device and looped by every bed that needs one. */
  function noiseBuffers(context, random) {
    const length = Math.round(context.sampleRate * 4);
    const make = fill => {
      const buffer = context.createBuffer(1, length, context.sampleRate);
      fill(buffer.getChannelData(0));
      return buffer;
    };
    return {
      white: make(data => {for (let i = 0; i < data.length; i += 1) data[i] = random() * 2 - 1;}),
      pink: make(data => {
        let b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0;
        for (let i = 0; i < data.length; i += 1) {
          const white = random() * 2 - 1;
          b0 = .99886 * b0 + white * .0555179; b1 = .99332 * b1 + white * .0750759;
          b2 = .969 * b2 + white * .153852; b3 = .8665 * b3 + white * .3104856;
          b4 = .55 * b4 + white * .5329522; b5 = -.7616 * b5 - white * .016898;
          data[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + white * .5362) * .11;
          b6 = white * .115926;
        }
      }),
      brown: make(data => {
        let last = 0;
        for (let i = 0; i < data.length; i += 1) {
          last = (last + .02 * (random() * 2 - 1)) / 1.02;
          data[i] = last * 3.5;
        }
      }),
    };
  }

  /* The sound graph on one device. ``context`` is an AudioContext (or a
     stand-in with the same methods, in the tests). apply() takes a message
     and crossfades to it; tick() schedules the next notes and is run by its
     own timer while anything plays. */
  function createEngine(context, {random = Math.random, timers = globalThis} = {}) {
    const nodes = [];
    const keep = node => {nodes.push(node); return node;};
    const gain = (value = 1) => {const node = keep(context.createGain()); node.gain.value = value; return node;};
    const filter = (type, frequency, q = .7) => {
      const node = keep(context.createBiquadFilter());
      node.type = type; node.frequency.value = frequency; node.Q.value = q;
      return node;
    };
    const chain = (...parts) => {for (let i = 0; i < parts.length - 1; i += 1) parts[i].connect(parts[i + 1]); return parts[parts.length - 1];};
    const between = (lo, hi) => lo + (hi - lo) * random();
    const noise = noiseBuffers(context, random);
    function bed(kind, offset = 0) {
      const source = keep(context.createBufferSource());
      source.buffer = noise[kind]; source.loop = true;
      source.start(context.currentTime, offset % 4);
      return source;
    }
    function lfo(frequency, depth, param) {
      const oscillator = keep(context.createOscillator());
      oscillator.frequency.value = frequency;
      const amount = gain(depth);
      chain(oscillator, amount, param);
      oscillator.start();
      return oscillator;
    }

    // The master: every layer, then a gentle compressor, then a limiter.
    const master = gain(0);
    const compressor = keep(context.createDynamicsCompressor());
    compressor.threshold.value = -20; compressor.knee.value = 12; compressor.ratio.value = 4;
    compressor.attack.value = .02; compressor.release.value = .3;
    const limiter = keep(context.createDynamicsCompressor());
    limiter.threshold.value = -3; limiter.knee.value = 0; limiter.ratio.value = 20;
    limiter.attack.value = .002; limiter.release.value = .15;
    chain(master, compressor, limiter, context.destination);
    const out = Object.fromEntries(LAYERS.map(name => [name, gain(0)]));
    for (const name of LAYERS) out[name].connect(master);

    // Wind: brown noise through a band that wanders, its loudness gusting.
    const windBand = filter('bandpass', 420, .9), gust = gain(.7);
    chain(bed('brown'), windBand, gust, out.wind);
    lfo(.071, .3, gust.gain); lfo(.047, 180, windBand.frequency);
    const whistle = filter('bandpass', 1300, 6), whistleLevel = gain(0);
    chain(bed('pink', 1.3), whistle, whistleLevel, out.wind);
    lfo(.13, 260, whistle.frequency);
    // Rain: pink noise above the rumble, and a brighter patter over it.
    const rainLow = filter('highpass', 700), rainTop = filter('lowpass', 7500), rainBody = gain(.9);
    chain(bed('pink', 2.1), rainLow, rainTop, rainBody, out.rain);
    const patter = filter('bandpass', 3200, 1.2), patterLevel = gain(.25);
    chain(bed('white', .7), patter, patterLevel, out.rain);
    // Sea surf: low brown noise whose swell the scheduler raises wave by wave.
    const surfLow = filter('lowpass', 650), swell = gain(.35);
    chain(bed('brown', 1.7), surfLow, swell, out.surf);
    const foam = filter('bandpass', 2400, .6), foamLevel = gain(.12);
    chain(bed('white', 3.1), foam, foamLevel, swell);
    // River: a broad rush and a babble that comes and goes.
    const rush = filter('bandpass', 1100, .5);
    chain(bed('pink', .4), rush, gain(.8), out.river);
    const babble = filter('bandpass', 2900, 2.2), babbleLevel = gain(.25);
    chain(bed('white', 2.6), babble, babbleLevel, out.river);
    lfo(.37, .12, babbleLevel.gain); lfo(.23, 500, babble.frequency);
    // Day: a faint hum of insects under the birds' phrases.
    const hum = filter('bandpass', 5200, 9), humLevel = gain(.08);
    chain(bed('white', 1.1), hum, humLevel, out.birds);
    lfo(.19, .04, humLevel.gain);
    // Cave: a low room tone, and drips echoing off the walls.
    const tone = filter('lowpass', 150);
    chain(bed('brown', 3.3), tone, gain(.55), out.cave);
    const echo = keep(context.createDelay(1)), echoBack = gain(.38), echoDamp = filter('lowpass', 2400);
    echo.delayTime.value = .23;
    chain(echo, echoDamp, echoBack, echo);
    echo.connect(out.cave);
    const drips = gain(1);
    drips.connect(out.cave); drips.connect(echo);
    // City: a murmur of many voices, and bells now and then.
    const murmur = filter('bandpass', 480, .6), murmurLevel = gain(.7);
    chain(bed('pink', 3.7), murmur, murmurLevel, out.city);
    lfo(.11, .18, murmurLevel.gain);
    const voices = filter('bandpass', 1150, 3), voicesLevel = gain(.12);
    chain(bed('pink', .9), voices, voicesLevel, out.city);
    lfo(.31, .06, voicesLevel.gain);
    // Fire: a soft roar that flickers, and the crackles the scheduler adds.
    const roar = filter('lowpass', 480), roarLevel = gain(.45);
    chain(bed('brown', 2.4), roar, roarLevel, out.fire);
    lfo(.9, .08, roarLevel.gain);

    let state = {on: false, volume: 0, layers: Object.fromEntries(LAYERS.map(name => [name, 0])), rain: 'none'};
    const next = Object.fromEntries(['wave', 'thunder', 'birds', 'cricket', 'owl', 'drip', 'bell', 'crackle'].map(name => [name, 0]));
    let timer = null, sleeper = null;

    function note(frequency, at, length, peak, destination, {to = null, type = 'sine'} = {}) {
      const oscillator = context.createOscillator(), level = context.createGain();
      oscillator.type = type;
      oscillator.frequency.setValueAtTime(frequency, at);
      if (to) oscillator.frequency.exponentialRampToValueAtTime(to, at + length);
      level.gain.setValueAtTime(0, at);
      level.gain.linearRampToValueAtTime(peak, at + Math.min(.02, length / 4));
      level.gain.exponentialRampToValueAtTime(.0001, at + length);
      chain(oscillator, level, destination);
      oscillator.start(at); oscillator.stop(at + length + .05);
      oscillator.onended = () => {oscillator.disconnect(); level.disconnect();};
    }
    function burst(kind, at, length, peak, destination, shape) {
      const source = context.createBufferSource(), level = context.createGain();
      source.buffer = noise[kind];
      const parts = [source, ...shape(), level, destination];
      level.gain.setValueAtTime(0, at);
      level.gain.linearRampToValueAtTime(peak, at + Math.min(length / 5, .8));
      level.gain.exponentialRampToValueAtTime(.0001, at + length);
      chain(...parts);
      source.start(at, between(0, 3)); source.stop(at + length + .05);
      source.onended = () => parts.slice(0, -1).forEach(part => part.disconnect());
    }
    const shaped = (type, frequency, q = .7) => () => {
      const node = context.createBiquadFilter();
      node.type = type; node.frequency.value = frequency; node.Q.value = q;
      return [node];
    };
    const playing = name => state.on && state.layers[name] > .01;

    /* The notes due before ``ahead`` seconds from now, each layer at its own
       pace; a quiet layer schedules nothing. */
    function tick(ahead = .5) {
      const now = context.currentTime, until = now + ahead;
      const due = (name, gap) => {
        if (next[name] < now) next[name] = now + between(0, gap[1] - gap[0]) * .3;
        if (next[name] > until) return null;
        const at = next[name];
        next[name] = at + between(...gap);
        return at;
      };
      let at;
      if (playing('surf') && (at = due('wave', [5.5, 11])) !== null) {
        swell.gain.setTargetAtTime(between(.8, 1), at, .9);
        swell.gain.setTargetAtTime(.3, at + between(2, 3), 1.4);
      }
      if (playing('rain') && state.rain === 'storm' && (at = due('thunder', [14, 38])) !== null) {
        const length = between(4, 7.5);
        burst('brown', at, length, between(.7, 1.2), out.rain, shaped('lowpass', between(110, 240)));
        if (random() < .5) burst('brown', at + between(.6, 1.5), length * .7, between(.4, .8), out.rain, shaped('lowpass', 160));
      }
      if (playing('birds') && (at = due('birds', [1.4, 4.8].map(gap => gap / Math.max(.3, state.layers.birds * 1.6)))) !== null) {
        // A phrase of two to six notes, each a quick sweep.
        const base = between(2200, 4800), count = 2 + Math.floor(random() * 5), step = between(.08, .16);
        for (let i = 0; i < count; i += 1) {
          const pitch = base * between(.85, 1.2);
          note(pitch, at + i * step, between(.05, .12), between(.05, .12), out.birds, {to: pitch * between(.7, 1.45)});
        }
      }
      if (playing('night') && (at = due('cricket', [.45, .9])) !== null) {
        // A cricket's chirp: three or four pulses of one high pitch.
        const pitch = between(4300, 4900), pulses = 3 + Math.floor(random() * 2);
        for (let i = 0; i < pulses; i += 1) note(pitch, at + i * .032, .022, .045, out.night, {type: 'triangle'});
      }
      if (playing('night') && (at = due('owl', [16, 42])) !== null) {
        // An owl far off: hoo, then hoo-hoo.
        const pitch = between(330, 400);
        [[0, .42], [.75, .22], [1.05, .5]].forEach(([offset, length]) =>
          note(pitch, at + offset, length, .12, out.night, {to: pitch * .9}));
      }
      if (playing('cave') && (at = due('drip', [.6, 3.2])) !== null) {
        const pitch = between(900, 2200);
        note(pitch, at, between(.08, .18), between(.08, .16), drips, {to: pitch * between(1.25, 1.6)});
      }
      if (playing('city') && (at = due('bell', [45, 100])) !== null) {
        // A bell of four inharmonic partials, struck a few times.
        const pitch = between(200, 420), strikes = 2 + Math.floor(random() * 4);
        for (let i = 0; i < strikes; i += 1) {
          [[1, .1], [2, .05], [2.76, .04], [5.4, .015]].forEach(([ratio, peak]) =>
            note(pitch * ratio, at + i * 1.6, 3.6 / Math.sqrt(ratio), peak, out.city));
        }
      }
      if (playing('fire')) {
        const rate = 4 + 10 * state.layers.fire;
        while ((at = due('crackle', [.2 / rate, 1.8 / rate])) !== null) {
          burst('white', at, between(.006, .03), between(.08, .35), out.fire, shaped('highpass', between(1500, 4000)));
        }
      }
    }

    function run() {
      const wanted = state.on && LAYERS.some(name => state.layers[name] > .01);
      if (wanted && !timer) {
        tick();
        timer = timers.setInterval(() => tick(), 200);
      } else if (!wanted && timer) {timers.clearInterval(timer); timer = null;}
    }

    /* Crossfade to a message: each layer and the master move over a second
       or two, so a change of weather or scene arrives, never cuts. Null
       fades everything out. */
    function apply(value) {
      const clean = value == null ? {...state, on: false} : message(value);
      if (!clean) return false;
      const now = context.currentTime, before = state;
      state = clean;
      for (const name of LAYERS) out[name].gain.setTargetAtTime(clean.layers[name] * .9, now, 1.4);
      const wind = clean.layers.wind;
      windBand.frequency.setTargetAtTime(300 + 650 * wind, now, 2);
      whistleLevel.gain.setTargetAtTime(wind > .55 ? (wind - .55) * .5 : 0, now, 2);
      const heavy = clean.rain === 'heavy' || clean.rain === 'storm';
      rainLow.frequency.setTargetAtTime(heavy ? 420 : 900, now, 2);
      patterLevel.gain.setTargetAtTime(heavy ? .35 : .2, now, 2);
      master.gain.setTargetAtTime(clean.on ? clean.volume * .8 : 0, now, clean.on !== before.on ? .5 : 1);
      timers.clearTimeout?.(sleeper); sleeper = null;
      if (clean.on && context.state === 'suspended') context.resume?.();
      // Silent for a few seconds, the device stops the audio clock.
      if (!clean.on) sleeper = timers.setTimeout?.(() => {if (!state.on) context.suspend?.();}, 3000);
      run();
      return true;
    }

    return Object.freeze({
      apply, tick,
      state: () => ({...state, layers: {...state.layers}}),
      graph: () => ({nodes: nodes.length, layers: LAYERS.filter(name => out[name]), running: Boolean(timer)}),
      close() {
        if (timer) timers.clearInterval(timer);
        timers.clearTimeout?.(sleeper);
        timer = sleeper = null;
        return context.close?.();
      },
    });
  }

  /* An engine on a real AudioContext, made on a click (browsers start
     audio only then); null where the browser has no Web Audio. */
  function start(win = globalThis) {
    const Context = win.AudioContext || win.webkitAudioContext;
    if (!Context) return null;
    const context = new Context();
    const engine = createEngine(context);
    context.resume?.();
    return engine;
  }

  const api = Object.freeze({LAYERS, RAIN_KINDS, OVERRIDES, WEATHERS, TIMES, weatherOf, chooseLayers, mix, message, createEngine, start});
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (typeof window === 'object') window.CartoVoxAmbience = api;
}());

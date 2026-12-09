/* The title screen's living part (title-screen.js binds the menu).

   Loaded after the menu works, and only while the title screen is up: the
   world's map and planet (a ringworld's turning band, title-ring.js), the
   pointer's parallax, a gamepad, the menu's
   sounds (off unless the author turns them on) and the tips chip, with
   what is new in this release among the tips. Reduced motion, the app's or the system's,
   keeps the still frame: no planet turning, no drift, no parallax, and
   tips that change only when asked. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxTitleBackdrop = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const t = (key, values) => globalThis.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const STARTER = 'title/starter-world.webp';
  const TIP_MS = 12000;
  /* Whether the tips were left open: "open", or closed (the default). */
  const TIPS_KEY = 'cartovox.titleTipsOpen.v1';

  /* A computer that should not be asked for sixty frames a second: little
     memory or few cores, as the browser reports them. */
  function lightweight(win) {
    const nav = win.navigator || {};
    if (Number(nav.deviceMemory) && nav.deviceMemory <= 4) return true;
    return Boolean(Number(nav.hardwareConcurrency) && nav.hardwareConcurrency <= 4);
  }

  /* Whether a WebGL context is drawn by the processor rather than a
     graphics card: SwiftShader, llvmpipe or WARP, as Safe graphics or a
     blocked driver leaves the window (flythrough.js webglReadout reads the
     same names). */
  function softwareRenderer(gl) {
    try {
      const debug = gl?.getExtension?.('WEBGL_debug_renderer_info');
      const name = String(gl?.getParameter?.(debug ? debug.UNMASKED_RENDERER_WEBGL : gl.RENDERER) || '');
      return /SwiftShader|llvmpipe|softpipe|software|WARP/i.test(name);
    } catch (_error) { return false; }
  }

  /* The footer's release: the label and the version, or the label alone
     when it already says the version ("CartoVox 1.0" for 1.0.0, not
     "CartoVox 1.0 · 1.0.0"); "Delta V16.1 · 0.9.18" keeps both. */
  function versionLine(label, version) {
    const trimmed = number => String(number || '').replace(/(\.0+)+$/, '');
    const said = String(label || '').match(/\d+(?:\.\d+)*/g) || [];
    if (label && version && said.some(number => trimmed(number) === trimmed(version))) return String(label);
    return [label, version].filter(Boolean).join(' · ');
  }

  function safeStorage(win) {
    try { return win.localStorage || null; } catch (_error) { return null; }
  }
  function readTipsOpen(storage) {
    try { return Boolean(storage) && storage.getItem(TIPS_KEY) === 'open'; } catch (_error) { return false; }
  }
  /* Written without optional chaining on the receiver, for the storage-key
     contract in tests/test_app_settings.py. */
  function writeTipsOpen(storage, open) {
    if (!storage) return;
    try {
      if (open) storage.setItem(TIPS_KEY, 'open');
      else storage.removeItem(TIPS_KEY);
    } catch (_error) { /* a blocked store only forgets the choice */ }
  }
  /* Said in the reader's language; the release's own notes are English. */
  const TIPS = Object.freeze([
    'Press ⌘K, or Ctrl+K, anywhere to find a world, a place or a tool.',
    'Click any place on a world’s map and ask it why it is wet or dry.',
    'Preview candidates in seconds; only the world you choose is simulated in full.',
    'Essentials, in Settings, tucks the specialist tools away. Every map is still made.',
    'Make turns a world into guides for the table, chapter maps and finished artwork.',
    'A .cartovox project backup carries a whole world to another computer.',
  ]);

  /* The sizes the server draws a globe's title texture at
     (world/title_picture.py GLOBE_SIZES): a Retina laptop or a 4K screen
     shows about 4,000 texture pixels round the planet's equator. */
  const TEXTURE_SIZES = Object.freeze([1024, 1600, 2048, 2560, 4096]);
  /* Texture pixels across a globe's map per device pixel of the planet's
     box, min(76vh, 46vw) (title-screen.css): the planet fills about three
     quarters of the box and its map runs pi times round it. */
  const TEXELS_PER_BOX_PX = 2.4;

  /* The globe texture a screen of width x height CSS pixels at this
     density asks for, or 0 when a texture ``shown`` pixels wide will do. */
  function textureSize(width, height, ratio, shown = 0) {
    const need = Math.min(0.76 * (height || 0), 0.46 * (width || 0)) * (ratio || 1) * TEXELS_PER_BOX_PX;
    if (!(need > (shown || 0))) return 0;
    const size = TEXTURE_SIZES.find(value => value >= need) || TEXTURE_SIZES[TEXTURE_SIZES.length - 1];
    return size > (shown || 0) ? size : 0;
  }

  /* The pointer's parallax: each layer's reach in CSS pixels at the
     screen's edge (pointer -1..1 across it), and the offset its own rule
     in title-screen.css already holds (the planet is centred by -50%). */
  const PARALLAX = Object.freeze([
    ['.title-stars', -4, -3, ''],
    ['.title-pan', -10, -8, ''],
    ['.title-planet', -22, -16, '-50%'],
  ]);
  /* The least pointer move, in those -1..1 units, that moves the layers. */
  const PARALLAX_STEP = 0.01;

  /* One layer's transform for a pointer at (px, py). */
  function parallaxTransform(px, py, reachX, reachY, base = '') {
    const pixels = value => `${Number((value || 0).toFixed(3))}px`;
    const x = pixels(px * reachX);
    const y = base ? `calc(${base} + ${pixels(py * reachY)})` : pixels(py * reachY);
    return `translate3d(${x}, ${y}, 0)`;
  }

  /* The sizes the server draws a flat world's title picture at
     (world/title_picture.py SIZES), and the one a ring's band asks for: its
     map runs once round the band and about half of it faces the viewer
     across the planet's box, min(76vh, 46vw). 0 when a sheet ``shown``
     pixels wide will do. */
  const RING_SIZES = Object.freeze([1024, 1600, 2048, 2560]);
  function ringTextureSize(width, height, ratio, shown = 0) {
    const need = Math.min(0.76 * (height || 0), 0.46 * (width || 0)) * (ratio || 1) * 2;
    if (!(need > (shown || 0))) return 0;
    const size = RING_SIZES.find(value => value >= need) || RING_SIZES[RING_SIZES.length - 1];
    return size > (shown || 0) ? size : 0;
  }

  /* The current release's bullets as plain sentences: markdown dropped,
     wrapped lines joined, long ones left for the release notes. */
  function releaseLines(body) {
    const lines = [];
    String(body || '').split('\n').forEach(line => {
      if (/^\s*[-*] /.test(line)) lines.push(line.replace(/^\s*[-*] /, ''));
      else if (/^\s{2,}\S/.test(line) && lines.length) lines[lines.length - 1] += ' ' + line.trim();
    });
    return lines.map(line => line.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/[*_`]/g, '').trim())
      .filter(line => line.length > 24 && line.length <= 170);
  }

  // Integrate angular velocity over elapsed time so the same throw travels the
  // same distance on a 30 Hz renderer and a 120 Hz display.
  function coast(velocity, ms) {
    const keep = Math.exp(-ms / 240);
    return { angle: velocity * 240 * (1 - keep), velocity: velocity * keep };
  }

  function attach(title, context = {}) {
    const win = context.window || globalThis;
    const doc = context.document || win.document;
    const screen = title.element;
    const html = doc.documentElement;
    const reduced = () => html.getAttribute('data-motion') === 'reduced';
    const fetchJson = url => (context.fetch ? context.fetch(url) : win.fetch(url))
      .then(response => (response.ok ? response.json() : null));
    let globe = null;
    let softwareGlobe = false;
    let liveGlobeVisible = false;
    let disposing = 0;
    let audio = null;
    let zoomFor = '';
    let diveTarget = 'ring';
    let diveWorldId = '';
    let pointerAim = null;
    const diveGroup = doc.getElementById?.('title-dive-target') || null;
    const divePlanetBtn = doc.getElementById?.('title-dive-planet') || null;
    const diveRingBtn = doc.getElementById?.('title-dive-ring') || null;

    function isPlanetRing(world) {
      return Boolean(
        world?.ring
        && !world?.torus
        && world?.ringSystem?.planet
        && Array.isArray(world?.ringSystem?.rings)
        && world.ringSystem.rings.length >= 1,
      );
    }

    function defaultPlanetRingSpot(world, target = diveTarget) {
      if (target === 'planet') return { lat: 0, lon: -90, ringId: 'planet', isPlanet: true };
      const ringId = world?.ringSystem?.primary_ring_id || world?.ringSystem?.rings?.[0]?.id || 'ring-1';
      return { fx: 0.5, fy: 0.5, ringId, isPlanet: false };
    }

    function pickRestingPlanetRing(world, event) {
      const M = win.CartoVoxRingSystemMath;
      const Ring = win.CartoVoxTitleRing;
      if (!isPlanetRing(world) || !M || !event) return null;
      const rect = preview.getBoundingClientRect?.();
      if (!rect?.width || !rect?.height) return null;
      const ndcX = ((event.clientX - rect.left) / rect.width) * 2 - 1;
      const ndcY = -(((event.clientY - rect.top) / rect.height) * 2 - 1);
      const prepared = M.prepareSystem(world.ringSystem);
      if (!prepared?.planet) return null;
      const day = ring?.day?.() ?? 0;
      const yaw = ring?.angle?.() ?? angle;
      const dist = Ring?.SYSTEM_DISTANCE || 3.85;
      const pitch = Ring?.SYSTEM_PITCH || 0.56;
      const eye = [
        dist * Math.cos(pitch) * Math.sin(yaw),
        dist * Math.sin(pitch),
        dist * Math.cos(pitch) * Math.cos(yaw),
      ];
      const fov = Ring?.FOV || 0.56;
      const aspect = rect.width / rect.height;
      const effFov = aspect >= 1 ? fov : 2 * Math.atan(Math.tan(fov * 0.5) / Math.max(aspect, 0.25));
      const ray = M.cameraRay(eye, [0, 0, 0], [0, 1, 0], effFov, aspect, ndcX, ndcY);
      const states = M.evaluateSystem(prepared, day, { includeSpin: true });
      const pHit = M.pickPlanet(ray.origin, ray.direction, prepared.planet.unitRadius);
      const rHit = M.pickRing(ray.origin, ray.direction, prepared, states);
      if (pHit && (!rHit || pHit.t < rHit.distance)) {
        const pDay = Number(prepared.planet.day_length_hours) || 24;
        const spin = (day * 24 / Math.max(pDay, 0.5)) * (Math.PI * 2) * 0.08;
        const n = M.normalize(pHit.point);
        const lat = Math.asin(Math.max(-1, Math.min(1, n[1]))) * 180 / Math.PI;
        const lon = (((Math.atan2(n[0], n[2]) - spin) * 180 / Math.PI + 180) % 360 + 360) % 360 - 180;
        return { targetBody: 'planet', ringId: 'planet', isPlanet: true, lat, lon };
      }
      if (rHit) {
        return { targetBody: 'ring', ringId: rHit.id, isPlanet: false, fx: rHit.fx, fy: rHit.fy };
      }
      return null;
    }

    function applyRestingHighlight(hovered = null) {
      if (!ring?.setHighlight || !isPlanetRing(title.world())) return;
      if (hovered) {
        ring.setHighlight({
          planetHovered: hovered.targetBody === 'planet',
          hoveredIndex: hovered.targetBody === 'ring' ? 0 : -1,
          selectedIndex: diveTarget === 'ring' ? 0 : -1,
        });
      } else {
        ring.setHighlight({
          planetHovered: diveTarget === 'planet',
          hoveredIndex: -1,
          selectedIndex: diveTarget === 'ring' ? 0 : -1,
        });
      }
    }

    function setDiveTarget(next, { announce = false } = {}) {
      diveTarget = next === 'planet' ? 'planet' : 'ring';
      const world = title.world();
      if (!isPlanetRing(world)) return;
      screen.dataset.titleDiveTarget = diveTarget;
      divePlanetBtn?.setAttribute?.('aria-pressed', String(diveTarget === 'planet'));
      diveRingBtn?.setAttribute?.('aria-pressed', String(diveTarget === 'ring'));
      applyRestingHighlight();
      if (announce) {
        const name = diveTarget === 'planet'
          ? (world.ringSystem.planet.name || t('Planet'))
          : (world.ringSystem.rings[0]?.name || t('Ring'));
        const status = doc.getElementById?.('title-zoom-status');
        if (status) status.textContent = t('Dive target: {name}', { name });
      }
    }

    function syncDiveTarget(world = title.world()) {
      const paired = isPlanetRing(world);
      screen.classList.toggle('has-dive-target', paired);
      if (!diveGroup) return;
      diveGroup.hidden = !paired;
      if (!paired) {
        delete screen.dataset.titleDiveTarget;
        diveWorldId = '';
        pointerAim = null;
        return;
      }
      if (diveWorldId !== world.id) {
        diveWorldId = world.id;
        diveTarget = world.ringSystem.active_ring_id === 'planet' ? 'planet' : 'ring';
      }
      const pName = String(world.ringSystem.planet?.name || '').trim() || t('Planet');
      const rName = String(world.ringSystem.rings?.[0]?.name || '').trim() || t('Ring');
      if (divePlanetBtn) {
        divePlanetBtn.removeAttribute?.('data-i18n');
        divePlanetBtn.setAttribute?.('data-i18n-live', '');
        divePlanetBtn.textContent = pName;
        divePlanetBtn.dataset.tip = t('Aim the title dive and map opening at the central planet {name}.', { name: pName });
        divePlanetBtn.removeAttribute?.('title');
      }
      if (diveRingBtn) {
        diveRingBtn.removeAttribute?.('data-i18n');
        diveRingBtn.setAttribute?.('data-i18n-live', '');
        diveRingBtn.textContent = rName;
        diveRingBtn.dataset.tip = t('Aim the title dive and map opening at the habitat ring {name}.', { name: rName });
        diveRingBtn.removeAttribute?.('title');
      }
      setDiveTarget(diveTarget);
    }

    /* --- the planet: the last world ---------------------------------------- */
    /* Only a globe world is wrapped round the planet, in its own texture;
       with no world the example world turns there. A disc, region or flat
       world is its sheet, tilted (title-screen.js paints it), and the
       planet is not made at all. */
    const globeShown = () => !['disc', 'plate'].includes(html.getAttribute('data-title-shape'));
    function texture(world) {
      return world && world.shape === 'globe' ? [world.map, world.fallback] : [];
    }

    function showLiveGlobe(visible) {
      liveGlobeVisible = visible;
      screen.classList.toggle('has-globe', visible);
      if (!visible) screen.classList.remove('is-globe-still-covered');
      const postcard = doc.getElementById?.('title-postcard');
      if (postcard) postcard.hidden = !visible;
    }

    screen.querySelector?.('.title-planet-still')?.addEventListener('transitionend', event => {
      if (event.propertyName === 'opacity' && screen.classList.contains('has-globe')) {
        screen.classList.add('is-globe-still-covered');
      }
    });
    // Three.js restores its own context. Keep the still turning while it is needed.
    screen.addEventListener('webglcontextlost', event => {
      if (event.target === globe?.canvas) showLiveGlobe(false);
    }, true);

    function dispose() {
      globe?.dispose();
      globe = null;
      softwareGlobe = false;
      showLiveGlobe(false);
    }

    function describePreview() {
      const still = reduced() || screen.classList.contains('is-world-still');
      const hint = still ? t('Still picture. Click a place or press Enter to open the map.')
        : globe && (softwareGlobe || heldStill) ? t('Drag to turn the globe. Click a place or press Enter to open the map.')
        : t('Scroll, pinch or press + and − to zoom. Click or press Enter to open the map here. Esc returns.');
      if (preview.title !== hint && preview.dataset.tip !== hint) preview.title = hint;
    }

    function showWorld(world) {
      if (world === undefined) return;
      if ((world?.id || '') !== zoomFor) {
        dropZoom();
        screen.classList.remove('is-world-still');
      }
      zoomFor = world?.id || '';
      preview.tabIndex = world?.id ? 0 : -1;
      preview.setAttribute('aria-disabled', String(!world?.id));
      if (!globeShown()) {
        dispose();
        if (!world?.ring && !world?.torus && !reduced()) checkSheetDevice();
      }
      else if (globe) wrap(texture(world), world);
      else planet().catch(() => {});
      describePreview();
      syncDiveTarget(world);
      showRing(world).catch(() => dropRing());
    }

    /* The first of the world's sheets that loads, or the starter world. */
    function firstImage(urls, last = STARTER) {
      return [...urls, last].filter(Boolean).reduce((previous, url) => previous.catch(() => new Promise((resolve, reject) => {
        const image = new win.Image();
        image.onload = () => resolve(image);
        image.onerror = reject;
        image.src = url;
      })), Promise.reject());
    }

    /* The sharper texture this screen asks for, or '' when the world's
       relief sheet will do. Sized for the screen rather than the window,
       as title-screen.js sizes a sheet's picture. */
    function sharpTexture(world, shown) {
      if (!world?.id || world.shape !== 'globe') return '';
      const device = win.screen || {};
      const size = textureSize(Math.max(device.width || 0, win.innerWidth || 0),
        Math.max(device.height || 0, win.innerHeight || 0), win.devicePixelRatio, shown);
      return size ? `/api/worlds/${encodeURIComponent(world.id)}/title-picture?size=${size}` : '';
    }

    function wrap(urls, world) {
      const target = globe;
      const current = () => target === globe && title.isShown() && globeShown()
        && title.world()?.id === world?.id;
      firstImage(urls).then(image => {
        if (!current()) return;
        target.updateTexture(image.getAttribute('src'), image);
        // The relief sheet is up; the sharper texture replaces it once it
        // is here, after the first paint and never in its way.
        const sharp = sharpTexture(world, image.naturalWidth);
        if (!sharp) return;
        firstImage([sharp]).then(better => {
          if (!current()) return;
          if (better.getAttribute('src') !== sharp) return;
          globe.updateTexture(sharp, better);
        }).catch(() => { /* the relief sheet stays */ });
      }).catch(() => { /* the still planet stays */ });
    }

    async function planet() {
      if (reduced() || !globeShown()) return;
      if (typeof win.WebGL2RenderingContext !== 'function') { holdArtwork(); return; }
      const safe = await safeGraphics();
      if (!title.isShown() || reduced() || !globeShown()) return;
      if (safe) { holdArtwork(); return; }
      await title.ensurePlanet();
      // globe.js declares the class at the top of a classic script: a global
      // binding, not a property of window.
      const Globe = typeof PlanetGlobe === 'function' ? PlanetGlobe : null;
      if (!title.isShown() || reduced() || !globeShown() || !Globe || globe) return;
      try {
        globe = new Globe('title-globe-canvas', 'title-planet', {
          ids: { status: null, hud: null, spin: null, background: null, mode: null, reset: null,
            postcard: 'title-postcard' },
          disks: false,
          wheel: false,
          postcardName: () => title.world()?.name || '',
          // Lit as a photograph from orbit: one sun from the upper left, a
          // soft terminator, sun glint on the sea, air glowing at the limb,
          // and town lights on the night crescent.
          sky: { realistic: true },
          cityLights: true,
          // The whole picture, so the sharpest filtering the device has,
          // a turn that gathers slowly, and as smooth as a small or busy
          // computer can keep it.
          anisotropy: 16,
          spinEase: true,
          spinSpeed: 0.0011,
          fps: lightweight(win) ? 30 : 60,
        });
      } catch (_error) {
        globe = null;
      }
      if (!globe?.ready) { globe = null; holdArtwork(); return; }
      // A decoded texture can still be waiting for its first draw. Keep the
      // saved map visible through that draw, including after a context loss.
      const target = globe;
      target.sphere.onAfterRender = () => {
        if (!liveGlobeVisible && globe === target && target.material.map && title.isShown()
            && !target.renderer.getContext().isContextLost()) showLiveGlobe(true);
      };
      // Drawn by the processor (Safe graphics, a blocked driver): thirty
      // frames a second at one pixel per CSS pixel, so the menu beside it
      // keeps its share of a busy CPU. A graphics card keeps the full turn.
      screen.classList.remove('is-world-still');
      if (softwareRenderer(globe.renderer?.getContext?.())) {
        softwareGlobe = true;
        globe.options.fps = 30;
        globe.renderer.setPixelRatio?.(1);
        globe.onResize?.();
      }
      describePreview();
      // Back a little from the World map's framing, so the planet's
      // atmosphere fits inside the canvas instead of being cut square.
      globe.camera.position.z = 2.62;
      thinAir();
      wrap(texture(title.world()), title.world());
    }

    /* --- a ringworld: its band, turning ---------------------------------- */
    /* The last world is a ring: its own map on the inside of a band that
       turns slowly in the planet's box (title-ring.js), over the tilted
       sheet title-screen.js has already put up. The sheet stays, and the
       band never comes, under reduced motion, without WebGL2, under Safe
       graphics or on a software renderer; the band fades in only once it
       has drawn its map. */
    let ring = null;
    let ringFor = '';
    let ringAsked = 0;
    const preview = doc.getElementById('title-planet');
    let drag = null;
    let spinFrame = 0;
    let angle = 0;
    function turn(delta) {
      angle = (angle + delta) % (2 * Math.PI);
      preview.style.setProperty('--title-hand-angle', angle + 'rad');
      preview.style.setProperty('--title-hand-map', -angle / (2 * Math.PI) * 100 + '%');
    }
    function stopThrow() {
      if (spinFrame) win.cancelAnimationFrame(spinFrame);
      spinFrame = 0;
      drag = null;
    }
    preview.addEventListener('pointerdown', event => {
      // The zoom's own pinch and click own the planet while it is moving.
      if (screen.classList.contains('is-zooming') || screen.classList.contains('is-title-handed')) return;
      // The live globe has its own trackball and inertia (globe.js).
      if (event.target === globe?.canvas && screen.classList.contains('has-globe')) return;
      if (event.button !== 0 || !event.isPrimary || reduced() || screen.classList.contains('is-world-still')) return;
      stopThrow();
      drag = { id: event.pointerId, x: event.clientX, at: event.timeStamp, velocity: 0 };
      preview.setPointerCapture(event.pointerId);
      event.preventDefault();
    });
    preview.addEventListener('pointermove', event => {
      if (drag?.id !== event.pointerId) return;
      const delta = (event.clientX - drag.x) * Math.PI / Math.max(1, preview.clientWidth / 2);
      const ms = Math.max(1, event.timeStamp - drag.at);
      turn(delta);
      drag = { id: drag.id, x: event.clientX, at: event.timeStamp,
        velocity: Math.max(-0.018, Math.min(0.018, delta / ms)) };
    });
    preview.addEventListener('pointerup', event => {
      if (drag?.id !== event.pointerId) return;
      let { at, velocity } = drag;
      drag = null;
      if (reduced() || event.timeStamp - at > 100) return;
      at = win.performance.now();
      function tick(now) {
        spinFrame = 0;
        if (!title.isShown() || reduced() || Math.abs(velocity) < 0.00003) return;
        const next = coast(velocity, now - at);
        at = now;
        velocity = next.velocity;
        turn(next.angle);
        spinFrame = win.requestAnimationFrame(tick);
      }
      spinFrame = win.requestAnimationFrame(tick);
    });
    preview.addEventListener('lostpointercapture', event => {
      if (drag?.id === event.pointerId) stopThrow();
    });
    function dropRing() {
      ringAsked += 1;
      ring?.dispose();
      ring = null;
      ringFor = '';
      screen.classList.remove('has-ring');
      delete screen.dataset.titleRing;
    }
    /* What a ring world shows once decided, for anyone reading the page:
       its band ("band") or its tilted sheet ("sheet"). */
    const settleRing = shown => {
      screen.dataset.titleRing = shown;
      // The band is up, or will not come: the sheet title-screen.js held back may show.
      screen.classList.remove('is-ring-pending');
    };
    function holdArtwork() {
      // The travel camera can be unavailable while the title globe still
      // renders and handles its own arcball, inertia and cover transition.
      if (!globe?.ready) {
        screen.classList.add('is-world-still');
        stopThrow();
      }
      describePreview();
    }
    let sheetDevice;
    async function checkSheetDevice() {
      // CSS sheets have no renderer of their own to report a software device.
      sheetDevice ??= safeGraphics().then(safe => {
        if (safe || !win.WebGL2RenderingContext) return false;
        const gl = doc.createElement('canvas').getContext('webgl2', { failIfMajorPerformanceCaveat: true });
        const hardware = Boolean(gl && !softwareRenderer(gl));
        gl?.getExtension('WEBGL_lose_context')?.loseContext();
        return hardware;
      });
      if (!await sheetDevice && !globeShown()) holdArtwork();
    }
    /* Whether this window was started without its graphics card (Settings
       › Safe graphics, desktop/startup_watch.py); a browser has no switch. */
    async function safeGraphics() {
      const ask = win.pywebview?.api?.graphics_settings;
      if (typeof ask !== 'function') return false;
      const answer = await Promise.race([Promise.resolve().then(() => ask()).catch(() => null),
        new Promise(resolve => win.setTimeout(() => resolve(null), 1500))]);
      return Boolean(answer?.safe);
    }
    async function showRing(world) {
      if (!(world?.ring || world?.torus) || html.getAttribute('data-title-shape') !== 'plate') { dropRing(); return; }
      if (ring && ringFor === world.id) { ring.resume(); return; }
      dropRing();
      const asked = ringAsked;
      const Ring = win.CartoVoxTitleRing;
      if (reduced() || !Ring || typeof win.WebGL2RenderingContext !== 'function') {
        if (!reduced()) holdArtwork();
        settleRing('sheet');
        return;
      }
      if (await safeGraphics()) {
        if (asked === ringAsked && title.isShown() && title.world()?.id === world.id) {
          holdArtwork();
          settleRing('sheet');
        }
        return;
      }
      if (asked !== ringAsked || !title.isShown() || title.world()?.id !== world.id) return;
      // A canvas keeps the one context it was ever given, lost or refused:
      // each band is drawn on a fresh one.
      const used = doc.getElementById('title-ring-canvas');
      const canvas = used?.cloneNode?.(false) || null;
      if (canvas) used.replaceWith(canvas);
      const isSystem = Boolean((world.ringSystem?.rings?.length >= 2 || world.ringSystem?.planet)
        && typeof Ring.createSystem === 'function');
      if (isSystem) {
        const made = canvas && Ring.createSystem(canvas, {
          ringSystem: world.ringSystem,
          handAngle: () => angle,
          fps: lightweight(win) ? 30 : 60,
          software: softwareRenderer,
          visible: () => title.isShown() && !reduced(),
          onFirstFrame: () => {
            if (ring !== made) return;
            screen.classList.add('has-ring');
            screen.dataset.titleRingCount = String(world.ringSystem.rings.length);
            settleRing('band');
            applyRestingHighlight();
          },
          onLost: () => { if (ring === made) { dropRing(); settleRing('sheet'); } },
        });
        if (!made) { holdArtwork(); settleRing('sheet'); return; }
        ring = made;
        ringFor = world.id;
        let loadedAny = false;
        let pending = world.ringSystem.rings.length;
        world.ringSystem.rings.forEach(entry => {
          const urls = [entry.sheet, entry.sheetFallback].filter(Boolean);
          firstImage(urls, '').then(image => {
            if (ring !== made) return;
            loadedAny = true;
            made.setRingTexture(entry.id, image);
            const sharp = ringTexture(world, image.naturalWidth, entry.id);
            if (!sharp) return;
            firstImage([sharp], '').then(better => {
              if (ring === made) made.setRingTexture(entry.id, better);
            }).catch(() => { /* base sheet stays */ });
          }).catch(() => {}).finally(() => {
            pending -= 1;
            if (pending === 0 && !loadedAny && ring === made) {
              dropRing();
              settleRing('sheet');
            }
          });
        });
        if (world.ringSystem.planet && typeof made.setPlanetTexture === 'function') {
          const pUrls = [world.ringSystem.planet.sheet, world.ringSystem.planet.sheetFallback].filter(Boolean);
          firstImage(pUrls, '').then(image => {
            if (ring === made) made.setPlanetTexture(image);
          }).catch(() => { /* planet keeps base shading */ });
        }
        return;
      }
      const made = canvas && Ring.create(canvas, {
        aspect: world.ringAspect, torus: world.torus, handAngle: () => angle,
        fps: lightweight(win) ? 30 : 60,
        software: softwareRenderer,
        visible: () => title.isShown() && !reduced(),
        onFirstFrame: () => {
          if (ring !== made) return;
          screen.classList.add('has-ring');
          screen.dataset.titleRingCount = '1';
          settleRing('band');
        },
        onLost: () => { if (ring === made) { dropRing(); settleRing('sheet'); } },
      });
      if (!made) { holdArtwork(); settleRing('sheet'); return; }
      ring = made;
      ringFor = world.id;
      // The sheet the plate shows first, then the sharper picture for this
      // screen; never the example globe's texture.
      const sheets = [world.sheet, world.sheetFallback].filter(Boolean);
      firstImage(sheets, '').then(image => {
        if (ring !== made) return;
        made.setTexture(image);
        const sharp = ringTexture(world, image.naturalWidth);
        if (!sharp) return;
        firstImage([sharp], '').then(better => { if (ring === made) made.setTexture(better); })
          .catch(() => { /* the sheet stays */ });
      }).catch(() => { if (ring === made) { dropRing(); settleRing('sheet'); } });
    }
    /* The ring's sharper texture, or '' when the sheet will do: its map
       runs once round the band, so about twice the box's width shows. */
    function ringTexture(world, shown, ringId = '') {
      const device = win.screen || {};
      const size = ringTextureSize(Math.max(device.width || 0, win.innerWidth || 0),
        Math.max(device.height || 0, win.innerHeight || 0), win.devicePixelRatio, shown);
      const chosen = ringId || world?.ringSystem?.primary_ring_id || '';
      const ringPart = chosen ? `&ring=${encodeURIComponent(chosen)}` : '';
      return size && world?.id ? `/api/worlds/${encodeURIComponent(world.id)}/title-picture?size=${size}${ringPart}` : '';
    }
    win.addEventListener?.('atlas:interface-language-changed', () => {
      describePreview();
      syncDiveTarget();
    });
    win.addEventListener?.('atlas:preferences-changed', () => {
      describePreview();
      // Motion turned down while it turns: the still sheet; turned up: the band.
      if (reduced()) {
        dropZoom();
        if (globe) globe.isRotating = false;
        if (ring) { dropRing(); settleRing('sheet'); }
      } else if (title.isShown()) {
        if (globe && !screen.classList.contains('is-world-still')) globe.isRotating = !zoomSession?.progress();
        showWorld(title.world());
      }
    });

    /* The title's planet is a clean ball with a breath of air at its limb:
       the World map's shell at full strength read as a glow round it, and
       on paper as a smudge. Paper themes keep a trace. The sun's sharp
       point in the sea goes too (its soft sheen stays): at the title's size
       it read as a stray white dot on the ocean. */
    function thinAir() {
      const point = globe?.material?.uniforms?.sunPoint;
      if (point) point.value = 0;
      const air = globe?.atmosphere?.material?.uniforms?.strength;
      if (!air) return;
      air.value = String(html.style.colorScheme || '').includes('light') ? 0.18 : 0.32;
    }
    win.addEventListener?.('atlas:preferences-changed', thinAir);

    /* --- parallax --------------------------------------------------------- */
    /* Three depths, each moved by its own transform (title-screen.css eases
       it): the stars least, the sky more, the planet most. Set on those
       three layers alone, not as custom properties on the screen, which
       every element under it inherited, so each pointer move restyled the
       whole menu. A move smaller than PARALLAX_STEP (under a quarter of a
       pixel on the planet) changes nothing and is not written. */
    const layers = PARALLAX.map(([selector, x, y, base]) => [screen.querySelector?.(selector), x, y, base])
      .filter(([layer]) => layer?.style);
    let frame = 0;
    let leaned = { x: 0, y: 0 };
    screen.addEventListener('pointerleave', () => globe?.setParallax?.(0, 0));
    screen.addEventListener('pointermove', event => {
      if (reduced() || frame || screen.classList.contains('is-world-still') || screen.classList.contains('is-zooming')) return;
      frame = win.requestAnimationFrame(() => {
        frame = 0;
        const box = screen.getBoundingClientRect();
        if (!box.width || !box.height) return;
        const px = Number(((event.clientX - box.left) / box.width * 2 - 1).toFixed(3));
        const py = Number(((event.clientY - box.top) / box.height * 2 - 1).toFixed(3));
        if (Math.abs(px - leaned.x) + Math.abs(py - leaned.y) < PARALLAX_STEP) return;
        leaned = { x: px, y: py };
        layers.forEach(([layer, x, y, base]) => {
          layer.style.transform = parallaxTransform(px, py, x, y, base);
        });
        // The planet leans a little toward the pointer, as the map drifts.
        globe?.setParallax?.(px, py, 0.05);
      });
    });

    /* --- sounds: soft, short, and only when asked for --------------------- */
    function sound(kind) {
      const workspace = title.preferences()?.workspace;
      if (!workspace?.titleSounds || workspace.sounds === false) return;
      const Audio = win.AudioContext || win.webkitAudioContext;
      if (!Audio) return;
      audio = audio || new Audio();
      if (audio.state === 'suspended') audio.resume().catch(() => {});
      const now = audio.currentTime;
      const tone = (frequency, start, length, peak) => {
        const oscillator = audio.createOscillator();
        const gain = audio.createGain();
        oscillator.type = 'sine';
        oscillator.frequency.value = frequency;
        gain.gain.setValueAtTime(0.0001, now + start);
        gain.gain.exponentialRampToValueAtTime(peak, now + start + 0.012);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + start + length);
        oscillator.connect(gain).connect(audio.destination);
        oscillator.start(now + start);
        oscillator.stop(now + start + length + 0.02);
      };
      if (kind === 'move') tone(740, 0, 0.07, 0.02);
      else {
        tone(523.25, 0, 0.2, 0.035);
        tone(783.99, 0.07, 0.26, 0.03);
      }
    }

    /* --- a gamepad: the d-pad or left stick moves, A opens, B is Library -- */
    let polling = 0;
    let held = { direction: 0, at: 0 };
    const pressed = {};
    function edge(name, down, act) {
      if (down && !pressed[name]) act();
      pressed[name] = down;
    }
    function poll() {
      polling = 0;
      if (!title.isShown()) return;
      const pad = [...(win.navigator.getGamepads?.() || [])].find(Boolean);
      if (!pad) return;
      const button = index => Boolean(pad.buttons[index]?.pressed);
      const axis = pad.axes[1] || 0;
      const direction = button(12) || axis < -0.5 ? -1 : (button(13) || axis > 0.5 ? 1 : 0);
      const now = win.performance.now();
      if (!direction) held = { direction: 0, at: 0 };
      else if (direction !== held.direction || now >= held.at) {
        // A held direction repeats, after a pause, like a keyboard's.
        held = { direction, at: now + (direction === held.direction ? 150 : 400) };
        title.move(direction);
      }
      edge('open', button(0) || button(9), () => title.activate());
      edge('back', button(1), () => title.library());
      polling = win.requestAnimationFrame(poll);
    }
    const listen = () => { if (!polling) polling = win.requestAnimationFrame(poll); };
    win.addEventListener('gamepadconnected', listen);
    if ([...(win.navigator.getGamepads?.() || [])].some(Boolean)) listen();

    /* --- tips, and what is new in this release ---------------------------- */
    /* A chip, closed until asked for: the line of tips used to run along
       the foot under the planet, changing every few seconds, and covered
       the screen it was meant to decorate. Opened, it shows one tip at a
       time and moves on slowly; closed again, it stays closed next time. */
    const tip = doc.getElementById('title-tip');
    const line = doc.getElementById('title-tip-line');
    const toggle = doc.getElementById('title-tip-toggle');
    let tips = TIPS.map(text => ({ kind: t('Tip'), text: t(text) }));
    let shownTip = -1;
    let paused = false;
    const storage = context.storage === undefined ? safeStorage(win) : context.storage;
    let tipsOpen = readTipsOpen(storage);

    function nextTip() {
      if (!tips.length) return;
      shownTip = (shownTip + 1) % tips.length;
      doc.getElementById('title-tip-kind').textContent = tips[shownTip].kind;
      doc.getElementById('title-tip-text').textContent = tips[shownTip].text;
      line?.classList.remove('is-changing');
      void line?.offsetWidth;
      line?.classList.add('is-changing');
    }
    function setTipsOpen(open, remember = true) {
      tipsOpen = Boolean(open);
      if (line) line.hidden = !tipsOpen;
      toggle?.setAttribute('aria-expanded', String(tipsOpen));
      tip?.classList.toggle('is-open', tipsOpen);
      if (tipsOpen && shownTip < 0) nextTip();
      if (remember) writeTipsOpen(storage, tipsOpen);
    }
    toggle?.addEventListener('click', () => setTipsOpen(!tipsOpen));
    doc.getElementById('title-tip-next')?.addEventListener('click', nextTip);
    doc.getElementById('title-tip-hide')?.addEventListener('click', () => {
      setTipsOpen(false);
      toggle?.focus();
    });
    tip?.addEventListener('pointerenter', () => { paused = true; });
    tip?.addEventListener('pointerleave', () => { paused = false; });
    let timer = 0;
    function turnTips() {
      win.clearInterval(timer);
      timer = win.setInterval(() => {
        if (!title.isShown()) win.clearInterval(timer);
        else if (tipsOpen && !paused && !reduced() && !tip.contains(doc.activeElement)) nextTip();
      }, TIP_MS);
    }
    turnTips();

    fetchJson('/api/release-notes').then(notes => {
      if (!notes) return;
      const release = (notes.releases || []).find(note => note.version === notes.current_version)
        || (notes.releases || [])[0];
      const label = notes.current_label || release?.label || '';
      doc.getElementById('title-version').textContent = versionLine(label, notes.current_version);
      // The pill names the running release, as the version beside it does
      // (it said "1.0" beside "CartoVox 1.0.2"). Spoken through t() and
      // marked live, so a language change says it again with the number.
      const pill = doc.querySelector('.title-chip-new');
      const version = String(notes.current_version || '').replace(/(\.0+)+$/, '');
      if (pill && version) {
        pill.removeAttribute('data-i18n');
        pill.setAttribute('data-i18n-live', '');
        pill.textContent = globalThis.AtlasInterfaceLanguage?.t('What’s new in {version}', { version })
          ?? `What’s new in ${version}`;
      }
      // The notes are written in English: an English reader gets them among
      // the tips; any other reader keeps the tips in their own language.
      if (!release || !String(html.lang || 'en').startsWith('en')) return;
      const kind = t('New in {release}', { release: release.label || label });
      const news = releaseLines(release.body).sort(() => Math.random() - 0.5).slice(0, 6)
        .map(text => ({ kind, text }));
      const mixed = [];
      for (let index = 0; index < Math.max(news.length, tips.length); index += 1) {
        if (news[index]) mixed.push(news[index]);
        if (tips[index]) mixed.push(tips[index]);
      }
      tips = mixed;
    }).catch(() => {}).finally(() => {
      if (tip) tip.hidden = false;
      setTipsOpen(tipsOpen, false);
    });

    /* --- the menu's own events -------------------------------------------- */
    title.on((type, detail) => {
      if (type === 'world') showWorld(detail); else if (type === 'move' || type === 'activate') sound(type);
      else if (type === 'leave') {
        dropZoom();
        stopThrow();
        win.clearInterval(timer);
        // The planet's graphics memory goes with it.
        win.clearTimeout(disposing);
        disposing = win.setTimeout(() => { dispose(); dropRing(); }, 400);
      } else if (type === 'show') {
        // Opened again over the running app (the rail's logo): the tips
        // turn again; the planet came back with the 'world' just before.
        win.clearTimeout(disposing);
        ring?.resume();
        turnTips();
      }
    });
    /* Load the travel camera on demand. Declining travel leaves the
       current title renderer in charge of its picture and input. */
    let zoomSession = null;
    let starting = null;
    let heldStill = false;
    function dropZoom() {
      starting = null;
      heldStill = false;
      zoomSession?.dispose();
      zoomSession = null;
      ring?.hold?.(false);
    }

    async function startZoom(world) {
      if (reduced()) return;
      if (await safeGraphics() || typeof win.WebGL2RenderingContext !== 'function') return null;
      await title.ensureScripts?.('title-zoom');
      if (world.id !== title.world()?.id || !title.isShown() || reduced() || softwareGlobe) return null;
      const Zoom = win.CartoVoxTitleZoom;
      const used = doc.getElementById('title-zoom-canvas');
      used.replaceWith(used.cloneNode(false));
      return Zoom.attach({
        adapter: Zoom.adapterFor(world), document: doc, window: win, planet: preview, screen, world,
        facing() {
          const north = globe?.sphere && new win.THREE.Vector3(0, 1, 0).applyQuaternion(globe.sphere.quaternion);
          const hit = pointerAim;
          pointerAim = null;
          const base = { ...globe?._sphereCentre?.(), roll: north ? Math.atan2(-north.x, north.y) : 0,
            angle: ring?.angle?.() ?? angle, day: ring?.day?.() ?? 0 };
          if (!isPlanetRing(world)) return base;
          const targetBody = hit?.targetBody || diveTarget;
          const ringId = hit?.ringId || (targetBody === 'planet' ? 'planet' : (world.ringSystem.rings[0]?.id || 'ring-1'));
          return {
            ...base,
            targetBody,
            ringId,
            ...(hit?.isPlanet ? { lat: hit.lat, lon: hit.lon } : {}),
            ...(hit && !hit.isPlanet ? { share: { fx: hit.fx, fy: hit.fy } } : {}),
          };
        },
        software: softwareRenderer,
        onContextLost() { dropZoom(); heldStill = true; holdArtwork(); },
        ensure: group => title.ensureScripts?.(group),
        openAt: (picked, spot) => title.openAt(picked, spot),
        onActive(active) {
          ring?.hold?.(active);
          if (active) stopThrow();
          if (globe) globe.isRotating = !active && !reduced();
        },
      });
    }

    async function input(action, value) {
      const world = title.world();
      if (!world?.id || !title.isShown()) return;
      if (!zoomSession && !heldStill && !reduced()) {
        const pending = starting || (starting = startZoom(world));
        let session;
        try { session = await pending; }
        catch (_error) {
          if (starting === pending) starting = null;
          const status = doc.getElementById('title-zoom-status');
          if (status) status.textContent = t('Could not load this workspace. Open it again to retry.');
          screen.classList.add('has-zoom-error');
          return;
        }
        if (starting !== pending || world.id !== title.world()?.id || !title.isShown()) return;
        zoomSession = session;
        heldStill = !session;
        if (heldStill) holdArtwork();
      }
      if (zoomSession) {
        if (action !== 'openAt' && doc.activeElement !== preview) preview.focus({ preventScroll: true });
        zoomSession[action](value);
      }
      else if (action === 'openAt' && !value) {
        if (isPlanetRing(world)) {
          title.openAt(world, defaultPlanetRingSpot(world));
        } else {
          title.openAt(world, world.shape === 'globe' ? globe?._sphereCentre?.() || { lat: 0, lon: -90 } : { fx: 0.5, fy: 0.5 });
        }
      }
    }

    const overWorld = event => preview.contains(event.target) || zoomSession?.overGround(event);
    screen.addEventListener('wheel', event => {
      const world = title.world();
      if (!overWorld(event) || !world?.id || reduced() || heldStill || !event.deltaY) return;
      event.preventDefault();
      if (isPlanetRing(world) && event.deltaY < 0 && (!zoomSession || zoomSession.progress() <= 0.001)) {
        const hit = pickRestingPlanetRing(world, event);
        if (hit) {
          setDiveTarget(hit.targetBody);
          pointerAim = hit;
        } else {
          pointerAim = null;
        }
      }
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? preview.clientHeight : 1;
      input('wheel', event.deltaY * unit);
    }, { passive: false });

    const points = new Map();
    let tap = null;
    // Match the title globe's three-pixel arcball drag threshold.
    const atTap = event => tap && Math.hypot(event.clientX - tap.clientX, event.clientY - tap.clientY) <= 3;
    const distance = () => {
      const [a, b] = points.values();
      return points.size === 2 && a.touch && b.touch ? Math.hypot(a.x - b.x, a.y - b.y) : 0;
    };
    function stillSpot(event) {
      const world = title.world();
      if (!world || zoomSession?.progress()) return null;
      if (screen.classList.contains('has-ring')) {
        if (isPlanetRing(world)) return pickRestingPlanetRing(world, event) || defaultPlanetRingSpot(world);
        return null;
      }
      if (globe?.sphere && screen.classList.contains('has-globe')) {
        const rect = globe.renderer.domElement.getBoundingClientRect();
        const ray = new win.THREE.Raycaster();
        ray.setFromCamera({ x: 2 * (event.clientX - rect.left) / rect.width - 1,
          y: 1 - 2 * (event.clientY - rect.top) / rect.height }, globe.camera);
        const hit = ray.intersectObject(globe.sphere, false)[0]?.uv;
        return hit ? { lat: 180 * hit.y - 90, lon: 360 * hit.x - 180 } : null;
      }
      const face = event.target.closest?.('.title-sheet-face');
      if (face && face.clientWidth && face.clientHeight) {
        if (isPlanetRing(world)) {
          if (diveTarget === 'planet') {
            const u = event.offsetX / face.clientWidth;
            const v = event.offsetY / face.clientHeight;
            return { lat: Math.max(-75, Math.min(75, 90 - 180 * v)), lon: 360 * u - 180, ringId: 'planet', isPlanet: true };
          }
          const ringId = world.ringSystem.primary_ring_id || world.ringSystem.rings[0]?.id || 'ring-1';
          return { fx: event.offsetX / face.clientWidth, fy: event.offsetY / face.clientHeight, ringId, isPlanet: false };
        }
        // offsetX/Y are in the face's own CSS coordinates, before the
        // sheet's tilt, turn and perspective. A disc card extends past its rim.
        const rim = world.shape === 'disc' ? world.discRim || 1 : 1;
        return { fx: 0.5 + (event.offsetX / face.clientWidth - 0.5) * rim,
          fy: 0.5 + (event.offsetY / face.clientHeight - 0.5) * rim };
      }
      const still = world.shape === 'globe' && preview.querySelector('.title-planet-still');
      if (still && !screen.classList.contains('has-globe')) {
        const rect = still.getBoundingClientRect();
        const u = (event.clientX - rect.left) / rect.width;
        const v = (event.clientY - rect.top) / rect.height;
        if (!(Math.hypot(u - 0.5, v - 0.5) <= 0.5)) return null;
        return { lat: 90 - 180 * v, lon: 180 * u - 180 };
      }
      return null;
    }
    screen.addEventListener('pointerdown', event => {
      if (!overWorld(event) || event.button !== 0) return;
      points.set(event.pointerId, { x: event.clientX, y: event.clientY, touch: event.pointerType === 'touch' });
      // Capture the pressed face before pointer capture retargets release.
      // Raycast only once the gesture has qualified as a click.
      tap = points.size === 1 ? { clientX: event.clientX, clientY: event.clientY, target: event.target,
        offsetX: event.offsetX, offsetY: event.offsetY } : null;
    }, true);
    screen.addEventListener('pointermove', event => {
      if (!points.has(event.pointerId)) return;
      if (!atTap(event)) tap = null;
      const previous = distance();
      const point = points.get(event.pointerId);
      point.x = event.clientX;
      point.y = event.clientY;
      const next = distance();
      if (previous && next) {
        stopThrow();
        event.stopPropagation();
        input('pinch', next / previous);
      }
    }, true);
    screen.addEventListener('pointerup', event => {
      if (points.delete(event.pointerId) && atTap(event)) {
        const spot = stillSpot(tap);
        if (spot) title.openAt(title.world(), spot);
        else input('openAt', event);
      }
      tap = null;
    }, true);
    const cancel = event => { points.delete(event.pointerId); tap = null; };
    screen.addEventListener('pointercancel', cancel);
    screen.addEventListener('lostpointercapture', cancel);
    screen.addEventListener('click', event => {
      if (!preview.contains(event.target) && zoomSession?.overGround(event)) {
        event.preventDefault();
        event.stopPropagation();
      }
    }, true);
    preview.addEventListener('pointermove', event => {
      if (drag || screen.classList.contains('is-zooming') || !isPlanetRing(title.world()) || !ring?.setHighlight) return;
      applyRestingHighlight(pickRestingPlanetRing(title.world(), event));
    });
    preview.addEventListener('pointerleave', () => { applyRestingHighlight(); });
    [divePlanetBtn, diveRingBtn].filter(Boolean).forEach(btn => {
      btn.addEventListener('click', () => {
        setDiveTarget(btn.dataset.diveTarget, { announce: true });
      });
      btn.addEventListener('keydown', event => {
        if (event.altKey || event.ctrlKey || event.metaKey) return;
        if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
          const next = btn === divePlanetBtn ? diveRingBtn : divePlanetBtn;
          if (!next) return;
          setDiveTarget(next.dataset.diveTarget, { announce: true });
          next.focus?.({ preventScroll: true });
          event.preventDefault();
          event.stopPropagation();
        } else if (['+', '='].includes(event.key)) {
          setDiveTarget(btn.dataset.diveTarget);
          input('wheel', -150);
          event.preventDefault();
          event.stopPropagation();
        }
      });
    });
    preview.addEventListener('keydown', event => {
      if (event.altKey || event.ctrlKey || event.metaKey) return;
      if ((event.key === 'ArrowLeft' || event.key === 'ArrowRight')
          && isPlanetRing(title.world()) && !screen.classList.contains('is-zooming')) {
        setDiveTarget(diveTarget === 'planet' ? 'ring' : 'planet', { announce: true });
      }
      else if (['+', '=', '-', '−'].includes(event.key)) input('wheel', ['-', '−'].includes(event.key) ? 150 : -150);
      else if (event.key === 'Enter' || event.key === ' ') input('openAt', null);
      else return;
      event.preventDefault();
      event.stopPropagation();
    });

    showWorld(title.world());
  }

  return { attach, coast, releaseLines, versionLine, textureSize, ringTextureSize, parallaxTransform, softwareRenderer,
    TEXTURE_SIZES, RING_SIZES, TIPS, TIPS_KEY, PARALLAX, PARALLAX_STEP };
}));

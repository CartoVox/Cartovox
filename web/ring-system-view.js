/* Interactive 3D Ring System View (K10b).

   When a multi-ring system world (2-5 concentric rings round one star) opens
   in the World workspace, this surface lands by default unless the author
   turned off "Open on System view" for that world. Single rings, flat worlds,
   doughnuts, discs, regions and planets never open it and keep their existing
   home-map default.

   Features:
     - All rings nested round the central/orbital star at true relative radii,
       widths, tilts and ascending nodes, each spinning at its own ring spin
       period and precessing on the gimbal ladder (web/ring-system-math.js);
     - Real-time analytical K11b eclipse shadows and per-ring built map
       textures with close-approach tile-LOD overlay (web/ring-system-gl.js);
     - Orbit / zoom / pan by mouse, touchpad (two-finger scroll and pinch,
       matching commit 7acec2ac6's normalized scroll feel) and keyboard;
     - Hover any ring for its name, radius, width, plane tilt and day length;
     - Click any ring to descend along K10a's approach path
       into that ring's World map or Explore
       in 3D; Esc returns to the System view;
     - Play / pause, speed (real, 1 day/s, 1 year/s), syzygy-period scrubber
       showing the date in the world's own calendar;
     - Per-world "Open on System view" preference in localStorage
       (`cartovox.ringSystemDefaultView.v1`). */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory(
    root.CartoVoxRingSystemMath,
    root.CartoVoxRingSystemGL,
  ));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRingSystemView = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (M, GL) {
  'use strict';
  const DEFAULT_VIEW_KEY = 'cartovox.ringSystemDefaultView.v1';
  const SPEED_DAYS_PER_SEC = Object.freeze({
    real: 1 / 86400,
    day: 1,
    year: 365.25,
  });
  const ROLE_WORDS = Object.freeze({
    primary: 'Primary',
    inner: 'Inner',
    middle: 'Middle',
    outer: 'Outer',
  });
  const DEFAULT_CAMERA = Object.freeze({
    yaw: -0.45,
    pitch: 0.52,
    distance: 3.4,
    target: Object.freeze([0, 0, 0]),
    fov: 0.58,
  });
  const MIN_DISTANCE = 0.28;
  const MAX_DISTANCE = 10.5;
  const CLICK_SLOP_PX = 6;
  const ZOOM_DURATION_MS = 380;

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => Number(number).toLocaleString('en-US', given)))(value, options);

  function safeStorage(win) {
    try { return win?.localStorage || null; } catch (_err) { return null; }
  }

  /* Written without optional chaining on the receiver for tests/test_app_settings.py. */
  function readDefaultMap(storage) {
    if (!storage) return {};
    try {
      const raw = storage.getItem(DEFAULT_VIEW_KEY);
      if (!raw) return {};
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
    } catch (_err) {
      return {};
    }
  }

  function writeDefaultMap(storage, map) {
    if (!storage) return;
    try {
      const keys = Object.keys(map || {});
      if (keys.length) storage.setItem(DEFAULT_VIEW_KEY, JSON.stringify(map));
      else storage.removeItem(DEFAULT_VIEW_KEY);
    } catch (_err) { /* private browsing */ }
  }

  /* True unless the author explicitly turned off System-view-on-open for `worldId`. */
  function isDefaultOpen(worldId, storage = safeStorage(globalThis)) {
    if (!worldId) return true;
    const map = readDefaultMap(storage);
    return map[String(worldId)] !== false;
  }

  function setDefaultOpen(worldId, enabled, storage = safeStorage(globalThis)) {
    if (!worldId) return;
    const map = readDefaultMap(storage);
    if (enabled) delete map[String(worldId)];
    else map[String(worldId)] = false;
    writeDefaultMap(storage, map);
  }

  function renameDefaultOpen(fromId, toId, storage = safeStorage(globalThis)) {
    if (!fromId || !toId || fromId === toId) return;
    const map = readDefaultMap(storage);
    if (Object.prototype.hasOwnProperty.call(map, fromId)) {
      map[toId] = map[fromId];
      delete map[fromId];
      writeDefaultMap(storage, map);
    }
  }

  function orbitEye(cam) {
    const cp = Math.cos(cam.pitch);
    const sp = Math.sin(cam.pitch);
    const cy = Math.cos(cam.yaw);
    const sy = Math.sin(cam.yaw);
    return [
      cam.target[0] + cam.distance * cp * sy,
      cam.target[1] + cam.distance * sp,
      cam.target[2] + cam.distance * cp * cy,
    ];
  }

  function create(doc, win) {
    const el = id => doc.getElementById(id);
    const storage = safeStorage(win);
    const reduced = () => doc.documentElement?.getAttribute?.('data-motion') === 'reduced'
      || Boolean(win.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);

    let world = null;
    let system = null;
    let prepared = null;
    let calendarData = null;
    let calendarWorldId = '';
    let renderer = null;
    let visible = false;
    let returnedFromSystem = false;
    let cardShownOverSystem = false;

    let day = 0;
    let playing = false;
    let speedKey = 'day';
    let eclipsesEnabled = true;
    let hovered = null;
    let focusedRingIndex = -1;
    let lastStates = [];
    let camera = {
      yaw: DEFAULT_CAMERA.yaw,
      pitch: DEFAULT_CAMERA.pitch,
      distance: DEFAULT_CAMERA.distance,
      target: [...DEFAULT_CAMERA.target],
      fov: DEFAULT_CAMERA.fov,
    };
    let zoomAnim = null;
    let rafId = 0;
    let lastTickMs = 0;
    let dateShownAt = 0;
    let lastDrawMs = -Infinity;
    let dirty = true;
    let tileInFlightKey = '';
    let textureGen = 0;
    let resizeObserver = null;

    const isTabActive = () => {
      const studio = el('tab-studio');
      return Boolean(!studio || studio.classList.contains('active'));
    };

    const canAnimate = () => visible && !doc.hidden && isTabActive();

    function formatDistance(km) {
      const units = win.AtlasUnits;
      if (units?.format) return units.format('distance-km', km, { digits: km < 100 ? 1 : 0 });
      return t('{km} km', { km: localeNumber(Math.round(km)) });
    }

    function formatHours(hours) {
      return t('{hours} h', { hours: localeNumber(Number(hours) || 0, { minimumFractionDigits: 1, maximumFractionDigits: 2 }) });
    }

    function speedDaysPerSec() {
      if (speedKey === 'year') {
        const y = Number(calendarData?.world_calendar?.year?.days) || Number(calendarData?.year?.days);
        return y > 0 ? y : SPEED_DAYS_PER_SEC.year;
      }
      return SPEED_DAYS_PER_SEC[speedKey] || SPEED_DAYS_PER_SEC.day;
    }

    function yearDays() {
      return Number(prepared?.clock?.syzygy_days) || M?.DEFAULT_SYZYGY_DAYS || 360;
    }

    async function safeGraphics() {
      try {
        const answer = await win.pywebview?.api?.graphics_settings?.();
        return Boolean(answer?.safe);
      } catch (_err) {
        return false;
      }
    }

    function setNotice(text = '') {
      const box = el('ring-system-notice');
      if (!box) return;
      box.textContent = text;
      box.hidden = !text;
    }

    function syncDefaultCheckboxes() {
      const checked = world?.id ? isDefaultOpen(world.id, storage) : true;
      for (const id of ['rsv-default-open', 'flat-card-system-default']) {
        const box = el(id);
        if (box) box.checked = checked;
      }
    }

    function syncControlsUI() {
      const playBtn = el('rsv-play');
      if (playBtn) {
        playBtn.setAttribute('aria-pressed', String(playing));
        const label = playing ? 'Pause' : 'Play';
        playBtn.dataset.i18n = label;
        playBtn.textContent = t(label);
      }
      const speedSel = el('rsv-speed');
      if (speedSel && speedSel.value !== speedKey) speedSel.value = speedKey;
      const eclBox = el('rsv-eclipses');
      if (eclBox) {
        const hasEclipses = Boolean(prepared && prepared.star.light_source !== 'distributed');
        const eclWrap = eclBox.closest('label');
        if (eclWrap) eclWrap.hidden = !hasEclipses;
        eclBox.checked = eclipsesEnabled;
      }
      const toggleBtn = el('btn-ring-system-view');
      if (toggleBtn) {
        toggleBtn.setAttribute('aria-pressed', String(visible));
        toggleBtn.dataset.tip = visible
          ? t("Open a band to use the map tools and change the map’s appearance.")
          : t('Show all rings turning together in the 3D System view');
      }
      syncDefaultCheckboxes();
      syncDateUI();
    }

    function syncDateUI() {
      if (!prepared || !M) return;
      const period = yearDays();
      const scrubber = el('rsv-scrubber');
      if (scrubber && doc.activeElement !== scrubber) {
        const norm = ((day % period) + period) % period / period;
        const value = String(Math.round(norm * 1000));
        if (scrubber.value !== value) scrubber.value = value;
      }
      const dateEl = el('rsv-date');
      if (dateEl) {
        const fmt = M.formatSystemDate(day, calendarData, period, t);
        const text = fmt.atSyzygy ? `${fmt.text} · ${t('Syzygy')}` : fmt.text;
        // Written only when it reads differently: playing, this ran every
        // frame, and each write restyled the page and woke every observer.
        if (dateEl.textContent !== text) {
          dateEl.textContent = text;
          dateEl.dataset.day = String(Number(day).toFixed(3));
        }
      }
    }

    function hideTooltip() {
      const tip = el('ring-system-tooltip');
      if (tip) tip.hidden = true;
    }

    function renderTooltip(hit, clientX, clientY) {
      const tip = el('ring-system-tooltip');
      const host = el('ring-system-view');
      if (!tip || !host) return;
      if (!hit) {
        tip.hidden = true;
        return;
      }
      const titleEl = tip.querySelector('[data-rsv-tip="name"]');
      const metaEl = tip.querySelector('[data-rsv-tip="meta"]');
      const hintEl = tip.querySelector('[data-rsv-tip="hint"]');
      if (hit.isPlanet && prepared?.planet) {
        const pl = prepared.planet;
        if (titleEl) titleEl.textContent = `${pl.name} · ${t('Planet')}`;
        if (metaEl) {
          metaEl.textContent = t('Radius {radius} km · Gravity {g} m/s² · Tilt {tilt}°', {
            radius: localeNumber(Math.round(pl.radius_km)),
            g: localeNumber(pl.gravity, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
            tilt: localeNumber(pl.axial_tilt_deg, { minimumFractionDigits: 1, maximumFractionDigits: 1 }),
          });
        }
      } else {
        const ring = hit.ring;
        const roleWord = ring.role ? t(ROLE_WORDS[ring.role] || ring.role) : '';
        const heading = roleWord ? `${ring.name} · ${roleWord}` : ring.name;
        if (titleEl) titleEl.textContent = heading;
        if (metaEl) {
          const tiltText = localeNumber(ring.plane.tilt_deg, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
          metaEl.textContent = t('Radius {radius} · Width {width} · Tilt {tilt}° · Day {day}', {
            radius: formatDistance(ring.radius_km),
            width: formatDistance(ring.width_km),
            tilt: tiltText,
            day: formatHours(ring.spin.hours),
          });
        }
      }
      if (hintEl) hintEl.textContent = t('Click to open map');
      tip.hidden = false;

      const box = host.getBoundingClientRect();
      const tw = tip.offsetWidth || 240;
      const th = tip.offsetHeight || 64;
      const pad = 12;
      let left = (clientX - box.left) + 16;
      let top = (clientY - box.top) - th - 12;
      if (left + tw + pad > box.width) left = Math.max(pad, (clientX - box.left) - tw - 16);
      if (top < pad) top = Math.min(box.height - th - pad, (clientY - box.top) + 18);
      tip.style.left = `${Math.round(Math.max(pad, left))}px`;
      tip.style.top = `${Math.round(Math.max(pad, top))}px`;
    }

    function requestDraw() {
      dirty = true;
      if (!canAnimate() || rafId) return;
      rafId = win.requestAnimationFrame(loop);
    }

    function stopLoop() {
      if (rafId) {
        win.cancelAnimationFrame(rafId);
        rafId = 0;
      }
      lastTickMs = 0;
    }

    function loadCalendar(worldId) {
      if (!worldId || calendarWorldId === worldId) return;
      calendarWorldId = worldId;
      calendarData = null;
      win.fetch(`/api/worlds/${encodeURIComponent(worldId)}/calendars`)
        .then(r => (r.ok ? r.json() : null))
        .then(data => {
          if (calendarWorldId !== worldId) return;
          if (data) {
            calendarData = data;
            syncDateUI();
            return;
          }
          return win.fetch(`/api/worlds/${encodeURIComponent(worldId)}/calendar`)
            .then(r => (r.ok ? r.json() : null))
            .then(cal => {
              if (calendarWorldId === worldId && cal) {
                calendarData = { world_calendar: cal };
                syncDateUI();
              }
            });
        })
        .catch(() => { /* fallback day numbering */ });
    }

    function loadRingTextures(worldId, prep, gen) {
      if (!worldId || !prep || !renderer || renderer.backend !== 'webgl2') return;
      const rev = world?.active_revision ? `&rev=${encodeURIComponent(world.active_revision)}` : '';
      const screenPx = Math.max(win.innerWidth || 0, win.innerHeight || 0) * Math.min(win.devicePixelRatio || 1, 2);
      const sharpSize = screenPx > 1600 ? 2048 : 1600;
      prep.rings.forEach((ring, index) => {
        const url = `/api/worlds/${encodeURIComponent(worldId)}/file/maps/relief.png?ring=${encodeURIComponent(ring.id)}${rev}`;
        const img = new win.Image();
        img.onload = () => {
          if (gen !== textureGen || !renderer) return;
          renderer.setRingTexture(index, img);
          requestDraw();
          // Upgrade asynchronously to sharper title texture on large / Retina displays.
          if (img.naturalWidth < sharpSize && !renderer.software) {
            const hi = new win.Image();
            hi.onload = () => {
              if (gen !== textureGen || !renderer) return;
              renderer.setRingTexture(index, hi);
              requestDraw();
            };
            hi.src = `/api/worlds/${encodeURIComponent(worldId)}/title-picture?size=${sharpSize}&ring=${encodeURIComponent(ring.id)}`;
          }
        };
        img.src = url;
      });
      if (prep.planet && typeof renderer.setPlanetTexture === 'function') {
        const pImg = new win.Image();
        pImg.onload = () => {
          if (gen !== textureGen || !renderer) return;
          renderer.setPlanetTexture(pImg);
          requestDraw();
        };
        pImg.src = `/api/worlds/${encodeURIComponent(worldId)}/title-picture?size=${Math.min(sharpSize, 1600)}&ring=planet${rev}`;
      }
    }

    function requestLodTile(ringIndex, ringId, fx, fy, progress) {
      if (!world?.id || !renderer || renderer.backend !== 'webgl2' || !M?.ringTileForSpot) return;
      const ring = system.rings.find(member => member.id === ringId);
      const tileSpec = M.ringTileForSpot(world.id, ringId, fx, fy, progress, ring?.tile_offsets);
      if (!tileSpec) return;
      const key = `${world.id}:${ringId}:${tileSpec.level}:${tileSpec.x}:${tileSpec.y}`;
      if (key === tileInFlightKey) return;
      tileInFlightKey = key;
      const gen = textureGen;
      const img = new win.Image();
      img.onload = () => {
        if (gen !== textureGen || !renderer) return;
        renderer.setRingTile(ringIndex, img, tileSpec, 1.0);
        requestDraw();
      };
      img.src = tileSpec.url;
    }

    async function mountRenderer() {
      const host = el('ring-system-view');
      if (!host || !prepared || !GL) return;
      disposeRenderer();
      const oldCanvas = el('ring-system-canvas');
      if (!oldCanvas) return;
      const canvas = oldCanvas.cloneNode(false);
      oldCanvas.replaceWith(canvas);
      bindCanvasEvents(canvas);

      const safe = await safeGraphics();
      if (!visible || !prepared) return;
      let made = null;
      if (!safe) {
        made = GL.createWebGL(canvas, {
          prepared,
          allowSoftware: true,
          transparent: false,
          onLost: () => {
            if (!visible || !prepared) return;
            setNotice(t('The 3D view switched to a simplified fallback because the graphics device was lost.'));
            renderer = GL.createCanvas2D(canvas, { prepared });
            requestDraw();
          },
        });
      }
      if (!made) {
        made = GL.createCanvas2D(canvas, { prepared });
        setNotice(safe
          ? t('Safe graphics is on: showing the simplified 3D System view.')
          : t('WebGL 2 is unavailable here: showing the simplified 3D System view.'));
      } else {
        setNotice('');
      }
      renderer = made;
      textureGen += 1;
      loadRingTextures(world?.id, prepared, textureGen);
      requestDraw();
    }

    function disposeRenderer() {
      stopLoop();
      textureGen += 1;
      tileInFlightKey = '';
      if (renderer) {
        renderer.dispose();
        renderer = null;
      }
    }

    function resetCamera() {
      zoomAnim = null;
      camera = {
        yaw: DEFAULT_CAMERA.yaw,
        pitch: DEFAULT_CAMERA.pitch,
        distance: DEFAULT_CAMERA.distance,
        target: [...DEFAULT_CAMERA.target],
        fov: DEFAULT_CAMERA.fov,
      };
      requestDraw();
    }

    function activeCameraVectors() {
      if (zoomAnim && M?.approachCamera) {
        const ringState = lastStates[zoomAnim.ringIndex];
        if (ringState) {
          return M.approachCamera(
            zoomAnim.from,
            ringState,
            zoomAnim.fx,
            zoomAnim.fy,
            zoomAnim.progress,
          );
        }
      }
      return {
        eye: orbitEye(camera),
        target: camera.target,
        up: [0, 1, 0],
      };
    }

    function drawFrame(now) {
      if (!renderer || !prepared || !M) return;
      const period = yearDays();
      if (playing && !zoomAnim) {
        const dt = lastTickMs ? Math.min(0.1, Math.max(0, (now - lastTickMs) / 1000)) : 0;
        day = (day + dt * speedDaysPerSec()) % period;
        // The date and the scrubber, four times a second while it plays:
        // the label reads to the minute, so at a day a second it changed
        // every frame, and each change restyled the page. Pausing writes
        // the exact moment (setPlaying -> syncControlsUI).
        if (!(now - dateShownAt < 250)) {
          dateShownAt = now;
          syncDateUI();
        }
      }
      lastTickMs = now;

      if (zoomAnim) {
        const elapsed = now - zoomAnim.startedAt;
        zoomAnim.progress = Math.min(1, elapsed / zoomAnim.durationMs);
        requestLodTile(zoomAnim.ringIndex, zoomAnim.ringId, zoomAnim.fx, zoomAnim.fy, zoomAnim.progress);
        if (zoomAnim.progress >= 1) {
          const finish = zoomAnim.onComplete;
          zoomAnim = null;
          finish?.();
          return;
        }
      }

      lastStates = M.evaluateSystem(prepared, day, { includeSpin: true });
      const cam = activeCameraVectors();
      const selectedIdx = focusedRingIndex >= 0
        ? focusedRingIndex
        : prepared.rings.findIndex(r => r.id === system?.active_ring_id);
      renderer.render({
        states: lastStates,
        eye: cam.eye,
        target: cam.target,
        up: cam.up,
        fov: camera.fov,
        day,
        hoveredIndex: hovered && !hovered.isPlanet ? hovered.ringIndex : -1,
        planetHovered: Boolean(hovered?.isPlanet),
        selectedIndex: selectedIdx,
        eclipsesEnabled,
        showGuides: Boolean(prepared.clock.precession_enabled),
      });
      dirty = false;
      lastDrawMs = now;
    }

    function loop(now) {
      rafId = 0;
      if (!canAnimate() || !renderer) return;
      const minStep = renderer.maxFps ? (1000 / renderer.maxFps - 2) : 14;
      if (dirty || playing || zoomAnim) {
        if (now - lastDrawMs >= minStep || dirty) {
          drawFrame(now);
        }
      }
      if ((playing || zoomAnim || dirty) && canAnimate()) {
        rafId = win.requestAnimationFrame(loop);
      }
    }

    /* Raycast pointer event against all live rings. */
    function pickAtPointer(event) {
      const canvas = el('ring-system-canvas');
      if (!canvas || !prepared || !lastStates.length || !M) return null;
      const rect = canvas.getBoundingClientRect();
      if (!(rect.width > 0 && rect.height > 0)) return null;
      const ndcX = ((event.clientX - rect.left) / rect.width) * 2 - 1;
      const ndcY = 1 - ((event.clientY - rect.top) / rect.height) * 2;
      const aspect = rect.width / rect.height;
      const effFov = aspect >= 1 ? camera.fov : 2 * Math.atan(Math.tan(camera.fov * 0.5) / Math.max(aspect, 0.25));
      const cam = activeCameraVectors();
      const ray = M.cameraRay(cam.eye, cam.target, cam.up, effFov, aspect, ndcX, ndcY);
      const ringHit = M.pickRing(ray.origin, ray.direction, prepared, lastStates);
      const planetHit = prepared.planet && M.pickPlanet
        ? M.pickPlanet(ray.origin, ray.direction, prepared.planet.unitRadius)
        : null;
      if (planetHit && (!ringHit || planetHit.t < ringHit.t)) return planetHit;
      return ringHit;
    }

    function frameMapAtSpot(fx, fy) {
      const image = el('active-map-img');
      const rect = image && win.AtlasMapGeometry?.geoRectInLayout?.(image, null);
      if (!rect) return;
      const turn = win.AtlasMapProjection?.centreLongitude?.() || 0;
      const adjX = ((fx - turn / 360) % 1 + 1) % 1;
      win.AtlasEditorBridge?.frameMapPoint?.(
        { x: rect.left + rect.width * adjX, y: rect.top + rect.height * fy },
        1.4,
      );
    }

    /* Descend into a chosen ring and hand off to its 2D map (or Explore in 3D). */
    function descendIntoRing(hit, { explore3d = false } = {}) {
      if (!hit || !world?.id) return;
      hideTooltip();
      const targetRingId = hit.id;
      const fx = M.clamp(hit.fx ?? 0.5, 0, 1);
      const fy = M.clamp(hit.fy ?? 0.5, 0, 1);
      const needsSwitch = system?.active_ring_id && system.active_ring_id !== targetRingId;
      const switchPromise = needsSwitch
        ? win.AtlasFlatWorldMap?.instance?.switchRing?.(targetRingId, { keepSystemClosed: true })
        : Promise.resolve();

      const handOff = async () => {
        await switchPromise;
        returnedFromSystem = true;
        close({ revealCard: !explore3d });
        if (explore3d) {
          win.AtlasFlatWorld3d?.instance?.open?.({
            mode: 'free',
            share: { fx, fy },
            onReturnToSystem: () => {
              if (world?.id) open();
            },
          });
        } else {
          win.setTimeout(() => frameMapAtSpot(fx, fy), 60);
        }
      };

      if (hit.isPlanet || reduced() || !M?.approachCamera || !lastStates[hit.ringIndex]) {
        handOff();
        return;
      }

      const from = activeCameraVectors();
      zoomAnim = {
        ringIndex: hit.ringIndex,
        ringId: targetRingId,
        fx,
        fy,
        from: { eye: [...from.eye], target: [...from.target], up: [...from.up] },
        startedAt: win.performance?.now?.() ?? Date.now(),
        durationMs: ZOOM_DURATION_MS,
        progress: 0,
        onComplete: handOff,
      };
      requestDraw();
    }

    function bindCanvasEvents(canvas) {
      let drag = null;
      const touches = new Map();
      let pinchDist = 0;

      const touchDistance = () => {
        const pts = [...touches.values()];
        return pts.length >= 2 ? Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y) : 0;
      };

      canvas.addEventListener('contextmenu', event => event.preventDefault());

      canvas.addEventListener('pointerdown', event => {
        if (zoomAnim) return;
        canvas.focus({ preventScroll: true });
        touches.set(event.pointerId, { x: event.clientX, y: event.clientY });
        if (touches.size >= 2) {
          drag = null;
          pinchDist = touchDistance();
          return;
        }
        if (event.button !== 0 && event.button !== 1 && event.button !== 2) return;
        const mode = (event.button === 2 || event.button === 1 || event.shiftKey) ? 'pan' : 'orbit';
        drag = {
          id: event.pointerId,
          mode,
          startX: event.clientX,
          startY: event.clientY,
          lastX: event.clientX,
          lastY: event.clientY,
          moved: 0,
        };
        try { canvas.setPointerCapture(event.pointerId); } catch (_err) { /* ignore */ }
      });

      canvas.addEventListener('pointermove', event => {
        if (touches.has(event.pointerId)) {
          touches.set(event.pointerId, { x: event.clientX, y: event.clientY });
        }
        if (touches.size >= 2) {
          const next = touchDistance();
          if (pinchDist > 0 && next > 0) {
            const ratio = pinchDist / next;
            camera.distance = M.clamp(camera.distance * ratio, MIN_DISTANCE, MAX_DISTANCE);
            pinchDist = next;
            requestDraw();
          }
          return;
        }
        if (drag && drag.id === event.pointerId) {
          const dx = event.clientX - drag.lastX;
          const dy = event.clientY - drag.lastY;
          drag.lastX = event.clientX;
          drag.lastY = event.clientY;
          drag.moved += Math.hypot(dx, dy);
          if (drag.mode === 'orbit') {
            camera.yaw -= dx * 0.0075;
            camera.pitch = M.clamp(camera.pitch + dy * 0.0065, -1.42, 1.42);
          } else {
            const panScale = camera.distance * 0.0018;
            const cy = Math.cos(camera.yaw);
            const sy = Math.sin(camera.yaw);
            camera.target[0] = M.clamp(camera.target[0] - dx * cy * panScale, -1.8, 1.8);
            camera.target[2] = M.clamp(camera.target[2] + dx * sy * panScale, -1.8, 1.8);
            camera.target[1] = M.clamp(camera.target[1] + dy * panScale, -1.5, 1.5);
          }
          hideTooltip();
          requestDraw();
          return;
        }
        if (!zoomAnim) {
          const hit = pickAtPointer(event);
          const changed = (hit?.ringIndex ?? -1) !== (hovered?.ringIndex ?? -1);
          hovered = hit;
          canvas.style.cursor = hit ? 'pointer' : 'grab';
          renderTooltip(hit, event.clientX, event.clientY);
          if (changed) requestDraw();
        }
      });

      const endPointer = event => {
        touches.delete(event.pointerId);
        if (touches.size < 2) pinchDist = 0;
        if (!drag || drag.id !== event.pointerId) return;
        const wasClick = drag.mode === 'orbit' && drag.moved <= CLICK_SLOP_PX;
        drag = null;
        if (wasClick) {
          const hit = pickAtPointer(event);
          if (hit) descendIntoRing(hit, { explore3d: Boolean(event.altKey) });
        }
      };
      canvas.addEventListener('pointerup', endPointer);
      canvas.addEventListener('pointercancel', endPointer);
      canvas.addEventListener('pointerleave', () => {
        if (hovered) {
          hovered = null;
          hideTooltip();
          requestDraw();
        }
      });

      canvas.addEventListener('dblclick', event => {
        if (!pickAtPointer(event)) resetCamera();
      });

      // Mouse wheel & touchpad two-finger scroll / pinch (commit 7acec2ac6 feel).
      canvas.addEventListener('wheel', event => {
        if (zoomAnim) return;
        event.preventDefault();
        const unit = event.deltaMode === 1 ? 16 : (event.deltaMode === 2 ? 400 : 1);
        const dy = M.clamp(event.deltaY * unit, -150, 150);
        const dx = M.clamp(event.deltaX * unit, -150, 150);
        if (event.ctrlKey) {
          // Trackpad pinch gesture on Chromium/WebKit.
          const factor = Math.exp(dy * 0.008);
          camera.distance = M.clamp(camera.distance * factor, MIN_DISTANCE, MAX_DISTANCE);
        } else if (event.shiftKey) {
          camera.yaw += (dx || dy) * 0.004;
        } else {
          if (Math.abs(dy) > 0.1) {
            const factor = Math.exp(dy * 0.0022);
            camera.distance = M.clamp(camera.distance * factor, MIN_DISTANCE, MAX_DISTANCE);
          }
          if (Math.abs(dx) > 0.1) {
            camera.yaw -= dx * 0.003;
          }
        }
        // Close-approach tile LOD upgrade when zoomed near the hovered/active ring.
        const activeHit = hovered || pickAtPointer(event);
        if (activeHit && camera.distance < activeHit.ring.unitRadius * 1.9) {
          const lodProgress = M.clamp(1 - (camera.distance - MIN_DISTANCE) / Math.max(0.4, activeHit.ring.unitRadius * 1.6), 0.6, 0.92);
          requestLodTile(activeHit.ringIndex, activeHit.id, activeHit.fx, activeHit.fy, lodProgress);
        }
        requestDraw();
      }, { passive: false });

      canvas.addEventListener('keydown', event => {
        if (event.metaKey || event.ctrlKey || event.altKey) return;
        const step = event.shiftKey ? 0.18 : 0.12;
        if (event.key === 'ArrowLeft') {
          if (event.shiftKey) camera.target[0] = M.clamp(camera.target[0] - step, -1.8, 1.8);
          else camera.yaw -= step;
        } else if (event.key === 'ArrowRight') {
          if (event.shiftKey) camera.target[0] = M.clamp(camera.target[0] + step, -1.8, 1.8);
          else camera.yaw += step;
        } else if (event.key === 'ArrowUp') {
          if (event.shiftKey) camera.target[1] = M.clamp(camera.target[1] + step, -1.5, 1.5);
          else camera.pitch = M.clamp(camera.pitch + step, -1.42, 1.42);
        } else if (event.key === 'ArrowDown') {
          if (event.shiftKey) camera.target[1] = M.clamp(camera.target[1] - step, -1.5, 1.5);
          else camera.pitch = M.clamp(camera.pitch - step, -1.42, 1.42);
        } else if (['+', '='].includes(event.key)) {
          camera.distance = M.clamp(camera.distance * 0.86, MIN_DISTANCE, MAX_DISTANCE);
        } else if (['-', '−'].includes(event.key)) {
          camera.distance = M.clamp(camera.distance * 1.16, MIN_DISTANCE, MAX_DISTANCE);
        } else if (event.key === ' ') {
          setPlaying(!playing);
        } else if (event.key === '0' || event.key === 'Home') {
          resetCamera();
        } else if (/^[1-5]$/.test(event.key) && prepared) {
          const idx = Number(event.key) - 1;
          if (idx < prepared.rings.length) {
            focusedRingIndex = idx;
            requestDraw();
          }
        } else if (event.key === 'Enter' && prepared) {
          const idx = focusedRingIndex >= 0
            ? focusedRingIndex
            : Math.max(0, prepared.rings.findIndex(r => r.id === system?.active_ring_id));
          const ring = prepared.rings[idx];
          if (ring) descendIntoRing({ ringIndex: idx, id: ring.id, ring, fx: 0.5, fy: 0.5 });
        } else {
          return;
        }
        event.preventDefault();
        requestDraw();
      });
    }

    function setPlaying(next) {
      playing = Boolean(next);
      lastTickMs = 0;
      syncControlsUI();
      if (playing) requestDraw();
    }

    function setDay(nextDay) {
      const period = yearDays();
      day = ((Number(nextDay) || 0) % period + period) % period;
      syncDateUI();
      requestDraw();
    }

    function open() {
      const host = el('ring-system-view');
      if (!host || !prepared) return false;
      visible = true;
      cardShownOverSystem = false;
      host.hidden = false;
      doc.body?.classList?.add('ring-system-view-open');
      doc.body?.classList?.remove('ring-system-card-over');
      eclipsesEnabled = Boolean(prepared.clock.eclipses_enabled);
      // Opens still, on one drawn frame: Play starts the turning. It opened
      // playing, which kept a 3D scene drawing for as long as it was open.
      playing = false;
      syncControlsUI();
      if (!renderer) {
        mountRenderer();
      } else {
        renderer.refreshTheme();
        requestDraw();
      }
      return true;
    }

    function close({ revealCard = true } = {}) {
      const host = el('ring-system-view');
      visible = false;
      zoomAnim = null;
      hovered = null;
      hideTooltip();
      stopLoop();
      if (host) host.hidden = true;
      doc.body?.classList?.remove('ring-system-view-open', 'ring-system-card-over');
      syncControlsUI();
      if (revealCard) {
        win.AtlasFlatWorldMap?.instance?.onSystemViewClosed?.();
      }
    }

    /* Called when the author opens the flat-world card while System view is up. */
    function noteCardToggled(cardVisible) {
      if (!visible) return;
      cardShownOverSystem = Boolean(cardVisible);
      doc.body?.classList?.toggle('ring-system-card-over', cardShownOverSystem);
    }

    /* Called by flat-world-map.js worldOpened(record, openMeta). */
    function worldOpened(record, flatCard, openMeta = {}) {
      const sys = flatCard?.ring_system || record?.ring_system || null;
      const isSystem = Boolean(sys && Array.isArray(sys.rings) && (sys.rings.length >= 2 || sys.planet));
      const prevWorldId = world?.id || '';
      const changedWorld = prevWorldId !== (record?.id || '');
      if (!isSystem) {
        world = null;
        system = null;
        prepared = null;
        returnedFromSystem = false;
        close({ revealCard: false });
        disposeRenderer();
        return;
      }

      world = record;
      system = sys;
      const nextPrepared = M ? M.prepareSystem(sys) : null;
      const ringsChanged = !prepared
        || changedWorld
        || prepared.rings.length !== nextPrepared.rings.length
        || prepared.rings.some((r, i) => r.id !== nextPrepared.rings[i].id || r.radius_km !== nextPrepared.rings[i].radius_km);
      prepared = nextPrepared;
      if (changedWorld) {
        day = 0;
        speedKey = 'day';
        focusedRingIndex = -1;
        returnedFromSystem = false;
        resetCamera();
      }
      if (ringsChanged && renderer) {
        disposeRenderer();
      }
      loadCalendar(record.id);
      syncDefaultCheckboxes();

      // Default view: fresh open of a ring system lands on System view unless
      // the author turned it off for this world. Switching rings inside the
      // open system stays on the ring's 2D map.
      const fresh = Boolean(openMeta.fresh || changedWorld);
      const switchingRing = Boolean(openMeta.changedRing && !changedWorld);
      if (switchingRing) {
        if (visible) close({ revealCard: false });
        return;
      }
      if (fresh && isDefaultOpen(record.id, storage)) {
        open();
      } else if (visible) {
        if (!renderer) mountRenderer();
        else requestDraw();
      }
    }

    function init() {
      el('rsv-play')?.addEventListener('click', () => setPlaying(!playing));
      el('rsv-speed')?.addEventListener('change', event => {
        speedKey = event.target.value || 'day';
        if (playing) requestDraw();
      });
      el('rsv-scrubber')?.addEventListener('input', event => {
        const frac = Number(event.target.value) / 1000;
        setDay(frac * yearDays());
      });
      el('rsv-eclipses')?.addEventListener('change', event => {
        eclipsesEnabled = Boolean(event.target.checked);
        requestDraw();
      });
      el('rsv-reset')?.addEventListener('click', () => resetCamera());
      el('rsv-explore3d')?.addEventListener('click', () => {
        if (!prepared) return;
        const idx = focusedRingIndex >= 0
          ? focusedRingIndex
          : Math.max(0, prepared.rings.findIndex(r => r.id === system?.active_ring_id));
        const ring = prepared.rings[idx] || prepared.rings[0];
        if (ring) descendIntoRing({ ringIndex: idx, id: ring.id, ring, fx: 0.5, fy: 0.5 }, { explore3d: true });
      });
      const onDefaultToggle = event => {
        if (!world?.id) return;
        setDefaultOpen(world.id, Boolean(event.target.checked), storage);
        syncDefaultCheckboxes();
      };
      el('rsv-default-open')?.addEventListener('change', onDefaultToggle);
      el('flat-card-system-default')?.addEventListener('change', onDefaultToggle);
      el('btn-ring-system-view')?.addEventListener('click', () => {
        if (!prepared) return;
        if (visible) close({ revealCard: true });
        else open();
      });

      // Esc on a ring's 2D map returns to the System view when no dialog/panel/mode
      // is open on top of the map.
      doc.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || event.defaultPrevented || !prepared) return;
        if (doc.documentElement?.getAttribute?.('data-title-screen') === 'shown') return;
        if (!isTabActive()) return;
        if (doc.querySelector('dialog[open], .flythrough-overlay:not([hidden])')) return;
        const tag = event.target?.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
        if (visible) {
          if (zoomAnim) {
            zoomAnim = null;
            requestDraw();
            event.preventDefault();
          }
          return;
        }
        // Only hijack Esc back to System view when no floating map panel is open
        // (except the flat-world card, which closes cleanly into System view when
        // returning from a ring opened out of System view).
        const openPanel = doc.querySelector('#tab-studio .panel:not(.hidden):not([hidden]), #tab-studio .drawer:not(.hidden):not([hidden])');
        if (openPanel) return;
        if (returnedFromSystem || doc.activeElement === doc.body || el('map-viewport')?.contains?.(doc.activeElement)) {
          event.preventDefault();
          open();
        }
      });

      doc.addEventListener('visibilitychange', () => {
        if (doc.hidden) stopLoop();
        else if (visible) requestDraw();
      });
      doc.addEventListener('cartovox:world-moved', event => {
        const { from, to } = event?.detail || {};
        renameDefaultOpen(from, to, storage);
      });
      // Scroll-out at minimum 2D map zoom returns to the System view.
      let scrollOutAccum = 0;
      let scrollOutStamp = 0;
      el('map-viewport')?.addEventListener('wheel', event => {
        if (!prepared || visible || !isTabActive()) { scrollOutAccum = 0; return; }
        if (doc.documentElement?.getAttribute?.('data-title-screen') === 'shown') return;
        if (doc.querySelector('dialog[open], .flythrough-overlay:not([hidden])')) return;
        if (event.target?.closest?.('#flat-world-card, #ring-system-picker, #ring-system-view, .map-floating-panel')) return;
        const unit = event.deltaMode === 1 ? 16 : (event.deltaMode === 2 ? 400 : 1);
        const dy = event.deltaY * unit * (event.ctrlKey ? 8 : 1);
        const zoom = Number(win.AtlasEditorBridge?.state?.mapZoom ?? 1);
        if (dy <= 0 || zoom > 1.02) {
          scrollOutAccum = 0;
          return;
        }
        const now = win.performance?.now?.() ?? Date.now();
        if (now - scrollOutStamp > 500) scrollOutAccum = 0;
        scrollOutStamp = now;
        scrollOutAccum += Math.min(dy, 240);
        if (scrollOutAccum >= 180) {
          scrollOutAccum = 0;
          open();
        }
      }, { passive: true });

      win.addEventListener?.('atlas:preferences-changed', () => {
        if (reduced() && playing) setPlaying(false);
        renderer?.refreshTheme?.();
        if (visible) requestDraw();
      });
      win.addEventListener?.('atlas:interface-language-changed', () => {
        syncControlsUI();
      });
      win.addEventListener?.('resize', () => {
        if (visible) requestDraw();
      });

      // Pause automatically when switching away from #tab-studio, resume on return.
      const studio = el('tab-studio');
      if (studio && typeof win.MutationObserver === 'function') {
        new win.MutationObserver(() => {
          if (!visible) return;
          if (isTabActive()) requestDraw();
          else stopLoop();
        }).observe(studio, { attributes: true, attributeFilter: ['class'] });
      }
      const host = el('ring-system-view');
      if (host && typeof win.ResizeObserver === 'function') {
        resizeObserver = new win.ResizeObserver(() => {
          if (visible) requestDraw();
        });
        resizeObserver.observe(host);
      }

      // Sync if a ring-system world opened before this script finished loading.
      const opened = win.AtlasFlatWorldMap?.instance?.opened?.();
      if (opened?.world && opened?.card?.ring_system?.rings?.length >= 2) {
        worldOpened(opened.world, opened.card, { fresh: true });
      }
    }

    return Object.freeze({
      init,
      open,
      close,
      worldOpened,
      noteCardToggled,
      setPlaying,
      setDay,
      resetCamera,
      descendIntoRing,
      isOpen: () => visible,
      stats: () => ({
        visible,
        worldId: world?.id || null,
        ringCount: prepared?.rings?.length || 0,
        day,
        playing,
        speed: speedKey,
        eclipsesEnabled,
        camera: {
          yaw: camera.yaw,
          pitch: camera.pitch,
          distance: camera.distance,
          target: [...camera.target],
        },
        renderer: renderer ? renderer.stats() : null,
      }),
    });
  }

  const api = {
    create,
    DEFAULT_VIEW_KEY,
    SPEED_DAYS_PER_SEC,
    DEFAULT_CAMERA,
    isDefaultOpen,
    setDefaultOpen,
    renameDefaultOpen,
    orbitEye,
  };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = create(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));

/* Saved-world landscape, planet and voxel viewer. Owns requests, workers and GPU resources only while open. */
(function (root, factory) {
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasVoxels = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (root) {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  /* Save PNG draws the view this many pixels across. */
  const PICTURE_WIDTH = 3840;
  // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
  const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function create({getWorld, getSelection, fetch = root.fetch.bind(root)}) {
    const $ = id => document.getElementById(`voxel-${id}`);
    const dialog = $('dialog'), stage = $('stage');
    let canvas = $('canvas');
    const trigger = document.getElementById('btn-open-voxels');
    const T = root.THREE, geometry = root.AtlasVoxelGeometry, continuous = root.AtlasTerrainGeometry;
    let world = null, data = null, meshData = null, region = null, selection = null;
    let sampleShape = null, face = null;
    let renderer = null, scene = null, camera = null, group = null, water = null, marker = null;
    let atmosphere = null, sky = null;
    let sun = null, ambient = null, observer = null, controller = null, worker = null;
    // The worker keeps the last sample it was given, so a relief or smoothing
    // change sends options only instead of copying two million cells again.
    let workerBusy = false, workerData = null;
    let generation = 0, frame = 0, debounce = 0, lastTime = 0, disposed = false, contextLost = false;
    let lookOffset = 0;
    let theta = -.5, phi = .82, distance = 220, target = null, fitDistance = 220;
    let gesture = null;
    const pointers = new Map(), listeners = [], canvasBindings = [];
    const legends = {
      natural: '',
      biomes: '',
      elevation: 'Green lowlands → brown mountains → pale summits. Blue-gray seafloor.',
      realms: 'Each territory has a distinct color. Unclaimed land uses elevation colors.',
      temperature: 'Blue {cold} → cream {mild} → red {hot}. End colors include values beyond this range.',
      rainfall: 'Sand 0 → blue 3,000 mm/year. Blue includes wetter cells.',
    };
    function listen(element, name, handler, options) {
      const binding = {element, name, handler, options};
      element.addEventListener(name, handler, options);
      if (element === canvas) canvasBindings.push(binding);
      listeners.push(() => binding.element.removeEventListener(name, handler, options));
    }
    function replaceLostCanvas() {
      const replacement = canvas.cloneNode(false);
      canvas.replaceWith(replacement);
      for (const binding of canvasBindings) {
        binding.element.removeEventListener(binding.name, binding.handler, binding.options);
        replacement.addEventListener(binding.name, binding.handler, binding.options);
        binding.element = replacement;
      }
      canvas = replacement;
    }
    function status(message) {
      $('status').textContent = message;
      $('status').hidden = !message;
    }
    function options() {
      return {surface: $('surface').value, smoothness: Number($('smoothing').value) / 100, mode: $('mode').value, step: Number($('step').value), relief: Number($('relief').value),
        seafloor: $('seafloor').checked, inland: $('inland').checked};
    }
    function dropWorker() {
      worker?.terminate(); worker = null; workerBusy = false; workerData = null;
    }
    function cancelWork() {
      generation++;
      controller?.abort(); controller = null;
      dropWorker();
      clearTimeout(debounce);
    }
    function disposeObject(object) {
      object?.traverse(child => {
        child.geometry?.dispose();
        const materials = Array.isArray(child.material) ? child.material : [child.material];
        materials.filter(Boolean).forEach(material => {
          // Textures sit on the material or, as uniforms, in its userData.
          [...Object.values(material), ...Object.values(material.userData).map(uniform => uniform?.value)]
            .forEach(value => { if (value?.isTexture) value.dispose(); });
          material.dispose();
        });
      });
      object?.parent?.remove(object);
    }
    function stopFrame() {
      if (frame) cancelAnimationFrame(frame);
      frame = 0; lastTime = 0;
    }
    function destroyScene() {
      stopFrame();
      observer?.disconnect(); observer = null;
      disposeObject(group); group = null; water = null; marker = null; atmosphere = null;
      sun?.shadow?.map?.dispose();
      sky?.dispose(); sky = null;
      if (renderer) {
        const old = renderer;
        renderer = null;
        old.dispose();
        // dispose() releases buffers and renderer listeners. Keep the empty
        // canvas context reusable when the viewer is opened again.
      }
      scene = null; camera = null; meshData = null;
      pointers.clear(); gesture = null;
    }
    function close() {
      stopFlight();
      views.length = 0; syncFlight();
      cancelWork();
      destroyScene();
      data = null; selection = null; world = null;
      sampleShape = null;
      $('export').disabled = true; $('region').disabled = true;
      $('dialog').dataset.ready = 'false';
      if (dialog.open) dialog.close();
    }
    function render(time = 0) {
      frame = 0;
      if (!dialog.open || !renderer || contextLost || document.hidden) return;
      if (flight) fly(time);
      else if ($('rotate').checked && !pointers.size) {
        if (lastTime) theta += Math.min(.05, (time - lastTime) / 1000) * .16;
        lastTime = time;
      } else lastTime = 0;
      updateCamera();
      try { renderer.render(scene, camera); }
      catch (error) { stopFlight(); fail(error.message || t('Could not draw terrain. Reload terrain to try again.')); return; }
      if (flight?.done) finishFlight();
      else if ($('rotate').checked || flight) frame = requestAnimationFrame(render);
    }
    /* The fly-through. Kept views are the path's stops, met in order on a
       smooth curve, four seconds apart; with fewer than two the camera
       circles the scene once, dipping toward the horizon and back. Record
       video films one pass of the same flight. */
    const views = [];
    let flight = null, recorder = null;
    const SEGMENT_MS = 4000, CIRCLE_MS = 16000;
    const say = (text, values = {}) => root.AtlasInterfaceLanguage?.t?.(text, values)
      ?? text.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function pose() {
      return {theta, phi, distance, lookOffset, target: target.clone()};
    }
    function catmull(a, b, c, d, t) {
      const t2 = t * t, t3 = t2 * t;
      return .5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t2 + (3 * b - a - 3 * c + d) * t3);
    }
    function path() {
      if (views.length >= 2) {
        // Headings unwrapped so each leg turns the short way round.
        const stops = views.map(view => ({...view}));
        for (let i = 1; i < stops.length; i++) {
          const turn = stops[i].theta - stops[i - 1].theta;
          stops[i].theta -= Math.round(turn / (2 * Math.PI)) * 2 * Math.PI;
        }
        return {duration: SEGMENT_MS * (stops.length - 1), at(u) {
          const span = u * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(span)), t = span - i;
          const [a, b, c, d] = [stops[Math.max(0, i - 1)], stops[i], stops[i + 1], stops[Math.min(stops.length - 1, i + 2)]];
          const eased = t * t * (3 - 2 * t);
          const along = key => catmull(a[key], b[key], c[key], d[key], eased);
          return {theta: along('theta'), phi: along('phi'), distance: along('distance'), lookOffset: along('lookOffset'),
            target: new T.Vector3(...['x', 'y', 'z'].map(axis => catmull(a.target[axis], b.target[axis], c.target[axis], d.target[axis], eased)))};
        }};
      }
      const start = pose(), low = isPlanet() ? Math.PI - .015 : 1.45;
      return {duration: CIRCLE_MS, at(u) {
        const swing = Math.sin(u * Math.PI);
        return {theta: start.theta + u * 2 * Math.PI, phi: start.phi + (Math.min(low, start.phi + .45) - start.phi) * swing,
          distance: start.distance * (1 - .18 * swing), lookOffset: start.lookOffset, target: start.target};
      }};
    }
    function fly(time) {
      if (flight.start === null) flight.start = time;
      const u = Math.min(1, (time - flight.start) / flight.route.duration);
      const at = flight.route.at(u);
      theta = at.theta; distance = at.distance; lookOffset = at.lookOffset; target.copy(at.target);
      phi = Math.max(.015, Math.min(isPlanet() ? Math.PI - .015 : 1.52, at.phi));
      if (u >= 1) flight.done = true;
    }
    function startFlight(filming = false) {
      if (!renderer || !meshData || $('dialog').dataset.ready !== 'true') return;
      stopFrame();
      $('rotate').checked = false;
      flight = {route: path(), start: null, done: false, filming};
      syncFlight(); invalidate();
    }
    function stopFlight() {
      if (!flight) return;
      const filming = flight.filming;
      flight = null;
      if (filming && recorder?.state === 'recording') { recorder.discard = true; recorder.stop(); }
      syncFlight();
    }
    function finishFlight() {
      const filming = flight.filming;
      flight = null;
      if (filming && recorder?.state === 'recording') recorder.stop();
      syncFlight();
    }
    function videoType() {
      const types = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm', 'video/mp4'];
      return types.find(type => root.MediaRecorder?.isTypeSupported?.(type)) || '';
    }
    function record() {
      const type = videoType();
      if (!type || !canvas.captureStream || !world) { $('flight-note').textContent = say('This browser cannot record video.'); return; }
      const chunks = [], name = `${world.id}-${meshData?.surface || 'terrain'}-flight.${type.includes('mp4') ? 'mp4' : 'webm'}`;
      recorder = new root.MediaRecorder(canvas.captureStream(60), {mimeType: type, videoBitsPerSecond: 16_000_000});
      const filming = recorder;
      filming.ondataavailable = event => { if (event.data?.size) chunks.push(event.data); };
      filming.onstop = () => {
        filming.stream?.getTracks?.().forEach(track => track.stop());
        if (recorder === filming) recorder = null;
        syncFlight();
        if (filming.discard || !chunks.length) return;
        const link = document.createElement('a'), url = URL.createObjectURL(new Blob(chunks, {type: type.split(';')[0]}));
        link.href = url; link.download = name;
        link.click(); setTimeout(() => URL.revokeObjectURL(url), 2000);
        $('flight-note').textContent = say('Video saved.');
      };
      filming.start(250);
      startFlight(true);
    }
    function syncFlight() {
      const note = $('flight-note');
      if (!note) return;
      const flying = Boolean(flight), filming = Boolean(recorder);
      $('fly').setAttribute('aria-pressed', String(flying && !flight.filming));
      $('fly').textContent = flying && !flight.filming ? say('Stop') : say('Fly');
      $('fly').disabled = filming;
      $('record').disabled = flying || filming || !videoType();
      $('clear-views').disabled = !views.length || flying;
      $('keep-view').disabled = flying;
      note.textContent = filming ? say('Recording the flight…')
        : views.length >= 2 ? say('{count} views kept: Fly passes through them in order.', {count: views.length})
          : views.length === 1 ? say('1 view kept: keep one more to fly between them.')
            : say('No views kept: Fly circles the scene.');
    }
    function invalidate() {
      if (!frame && dialog.open && renderer && !document.hidden && !contextLost) frame = requestAnimationFrame(render);
    }
    function updateCamera() {
      if (!camera || !target) return;
      const aspect = Math.max(.1, stage.clientWidth / Math.max(1, stage.clientHeight));
      if (camera.isOrthographicCamera) {
        const half = distance * Math.tan(42 * Math.PI / 360);
        camera.left = -half * aspect; camera.right = half * aspect;
        camera.top = half; camera.bottom = -half;
      } else camera.aspect = aspect;
      camera.position.set(target.x + distance * Math.sin(phi) * Math.sin(theta),
        target.y + distance * Math.cos(phi), target.z + distance * Math.sin(phi) * Math.cos(theta));
      const direction = camera.position.clone().sub(target).normalize();
      const right = new T.Vector3(Math.cos(theta), 0, -Math.sin(theta));
      const up = new T.Vector3().crossVectors(direction, right);
      camera.lookAt(target.clone().addScaledVector(up, lookOffset));
      if (meshData) {
        const range = continuous.clipRange(meshData, camera.position, camera.getWorldDirection(new T.Vector3()));
        camera.near = range.near; camera.far = range.far;
      }
      // Aerial perspective: ground beyond the target fades toward the
      // horizon's colour, so a low view has depth; from overhead, where
      // every point is about as far, it does not show.
      if (scene?.fog) { scene.fog.near = distance * .95; scene.fog.far = distance * 3.2; }
      camera.updateProjectionMatrix();
      camera.updateMatrixWorld();
      updateCompass();
    }
    /* Where north is on screen, and on the globe where you are looking.
       A landscape camera has a heading, so the arrow turns with it. The
       planet camera has none: its up vector is the planet's own axis, so the
       pole projects straight above the centre at every angle and the arrow
       cannot move however far the globe is dragged -- which read as a frozen
       compass. North is genuinely up there, so the globe says so once and
       spends the indicator on the thing dragging does change: the place at
       the centre of the view. */
    function updateCompass() {
      const arrow = $('north-arrow'), readout = $('view-centre');
      if (!arrow || !camera || !target) return;
      if (isPlanet()) {
        arrow.style.transform = 'rotate(0deg)';
        const direction = camera.position.clone().sub(target).normalize();
        const latitude = Math.asin(Math.max(-1, Math.min(1, direction.y))) * 180 / Math.PI;
        // The same sphere the mesh is built on: longitude runs east from the
        // sheet's centre column, which is +Z. See terrain-geometry's `direction`.
        const longitude = Math.atan2(direction.x, direction.z) * 180 / Math.PI;
        if (readout) {
          // Within a degree of the axis -- where the Top view preset parks,
          // against its own 0.86° clamp -- every meridian is underfoot and a
          // longitude would be invented from which way the camera drifted.
          readout.textContent = Math.abs(latitude) >= 89
            ? (latitude > 0 ? t('over the north pole') : t('over the south pole'))
            : `${Math.abs(latitude).toFixed(0)}°${latitude >= 0 ? 'N' : 'S'} `
              + `${Math.abs(longitude).toFixed(0)}°${longitude >= 0 ? 'E' : 'W'}`;
        }
        return;
      }
      // Project geographic north into the camera's screen plane.
      const northPoint = target.clone().add(new T.Vector3(0, 0, -10)).project(camera);
      const center = target.clone().project(camera);
      const northAngle = Math.atan2(northPoint.x - center.x, northPoint.y - center.y);
      arrow.style.transform = `rotate(${northAngle * 180 / Math.PI}deg)`;
      if (readout) readout.textContent = '';
    }
    function resize() {
      if (!renderer || !stage.clientWidth || !stage.clientHeight) return;
      renderer.setSize(stage.clientWidth, stage.clientHeight, false);
      invalidate();
    }
    function isPlanet() { return meshData?.surface === 'planet'; }
    function orbit(dx, dy, speed = .006) {
      theta -= dx * speed;
      phi = Math.max(.015, Math.min(isPlanet() ? Math.PI - .015 : 1.52, phi - dy * speed));
    }
    function syncControls() {
      const flat = sampleShape === 'flat' || sampleShape === 'disc';
      // A flat world, a ring, a doughnut and a disc are not globes: the
      // sphere view would show a planet that is not this world. Say why
      // instead of offering a view that cannot draw it.
      const planetOption = $('surface').querySelector('option[value="planet"]');
      if (planetOption) {
        planetOption.disabled = flat;
        planetOption.hidden = flat;
        planetOption.title = flat ? t('Planet view needs a globe world. Use Landscape or Voxels.') : '';
      }
      if (flat && $('surface').value === 'planet') $('surface').value = 'smooth';
      const surface = $('surface').value, voxel = surface === 'voxel', planet = surface === 'planet';
      $('step-label').hidden = !voxel; $('grid-label').hidden = !voxel;
      $('atmosphere-label').hidden = !planet;
      detailNote();
      $('top').textContent = planet ? t('North pole') : t('Top view');
      $('horizon').textContent = planet ? t('Horizon') : t('Low angle');
      // The style's name says what it looks like; the view shows it.
      $('surface-note').textContent = flat ? t('Planet view needs a globe world. Use Landscape or Voxels.') : '';
      $('surface-note').hidden = !flat;
      $('controls-help').textContent = planet ? t('Drag to orbit · right-drag turns the globe · scroll zooms · Enter inspects · Home resets') : t('Drag to orbit · right-drag pans · scroll zooms · Enter inspects · Home resets');
    }
    function geometryEstimate(cells) {
      // Bytes per cell of GPU/worker geometry: continuous surfaces share
      // vertices plus a mipmapped colour plate (about 102 B); voxels emit
      // a top and typically one wall (216 B).
      const bytes = cells * ($('surface').value === 'voxel' ? 216 : 102);
      return bytes < 512 * 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1048576))} MB` : `${decimalText((bytes / 1073741824).toFixed(1))} GB`;
    }
    function detailNote() {
      const detail = Number($('detail').value);
      const cells = data ? data.width * data.height : Math.min(detail * Math.ceil(detail / 2), geometry.LIMITS.samples);
      // A cost worth weighing above Ultra; otherwise only what loaded.
      let note = detail > 512 ? t('About {geometry} of geometry in memory, plus {samples} MB of samples.',
        { geometry: geometryEstimate(cells), samples: Math.max(1, Math.round(cells * 19 / 1048576)) })
        : '';
      if (data) {
        const native = data.window_width && data.window_height
          && data.width === data.window_width && data.height === data.window_height;
        // The stats line below already gives the loaded sample count.
        if (native) note += ` ${t('Every source cell is shown.')}`;
        else if (Math.max(data.width, data.height) < detail) note += ` ${t('Limited by the sample budget.')}`;
      }
      $('detail-note').textContent = note.trim();
    }
    function discardTerrain() {
      disposeObject(group); group = null; water = null; marker = null; atmosphere = null; meshData = null;
    }
    function lighting() {
      if (!sun) return;
      const mode = $('light').value, planet = $('surface').value === 'planet';
      const angle = Number($('sun').value) * Math.PI / 180;
      // Colours are sRGB as shown; intensities are three.js's physical light
      // units, π times the old r128 numbers they were tuned as.
      sun.color.set(mode === 'sunset' ? 0xffe8cc : 0xfffaf1);
      sun.intensity = Math.PI * (mode === 'studio' ? .8 : 1.65);
      sun.position.set(Math.sin(angle) * 130, mode === 'sunset' ? 45 : 145, Math.cos(angle) * 130);
      ambient.intensity = Math.PI * (mode === 'studio' ? .85 : planet ? .25 : .55);
      setSky(planet ? null : SKIES[mode] || SKIES.day);
      renderer.shadowMap.enabled = $('shadows').checked;
      sun.castShadow = $('shadows').checked;
      atmosphere?.material.uniforms.sunDirection.value.copy(sun.position).normalize();
      // Switching shadows on or off changes shader defines: recompile.
      group?.traverse(child => { if (child.material) child.material.needsUpdate = true; });
      invalidate();
    }
    /* Behind a landscape, a sky graded from its zenith to a paler horizon,
       which distant ground fades into; behind the planet, space. */
    const SKIES = {day: ['#4a78ab', '#c3d4df'], sunset: ['#29324d', '#c99a7f'], studio: ['#56656e', '#9aa6ab']};
    function setSky(colours) {
      sky?.dispose(); sky = null;
      if (!colours) {
        scene.background = new T.Color(0x060f1c);
        scene.fog = null;
        return;
      }
      const picture = document.createElement('canvas');
      picture.width = 2; picture.height = 256;
      const context = picture.getContext('2d');
      const gradient = context.createLinearGradient(0, 0, 0, 256);
      gradient.addColorStop(0, colours[0]);
      gradient.addColorStop(.62, colours[1]);
      gradient.addColorStop(1, colours[1]);
      context.fillStyle = gradient; context.fillRect(0, 0, 2, 256);
      sky = new T.CanvasTexture(picture);
      sky.colorSpace = T.SRGBColorSpace;
      scene.background = sky;
      // Distant ground fades into the horizon; place() moves near and far
      // with the camera.
      scene.fog = new T.Fog(colours[1], distance * .95, distance * 3.2);
    }
    function initScene() {
      if (renderer) return;
      if (!T?.WebGLRenderer) throw new Error(t('The bundled 3D renderer is unavailable. Restart CartoVox.'));
      if (contextLost) replaceLostCanvas();
      contextLost = false;
      try { renderer = new T.WebGLRenderer({canvas, antialias: true, alpha: false}); }
      catch (_) { throw new Error(t('This graphics device cannot draw 3D terrain: it needs WebGL 2.')); }
      renderer.setPixelRatio(Math.min(root.devicePixelRatio || 1, 2));
      renderer.outputColorSpace = T.SRGBColorSpace;
      renderer.toneMapping = T.ACESFilmicToneMapping;
      renderer.toneMappingExposure = 1;
      renderer.shadowMap.type = T.PCFShadowMap;
      scene = new T.Scene(); scene.background = new T.Color(0x111e2c);
      target = new T.Vector3();
      setCamera();
      ambient = new T.HemisphereLight(0xf1f8ff, 0xafa89a);
      sun = new T.DirectionalLight(0xfffaf1);
      sun.shadow.mapSize.set(2048, 2048);
      Object.assign(sun.shadow.camera, {left: -110, right: 110, top: 110, bottom: -110, near: 1, far: 500});
      sun.shadow.bias = -.0004; sun.shadow.normalBias = .18; sun.shadow.radius = 2;
      scene.add(ambient, sun);
      observer = new ResizeObserver(resize); observer.observe(stage);
      lighting(); resize();
    }
    function setCamera() {
      if (!T) return;
      camera = $('camera').value === 'orthographic'
        ? new T.OrthographicCamera(-100, 100, 100, -100, .1, 5000)
        : new T.PerspectiveCamera(42, 1, .1, 5000);
      invalidate();
    }
    function resetCamera(top = false, low = false) {
      if (!meshData || !target) return;
      lookOffset = 0;
      theta = top ? 0 : -.5; phi = top ? .015 : low ? 1.35 : .82;
      if (isPlanet()) {
        target.set(0, 0, 0);
        phi = top ? .015 : 1.0;
        const aspect = stage.clientWidth / Math.max(1, stage.clientHeight);
        const halfAngle = Math.atan(Math.tan(42 * Math.PI / 360) * Math.min(1, aspect));
        fitDistance = (meshData.radius + meshData.max + 2) / Math.sin(halfAngle);
        distance = low ? (meshData.radius + meshData.max + 2) * 1.5 : fitDistance * 1.08;
        lookOffset = low ? meshData.radius * .6 : 0;
        invalidate(); return;
      }
      target.set(0, (meshData.base + meshData.max) / 2, 0);
      const aspect = stage.clientWidth / Math.max(1, stage.clientHeight);
      const tangent = Math.tan(42 * Math.PI / 360);
      const direction = new T.Vector3(Math.sin(phi) * Math.sin(theta), Math.cos(phi), Math.sin(phi) * Math.cos(theta));
      const right = new T.Vector3(Math.cos(theta), 0, -Math.sin(theta));
      const up = new T.Vector3().crossVectors(direction, right);
      // Fit the actual projected box, including the lowest seabed and base.
      fitDistance = 5;
      for (const x of [-meshData.width / 2, meshData.width / 2]) {
        for (const y of [meshData.base - meshData.quantum, meshData.max]) {
          for (const z of [-meshData.depth / 2, meshData.depth / 2]) {
            const point = new T.Vector3(x, y, z).sub(target);
            const offset = camera.isOrthographicCamera ? 0 : point.dot(direction);
            fitDistance = Math.max(fitDistance, offset + Math.max(
              Math.abs(point.dot(right)) / (tangent * aspect), Math.abs(point.dot(up)) / tangent));
          }
        }
      }
      distance = fitDistance * 1.12;
      invalidate();
    }
    function bufferGeometry(buffers, indexCache = new Map()) {
      const g = new T.BufferGeometry();
      for (const [key, values] of Object.entries(buffers)) {
        if (key === 'index') {
          const small = buffers.position.length / 3 < 65536;
          if (!indexCache.has(values)) indexCache.set(values, new T.BufferAttribute(small && !(values instanceof Uint16Array) ? new Uint16Array(values) : values, 1));
          g.setIndex(indexCache.get(values));
        } else {
          const normalized = (key === 'normal' && values instanceof Int8Array) || (key === 'color' && values instanceof Uint16Array);
          g.setAttribute(key, new T.BufferAttribute(values, key === 'uv' ? 2 : 3, normalized));
        }
      }
      g.computeBoundingSphere();
      return g;
    }
    function install(result, reset) {
      if (!renderer || !dialog.open) return;
      disposeObject(group);
      group = new T.Group(); scene.add(group); marker = null;
      meshData = result;
      const indexCache = new Map();
      const terrain = new T.Mesh(bufferGeometry(result.terrain, indexCache), root.AtlasTerrainMaterials.terrain(T, result, {maxTextureSize: renderer.capabilities.maxTextureSize, anisotropy: Math.min(8,renderer.capabilities.getMaxAnisotropy()), grid: $('grid').checked, texture: Number($('texture').value) / 100, atmosphere: $('atmosphere').checked}));
      terrain.name = 'voxel-terrain'; terrain.castShadow = true; terrain.receiveShadow = true; group.add(terrain);
      water = new T.Mesh(bufferGeometry(result.water, indexCache), new T.MeshStandardMaterial({
        // Seen whole from space, a sharp highlight on one sphere of water is a
        // blown white disc; a rougher sea spreads it into a sheen.
        roughness: result.surface === 'planet' ? .55 : .3, metalness: .12, vertexColors: true, transparent: true, opacity: Number($('opacity').value) / 100,
        depthWrite: false, side: result.surface === 'planet' ? T.FrontSide : T.DoubleSide,
        // At grazing angles shallow land and water can still quantize to
        // the same depth. Bias water behind land for these last-pixel ties.
        polygonOffset: result.surface !== 'voxel', polygonOffsetFactor: 1, polygonOffsetUnits: 2,
      }));
      water.name = 'voxel-water'; water.visible = Number($('opacity').value) > 0;
      water.receiveShadow = true; group.add(water);
      atmosphere = null;
      if (result.surface === 'planet') {
        atmosphere = root.AtlasTerrainMaterials.atmosphere(T, result.radius + Math.max(0, result.max * .4), sun);
        atmosphere.visible = $('atmosphere').checked; group.add(atmosphere);
      } else {
        if (result.skirt) {
          const skirt = new T.Mesh(bufferGeometry(result.skirt), new T.MeshStandardMaterial({vertexColors: true, roughness: 1}));
          skirt.castShadow = true; skirt.receiveShadow = true; group.add(skirt);
        }
        // A disc has no stand: its sides end at the rim, over nothing.
        if (result.stand) {
          const base = new T.Mesh(new T.BoxGeometry(result.width, result.quantum, result.depth),
            new T.MeshStandardMaterial({color: 0x98938c, roughness: 1}));
          base.position.y = result.base - result.quantum / 2; base.receiveShadow = true; group.add(base);
        }
      }
      lighting();
      // Kept views belong to the scene they were kept in: a new world,
      // region or view style starts the path again.
      if (reset) { stopFlight(); views.length = 0; syncFlight(); resetCamera(); }
      else if (isPlanet()) distance = Math.max(distance, result.radius + result.max + 2);
      if (selection) showSelection(selection);
      $('stats').textContent = t(result.surface === 'voxel' ? '{width} × {height} samples · {faces} exposed faces. Source: {sourceWidth} × {sourceHeight} cells.' : '{width} × {height} samples · {faces} triangles. Source: {sourceWidth} × {sourceHeight} cells.',
        {width: data.width, height: data.height, faces: deviceNumber(result.faces), sourceWidth: data.source_width, sourceHeight: data.source_height})
        + ' ' + (region ? t('Regional view.') : t('Whole world.'))
        + (data.face ? ` ${t(data.face === 'back' ? 'Back face' : 'Front face')}.` : '');
      detailNote();
      $('legend').textContent = $('mode').value === 'temperature'
        ? t(legends.temperature, { cold: Units.format('temperature-c', -30, {digits: 0}),
          mild: Units.format('temperature-c', 10, {digits: 0}), hot: Units.format('temperature-c', 40, {digits: 0}) })
        : legends[$('mode').value] || '';
      $('legend').hidden = !$('legend').textContent;
      $('export').disabled = false;
      $('dialog').dataset.ready = 'true';
      status(''); invalidate();
    }
    function build(reset = false) {
      if (!data || !dialog.open || contextLost) return;
      // Only a build still in flight is superseded by termination; an idle
      // worker already holds the sample and is reused.
      if (workerBusy) dropWorker();
      const token = ++generation;
      $('export').disabled = true;
      $('dialog').dataset.ready = 'false';
      if (data.width * data.height > 512 * 512 || meshData?.columns > 512 * 512) { discardTerrain(); invalidate(); }
      status(t('Building {width} × {height} terrain…', {width: deviceNumber(data.width), height: deviceNumber(data.height)}));
      const current = () => token === generation && dialog.open && !contextLost;
      const finish = result => {
        if (!current()) return;
        try { install(result, reset); }
        catch (error) { fail(error.message); }
      };
      try {
        if (!root.Worker) {
          if (Math.max(data.width, data.height) > 512) throw new Error(t('High detail needs background worker support. Choose Ultra (512) or lower.'));
          finish(($('surface').value === 'voxel' ? geometry : continuous).build(data, options())); return;
        }
        const running = worker || new Worker('voxel-worker.js'); worker = running;
        running.onmessage = event => {
          if (worker === running) workerBusy = false;
          if (!current()) return;
          if (event.data.error) fail(t(event.data.error)); // The worker has no catalogue; its English is the key.
          else finish(event.data.result);
        };
        running.onerror = () => {
          if (worker === running) dropWorker(); else running.terminate();
          if (current()) fail(t('The terrain worker could not start. Reload terrain to try again.'));
        };
        workerBusy = true;
        running.postMessage(workerData === data ? {options: options()} : {data, options: options()});
        workerData = data;
      } catch (error) { if (current()) fail(error.message); }
    }
    function scheduleBuild() {
      if (!data || !dialog.open || contextLost) return;
      generation++;
      $('export').disabled = true; $('dialog').dataset.ready = 'false';
      status(t('Building 3D terrain…'));
      clearTimeout(debounce); debounce = setTimeout(() => build(), 130);
    }
    function fail(message) {
      status(message || t('Could not load terrain. Choose lower detail or use Reload terrain to try again.'));
      $('dialog').dataset.ready = 'false'; $('export').disabled = true;
    }
    async function load() {
      if (!dialog.open || !world) return;
      cancelWork();
      const token = generation;
      controller = new AbortController();
      selection = null; data = null;
      // Never leave stale terrain pickable during a world/region request.
      discardTerrain();
      $('region').disabled = true; $('export').disabled = true;
      $('dialog').dataset.ready = 'false';
      $('inspection').textContent = t('Click terrain to read its cell.');
      $('stats').textContent = '';
      $('whole').disabled = !region;
      status(t('Loading saved terrain…')); invalidate();
      try {
        initScene();
        syncControls();
        const query = new URLSearchParams({detail: $('detail').value});
        if (world.ring_system?.active_ring_id) query.set('ring', world.ring_system.active_ring_id);
        if (face) query.set('face', face);
        if (region) Object.entries(region).forEach(([key, value]) => query.set(key, String(value)));
        const response = await fetch(`/api/worlds/${encodeURIComponent(world.id)}/voxels?${query}`, {signal: controller.signal});
        if (!response.ok) {
          const error = await response.json().catch(() => ({}));
          if (token !== generation || !dialog.open) return;
          throw new Error(error.error || t('Could not load saved terrain.'));
        }
        const payload = geometry.decode(await response.arrayBuffer());
        if (token !== generation || !dialog.open) return;
        sampleShape = payload.shape || null;
        // A window as wide as the disc is the whole of it.
        if (payload.whole) { region = null; $('whole').disabled = true; }
        syncControls();
        if (payload.world_id !== world.id || (world.active_revision && payload.active_revision !== world.active_revision)) {
          throw new Error(t('The saved world changed. Close this viewer and reopen the world.'));
        }
        geometry.validate(payload); data = geometry.compactFields(payload); detailNote();
        build(true);
      } catch (error) {
        if (error.name !== 'AbortError' && token === generation && dialog.open) fail(error.message);
      }
    }
    function showSelection(cell) {
      if (!group || !meshData) return;
      selection = cell;
      const f = data.fields, i = cell.index;
      const waterKind = t(f.elevation[i] <= 0 ? 'Ocean' : f.lake[i] ? 'Lake' : f.is_river[i] ? 'River' : 'Land');
      // A disc's place is its distance from the hub and its bearing: it has
      // no latitude (web/continent-maps.js discPlane).
      const plane = data.shape === 'disc' ? root.AtlasContinentMaps?.discPlane : null;
      const place = plane ? plane.inverse(data, cell.x_km, cell.y_km) : cell;
      $('inspection').textContent = (plane ? plane.where(data, place.lat, place.lon)
        : t('{lat}° latitude · {lon}° longitude', {lat: decimalText(unsignedZero(cell.lat.toFixed(2))), lon: decimalText(unsignedZero(cell.lon.toFixed(2)))})) + '\n'
        + `${deviceNumber(f.elevation[i], {signDisplay: 'negative'})} m · ${data.biomes[f.biome_id[i]].name}\n`
        + t('{temperature} · {rain}', {temperature: Units.format('temperature-c', f.temp_annual[i]), rain: Units.format('precipitation-mm-year', f.precip_annual[i])}) + '\n'
        + `${waterKind}${f.realm[i] >= 0 ? ` · ${t('Territory {number}', {number: f.realm[i] + 1})}` : ''}`;
      $('region').disabled = false;
      disposeObject(marker);
      const size = isPlanet() ? Math.max(.22, Math.PI * meshData.radius / data.width * .7) : Math.max(.25, meshData.cell * .55);
      marker = new T.Mesh(new T.RingGeometry(size * .65, size, 40),
        new T.MeshBasicMaterial({color: 0xffefbd, depthTest: isPlanet(), transparent: true, opacity: .95, side: T.DoubleSide}));
      marker.renderOrder = 10;
      const node = cell.z * (data.width + 1) + cell.x;
      const displayHeight = meshData.nodeHeights
        ? (meshData.nodeHeights[node + 1] + meshData.nodeHeights[node + data.width + 1]) / 2
        : meshData.levels[i];
      const height = Math.max(displayHeight, water?.visible && f.elevation[i] <= 0 ? 0 : -Infinity) + .15;
      if (isPlanet()) {
        const lat = Math.PI / 2 - (cell.z + .5) / data.height * Math.PI;
        const lon = -Math.PI + (cell.x + .5) / data.width * Math.PI * 2;
        const normal = new T.Vector3(Math.cos(lat) * Math.sin(lon), Math.sin(lat), Math.cos(lat) * Math.cos(lon));
        marker.position.copy(normal).multiplyScalar(meshData.radius + height);
        marker.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), normal);
      } else {
        marker.rotation.x = -Math.PI / 2;
        marker.position.set((cell.x + .5 - data.width / 2) * meshData.cell, height,
          (cell.z + .5 - data.height / 2) * meshData.cell);
      }
      group.add(marker); invalidate();
    }
    function pick(event) {
      if (!meshData || !group || !data || contextLost) return;
      updateCamera(); group.updateMatrixWorld(true);
      const rect = canvas.getBoundingClientRect();
      const ray = new T.Raycaster();
      ray.setFromCamera(new T.Vector2((event.clientX - rect.left) / rect.width * 2 - 1,
        -(event.clientY - rect.top) / rect.height * 2 + 1), camera);
      const objects = group.children.filter(child => child.name === 'voxel-terrain' || (child.name === 'voxel-water' && child.visible));
      const hit = ray.intersectObjects(objects)[0];
      if (hit) {
        // Nudge a cliff-face hit inside its owning column before lookup.
        const point = hit.point.clone().addScaledVector(hit.face.normal, -meshData.cell * 1e-5);
        const cell = continuous.cellAt(data, meshData, point);
        if (cell) showSelection(cell);
      }
    }
    function pan(dx, dy) {
      if (!target || !camera) return;
      if (isPlanet()) { orbit(dx, dy); return; }
      updateCamera();
      const factor = distance * .8 / Math.max(1, stage.clientHeight);
      const right = new T.Vector3().setFromMatrixColumn(camera.matrixWorld, 0);
      const up = new T.Vector3().setFromMatrixColumn(camera.matrixWorld, 1);
      target.addScaledVector(right, -dx * factor).addScaledVector(up, dy * factor);
      target.x = Math.max(-320, Math.min(320, target.x));
      target.z = Math.max(-320, Math.min(320, target.z));
      target.y = Math.max(-320, Math.min(320, target.y));
    }
    function zoom(factor) {
      distance = Math.max(isPlanet() ? meshData.radius + meshData.max + 2 : 5, Math.min(fitDistance * 5, distance * factor)); invalidate();
    }
    function pointerSnapshot() {
      const points = Array.from(pointers.values());
      const a = points[0], b = points[1] || a;
      return {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y)};
    }
    listen(canvas, 'pointerdown', event => {
      if (!renderer || event.button > 2) return;
      // Taking the camera in hand ends a flight, but not a recording's.
      if (flight && !flight.filming) stopFlight();
      canvas.focus(); canvas.setPointerCapture(event.pointerId);
      pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
      gesture = {...pointerSnapshot(), startX: event.clientX, startY: event.clientY,
        moved: pointers.size > 1, pan: event.button !== 0 || event.shiftKey};
    });
    listen(canvas, 'pointermove', event => {
      if (!pointers.has(event.pointerId) || !gesture) return;
      pointers.set(event.pointerId, {x: event.clientX, y: event.clientY});
      const next = pointerSnapshot(), dx = next.x - gesture.x, dy = next.y - gesture.y;
      if (Math.hypot(event.clientX - gesture.startX, event.clientY - gesture.startY) > 4) gesture.moved = true;
      if (pointers.size > 1) {
        pan(dx, dy);
        if (gesture.distance > 0 && next.distance > 0) zoom(gesture.distance / next.distance);
      } else if (gesture.pan || event.shiftKey) pan(dx, dy);
      else orbit(dx, dy);
      Object.assign(gesture, next); invalidate();
    });
    function endPointer(event) {
      if (!pointers.has(event.pointerId)) return;
      if (event.type === 'pointerup' && pointers.size === 1 && gesture && !gesture.moved && !gesture.pan) pick(event);
      pointers.delete(event.pointerId);
      if (canvas.hasPointerCapture(event.pointerId)) canvas.releasePointerCapture(event.pointerId);
      if (pointers.size) gesture = {...gesture, ...pointerSnapshot(), moved: true};
      else gesture = null;
    }
    ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(name => listen(canvas, name, endPointer));
    listen(canvas, 'contextmenu', event => event.preventDefault());
    listen(canvas, 'wheel', event => { event.preventDefault(); zoom(Math.exp(Math.max(-150, Math.min(150, event.deltaY)) * .002)); }, {passive: false});
    listen(canvas, 'keydown', event => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const keys = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', '+', '=', '-', '_', 'Home', 'Enter', ' '];
      if (!keys.includes(event.key)) return;
      event.preventDefault();
      if (event.key === 'Enter' || event.key === ' ') {
        const rect = canvas.getBoundingClientRect();
        pick({clientX: rect.left + rect.width / 2, clientY: rect.top + rect.height / 2});
      } else if (event.key === 'Home') resetCamera();
      else if (['+', '='].includes(event.key)) zoom(.85);
      else if (['-', '_'].includes(event.key)) zoom(1.18);
      else {
        const dx = event.key === 'ArrowLeft' ? -18 : event.key === 'ArrowRight' ? 18 : 0;
        const dy = event.key === 'ArrowUp' ? -18 : event.key === 'ArrowDown' ? 18 : 0;
        if (event.shiftKey) pan(dx, dy);
        else orbit(dx, dy, .008);
        invalidate();
      }
    });
    listen(canvas, 'webglcontextlost', event => {
      event.preventDefault();
      if (!renderer || !dialog.open) return;
      contextLost = true; cancelWork(); stopFrame();
      fail(t('The graphics context was lost. Use Reload terrain to recover.'));
    });
    listen(document, 'visibilitychange', () => { if (document.hidden) stopFrame(); else invalidate(); });
    listen($('close'), 'click', close);
    listen(dialog, 'cancel', event => { event.preventDefault(); close(); });
    listen(dialog, 'close', () => { if (!dialog.open) close(); });
    listen(trigger, 'click', () => {
      if (disposed || dialog.open || document.body.dataset.worldState !== 'saved') return;
      world = getWorld(); if (!world?.id) return;
      const closer = root.AtlasContinentMaps?.instance;
      const point = closer?.viewCentre?.();
      // A two-sided disc opens on the face its map shows.
      face = closer?.disc?.()?.face || null;
      const reading = closer?.captureMap?.();
      const canvas = $('dialog').ownerDocument.getElementById('continent-canvas');
      const radius = Number(closer?.frame?.()?.radius_km);
      const widthKm = Number(closer?.kmPerPixel?.()) * canvas?.clientWidth;
      const degrees = widthKm * 180 / (Math.PI * radius);
      // A flat world opens on its whole sheet; the continent frame's km are
      // not a globe's degrees.
      region = !world.flat_world && point && Number.isFinite(degrees)
        ? { lat: point.lat, lon: point.lon, span: Math.min(180, Math.max(5, degrees)) } : null;
      const selected = getSelection?.();
      if (!world.flat_world && !point && selected?.worldId === world.id
          && Number.isFinite(selected.latitude) && Number.isFinite(selected.longitude)) {
        region = {lat:selected.latitude, lon:selected.longitude, span:Number($('span').value)};
      }
      if ($('surface').value === 'planet' && (world.flat_world || region)) $('surface').value = 'smooth';
      $('world-name').textContent = region && reading?.name ? reading.name : world.name || t('Saved world');
      $('rotate').checked = false;
      syncControls(); syncFlight(); dialog.showModal(); load();
    });
    listen(canvas, 'webglcontextrestored', () => {
      if (dialog.open && contextLost) { destroyScene(); load(); }
    });
    listen($('retry'), 'click', () => { destroyScene(); load(); });
    listen($('whole'), 'click', () => { region = null; load(); });
    listen($('region'), 'click', () => {
      if (!selection) return;
      const at = data?.shape === 'disc' ? root.AtlasContinentMaps.discPlane.inverse(data, selection.x_km, selection.y_km) : selection;
      region = {lat: at.lat, lon: at.lon, span: Number($('span').value)};
      if ($('surface').value === 'planet') $('surface').value = 'smooth';
      syncControls(); load();
    });
    listen($('surface'), 'change', () => {
      const previous = meshData?.surface;
      syncControls();
      if ($('surface').value === 'planet' && region) {
        region = null;
        load();
      } else if (data) { selection = null; $('region').disabled = true; $('inspection').textContent = t('Click terrain to read its cell.'); build(previous !== $('surface').value); }
      else load();
    });
    listen($('detail'), 'change', load);
    ['mode', 'step', 'seafloor', 'inland'].forEach(id => listen($(id), 'change', () => build()));
    listen($('relief'), 'input', () => {
      $('relief-value').value = `${$('relief').value}×`;
      scheduleBuild();
    });
    listen($('smoothing'), 'input', () => {
      $('smoothing-value').value = `${$('smoothing').value}%`;
      scheduleBuild();
    });
    listen($('texture'), 'input', () => {
      $('texture-value').value = `${$('texture').value}%`;
      group?.traverse(child => { if (child.material?.userData.texture) child.material.userData.texture.value = Number($('texture').value) / 100; });
      invalidate();
    });
    listen($('opacity'), 'input', () => {
      $('opacity-value').value = `${$('opacity').value}%`;
      if (water) { water.material.opacity = Number($('opacity').value) / 100; water.visible = water.material.opacity > 0; }
      if (selection) showSelection(selection);
      invalidate();
    });
    listen($('grid'), 'change', () => {
      group?.children.forEach(child => { if (child.material?.userData?.edges) child.material.userData.edges.value = $('grid').checked ? 1 : 0; });
      invalidate();
    });
    listen($('shadows'), 'change', lighting);
    listen($('atmosphere'), 'change', () => {
      if (atmosphere) atmosphere.visible = $('atmosphere').checked;
      group?.traverse(child => { if (child.material?.userData.atmosphere) child.material.userData.atmosphere.value = $('atmosphere').checked ? 1 : 0; });
      invalidate();
    });
    listen($('sun'), 'input', () => { $('sun-value').value = `${$('sun').value}°`; lighting(); });
    listen($('light'), 'change', lighting);
    listen($('camera'), 'change', setCamera);
    listen($('rotate'), 'change', () => { stopFrame(); invalidate(); });
    listen($('reset'), 'click', () => resetCamera());
    listen($('keep-view'), 'click', () => {
      if (!meshData || !target) return;
      views.push(pose()); syncFlight();
    });
    listen($('clear-views'), 'click', () => { views.length = 0; syncFlight(); });
    listen($('fly'), 'click', () => { if (flight) stopFlight(); else startFlight(); });
    listen($('record'), 'click', record);
    listen($('top'), 'click', () => resetCamera(true));
    listen($('horizon'), 'click', () => resetCamera(false, true));
    listen($('export'), 'click', () => {
      if (!renderer || !meshData || contextLost) return;
      /* Drawn again at 4K across (or the stage's own size if larger), the
         view's shape kept: a picture to print, not a screenshot. */
      const ratio = renderer.getPixelRatio(), wide = stage.clientWidth, high = stage.clientHeight;
      const limit = Math.min(renderer.capabilities.maxTextureSize || 4096, 8192);
      const scale = Math.min(limit / Math.max(wide, high), Math.max(ratio, PICTURE_WIDTH / Math.max(1, wide)));
      try {
        renderer.setPixelRatio(1);
        renderer.setSize(Math.round(wide * scale), Math.round(high * scale), false);
        updateCamera(); renderer.render(scene, camera);
        const filename = `${world.id}-${meshData.surface}-${$('mode').value}.png`;
        canvas.toBlob(blob => {
          if (!blob) { status(t('Could not create the PNG. Try again.')); return; }
          const link = document.createElement('a'), url = URL.createObjectURL(blob);
          link.href = url; link.download = filename;
          link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
        }, 'image/png');
      } catch (_) { status(t('Could not save the PNG. Try reloading terrain.')); }
      finally {
        renderer.setPixelRatio(ratio);
        renderer.setSize(wide, high, false);
        invalidate();
      }
    });
    return {
      close,
      syncWorld(next = getWorld()) {
        if (dialog.open && (!next || next.id !== world?.id
            || next.active_revision !== world?.active_revision
            || (next.ring_system?.active_ring_id || null) !== (world?.ring_system?.active_ring_id || null))) close();
      },
      dispose() { disposed = true; close(); listeners.splice(0).forEach(remove => remove()); },
    };
  }
  return {create};
}));

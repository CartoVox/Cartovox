/* Saved-world voxel viewer. Owns requests, workers and GPU resources only while open. */
(function (root, factory) {
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasVoxels = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (root) {
  'use strict';
  function create({getWorld, fetch = root.fetch.bind(root)}) {
    const $ = id => document.getElementById(`voxel-${id}`);
    const dialog = $('dialog'), stage = $('stage');
    let canvas = $('canvas');
    const trigger = document.getElementById('btn-open-voxels');
    const T = root.THREE, geometry = root.AtlasVoxelGeometry;
    let world = null, data = null, meshData = null, region = null, selection = null;
    let renderer = null, scene = null, camera = null, group = null, water = null, marker = null;
    let sun = null, ambient = null, observer = null, controller = null, worker = null;
    let generation = 0, frame = 0, debounce = 0, lastTime = 0, disposed = false, contextLost = false;
    let theta = -.5, phi = .82, distance = 220, target = null, fitDistance = 220;
    let gesture = null, supportsEdges = true;
    const pointers = new Map(), listeners = [], canvasBindings = [];
    const legends = {
      biomes: 'Saved biome colors. Click a column for its biome name.',
      elevation: 'Green lowlands → brown mountains → pale summits. Blue-gray seafloor.',
      realms: 'Each territory has a distinct color. Unclaimed land uses elevation colors.',
      temperature: 'Blue −30 °C → cream 10 °C → red 40 °C. End colors include values beyond this range.',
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
      return {mode: $('mode').value, step: Number($('step').value), relief: Number($('relief').value),
        seafloor: $('seafloor').checked, inland: $('inland').checked};
    }
    function cancelWork() {
      generation++;
      controller?.abort(); controller = null;
      worker?.terminate(); worker = null;
      clearTimeout(debounce);
    }
    function disposeObject(object) {
      object?.traverse(child => {
        child.geometry?.dispose();
        if (Array.isArray(child.material)) child.material.forEach(m => m.dispose());
        else child.material?.dispose();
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
      disposeObject(group); group = null; water = null; marker = null;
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
      cancelWork();
      destroyScene();
      data = null; selection = null; world = null;
      $('export').disabled = true; $('region').disabled = true;
      $('dialog').dataset.ready = 'false';
      if (dialog.open) dialog.close();
    }
    function render(time = 0) {
      frame = 0;
      if (!dialog.open || !renderer || contextLost || document.hidden) return;
      if ($('rotate').checked && !pointers.size) {
        if (lastTime) theta += Math.min(.05, (time - lastTime) / 1000) * .16;
        lastTime = time;
      } else lastTime = 0;
      updateCamera();
      try { renderer.render(scene, camera); }
      catch (error) { fail(error.message || 'Could not draw terrain. Reload terrain to try again.'); return; }
      if ($('rotate').checked) frame = requestAnimationFrame(render);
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
      camera.far = Math.max(5000, distance * 5);
      camera.updateProjectionMatrix();
      camera.position.set(target.x + distance * Math.sin(phi) * Math.sin(theta),
        target.y + distance * Math.cos(phi), target.z + distance * Math.sin(phi) * Math.cos(theta));
      camera.lookAt(target);
      camera.updateMatrixWorld();
      // Project geographic north into the camera's screen plane.
      const northAngle = Math.atan2(Math.sin(theta), Math.cos(phi) * Math.cos(theta));
      $('north-arrow').style.transform = `rotate(${northAngle * 180 / Math.PI}deg)`;
    }
    function resize() {
      if (!renderer || !stage.clientWidth || !stage.clientHeight) return;
      renderer.setSize(stage.clientWidth, stage.clientHeight, false);
      invalidate();
    }
    function lighting() {
      if (!sun) return;
      const mode = $('light').value;
      sun.color.set(mode === 'sunset' ? 0xffc18a : 0xfff3dd);
      sun.intensity = mode === 'studio' ? .45 : 1.15;
      sun.position.set(mode === 'sunset' ? -100 : -60, mode === 'sunset' ? 35 : 140, 80);
      ambient.intensity = mode === 'studio' ? .95 : .65;
      scene.background.set(mode === 'sunset' ? 0x302830 : mode === 'studio' ? 0x263240 : 0x111e2c);
      invalidate();
    }
    function initScene() {
      if (renderer) return;
      if (!T?.WebGLRenderer) throw new Error('The bundled 3D renderer is unavailable. Restart Atlas Studio.');
      if (contextLost) replaceLostCanvas();
      contextLost = false;
      renderer = new T.WebGLRenderer({canvas, antialias: true, alpha: false});
      renderer.setPixelRatio(Math.min(root.devicePixelRatio || 1, 2));
      supportsEdges = renderer.capabilities.isWebGL2 || renderer.extensions.has('OES_standard_derivatives');
      $('grid').disabled = !supportsEdges;
      if (!supportsEdges) $('grid').checked = false;
      scene = new T.Scene(); scene.background = new T.Color(0x111e2c);
      target = new T.Vector3();
      setCamera();
      ambient = new T.HemisphereLight(0xe1efff, 0x6e6452, .65);
      sun = new T.DirectionalLight(0xfff3dd, 1.15);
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
    function resetCamera(top = false) {
      if (!meshData || !target) return;
      theta = top ? 0 : -.5; phi = top ? .015 : .82;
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
    function bufferGeometry(buffers) {
      const g = new T.BufferGeometry();
      for (const [key, values] of Object.entries(buffers)) g.setAttribute(key, new T.BufferAttribute(values, 3));
      g.computeBoundingSphere();
      return g;
    }
    function surfaceMaterial(result) {
      const material = new T.MeshLambertMaterial({vertexColors: true});
      // Shader lines reveal individual blocks without millions of line objects.
      if (!supportsEdges) return material;
      material.extensions = {derivatives: true};
      material.userData.edges = {value: $('grid').checked ? 1 : 0};
      material.onBeforeCompile = shader => {
        shader.uniforms.voxelEdges = material.userData.edges;
        shader.uniforms.voxelScale = {value: new T.Vector3(result.cell, result.quantum, result.cell)};
        shader.uniforms.voxelOrigin = {value: new T.Vector3(result.width / 2, 0, result.depth / 2)};
        shader.vertexShader = 'varying vec3 vVoxelPosition; varying vec3 vVoxelNormal;\n' + shader.vertexShader;
        shader.vertexShader = shader.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvVoxelPosition = position; vVoxelNormal = normal;');
        shader.fragmentShader = 'uniform float voxelEdges; uniform vec3 voxelScale; uniform vec3 voxelOrigin; varying vec3 vVoxelPosition; varying vec3 vVoxelNormal;\n' + shader.fragmentShader;
        shader.fragmentShader = shader.fragmentShader.replace('#include <dithering_fragment>', `
          vec3 coord = (vVoxelPosition + voxelOrigin) / voxelScale;
          vec3 gridDistance = abs(fract(coord - 0.5) - 0.5) / max(fwidth(coord), vec3(0.0001));
          vec3 axisNormal = abs(vVoxelNormal);
          float edge = axisNormal.y > 0.5 ? min(gridDistance.x, gridDistance.z)
            : (axisNormal.x > 0.5 ? min(gridDistance.y, gridDistance.z) : min(gridDistance.x, gridDistance.y));
          gl_FragColor.rgb *= mix(1.0, 0.73 + 0.27 * smoothstep(0.0, 1.0, edge), voxelEdges);
          #include <dithering_fragment>`);
      };
      return material;
    }
    function install(result, reset) {
      if (!renderer || !dialog.open) return;
      disposeObject(group);
      group = new T.Group(); scene.add(group); marker = null;
      meshData = result;
      const terrain = new T.Mesh(bufferGeometry(result.terrain), surfaceMaterial(result));
      terrain.name = 'voxel-terrain'; group.add(terrain);
      water = new T.Mesh(bufferGeometry(result.water), new T.MeshLambertMaterial({
        vertexColors: true, transparent: true, opacity: Number($('opacity').value) / 100,
        depthWrite: false, side: T.DoubleSide,
      }));
      water.name = 'voxel-water'; water.visible = Number($('opacity').value) > 0;
      group.add(water);
      const base = new T.Mesh(new T.BoxGeometry(result.width, result.quantum, result.depth),
        new T.MeshLambertMaterial({color: 0x504a43}));
      base.position.y = result.base - result.quantum / 2; group.add(base);
      if (reset) resetCamera();
      if (selection) showSelection(selection);
      $('stats').textContent = `${data.width} × ${data.height} columns · ${result.faces.toLocaleString()} exposed faces. Source: ${data.source_width} × ${data.source_height} cells. ${region ? 'Regional view.' : 'Whole world.'}`;
      $('legend').textContent = legends[$('mode').value];
      $('export').disabled = false;
      $('dialog').dataset.ready = 'true';
      status(''); invalidate();
    }
    function build(reset = false) {
      if (!data || !dialog.open || contextLost) return;
      worker?.terminate(); worker = null;
      const token = ++generation;
      $('export').disabled = true;
      $('dialog').dataset.ready = 'false';
      status('Building voxel terrain…');
      const current = () => token === generation && dialog.open && !contextLost;
      const finish = result => {
        if (!current()) return;
        try { install(result, reset); }
        catch (error) { fail(error.message); }
      };
      try {
        if (!root.Worker) { finish(geometry.build(data, options())); return; }
        const running = new Worker('voxel-worker.js'); worker = running;
        running.onmessage = event => {
          running.terminate(); if (worker === running) worker = null;
          if (!current()) return;
          if (event.data.error) fail(event.data.error);
          else finish(event.data.result);
        };
        running.onerror = () => {
          running.terminate(); if (worker === running) worker = null;
          if (current()) fail('The terrain worker could not start. Reload terrain to try again.');
        };
        running.postMessage({data, options: options()});
      } catch (error) { if (current()) fail(error.message); }
    }
    function fail(message) {
      status(message || 'Could not load terrain. Use Reload terrain to try again.');
      $('dialog').dataset.ready = 'false'; $('export').disabled = true;
    }
    async function load() {
      if (!dialog.open || !world) return;
      cancelWork();
      const token = generation;
      controller = new AbortController();
      selection = null; data = null;
      // Never leave stale terrain pickable during a world/region request.
      disposeObject(group); group = null; water = null; marker = null; meshData = null;
      $('region').disabled = true; $('export').disabled = true;
      $('dialog').dataset.ready = 'false';
      $('inspection').textContent = 'Click or tap terrain to read its saved cell.';
      $('stats').textContent = '';
      $('whole').disabled = !region;
      status('Loading saved terrain…'); invalidate();
      try {
        initScene();
        const query = new URLSearchParams({detail: $('detail').value});
        if (region) Object.entries(region).forEach(([key, value]) => query.set(key, String(value)));
        const response = await fetch(`/api/worlds/${encodeURIComponent(world.id)}/voxels?${query}`, {signal: controller.signal});
        const payload = await response.json();
        if (token !== generation || !dialog.open) return;
        if (!response.ok) throw new Error(payload.error || 'Could not load saved terrain.');
        if (payload.world_id !== world.id || (world.active_revision && payload.active_revision !== world.active_revision)) {
          throw new Error('The world revision changed. Close this viewer and reopen the world.');
        }
        geometry.validate(payload); data = payload;
        build(true);
      } catch (error) {
        if (error.name !== 'AbortError' && token === generation && dialog.open) fail(error.message);
      }
    }
    function showSelection(cell) {
      if (!group || !meshData) return;
      selection = cell;
      const f = data.fields, i = cell.index;
      const waterKind = f.elevation[i] <= 0 ? 'Ocean' : f.lake[i] ? 'Lake' : f.is_river[i] ? 'River' : 'Land';
      $('inspection').textContent = `${cell.lat.toFixed(2)}° latitude · ${cell.lon.toFixed(2)}° longitude\n`
        + `${f.elevation[i].toLocaleString()} m · ${data.biomes[f.biome_id[i]].name}\n`
        + `${f.temp_annual[i].toFixed(1)} °C · ${Math.round(f.precip_annual[i]).toLocaleString()} mm/year\n`
        + `${waterKind}${f.realm[i] >= 0 ? ` · Territory ${f.realm[i] + 1}` : ''}`;
      $('region').disabled = false;
      disposeObject(marker);
      marker = new T.Mesh(new T.BoxGeometry(meshData.cell * 1.04, .18, meshData.cell * 1.04),
        new T.MeshBasicMaterial({color: 0xffdc82, depthTest: false, transparent: true, opacity: .8}));
      marker.renderOrder = 10;
      marker.position.set((cell.x + .5 - data.width / 2) * meshData.cell,
        Math.max(meshData.levels[i], water?.visible && f.elevation[i] <= 0 ? 0 : -Infinity) + .15,
        (cell.z + .5 - data.height / 2) * meshData.cell);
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
        const cell = geometry.cellAt(data, meshData.cell, point);
        if (cell) showSelection(cell);
      }
    }
    function pan(dx, dy) {
      if (!target || !camera) return;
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
      distance = Math.max(5, Math.min(fitDistance * 5, distance * factor)); invalidate();
    }
    function pointerSnapshot() {
      const points = Array.from(pointers.values());
      const a = points[0], b = points[1] || a;
      return {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y)};
    }
    listen(canvas, 'pointerdown', event => {
      if (!renderer || event.button > 2) return;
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
      else { theta -= dx * .006; phi = Math.max(.015, Math.min(1.52, phi - dy * .006)); }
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
        else { theta -= dx * .008; phi = Math.max(.015, Math.min(1.52, phi - dy * .008)); }
        invalidate();
      }
    });
    listen(canvas, 'webglcontextlost', event => {
      event.preventDefault();
      if (!renderer || !dialog.open) return;
      contextLost = true; cancelWork(); stopFrame();
      fail('The graphics context was lost. Use Reload terrain to recover.');
    });
    listen(document, 'visibilitychange', () => { if (document.hidden) stopFrame(); else invalidate(); });
    listen($('close'), 'click', close);
    listen(dialog, 'cancel', event => { event.preventDefault(); close(); });
    listen(dialog, 'close', () => { if (!dialog.open) close(); });
    listen(trigger, 'click', () => {
      if (disposed || dialog.open || document.body.dataset.worldState !== 'saved') return;
      world = getWorld(); if (!world?.id) return;
      region = null;
      $('world-name').textContent = `${world.name || 'Saved world'} · ${world.active_revision || 'Saved terrain'}`;
      $('rotate').checked = false;
      dialog.showModal(); load();
    });
    listen(canvas, 'webglcontextrestored', () => {
      if (dialog.open && contextLost) { destroyScene(); load(); }
    });
    listen($('retry'), 'click', () => { destroyScene(); load(); });
    listen($('whole'), 'click', () => { region = null; load(); });
    listen($('region'), 'click', () => {
      if (!selection) return;
      region = {lat: selection.lat, lon: selection.lon, span: Number($('span').value)}; load();
    });
    listen($('detail'), 'change', load);
    ['mode', 'step', 'seafloor', 'inland'].forEach(id => listen($(id), 'change', () => build()));
    listen($('relief'), 'input', () => {
      $('relief-value').value = `${$('relief').value}×`;
      clearTimeout(debounce); debounce = setTimeout(() => build(), 130);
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
    listen($('light'), 'change', lighting);
    listen($('camera'), 'change', setCamera);
    listen($('rotate'), 'change', () => { stopFrame(); invalidate(); });
    listen($('reset'), 'click', () => resetCamera());
    listen($('top'), 'click', () => resetCamera(true));
    listen($('export'), 'click', () => {
      if (!renderer || !meshData || contextLost) return;
      try {
        updateCamera(); renderer.render(scene, camera);
        const filename = `${world.id}-voxels-${$('mode').value}.png`;
        canvas.toBlob(blob => {
          if (!blob) { status('Could not create the PNG. Try again.'); return; }
          const link = document.createElement('a'), url = URL.createObjectURL(blob);
          link.href = url; link.download = filename;
          link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
        }, 'image/png');
      } catch (_) { status('Could not save the PNG. Try reloading terrain.'); }
    });
    return {
      close,
      syncWorld(next = getWorld()) {
        if (dialog.open && (!next || next.id !== world?.id
            || next.active_revision !== world?.active_revision)) close();
      },
      dispose() { disposed = true; close(); listeners.splice(0).forEach(remove => remove()); },
    };
  }
  return {create};
}));

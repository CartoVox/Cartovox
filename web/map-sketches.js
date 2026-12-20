/* A world-owned personal layer. Whole-world marks use degrees; fixed plates
   and frame maps use fractions of their own sheet. */
(function () {
  'use strict';

  const t = key => globalThis.AtlasInterfaceLanguage?.t(key) ?? key;
  const byId = id => document.getElementById(id);
  const geometry = () => globalThis.AtlasMapGeometry;
  const defaultInk = '#ffe194';
  const frameKey = key => key.startsWith('map:frame:');
  let world;

  function projectPoint(point, geographic) {
    if (geographic) return geometry().latLonToFraction(point[1], point[0]);
    return { x: point[0], y: point[1] };
  }

  function projectedMarks(marks, geographic) {
    // Where a freehand stroke steps between faces a butterfly or the
    // icosahedron has parted, it is lifted there rather than drawn over the
    // gap; a two-point line or arrow is the straight mark the author drew.
    const lens = globalThis.AtlasMapProjection;
    const faceted = geographic && Boolean(lens?.isActive?.() && lens.activeTears);
    return marks.map(mark => ({
      ...mark, geographic,
      points: mark.points.map(point => projectPoint(point, geographic)),
      parted: faceted && mark.points.length > 2 ? mark.points.map((point, index) => index > 0
        && lens.activeTears(mark.points[index - 1][0], mark.points[index - 1][1], point[0], point[1])) : null,
    }));
  }

  function paint(ctx, marks, plate) {
    const { left, top, width, height } = plate;
    const scale = Math.max(0.6, width / 1000);
    ctx.save();
    ctx.beginPath();
    ctx.rect(left, top, width, height);
    ctx.clip();
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    for (const mark of marks) {
      const points = mark.points.map(point => point && ({
        x: left + point.x * width, y: top + point.y * height,
      }));
      const [a, b] = points;
      if (!a) continue;
      ctx.strokeStyle = mark.color;
      ctx.fillStyle = mark.color;
      ctx.lineWidth = 2.8 * scale;
      ctx.setLineDash(mark.kind === 'route' ? [7 * scale, 6 * scale] : []);
      if (mark.kind === 'text') {
        ctx.font = `600 ${16 * scale}px system-ui, sans-serif`;
        ctx.textBaseline = 'bottom';
        ctx.strokeStyle = '#302421';
        ctx.lineWidth = 3 * scale;
        ctx.strokeText(mark.text, a.x, a.y);
        ctx.fillText(mark.text, a.x, a.y);
        continue;
      }
      ctx.beginPath();
      if (mark.kind === 'ellipse' && b) {
        ctx.ellipse((a.x + b.x) / 2, (a.y + b.y) / 2,
          Math.abs(a.x - b.x) / 2, Math.abs(a.y - b.y) / 2, 0, 0, 2 * Math.PI);
      } else if (mark.kind === 'rectangle' && b) {
        ctx.rect(a.x, a.y, b.x - a.x, b.y - a.y);
      } else {
        let previous = null;
        points.forEach((point, index) => {
          if (point) {
            if (previous && !mark.parted?.[index]
              && (!mark.geographic || Math.abs(previous.x - point.x) < width / 2)) ctx.lineTo(point.x, point.y);
            else ctx.moveTo(point.x, point.y);
          }
          previous = point;
        });
        if (mark.kind === 'arrow' && b && (!mark.geographic || Math.abs(a.x - b.x) < width / 2)) {
          const angle = Math.atan2(b.y - a.y, b.x - a.x);
          for (const side of [-1, 1]) {
            ctx.moveTo(b.x, b.y);
            ctx.lineTo(b.x - 12 * scale * Math.cos(angle + side * 0.5),
              b.y - 12 * scale * Math.sin(angle + side * 0.5));
          }
        }
      }
      ctx.stroke();
    }
    ctx.restore();
  }

  async function request(worldId, key, document) {
    const url = `/api/worlds/${encodeURIComponent(worldId)}/map-sketches`;
    const response = document
      ? await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ layer: key, ...document }) })
      : await fetch(`${url}?layer=${encodeURIComponent(key)}`);
    const contents = await response.json();
    if (!response.ok) {
      const error = new Error(t(contents.i18n?.error?.key || contents.error));
      error.status = response.status;
      throw error;
    }
    return contents;
  }

  function layer({ name, image, scope, worldId, view, exportWorld }) {
    const dock = byId(`${name}-sketch-tools`);
    const canvas = byId(`${name}-sketch-overlay`);
    const toggle = byId(`${name}-sketch-toggle`);
    const toolbar = byId('sketch-toolbar').content.firstElementChild.cloneNode(true);
    dock.append(toolbar);
    const control = key => toolbar.querySelector(`[data-sketch-${key}]`);
    const tool = control('kind');
    const note = control('note');
    const show = control('show');
    const opacity = control('opacity');
    opacity?.addEventListener('input', () => { canvas.style.opacity = String(opacity.value / 100); });
    const include = control('export');
    const undo = control('undo');
    const redo = control('redo');
    const status = control('status');
    const download = control('picture');
    let current;
    let drawing;
    let frame = 0;
    const cache = new Map();

    function geographic() {
      return name === 'world' && current && !frameKey(current.key);
    }

    function layout() {
      return geometry()?.geoRectInLayout(image, name === 'world' ? view()?.geo_frame : null);
    }

    function preview() {
      const marks = current?.document?.marks || [];
      // The plate's box only when the layer can show: a world opens with
      // every layer empty and asked for it (a forced layout of the whole
      // page) once a layer for nothing.
      const shown = show.checked && (drawing || marks.length || !toolbar.hidden);
      const r = shown ? layout() : null;
      canvas.hidden = !shown || !r?.width;
      canvas.classList.toggle('is-drawing', !toolbar.hidden && show.checked
        && Boolean(current?.document && !current.busy && !current.stale));
      if (canvas.hidden) return;
      Object.assign(canvas.style, {
        left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px`,
      });
      const ratio = Math.min(globalThis.devicePixelRatio || 1, 2);
      const width = Math.max(1, Math.round(r.width * ratio));
      const height = Math.max(1, Math.round(r.height * ratio));
      if (canvas.width !== width) canvas.width = width;
      if (canvas.height !== height) canvas.height = height;
      const ctx = canvas.getContext('2d');
      ctx.clearRect(0, 0, width, height);
      paint(ctx, projectedMarks(drawing ? [...marks, drawing.mark] : marks, geographic()),
        { left: 0, top: 0, width, height });
    }

    function refreshControls() {
      const blocked = !current?.document || current.busy || current.stale;
      tool.disabled = blocked;
      note.disabled = blocked;
      undo.disabled = blocked || !current.undo.length;
      redo.disabled = blocked || !current.redo.length;
      download.disabled = blocked;
      status.textContent = current?.error || (current?.busy ? t('Saving sketches…')
        : current?.document ? '' : t('Loading sketches…'));
      preview();
    }

    async function load(entry) {
      try {
        entry.document = await request(entry.world, entry.key);
      } catch (error) {
        entry.error = error.message;
        entry.stale = true;
      }
      if (current === entry) refreshControls();
    }

    function sync() {
      frame = 0;
      const id = worldId();
      const key = scope();
      toggle.hidden = !id || !key;
      if (id !== current?.world || key !== current?.key) {
        drawing = null;
        const identity = JSON.stringify([id, key]);
        current = id && key ? cache.get(identity) : null;
        if (id && key && !current) {
          current = { world: id, key, undo: [], redo: [] };
          cache.set(identity, current);
          void load(current);
        }
        toolbar.hidden = true;
        include.checked = false;
        show.checked = true;
        toggle.setAttribute('aria-expanded', 'false');
      }
      refreshControls();
    }

    function schedule() {
      if (!frame) frame = requestAnimationFrame(sync);
    }

    async function save(next, mode) {
      const entry = current;
      if (!entry?.document || entry.busy || entry.stale) return;
      const prior = entry.document;
      entry.busy = true;
      entry.error = '';
      refreshControls();
      try {
        entry.document = await request(entry.world, entry.key, { revision: prior.revision, marks: next });
        if (entry.document.revision !== prior.revision) {
          if (mode === 'undo') {
            entry.undo.pop();
            entry.redo.push(prior.marks);
          } else {
            if (mode === 'redo') entry.redo.pop();
            else entry.redo.length = 0;
            entry.undo.push(prior.marks);
            if (entry.undo.length > (globalThis.AtlasUndoDepth?.steps?.(25) ?? 25)) entry.undo.shift();
          }
        }
      } catch (error) {
        entry.error = error.message;
        entry.stale = error.status === 409;
      } finally {
        entry.busy = false;
        if (current === entry) refreshControls();
      }
    }

    function point(event) {
      const r = canvas.getBoundingClientRect();
      const clamp = value => Math.max(0, Math.min(1, value));
      if (geographic()) {
        const coordinate = geometry().pointToLatLon(r, event.clientX, event.clientY, { clamp: true });
        return coordinate ? [coordinate.lon, coordinate.lat] : null;
      }
      return [clamp((event.clientX - r.left) / r.width), clamp((event.clientY - r.top) / r.height)];
    }

    toggle.addEventListener('click', () => {
      const menu = toggle.closest('details');
      if (menu) menu.open = false;
      if (!toolbar.hidden) return closeTools();
      toolbar.hidden = false;
      toggle.setAttribute('aria-expanded', String(!toolbar.hidden));
      if (!toolbar.hidden && current?.stale) {
        current.stale = false;
        current.error = '';
        current.document = null;
        current.undo.length = current.redo.length = 0;
        void load(current);
      }
      refreshControls();
    });
    control('close').addEventListener('click', () => {
      toggle.click();
      const menuTrigger = toggle.closest('details')?.querySelector('summary');
      (menuTrigger || toggle).focus();
    });
    tool.addEventListener('change', () => {
      control('note-label').hidden = tool.value !== 'text';
      if (!control('note-label').hidden) note.focus();
    });
    show.addEventListener('change', preview);
    undo.addEventListener('click', () => save(current.undo.at(-1), 'undo'));
    redo.addEventListener('click', () => save(current.redo.at(-1), 'redo'));
    canvas.addEventListener('pointerdown', event => {
      if (event.button !== 0 || drawing || !current?.document || current.busy) return;
      const first = point(event);
      if (!first) return;
      event.preventDefault();
      event.stopPropagation();
      const mark = { kind: tool.value, color: defaultInk, points: [first] };
      if (mark.kind === 'text') {
        if (note.value.trim()) {
          mark.text = note.value.trim();
          void save([...current.document.marks, mark]);
        } else note.focus();
        return;
      }
      canvas.setPointerCapture(event.pointerId);
      drawing = { pointer: event.pointerId, pixels: [event.clientX, event.clientY], mark };
    });
    canvas.addEventListener('pointermove', event => {
      if (drawing?.pointer !== event.pointerId) return;
      event.stopPropagation();
      const { mark, pixels } = drawing;
      if (Math.hypot(pixels[0] - event.clientX, pixels[1] - event.clientY) < 3) return;
      const next = point(event);
      if (!next) return;
      drawing.pixels = [event.clientX, event.clientY];
      if (mark.kind === 'pen' || mark.kind === 'route') {
        if (mark.points.length < 800) mark.points.push(next);
      } else {
        mark.points[1] = next;
      }
      preview();
    });
    canvas.addEventListener('pointerup', event => {
      if (drawing?.pointer !== event.pointerId) return;
      event.stopPropagation();
      const { mark } = drawing;
      drawing = null;
      if (mark.points.length > 1) void save([...current.document.marks, mark]);
      else preview();
    });
    canvas.addEventListener('lostpointercapture', () => {
      drawing = null;
      preview();
    });
    canvas.addEventListener('click', event => event.stopPropagation());
    canvas.addEventListener('dblclick', event => event.stopPropagation());

    function picture() {
      if (!include.checked || !current?.document) return null;
      const marks = projectedMarks(current.document.marks, geographic());
      const alpha = Number(opacity?.value || 100) / 100;
      return (ctx, plate) => {
        ctx.save();
        ctx.globalAlpha = alpha;
        paint(ctx, marks, plate);
        ctx.restore();
      };
    }

    download.addEventListener('click', async () => {
      if (exportWorld?.()) return;
      try {
        const source = image.currentSrc || image.src;
        const output = document.createElement('canvas');
        output.width = image.naturalWidth;
        output.height = image.naturalHeight;
        const ctx = output.getContext('2d');
        ctx.drawImage(image, 0, 0);
        const plate = geometry().geoRect({ left: 0, top: 0, width: output.width,
          height: output.height }, output.width, output.height, view()?.geo_frame);
        picture()?.(ctx, plate);
        const blob = await new Promise(resolve => output.toBlob(resolve, 'image/png'));
        if (!blob) throw new Error(t('Could not download the sketch picture'));
        const link = document.createElement('a');
        link.download = (source.split('/').at(-1).split('?')[0].replace(/\.\w+$/, '') || 'map') + '-picture.png';
        link.href = URL.createObjectURL(blob);
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      } catch {
        status.textContent = t('Could not download the sketch picture');
      }
    });

    const observer = new MutationObserver(schedule);
    observer.observe(image, { attributes: true, attributeFilter: ['style', 'src', 'data-sketch-plate'] });
    const resize = new ResizeObserver(schedule);
    resize.observe(image);
    image.addEventListener('load', schedule);
    sync();
    function closeTools() {
      if (toolbar.hidden) return;
      toolbar.hidden = true;
      drawing = null;
      toggle.setAttribute('aria-expanded', 'false');
      refreshControls();
    }
    return { picture, closeTools };
  }

  function init({ state, currentMapView, exportWorld }) {
    if (world || !byId('sketch-toolbar')) return;
    const worldId = () => state.activeWorldId;
    world = layer({
      name: 'world', image: byId('active-map-img'), worldId, view: currentMapView, exportWorld,
      scope: () => {
        const view = currentMapView();
        if (!view || view.available === false || !view.id) return '';
        return view.layout === 'world-map' || !view.layout ? `map:${view.id}` : `map:frame:${view.id}`;
      },
    });
    const image = byId('atlas-plate-img');
    layer({
      name: 'plate', image, worldId, view: () => null,
      scope: () => image.dataset.sketchPlate
        ? `plate:${image.dataset.sketchPlate.split('?')[0]}` : '',
    });
  }

  globalThis.AtlasMapSketches = Object.freeze({ init, worldPicture: () => world?.picture(),
    closeWorldTools: () => world?.closeTools() });
}());

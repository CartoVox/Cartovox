/* Box a passage in the selected build preview. Both results are registered
   native grids and the finer, interpolated shoreline are returned only for
   the user's comparison. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCandidateStrait = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (_, name) => values[name] ?? '');
  const clamp = (value, min, max) => Math.max(min, Math.min(value, max));
  const wrap = value => ((value % 1) + 1) % 1;
  const MIN_X = 1 / 360, MIN_Y = 1 / 180;
  const MAX_X = 1 / 6, MAX_Y = 1 / 3;

  function rectangle(left, top, width, height) {
    width = clamp(width, MIN_X, MAX_X);
    height = clamp(height, MIN_Y, MAX_Y);
    return [wrap(left), clamp(top, 0, 1 - height), width, height];
  }

  function create({document, fetch, inputs}) {
    const node = id => document.getElementById(id);
    const dialog = () => node('candidate-strait-dialog');
    const map = () => node('candidate-strait-map');
    const results = () => node('candidate-strait-results');
    const message = () => node('candidate-strait-status');
    const compare = () => node('candidate-strait-compare');
    const trace = () => node('candidate-strait-trace');
    let frame = null, box = null, drag = null, requestId = 0, compared = null;

    function place(el, [left, top, width, height]) {
      Object.assign(el.style, {left: `${left * 100}%`, top: `${top * 100}%`,
        width: `${width * 100}%`, height: `${height * 100}%`});
    }

    function draw(next) {
      box = next;
      compared = null;
      requestId += 1;
      results().hidden = true;
      message().textContent = '';
      compare().disabled = false;
      const [left, top, width, height] = box;
      const marks = map().querySelectorAll('.candidate-strait-box');
      place(marks[0], [left, top, Math.min(1 - left, width), height]);
      const wrapped = Math.max(0, left + width - 1);
      marks[1].hidden = wrapped === 0;
      if (wrapped) place(marks[1], [0, top, wrapped, height]);
      const degrees = value => globalThis.AtlasFormatting?.localDecimal?.(value.toFixed(1)) ?? value.toFixed(1);
      node('candidate-strait-extent').textContent = t('{width}° across × {height}° down', {
        width: degrees(width * 360), height: degrees(height * 180),
      });
    }

    function start() {
      if (!frame || !dialog() || dialog().open) return;
      node('candidate-strait-map-image').src = frame.preview.thumbnail;
      const [x, y] = frame.preview.preview?.detail_focus || [.5, .5];
      draw(rectangle(x - .025, y - .05, .05, .10));
      dialog().showModal();
      map().focus();
    }

    function sync(next, isCandidate) {
      const trigger = node('btn-inspect-candidate-strait');
      if (!trigger) return;
      if (frame?.key !== next?.key && dialog()?.open) dialog().close();
      frame = next;
      trigger.hidden = !isCandidate;
      const state = globalThis.AtlasInteractionState;
      if (state) state.setDisabled(trigger, !next,
        isCandidate ? 'Drawing the preview…' : 'Pick a candidate first');
      else trigger.disabled = !next;
    }

    function point(event) {
      const bounds = map().getBoundingClientRect();
      return [clamp((event.clientX - bounds.left) / bounds.width, 0, 1),
        clamp((event.clientY - bounds.top) / bounds.height, 0, 1)];
    }

    function dragBox(event) {
      const [x, y] = point(event);
      const [first, top] = drag.point;
      const spread = Math.abs(first - x);
      const crosses = spread > .5;
      draw(rectangle(crosses ? Math.max(first, x) : Math.min(first, x),
        Math.min(top, y), crosses ? 1 - spread : spread, Math.abs(top - y)));
    }

    function onKey(event) {
      const delta = {ArrowLeft: [-2, 0], ArrowRight: [2, 0], ArrowUp: [0, -2], ArrowDown: [0, 2]}[event.key];
      if (!box || !delta) return;
      event.preventDefault();
      const [x, y, w, h] = box, [dx, dy] = delta;
      draw(event.shiftKey ? rectangle(x, y, w + dx / 360, h + dy / 180)
        : rectangle(x + dx / 360, y + dy / 180, w, h));
    }

    function renderView(which, view, ratio, native = view) {
      const plate = node(`candidate-strait-${which}-plate`);
      plate.style.aspectRatio = String(ratio);
      plate.style.setProperty('--strait-ratio', String(ratio));
      const image = plate.querySelector('img');
      place(image, view.placement);
      image.src = view.picture;
      node(`candidate-strait-${which}-grid`).textContent = t('{width} × {height} world grid · {columns} × {rows} in box', {
        width: native.resolution[0], height: native.resolution[1], columns: native.cells[0], rows: native.cells[1],
      });
      const withheld = view === native ? 'Too few cells' : 'Unresolved';
      const crossing = (axes, positive) => ({
        across: word(axes.west_east, positive), down: word(axes.north_south, positive),
      });
      function word(value, positive) {
        return value === null ? t(withheld) : value ? t(positive) : t('Blocked');
      }
      node(`candidate-strait-${which}-water`).textContent = t(
        'Water crossing · west–east: {across} · north–south: {down}', crossing(view.water, 'Water passes'));
      if (which === 'build') {
        node('candidate-strait-build-land').textContent = t(
          'Land crossing · west–east: {across} · north–south: {down}', crossing(view.land, 'Land connects'));
        node('candidate-strait-trace-note').hidden = view === native;
      }
    }

    function renderBuild() {
      if (!compared) return;
      const { data, ratio } = compared;
      const traced = trace().checked;
      renderView('build', traced ? data.trace : data.build, ratio, data.build);
      const axes = ['west_east', 'north_south'];
      const different = (first, second) => axes.some(key => first[key] !== null && second[key] !== null
        && first[key] !== second[key]);
      const interpolatedChange = traced && (different(data.trace.water, data.build.water)
        || different(data.trace.land, data.build.land));
      const nativeChange = different(data.shortlist.water, data.build.water);
      message().textContent = interpolatedChange ? t('Tracing between cells changes a crossing in the build grid.')
        : nativeChange ? t('The grids disagree on whether water crosses this box.') : '';
    }

    async function inspect() {
      if (!frame || !box || compare().disabled) return;
      const mine = ++requestId;
      results().hidden = true;
      message().textContent = t('Comparing native grids…');
      compare().disabled = true;
      try {
        const response = await fetch('/api/preview/strait', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...inputs({candidate: frame.choice}), seed: frame.seed,
            preset: frame.preset, tier: frame.tier, shortlist: frame.shortlist,
            inputs_hash: frame.hash, box,
            ...(frame.edited ? {candidate_shape: frame.edited.accepted, choice_id: frame.choice,
              size: frame.edited.size} : {})}),
        });
        const data = await response.json();
        if (mine !== requestId || !dialog().open) return;
        if (!response.ok) throw Error(globalThis.AtlasInterfaceLanguage?.say(data.i18n?.error, data.error) || data.error);
        const [,, wide, tall] = data.box, ratio = wide * 2 / tall;
        compared = {data, ratio};
        renderView('shortlist', data.shortlist, ratio);
        renderBuild();
        results().hidden = false;
      } catch (error) {
        if (mine === requestId) message().textContent = error.message || t('Could not compare this passage.');
      } finally {
        if (mine === requestId) compare().disabled = false;
      }
    }

    function init(listen) {
      if (!dialog()) return;
      listen(node('btn-inspect-candidate-strait'), 'click', start);
      listen(node('candidate-strait-close'), 'click', () => dialog().close());
      listen(dialog(), 'close', () => {
        requestId += 1;
        drag = null;
        if (!node('btn-inspect-candidate-strait')?.hidden) node('btn-inspect-candidate-strait')?.focus();
      });
      listen(compare(), 'click', inspect);
      listen(trace(), 'change', renderBuild);
      listen(map(), 'keydown', onKey);
      listen(map(), 'pointerdown', event => {
        if (event.button !== 0 || drag) return;
        drag = {id: event.pointerId, point: point(event)};
        map().setPointerCapture(event.pointerId);
      });
      listen(map(), 'pointermove', event => {
        if (drag?.id === event.pointerId) dragBox(event);
      });
      listen(map(), 'pointerup', event => {
        if (drag?.id !== event.pointerId) return;
        dragBox(event);
        drag = null;
      });
      listen(map(), 'lostpointercapture', () => { drag = null; });
    }

    function close() {
      if (dialog()?.open) dialog().close();
    }

    return {init, sync, close};
  }

  return {create};
}));

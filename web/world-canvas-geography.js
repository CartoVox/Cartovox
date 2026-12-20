/* Per-editor geography actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasGeography = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function geographyModule() {
    'use strict';
    const { canvasToScreen, fitView } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function create(environment) {
      const { actions, cancel, node, schedule, state, win } = environment;


      /* ---- geography notes ---------------------------------------------
         Rivers that climb, split or join two seas, ranges in a ruler line,
         coasts like a coin: read from the drawing a moment after it stops
         changing (web/geography-checks.js), counted on the Geography
         button, listed in a panel over the stage. */
      let geoTimer = null;

      let geoSignature = '';

      let geoResult = { notes: [], mistakes: 0, tips: 0 };

      let geoMarker = null;


      function geographyInput() {
        if (!state.field) return null;
        const size = state.width * state.height;
        const layer = state.rangeLayer && state.rangeLayer.length === size
          ? state.rangeLayer : null;
        let ground = state.field;
        if (layer) {
          ground = new Float32Array(size);
          for (let i = 0; i < size; i += 1) ground[i] = Math.min(1, state.field[i] + layer[i]);
        }
        return { ground, base: state.field, width: state.width, height: state.height,
          rivers: state.rivers, ranges: state.ranges };
      }


      function runGeography() {
        geoTimer = null;
        const checks = win?.AtlasGeographyChecks;
        const input = geographyInput();
        const previous = geoResult.notes;
        geoResult = checks && input ? checks.check(input)
          : { notes: [], mistakes: 0, tips: 0 };
        // A new misplaced feature gets the same ring as Show on map,
        // without taking the camera away from the author's brush.
        const issue = geoResult.notes.find(note => note.kind === 'mistake' &&
          !previous.some(old => old.title === note.title && old.x === note.x && old.y === note.y));
        if (issue && state.open) markIssue(issue);
        renderGeography();
      }


      function scheduleGeography() {
        const signature = [state.width, state.height, state.strokes,
          state.history.length, state.rivers.length, state.ranges.length,
          Boolean(state.field)].join('|');
        if (signature === geoSignature) return;
        geoSignature = signature;
        if (geoTimer) cancel(geoTimer);
        geoTimer = schedule(runGeography, 700);
      }


      function renderGeography() {
        const button = node('world-canvas-check');
        const panel = node('world-canvas-checks');
        const count = geoResult.notes.length;
        if (button) {
          button.textContent = count ? t('Geography · {count}', { count }) : t('Geography');
          button.classList?.toggle('has-mistakes', geoResult.mistakes > 0);
          button.setAttribute?.('aria-label', count
            ? t('Geography notes: {mistakes}, {tips}', {
              mistakes: geoResult.mistakes === 1 ? t('1 mistake') : t('{count} mistakes', { count: geoResult.mistakes }),
              tips: geoResult.tips === 1 ? t('1 tip') : t('{count} tips', { count: geoResult.tips }) })
            : t('Geography notes: nothing to flag'));
        }
        if (!panel || panel.hidden) return;
        const escape = value => String(value).replace(/[&<>"]/g, char => (
          { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[char]);
        panel.innerHTML = `<div class="world-canvas-checks-head"><strong data-i18n="Geography notes">Geography notes</strong>
            <button type="button" class="icon-btn" data-geo-close data-panel-close aria-label="Close geography notes" data-i18n-attrs="aria-label">×</button></div>
          ${count ? `<ol>${geoResult.notes.map((note, index) => `
            <li class="is-${note.kind}"><span class="geo-kind">${escape(note.kind === 'mistake' ? t('Mistake') : t('Tip'))}</span>
              <strong>${escape(t(note.title))}</strong><p>${escape(t(note.detail))}</p>
              <button type="button" class="text-btn" data-geo-show="${index}" data-i18n="Show on the map">Show on the map</button></li>`).join('')}</ol>`
            : '<p class="side-note" data-i18n="Nothing to flag: rivers run downhill to one sea, and the ranges and coasts read as grown rather than drawn.">Nothing to flag: rivers run downhill to one sea, and the ranges and coasts read as grown rather than drawn.</p>'}`;
      }


      function toggleGeography(open) {
        const panel = node('world-canvas-checks');
        const button = node('world-canvas-check');
        if (!panel) return;
        panel.hidden = open === undefined ? !panel.hidden : !open;
        button?.setAttribute?.('aria-expanded', String(!panel.hidden));
        if (!panel.hidden) runGeography();
      }


      function showGeographyNote(index) {
        const note = geoResult.notes[Number(index)];
        if (!note) return;
        const { width: sw, height: sh } = actions.stageSize();
        const zoom = Math.max(state.view.zoom, fitView(sw, sh, state.width, state.height).zoom * 2.5);
        state.view = { zoom, x: sw / 2 - note.x * zoom, y: sh / 2 - note.y * zoom };
        markIssue(note);
      }

      function markIssue(note) {
        geoMarker = { x: note.x, y: note.y, until: Date.now() + 2600 };
        actions.requestDraw();
        schedule(actions.requestDraw, 2700);
      }


      function drawGeographyMarker(ctx) {
        if (!geoMarker || Date.now() > geoMarker.until) {
          geoMarker = null;
          return;
        }
        const [px, py] = canvasToScreen(state.view, geoMarker.x, geoMarker.y);
        ctx.save();
        ctx.beginPath();
        ctx.arc(px, py, 18, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(255,196,92,0.95)';
        ctx.lineWidth = 3;
        ctx.stroke();
        ctx.restore();
      }
      return {
        geographyInput, runGeography, scheduleGeography, renderGeography, toggleGeography,
        showGeographyNote, drawGeographyMarker,
      };
    }
    return { create };
}));

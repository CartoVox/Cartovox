/* CartoVox local-only tester report and annotated map capture controller. */
(function attachAtlasTesterReports(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTesterReports = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function testerReportsModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
      const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
      // Interface text in the reader's language (web/interface-language.js).
      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      /* A globe names a place by latitude and longitude. A disc has a hub;
         a flat sheet has a middle. */
      function shapedPlace(place) {
        const point = { lat: Number(place.latitude), lon: Number(place.longitude) };
        const onDisc = globalThis.AtlasMapGeometry?.discPointText?.(point);
        if (onDisc) return onDisc;
        const sheet = globalThis.AtlasFlatSheet;
        if (!(sheet && Number(sheet.width_km) > 0 && Number(sheet.height_km) > 0
            && Number.isFinite(point.lat) && Number.isFinite(point.lon))) return null;
        const east = (point.lon + 180) / 360 * Number(sheet.width_km) - Number(sheet.width_km) / 2;
        const north = point.lat / 90 * (Number(sheet.height_km) / 2);
        const values = { east: Math.round(Math.abs(east)), north: Math.round(Math.abs(north)) };
        if (east >= 0) {
          return north >= 0
            ? t('{east} km east and {north} km north of the middle', values)
            : t('{east} km east and {north} km south of the middle', values);
        }
        return north >= 0
          ? t('{east} km west and {north} km north of the middle', values)
          : t('{east} km west and {north} km south of the middle', values);
      }
      const report = {
        catalog: null,
        place: null,
        share: null,
        answers: {},
        drawing: false,
        hasShot: false,
      };
      const ownedListeners = [];
      let initialized = false;
      let canvasInitialized = false;
      let catalogPromise = null;
      let openVersion = 0;
      let previewVersion = 0;
      let writeVersion = 0;

      /* The buttons that collect or save a report say so while the server
         works, and refuse a second press that would write it twice. Node
         tests have no window, so the task simply runs there. */
      const trackWork = (task, options) => Helpers.trackWork(task, options);

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function currentWorld(version, expectedVersion, worldId) {
        return initialized && version === expectedVersion
          && state.activeWorldId === worldId;
      }

      async function loadCatalog() {
        if (report.catalog) return report.catalog;
        if (catalogPromise) return catalogPromise;
        catalogPromise = (async () => {
          const response = await request('/api/tester-report');
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.error || t('report options could not be loaded'));
          }
          report.catalog = data;
          if (!report.share) {
            report.share = {};
            data.sections.forEach((section) => {
              report.share[section.id] = Boolean(section.default);
            });
          }
          return data;
        })();
        try {
          return await catalogPromise;
        } finally {
          catalogPromise = null;
        }
      }

      // The catalogue's words are the server's English (world/tester_report.py),
      // said here in the reader's language; the report itself stays English.
      function renderSections() {
        const host = doc.getElementById?.('report-sections');
        const catalog = report.catalog;
        if (!host || !catalog) return;
        host.innerHTML = '';
        catalog.sections.forEach((section) => {
          const row = doc.createElement('label');
          row.className = 'report-section'
            + (section.sensitive ? ' report-section-sensitive' : '');
          const box = doc.createElement('input');
          box.type = 'checkbox';
          box.checked = Boolean(report.share[section.id]);
          box.dataset.reportSection = section.id;
          const text = doc.createElement('span');
          const strong = doc.createElement('strong');
          strong.textContent = t(section.label);
          text.appendChild(strong);
          // What a section holds is its label; the note is the label's tip.
          if (section.note && row.dataset) row.dataset.tip = t(section.note);
          row.append(box, text);
          host.appendChild(row);
        });
        renderPrivacy();
      }

      function handleSectionChange(event) {
        const box = event.target.closest?.('[data-report-section]');
        if (!box || !report.share) return;
        report.share[box.dataset.reportSection] = box.checked;
        doc.getElementById?.('report-shot')?.classList.toggle(
          'hidden', !report.share.screenshot);
        renderPrivacy();
      }

      function renderPrivacy() {
        const host = doc.getElementById?.('report-privacy');
        if (!host || !report.catalog) return;
        const off = report.catalog.sections
          .filter(section => !report.share[section.id])
          .map(section => t(section.label));
        host.textContent = t(report.catalog.privacy)
          + (off.length ? ` ${t('Leaving out: {sections}.', { sections: off.join(', ') })}` : '');
      }

      function renderChecklist() {
        const select = doc.getElementById?.('report-checklist');
        const host = doc.getElementById?.('report-checklist-items');
        const note = doc.getElementById?.('report-checklist-note');
        const catalog = report.catalog;
        if (!select || !host || !catalog) return;
        if (!select.options.length) {
          const none = doc.createElement('option');
          none.value = '';
          none.textContent = t('None — just this report');
          none.title = t('Leave the checklist empty; the report is still saved.');
          select.appendChild(none);
          catalog.checklists.forEach((entry) => {
            const option = doc.createElement('option');
            option.value = entry.id;
            option.textContent = t(entry.label);
            // The checklist's note says what it covers; the picker's own
            // word ("optional") was all a reader got before.
            option.title = t(entry.note);
            select.appendChild(option);
          });
        }
        const chosen = catalog.checklists.find(
          entry => entry.id === select.value);
        if (note) note.textContent = chosen ? t(chosen.note) : '';
        host.innerHTML = '';
        if (!chosen) return;
        chosen.items.forEach((item) => {
          const row = doc.createElement('div');
          row.className = 'report-check';
          row.dataset.item = item.id;
          const prompt = doc.createElement('div');
          prompt.className = 'report-check-prompt';
          prompt.appendChild(doc.createTextNode(t(item.prompt)));
          prompt.appendChild(doc.createElement('br'));
          const look = doc.createElement('small');
          look.textContent = t('Look at: {target}', { target: t(item.look_at) });
          prompt.appendChild(look);
          const group = doc.createElement('div');
          group.className = 'report-check-answers';
          catalog.answers.filter(answer => answer !== 'skipped')
            .forEach((answer) => {
              const button = doc.createElement('button');
              button.type = 'button';
              button.className = 'report-answer';
              button.textContent = answer;
              button.dataset.reportAnswer = answer;
              button.dataset.reportItem = item.id;
              group.appendChild(button);
            });
          const comment = doc.createElement('input');
          comment.type = 'text';
          comment.placeholder = t('a note, if you have one');
          comment.value = report.answers[`${item.id}_comment`] || '';
          comment.dataset.reportComment = item.id;
          row.append(prompt, group, comment);
          host.appendChild(row);
        });
        renderAnswers();
      }

      function handleChecklistClick(event) {
        const button = event.target.closest?.('[data-report-answer]');
        if (!button) return;
        const item = button.dataset.reportItem;
        const answer = button.dataset.reportAnswer;
        report.answers[item] = report.answers[item] === answer
          ? undefined : answer;
        renderAnswers();
      }

      function handleChecklistChange(event) {
        const input = event.target.closest?.('[data-report-comment]');
        if (!input) return;
        report.answers[`${input.dataset.reportComment}_comment`] = input.value;
      }

      function renderAnswers() {
        doc.querySelectorAll?.('#report-checklist-items .report-check')
          .forEach((row) => {
            const chosen = report.answers[row.dataset.item];
            row.querySelectorAll('.report-answer').forEach((button) => {
              button.classList.toggle('active', button.textContent === chosen);
            });
          });
      }

      function payload() {
        const answers = {};
        Object.entries(report.answers).forEach(([key, value]) => {
          if (value !== undefined && value !== '') answers[key] = value;
        });
        return {
          expected: doc.getElementById?.('report-expected')?.value || '',
          observed: doc.getElementById?.('report-observed')?.value || '',
          steps: doc.getElementById?.('report-steps')?.value || '',
          latitude: report.place?.latitude ?? null,
          longitude: report.place?.longitude ?? null,
          layer: report.place?.layer || state.activeLayer || '',
          checklist: doc.getElementById?.('report-checklist')?.value || '',
          answers,
          share: { ...(report.share || {}) },
        };
      }

      // Clear marks intentionally calls this again: redrawing the current map
      // removes annotations but preserves the tester's screenshot consent.
      /* Ask before throwing work away. Without a dialog to ask through (a
         headless test), the action simply runs. */
      function confirmThen(options, action) {
        Helpers.confirmThen(context.requestConfirmation, options, action);
      }

      function captureShot() {
        const canvas = doc.getElementById?.('report-shot-canvas');
        const maps = (doc.defaultView || globalThis).AtlasContinentMaps?.instance;
        const closer = maps?.isOpen();
        const image = doc.getElementById?.('active-map-img');
        const status = doc.getElementById?.('report-status');
        if (!canvas || (closer ? !maps.capturePicture(canvas) : !image?.naturalWidth)) {
          if (status) status.textContent = t('No map is open to capture.');
          return;
        }
        if (!closer) {
          const width = Math.min(image.naturalWidth, 1600);
          const height = Math.round(image.naturalHeight * (width / image.naturalWidth));
          canvas.width = width;
          canvas.height = height;
          canvas.getContext('2d').drawImage(image, 0, 0, width, height);
        }
        report.hasShot = true;
        if (status) {
          status.textContent =
            t('Captured. Drag on it to circle what is wrong.');
        }
      }

      function setupCanvas() {
        if (canvasInitialized) return;
        const canvas = doc.getElementById?.('report-shot-canvas');
        if (!canvas) return;
        canvasInitialized = true;
        const position = (event) => {
          const box = canvas.getBoundingClientRect();
          return [
            (event.clientX - box.left) * (canvas.width / box.width),
            (event.clientY - box.top) * (canvas.height / box.height),
          ];
        };
        listen(canvas, 'pointerdown', (event) => {
          if (!report.hasShot) return;
          report.drawing = true;
          canvas.setPointerCapture(event.pointerId);
          const context2d = canvas.getContext('2d');
          context2d.strokeStyle = '#ff3b30';
          context2d.lineWidth = Math.max(2, canvas.width / 320);
          context2d.lineCap = 'round';
          context2d.lineJoin = 'round';
          context2d.beginPath();
          context2d.moveTo(...position(event));
        });
        listen(canvas, 'pointermove', (event) => {
          if (!report.drawing) return;
          const context2d = canvas.getContext('2d');
          context2d.lineTo(...position(event));
          context2d.stroke();
        });
        const stop = () => { report.drawing = false; };
        listen(canvas, 'pointerup', stop);
        listen(canvas, 'pointercancel', stop);
      }

      function screenshot() {
        if (!report.share?.screenshot || !report.hasShot) return null;
        const canvas = doc.getElementById?.('report-shot-canvas');
        return canvas ? canvas.toDataURL('image/png') : null;
      }

      async function open(place, opener = null) {
        const modal = doc.getElementById?.('report-modal');
        const worldId = state.activeWorldId;
        if (!modal || !worldId) return;
        const version = ++openVersion;
        report.place = place || null;
        try {
          // The first open fetches the report options before the window
          // can appear; the button that asked shows the wait.
          await (report.catalog ? loadCatalog()
            : trackWork(loadCatalog, { control: opener, notice: false }));
          if (!currentWorld(version, openVersion, worldId)) return;
          renderSections();
          renderChecklist();
          const where = doc.getElementById?.('report-place');
          if (where) {
            const shaped = place && Number.isFinite(place.latitude) && Number.isFinite(place.longitude)
              ? shapedPlace(place) : null;
            where.textContent = place && Number.isFinite(place.latitude) && Number.isFinite(place.longitude)
              ? (shaped
                ? t('Reporting {place} on the {layer} layer.', { place: shaped, layer: place.layer })
                : t('Reporting {latitude}, {longitude} on the {layer} layer.', {
                  latitude: decimalText(unsignedZero(place.latitude.toFixed(3))), longitude: decimalText(unsignedZero(place.longitude.toFixed(3))), layer: place.layer }))
              : place?.layer ? t('Reporting the {layer} map.', { layer: place.layer })
                : t('No particular place — reporting the world as a whole.');
          }
          doc.getElementById?.('report-shot')?.classList.toggle(
            'hidden', !report.share.screenshot);
          modal.classList.remove('hidden');
          modal.setAttribute('aria-hidden', 'false');
        } catch (error) {
          const status = doc.getElementById?.('report-status');
          if (status && currentWorld(version, openVersion, worldId)) {
            status.textContent = error.message;
          }
        }
      }

      function close() {
        report.drawing = false;
        const modal = doc.getElementById?.('report-modal');
        modal?.classList.add('hidden');
        modal?.setAttribute('aria-hidden', 'true');
      }

      async function preview() {
        const status = doc.getElementById?.('report-status');
        const previewHost = doc.getElementById?.('report-preview');
        const worldId = state.activeWorldId;
        if (!worldId || !status || !previewHost) return;
        const version = ++previewVersion;
        status.textContent = t('Collecting…');
        try {
          const data = await trackWork(async () => {
            const response = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/tester-report/preview`,
              { method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload()) });
            const answer = await response.json();
            if (!response.ok) {
              throw new Error(answer.error || t('could not collect the report'));
            }
            return answer;
          }, {
            control: doc.getElementById?.('btn-report-preview'), working: 'Collecting…',
            notice: { title: 'Still collecting the report', detail: 'The world’s saved state and logs are being gathered. Nothing is written or sent.' },
          });
          if (!currentWorld(version, previewVersion, worldId)) return;
          previewHost.textContent = data.markdown;
          previewHost.classList.remove('hidden');
          status.textContent = t('This is everything it collected. Nothing has been written or sent yet.');
        } catch (error) {
          if (currentWorld(version, previewVersion, worldId)) {
            status.textContent = error.message;
          }
        }
      }

      async function write() {
        const status = doc.getElementById?.('report-status');
        const previewHost = doc.getElementById?.('report-preview');
        const worldId = state.activeWorldId;
        if (!worldId || !status || !previewHost) return;
        const version = ++writeVersion;
        status.textContent = t('Writing…');
        try {
          const data = await trackWork(async () => {
            const response = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/tester-report/write`,
              { method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ...payload(), screenshot: screenshot() }) });
            const answer = await response.json();
            if (!response.ok) {
              throw new Error(answer.error || t('could not write the report'));
            }
            return answer;
          }, {
            control: doc.getElementById?.('btn-report-write'), working: 'Saving…',
            notice: { title: 'Still saving the report', detail: 'The report and its screenshot are being written beside this world. It stays on this machine.' },
          });
          if (!currentWorld(version, writeVersion, worldId)) return;
          previewHost.textContent = data.markdown;
          previewHost.classList.remove('hidden');
          const folder = `<code>${escapeHtml(data.folder)}</code>`;
          const download = '<a download href="/api/worlds/'
            + encodeURIComponent(worldId)
            + '/tester-report/download?name=' + encodeURIComponent(data.name)
            + `">${escapeHtml(t('Download it as a .zip'))}</a>`;
          status.innerHTML = escapeHtml(t('Written to {folder} beside this world ({files}). It stays on this machine. {download} when you want to attach it to an issue.', {
            files: data.files.join(', ') }))
            .replace('{folder}', () => folder).replace('{download}', () => download);
        } catch (error) {
          if (currentWorld(version, writeVersion, worldId)) {
            status.textContent = error.message;
          }
        }
      }

      function render() {
        renderSections();
        renderChecklist();
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        setupCanvas();
        listen(doc.getElementById?.('btn-close-report'), 'click', close);
        listen(doc.getElementById?.('btn-report-preview'), 'click', preview);
        listen(doc.getElementById?.('btn-report-write'), 'click', write);
        listen(doc.getElementById?.('report-checklist'), 'change', renderChecklist);
        listen(doc.getElementById?.('btn-report-shot-capture'), 'click', captureShot);
        listen(doc.getElementById?.('btn-report-shot-clear'), 'click', () => confirmThen({
          eyebrow: 'Problem report',
          title: 'Clear the marks on this capture?',
          description: 'The map is captured again without your marks.',
          confirmLabel: 'Clear marks',
        }, captureShot));
        listen(doc.getElementById?.('btn-report-this-place'), 'click', event => {
          open(state.reportPlace, event?.currentTarget || null);
        });
        listen(doc.getElementById?.('btn-report-map'), 'click', event => {
          const maps = (doc.defaultView || globalThis).AtlasContinentMaps?.instance;
          if (!maps?.isOpen()) {
            open(state.reportPlace || null, event?.currentTarget || null);
            return;
          }
          const map = maps.captureMap();
          const centre = maps.viewCentre();
          const layer = map?.name ? `${map.name} · ${t(map.view)}` : t('Map');
          open({ latitude: centre?.lat ?? null, longitude: centre?.lon ?? null, layer },
            event?.currentTarget || null);
        });
        listen(doc.getElementById?.('report-modal'), 'click', event => {
          if (event.target.id === 'report-modal') close();
        });
        listen(doc.getElementById?.('report-sections'), 'change', handleSectionChange);
        const items = doc.getElementById?.('report-checklist-items');
        listen(items, 'click', handleChecklistClick);
        listen(items, 'change', handleChecklistChange);
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        canvasInitialized = false;
        openVersion += 1;
        previewVersion += 1;
        writeVersion += 1;
        report.drawing = false;
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init,
        render,
        dispose,
        load: loadCatalog,
        renderSections,
        renderPrivacy,
        renderChecklist,
        renderAnswers,
        payload,
        captureShot,
        setupCanvas,
        screenshot,
        open,
        close,
        preview,
        write,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));

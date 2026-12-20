/* Per-editor files actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasFiles = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function filesModule() {
    'use strict';
    const {
      COVER_TOOLS, LAND_LEVEL, MAX_LAND_SHARE, MIN_LAND_SHARE, OCEAN_LEVEL, ROAD_RANKS, SEA_LEVEL,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    const { rasterOutline } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-terrain.js') : globalThis.AtlasWorldCanvasTerrain;
    const {
      coverDataUrl, coverSummary, fieldFromPixels, fieldSummary, heightfieldDataUrl,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-paint.js') : globalThis.AtlasWorldCanvasPaint;
    const { canvasToGeo, pointToSegmentDistance } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const {fromBase64, deserializeDraft} = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-draft-codec.js') : globalThis.AtlasWorldCanvasDraftCodec;
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const MIB = 1024 * 1024;
    const DRAFT_LIMIT_BYTES = 96 * MIB;
    function create(environment) {
      const {
        FileReaderClass, ImageClass, actions, context, createCanvas, doc, node, onApply, session,
        state, trackWork, win,
      } = environment;
      let activeExport = null;
      let activeTrace = null;
      let returnHistory = null;

      function exportPending() { return activeExport !== null; }
      function tracePending() { return activeTrace !== null; }

      function changeTrace(action) {
        const task = (activeTrace || Promise.resolve()).then(action).catch(error => {
          actions.notice(t('Could not change the tracing image: {message}. Your drawing was kept.', { message: error.message }));
          return false;
        });
        activeTrace = task;
        return task.finally(() => { if (activeTrace === task) activeTrace = null; });
      }

      function download() {
        if (activeExport) return activeExport;
        activeExport = exportDrawing().finally(() => { activeExport = null; });
        return activeExport;
      }

      async function flushBeforeClose() {
        const traced = activeTrace ? await activeTrace : true;
        const exported = activeExport ? await activeExport : true;
        const saved = await actions.flushDraft();
        if (actions.hasPendingLabelEdits()) {
          const text = t('Save or cancel the open name before closing CartoVox.');
          actions.notice(text);
          context.notifySaveFailure?.(text);
          return false;
        }
        return traced && exported && saved;
      }


      /* A traced draft carries the reference image and the exact drawing
         from before tracing, and both must fit one 96 MiB autosave. Each
         full copy of a drawing is about 8 bytes a cell (heights, exact
         heights and cover, base64), so a large canvas leaves less room. */
      function referenceLimitBytes() {
        const room = DRAFT_LIMIT_BYTES - 16 * state.width * state.height - 4 * MIB;
        return Math.max(0, Math.min(32 * MIB, Math.floor(room * 3 / 4)));
      }


      function openTraceFile(file) {
        if (state.trace && state.traceLocked) return Promise.resolve(false);
        const Reader = FileReaderClass || win?.FileReader;
        const Picture = ImageClass || win?.Image;
        if (!file || !Reader || !Picture) return Promise.resolve(false);
        const limit = referenceLimitBytes();
        if (file.size > limit) {
          actions.notice(limit < 32 * MIB
            ? t('Choose a reference image smaller than {size} MB for a canvas this large, or start the drawing on a smaller canvas.', { size: Math.floor(limit / MIB) })
            : t('Choose a reference image smaller than {size} MB.', { size: Math.floor(limit / MIB) }));
          return Promise.resolve(false);
        }
        const loadId = ++session.traceLoadId;
        return changeTrace(async () => {
          if (loadId !== session.traceLoadId) return false;
          // Decode before changing anything: a bad image must keep the drawing.
          const image = await new Promise((resolve, reject) => {
            const reader = new Reader();
            reader.onerror = () => reject(new Error(t('The reference image could not be read')));
            reader.onload = () => {
              const picture = new Picture();
              picture.onerror = () => reject(new Error(t('The reference image could not be decoded')));
              picture.onload = () => resolve(picture);
              picture.src = String(reader.result || '');
            };
            reader.readAsDataURL(file);
          });
          if (loadId !== session.traceLoadId || !await keepBeforeTraceChange()) return false;
          if (loadId !== session.traceLoadId) return false;
          let previous, history;
          if (!await newTraceCanvas(() => {
            if (state.hd) actions.leaveHd();
            previous = state.drawingBeforeTrace || JSON.stringify({
              ...JSON.parse(actions.draftText(true)), reference: null, detection: null,
            });
            history = state.drawingBeforeTrace ? returnHistory
              : {text: previous, history: state.history, future: state.future};
          })) return false;
          returnHistory = history;
          state.drawingBeforeTrace = previous;
          state.trace = image;
          state.traceName = file.name;
          state.traceHidden = state.traceLocked = false;
          state.traceEdges = context.tracing?.imageEdges(image, createCanvas);
          actions.setGroup('reference');
          await session.coastline?.setReference(image.src);
          actions.rebuildSurface(); actions.requestDraw(); actions.syncControls();
          actions.saveDraft();
          actions.notice(t('Fresh trace. Clear returns to your drawing.'));
          return true;
        });
      }

      async function keepBeforeTraceChange() {
        if (actions.hasPendingLabelEdits()) {
          actions.notice(t('Save or cancel the open name before changing the tracing image.'));
          return false;
        }
        if (!await actions.flushDraft()) return false;
        const label = state.trace ? 'Traced drawing' : 'Drawing before tracing';
        return actions.saveDrawingCopy ? actions.saveDrawingCopy(label) : true;
      }

      async function newTraceCanvas(beforeClear) {
        if (actions.resetDrawingDraft) {
          if (!await actions.resetDrawingDraft(beforeClear)) return false;
        } else { beforeClear?.(); actions.clearDraft(); }
        actions.closeLabelEditor();
        session.coastline?.setReference(null);
        state.draftLoaded = true;
        return true;
      }

      function removeTrace() {
        session.traceLoadId += 1;
        return changeTrace(async () => {
          const previous = state.drawingBeforeTrace;
          if (!previous || !deserializeDraft(previous, false) || !await keepBeforeTraceChange()) return false;
          if (!await newTraceCanvas()) return false;
          actions.restoreDraft(previous);
          if (returnHistory?.text === previous) {
            state.history = returnHistory.history; state.future = returnHistory.future;
          }
          returnHistory = null;
          actions.setTool(state.tool);
          actions.rebuildSurface(); actions.requestDraw(); actions.syncControls();
          actions.saveDraft();
          actions.notice(t('Drawing restored. Trace kept in Drawings & drafts.'));
          return true;
        });
      }


      function applyDetectedCoastline(image, result) {
        if (state.hd || result.width !== state.width || result.height !== state.height) return false;
        actions.ensureField();
        const scratch = createCanvas();
        scratch.width = state.width; scratch.height = state.height;
        const ctx = scratch.getContext('2d');
        ctx.drawImage(image, 0, 0, state.width, state.height);
        const pixels = ctx.getImageData(0, 0, state.width, state.height).data;
        actions.pushHistory();
        for (let i = 0; i < state.field.length; i += 1) {
          state.field[i] = pixels[i * 4] >= 128
            ? Math.max(state.field[i], LAND_LEVEL) : Math.min(state.field[i], OCEAN_LEVEL);
        }
        state.strokes += 1; state.tools.add('detect-coast'); state.starterSeed = null;
        actions.rebuildSurface(); actions.requestDraw(); actions.scheduleDraft();
        return true;
      }


      /* ---- files ---------------------------------------------------------- */

      /* Painted cover with the regions over it, or nothing when neither
         holds a class. */
      function coverForExport() {
        const cover = state.coverShown || actions.rebuildCoverShown();
        return cover && coverSummary(cover).painted_share > 0 ? cover : null;
      }


      /* Read the final canvas beside each traced shore. A repaint that has
         replaced its inside edge releases the record. A uniform outside can
         correct resampling on that side too. */
      function coastRecord(coast, field) {
        const geo = coast.geo;
        const water = coast.water === true;
        const width = state.width;
        const height = state.height;
        const points = [];
        for (const [lon, lat] of geo) {
          let x = (lon + 180) / 360 * width;
          // Carried on from the previous corner, over the seam.
          if (points.length) {
            const previous = points[points.length - 1][0];
            while (x - previous > width / 2) x -= width;
            while (x - previous < -width / 2) x += width;
          }
          points.push([x, (90 - lat) / 180 * height]);
        }
        const mask = new Uint8Array(width * height);
        rasterOutline(points, width, height, mask);
        const xs = points.map(point => point[0]);
        const ys = points.map(point => point[1]);
        const x0 = Math.floor(Math.min(...xs)) - 3;
        const x1 = Math.ceil(Math.max(...xs)) + 3;
        const y0 = Math.max(0, Math.floor(Math.min(...ys)) - 3);
        const y1 = Math.min(height - 1, Math.ceil(Math.max(...ys)) + 3);
        const at = (px, py) => py * width + (((px % width) + width) % width);
        // Canvas coordinates are recorded to 0.0001 degrees. A centre
        // on the traced line can change raster side on that round trip.
        const uncertainty = Math.hypot(width / 360, height / 180) * .00005 + 1e-9;
        const onLine = (px, py) => points.some(([ax, ay], i) => {
          const [bx, by] = points[(i + 1) % points.length];
          return pointToSegmentDistance(px + .5, py + .5, ax, ay, bx, by) <= uncertainty;
        });
        let uniform = true;
        for (let py = y0; py <= y1; py += 1) {
          for (let px = x0; px <= x1; px += 1) {
            const index = at(px, py);
            const inside = Boolean(mask[index]);
            const wet = field[index] < SEA_LEVEL;
            if ((!inside && !uniform) || wet === (inside ? water : !water)) continue;
            const reach = inside ? 1 : 2;
            let touches = false;
            for (let dy = -reach; dy <= reach && !touches; dy += 1) {
              const ny = py + dy;
              if (ny < 0 || ny >= height) continue;
              for (let dx = -reach; dx <= reach; dx += 1) {
                if (Boolean(mask[at(px + dx, ny)]) !== inside) {
                  touches = true;
                  break;
                }
              }
            }
            if (!touches || onLine(px, py)) continue;
            if (inside) return null;
            uniform = false;
          }
        }
        return { coast_id: coast.coastId, points: geo.map(point => point.slice()), overwrite: coast.overwrite === true,
          ...(water ? { water: true } : {}),
          ...(uniform ? (water ? { surrounding_land: true } : { open_sea: true }) : {}) };
      }


      function drawingResult() {
        actions.ensureField();
        const field = actions.shownField();
        const summary = fieldSummary(field);
        return {
          name: 'drawn-world.png',
          data_url: heightfieldDataUrl(
            actions.shownField(), state.width, state.height, createCanvas),
          width: state.width,
          height: state.height,
          land_share: summary.land_share,
          highest: summary.highest,
          strokes: state.strokes,
          tools: [...state.tools],
          starter_seed: state.starterSeed,
          rivers: state.rivers.map(river => ({
            points: river.points.map(point => [point[0], point[1]]),
            geo: river.points.map(point => canvasToGeo(point[0], point[1], state.width, state.height)),
          })),
          river_sources: (state.riverSources || []).map(src => {
            const [lon, lat] = canvasToGeo(src.x, src.y, state.width, state.height);
            return {
              id: src.id,
              kind: src.kind || 'spring',
              regime: src.regime || 'perennial',
              strength_m3s: Number(src.strength_m3s) || 300,
              radius_km: Number(src.radius_km) || 0,
              x: src.x, y: src.y, lon, lat,
              points: [[lon, lat]],
              traced_points: (src.trace?.course_points || []).slice(0, 200),
            };
          }),
          // Whose rivers this world gets. The surface above already agrees:
          // it carries the drawn valleys only when the answer is "mine".
          rivers_mode: actions.riversMode(),
          exact_coasts: (state.exactCoasts || []).map(coast => coastRecord(coast, field)).filter(Boolean),
          labels: state.labels.map((label) => {
            const [lon, lat] = canvasToGeo(label.x, label.y, state.width, state.height);
            return { text: label.text, kind: label.kind, x: label.x, y: label.y, lon, lat };
          }),
          realms: state.realms.map(realm => ({
            name: realm.name, colour: realm.colour,
            points: realm.points.map(point => [point[0], point[1]]),
            geo: realm.points.map(point => canvasToGeo(point[0], point[1], state.width, state.height)),
          })),
          cities: state.cities.map((city) => {
            const [lon, lat] = canvasToGeo(city.x, city.y, state.width, state.height);
            return { name: city.name, kind: city.kind, realm: city.realm, x: city.x, y: city.y, lon, lat };
          }),
          // Roads and sea lanes drawn with the Road tool, each with the name
          // and rank the author gave it (a sea lane has no road rank).
          ...Object.fromEntries([['roads', false], ['sea_lanes', true]].map(([key, sea]) => [key,
            state.roads.filter(road => (road.road_class === 'sea_lane') === sea).map(road => ({
              points: road.points.map(point => [point[0], point[1]]),
              geo: road.points.map(point => canvasToGeo(point[0], point[1], state.width, state.height)),
              ...(road.name ? { name: road.name } : {}),
              ...(sea ? {} : { road_class: ROAD_RANKS.includes(road.road_class) ? road.road_class : 'spur' }),
            }))])),
          cover: coverForExport() ? {
            data_url: coverDataUrl(coverForExport(), state.width, state.height, createCanvas),
            classes: [...COVER_TOOLS],
            summary: coverSummary(coverForExport()),
          } : null,
          ...(state.biomes && state.biomes.some(value => value !== 255) ? {
            biome_paint: {
              data_url: coverDataUrl(state.biomes, state.width, state.height, createCanvas),
            },
          } : {}),
        };
      }


      function apply() {
        if (state.hd) actions.leaveHd();
        actions.ensureField();
        const summary = fieldSummary(actions.shownField());
        if (summary.land_share < MIN_LAND_SHARE
            || summary.land_share > MAX_LAND_SHARE) {
          return false;
        }
        const result = drawingResult();
        if (!result.data_url) return false;
        const closed = actions.close('apply');
        if (closed?.then) return closed.then(ok => {
          if (ok && onApply) onApply(result);
          return ok;
        });
        if (!closed) return false;
        if (onApply) onApply(result);
        return true;
      }


      async function exportDrawing() {
        if (state.hd) actions.leaveHd();
        actions.saveDraft();
        const editableText = actions.draftText(true);
        let result = drawingResult();
        if (!result.data_url) return false;
        const format = node('world-canvas-save-format')?.value || 'png';
        const message = node('world-canvas-export-message');
        if (message) message.hidden = true;
        if (format !== 'png') {
          const button = node('world-canvas-download');
          try {
            const fetch = context.fetch || win.fetch.bind(win);
            // The server builds the mesh or tile set from the drawing; the
            // button shows it is working and waits for it.
            const { response, data } = await trackWork(async () => {
              const answer = await fetch('/api/world-canvas/export', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ format, data_url: result.data_url }),
              });
              return { response: answer, data: await answer.json() };
            }, { control: button, working: t('Saving…'),
              notice: { title: t('Still saving the drawing'),
                detail: t('The {format} is being built from the drawing on the server.', { format: format.toUpperCase() }) } });
            if (!response.ok || data.error || !data.data_url) throw new Error(data.error || t('Could not save this drawing.'));
            result = data;
          } catch (error) {
            const limited = /mesh.*exceed|triangle.*limit/i.test(error.message);
            const text = limited
              ? t('The drawing file was not saved: the 3D mesh is too large. Choose Heightmap PNG beside Save drawing, then save again.')
              : t('The drawing file was not saved: {message}. Choose Heightmap PNG to save a terrain copy.', { message: error.message });
            const status = node('world-canvas-export-text');
            if (status) status.textContent = text;
            if (message) message.hidden = false;
            return false;
          }
        }
        // The app keeps an editable copy separately from the downloaded PNG
        // or mesh. A failed disk save still permits export as a recovery path.
        await actions.saveDrawingCopy?.(null, editableText);
        if (typeof context.download === 'function') {
          await context.download(result.name, result.data_url);
          return true;
        }
        const link = doc.createElement?.('a');
        if (!link) return false;
        // Large STL/OBJ data URLs can fail to start a native WebView download.
        // A Blob URL uses the same download path as the app's other exports.
        let href = result.data_url;
        if (win.Blob && win.URL?.createObjectURL) {
          const [header, encoded] = result.data_url.split(',');
          const mime = header.slice(5).split(';')[0];
          href = win.URL.createObjectURL(new win.Blob([fromBase64(encoded)], {type: mime}));
        }
        link.href = href;
        link.download = result.name;
        link.hidden = true;
        doc.body?.appendChild(link);
        link.click?.();
        link.remove?.();
        if (href !== result.data_url) environment.schedule(() => win.URL.revokeObjectURL(href), 60000);
        actions.notice(t('Download started: {name}', { name: result.name }));
        return true;
      }


      function loadImage(dataUrl) {
        return new Promise((resolve) => {
          if (!dataUrl || !ImageClass) { resolve(null); return; }
          const image = new ImageClass();
          image.onload = () => resolve(image);
          image.onerror = () => resolve(null);
          image.src = dataUrl;
        });
      }


      async function openDrawingFile(file) {
        if (state.hd) actions.leaveHd();
        if (!file || !FileReaderClass) return false;
        const dataUrl = await new Promise((resolve) => {
          const reader = new FileReaderClass();
          reader.onload = () => resolve(reader.result);
          reader.onerror = () => resolve(null);
          reader.readAsDataURL(file);
        });
        const image = await loadImage(dataUrl);
        if (!image) return false;
        const scratch = createCanvas();
        if (!scratch) return false;
        scratch.width = state.width;
        scratch.height = state.height;
        const ctx = scratch.getContext('2d');
        ctx.drawImage(image, 0, 0, state.width, state.height);
        const pixels = ctx.getImageData(0, 0, state.width, state.height).data;
        actions.pushHistory();
        actions.replaceField(fieldFromPixels(pixels, state.width, state.height),
          { starterSeed: null });
        return true;
      }
      return {
        openTraceFile, applyDetectedCoastline, coverForExport, drawingResult, apply, download,
        loadImage, openDrawingFile, flushBeforeClose, exportPending, removeTrace, tracePending,
      };
    }
    return { create };
}));

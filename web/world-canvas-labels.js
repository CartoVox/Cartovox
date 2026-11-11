/* Per-editor labels actions for the blank canvas. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasLabels = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function labelsModule() {
    'use strict';
    const { canvasToScreen, wrapX } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-math.js') : globalThis.AtlasWorldCanvasMath;
    const { polygonCentroid } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-vectors.js') : globalThis.AtlasWorldCanvasVectors;
    const {
      CITY_KINDS, LABEL_KINDS, MAX_CITIES, MAX_LABELS, MAX_LABEL_CHARS, ROAD_RANKS,
    } = typeof module !== 'undefined' && module.exports
      ? require('./world-canvas-settings.js') : globalThis.AtlasWorldCanvasSettings;
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function create(environment) {
      const { actions, node, state } = environment;


      /* The one naming form on the canvas serves labels, realms and cities;
         the fields that do not apply to a kind are hidden. */
      function showEditorFields(kind) {
        node('world-canvas-label-kind')?.classList?.toggle('hidden', kind !== 'label');
        node('world-canvas-label-colour')?.classList?.toggle('hidden', kind !== 'realm');
        node('world-canvas-city-kind')?.classList?.toggle('hidden', kind !== 'city');
        node('world-canvas-city-realm')?.classList?.toggle('hidden', kind !== 'city');
        node('world-canvas-road-class')?.classList?.toggle('hidden', kind !== 'road');
        const eyebrow = node('world-canvas-label-eyebrow');
        if (eyebrow) {
          eyebrow.textContent = t({ realm: 'Realm', city: 'City', road: 'Road' }[kind] || 'Label');
        }
      }


      function openEditor(target) {
        if (target.kind === 'realm') return openRealmEditor(target);
        if (target.kind === 'city') return openCityEditor(target);
        if (target.kind === 'road') return openRoadEditor(target);
        return openLabelEditor(target);
      }


      function placeEditor(x, y) {
        const editor = node('world-canvas-label-editor');
        if (!editor) return;
        state.labelEditor.initialValues = namingValues();
        const [sx, sy] = canvasToScreen(state.view, x, y);
        const { width, height } = actions.stageSize();
        editor.classList.remove('hidden');
        // Keep the whole card on the stage by its measured size: the city
        // form (name, kind, realm, buttons) is taller than a label's.
        const boxWidth = editor.offsetWidth || 290;
        const boxHeight = editor.offsetHeight || 190;
        if (editor.style) {
          editor.style.left = `${Math.max(8, Math.min(width - boxWidth - 8, sx + 14))}px`;
          editor.style.top = `${Math.max(8, Math.min(height - boxHeight - 8, sy + 14))}px`;
        }
        const text = node('world-canvas-label-text');
        text?.focus?.();
        text?.select?.();
        actions.requestDraw();
      }


      function openRealmEditor(target) {
        const realm = state.realms[target.index];
        if (!realm || !node('world-canvas-label-editor')) return false;
        state.labelEditor = { kind: 'realm', index: target.index };
        showEditorFields('realm');
        const text = node('world-canvas-label-text');
        if (text) { text.value = realm.name; text.placeholder = t('Kingdom, empire, league…'); }
        const colour = node('world-canvas-label-colour');
        if (colour) colour.value = realm.colour;
        node('world-canvas-label-delete')?.classList?.remove('hidden');
        const [cx, cy] = polygonCentroid(realm.points);
        placeEditor(cx, cy);
        return true;
      }


      function openCityEditor(target) {
        if (!node('world-canvas-label-editor')) return false;
        const city = target.index !== undefined ? state.cities[target.index] : null;
        if (target.index !== undefined && !city) return false;
        state.labelEditor = city ? { kind: 'city', index: target.index } : { kind: 'city', x: target.x, y: target.y };
        showEditorFields('city');
        const text = node('world-canvas-label-text');
        if (text) { text.value = city?.name || ''; text.placeholder = t('City name'); }
        const kind = node('world-canvas-city-kind');
        if (kind) kind.value = city?.kind || state.lastCityKind || 'capital';
        const realmSelect = node('world-canvas-city-realm');
        if (realmSelect) {
          const inside = actions.realmContaining(city ? city.x : target.x, city ? city.y : target.y);
          const wanted = city?.realm || inside?.name || '';
          realmSelect.innerHTML = '<option value="" data-i18n="No realm">No realm</option>'
            + state.realms.map(realm => `<option value="${escapeAttribute(realm.name)}">${escapeAttribute(realm.name)}</option>`).join('');
          realmSelect.value = state.realms.some(realm => realm.name === wanted) ? wanted : '';
        }
        node('world-canvas-label-delete')?.classList?.toggle('hidden', !city);
        placeEditor(city ? city.x : target.x, city ? city.y : target.y);
        return true;
      }


      /* A road's name and rank: the same two fields as the Sculptor's Road
         tool, carried into the world's own road (world/recipe_roads.py). A
         road keeps going without a name; the build names it after the towns
         it joins. */
      function openRoadEditor(target) {
        const road = state.roads[target.index];
        if (!road || !node('world-canvas-label-editor')) return false;
        state.labelEditor = { kind: 'road', index: target.index };
        showEditorFields('road');
        const text = node('world-canvas-label-text');
        if (text) { text.value = road.name || ''; text.placeholder = t('Named after the towns it joins'); }
        const rank = node('world-canvas-road-class');
        if (rank) rank.value = ROAD_RANKS.includes(road.road_class) ? road.road_class : 'spur';
        node('world-canvas-label-delete')?.classList?.remove('hidden');
        const middle = road.points[Math.floor((road.points.length - 1) / 2)];
        placeEditor(middle[0], middle[1]);
        return true;
      }


      function saveRoad(pending) {
        const road = state.roads[pending.index];
        if (!road) return false;
        const name = String(node('world-canvas-label-text')?.value ?? '').trim().slice(0, MAX_LABEL_CHARS);
        const rawRank = String(node('world-canvas-road-class')?.value ?? '');
        const rank = ROAD_RANKS.includes(rawRank) ? rawRank : 'spur';
        actions.pushHistory();
        if (name) road.name = name; else delete road.name;
        road.road_class = rank;
        state.lastRoadClass = rank;
        state.selected = { kind: 'road', index: pending.index };
        closeLabelEditor();
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      function escapeAttribute(value) {
        return String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;')
          .replaceAll('>', '&gt;').replaceAll('"', '&quot;');
      }


      function openLabelEditor(target) {
        const editor = node('world-canvas-label-editor');
        if (!editor) return false;
        const label = target.index !== undefined ? state.labels[target.index] : null;
        if (target.index !== undefined && !label) return false;
        state.labelEditor = label ? { kind: 'label', index: target.index } : { kind: 'label', x: target.x, y: target.y };
        showEditorFields('label');
        const text = node('world-canvas-label-text');
        if (text) { text.value = label?.text || ''; text.placeholder = t('Name'); }
        const kind = node('world-canvas-label-kind');
        if (kind) kind.value = label?.kind || state.lastLabelKind || 'place';
        state.labelEditor.initialValues = namingValues();
        node('world-canvas-label-delete')?.classList?.toggle('hidden', !label);
        const [sx, sy] = canvasToScreen(state.view,
          label ? label.x : target.x, label ? label.y : target.y);
        const { width, height } = actions.stageSize();
        if (editor.style) {
          editor.style.left = `${Math.max(8, Math.min(width - 260, sx + 14))}px`;
          editor.style.top = `${Math.max(8, Math.min(height - 120, sy + 14))}px`;
        }
        editor.classList.remove('hidden');
        text?.focus?.();
        text?.select?.();
        actions.requestDraw();
        return true;
      }


      function closeLabelEditor() {
        node('world-canvas-label-editor')?.classList?.add('hidden');
        state.labelEditor = null;
      }

      function namingValues() {
        const fields = {
          label: ['world-canvas-label-kind'], realm: ['world-canvas-label-colour'],
          city: ['world-canvas-city-kind', 'world-canvas-city-realm'], road: ['world-canvas-road-class'],
        }[state.labelEditor?.kind] || [];
        return JSON.stringify(['world-canvas-label-text', ...fields].map(id => node(id)?.value || ''));
      }

      function hasPendingLabelEdits() {
        return Boolean(state.labelEditor && state.labelEditor.initialValues !== namingValues());
      }


      function saveRealm(pending) {
        const realm = state.realms[pending.index];
        if (!realm) return false;
        const name = String(node('world-canvas-label-text')?.value ?? '').trim().slice(0, MAX_LABEL_CHARS);
        const colour = String(node('world-canvas-label-colour')?.value ?? '');
        actions.pushHistory();
        const previous = realm.name;
        realm.name = name || realm.name;
        if (/^#[0-9a-fA-F]{6}$/.test(colour)) realm.colour = colour.toLowerCase();
        // Cities keep following their realm when it is renamed.
        state.cities.forEach(city => { if (city.realm === previous) city.realm = realm.name; });
        closeLabelEditor();
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      function saveCity(pending) {
        const name = String(node('world-canvas-label-text')?.value ?? '').trim().slice(0, MAX_LABEL_CHARS);
        const rawKind = String(node('world-canvas-city-kind')?.value ?? '');
        const kind = CITY_KINDS[rawKind] ? rawKind : 'town';
        const realm = String(node('world-canvas-city-realm')?.value ?? '').trim();
        if (!name) {
          if (pending.index !== undefined) {
            state.selected = { kind: 'city', index: pending.index };
            return actions.deleteSelected();
          }
          closeLabelEditor();
          return false;
        }
        actions.pushHistory();
        state.lastCityKind = kind;
        if (pending.index !== undefined) {
          Object.assign(state.cities[pending.index], { name, kind, realm });
        } else {
          if (state.cities.length >= MAX_CITIES) { closeLabelEditor(); return false; }
          state.cities.push({ name, kind, realm, x: pending.x, y: pending.y });
          state.tools.add('city');
          state.selected = { kind: 'city', index: state.cities.length - 1 };
        }
        closeLabelEditor();
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }


      function saveLabel() {
        const pending = state.labelEditor;
        if (!pending) return false;
        if (pending.kind === 'realm') return saveRealm(pending);
        if (pending.kind === 'city') return saveCity(pending);
        if (pending.kind === 'road') return saveRoad(pending);
        const text = String(node('world-canvas-label-text')?.value ?? '')
          .trim().slice(0, MAX_LABEL_CHARS);
        const rawKind = String(node('world-canvas-label-kind')?.value ?? '');
        const kind = LABEL_KINDS[rawKind] ? rawKind : 'place';
        if (!text) {
          if (pending.index !== undefined) {
            state.selected = { kind: 'label', index: pending.index };
            return actions.deleteSelected();
          }
          closeLabelEditor();
          actions.requestDraw();
          return false;
        }
        if (pending.index === undefined && state.labels.length >= MAX_LABELS) {
          closeLabelEditor();
          return false;
        }
        actions.pushHistory();
        if (pending.index !== undefined) {
          state.labels[pending.index].text = text;
          state.labels[pending.index].kind = kind;
          state.selected = { kind: 'label', index: pending.index };
        } else {
          state.labels.push({ text, kind,
            x: Math.round(wrapX(pending.x, state.width) * 100) / 100,
            y: Math.round(Math.min(state.height, Math.max(0, pending.y)) * 100) / 100 });
          state.selected = { kind: 'label', index: state.labels.length - 1 };
        }
        state.lastLabelKind = kind;
        state.tools.add('label');
        closeLabelEditor();
        actions.requestDraw();
        actions.scheduleDraft();
        return true;
      }
      return {
        showEditorFields, openEditor, placeEditor, openRealmEditor, openCityEditor, openRoadEditor,
        saveRoad, escapeAttribute, openLabelEditor, closeLabelEditor, saveRealm, saveCity,
        saveLabel, hasPendingLabelEdits,
      };
    }
    return { create };
}));

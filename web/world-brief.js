/* CartoVox authored World Brief form, starter catalog and autosave. */
(function attachAtlasWorldBrief(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldBrief = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function worldBriefModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    const BriefLimits = typeof module !== 'undefined' && module.exports
      ? require('./brief-limits.js') : globalThis.AtlasBriefLimits;
    const BriefPositioning = typeof module !== 'undefined' && module.exports
      ? require('./brief-positioning.js') : globalThis.AtlasBriefPositioning;
    const BriefSizing = typeof module !== 'undefined' && module.exports
      ? require('./brief-sizing.js') : globalThis.AtlasBriefSizing;
    const BriefAreaEffects = typeof module !== 'undefined' && module.exports
      ? require('./brief-area-effects.js') : globalThis.AtlasBriefAreaEffects;
    const ReviewTools = typeof module !== 'undefined' && module.exports
      ? require('./brief-review-tools.js') : globalThis.AtlasBriefReviewTools;
    const Ledger = typeof module !== 'undefined' && module.exports
      ? require('./brief-ledger.js') : globalThis.AtlasBriefLedger;
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) =>
        Object.hasOwn(values, name) ? String(values[name]) : match);
    function openDisc() {
      const disc = globalThis.AtlasContinentMaps?.instance?.disc?.() || null;
      return disc && Number(disc.globe_radius_km) > 0 ? disc : null;
    }
    function flatSheet() {
      return globalThis.AtlasMapGeometry?.flatSheet?.() || null;
    }
    function shapedPlace(lat, lon) {
      return globalThis.AtlasMapGeometry?.shapedPointText?.({ lat: Number(lat), lon: Number(lon) }) || null;
    }
    function discKm(lat, lon) {
      const disc = openDisc(); if (!disc) return null;
      const plane = globalThis.AtlasContinentMaps?.discPlane;
      if (plane?.reading) {
        const at = plane.reading(disc, lat, lon);
        return { distance: at.distance_km, bearing: Math.round(at.bearing_deg) % 360 };
      }
      const back = disc.face === 'back';
      const arc = back ? 90 + Number(lat) : 90 - Number(lat);
      const rho = 2 * Number(disc.globe_radius_km) * Math.sin(arc * Math.PI / 360);
      const turn = Number(lon) * Math.PI / 180;
      const x = back ? -rho * Math.sin(turn) : rho * Math.sin(turn);
      const y = back ? -rho * Math.cos(turn) : -rho * Math.cos(turn);
      return { distance: Math.hypot(x, y), bearing: Math.round((Math.atan2(x, y) * 180 / Math.PI + 360) % 360) % 360 };
    }
    function discLatLon(distance, bearing) {
      const disc = openDisc(); if (!disc) return null;
      const turn = Number(bearing) * Math.PI / 180, far = Math.max(0, Number(distance));
      const x = far * Math.sin(turn), y = far * Math.cos(turn);
      const plane = globalThis.AtlasContinentMaps?.discPlane;
      if (plane?.inverse) return plane.inverse(disc, x, y);
      const back = disc.face === 'back', rho = Math.hypot(x, y);
      const arc = 2 * Math.asin(Math.min(1, rho / (2 * Number(disc.globe_radius_km))));
      return { lat: back ? arc * 180 / Math.PI - 90 : 90 - arc * 180 / Math.PI,
        lon: Math.atan2(back ? -x : x, back ? y : -y) * 180 / Math.PI };
    }
    function sheetKm(lat, lon) {
      return globalThis.AtlasMapGeometry?.sheetPointKm?.({ lat: Number(lat), lon: Number(lon) }, flatSheet()) || null;
    }
    function sheetLatLon(east, north) {
      const sheet = flatSheet(); if (!sheet) return null;
      return { lon: (Number(east) + sheet.width_km / 2) / sheet.width_km * 360 - 180,
        lat: Number(north) / (sheet.height_km / 2) * 90 };
    }
    /* A sentence the reading wrote, in the reader's language: the message
       its record carries beside the English (world/ui_text.py sidecars),
       else that English. The reading itself stays as sent, because its
       English words are what Apply writes into the brief. */
    const sayServer = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english)
      ?? String(english ?? '');
    const sayField = (record, field) => sayServer(record?.i18n?.[field], record?.[field]);
    const sayItem = (record, field, index) => sayServer(record?.i18n?.[field]?.[index], record?.[field]?.[index]);

    const WORLD_BRIEF_STORE = 'fantasymap.worldBrief';
    /* Which of the sheet's controls the author has set since it started,
       kept beside the brief so a reload still knows. */
    const WORLD_BRIEF_TOUCHED_STORE = 'fantasymap.worldBriefTouched';
    const CHANGE_FIELDS = Object.freeze([
      'brief-thesis', 'brief-story-frame', 'brief-geology-age', 'brief-coasts',
      'brief-land', 'brief-mountains', 'brief-temperature', 'brief-wetness',
      'brief-seasons', 'brief-rivers', 'brief-forests', 'brief-density', 'brief-lore', 'brief-maritime',
      'brief-contact', 'brief-ocean-divide',
      'brief-magic', 'brief-magic-source', 'brief-magic-cost',
      'brief-name-length', 'brief-apostrophes', 'brief-family-relation',
      'brief-family-min', 'brief-family-max', 'brief-family-allowed',
      'brief-family-forbidden', 'brief-must-have', 'brief-prefer', 'brief-avoid',
    ]);
    const LIVE_TEXT_FIELDS = Object.freeze([
      'brief-thesis', 'brief-must-have', 'brief-prefer', 'brief-avoid',
    ]);
    /* The brief fields each choice on the sheet writes. A geography's own
       starter values land on every one of these the author has not set;
       the description, the rules, placed climates and tongues are the
       author's words and are never a starter's to replace. */
    const CONTROL_FIELDS = Object.freeze({
      'brief-story-frame': ['story_frame'],
      'planet-pills': [],
      'brief-geology-age': ['geology.age'],
      'brief-coasts': ['geology.coasts'],
      'brief-land': ['topology.land_fraction'],
      'brief-ocean-divide': ['topology.ocean_divide'],
      'brief-mountains': ['geology.mountains'],
      'brief-temperature': ['climate.temperature'],
      'brief-wetness': ['climate.wetness'],
      'brief-seasons': ['climate.seasonality'],
      'brief-rivers': ['hydrology.great_rivers'],
      'brief-forests': ['climate.forests'],
      'brief-density': ['civilisation.density', 'civilisation.realms'],
      'brief-lore': ['civilisation.lore'],
      'brief-maritime': ['civilisation.maritime'],
      'brief-contact': ['civilisation.overseas_contact'],
      'brief-domestication-hearths': ['civilisation.use_domestication_hearths'],
      'brief-magic': ['magic.prevalence'],
      'brief-magic-source': ['magic.source'],
      'brief-magic-cost': ['magic.cost'],
      'brief-name-length': ['naming.max_syllables'],
      'brief-apostrophes': ['naming.apostrophes'],
      'brief-family-relation': ['naming.family_relation'],
      'brief-family-min': ['naming.family_count'],
      'brief-family-max': ['naming.family_count'],
      'brief-family-allowed': ['naming.allowed_families'],
      'brief-family-forbidden': ['naming.forbidden_families'],
    });
    /* The keys a rule may carry when it is more than words
       (world/brief.py RULE_KEYS). */
    const RULE_KEYS = Object.freeze(['rule', 'metric', 'min', 'max', 'unit', 'label', 'weight']);
    const READING_DELAY_MS = 450;
    const MAX_PLACES = 32;
    /* Brief diagnostics Describe does not show (world/brief.py codes). */
    const QUIET_MESSAGE_CODES = Object.freeze(['unknown_fields', 'unread_choice']);
    /* How many cues of one kind stand open before the rest fold away. */
    const VISIBLE_CUES = 4;
    /* The Land step's shape checks: each select writes one of its rule
       phrases into Prefer (world/metrics.py RULE_PHRASES measures them) and
       reads its choice back from Prefer, so the reading's suggestion and
       the select are the same rule. '' asks for nothing. */
    const SHAPE_CHECKS = Object.freeze({
      'brief-check-sizes': ['graded continent sizes', 'even continent sizes'],
      'brief-check-hemisphere': ['northern land majority', 'southern land majority',
        'land in both hemispheres'],
      'brief-check-north-pole': ['land at the north pole', 'sea at the north pole'],
      'brief-check-south-pole': ['land at the south pole', 'sea at the south pole'],
      'brief-check-islands': ['few islands', 'some islands', 'many islands'],
    });
    /* What a suggestion that would replace the author's own value says. */
    const OVERRIDE_NOTES = Object.freeze({
      limits: 'You set {current} in Limits; this would replace it.',
      advanced: 'You set {current} in Advanced; this would replace it.',
      brief: 'You chose {current}; this would replace it.',
    });
    const squash = text => String(text || '').split(/\s+/).filter(Boolean).join(' ');
    function cueKey(cue) {
      const ordered = value => Array.isArray(value) ? value.map(ordered)
        : value && typeof value === 'object' ? Object.fromEntries(
          Object.keys(value).sort().map(key=>[key,ordered(value[key])])) : value;
      return JSON.stringify(ordered([cue.kind || 'brief',cue.field,cue.value,cue.replace_rules || []]));
    }
    // An applied check appears in the next reading's list of existing
    // rules. Its identity for live apply/undo is the change the words ask
    // for, independent of the rules that happened to be there before it.
    function liveCueKey(cue) {
      return cueKey({ ...cue, replace_rules: [] });
    }
    /* The Land coverage bands as shares of the surface, and the edges that
       read a saved range back into one. world/brief.py (LAND_BANDS,
       _land_band) is the definition; tests/test_brief_schema.py pins this
       copy to it. A band is a target; no range at all ('auto', the
       default) leaves the share to the land shape and planet. */
    const LAND_AUTO = 'auto';
    const LAND_BANDS = Object.freeze({
      low: Object.freeze([0.18, 0.27]),
      balanced: Object.freeze([0.26, 0.36]),
      high: Object.freeze([0.34, 0.45]),
      // No world ocean: seas in enclosed basins, or no water at all.
      inland: Object.freeze([0.86, 0.9]),
      dry: Object.freeze([1, 1]),
    });

    function landBand(range) {
      if (range == null || range === LAND_AUTO) return LAND_AUTO;
      const middle = (Number(range?.[0]) + Number(range?.[1])) / 2;
      if (!Number.isFinite(middle)) return 'balanced';
      if (middle >= 0.995) return 'dry';
      if (middle >= 0.6) return 'inland';
      return middle < 0.28 ? 'low' : (middle > 0.33 ? 'high' : 'balanced');
    }
    /* How each kind of cue is introduced, so a suggestion that moves the
       planet or the Advanced sheet says so before it is applied. */
    const CUE_GROUPS = Object.freeze([
      { kind: 'brief', title: 'Your brief' },
      { kind: 'planet', title: 'Planet type' },
      { kind: 'setting', title: 'Advanced settings' },
      { kind: 'output', title: 'Build outputs' },
    ]);
    /* What each collapsed constraint panel says about itself. A disclosure
       that only says "Land & sea" makes the author open all three to find
       out what the brief currently asks for; these read the answers back on
       the summary line, so the whole brief is legible closed. */
    const BRIEF_SUMMARIES = Object.freeze({
      land: ['brief-geology-age', 'brief-coasts', 'brief-land', 'brief-ocean-divide',
        'brief-mountains'],
      climate: ['brief-temperature', 'brief-wetness', 'brief-seasons',
        'brief-rivers', 'brief-forests'],
      peoples: ['brief-lore', 'brief-maritime', 'brief-contact', 'brief-magic',
        'brief-magic-source', 'brief-magic-cost'],
      languages: ['brief-family-relation', 'brief-family-min',
        'brief-family-max', 'brief-name-length', 'brief-apostrophes'],
    });

    function copy(value) {
      return value == null ? value : JSON.parse(JSON.stringify(value));
    }

    function getPath(brief, path) {
      return path.split('.').reduce((value, key) => value?.[key], brief);
    }

    function setPath(brief, path, value) {
      const keys = path.split('.');
      const last = keys.pop();
      const holder = keys.reduce((node, key) => {
        if (!node[key] || typeof node[key] !== 'object') node[key] = {};
        return node[key];
      }, brief);
      if (value === undefined) delete holder[last];
      else holder[last] = copy(value);
    }

    /* A field's value as the page tells two apart: a land range by its
       band, a list by its members. */
    function comparable(path, value) {
      if (path === 'topology.land_fraction') return value ? landBand(value) : '';
      return value === undefined ? '' : JSON.stringify(value);
    }

    /* A rule as its box shows it: its words, or for a measured rule with no
       words, its label or the measurement it names. */
    function ruleText(rule) {
      if (typeof rule === 'string') return rule;
      return String(rule?.rule || rule?.label || rule?.metric || '');
    }

    function collectRules(text, previous=[]) {
      const source=String(text || ''),known=new Map();
      for (const rule of previous) {
        const label=ruleText(rule).trim();
        if (!label) continue;
        if (!known.has(label)) known.set(label,[]);
        known.get(label).push(rule);
      }
      const labels=[...known.keys()].sort((a,b)=>b.length-a.length);
      const rows=[];let at=0;
      while (at<source.length) {
        while (at<source.length && /[\s,]/.test(source[at])) at++;
        if (at>=source.length) break;
        // A retained label may itself contain commas. Consume it as one
        // request before treating commas between new requests as separators.
        const label=labels.find(label=>source.startsWith(label,at)
          && /^\s*(?:,|$)/.test(source.slice(at+label.length)));
        const end=label?at+label.length:(source.indexOf(',',at)<0?source.length:source.indexOf(',',at));
        const words=source.slice(at,end).trim(),held=known.get(words)?.shift();
        if (words) rows.push(held && typeof held==='object'
          ? Object.fromEntries(RULE_KEYS.filter(key=>key in held).map(key=>[key,copy(held[key])]))
          : {rule:words});
        at=end;
      }
      return rows;
    }

    /* "a, b and c". */
    function listing(items) {
      return items.length > 1
        ? t('{items} and {last}', { items: items.slice(0, -1).join(', '), last: items[items.length - 1] })
        : items.join('');
    }

    function create(context = {}) {
      const doc = context.document || {};
      const trackWork = (task, options) => Helpers.trackWork(task, options, doc);
      const state = context.state || {};
      const request = context.fetch;
      const storage = context.storage || {
        getItem: () => null,
        setItem: () => {},
      };
      const renderContract = context.renderContract || (() => {});
      const reconcileDomestication = context.reconcileDomestication
        || (() => {});
      const updateOverrideCount = context.updateOverrideCount || (() => {});
      const loadCreationChecklist = context.loadCreationChecklist || (() => {});
      const adjustGeneratedRecipe = context.adjustGeneratedRecipe || (() => {});
      const logError = context.logError || (() => {});
      const escapeHtml = context.escapeHtml || (value => String(value));
      const applyArchetype = context.applyArchetype || (() => {});
      const requestConfirmation = context.requestConfirmation || (async () => true);
      const schedule = context.setTimeout || setTimeout;
      const cancel = context.clearTimeout || clearTimeout;
      const listeners = [];
      let initialized = false;
      let starterRequest = null;
      let readingTimer = null;
      let readingVersion = 0;
      let readingInFlight = false;
      /* The Advanced changes the last reading was asked about: a setting
         changed anywhere else (the planet panel, the Advanced list) reads
         again, so the Setup checks follow it. */
      let readSettings = null;
      const settingsKey = () => JSON.stringify(context.settingsOverrides?.() || {});
      let lastReading = null;
      const selectedCues = new Set();
      // Worldwide offers the author ticked; a fresh reading repaints the
      // chips, and a tick must not vanish under the pointer.
      const selectedProxies = new Set();
      let reviewFilter=ReviewTools.filters();
      let applyingCues = false;
      // Whether the reading shows its checkboxes (renderReading).
      let choosingCues = false;
      let cueApplyStatus = '';
      /* Words apply as you type (the app passes ``liveApply``). Every
         suggestion the reading makes that would not replace something the
         author set by hand is applied as soon as it is read, and shown as a
         chip under the description: "archipelago → shattered archipelago ×".
         The × takes it back and keeps it dismissed; deleting the words takes
         it back too. Each applied word keeps how to undo itself, recorded
         just before it was applied. A word is tried at most LIVE_ATTEMPTS
         times while it stays in the description, so a control that will not
         take a value cannot loop the reading. */
      const liveApply = Boolean(context.liveApply);
      const LIVE_ATTEMPTS = 2;
      const liveApplied = new Map();
      const liveAttempts = new Map();
      let liveRunning = false;
      let liveAgain = false;
      const placeDrafts = new Map();
      const areaEffects = BriefAreaEffects.create({escapeHtml,catalog:()=>state.briefAreaEffects || [],
        host:()=>doc.getElementById?.('brief-placed-features'),rows:placeRows,
        save:(row,region)=>{storePlace(region,row.applied);scheduleReading();},render:()=>renderPlaces()});
      const positioning = BriefPositioning.create({escapeHtml,fetch:request,trackWork,
        host:()=>doc.getElementById?.('brief-placed-features'),rows:placeRows,
        areas:()=>state.activeBrief?.region_briefs || [],
        homelands:()=>context.placementAnchors?.()?.realms || [],
        inputs:()=>({brief:state.activeBrief,overrides:context.settingsOverrides?.() || {},planet_profile:context.planetProfile?.() || null}),
        apply:(row,point)=>{if (!row) return;storePlace({...copy(row.region),...point},row.applied);placePicking=null;scheduleReading();},
        render:()=>renderPlaces(),
      });
      let placePicking = null;
      let placeMapPointer = null;
      let placePointerRelease = null;
      const sizing=BriefSizing.create({escapeHtml,fetch:request,trackWork,
        host:()=>doc.getElementById?.('brief-placed-features'),rows:placeRows,
        inputs:()=>({brief:state.activeBrief,overrides:context.settingsOverrides?.() || {},planet_profile:context.planetProfile?.() || null}),
        apply:(row,dimensions)=>{if(!row)return;storePlace({...copy(row.region),...dimensions},row.applied);scheduleReading();},
        render:()=>renderPlaces()});
      let placesRenderPending = false;
      let placesThesis = null;
      /* The reading is rebuilt from scratch every time it is read — including
         the read that follows an Apply. A fold the author opened has to
         survive that, or applying the first of three folded cues shuts the
         list on the other two and they have to go looking for it again. Only
         an explicit toggle is remembered, so the checks fold that opens
         itself while the reading has nothing else to say still closes itself
         once the cues arrive. */
      const foldState = new Map();
      /* What the panel last painted, so a read that changes nothing does not
         replace the panel underneath the author's cursor. */
      let lastMarkup = null;
      /* The controls the author has set since the sheet started, by id. A
         new geography brings its own starter values to every other one. */
      let touched = new Set();
      /* What the last change of geography did to the sheet, said beside it. */
      let lastSwitch = null;
      /* The Build step's account as last painted, and the author's own
         answer to whether it stands open (null until they toggle it). */
      let lastAccountMarkup = null;
      let accountOpen = null;
      const limits = BriefLimits.create({document: doc,
        read: () => state.activeBrief || {},
        loadCatalog: async () => (await loadVocabulary()).limits,
        refreshReading: () => readThesis(),
        write: next => {
          state.activeBrief = {...(state.activeBrief || {}), ...next};
          for (const key of ['must_have', 'prefer', 'avoid']) {
            const input = doc.getElementById?.({must_have:'brief-must-have', prefer:'brief-prefer', avoid:'brief-avoid'}[key]);
            if (input) input.value = (next[key] || []).map(ruleText).join(', ');
          }
          collect(); scheduleReading();
          return !state.briefSaveFailed;
        },
      });

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      /* ---- what the author has set -------------------------------------- */

      function saveTouched() {
        try {
          storage.setItem(WORLD_BRIEF_TOUCHED_STORE, JSON.stringify([...touched]));
        } catch (_error) {
          // The brief's own autosave reports a full store; this rides on it.
        }
      }

      function rememberedTouched() {
        try {
          const list = JSON.parse(storage.getItem(WORLD_BRIEF_TOUCHED_STORE) || 'null');
          return Array.isArray(list)
            ? new Set(list.filter(id => CONTROL_FIELDS[id])) : null;
        } catch (_error) {
          return null;
        }
      }

      function markTouched(id) {
        if (!CONTROL_FIELDS[id] || touched.has(id)) return;
        touched.add(id);
        saveTouched();
      }

      function starterFor(archetype) {
        const rows = state.briefStarters || [];
        const geography = rows.find(item => item.id === archetype);
        if (!geography) return null;
        const planet = rows.find(item => item.planet_profile
          === context.planetProfile?.());
        const balanced = rows.find(item => item.id === 'balanced');
        // The shape's name in the reader's language (its sidecar).
        if (!planet || !balanced) return { ...geography, name: sayField(geography, 'name') };
        const composed = copy(geography);
        composed.name = `${sayField(geography, 'name') || archetype} · ${sayField(planet, 'name')}`;
        // Planet starters contain only additions their physical profile does
        // not already supply. Overlay those differences, retaining the land
        // shape's own description choices and its archetype.
        Object.values(CONTROL_FIELDS).flat().forEach(path => {
          const value = getPath(planet.brief, path);
          if (value !== undefined && comparable(path, value)
            !== comparable(path, getPath(balanced.brief, path))) {
            setPath(composed.brief, path, value);
          }
        });
        return composed;
      }

      function applyPlanetStarter() {
        return applyStarter(state.activePreset || 'balanced', false);
      }

      /* A brief that arrives whole — an autosave from before this record was
         kept, a recipe — says what its author chose by where it departs from
         its own geography's starter. A field it does not hold was not chosen.
         With no starter to compare against, every value it holds is the
         author's: a starter must never overwrite one. */
      function touchedFrom(brief) {
        const starter = starterFor(brief?.topology?.archetype || state.activePreset);
        return new Set(Object.entries(CONTROL_FIELDS)
          .filter(([, paths]) => paths.some(path => {
            const value = getPath(brief, path);
            return value !== undefined && (!starter?.brief
              || comparable(path, value) !== comparable(path, getPath(starter.brief, path)));
          }))
          .map(([id]) => id));
      }

      function setTouched(next) {
        touched = next;
        saveTouched();
      }

      /* What a control says, in the page's words: its label, and what it
         holds now as a value to compare and as text to show. */
      function controlLabel(id) {
        const node = doc.getElementById?.(id);
        const holder = node?.closest?.('label') || node?.labels?.[0];
        // The label's own words, without a hint's info button inside it.
        const own = element => Array.from(element?.childNodes || [])
          .filter(child => child.nodeType === 3)
          .map(child => child.textContent).join('').trim();
        const text = node?.getAttribute?.('aria-label')
          || own(holder?.querySelector?.('strong'))
          || own(holder?.querySelector?.('span'))
          || id.replace(/^brief-/, '').replace(/-/g, ' ');
        return String(text).replace(/\s+/g, ' ').trim();
      }

      function controlState(id) {
        const node = doc.getElementById?.(id);
        if (!node) return { value: '', text: '' };
        if (node.type === 'checkbox') {
          return { value: String(!!node.checked), text: node.checked ? 'on' : 'off' };
        }
        if (node.multiple) {
          const chosen = Array.from(node.selectedOptions || []).filter(option => option.value);
          return { value: chosen.map(option => option.value).join(','),
            text: chosen.map(option => String(option.textContent || option.value).trim())
              .join(', ') || 'any' };
        }
        return { value: String(node.value ?? ''), text: chosenLabel(id) || String(node.value ?? '') };
      }

      function renderSwitchNote() {
        const host = doc.getElementById?.('brief-geography-note');
        if (!host) return;
        host.textContent = lastSwitch?.text || '';
        host.hidden = !lastSwitch;
      }

      function clearSwitchNote() {
        lastSwitch = null;
        renderSwitchNote();
      }

      function validLandRange(range) {
        return Array.isArray(range) && range.length === 2
          && range.every(value => typeof value === 'number' && Number.isFinite(value))
          && range[0] >= 0 && range[0] <= range[1] && range[1] <= 1;
      }

      /* An old explicit band cannot tell us whether it was a default or the
         author's choice. Keep it, show what it overrides, and let the author
         release this one target without resetting the rest of their brief. */
      function renderLandCoverage() {
        const control = doc.getElementById?.('brief-land');
        if (!control) return;
        const automatic = Array.from(control.options || []).find(option => option.value === LAND_AUTO);
        if (automatic) automatic.textContent = t('From land shape & planet');
        const holder = doc.getElementById?.('brief-land-field');
        const ensure = (id, tag) => {
          let element = doc.getElementById?.(id);
          if (!element && doc.createElement && holder?.appendChild) {
            element = doc.createElement(tag);
            element.id = id;
            holder.appendChild(element);
          }
          return element;
        };
        const note = ensure('brief-land-source-note', 'small');
        const release = ensure('btn-brief-land-auto', 'button');
        const range = state.activeBrief?.topology?.land_fraction;
        const explicit = validLandRange(range);
        if (note) {
          const target = explicit ? Number(((range[0] + range[1]) * 50).toFixed(2)) : null;
          note.textContent = explicit
            ? t('Your brief targets {target}% land, overriding land shape and planet. Use the automatic choice to follow them.', { target })
            : t('Land coverage follows the land shape and planet.');
          note.setAttribute?.('role', 'status');
          const described = new Set((control.getAttribute?.('aria-describedby') || '').split(/\s+/).filter(Boolean));
          described.add(note.id);
          control.setAttribute?.('aria-describedby', [...described].join(' '));
        }
        if (release) {
          release.type = 'button';
          release.className = 'text-btn';
          release.textContent = t('Use land shape & planet');
          release.hidden = !explicit;
          if (initialized && !listeners.some(row => row.target === release && row.type === 'click')) {
            listen(release, 'click', releaseLandCoverage);
          }
        }
      }

      function releaseLandCoverage() {
        const control = doc.getElementById?.('brief-land');
        if (!control || !validLandRange(state.activeBrief?.topology?.land_fraction)) return false;
        control.value = LAND_AUTO;
        markTouched('brief-land');
        collect('brief-land');
        control.focus?.();
        scheduleReading();
        return true;
      }

      globalThis.CartoVoxClose?.watch('brief', () => state.briefSaveFailed && 'World brief in Create', save);

      function save() {
        if (!state.activeBrief) return true;
        try {
          storage.setItem(WORLD_BRIEF_STORE, JSON.stringify(state.activeBrief));
          state.briefSaveFailed = false;
          return true;
        } catch (error) {
          state.briefSaveFailed = true;
          return false;
        }
      }

      function syncFamilyRange() {
        const relation = doc.getElementById?.('brief-family-relation');
        const oneFamily = relation?.value === 'one_family';
        [['brief-family-min', '2'], ['brief-family-max', '6']]
          .forEach(([id, fallback]) => {
            const node = doc.getElementById?.(id);
            if (!node) return;
            if (oneFamily) {
              if (node.value !== '1') node.dataset.previousValue = node.value;
              node.value = '1';
              node.disabled = true;
            } else {
              node.disabled = false;
              if (node.value === '1') {
                node.value = node.dataset.previousValue || fallback;
                delete node.dataset.previousValue;
              }
            }
          });
      }

      /* The label of what a select currently holds, shortened to the part
         before any explanation after a dash, dot or bracket, for a one-line
         summary. */
      function chosenLabel(id) {
        const node = doc.getElementById?.(id);
        if (!node) return '';
        const options = node.options || [];
        const chosen = Array.from(options).find(
          option => option.value === node.value) || options[node.selectedIndex];
        const text = String(chosen?.textContent ?? chosen?.label ?? node.value);
        return text.split(/\s+[—·(]/)[0].trim();
      }

      // Only query while a relevant tab is open. A late reply must never
      // put yesterday's tongue over the one being edited.
      let lastExample = '';
      let exampleRevision = 0;
      function previewSettlements() {
        const host = doc.querySelector?.('.brief-section:not([hidden]) .brief-settlements');
        if (!host || !request) return;
        const density = doc.getElementById('brief-density');
        const dots = host.querySelector('.brief-town-dots');
        const count = { sparse: 3, balanced: 7, dense: 14, 'balanced:authored': 7 }[density.value] || 0;
        dots.hidden = !count;
        dots.innerHTML = '<i></i>'.repeat(count);
        host.querySelector('[data-town-density]').textContent = chosenLabel('brief-density');
        const line = host.querySelector('[data-town-examples]');
        const choices = doc.getElementById('brief-family-allowed');
        const exclude = new Set(Array.from(doc.getElementById('brief-family-forbidden').selectedOptions, o => o.value));
        const usable = Array.from(choices.options).filter(o => o.value && !exclude.has(o.value));
        const family = usable.find(o => o.selected) || usable[0];
        const tongues = state.activeBrief?.naming?.tongues || [];
        const tongue = tongues.find(row => 'tongue:' + row.id === family?.value);
        const body = JSON.stringify({
          ...(tongue ? { tongue, tongues } : { family: family?.value }),
          count: 3, max_syllables: Number(doc.getElementById('brief-name-length').value),
          apostrophes: doc.getElementById('brief-apostrophes').value,
        });
        const key = host.closest('section').id + count + body;
        if (key === lastExample) return;
        lastExample = key;
        const revision = ++exampleRevision;
        line.textContent = '';
        if (!family || !count) return;
        request('/api/tongues/preview', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body,
        }).then(response => response.json()).then(data => {
          if (revision !== exampleRevision || !data.names?.length) return;
          line.textContent = family.textContent + ' · ' + data.names.map(row => row.name).join(', ');
        }).catch(() => { if (revision === exampleRevision) lastExample = ''; });
      }

      function renderGroupSummaries() {
        previewSettlements();
        Object.entries(BRIEF_SUMMARIES).forEach(([group, ids]) => {
          const host = doc.querySelector?.(`[data-brief-summary="${group}"]`);
          if (!host) return;
          const tongues = (state.activeBrief?.naming?.tongues || []).length;
          const zones = (state.activeBrief?.climate_zones || []).length;
          const parts = group === 'languages'
            ? [chosenLabel('brief-family-relation'),
               `${chosenLabel('brief-family-min')}–${
                 chosenLabel('brief-family-max')} families`,
               chosenLabel('brief-name-length') + ' names',
               tongues ? `${tongues} tongue${tongues === 1 ? '' : 's'}` : '']
            : ids.map(chosenLabel).concat(group === 'climate' && zones
              ? [`${zones} placed climate${zones === 1 ? '' : 's'}`] : []);
          const summary = parts.filter(Boolean).join(' · ');
          host.textContent = summary;
          // The column is narrow enough to ellipsise four answers, so the
          // whole line is always available on hover.
          host.title = summary;
        });
      }

      /* Climates with a place ("a large desert across the centre of the
         largest continent"). They arrive from a thesis cue and leave by
         their own remove button; generation resolves them on the land it
         builds (world/climate_zones.py). */
      const ZONE_LABELS = Object.freeze({
        desert: 'Desert', dry: 'Dry steppe', wet: 'Wet, green country',
        cold: 'Cold country', warm: 'Warm country',
      });
      function zoneText(zone) {
        // Each piece is a message (desert, small, the north): a size goes
        // with its climate as one phrase, which a language may turn round.
        const climate = t((ZONE_LABELS[zone.climate] || zone.climate).toLowerCase());
        const sized = zone.size && zone.size !== 'medium' ? t('{size} {climate}', { size: t(zone.size), climate }) : climate;
        const where = t(`the ${zone.where === 'centre' ? 'centre' : zone.where}`);
        return t('{climate} across {where} of the largest continent', { climate: sized, where });
      }

      function renderZones() {
        const host = doc.getElementById?.('brief-climate-zones');
        if (!host) return;
        const zones = state.activeBrief?.climate_zones || [];
        host.hidden = !zones.length;
        host.innerHTML = zones.length
          ? `<span class="brief-zones-label" data-i18n="Placed climates">Placed climates</span><ul>${
            zones.map((zone, index) => `<li><span>${escapeHtml(
              zoneText(zone).replace(/^./, first => first.toUpperCase()))}</span>
              <button type="button" class="text-btn" data-remove-zone="${index}"
                aria-label="${escapeHtml(t('Remove {name}', { name: zoneText(zone) }))}" data-i18n="Remove">Remove</button></li>`)
              .join('')}</ul>`
          : '';
      }

      function placeRows() {
        const saved = state.activeBrief?.region_briefs || [];
        const ids = new Set(saved.map(row => row.id));
        return [...saved.map(region => ({region, applied: true})),
          ...(lastReading?.places?.proposals || []).filter(row => !ids.has(row.id))
            .map(row => ({...row, region: placeDrafts.get(row.id) || row.region, applied: false}))];
      }

      /* Where an area sits. Picking it on the map is the main way; the
         numbers wait under Exact position. A saved outline of another shape
         is edited in the world's own area tools. */
      function placeLocation(region, exactOpen) {
        const circle = region.shape === 'circle';
        const rect = region.shape === 'rect';
        if (!circle && !rect) {
          return '<p class="side-note" data-keep-note data-i18n="Edit this outline in the world’s area tools.">Edit this outline in the world’s area tools.</p>';
        }
        const id = escapeHtml(region.id);
        const disc = openDisc(), sheet = disc ? null : flatSheet();
        const where = shapedPlace(region.lat, region.lon)
          || t('{lat}° latitude, {lon}° longitude', { lat: region.lat, lon: region.lon });
        const size = circle ? t('{radius} km radius', { radius: region.radius_km })
          : sheet ? t('{height} km by {width} km', {
            height: Math.round(Number(region.lat_span_deg) / 90 * sheet.height_km),
            width: Math.round(Number(region.lon_span_deg) / 180 * sheet.width_km) })
          : t('{height}° by {width}°', { height: region.lat_span_deg, width: region.lon_span_deg });
        const shown = disc ? discKm(region.lat, region.lon) : sheet ? sheetKm(region.lat, region.lon) : null;
        const latValue = disc && shown ? Math.round(shown.distance) : sheet && shown ? Math.round(shown.x) : region.lat;
        const lonValue = disc && shown ? shown.bearing : sheet && shown ? Math.round(shown.y) : region.lon;
        const number = (field, label, min, max, step, value = region[field]) => `<label><span data-i18n="${label}">${
          escapeHtml(t(label))}</span><input type="number" data-place-field="${field}" value="${
          escapeHtml(String(value))}" min="${min}" max="${max}" step="${globalThis.AtlasFormatting?.decimalStep(value, min) ?? step}"></label>`;
        return `<div class="thesis-place-locate">
          <button type="button" class="btn btn-ghost btn-sm" data-place-pick="${id}"
            aria-pressed="${placePicking === region.id}" data-i18n="Pick on map">Pick on map</button>
          <span class="thesis-place-where">${escapeHtml(where)} · ${escapeHtml(size)}</span>
        </div>
        <details class="thesis-place-exact" ${exactOpen ? 'open' : ''}><summary data-i18n="Exact position">Exact position</summary>
          <div class="thesis-place-fields">
            ${disc ? number('lat', 'Distance from the hub in km', 0, Number(disc.rim_km) || 90, 0.1, latValue)
              : sheet ? number('lat', 'East (km)', -sheet.width_km / 2, sheet.width_km / 2, 0.1, latValue)
              : number('lat', 'Latitude (°)', -90, 90, 0.1)}
            ${disc ? number('lon', 'Bearing (0–359°)', 0, 359, 0.1, lonValue)
              : sheet ? number('lon', 'North (km)', -sheet.height_km / 2, sheet.height_km / 2, 0.1, lonValue)
              : number('lon', 'Longitude (°)', -180, 180, 0.1)}
            ${circle ? number('radius_km', 'Radius (km)', 10, 2500, 10)
              : sheet ? `${number('lat_span_deg', 'Area height (km)', 1, sheet.height_km, 1, Math.round(Number(region.lat_span_deg) / 90 * sheet.height_km))}${number('lon_span_deg', 'Width (km)', 1, sheet.width_km, 1, Math.round(Number(region.lon_span_deg) / 180 * sheet.width_km))}`
              : `${number('lat_span_deg', 'Height (°)', 0.1, 90, 0.1)}${number('lon_span_deg', 'Width (°)', 0.1, 180, 0.1)}`}
          </div>
        </details>`;
      }

      function placeFields(region, applied, open = {}) {
        const circle = region.shape === 'circle';
        const setting = (field, scale = 1) => region[field] == null ? '' : String(Math.round(region[field] * scale * 1e6) / 1e6);
        return `<label class="brief-field" data-i18n="Area name">Area name<input data-place-field="name" value="${escapeHtml(region.name || '')}" maxlength="160"></label>
        <label class="thesis-place-enabled" data-i18n="Use this area in generation"><input type="checkbox" data-place-field="enabled" ${region.enabled===false?'':'checked'}> Use this area in generation</label>
        ${placeLocation(region, open.exact)}
        <label class="side-note" data-i18n="Area description">Area description<textarea class="thesis-place-description" data-place-field="text" maxlength="4000">${escapeHtml(region.text || '')}</textarea></label>
        ${areaEffects.markup(region, open.effects)}
        <details class="thesis-place-tuning" data-depth="advanced" ${open.tuning?'open':''}><summary data-i18n="Shape the ground">Shape the ground</summary>
          <p class="side-note" data-i18n="Leave a field empty to follow the description. These controls change the ground; climate, vegetation and landmarks keep their own requests.">Leave a field empty to follow the description. These controls change the ground; climate, vegetation and landmarks keep their own requests.</p>
          <div class="thesis-place-fields">
            <label><span data-i18n="Terrain effect (%)">Terrain effect (%)</span><input type="number" data-place-field="terrain_strength" value="${escapeHtml(setting('terrain_strength',100))}" min="0" max="100" step="0.001" placeholder="100"></label>
            <label><span data-i18n="Relief / basin cut (m)">Relief / basin cut (m)</span><input type="number" data-place-field="terrain_amount_m" value="${escapeHtml(setting('terrain_amount_m'))}" min="1" max="5000" step="0.001"></label>
            <label><span data-i18n="Brush edge hardness (%)">Brush edge hardness (%)</span><input type="number" data-place-field="terrain_hardness" value="${escapeHtml(setting('terrain_hardness',100))}" min="0" max="100" step="0.001"></label>
            <label><span data-i18n="Channel bearing (°)">Channel bearing (°)</span><input type="number" data-place-field="terrain_bearing_deg" value="${escapeHtml(setting('terrain_bearing_deg'))}" min="0" max="360" step="0.001" ${circle?'':'disabled'}></label>
            <label><span data-i18n="Kept ground soft edge (km)">Kept ground soft edge (km)</span><input type="number" data-place-field="protection_blend_km" value="${escapeHtml(setting('protection_blend_km'))}" min="0" max="500" step="0.001"></label>
          </div>
          <p class="side-note" data-i18n="Relief applies to mountains, hills, caves and lake basins. Edge hardness shapes hills, lakes, channels and lowlands: 0 is soft, 100 is firm. Bearing directs circular channels clockwise from north; rectangles follow their long side. A soft edge applies only to kept ground; 0 keeps a hard edge.">Relief applies to mountains, hills, caves and lake basins. Edge hardness shapes hills, lakes, channels and lowlands: 0 is soft, 100 is firm. Bearing directs circular channels clockwise from north; rectangles follow their long side. A soft edge applies only to kept ground; 0 keeps a hard edge.</p>
          <button type="button" class="btn btn-ghost btn-sm" data-place-reset="${escapeHtml(region.id)}" data-i18n="Follow description again">Follow description again</button>
        </details>`;
      }

      function placeMapNote() {
        return placePicking
          ? t('Click the map to move the selected area, or type it under Exact position.')
          : t('Numbered outlines show approximate area positions; dashed areas are waiting for Apply.');
      }

      function beginPlaceMapPointer(event) {
        if (!placePicking || event.button !== 0 || event.isPrimary === false
            || !event.target?.closest?.('[data-place-map]')) return;
        if (placePointerRelease !== null) cancel(placePointerRelease);
        placePointerRelease = null;
        placeMapPointer = event.pointerId;
      }

      function endPlaceMapPointer(event) {
        if (event.pointerId !== placeMapPointer) return;
        const release = () => {
          placePointerRelease = null;
          placeMapPointer = null;
          if (placesRenderPending && !doc.activeElement?.closest?.('#brief-placed-features')) {
            renderPlaces();
          }
        };
        if (event.type === 'pointercancel') release();
        // A release can be followed by the map's click in the same input
        // task. Let it land before flushing a deferred reading.
        else placePointerRelease = schedule(release, 0);
      }

      function selectPlaceOnMap(id) {
        placePicking = id;
        const host = doc.getElementById?.('brief-placed-features');
        for (const button of host?.querySelectorAll?.('[data-place-pick]') || []) {
          button.setAttribute('aria-pressed', String(button.dataset.placePick === id));
        }
        const note = host?.querySelector?.('[data-place-map-note]');
        if (note) note.textContent = placeMapNote();
      }

      function renderPlaces({background = false} = {}) {
        const host = doc.getElementById?.('brief-placed-features');
        if (!host) return;
        // A pending update must not replace a focused field or the map
        // between a pointer press and the click it produces.
        if (background && (placeMapPointer !== null
            || doc.activeElement?.closest?.('#brief-placed-features'))) {
          placesRenderPending=true;return;
        }
        placesRenderPending=false;
        // Each area's folds stay as the author left them across a render.
        const openFolds = fold => new Set(Array.from(host.querySelectorAll?.(`.${fold}[open]`) || [])
          .map(node => node.closest('[data-place-id]')?.dataset.placeId));
        const tuningOpen = openFolds('thesis-place-tuning');
        const positionOpen = openFolds('thesis-place-position');
        const effectsOpen = openFolds('thesis-place-effects');
        const sizingOpen = openFolds('thesis-place-sizing');
        const exactOpen = openFolds('thesis-place-exact');
        const rows = placeRows();
        const leftovers = lastReading?.places?.leftovers || [];
        const expanded = rows.length || leftovers.length || host.querySelector?.('.thesis-places')?.open;
        const disc = openDisc(), sheet = disc ? null : flatSheet();
        const northLabel = disc ? t('Hub') : sheet ? t('North') : '90°N';
        const southLabel = disc ? t('Rim') : sheet ? `${t('South')} · ${t('West')}` : '90°S · 180°W';
        const eastLabel = disc ? t('Rim') : sheet ? t('East') : '180°E';
        host.hidden = false;
        const markers = rows.map(({region, applied}, index) => {
          const x = (Number(region.lon) + 180) / 360 * 720;
          const y = (90 - Number(region.lat)) / 180 * 360;
          const planetRadius = Number(state.settingsValues?.radius_km) || 6100;
          const radius = Math.max(4, Math.min(90, Number(region.radius_km || 500) / planetRadius * 720 / (Math.PI * 2)));
          // Repeat at the date line so a wrapped area appears on both edges.
          const outline = [-720,0,720].map(offset => region.shape==='rect'
            ? `<rect x="${x+offset-Number(region.lon_span_deg)}" y="${y-Number(region.lat_span_deg)}" width="${Number(region.lon_span_deg)*2}" height="${Number(region.lat_span_deg)*2}"/>`
            : `<circle cx="${x+offset}" cy="${y}" r="${radius}"/>`).join('');
          return `<g opacity="${region.enabled===false?'.35':'1'}" fill="${applied ? '#67915e40' : '#d9a44830'}" stroke="${applied ? '#476f42' : '#a37b2b'}" ${applied ? '' : 'stroke-dasharray="4 3"'}>${outline}<text x="${x + 5}" y="${y - 5}" font-size="18" stroke="none" fill="currentColor">${index + 1}</text></g>`;
        }).join('');
        host.innerHTML = `<details class="thesis-places" ${expanded?'open':''}><summary><strong data-i18n="Place your key features">Place your key features</strong></summary>
          <p class="side-note" data-i18n="Directions are approximate positions on the whole world map, not a named continent. Review each area, move it, then Apply. Areas affect land; an area over ocean may do nothing. The system fills the surrounding terrain. Forests still need a suitable climate.">Directions are approximate positions on the whole world map, not a named continent.
            Review each area, move it, then Apply. Areas affect land; an area over ocean may do nothing.
            The system fills the surrounding terrain. Forests still need a suitable climate.</p>
          <div class="thesis-place-actions"><button type="button" class="btn btn-ghost btn-sm" data-place-add="circle" ${rows.filter(row=>row.applied).length>=MAX_PLACES?'disabled':''} data-i18n="Add circular area">Add circular area</button><button type="button" class="btn btn-ghost btn-sm" data-place-add="rect" ${rows.filter(row=>row.applied).length>=MAX_PLACES?'disabled':''} data-i18n="Add rectangular area">Add rectangular area</button></div>
          <p class="side-note" data-i18n="Name an area or locate a realm homeland, then describe “forests 500 km north of Ember” or “hills between Ember and Frost”. Review and Apply the proposed coordinates. Moving an anchor later leaves applied areas where you placed them.">Name an area or locate a realm homeland, then describe “forests 500 km north of Ember” or “hills between Ember and Frost”. Review and Apply the proposed coordinates. Moving an anchor later leaves applied areas where you placed them.</p>
          ${rows.length ? `<svg class="thesis-place-map" data-place-map viewBox="0 0 720 360" role="img" aria-label="Proposed and applied feature positions on the world coordinate map" data-i18n-attrs="aria-label">
            <path d="M0 180H720 M360 0V360 M180 0V360 M540 0V360 M0 90H720 M0 270H720" fill="none" stroke="currentColor" opacity=".15"/>
            <text x="6" y="20" font-size="16" fill="currentColor">${escapeHtml(northLabel)}</text><text x="6" y="350" font-size="16" fill="currentColor">${escapeHtml(southLabel)}</text><text x="628" y="350" font-size="16" fill="currentColor">${escapeHtml(eastLabel)}</text>${markers}</svg>
            <p class="side-note" role="status" data-place-map-note>${escapeHtml(placeMapNote())}</p>` : ''}
          ${rows.map(({region, applied, evidence, reading}, index) => `<div class="thesis-place-row" data-place-id="${escapeHtml(region.id)}">
            <strong>${index + 1}. ${escapeHtml(region.name || region.text || t('Drawn area'))}</strong>
            <p class="side-note">${escapeHtml(applied ? t('Applied to generation. You can edit or remove this area.')
              : `${t('From “{evidence}”.', { evidence })} ${reading || ''}`.trim())}</p>
            ${placeFields(region, applied, { tuning: tuningOpen.has(region.id), effects: effectsOpen.has(region.id),
              exact: exactOpen.has(region.id) })}
            ${positioning.markup(region,positionOpen.has(region.id))}
            ${sizing.markup(region,sizingOpen.has(region.id))}
            <div class="thesis-place-actions">${applied ? `
              <button type="button" class="btn btn-ghost btn-sm" data-place-earlier="${escapeHtml(region.id)}" ${index===0?'disabled':''} data-i18n="Move area earlier">Move area earlier</button>
              <button type="button" class="btn btn-ghost btn-sm" data-place-later="${escapeHtml(region.id)}" ${index===(state.activeBrief?.region_briefs || []).length-1?'disabled':''} data-i18n="Move area later">Move area later</button>
              <button type="button" class="btn btn-ghost btn-sm" data-place-duplicate="${escapeHtml(region.id)}" ${rows.filter(row=>row.applied).length>=MAX_PLACES?'disabled':''} data-i18n="Duplicate area">Duplicate area</button>
              <button type="button" class="btn btn-ghost btn-sm" data-place-remove="${escapeHtml(region.id)}"
                aria-label="${escapeHtml(t('Remove {name}', { name: region.name || region.text || t('Drawn area') }))}" data-i18n="Remove">Remove</button>`
              : `<button type="button" class="btn btn-sm" data-place-apply="${escapeHtml(region.id)}" ${(state.activeBrief?.region_briefs || []).length >= MAX_PLACES ? 'disabled' : ''} data-i18n="Apply area">Apply area</button>`}</div></div>`).join('')}
          ${leftovers.length ? `<details><summary data-i18n="Details left for you to place">Details left for you to place</summary><ul>${leftovers.map(row => `<li>${escapeHtml(row.text)} — ${escapeHtml(row.reason)}</li>`).join('')}</ul></details>` : ''}
          <p class="side-note" data-i18n="Ground changes run in area order. Later areas take priority where woodland or wetland requests overlap. Kept ground protects terrain from later changes.">Ground changes run in area order. Later areas take priority where woodland or wetland requests overlap. Kept ground protects terrain from later changes.</p>
          <p class="side-note">${escapeHtml(t('Up to {count} areas. Saved recipes keep names, positions, shapes, descriptions, ground controls, order and enabled states. Polygons retain their saved outline; this overview shows their centres.', { count: MAX_PLACES }))}</p></details>`;
        positioning.sync(host);
        sizing.sync(host);
        areaEffects.sync(host);
      }

      function removePlaces(ids) {
        if (!state.activeBrief) return 0;
        const gone = new Set(ids || []);
        const before = (state.activeBrief.region_briefs || []).length;
        state.activeBrief.region_briefs = (state.activeBrief.region_briefs || [])
          .filter(row => !gone.has(row.id));
        placePicking = null;collect();renderPlaces();updateOverrideCount();loadCreationChecklist();scheduleReading();
        return before - state.activeBrief.region_briefs.length;
      }

      function storePlace(region, applied) {
        if (applied) {
          state.activeBrief.region_briefs = (state.activeBrief.region_briefs || [])
            .map(row => row.id === region.id ? region : row);
          collect();updateOverrideCount();loadCreationChecklist();
        } else placeDrafts.set(region.id, region);
        positioning.sync(doc.getElementById?.('brief-placed-features'));
        sizing.sync(doc.getElementById?.('brief-placed-features'));
      }

      function onPlaceChange(event) {
        if (sizing.change(event)) return;
        if (areaEffects.change(event)) return;
        if (positioning.change(event)) return;
        const field = event.target?.dataset?.placeField;
        const id = event.target?.closest?.('[data-place-id]')?.dataset?.placeId;
        const row = placeRows().find(item => item.region.id === id);
        const groundBounds = {terrain_strength:[0,100],terrain_amount_m:[1,5000],terrain_hardness:[0,100],terrain_bearing_deg:[0,360],protection_blend_km:[0,500]};
        if (!row || !['lat', 'lon', 'radius_km', 'text', 'name', 'enabled', 'lat_span_deg', 'lon_span_deg',...Object.keys(groundBounds)].includes(field)) return;
        const region = copy(row.region);
        if (groundBounds[field] && event.target.value.trim() === '') {
          delete region[field];storePlace(region,row.applied);scheduleReading();return;
        }
        if (field === 'text' || field === 'name') region[field] = String(event.target.value).slice(0,field==='name'?160:4000);
        else if (field === 'enabled') region.enabled = Boolean(event.target.checked);
        else {
          const value = Number(event.target.value);
          const disc = openDisc(), sheet = disc ? null : flatSheet();
          if ((field === 'lat' || field === 'lon') && (disc || sheet)) {
            const host = event.target.closest?.('[data-place-id]');
            const first = Number(host?.querySelector?.('[data-place-field="lat"]')?.value);
            const second = Number(host?.querySelector?.('[data-place-field="lon"]')?.value);
            if (!Number.isFinite(first) || !Number.isFinite(second)) { renderPlaces(); return; }
            const point = disc ? discLatLon(first, second) : sheetLatLon(first, second);
            if (!point) { renderPlaces(); return; }
            region.lat = point.lat; region.lon = point.lon;
          } else if (sheet && (field === 'lat_span_deg' || field === 'lon_span_deg')) {
            if (event.target.value.trim() === '' || !Number.isFinite(value)) { renderPlaces(); return; }
            region[field] = field === 'lat_span_deg'
              ? Math.max(0.1, Math.min(90, value / sheet.height_km * 90))
              : Math.max(0.1, Math.min(180, value / sheet.width_km * 180));
          } else {
            const bounds = {lat:[-90,90],lon:[-180,180],radius_km:[10,2500],lat_span_deg:[.1,90],lon_span_deg:[.1,180],...groundBounds}[field];
            if (event.target.value.trim() === '' || !Number.isFinite(value)) { renderPlaces();return; }
            region[field] = Math.max(bounds[0], Math.min(bounds[1],value)) / (['terrain_strength','terrain_hardness'].includes(field)?100:1);
          }
        }
        storePlace(region, row.applied);
        if (!['text','name','enabled'].includes(field) && !(openDisc() || flatSheet()) ) event.target.value = String(region[field] * (['terrain_strength','terrain_hardness'].includes(field) ? 100 : 1));
        scheduleReading();
      }

      function onPlaceClick(event) {
        if (sizing.click(event)) return;
        if (areaEffects.click(event)) return;
        if (positioning.click(event)) return;
        const reset = event.target?.closest?.('[data-place-reset]');
        if (reset) {
          const row=placeRows().find(item=>item.region.id===reset.dataset.placeReset);
          if (!row) return;
          const region=copy(row.region);
          ['terrain_strength','terrain_amount_m','terrain_hardness','terrain_bearing_deg','protection_blend_km'].forEach(field=>delete region[field]);
          storePlace(region,row.applied);renderPlaces();scheduleReading();return;
        }
        const earlier=event.target?.closest?.('[data-place-earlier]');
        const later=event.target?.closest?.('[data-place-later]');
        if (earlier || later) {
          const regions=state.activeBrief?.region_briefs || [];
          const index=regions.findIndex(row=>row.id===(earlier?.dataset.placeEarlier || later?.dataset.placeLater));
          const next=index+(earlier?-1:1);
          if (index<0 || next<0 || next>=regions.length) return;
          [regions[index],regions[next]]=[regions[next],regions[index]];
          collect();renderPlaces();updateOverrideCount();loadCreationChecklist();scheduleReading();
          Array.from(doc.querySelectorAll?.('[data-place-id]') || []).find(node=>node.dataset.placeId===regions[next].id)
            ?.querySelector('[data-place-earlier]:not(:disabled), [data-place-later]:not(:disabled)')?.focus();return;
        }
        const add = event.target?.closest?.('[data-place-add]');
        const duplicate = event.target?.closest?.('[data-place-duplicate]');
        if (add || duplicate) {
          const brief = state.activeBrief || (state.activeBrief={});
          if ((brief.region_briefs || []).length>=MAX_PLACES) return;
          const source = duplicate?placeRows().find(row=>row.region.id===duplicate.dataset.placeDuplicate)?.region:null;
          if (duplicate && !source) return;
          const id = `edit_create_${globalThis.crypto?.randomUUID?.() || Date.now().toString(36)+'_'+(brief.region_briefs || []).length}`;
          const shape = add?.dataset.placeAdd || source.shape;
          const region = source?{...copy(source),id,name:`${source.name || 'Area'} copy`}
            :{schema_version:1,id,enabled:true,shape,name:'New area',text:'hills',lat:0,lon:0,
              ...(shape==='circle'?{radius_km:500}:{lat_span_deg:10,lon_span_deg:20})};
          brief.region_briefs = [...(brief.region_briefs || []),region];
          collect();renderPlaces();updateOverrideCount();loadCreationChecklist();scheduleReading();return;
        }
        const apply = event.target?.closest?.('[data-place-apply]');
        if (apply) {
          const row = placeRows().find(item => item.region.id === apply.dataset.placeApply);
          const brief = state.activeBrief || (state.activeBrief = {});
          if (!row || row.applied || (brief.region_briefs || []).length >= MAX_PLACES) return;
          brief.region_briefs = [...(brief.region_briefs || []), copy(row.region)];
          placePicking = null;collect();renderPlaces();updateOverrideCount();loadCreationChecklist();scheduleReading();return;
        }
        const remove = event.target?.closest?.('[data-place-remove]');
        if (remove && state.activeBrief) {
          removePlaces([remove.dataset.placeRemove]);
          return;
        }
        const pick = event.target?.closest?.('[data-place-pick]');
        if (pick) { selectPlaceOnMap(pick.dataset.placePick);return; }
        const map = event.target?.closest?.('[data-place-map]');
        const row = placeRows().find(item => item.region.id === placePicking);
        if (!map || !row) return;
        const rect = map.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const region = {...copy(row.region),
          lat: Math.round(Math.max(-90,Math.min(90,90-(event.clientY-rect.top)/rect.height*180))*10)/10,
          lon: Math.round(Math.max(-180,Math.min(180,(event.clientX-rect.left)/rect.width*360-180))*10)/10};
        storePlace(region,row.applied);placePicking = null;renderPlaces();scheduleReading();
      }

      function addZone(zone) {
        if (!zone?.climate) return false;
        const brief = state.activeBrief || (state.activeBrief = {});
        const zones = (brief.climate_zones || []).filter(item =>
          !(item.climate === zone.climate && item.where === zone.where));
        zones.push({ climate: zone.climate, where: zone.where || 'centre',
          size: zone.size || 'medium' });
        brief.climate_zones = zones.slice(-8);
        renderZones();
        renderPlaces();
        return true;
      }

      function onZonesClick(event) {
        const button = event.target?.closest?.('[data-remove-zone]');
        if (!button || !state.activeBrief) return;
        const index = Number(button.dataset.removeZone);
        state.activeBrief.climate_zones = (state.activeBrief.climate_zones || [])
          .filter((_zone, position) => position !== index);
        renderZones();
        collect();
        scheduleReading();
      }

      /* A brief from outside the sheet — a recipe, a saved world — replaces
         it whole, so what counts as the author's own is read from it. */
      function fill(brief) {
        if (!brief) return;
        placeDrafts.clear();placePicking = null;placesThesis = null;
        if (lastReading) lastReading = {...lastReading,places:null};
        fillForm(brief);
        setTouched(touchedFrom(brief));
        clearSwitchNote();
      }

      function fillForm(brief) {
        if (!brief) return;
        // Dynamic language options must exist before restoring selections.
        context.prepareOptions?.(brief);
        /* A saved brief can hold a choice a menu no longer offers (the
           graded controls' middles were renamed "auto" in brief schema 3,
           so a Delta V6 autosave says "prominent" and "temperate"). It reads
           as the menu's default rather than as a blank control, and the
           brief takes that default too, so the reading has nothing stale to
           warn about and the autosave heals. */
        const healed = [];
        const set = (id, value, fallback) => {
          const node = doc.getElementById?.(id);
          if (!node || value == null) return;
          const options = node.options ? Array.from(node.options) : [];
          const stale = fallback !== undefined && options.length
            && !options.some(option => option.value === String(value));
          node.value = stale ? fallback : value;
          if (stale && id !== 'brief-land') healed.push([id, fallback]);
        };
        const setMany = (id, values) => {
          const selected = new Set(values || []);
          (doc.querySelectorAll?.(`#${id} option`) || []).forEach(option => {
            option.selected = selected.size
              ? selected.has(option.value)
              : option.value === '';
          });
        };
        set('brief-thesis', brief.thesis || '');
        set('brief-story-frame', brief.story_frame || 'epic');
        // The graded controls' default is their middle: "auto", as the land
        // shape and planet make it (world/brief.py GRADED_STEPS).
        set('brief-geology-age', brief.geology?.age || 'auto', 'auto');
        set('brief-coasts', brief.geology?.coasts || 'auto', 'auto');
        set('brief-land', landBand(brief.topology?.land_fraction), LAND_AUTO);
        set('brief-mountains', brief.geology?.mountains || 'auto', 'auto');
        set('brief-temperature', brief.climate?.temperature || 'auto', 'auto');
        set('brief-wetness', brief.climate?.wetness || 'auto', 'auto');
        set('brief-seasons', brief.climate?.seasonality || 'auto', 'auto');
        set('brief-rivers', brief.hydrology?.great_rivers || 'auto', 'auto');
        set('brief-forests', brief.climate?.forests || 'natural', 'natural');
        /* One select answers two questions (Realms & settlements): how many
           towns, and whose realms. "Only the realms I draw" is written
           after a colon so the density keeps its own value in the brief. */
        const density = brief.civilisation?.density || 'balanced';
        set('brief-density', brief.civilisation?.realms === 'authored' && density !== 'none'
          ? (density === 'authored' ? 'authored:authored' : 'balanced:authored')
          : density);
        set('brief-lore', brief.civilisation?.lore || 'suggestions');
        set('brief-maritime', brief.civilisation?.maritime || 'mixed');
        set('brief-contact', brief.civilisation?.overseas_contact || 'connected');
        set('brief-ocean-divide', brief.topology?.ocean_divide || 'none');
        const domestication = doc.getElementById?.(
          'brief-domestication-hearths');
        if (domestication) {
          // Only an explicit yes ticks it. The brief keeps this choice so it
          // survives a reload; the build receives it as a setting.
          domestication.checked =
            brief.civilisation?.use_domestication_hearths === true;
          reconcileDomestication();
        }
        set('brief-magic', brief.magic?.prevalence || 'rare');
        set('brief-magic-source', brief.magic?.source || 'geological');
        set('brief-magic-cost', brief.magic?.cost || 'high');
        set('brief-name-length', String(brief.naming?.max_syllables || 4));
        set('brief-apostrophes', brief.naming?.apostrophes || 'rare');
        const familyCount = brief.naming?.family_count || [2, 6];
        set('brief-family-relation', brief.naming?.family_relation
          || 'related_cluster');
        set('brief-family-min', String(familyCount[0] || 2));
        set('brief-family-max', String(familyCount[1] || 6));
        setMany('brief-family-allowed', brief.naming?.allowed_families || []);
        setMany('brief-family-forbidden', brief.naming?.forbidden_families || []);
        syncFamilyRange();
        renderZones();
        renderPlaces();
        renderGroupSummaries();
        set('brief-must-have', (brief.must_have || []).map(ruleText).join(', '));
        set('brief-prefer', (brief.prefer || []).map(ruleText).join(', '));
        set('brief-avoid', (brief.avoid || []).map(ruleText).join(', '));
        renderShapeChecks();
        limits.render();
        healed.forEach(([id, value]) => (CONTROL_FIELDS[id] || [])
          .forEach(path => setPath(brief, path, value)));
        renderLandCoverage();
        if (healed.length && brief === state.activeBrief) save();
        context.onFilled?.(brief);
        // Restoring or applying a brief changes Create's next step just as
        // typing one does; keep the contract and primary action in sync.
        renderContract();
        // ... and where the Advanced settings start.
        context.onBriefChanged?.(state.activeBrief);
        if (initialized) scheduleReading();
      }

      function applyStarter(archetype, overwriteCreativeFields = true) {
        const starter = starterFor(archetype);
        if (!starter) {
          state.activeBrief = state.activeBrief || { topology: { archetype } };
          state.activeBrief.topology = Object.assign(
            {}, state.activeBrief.topology, { archetype });
          return state.activeBrief;
        }
        if (overwriteCreativeFields || !state.activeBrief) {
          // A fresh sheet: nothing on it is the author's yet.
          state.activeBrief = copy(starter.brief);
          fillForm(state.activeBrief);
          setTouched(new Set());
          clearSwitchNote();
          save();
          return state.activeBrief;
        }
        const previous = state.activeBrief;
        const next = copy(starter.brief);
        // What the author wrote stays whatever the shape: the description,
        // the rules, the placed climates, the marked mountains and the tongues.
        next.thesis = previous.thesis || '';
        ['must_have', 'prefer', 'avoid', 'climate_zones', 'region_briefs', 'dismissed'].forEach(key => {
          next[key] = copy(previous[key] || []);
        });
        next.mountain_guide = copy(previous.mountain_guide || {});
        setPath(next, 'naming.tongues', previous.naming?.tongues || []);
        // So does every choice the author made. Everything else takes the
        // new geography's own starter value, so the Drowned interior brings
        // its low, subtle mountains to a sheet that has been open since
        // Balanced. (Starters ask only for what their preset does not
        // already carry: world/brief.py starter_brief.)
        touched.forEach(id => (CONTROL_FIELDS[id] || []).forEach(path => {
          const value = getPath(previous, path);
          if (value !== undefined) setPath(next, path, value);
        }));
        const before = Object.fromEntries(Object.keys(CONTROL_FIELDS)
          .map(id => [id, controlState(id)]));
        state.activeBrief = next;
        fillForm(next);
        const changed = Object.keys(CONTROL_FIELDS).filter(id =>
          doc.getElementById?.(id) && controlState(id).value !== before[id].value);
        const kept = [...touched].filter(id => doc.getElementById?.(id)
          && (CONTROL_FIELDS[id] || []).some(path =>
            comparable(path, getPath(next, path))
              !== comparable(path, getPath(starter.brief, path))));
        const name = starter.name || archetype;
        // One plain sentence: "Choosing Fjordland also changed Coasts (now
        // Fjorded)", not the engine's "Fjordland set Coasts to Fjorded".
        const says = id => t('{control} (now {value})', { control: controlLabel(id), value: controlState(id).text });
        const parts = [changed.length
          ? t('Choosing {name} also changed {changes}.', { name, changes: listing(changed.map(says)) })
          : t('Choosing {name} changed nothing else on the sheet.', { name })];
        if (kept.length) {
          const choices = listing(kept.map(id => `${controlLabel(id)} (${controlState(id).text})`));
          parts.push(kept.length === 1
            ? t('Your own {choices} stays as you set it.', { choices })
            : t('Your own {choices} stay as you set them.', { choices }));
        }
        lastSwitch = {
          geography: archetype,
          changed: changed.map(id => ({ control: id, label: controlLabel(id),
            from: before[id].text, to: controlState(id).text })),
          kept: kept.map(id => ({ control: id, label: controlLabel(id),
            value: controlState(id).text })),
          text: parts.join(' '),
        };
        renderSwitchNote();
        save();
        return state.activeBrief;
      }

      function collect(changedControl) {
        syncFamilyRange();
        const val = id => doc.getElementById?.(id)?.value || '';
        const selected = id => Array.from(
          doc.getElementById?.(id)?.selectedOptions || [],
          option => option.value).filter(Boolean);
        const base = state.activeBrief || {};
        /* A box holds words. A measured rule from a recipe or the API (a
           metric and its bounds) is shown by its label and kept whole while
           that label stays in the box; everything else is the words. */
        const rules = (id, previous) => collectRules(val(id),previous || []);
        /* Exactly the fields world/brief.py's schema declares: the controls
           on this page, and the two that other parts of Create keep in the
           brief (the tongues and the placed climates). Anything else an
           older brief carried is not part of one any more. */
        const land = LAND_BANDS[val('brief-land')];
        const previousLand = base.topology?.land_fraction;
        const keptLand = changedControl !== 'brief-land' && validLandRange(previousLand)
          && landBand(previousLand) === val('brief-land');
        state.activeBrief = {
          schema_version: 3,
          thesis: val('brief-thesis'),
          story_frame: val('brief-story-frame') || 'epic',
          topology: {
            archetype: state.activePreset,
            // A band is a target; its default asks for no share at all.
            land_fraction: land ? (keptLand ? [...previousLand] : [...land]) : null,
            ocean_divide: val('brief-ocean-divide') || 'none',
          },
          geology: {
            age: val('brief-geology-age'),
            coasts: val('brief-coasts'),
            mountains: val('brief-mountains'),
          },
          climate: {
            temperature: val('brief-temperature'),
            wetness: val('brief-wetness'),
            seasonality: val('brief-seasons'),
            forests: val('brief-forests') || 'natural',
          },
          hydrology: {
            great_rivers: val('brief-rivers'),
          },
          civilisation: {
            density: val('brief-density').split(':')[0],
            realms: val('brief-density').split(':')[1] === 'authored' ? 'authored' : 'generated',
            lore: val('brief-lore') || 'suggestions',
            maritime: val('brief-maritime'),
            overseas_contact: val('brief-contact'),
            use_domestication_hearths:
              !!doc.getElementById?.('brief-domestication-hearths')?.checked,
          },
          magic: {
            prevalence: val('brief-magic'),
            source: val('brief-magic-source'),
            cost: val('brief-magic-cost'),
          },
          naming: {
            max_syllables: parseInt(val('brief-name-length') || '4', 10),
            apostrophes: val('brief-apostrophes'),
            family_relation: val('brief-family-relation') || 'related_cluster',
            tongues: base.naming?.tongues || [],
            family_count: val('brief-family-relation') === 'one_family'
              ? [1, 1]
              : [parseInt(val('brief-family-min') || '2', 10),
                 parseInt(val('brief-family-max') || '6', 10)],
            allowed_families: selected('brief-family-allowed'),
            forbidden_families: selected('brief-family-forbidden'),
          },
          must_have: rules('brief-must-have', base.must_have),
          prefer: rules('brief-prefer', base.prefer),
          avoid: rules('brief-avoid', base.avoid),
          climate_zones: base.climate_zones || [],
          region_briefs: base.region_briefs || [],
          /* Mountains marked on the sheet (create-mountain-sketch.js): one
             guide record, {} while nothing is marked. */
          mountain_guide: base.mountain_guide || {},
          /* A dismissal lasts while its clause is still written: change the
             clause and the suggestion is offered again. */
          dismissed: keptDismissals(base.dismissed, val('brief-thesis'),
            [val('brief-must-have'), val('brief-prefer'), val('brief-avoid')]),
        };
        renderShapeChecks();
        save();
        renderLandCoverage();
        renderGroupSummaries();
        renderContract();
        limits.render();
        context.onBriefChanged?.(state.activeBrief);
        return state.activeBrief;
      }

      function keptDismissals(rows, thesis, rules) {
        const written = squash([thesis, ...rules].join(' '));
        return (Array.isArray(rows) ? rows : []).filter(row => row && typeof row.field === 'string'
          && typeof row.clause === 'string' && written.includes(row.clause)).slice(0, 64);
      }

      /* ---- the Land step's shape checks ------------------------------- */

      function preferRules() {
        return String(doc.getElementById?.('brief-prefer')?.value || '')
          .split(',').map(rule => rule.trim()).filter(Boolean);
      }

      function resetLand(shape) {
        const starter = starterFor(state.activePreset);
        if (shape) {
          const choices = new Set(Object.values(SHAPE_CHECKS).flat());
          doc.getElementById('brief-prefer').value = preferRules()
            .filter(rule => !choices.has(squash(rule).toLowerCase())).join(', ');
          collect('brief-prefer');
        } else if (starter?.brief) {
          for (const field of doc.querySelectorAll('#brief-group-land select')) {
            for (const path of CONTROL_FIELDS[field.id] || []) {
              setPath(state.activeBrief, path, getPath(starter.brief, path));
            }
            touched.delete(field.id);
          }
          saveTouched();
          fillForm(state.activeBrief);
          collect();
        }
        updateOverrideCount();
        loadCreationChecklist();
        scheduleReading();
      }

      function renderShapeChecks() {
        const kept = doc.getElementById?.('land-required');
        if (kept) {
          const must = doc.getElementById('brief-must-have')?.value.trim();
          const avoid = doc.getElementById('brief-avoid')?.value.trim();
          kept.hidden = !(must || avoid);
          kept.textContent = [must && t('Must have') + ' · ' + must,
            avoid && t('Avoid') + ' · ' + avoid].filter(Boolean).join(' / ');
        }
        const held = new Set(preferRules().map(rule => squash(rule).toLowerCase()));
        let chosen = 0;
        for (const [id, phrases] of Object.entries(SHAPE_CHECKS)) {
          const control = doc.getElementById?.(id);
          if (!control) continue;
          const value = phrases.find(phrase => held.has(phrase)) || '';
          if (control.value !== value) control.value = value;
          if (value) chosen += 1;
        }
        const note = doc.querySelector?.('[data-brief-summary="shape-checks"]');
        if (note) note.textContent = chosen === 1 ? t('1 check in Prefer')
          : chosen ? t('{count} checks in Prefer', { count: chosen }) : t('None asked for');
      }

      function onShapeCheck(event) {
        const phrases = SHAPE_CHECKS[event?.target?.id];
        const control = doc.getElementById?.('brief-prefer');
        if (!phrases || !control) return;
        const value = event.target.value;
        const rules = preferRules().filter(rule => !phrases.includes(squash(rule).toLowerCase()));
        control.value = [...rules, ...(value ? [value] : [])].join(', ');
        collect('brief-prefer');
        updateOverrideCount();
        loadCreationChecklist();
        scheduleReading();
      }

      /* ---- suggestions the author dismissed ----------------------------- */

      function setDismissed(cue, dismissed) {
        if (!cue?.field || typeof cue.clause !== 'string' || !state.activeBrief) return false;
        // A settled clash is kept by its own phrase too, so the phrase that
        // won the same control in the same clause is left as it was.
        const phrase = cue.kind === 'echo' ? String(cue.evidence || '') : '';
        const rows = (state.activeBrief.dismissed || []).filter(row =>
          !(row.field === cue.field && row.clause === cue.clause && (row.phrase || '') === phrase));
        if (dismissed) rows.push({ field: cue.field, clause: cue.clause, ...(phrase ? { phrase } : {}) });
        state.activeBrief.dismissed = rows;
        selectedCues.delete(cueKey(cue));
        collect();
        // Painted at once from the reading in hand, then read again.
        if (lastReading) {
          lastReading = { ...lastReading, cues: lastReading.cues.map(row => row === cue
            ? { ...row, dismissed } : row),
          echoes: (lastReading.echoes || []).map(row => row === cue ? { ...row, dismissed } : row) };
          state.briefReading = lastReading;
          renderReading(doc.getElementById?.('brief-thesis-reading'), lastReading);
        }
        scheduleReading();
        return true;
      }

      function abortStarterLoad() {
        starterRequest?.abort();
      }

      async function load() {
        if (!initialized) return null;
        abortStarterLoad();
        const pending = new AbortController();
        starterRequest = pending;
        const ownsLoad = () => starterRequest === pending && !pending.signal.aborted;
        try {
          const response = await request('/api/briefs', { signal: pending.signal });
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.error || t('could not load World Brief starters'));
          }
          if (!ownsLoad()) return null;
          state.briefStarters = data.briefs || [];
          state.briefAreaEffects = data.area_effects || [];
          state.briefGenres = data.genres || [];
          globalThis.AtlasBriefGenres?.render();
          await context.prepareRestore?.();
          if (!ownsLoad()) return null;
          let saved = null;
          try {
            saved = storage.getItem(WORLD_BRIEF_STORE);
          } catch (error) {
            state.briefSaveFailed = true;
          }
          if (saved) {
            try {
              state.activeBrief = JSON.parse(saved);
            } catch (error) { /* malformed old autosave falls back to starter */ }
          }
          /* The land shape goes back with the brief it was saved in. The
             sheet reads its shape from state.activePreset, which a reload
             starts at Balanced, so a restored archipelago brief was written
             back as Balanced the next time the sheet was read, and Build
             made a world unlike the candidate on screen. */
          const savedShape = state.activeBrief?.topology?.archetype;
          if (savedShape && savedShape !== state.activePreset
            && (state.presets || []).some(preset => preset.id === savedShape)) {
            context.restoreGeography?.(savedShape);
          }
          const remembered = saved ? rememberedTouched() : null;
          if (!state.activeBrief) applyStarter(state.activePreset, true);
          else if (remembered) {
            // The autosave and what the author had set travel together.
            fillForm(state.activeBrief);
            setTouched(remembered);
          } else fill(state.activeBrief);
          context.onRestored?.(state.activeBrief);
          scheduleReading();
          return state.activeBrief;
        } catch (error) {
          if (ownsLoad()) logError('Could not load world brief starters:', error);
          return null;
        } finally {
          if (starterRequest === pending) starterRequest = null;
        }
      }

      /* ---- the thesis reading ------------------------------------------- */

      function scheduleReading() {
        if (!initialized) return;
        if (readingTimer) cancel(readingTimer);
        // Invalidate in-flight replies as soon as the brief changes, including
        // the debounce interval. A previous reading is not current evidence.
        readingVersion += 1;
        readingTimer = schedule(() => {
          readingTimer = null;
          readThesis();
        }, READING_DELAY_MS);
      }

      /* One cue, as the author reads it. A cue that moves several Advanced
         fields says which, because "Apply" on an invisible sheet is a
         promise the author cannot check. */
      /* The reading's own words say what Apply writes, in a plain label
         and the author's value; the settings' internal names stay out. */
      const controlLinks = cues => globalThis.AtlasCreateBriefControls?.links(cues, doc, state) || '';

      function renderCue(cue) {
        const label = t(/^(must_have|prefer)\./.test(String(cue.field))
          ? (cue.replace_rules?.length ? 'Replace check' : 'Add check') : 'Apply');
        // An Advanced cue carries several fields, so the button addresses
        // the cue by the control it names rather than by a single value.
        const value = typeof cue.value === 'string'
          ? ` data-thesis-value="${escapeHtml(cue.value)}"` : '';
        // A phrase from the vocabulary opens what it does on its own.
        const index = (lastReading?.cues || []).indexOf(cue);
        const field = String(cue.field || '');
        // Counts and zones of continents are grammar, not a vocabulary row,
        // so there is no phrase-on-its-own build to open for them.
        const quote = index >= 0 && !field.startsWith('must_have.')
          && !field.startsWith('prefer.')
          && !field.startsWith('climate_zones.')
          && !field.startsWith('settings.continent_')
          && cue.kind !== 'output'
          && cue.keyword_preview !== false
          ? `<button type="button" class="thesis-keyword-quote" data-keyword-cue="${index}"
               title="Preview this phrase alone" data-i18n-attrs="title">“${escapeHtml(cue.evidence)}”</button>`
          : `“${escapeHtml(cue.evidence)}”`;
        // A suggestion the rules make names the rules, not a phrase: rule
        // words never set a control until the author applies them.
        const reading = sayField(cue, 'label');
        const said = cue.source === 'rules'
          ? escapeHtml(t('{reading} (from {rules})', { reading,
            rules: (cue.rules ? cue.rules.map((_rule, at) => sayItem(cue, 'rules', at)) : [cue.evidence])
              .map(rule => `“${rule}”`).join(', ') }))
          : t('{phrase} reads as {reading}', { phrase: quote, reading: escapeHtml(reading) });
        // A suggestion that would replace the author's own value says so,
        // and is left out of Apply all; it can still be applied on its own.
        const override = !cue.agrees && cue.overrides?.current
          ? `<small class="thesis-cue-override">${escapeHtml(t(OVERRIDE_NOTES[cue.overrides.by]
            || OVERRIDE_NOTES.limits, { current: sayField(cue.overrides, 'current') }))}</small>` : '';
        if (cue.dismissed) {
          return `
          <li class="thesis-cue dismissed">
            <span>${said}</span>
            <em>${escapeHtml(t('Dismissed'))}</em>
            <button type="button" class="btn btn-ghost btn-sm" data-thesis-restore="${index}">${
              escapeHtml(t('Offer again'))}</button>
          </li>`;
        }
        return `
          <li class="thesis-cue ${cue.agrees ? 'agrees' : 'differs'}${override ? ' overrides' : ''}">
            ${cue.agrees || !choosingCues ? '' : `<input type="checkbox" class="thesis-cue-select" data-thesis-select="${index}" data-thesis-select-key="${escapeHtml(cueKey(cue))}" ${selectedCues.has(cueKey(cue))?'checked':''} ${applyingCues?'disabled':''} aria-label="${escapeHtml(t('Select suggestion: {suggestion}', { suggestion: reading }))}">`}
            <span>${said}${override}${controlLinks([cue])}</span>
            ${cue.agrees
              ? `<em>${escapeHtml(t('set'))}</em>`
              : `<span class="thesis-cue-actions"><button type="button" class="btn btn-ghost btn-sm" data-thesis-apply="${
                escapeHtml(cue.field)}"${value}>${escapeHtml(label)}</button><button type="button" class="btn btn-ghost btn-sm thesis-cue-dismiss" data-thesis-dismiss="${index}" aria-label="${
                escapeHtml(t('Not what I meant: {suggestion}', { suggestion: reading }))}">${escapeHtml(t('Not what I meant'))}</button></span>`}
          </li>`;
      }

      /* One understood word as a chip under the description: the words,
         what they set, and the way back. Applied words carry a ×; a word
         that would replace the author's own value waits with "Use this";
         a dismissed one can be offered again. */
      function chipMarkup(cue) {
        const index = (lastReading?.cues || []).indexOf(cue);
        const field = String(cue.field || '');
        const reading = sayField(cue, 'label');
        const previewable = index >= 0 && !field.startsWith('must_have.')
          && !field.startsWith('prefer.') && !field.startsWith('climate_zones.')
          && !field.startsWith('settings.continent_') && cue.kind !== 'output'
          && cue.keyword_preview !== false && cue.source !== 'rules';
        const words = cue.source === 'rules'
          ? escapeHtml(t('your rules'))
          : previewable
            ? `<button type="button" class="thesis-keyword-quote" data-keyword-cue="${index}"
                 title="Preview this phrase alone" data-i18n-attrs="title">“${escapeHtml(cue.evidence)}”</button>`
            : `“${escapeHtml(cue.evidence)}”`;
        const said = `<span class="thesis-chip-word">${words}</span><span class="thesis-chip-arrow" aria-hidden="true">→</span>`;
        const destination = controlLinks([cue]);
        const described = `<span class="thesis-chip-reading">${escapeHtml(reading)}</span>${destination}`;
        const close = (attribute, label) => `<button type="button" class="thesis-chip-remove" ${attribute}="${index}" aria-label="${
          escapeHtml(t(label, { suggestion: reading }))}"><svg class="icon" aria-hidden="true"><use href="#i-close"/></svg></button>`;
        if (cue.dismissed) {
          return `<li class="thesis-chip is-dismissed">${said}<s class="thesis-chip-reading">${escapeHtml(reading)}</s>
            <button type="button" class="thesis-chip-action" data-thesis-restore="${index}">${escapeHtml(t('Offer again'))}</button></li>`;
        }
        if (!cue.agrees) {
          const value = typeof cue.value === 'string' ? ` data-thesis-value="${escapeHtml(cue.value)}"` : '';
          const why = cue.overrides?.current
            ? t(OVERRIDE_NOTES[cue.overrides.by] || OVERRIDE_NOTES.limits, { current: sayField(cue.overrides, 'current') })
            : t('Not applied yet.');
          return `<li class="thesis-chip is-waiting" data-tip="${escapeHtml(why)}">${said}${described}
            <button type="button" class="thesis-chip-action" data-thesis-apply="${escapeHtml(cue.field)}"${value}>${escapeHtml(t('Use this'))}</button>${
            close('data-thesis-dismiss', 'Not what I meant: {suggestion}')}</li>`;
        }
        return `<li class="thesis-chip is-applied">${said}${described}${
          close('data-thesis-chip-remove', 'Remove: {suggestion}')}</li>`;
      }

      /* A fold's attributes: its key, and whether it is open. The author's
         own last answer wins over the fallback the reading would choose. */
      function foldAttr(key, fallback) {
        const open = foldState.has(key) ? foldState.get(key) : fallback;
        return ` data-fold="${key}" data-fold-open="${open ? '1' : '0'}"${
          open ? ' open' : ''}`;
      }

      /* `toggle` does not bubble, so this listens in the capture phase. A
         fold that is painted already open announces itself in some browsers,
         so the painted state is stamped on the element and only a departure
         from it counts as the author having opened or closed anything. */
      function onReadingToggle(event) {
        const fold = event?.target;
        const key = fold?.dataset?.fold;
        if (!key) return;
        const open = !!fold.open;
        if (open === (fold.dataset.foldOpen === '1')) return;
        fold.dataset.foldOpen = open ? '1' : '0';
        foldState.set(key, open);
      }

      /* Replacing the panel's markup empties it for an instant, and every
         scrolling ancestor clamps its offset to the shorter page. Put them
         back, or applying a cue near the bottom of the brief throws the
         author back up to the top of it. */
      function keepScroll(host) {
        const rows = [];
        for (let node = host?.parentElement; node; node = node.parentElement) {
          if (node.scrollHeight > node.clientHeight + 1) {
            rows.push([node, node.scrollTop]);
          }
        }
        return () => rows.forEach(([node, top]) => {
          if (node.scrollTop !== top) node.scrollTop = top;
        });
      }

      function paint(host, markup) {
        if (markup === lastMarkup) return;
        // A second reading can arrive while the author is operating a fold
        // with the keyboard. Replace its summary without losing their place.
        const active = doc.activeElement;
        const key = active?.matches?.('summary') && host.contains(active)
          ? active.parentElement.dataset.fold : null;
        const restore = keepScroll(host);
        host.innerHTML = markup;
        lastMarkup = markup;
        if (key) host.querySelector(`[data-fold="${key}"] > summary`)?.focus({ preventScroll: true });
        restore();
      }

      /* Which of the land shape, the planet type, the brief or Advanced set
         each graded value (world/composition.py): "Rainfall 340 mm a year —
         set by Thin air, cold desert", "… — Warm, on top of …". A planet
         fills only what the brief leaves on its middle; a choice moves it a
         step. Filled dots are the author's own. */
      function compositionMarkup(data) {
        const composition = data.composition || {};
        const rows = composition.rows || [];
        if (!rows.length) return '';
        const counts = composition.counts || {};
        const yours = (counts.brief || 0) + (counts.advanced || 0);
        const planet = counts.planet || 0;
        const summary = [
          planet && composition.planet ? t('{count} from {planet}', { count: planet, planet: composition.planet }) : '',
          yours ? t('{count} from your choices', { count: yours }) : '',
        ].filter(Boolean).join(' · ');
        return `
          <details class="thesis-composition"${foldAttr('composition', false)}>
            <summary><strong data-i18n="Where the numbers come from">Where the numbers come from</strong>${
              summary ? ` · ${escapeHtml(summary)}` : ''}</summary>
            <ul class="thesis-checklist">${rows.map(row => `<li class="${
              row.layer === 'brief' || row.layer === 'advanced' ? 'is-yours' : 'is-world'}"
              data-composition-field="${escapeHtml(row.field)}">${
              escapeHtml(row.text)}</li>`).join('')}</ul>
          </details>`;
      }

      function optionalProxyMarkup(data) {
        const offers = data.optional_proxies || [];
        if (!offers.length) return '';
        return `<ul class="thesis-chips">${offers.map(cue => `
          <li class="thesis-chip is-waiting" data-thesis-proxy>
            <label><input type="checkbox" data-thesis-proxy-select${selectedProxies.has(cueKey(cue)) ? ' checked' : ''}> ${escapeHtml(sayField(cue, 'label'))}</label>
            <button type="button" class="thesis-chip-action" data-thesis-proxy-apply="${escapeHtml(cueKey(cue))}"
              ${selectedProxies.has(cueKey(cue)) && !applyingCues ? '' : 'disabled'}>${escapeHtml(t('Apply'))}</button>
          </li>`).join('')}</ul>`;
      }

      function renderReading(host, data) {
        if (!host) return;
        globalThis.AtlasCreateBriefControls?.mark(doc, data.cues || [], state,
          cue => liveApplied.has(liveCueKey(cue)) || !touched.has(cue.control));
        const focusedKey=doc.activeElement?.dataset?.thesisSelectKey;
        const filterFocus=doc.activeElement?.dataset?.reviewFilter;
        const caret=[doc.activeElement?.selectionStart,doc.activeElement?.selectionEnd];
        const plan = data.search_contract || {};
        const checks = [...(plan.topology_checks || []), ...(plan.checks || [])];
        const measured = checks.filter(check => check.scored);
        const review = checks.filter(check => !check.scored);
        const method = measured.find(check => check.method)?.method;
        // The reading has a column of its own beside the brief, so the
        // checks stand open as a checklist: what is measured is marked, what
        // is left to the author is not. Folding is still the author's call.
        const pending = (data.cues || []).filter(cue => !cue.agrees && !cue.dismissed);
        const keys = new Set(pending.map(cueKey));
        for (const key of selectedCues) if (!keys.has(key)) selectedCues.delete(key);
        // A few ideas each carry their own Apply, so choosing several waits
        // behind one quiet button; past VISIBLE_CUES, or once asked for, the
        // checkboxes and their tools stand open.
        choosingCues = pending.length > VISIBLE_CUES || foldState.get('selection') === true
          || selectedCues.size > 0;
        /* Land coverage with no world ocean leaves out the land shape's
           checks that need one; the list says which, and why. */
        const left = plan.left_out;
        const leftOut = left?.reason ? `<p data-checks-left-out="${escapeHtml(left.band || '')}">${
          escapeHtml(left.reason)}${(left.labels || []).length
            ? ` ${escapeHtml(t('Left out: {checks}.', { checks: left.labels.join(', ') }))}` : ''}</p>` : '';
        // The list stands open; how the checks are measured is one (i)
        // away: ui-hints folds the note behind a mark beside its caption.
        // "3 active checks · 0 left to you" read as the engine's tally: the
        // summary says what the search measures, and what it leaves to the
        // author only when there is something.
        const active = measured.length === 1 ? t('it measures 1 thing')
          : t('it measures {count} things', { count: measured.length });
        const yours = review.length === 1 ? t('1 is yours to judge')
          : review.length ? t('{count} are yours to judge', { count: review.length }) : '';
        const modeWord = check => !check.scored ? t('Left to you')
          : t({ must: 'Must have', prefer: 'Prefer', avoid: 'Avoid' }[check.mode] || 'Check');
        const explanation = [t('Match scores cover these checks.'),
          method || '', t('Unmeasured story details remain yours to judge.'),
          review.length ? t('Requirements marked “Left to you” are not scored.') : ''].filter(Boolean).join(' ');
        const searchContract = `
          <details class="thesis-search-contract"${
            foldAttr('search-checks', true)}>
            <summary><strong data-i18n="What the search checks">What the search checks</strong> · ${
              escapeHtml(active)}${yours ? ` · ${escapeHtml(yours)}` : ''}</summary>
            <ul class="thesis-checklist">${checks.map(ReviewTools.checkWords).map(check => `<li class="${
              check.scored ? 'is-measured' : 'is-yours'}"><strong>${escapeHtml(modeWord(check))}:</strong> ${
              escapeHtml(check.label)}${check.scored ? ` <span>(${escapeHtml(check.target)})</span>` : ''}</li>`).join('')}</ul>
            ${leftOut}
            <strong class="thesis-checks-how" data-i18n="How each check is measured">How each check is measured</strong>
            <p class="side-note">${escapeHtml(explanation)}</p>
            ${(plan.conflicts || []).map(message => `<p class="brief-message error" role="alert">${escapeHtml(message)}</p>`).join('')}
          </details>`;
        /* What CartoVox will not model is said out loud. Silence about a
           second moon reads as agreement, and the author only finds out
           when the finished world has one moon in it. */
        /* A description of a flat world with an Edge is a disc world's:
           one click carries the words to Create's A disc world, whose own
           reading chooses its sun and its Edge from them. */
        const discWorld = data.world_shape === 'disc'
          ? `<li class="thesis-disc"><button type="button" class="btn btn-ghost btn-sm" data-thesis-disc>${
            escapeHtml(t('Make a disc world from these words'))}</button></li>` : '';
        const unsupported = (data.unsupported || []).length
          ? `<ul class="thesis-unsupported">${data.unsupported.map((_note, at) =>
            `<li>${escapeHtml(sayItem(data, 'unsupported', at))}</li>`).join('')}${discWorld}</ul>` : '';
        /* A word that was understood but did not get to set a control must
           say so. Quoting only the phrase that won teaches the author that
           their other words are not in the vocabulary, so they stop using
           words that work. An echo agrees and needs nothing; a clash asks
           for something else and only the author can settle it. */
        /* Where a clash is reported, the author can say the phrase was not
           about that control ("ancient observatories" is not the age of the
           land); it is kept like a dismissed suggestion, by its clause. */
        const echoes = (data.echoes || []).length
          ? `<ul class="thesis-echoes">${data.echoes.map((echo, index) =>
            `<li class="${echo.same ? 'agrees' : echo.dismissed ? 'dismissed' : 'differs'}"><span>${
              escapeHtml(sayField(echo, 'note'))}</span>${echo.same ? '' : echo.dismissed
              ? `<button type="button" class="btn btn-ghost btn-sm" data-thesis-echo-restore="${index}">${
                escapeHtml(t('Offer again'))}</button>`
              : `<button type="button" class="btn btn-ghost btn-sm" data-thesis-echo-dismiss="${index}" aria-label="${
                escapeHtml(t('Not what I meant: {suggestion}', { suggestion: sayField(echo, 'label') }))}">${
                escapeHtml(t('Not what I meant'))}</button>`}</li>`).join('')}</ul>` : '';
        /* Two readings of the description that cannot both hold, said
           rather than settled by whichever phrase came first. */
        const ambiguities = (data.ambiguities || []).length
          ? `<ul class="thesis-ambiguities" aria-label="${escapeHtml(t('To settle in your description'))}">${data.ambiguities.map(row =>
            `<li>${escapeHtml(sayServer(row.note_i18n, row.note))}</li>`).join('')}</ul>` : '';
        const ledger = Ledger.markup(data.ledger, {fold: 'ledger',
          open: foldState.has('ledger') ? foldState.get('ledger') : false,
          note: 'Built from the reading above: a clause it did not understand says so. Checked items are measured on every candidate.'});
        const composition = compositionMarkup(data);
        const all = data.cues || [];
        const empty = data.strength === 'empty';
        // Even an empty thesis has the selected land shape's active checks,
        // the rules may still suggest something to apply, and its values
        // come from somewhere.
        if (empty && !all.length) {
          paint(host, `${ReviewTools.setupMarkup(data.setup_checks)}${searchContract}${ledger}${composition}${echoes}`.trim());
          return;
        }
        const strength = { thin: 'Thin description', workable: 'Good description',
          strong: 'Strong description' }[data.strength] || 'Description';
        if (liveApply) {
          // Applied first, then what waits for the author, then dismissed.
          const order = cue => (cue.dismissed ? 2 : cue.agrees ? 0 : 1);
          const chips = all.map((cue, at) => ({ cue, at }))
            .sort((a, b) => order(a.cue) - order(b.cue) || a.at - b.at).map(row => row.cue);
          const used = all.filter(cue => cue.agrees && !cue.dismissed).length;
          const waiting = all.filter(cue => !cue.agrees && !cue.dismissed).length;
          const settle = (data.ambiguities || []).length
            + (data.echoes || []).filter(echo => !echo.same && !echo.dismissed).length;
          paint(host, `
            <div class="thesis-reading-head">
              <strong>${escapeHtml(t(empty ? 'From your rules' : strength))}</strong>
              <span>${escapeHtml([
                empty ? '' : data.word_count === 1 ? t('1 word') : t('{count} words', { count: data.word_count }),
                used === 1 ? t('1 idea in use') : t('{count} ideas in use', { count: used }),
                waiting ? t('{count} waiting for you', { count: waiting }) : '',
                settle ? t('{count} to settle', { count: settle }) : '',
              ].filter(Boolean).join(' · '))}</span>
            </div>
            ${chips.length ? `<ul class="thesis-chips" aria-label="${escapeHtml(t('Words CartoVox understood'))}">${
              chips.map(chipMarkup).join('')}</ul>
            <p class="side-note thesis-chips-note">${escapeHtml(t('Words apply as you type. Remove a chip if it is not what you meant.'))}</p>` : ''}
            ${ReviewTools.setupMarkup(data.setup_checks)}
            ${searchContract}
            ${ledger}
            ${optionalProxyMarkup(data)}
            ${composition}
            ${ambiguities}
            ${echoes}
            ${unsupported}
            ${data.note ? `<p class="thesis-channel-note">${escapeHtml(sayField(data, 'note'))}</p>` : ''}
            ${(data.advice || []).length
              ? `<details class="thesis-writing-help"${foldAttr('writing-help', false)}>
                  <summary data-i18n="Writing help">Writing help</summary>
                  <ul class="thesis-advice">${data.advice.map((_line, at) =>
                    `<li>${escapeHtml(sayItem(data, 'advice', at))}</li>`).join('')}</ul>
                </details>` : ''}`);
          return;
        }
        const filtered=all.filter(cue=>ReviewTools.matches(cue,reviewFilter));
        const filtering=ReviewTools.active(reviewFilter);
        // One group's "Select this group" is "Select all suggestions" again.
        const groupCount=new Set(filtered.map(cue=>cue.kind || 'brief')).size;
        const groups = CUE_GROUPS.map(group => {
          const rows = filtered.filter(cue => (cue.kind || 'brief') === group.kind)
            .sort((a, b) => Number(Boolean(a.dismissed)) - Number(Boolean(b.dismissed))
              || Number(a.agrees) - Number(b.agrees));
          if (!rows.length) return '';
          // A thesis that says a great deal produces a reading that says a
          // great deal back, and the brief below it still has to be
          // reachable. The first few stand; the rest are one click away, stay
          // open once the author has opened them, and are applied by Apply
          // all either way.
          const limit=filtering?rows.length:VISIBLE_CUES;
          const rest = rows.slice(limit);
          return `<li class="thesis-cue-group"><strong data-i18n="${escapeHtml(group.title)}">${
            escapeHtml(group.title)}</strong>${choosingCues && groupCount>1 && rows.some(cue=>!cue.agrees && !cue.dismissed && !cue.overrides)?`<button type="button" class="btn btn-ghost btn-sm thesis-select-group" data-thesis-select-group="${group.kind}" data-i18n="Select this group">Select this group</button>`:''}<ul class="thesis-cues">${
            rows.slice(0, limit).map(renderCue).join('')}</ul>${
            rest.length ? `<details class="thesis-cue-more"${
              foldAttr(`more-${group.kind}`, false)}><summary>${
              escapeHtml(t('{count} more', { count: rest.length }))}</summary><ul class="thesis-cues">${
              rest.map(renderCue).join('')}</ul></details>` : ''}</li>`;
        }).join('');
        const conflicts = Number(data.conflict_count) || 0;
        const toSettle = (data.ambiguities || []).length
          + (data.echoes || []).filter(echo => !echo.same && !echo.dismissed).length;
        paint(host, `
          <div class="thesis-reading-head">
            <strong>${escapeHtml(t(empty ? 'From your rules' : strength))}</strong>
            <span>${escapeHtml([
              empty ? '' : data.word_count === 1 ? t('1 word') : t('{count} words', { count: data.word_count }),
              all.length === 1 ? t('1 idea picked up') : t('{count} ideas picked up', { count: all.length }),
              conflicts ? t('{count} not applied yet', { count: conflicts }) : '',
              toSettle ? t('{count} to settle', { count: toSettle }) : '',
            ].filter(Boolean).join(' · '))}</span>
            ${conflicts > 1 ? '<button type="button" class="btn btn-sm" data-thesis-apply-all data-i18n="Apply all">Apply all</button>' : ''}
          </div>
          ${/* A few ideas are read at a glance; the search and two menus
               over them were more to read than the ideas themselves. */
            filtering || all.length>VISIBLE_CUES?ReviewTools.filterMarkup(reviewFilter,filtered.length,all.length):''}
          ${pending.length > 1 && !choosingCues ? `<div class="thesis-selection-tools">
            <button type="button" class="btn btn-ghost btn-sm" data-thesis-choose-several data-i18n="Choose several to apply">Choose several to apply</button>
          </div>` : ''}
          ${pending.length && choosingCues ? `<div class="thesis-selection-tools" role="group" aria-label="Choose suggestions to apply" data-i18n-attrs="aria-label">
            <button type="button" class="btn btn-ghost btn-sm" data-thesis-select-all data-i18n="Select all suggestions">Select all suggestions</button>
            <button type="button" class="btn btn-ghost btn-sm" data-thesis-clear-selection data-i18n="Clear selection">Clear selection</button>
            <span data-thesis-selected-count></span>
            <span data-thesis-hidden-selected hidden></span>
            <button type="button" class="btn btn-sm" data-thesis-apply-selected data-i18n="Apply selected">Apply selected</button>
          </div>`:''}
          ${filtering?`<div class="brief-actions thesis-matching-tools">
            <button type="button" class="btn btn-ghost btn-sm" data-thesis-select-matching data-i18n="Select matching suggestions">Select matching suggestions</button>
            <button type="button" class="btn btn-ghost btn-sm" data-thesis-clear-matching data-i18n="Clear matching selection">Clear matching selection</button>
            <button type="button" class="btn btn-sm" data-thesis-apply-matching data-i18n="Apply matching suggestions">Apply matching suggestions</button>
            <p class="side-note" data-keep-note data-i18n="Matching actions use this filter. Apply selected, Apply all and group selection keep their full scope.">Matching actions use this filter. Apply selected, Apply all and group selection keep their full scope.</p>
          </div>`:''}
          <p class="thesis-apply-status" data-thesis-apply-status role="status"></p>
          <p class="thesis-pending-note">${pending.length
            ? `<strong>${escapeHtml(pending.length === 1 ? t('1 suggestion not applied.')
              : t('{count} suggestions not applied.', { count: pending.length }))}</strong> ${
              escapeHtml(t('Use Apply or Add check below to include them. You can also search with the current checks.'))}`
            : escapeHtml(t('No control suggestions are waiting to be applied. Review any proposed areas under Place your key features; other story details remain yours to judge.'))}</p>
          ${ReviewTools.setupMarkup(data.setup_checks)}
          ${groups ? `<ul class="thesis-cue-groups">${groups}</ul>` : `<p data-i18n="No suggestions match these filters.">No suggestions match these filters.</p>`}
          ${searchContract}
          ${ledger}
          ${optionalProxyMarkup(data)}
          ${composition}
          ${ambiguities}
          ${echoes}
          ${unsupported}
          ${/* Which channel the author is talking to. The thesis proposes;
                Must-have and Avoid are measured. Computed since the reading
                was written and never shown until a tester reported the
                whole feature as vague because of it. */
            data.note ? `<p class="thesis-channel-note">${escapeHtml(sayField(data, 'note'))}</p>` : ''}
          ${(data.advice || []).length
            ? `<details class="thesis-writing-help"${foldAttr('writing-help', false)}>
                <summary data-i18n="Writing help">Writing help</summary>
                <ul class="thesis-advice">${data.advice.map((_line, at) =>
                  `<li>${escapeHtml(sayItem(data, 'advice', at))}</li>`).join('')}</ul>
              </details>` : ''}`);
        syncCueSelection();
        if (focusedKey) Array.from(host.querySelectorAll?.('[data-thesis-select]') || [])
          .find(node=>node.dataset.thesisSelectKey===focusedKey)?.focus?.({preventScroll:true});
        if(filterFocus){const input=host.querySelector?.(`[data-review-filter="${filterFocus}"]`);
          input?.focus?.({preventScroll:true});if(filterFocus==='query' && caret.every(Number.isInteger))input?.setSelectionRange?.(...caret);}
      }

      function syncCueSelection() {
        const host=doc.getElementById?.('brief-thesis-reading');
        const pending=actionableCues();
        const count=pending.filter(cue=>selectedCues.has(cueKey(cue))).length;
        const translate=(key,values)=>globalThis.AtlasInterfaceLanguage?.t(key,values)
          ?? key.replace(/\{(\w+)\}/g,(_match,name)=>String(values[name]));
        for (const node of host?.querySelectorAll?.('[data-thesis-select]') || []) {
          const cue=lastReading?.cues?.[Number(node.dataset.thesisSelect)];
          node.checked=Boolean(cue && selectedCues.has(cueKey(cue)));node.disabled=applyingCues;
          if (cue) node.setAttribute?.('aria-label',translate('Select suggestion: {suggestion}',{suggestion:sayField(cue,'label')}));
        }
        for (const node of host?.querySelectorAll?.('[data-thesis-selected-count]') || []) node.textContent=translate('{count} selected',{count});
        for (const node of host?.querySelectorAll?.('[data-thesis-apply-selected]') || []) node.disabled=applyingCues || !count;
        for (const node of host?.querySelectorAll?.('[data-thesis-apply], [data-thesis-apply-all], [data-thesis-select-group], [data-thesis-select-all]') || []) node.disabled=applyingCues;
        for (const node of host?.querySelectorAll?.('[data-thesis-clear-selection]') || []) node.disabled=applyingCues || !count;
        for (const node of host?.querySelectorAll?.('[data-thesis-apply-status]') || []) node.textContent=cueApplyStatus?.error
          ? translate('Some suggestions could not be applied. Review the current controls and try again.',{})
          : cueApplyStatus ? translate('{applied} of {count} suggestions applied',cueApplyStatus) : '';
        const hidden=pending.filter(cue=>selectedCues.has(cueKey(cue)) && !ReviewTools.matches(cue,reviewFilter)).length;
        for(const node of host?.querySelectorAll?.('[data-thesis-hidden-selected]') || []){
          node.hidden=!hidden;node.textContent=hidden?translate('{count} selected outside this filter.',{count:hidden}):'';}
        const matching=pending.filter(cue=>ReviewTools.matches(cue,reviewFilter));
        for(const node of host?.querySelectorAll?.('[data-thesis-select-matching], [data-thesis-apply-matching]') || [])node.disabled=applyingCues || !matching.length;
        for(const node of host?.querySelectorAll?.('[data-thesis-clear-matching]') || [])node.disabled=applyingCues || !matching.some(cue=>selectedCues.has(cueKey(cue)));
        for(const node of host?.querySelectorAll?.('[data-review-filter], [data-review-filter-reset]') || [])node.disabled=applyingCues;
      }

      function onReviewFilter(event){
        const key=event.target?.dataset?.reviewFilter;if(!key)return false;
        if(applyingCues)return true;
        const next=ReviewTools.filters({...reviewFilter,[key]:event.target.value});
        if(JSON.stringify(next)!==JSON.stringify(reviewFilter)){
          reviewFilter=next;if(lastReading)renderReading(doc.getElementById?.('brief-thesis-reading'),lastReading);
        }
        return true;
      }
      function selectMatching(selected){
        if(applyingCues)return;
        for(const cue of unappliedCues().filter(cue=>ReviewTools.matches(cue,reviewFilter))){
          if(selected)selectedCues.add(cueKey(cue));else selectedCues.delete(cueKey(cue));
        }
        cueApplyStatus='';syncCueSelection();
      }

      /* Carry the description to Create's A disc world (region-create.js):
         its words open the sheet's own words, which choose the disc's sun
         and Edge. */
      function beginDisc() {
        const words = doc.getElementById?.('region-brief');
        if (words) {
          words.value = String(doc.getElementById?.('brief-thesis')?.value || '').slice(0, 4000);
          const fold = doc.getElementById?.('region-words');
          if (fold) fold.open = true;
        }
        window.AtlasCreateWorkspaceController?.chooseSegment?.('disc');
      }

      function selectCues(kind = null, selected = true) {
        if (applyingCues) return;
        for (const cue of unappliedCues()) {
          if (kind && (cue.kind || 'brief')!==kind) continue;
          if (selected) selectedCues.add(cueKey(cue));else selectedCues.delete(cueKey(cue));
        }
        cueApplyStatus='';syncCueSelection();
      }

      /* Choose several to apply: the checkboxes and their tools open for
         this session, the first checkbox under the reader's hand. */
      function chooseSeveral() {
        const host = doc.getElementById?.('brief-thesis-reading');
        foldState.set('selection', true);
        if (!host || !lastReading) return;
        renderReading(host, lastReading);
        host.querySelector?.('[data-thesis-select]')?.focus?.({ preventScroll: true });
      }

      function onCueSelection(event) {
        if(onReviewFilter(event))return;
        const proxy = event.target?.closest?.('[data-thesis-proxy-select]');
        if (proxy) {
          const button = proxy.closest('[data-thesis-proxy]')?.querySelector('[data-thesis-proxy-apply]');
          if (button) {
            const key = button.dataset.thesisProxyApply;
            if (proxy.checked) selectedProxies.add(key); else selectedProxies.delete(key);
            button.disabled = !proxy.checked || applyingCues;
          }
          return;
        }
        const node=event.target?.closest?.('[data-thesis-select]');
        const cue=lastReading?.cues?.[Number(node?.dataset.thesisSelect)];
        if (!node || !cue || cue.agrees || cue.dismissed || applyingCues) return;
        if (node.checked) selectedCues.add(cueKey(cue));else selectedCues.delete(cueKey(cue));
        cueApplyStatus='';syncCueSelection();
      }

      /* What the brief itself asks the author to settle — a choice that
         could not be read, two rules that disagree, a land range that runs
         backwards — said as they write, not only after a search. An error
         here also stops a build, in the same words. */
      function renderMessages(messages) {
        const host = doc.getElementById?.('brief-messages');
        if (!host) return;
        // Saved briefs may contain retired fields or retired choices. Their
        // schema diagnostics are useful to API callers, but offer no action
        // in the Create UI: the controls already show what is used. Each is
        // said in the reader's language; its English stays on the node, so
        // the candidate search can tell which messages are already shown.
        const markup = messages.filter(item => !QUIET_MESSAGE_CODES.includes(item.code))
          .map(item => `<p class="brief-message ${
          escapeHtml(item.level)}" data-message="${escapeHtml(item.message)}">${
          escapeHtml(sayField(item, 'message'))}</p>`).join('');
        if (host.innerHTML !== markup) host.innerHTML = markup;
      }

      /* The vocabulary, printed from the tables that implement it, so it
         cannot drift from what the reading actually knows. Fetched once and
         kept, because it only changes when the build does. */
      let vocabularyCache = null;

      const VOCABULARY_SECTIONS = [
        ['brief', 'Sets something on this page'],
        ['planet', 'Picks a planet type'],
        ['settings', 'Changes Advanced settings'],
        ['numbers', 'Exact numeric instructions, offered for review'],
        ['switches', 'Switches and modes, offered for review'],
        ['places', 'Geographic features, offered as areas'],
        ['rules', 'Counted when you use them in Must have, Prefer or Avoid'],
        ['unsupported', 'Understood, but not something CartoVox can make'],
      ];

      const EXAMPLE_FIELDS = {
        story: ['brief-thesis', 'Story'],
        must_have: ['brief-must-have', 'Must have'],
        prefer: ['brief-prefer', 'Prefer'],
        avoid: ['brief-avoid', 'Avoid'],
      };

      function vocabularyExamples(data, kind) {
        const examples = data.examples?.[kind] || [];
        if (!examples.length) return '';
        const [control, label] = EXAMPLE_FIELDS[kind];
        return `<section class="thesis-vocabulary-group">
          <h4 data-i18n="${escapeHtml(label)}">${escapeHtml(t(label))}</h4>
          <ul>${examples.map(([phrase, effect]) => `<li>
            <button type="button" class="btn btn-ghost btn-sm"
                    data-brief-example-field="${control}" data-brief-example-phrase="${escapeHtml(phrase)}"
                    aria-label="${escapeHtml(t('Insert {phrase}', { phrase }))}">
              <code lang="en" translate="no">${escapeHtml(phrase)}</code>
            </button>
            <small data-i18n="${escapeHtml(effect)}">${escapeHtml(t(effect))}</small>
          </li>`).join('')}</ul>
        </section>`;
      }

      function renderVocabulary(host, data) {
        const counts = data.counts || {};
        const total = VOCABULARY_SECTIONS
          .reduce((sum, [key]) => sum + (counts[key] || 0), 0);
        const section = ([key, title]) => {
          const rows = data[key] || [];
          if (!rows.length) return '';
          return `<details class="thesis-vocabulary-group" data-vocabulary-section="${escapeHtml(key)}">
            <summary><strong data-i18n="${escapeHtml(title)}">${escapeHtml(title)}</strong> · ${rows.length}</summary>
            <ul>${rows.map((row, index) => PREVIEWABLE_KINDS.has(key) ? `<li data-vocabulary-row>
              <button type="button" class="thesis-keyword"
                      data-keyword-kind="${escapeHtml(key)}" data-keyword-index="${index}">
                <span class="thesis-vocabulary-phrases">${row.phrases
                  .map(phrase => `<code>${escapeHtml(phrase)}</code>`).join(' ')}</span>
                <small data-i18n="${escapeHtml(row.reads_as || '')}">${escapeHtml(t(row.reads_as || ''))}</small>
              </button>
            </li>` : `<li data-vocabulary-row>
              <span class="thesis-vocabulary-phrases">${row.phrases
                .map(phrase => `<code>${escapeHtml(phrase)}</code>`).join(' ')}</span>
              <small data-i18n="${escapeHtml(row.reads_as || '')}">${escapeHtml(t(row.reads_as || ''))}</small>
            </li>`).join('')}</ul>
          </details>`;
        };
        if (host.id === 'brief-limit-vocabulary') {
          host.innerHTML = ['must_have', 'prefer', 'avoid'].map(kind => vocabularyExamples(data, kind)).join('')
            + section(VOCABULARY_SECTIONS.find(([key]) => key === 'rules'));
          return;
        }
        host.innerHTML = `
          ${vocabularyExamples(data, 'story')}
          <div class="thesis-vocabulary-filter">
            <label class="brief-field"><span data-i18n="Search vocabulary">Search vocabulary</span><input id="brief-vocabulary-search" type="search" maxlength="200" autocomplete="off"></label>
            <label class="brief-field"><span data-i18n="Vocabulary category">Vocabulary category</span><select id="brief-vocabulary-kind"><option value="all" data-i18n="All">All</option>${VOCABULARY_SECTIONS.map(([key,title])=>`<option value="${key}" data-i18n="${escapeHtml(title)}">${escapeHtml(title)}</option>`).join('')}</select></label>
          </div>
          <p class="side-note" id="brief-vocabulary-matches" role="status"></p>
          <p class="thesis-vocabulary-intro">${escapeHtml(t('{count} phrase families. Click a descriptive phrase to preview its effect. Review numeric and geographic instructions before applying them.', { count: total }))}</p>
          ${VOCABULARY_SECTIONS.map(section).join('')}
          <ul class="thesis-vocabulary-notes">${(data.notes || []).map(note =>
            `<li>${escapeHtml(t(note))}</li>`).join('')}</ul>`;
      }

      function filterVocabulary(event) {
        if (!['brief-vocabulary-search','brief-vocabulary-kind'].includes(event.target?.id)) return;
        const host=doc.getElementById?.('brief-vocabulary');
        const query=String(doc.getElementById?.('brief-vocabulary-search')?.value || '').trim().toLocaleLowerCase();
        const kind=doc.getElementById?.('brief-vocabulary-kind')?.value || 'all';
        const filtering=Boolean(query || kind!=='all');
        let count=0;
        for (const section of host?.querySelectorAll?.('[data-vocabulary-section]') || []) {
          let matches=0;
          for (const row of section.querySelectorAll('[data-vocabulary-row]')) {
            row.hidden=(kind!=='all' && section.dataset.vocabularySection!==kind)
              || (query && !row.textContent.toLocaleLowerCase().includes(query));
            if (!row.hidden) matches++;
          }
          section.hidden=!matches;count+=matches;
          if (filtering) {
            if (section.dataset.beforeFilter==null) section.dataset.beforeFilter=String(section.open);
            section.open=true;
          } else if (section.dataset.beforeFilter!=null) {
            section.open=section.dataset.beforeFilter==='true';delete section.dataset.beforeFilter;
          }
        }
        const status=doc.getElementById?.('brief-vocabulary-matches');
        if (status) status.textContent=filtering?(globalThis.AtlasInterfaceLanguage?.t('{count} matching phrase families',{count}) ?? `${count} matching phrase families`):'';
      }

      /* One phrase on its own. The same seed and default brief are built
         twice, with and without the phrase, so the difference is the
         phrase and nothing else. Brief, planet and Advanced phrases can be
         built; Must-have rules and unmodelled words only describe. */
      const PREVIEWABLE_KINDS = new Set(['brief', 'planet', 'settings']);
      let keywordVersion = 0;

      async function loadVocabulary() {
        if (vocabularyCache) return vocabularyCache;
        const response = await request('/api/brief/vocabulary');
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('could not read the vocabulary'));
        vocabularyCache = data;
        return data;
      }

      /* Which vocabulary row a reading cue came from. */
      function cueKeyword(cue, vocabulary) {
        const kind = cue.kind === 'setting' ? 'settings' : cue.kind;
        const rows = vocabulary?.[kind] || [];
        const index = rows.findIndex(row => (kind === 'brief'
          ? row.sets === cue.field && row.value === cue.value
          : kind === 'planet' ? row.value === cue.value
            : row.reads_as === cue.label));
        return index >= 0 ? { kind, index } : null;
      }

      function keywordCardMarkup(data, evidence) {
        const changed = Object.entries(data.changed || {});
        const shown = changed.slice(0, 8).map(([field, move]) =>
          `<li><code>${escapeHtml(field)}</code> ${escapeHtml(String(move.from))} → ${
            escapeHtml(String(move.to))}</li>`).join('');
        const more = changed.length > 8
          ? `<li>${escapeHtml(t('and {count} more settings', { count: changed.length - 8 }))}</li>` : '';
        const figure = (picture, caption) => `
          <figure>
            <img src="${escapeHtml(picture.image)}" alt="${escapeHtml(t(caption))}" width="360" height="180">
            <figcaption>${escapeHtml(t(caption))} · ${escapeHtml(t('{share}% land', { share: picture.land_percent }))}</figcaption>
          </figure>`;
        return `
          <div class="thesis-keyword-head">
            <strong>${t('{phrase} reads as {reading}', { phrase: `“${escapeHtml(evidence || data.phrases?.[0] || '')}”`,
              reading: escapeHtml(t(data.reads_as || '')) })}</strong>
            <button type="button" class="text-btn" data-keyword-close data-i18n="Close">Close</button>
          </div>
          ${data.changes_shape ? `<div class="thesis-keyword-pair">
            ${figure(data.before, 'Default world')}
            ${figure(data.after, 'With this phrase')}
          </div>` : ''}
          <p class="thesis-keyword-note">${escapeHtml(data.note || '')}</p>
          ${changed.length ? `<p class="thesis-keyword-sets">${escapeHtml(changed.length === 1
            ? t('It changes 1 setting:') : t('It changes {count} settings:', { count: changed.length }))}</p>
            <ul class="thesis-keyword-fields">${shown}${more}</ul>` : ''}`;
      }

      async function showKeyword(anchor, kind, index, evidence = '') {
        if (!request || !anchor) return;
        const version = ++keywordVersion;
        doc.querySelectorAll?.('.thesis-keyword-card').forEach(card => card.remove());
        const card = doc.createElement('div');
        card.className = 'thesis-keyword-card';
        card.setAttribute('role', 'region');
        card.setAttribute('aria-label', t('What this phrase does'));
        card.setAttribute('aria-busy', 'true');
        card.innerHTML = '<p class="thesis-keyword-note" data-i18n="Building the world with and without this phrase…">Building the world with and without this phrase…</p>';
        anchor.insertAdjacentElement('afterend', card);
        try {
          const response = await request('/api/brief/keyword-preview', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ kind, index: Number(index) }),
          });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('could not build the preview'));
          if (version !== keywordVersion) return;
          card.innerHTML = keywordCardMarkup(data, evidence);
        } catch (error) {
          if (version !== keywordVersion) return;
          card.innerHTML = `<p class="brief-message error" role="alert">${
            escapeHtml(error.message || t('could not build the preview'))}</p>
            <button type="button" class="text-btn" data-keyword-close data-i18n="Close">Close</button>`;
        } finally {
          card.removeAttribute('aria-busy');
        }
      }

      function insertVocabularyExample(button) {
        const input = doc.getElementById?.(button.dataset.briefExampleField);
        if (!input || input.disabled || input.readOnly) return;
        const phrase = button.dataset.briefExamplePhrase;
        const text = input.value.trimEnd();
        const divider = input.id === 'brief-thesis'
          ? (/[.!?]$/.test(text) ? ' ' : '. ')
          : (text.endsWith(',') ? ' ' : ', ');
        input.setRangeText(text ? divider + phrase : phrase, text.length, input.value.length, 'end');
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.focus();
      }

      function onKeywordClick(event) {
        const target = event.target;
        const example = target?.closest?.('[data-brief-example-phrase]');
        if (example) {
          insertVocabularyExample(example);
          return true;
        }
        if (target?.closest?.('[data-keyword-close]')) {
          target.closest('.thesis-keyword-card')?.remove();
          keywordVersion += 1;
          return true;
        }
        const keyword = target?.closest?.('[data-keyword-kind]');
        if (!keyword) return false;
        showKeyword(keyword.closest('li') || keyword,
          keyword.dataset.keywordKind, keyword.dataset.keywordIndex);
        return true;
      }

      async function showCueKeyword(button) {
        const cue = (lastReading?.cues || [])[Number(button.dataset.keywordCue)];
        if (!cue) return;
        try {
          const keyword = cueKeyword(cue, await loadVocabulary());
          if (keyword) {
            showKeyword(button.closest('li') || button, keyword.kind, keyword.index,
              cue.evidence);
          }
        } catch (_error) {
          // The vocabulary is local; a failure here leaves the cue as it was.
        }
      }

      async function toggleVocabulary(event) {
        const button = event.currentTarget;
        const host = doc.getElementById?.(button.getAttribute('aria-controls'));
        if (!host || !request) return;
        const showing = !host.classList.contains('hidden');
        if (showing) {
          host.classList.add('hidden');
          button?.setAttribute('aria-expanded', 'false');
          return;
        }
        host.classList.remove('hidden');
        button?.setAttribute('aria-expanded', 'true');
        if (vocabularyCache) return renderVocabulary(host, vocabularyCache);
        host.innerHTML = '<p class="thesis-vocabulary-intro" data-i18n="Reading the vocabulary…">Reading the vocabulary…</p>';
        try {
          renderVocabulary(host, await loadVocabulary());
        } catch (error) {
          host.innerHTML = `<p class="brief-message error" role="alert">${
            escapeHtml(error.message || t('could not read the vocabulary'))}</p>`;
        }
      }

      /* ---- words applied as they are typed -------------------------------- */

      /* How to take one suggestion back, read before it is applied. Each
         undo leaves alone a control the author has changed since. */
      function liveUndo(cue) {
        const field = String(cue.field || '');
        if (/^(must_have|prefer)\./.test(field)) {
          const id = field.startsWith('prefer.') ? 'brief-prefer' : 'brief-must-have';
          const rule = cue.rule || cue.label;
          const replaced = cue.replace_rules || [];
          return () => {
            const control = doc.getElementById?.(id);
            if (!control) return;
            const rules = control.value.split(',').map(item => item.trim())
              .filter(item => item && item !== rule);
            control.value = [...new Set([...rules, ...replaced])].join(', ');
            collect(id);
          };
        }
        if (field === 'topology.archetype') {
          const before = state.activePreset;
          return async () => {
            if (!before || before === state.activePreset || !liveOwnsOverrides()) return;
            await applyArchetype(before, { confirmed: true });
          };
        }
        if (cue.kind === 'output' && field === 'outputs.city_maps') {
          const before = doc.getElementById?.('header-city-maps')?.checked;
          return () => {
            const control = doc.getElementById?.('header-city-maps');
            if (!control || before === undefined) return;
            control.checked = before;
            control.dispatchEvent?.(new Event('change', { bubbles: true }));
          };
        }
        if (cue.kind === 'planet') {
          const before = context.planetProfile?.() || null;
          return async () => {
            if (before && context.applyPlanetProfile) await context.applyPlanetProfile(before);
          };
        }
        if (cue.kind === 'setting') {
          const overrides = context.settingsOverrides?.() || {};
          const names = Object.keys(cue.value || {});
          const kept = Object.fromEntries(names.filter(name => Object.hasOwn(overrides, name))
            .map(name => [name, overrides[name]]));
          return async () => {
            if (Object.keys(kept).length) await context.applySettings?.(kept);
            names.filter(name => !Object.hasOwn(kept, name))
              .forEach(name => context.revertSetting?.(name));
          };
        }
        if (field.startsWith('climate_zones.')) {
          const zone = cue.value || {};
          return () => {
            if (!state.activeBrief) return;
            state.activeBrief.climate_zones = (state.activeBrief.climate_zones || []).filter(item =>
              !(item.climate === zone.climate && item.where === (zone.where || 'centre')));
            renderZones();
            renderPlaces();
          };
        }
        const control = doc.getElementById?.(cue.control || '');
        const before = control?.value;
        const wasTouched = touched.has(cue.control);
        return () => {
          const now = doc.getElementById?.(cue.control || '');
          if (!now || before === undefined || now.value !== cue.value) return;
          now.value = before;
          if (!wasTouched && touched.delete(cue.control)) saveTouched();
          collect(cue.control);
        };
      }

      /* Whether every Advanced change on the sheet came from the
         description's own words: then a new land shape, which resets the
         sheet, loses nothing the author set, and the words go on again. */
      function liveOwnsOverrides() {
        const owned = new Map();
        for (const { cue } of liveApplied.values()) {
          if (cue.kind !== 'setting') continue;
          for (const [name, value] of Object.entries(cue.value || {})) owned.set(name, value);
        }
        return Object.entries(context.settingsOverrides?.() || {})
          .every(([name, value]) => owned.has(name) && String(owned.get(name)) === String(value));
      }

      async function applyLive(data) {
        if (!liveApply || !initialized) return 0;
        if (liveRunning) {
          liveAgain = true;
          return 0;
        }
        liveRunning = true;
        let applied = 0;
        let retracted = false;
        try {
          const present = new Set((data?.cues || []).filter(cue => !cue.dismissed).map(liveCueKey));
          // Words no longer written take their change back with them.
          for (const [key, record] of [...liveApplied]) {
            if (present.has(key)) continue;
            liveApplied.delete(key);
            try {
              await record.undo();
              retracted = true;
            } catch (error) {
              logError('Could not take a suggestion back:', error);
            }
          }
          for (const key of [...liveAttempts.keys()]) if (!present.has(key)) liveAttempts.delete(key);
          const waiting = unappliedCues()
            .filter(cue => (liveAttempts.get(liveCueKey(cue)) || 0) < LIVE_ATTEMPTS)
            .filter(cue => cue.field !== 'region_briefs')
            // A new land shape resets Advanced, so it waits for the author
            // when Advanced holds changes of their own.
            .filter(cue => cue.field !== 'topology.archetype' || liveOwnsOverrides())
            .map((cue, index) => ({ cue, index }))
            .sort((a, b) => cueRank(a.cue) - cueRank(b.cue) || a.index - b.index);
          for (const { cue } of waiting) {
            if (!initialized) break;
            const key = liveCueKey(cue);
            liveAttempts.set(key, (liveAttempts.get(key) || 0) + 1);
            const undo = liveUndo(cue);
            if (!await applyCueRow(cue, { live: true })) continue;
            applied += 1;
            liveApplied.set(key, { cue, undo });
            if (cue.kind === 'planet' || cue.field === 'topology.archetype') {
              // The sheet's baseline was reloaded: Advanced words go on again.
              for (const [other, record] of [...liveApplied]) {
                if (record.cue.kind !== 'setting') continue;
                liveApplied.delete(other);
                liveAttempts.delete(other);
              }
            }
          }
          if (retracted && !applied) {
            updateOverrideCount();
            loadCreationChecklist();
            scheduleReading();
          }
          return applied;
        } finally {
          liveRunning = false;
          if (liveAgain) {
            liveAgain = false;
            scheduleReading();
          }
        }
      }

      /* Resolves once the reading has caught up with what was written and
         its words are applied: what a search waits for. Bounded, so a
         reading that keeps changing cannot hold a search forever. */
      async function settled(rounds = 40) {
        for (let round = 0; round < rounds && initialized; round += 1) {
          if (readingPending() && !liveRunning) {
            if (readingTimer) cancel(readingTimer);
            readingTimer = null;
            await readThesis();
            continue;
          }
          if (liveRunning || applyingCues || readingInFlight) {
            await new Promise(resolve => schedule(resolve, 40));
            continue;
          }
          return true;
        }
        return false;
      }

      /* The chip's ×: the change goes back and the word stays dismissed. */
      async function removeLive(cue) {
        if (!cue) return false;
        const key = liveCueKey(cue);
        const record = liveApplied.get(key);
        liveApplied.delete(key);
        if (record) {
          await record.undo();
          updateOverrideCount();
          loadCreationChecklist();
        }
        return setDismissed(cue, true);
      }

      async function readThesis() {
        const host = doc.getElementById?.('brief-thesis-reading');
        if (!host || !request) return null;
        const thesis = doc.getElementById?.('brief-thesis')?.value || '';
        if (thesis !== placesThesis) {
          placeDrafts.clear();placePicking = null;placesThesis = thesis;
        }
        const version = ++readingVersion;
        readingInFlight = true;
        readSettings = settingsKey();
        try {
          const response = await request('/api/brief/reading', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            // The Advanced changes and the planet type go with the thesis so
            // a cue that names one can say "set" instead of offering to
            // apply something already on.
            body: JSON.stringify({
              thesis,
              brief: state.activeBrief ? { ...state.activeBrief,
                topology: { ...state.activeBrief.topology,
                  archetype: state.activePreset || state.activeBrief.topology?.archetype } } : null,
              settings: context.settingsOverrides?.() || {},
              output_options: {city_maps: doc.getElementById?.('header-city-maps')?.checked !== false},
              nation_brief: context.placementAnchors?.() || null,
              planet_profile: context.planetProfile?.() || null,
              // The controls set by hand, so a suggestion that would change
              // one can say so.
              touched: [...touched],
            }),
          });
          const data = await response.json();
          if (!initialized || version !== readingVersion) return null;
          if (!response.ok) throw new Error(data.error || t('could not read your description'));
          lastReading = data;
          state.briefReading = data;
          renderReading(host, data);
          renderAccount();
          renderPlaces({background:true});
          renderMessages(data.messages || []);
          limits.reading(data.search_contract);
          await applyLive(data);
          // What the reading applied itself is already in this reading.
          if (version === readingVersion) readSettings = settingsKey();
          context.onReadingSettled?.(data);
          return data;
        } catch (error) {
          if (initialized && version === readingVersion) {
            lastReading = null;
            state.briefReading = null;
            renderAccount();
            limits.reading(null, 'Could not refresh the latest checks. Retry checks before relying on this reading.');
            // One sentence round its button: the button stands where {retry} does.
            paint(host, `<p class="brief-message error" role="status">${escapeHtml(t(
              'Could not refresh the search checks. {retry} before relying on this reading.')).replace('{retry}',
              '<button type="button" class="text-btn" data-reading-retry data-i18n="Retry search checks">Retry search checks</button>')}</p>`);
          }
          return null;
        } finally {
          if (version === readingVersion) readingInFlight = false;
        }
      }

      /* ---- the Build step's account -------------------------------------- */

      /* The sheet's own values that beat the land shape's starting ones:
         every control the author set that holds something other than what
         the shape would have put there. A new shape keeps them (see
         applyStarter); the account says so before the build, not after. */
      function keptChoices() {
        const starter = starterFor(state.activePreset || state.activeBrief?.topology?.archetype);
        if (!starter?.brief || !state.activeBrief) return [];
        // A control the reading already reports -- beating a phrase of the
        // description, or holding what one asks for -- is said once, there.
        const account = lastReading?.account || {};
        const reported = new Set([...(account.yours || []), ...(account.used || [])]
          .flatMap(item => Object.keys(CONTROL_FIELDS)
            .filter(id => CONTROL_FIELDS[id].includes(item.field))));
        return [...touched].filter(id => doc.getElementById?.(id) && !reported.has(id)
          && (CONTROL_FIELDS[id] || []).some(path => comparable(path, getPath(state.activeBrief, path))
            !== comparable(path, getPath(starter.brief, path))))
          .map(id => ({ kind: 'brief', control: id, label: controlLabel(id),
            value: controlState(id).text, shape: starter.name || state.activePreset }));
      }

      /* The Advanced values changed from the land shape's own, less those a
         suggestion of the reading already reports. */
      function advancedChoices() {
        const account = lastReading?.account || {};
        const reported = new Set([...(account.used || []), ...(account.yours || [])].flatMap(item =>
          String(item.field || '').startsWith('settings.') ? item.field.slice(9).split('+') : []));
        const shape = starterFor(state.activePreset)?.name || state.activePreset || '';
        const unit = row => (row.unit ? ` ${row.unit}` : '');
        return (context.advancedChanges?.() || []).filter(row => !reported.has(row.name))
          .map(row => ({ kind: 'advanced', name: row.name, label: row.label, shape,
            value: `${row.value}${unit(row)}`, preset: `${row.preset}${unit(row)}` }));
      }

      function renderAccount() {
        const host = doc.getElementById?.('create-build-account');
        if (!host) return;
        const markup = lastReading?.account
          ? Ledger.accountMarkup(lastReading.account, [...keptChoices(), ...advancedChoices()],
            { open: accountOpen ?? undefined }) : '';
        if (markup === lastAccountMarkup) return;
        host.innerHTML = markup;
        lastAccountMarkup = markup;
      }

      /* A choice back to what the land shape starts with: the sheet takes
         the shape's value and the control is no longer the author's. */
      function useStarterValue(id) {
        const starter = starterFor(state.activePreset);
        if (!starter?.brief || !state.activeBrief || !CONTROL_FIELDS[id]) return false;
        CONTROL_FIELDS[id].forEach(path => setPath(state.activeBrief, path, getPath(starter.brief, path)));
        touched.delete(id);
        saveTouched();
        fillForm(state.activeBrief);
        save();
        return true;
      }

      async function onAccountClick(event) {
        const button = event.target?.closest?.('[data-account-apply], [data-account-starter], [data-account-revert]');
        if (!button) return;
        if (button.dataset.accountApply) {
          const cue = actionableCues().find(row => row.field === button.dataset.accountApply);
          if (cue) await applyCueBatch([cue]);
        } else if (button.dataset.accountStarter) {
          useStarterValue(button.dataset.accountStarter);
        } else if (context.revertSetting?.(button.dataset.accountRevert)) {
          scheduleReading();
        }
      }

      function onAccountToggle(event) {
        if (event?.target?.matches?.('[data-account-fold]')) accountOpen = Boolean(event.target.open);
      }

      /* Applying a cue means writing it into the control that owns it —
         never into a hidden shadow of the brief. A brief cue sets its
         select, a planet cue presses its pill, and an Advanced cue writes
         the fields into the settings sheet, where the override count and
         the recipe pick them up exactly as if they had been typed there. */
      async function applyCue(field, value) {
        // A cue is addressed by the control it names. The reading holds the
        // rest of it — which kind of control that is, and for an Advanced
        // cue the several fields it sets.
        let cue=(lastReading?.cues || []).find(row => row.field === field
          && (value === undefined || typeof row.value !== 'string'
            || row.value === value))
          || (value === undefined ? null : { field, value, kind: 'brief' });
        // One suggestion applied on its own may replace a value set by
        // hand, so the fresh reading is searched whole, not only the
        // suggestions Apply all would take.
        if (cue && readingPending()) {
          const key=cueKey(cue);
          cue=(await pendingSuggestions({ all: true })).find(row=>cueKey(row)===key);
        }
        return cue ? (await applyCueBatch([cue]))===1 : false;
      }

      async function applyCueRow(cue, options = {}) {
        if (!cue) return false;
        const field = cue.field;
        if (/^(must_have|prefer)\./.test(String(field))) {
          const control = doc.getElementById?.(String(field).startsWith('prefer.')
            ? 'brief-prefer' : 'brief-must-have');
          if (!control) return false;
          const rules = control.value.split(',').map(rule => rule.trim()).filter(Boolean);
          const replaced = new Set(cue.replace_rules || []);
          control.value = [...new Set([...rules.filter(rule => !replaced.has(rule)),
            cue.rule || cue.label])].join(', ');
        } else if (field === 'topology.archetype') {
          // A silhouette rebuilds the settings baseline, so it is awaited:
          // it may ask the author first, and it may be declined.
          if (await applyArchetype(cue.value, options.live ? { confirmed: true } : {}) === false) return false;
        } else if (cue.kind === 'output' && cue.field === 'outputs.city_maps') {
          const control = doc.getElementById?.('header-city-maps');
          if (!control) return false;
          control.checked = cue.value.generate_city_maps;
          control.dispatchEvent?.(new Event('change', {bubbles:true}));
        } else if (cue.kind === 'planet') {
          if (!context.applyPlanetProfile) return false;
          if (await context.applyPlanetProfile(cue.value)===false) return false;
        } else if (cue.kind === 'setting') {
          if (!context.applySettings) return false;
          const applied=await context.applySettings(cue.value || {});
          if (applied===false || Array.isArray(applied) && !applied.length && Object.keys(cue.value || {}).length) return false;
        } else if (String(field).startsWith('climate_zones.')) {
          if (!addZone(cue.value)) return false;
        } else {
          const control = doc.getElementById?.(cue.control || '');
          if (!control) return false;
          control.value = cue.value;
          // Applied by the author's own hand, so it is theirs to keep; a
          // word applied as it was typed stays the description's.
          if (!options.live) markTouched(cue.control);
        }
        collect(cue.control);
        updateOverrideCount();
        loadCreationChecklist();
        scheduleReading();
        return true;
      }

      /* Order matters here, and only here. Choosing a silhouette or a planet
         reloads the settings baseline for the new preset, which discards
         Advanced changes — so those two go first and the Advanced cues land
         on the sheet that will actually be generated from. Applied in text
         order, an Apply all could silently throw away half of itself
         depending on which sentence the author wrote first. */
      function cueRank(cue) {
        if (cue.kind === 'planet' || cue.field === 'topology.archetype') return 0;
        return cue.kind === 'setting' ? 2 : 1;
      }

      /* The suggestions the reading offers that are not applied yet, read
         against the brief as it is now. A reading still waiting out its
         delay is read at once, so a search started straight after typing
         asks about what was just written. */
      function readingPending() {
        return Boolean(readingTimer) || readingInFlight || (initialized && !lastReading
          && Boolean(doc.getElementById?.('brief-thesis')?.value));
      }

      /* Every suggestion still open: not applied and not dismissed. */
      function actionableCues() {
        return (lastReading?.cues || []).filter(cue => !cue.agrees && !cue.dismissed);
      }

      /* What Apply all, Select all and the search question cover: open
         suggestions that would not replace a value the author set by hand. */
      function unappliedCues() {
        return actionableCues().filter(cue => !cue.overrides);
      }

      async function pendingSuggestions({ all = false } = {}) {
        if (readingPending()) {
          if (readingTimer) cancel(readingTimer);
          readingTimer = null;
          if (!await readThesis()) return [];
        }
        return all ? actionableCues() : unappliedCues();
      }

      async function applyCueBatch(cues) {
        if (applyingCues || !cues.length) return 0;
        applyingCues=true;cueApplyStatus='';syncCueSelection();
        const pending = cues
          .map((cue, index) => ({ cue, index }))
          .sort((a, b) => cueRank(a.cue) - cueRank(b.cue) || a.index - b.index);
        // Each cue is carried by value: the reading is re-read after every
        // apply, so looking them up again mid-loop would race it.
        let applied=0;
        try {
          for (const row of pending) {
            if (!initialized) break;
            if (await applyCueRow(row.cue)) {applied++;selectedCues.delete(cueKey(row.cue));}
          }
          cueApplyStatus={applied,count:pending.length};
          return applied;
        } catch (error) {
          cueApplyStatus={error:true};
          throw error;
        } finally {
          applyingCues=false;syncCueSelection();
        }
      }

      async function applyAllCues() {
        return applyCueBatch(await pendingSuggestions());
      }

      async function applySelectedCues() {
        const pending=await pendingSuggestions({all:true});
        return applyCueBatch(pending.filter(cue=>selectedCues.has(cueKey(cue))));
      }
      async function applyMatchingCues(){
        const filter={...reviewFilter};
        return applyCueBatch((await pendingSuggestions()).filter(cue=>ReviewTools.matches(cue,filter)));
      }

      /* The examples for what is picked: the planet type's own when it is
         not Earth-like, then the geography's. Keyed on the geography alone,
         the ten planet types' examples could never be reached. */
      function exampleTheses() {
        const starters = state.briefStarters || [];
        const archetype = state.activeBrief?.topology?.archetype
          || state.activePreset || 'balanced';
        const profile = context.planetProfile?.() || 'earthlike';
        const planet = profile !== 'earthlike'
          ? starters.find(item => item.planet_profile === profile) : null;
        const geography = starters.find(item => item.id === archetype) || starters[0];
        return [...new Set([planet, geography]
          .map(item => item?.example_thesis).filter(Boolean))];
      }

      /* The next example after the one showing, so pressing again moves
         from the planet's example to the geography's and back. */
      function exampleThesis(current = '') {
        const examples = exampleTheses();
        const index = examples.indexOf(String(current).trim());
        return examples[(index + 1) % examples.length] || '';
      }

      async function useExample(genreText) {
        const thesisNode = doc.getElementById?.('brief-thesis');
        const written = String(thesisNode?.value || '').trim();
        const asked = typeof genreText === 'string';
        const example = asked ? genreText : exampleThesis(written);
        if (!thesisNode || !example) return false;
        // Replacing one example with another loses nothing the author wrote.
        const anExample = (state.briefStarters || [])
          .some(item => item.example_thesis === written);
        if (written && !anExample && !asked) {
          const confirmed = await requestConfirmation({
            eyebrow: 'Your world in a few sentences',
            title: 'Replace what you wrote with the example?',
            description: 'The example is written for the planet type and land '
              + 'shape you have picked. What you have written here will be '
              + 'replaced.',
            confirmLabel: 'Use the example',
          });
          if (!confirmed) return false;
        }
        thesisNode.value = example;
        collect();
        updateOverrideCount();
        loadCreationChecklist();
        // The example's own words arrive applied: it was written for the
        // settings it suggests, so a search straight after it does not ask
        // the author to apply what the app wrote. A suggestion that would
        // replace a value set by hand still waits for the author.
        if (readingTimer) cancel(readingTimer);
        readingTimer = null;
        if (await readThesis()) await applyAllCues();
        return true;
      }

      function onReadingClick(event) {
        const target = event.target;
        if(target?.closest?.('[data-review-filter-reset]')){
          if(!applyingCues){reviewFilter=ReviewTools.filters();if(lastReading)renderReading(doc.getElementById?.('brief-thesis-reading'),lastReading);}
          return;
        }
        if(target?.closest?.('[data-thesis-select-matching]')){selectMatching(true);return;}
        if(target?.closest?.('[data-thesis-clear-matching]')){selectMatching(false);return;}
        const matching=target?.closest?.('[data-thesis-apply-matching]');
        if(matching){trackWork(()=>applyMatchingCues(),{control:matching,notice:false});return;}
        const setup=target?.closest?.('[data-setup-review-setting]');
        if(setup){trackWork(()=>context.reviewSetting?.(setup.dataset.setupReviewSetting),{control:setup,notice:false});return;}
        if (target?.closest?.('[data-thesis-select-all]')) {selectCues();return;}
        if (target?.closest?.('[data-thesis-choose-several]')) {chooseSeveral();return;}
        if (target?.closest?.('[data-thesis-disc]')) {beginDisc();return;}
        const chipRemove=target?.closest?.('[data-thesis-chip-remove]');
        if (chipRemove) {
          trackWork(() => removeLive(lastReading?.cues?.[Number(chipRemove.dataset.thesisChipRemove)]),
            { control: chipRemove, notice: false });
          return;
        }
        const dismiss=target?.closest?.('[data-thesis-dismiss]');
        if (dismiss) {setDismissed(lastReading?.cues?.[Number(dismiss.dataset.thesisDismiss)],true);return;}
        const restore=target?.closest?.('[data-thesis-restore]');
        if (restore) {setDismissed(lastReading?.cues?.[Number(restore.dataset.thesisRestore)],false);return;}
        const echoDismiss=target?.closest?.('[data-thesis-echo-dismiss]');
        if (echoDismiss) {setDismissed(lastReading?.echoes?.[Number(echoDismiss.dataset.thesisEchoDismiss)],true);return;}
        const echoRestore=target?.closest?.('[data-thesis-echo-restore]');
        if (echoRestore) {setDismissed(lastReading?.echoes?.[Number(echoRestore.dataset.thesisEchoRestore)],false);return;}
        if (target?.closest?.('[data-thesis-clear-selection]')) {selectCues(null,false);return;}
        const group=target?.closest?.('[data-thesis-select-group]');
        if (group) {selectCues(group.dataset.thesisSelectGroup);return;}
        const selected=target?.closest?.('[data-thesis-apply-selected]');
        if (selected) {trackWork(()=>applySelectedCues(),{control:selected,notice:false});return;}
        const retry = target?.closest?.('[data-reading-retry]');
        if (retry) {
          trackWork(() => readThesis(), { control: retry, notice: false });
          return;
        }
        if (onKeywordClick(event)) return;
        const cueButton = target?.closest?.('[data-keyword-cue]');
        if (cueButton) {
          showCueKeyword(cueButton);
          return;
        }
        // Applying a silhouette or planet reloads the settings sheet, so the
        // button says it is working; the re-read then redraws the cues.
        const proxy = target?.closest?.('[data-thesis-proxy-apply]');
        if (proxy) {
          if (!proxy.closest('[data-thesis-proxy]')?.querySelector('[data-thesis-proxy-select]')?.checked) return;
          trackWork(async () => {
            // A re-read still waiting out its delay (the description's own
            // change event schedules one) is read now and not left to fire
            // mid-apply, where it would supersede this read.
            if (readingPending()) {
              if (readingTimer) cancel(readingTimer);
              readingTimer = null;
              if (!await readThesis()) return false;
            }
            const offer = (lastReading?.optional_proxies || []).find(cue => cueKey(cue) === proxy.dataset.thesisProxyApply);
            return offer ? (await applyCueBatch([offer])) === 1 : false;
          }, { control: proxy, notice: false });
          return;
        }
        const apply = target?.closest?.('[data-thesis-apply]');
        if (apply) {
          trackWork(() => applyCue(apply.dataset.thesisApply, apply.dataset.thesisValue),
            { control: apply, notice: false });
          return;
        }
        const applyAll = target?.closest?.('[data-thesis-apply-all]');
        if (applyAll) {
          trackWork(() => applyAllCues(), { control: applyAll, notice: false });
          return;
        }
      }

      function onDomesticationChange() {
        markTouched('brief-domestication-hearths');
        collect();
        updateOverrideCount();
        loadCreationChecklist();
      }

      function init() {
        if (initialized) return controller;
        if (!doc.getElementById?.('brief-thesis')) return controller;
        initialized = true;
        listen(doc, 'atlas:preview-settlements', previewSettlements);
        listen(doc.defaultView, 'beforeunload', abortStarterLoad);
        listen(doc.defaultView, 'pagehide', abortStarterLoad);
        positioning.init();
        sizing.init();
        limits.init();
        // A change is the author's own choice, which a new geography keeps.
        CHANGE_FIELDS.forEach(id =>
          listen(doc.getElementById?.(id), 'change', () => {
            markTouched(id);
            collect(id);
          }));
        // Capture text before a silhouette click can replace focused input.
        LIVE_TEXT_FIELDS.forEach(id =>
          listen(doc.getElementById?.(id), 'input', collect));
        // The reading follows the thesis and the controls it is read against.
        CHANGE_FIELDS.forEach(id =>
          listen(doc.getElementById?.(id), 'change', scheduleReading));
        LIVE_TEXT_FIELDS.forEach(id =>
          listen(doc.getElementById?.(id), 'input', scheduleReading));
        listen(doc.getElementById?.('brief-thesis-reading'), 'click', onReadingClick);
        listen(doc, 'click', event => {
          const button = event.target?.closest?.('[data-brief-control], [data-brief-setting]');
          if (!button) return;
          trackWork(() => globalThis.AtlasCreateBriefControls?.follow(doc, button, {
            workspace: doc.defaultView?.AtlasCreateWorkspaceController,
            reviewSetting: context.reviewSetting,
          }), { control: button, notice: false });
        });
        listen(doc.getElementById?.('create-build-account'), 'click', onAccountClick);
        listen(doc.getElementById?.('create-build-account'), 'toggle', onAccountToggle, true);
        listen(doc.getElementById?.('brief-thesis-reading'), 'change', onCueSelection);
        listen(doc.getElementById?.('brief-thesis-reading'), 'input', onReviewFilter);
        listen(doc.getElementById?.('planet-pills'), 'click', event => {
          if (!event.target?.closest?.('[data-profile]')) return;
          markTouched('planet-pills');
          scheduleReading();
        });
        listen(doc.getElementById?.('settings-body'), 'input', scheduleReading);
        listen(doc.getElementById?.('header-city-maps'), 'change', scheduleReading);
        listen(doc.getElementById?.('brief-climate-zones'), 'click', onZonesClick);
        listen(doc.getElementById?.('brief-placed-features'), 'pointerdown', beginPlaceMapPointer);
        listen(doc, 'pointerup', endPlaceMapPointer, true);
        listen(doc, 'pointercancel', endPlaceMapPointer, true);
        listen(doc.getElementById?.('brief-placed-features'), 'click', onPlaceClick);
        listen(doc.getElementById?.('brief-placed-features'), 'change', onPlaceChange);
        listen(doc.getElementById?.('brief-placed-features'), 'focusout', event => {
          // A pointer on the SVG can send focus to the main pane before
          // releasing. Ordinary keyboard focus changes can update now.
          if (placeMapPointer === null && placesRenderPending && event.relatedTarget
              && !event.relatedTarget.closest?.('#brief-placed-features')) renderPlaces();
        });
        listen(doc.getElementById?.('brief-vocabulary'), 'input', filterVocabulary);
        listen(doc.getElementById?.('brief-vocabulary'), 'change', filterVocabulary);
        listen(doc.defaultView, 'atlas:interface-language-changed', () => filterVocabulary({target:{id:'brief-vocabulary-search'}}));
        listen(doc.defaultView, 'atlas:interface-language-changed', () => {
          if(lastReading)renderReading(doc.getElementById?.('brief-thesis-reading'),lastReading);
          else syncCueSelection();
          lastAccountMarkup = null;
          renderAccount();
        });
        listen(doc.defaultView, 'atlas:interface-language-changed', () => positioning.sync(doc.getElementById?.('brief-placed-features')));
        listen(doc.defaultView, 'atlas:interface-language-changed', () => sizing.sync(doc.getElementById?.('brief-placed-features')));
        // Capture: a fold's own toggle event does not bubble to the panel.
        listen(doc.getElementById?.('brief-thesis-reading'), 'toggle',
          onReadingToggle, true);
        listen(doc.getElementById?.('btn-brief-example'), 'click', useExample);
        listen(doc.getElementById?.('btn-brief-vocabulary'), 'click', toggleVocabulary);
        listen(doc.getElementById?.('brief-vocabulary'), 'click', onKeywordClick);
        listen(doc.getElementById?.('btn-brief-limit-vocabulary'), 'click', toggleVocabulary);
        listen(doc.getElementById?.('brief-limit-vocabulary'), 'click', onKeywordClick);
        listen(doc.getElementById?.('brief-domestication-hearths'), 'change',
          onDomesticationChange);
        listen(doc.getElementById?.('btn-generation-adjust'), 'click',
          adjustGeneratedRecipe);
        Object.keys(SHAPE_CHECKS).forEach(id =>
          listen(doc.getElementById?.(id), 'change', onShapeCheck));
        // Typing in Prefer moves the selects that read it.
        listen(doc.getElementById?.('brief-prefer'), 'input', renderShapeChecks);
        listen(doc.getElementById?.('reset-brief-land'), 'click', () => resetLand(false));
        listen(doc.getElementById?.('reset-brief-shape'), 'click', () => resetLand(true));
        renderLandCoverage();
        renderShapeChecks();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        if (readingTimer) cancel(readingTimer);
        readingTimer = null;
        readingVersion += 1;
        readingInFlight = false;
        // The next controller paints into a panel it has never painted into.
        lastMarkup = null;
        lastAccountMarkup = null;
        initialized = false;
        selectedCues.clear();
        selectedProxies.clear();
        liveApplied.clear();
        liveAttempts.clear();
        limits.dispose();
        positioning.dispose();
        sizing.dispose();
        placesRenderPending = false;
        placeMapPointer = null;
        if (placePointerRelease !== null) cancel(placePointerRelease);
        placePointerRelease = null;
        abortStarterLoad();
        while (listeners.length) {
          const listener = listeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init,
        readThesis,
        refreshReading: scheduleReading,
        settingsChanged: () => {
          if (!liveRunning && readSettings !== null && settingsKey() !== readSettings) scheduleReading();
        },
        applyCue,
        applyAllCues,
        applySelectedCues,
        selectCues,
        readingPending,
        unappliedCues,
        actionableCues,
        dismissCue: (cue, dismissed = true) => setDismissed(cue, dismissed),
        removeLive,
        settled,
        liveBusy: () => liveRunning,
        liveApplied: () => [...liveApplied.values()].map(record => record.cue),
        renderAccount,
        keptChoices,
        useStarterValue,
        pendingSuggestions,
        useExample,
        dispose,
        load,
        applyStarter,
        applyPlanetStarter,
        restoreVariation(before) {
          fillForm(before.activeBrief);
          setTouched(new Set(before.touched));
          clearSwitchNote();
          collect();
          scheduleReading();
        },
        fill,
        releaseLandCoverage,
        syncFamilyRange,
        collect,
        save,
        removePlaces,
        renderGroupSummaries,
        state: () => ({
          activeBrief: copy(state.activeBrief),
          starters: copy(state.briefStarters || []),
          saveFailed: Boolean(state.briefSaveFailed),
          touched: [...touched],
          lastSwitch: copy(lastSwitch),
        }),
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, LAND_BANDS, landBand, collectRules, cueKey, CONTROL_FIELDS };
  }));

/* Portable installation preferences. Only fields owned by the preference
   store, the Create defaults controls, and three performance fields travel. */
(function attach(root, factory) {
  'use strict';
  const settings = typeof module !== 'undefined' && module.exports
    ? require('./app-settings.js') : root.AtlasAppSettings;
  const api = factory(settings);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorkspaceProfiles = api;
  if (root.document) root.document.addEventListener('DOMContentLoaded', () => api.mount(root), { once: true });
}(typeof globalThis !== 'undefined' ? globalThis : this, function (settings) {
  'use strict';
  const KIND = 'CartoVox profile';
  const VERSION = 1;
  const MAX_BYTES = 512 * 1024;
  const PERFORMANCE = ['build_cores', 'build_priority', 'memory_allowance_gb'];
  const STARTERS = [
    ['lightweight', 'Lightweight laptop'], ['novelist', 'Novelist'], ['gm', 'Game master'],
    ['cartographer', 'Cartographer'], ['everything', 'Everything'],
  ];
  const FIELD_LABELS = {
    theme: 'Theme', language: 'Interface language', density: 'Interface density', textScale: 'Text size',
    motion: 'Motion', units: 'Units', explanations: 'Explanations', ringworldLoop: 'Seamless loop',
    startup: 'Startup destination', rememberWorkspaceTabs: 'Remember workspace tabs',
    surface: 'Tools shown', focus: 'Workspace focus', titleScreen: 'Start with the title screen',
    titleSounds: 'Title screen sounds', sounds: 'All sounds', undoDepth: 'Undo steps',
    writingSave: 'Writing saves', mapDetail: 'Map detail', customise: 'Customise',
    candidateResultsFolded: 'Candidates', build_cores: 'Cores a build may use',
    build_priority: 'Build priority', memory_allowance_gb: 'Memory allowance',
  };
  const WORDS = {
    everything: 'Everything', essentials: 'Essentials', novelist: 'Novelist', gm: 'Game master',
    cartographer: 'Cartographer', worldbuilder: 'Worldbuilder', system: 'Follow system',
    normal: 'Normal', background: 'Background', standard: 'Standard', light: 'Fewer',
    deep: 'Many more', auto: 'Automatic', original: 'The saved picture', sharpest: 'Sharpest',
    typing: 'While you type', pause: 'When you pause', minute: 'Once a minute',
    library: 'Library', create: 'Create', resume: 'Resume last', metric: 'Metric', imperial: 'Imperial',
    comfortable: 'Comfortable', compact: 'Compact', 'atlas-light': 'Atlas Day', 'atlas-dark': 'Atlas Dark',
    'cartovox-dark': 'Delta Dark', 'parchment-light': 'Delta Light',
    reduced: 'Reduced motion', always: 'Always', folded: 'Folded',
  };
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match);
  const object = value => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
  const own = (value, key) => Object.prototype.hasOwnProperty.call(value, key);

  function allow(schema, raw) {
    if (!object(raw)) return {};
    const projected = {};
    for (const [key, fallback] of Object.entries(schema || {})) {
      if (!own(raw, key)) continue;
      const value = raw[key];
      if (object(fallback)) projected[key] = allow(fallback, value);
      else if (Array.isArray(fallback)) {
        if (Array.isArray(value)) projected[key] = value.filter(item =>
          ['number', 'string', 'boolean'].includes(typeof item)).slice(0, 1000);
      } else if (typeof value !== 'object' || value === null) projected[key] = value;
    }
    return projected;
  }

  function preferences(raw) {
    const schema = settings.defaults();
    const projected = {};
    for (const section of ['appearance', 'workspace', 'creation']) {
      if (!object(raw?.[section]) || !object(schema[section])) continue;
      projected[section] = allow(schema[section], raw[section]);
    }
    // The registry owns this nested shape and validates its ids and values.
    if (projected.workspace && own(raw.workspace, 'customise')) {
      projected.workspace.customise = raw.workspace.customise;
    }
    const cleaned = settings.normalize(projected);
    for (const [section, fields] of Object.entries(projected)) {
      projected[section] = Object.fromEntries(Object.keys(fields)
        .filter(key => own(cleaned[section] || {}, key)).map(key => [key, cleaned[section][key]]));
    }
    if (object(raw?.defaults)) projected.defaults = settings.normalizeDefaults(raw.defaults);
    return projected;
  }

  function performance(raw, machine = {}) {
    const clean = {};
    if (!object(raw)) return clean;
    const {build_cores: cores, build_priority: priority, memory_allowance_gb: memory} = raw;
    if (cores === null || Number.isInteger(cores) && cores >= 1 && cores <= 4096) {
      if (!machine.cores_override) clean.build_cores = cores === null ? null : Math.min(cores, machine.processors || 4096);
    }
    if (priority === 'normal' || priority === 'background') clean.build_priority = priority;
    if (memory === null || Number.isInteger(memory) && memory >= 4 && memory <= 4096) {
      const maximum = Math.floor(machine.installed_gb || 4096);
      clean.memory_allowance_gb = memory === null || maximum < 4 ? null : Math.min(memory, maximum);
    }
    return clean;
  }

  function nameOf(value) {
    return typeof value === 'string' ? value.replace(/[\x00-\x1f\x7f/\\]/g, '').trim().slice(0, 60) : '';
  }

  function create(name, values, machine, creation = {}) {
    const record = { schema_version: VERSION, kind: KIND, name: nameOf(name),
      preferences: preferences(values), performance: performance(machine) };
    if (Object.keys(creation).length && !record.preferences.creation) record.preferences.creation = creation;
    return record;
  }

  function parse(file, normaliseCreation = () => ({})) {
    if (!object(file) || file.kind !== KIND || file.schema_version !== VERSION || !object(file.preferences)) {
      return null;
    }
    return create(file.name, file.preferences, file.performance, normaliseCreation(file.preferences.creation));
  }

  function starter(id, machine, creation = {}) {
    const label = STARTERS.find(([key]) => key === id)?.[1];
    if (!label) return null;
    const values = settings.defaults();
    const system = { build_cores: null, build_priority: 'normal', memory_allowance_gb: null };
    if (id === 'lightweight') {
      Object.assign(values.workspace, { surface: 'essentials', undoDepth: 'light', mapDetail: 'original' });
      system.build_cores = Math.max(1, Math.floor((machine?.processors || 2) / 2));
      system.build_priority = 'background';
    } else if (id !== 'everything') values.workspace.focus = id;
    delete values.defaults;
    return create(t(label), values, machine ? system : {}, creation);
  }

  function same(a, b) {
    if (Object.is(a, b)) return true;
    if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((item, i) => same(item, b[i]));
    return object(a) && object(b) && Object.keys(a).length === Object.keys(b).length
      && Object.keys(a).every(key => own(b, key) && same(a[key], b[key]));
  }

  function describe(value) {
    if (value === null) return t('Automatic');
    if (typeof value === 'boolean') return t(value ? 'On' : 'Off');
    if (typeof value === 'number') return String(value);
    if (typeof value === 'string') return t(WORDS[value] || settings.WORKSPACE_FOCUS_PAIRS[value] || value);
    return t('Custom choices');
  }

  function mount(win) {
    const doc = win.document;
    const dialog = doc.getElementById('profile-confirm');
    const titleMenu = doc.getElementById('title-profiles');
    if (!dialog || !titleMenu) return;
    const changes = doc.getElementById('profile-changes');
    const confirm = doc.getElementById('profile-apply');
    const heading = doc.getElementById('profile-confirm-title');
    const message = doc.getElementById('profile-confirm-status');
    const settingsStore = () => win.atlasAppSettings;
    const isDesktop = () => Boolean(win.pywebview?.api);
    const importStatus = text => {
      const out = doc.getElementById('profile-status');
      if (out) out.textContent = text;
    };
    let pending = null, busy = false;

    function recent() {
      const records = settingsStore()?.get()?.workspace?.recentProfiles;
      return Array.isArray(records) ? records.slice(0, 3)
        .map(row => parse(row, settingsStore()?.normaliseProfileCreation)).filter(Boolean) : [];
    }

    function remember(profile) {
      const list = recent().filter(row => row.name !== profile.name);
      settingsStore().set({workspace: {recentProfiles: [profile, ...list].slice(0, 3)}});
    }

    function textList(target, rows) {
      target.replaceChildren(...rows.map(text => {
        const item = doc.createElement('li');
        item.textContent = text;
        return item;
      }));
    }

    function choices() {
      const menu = titleMenu.querySelector('div');
      const rows = [...STARTERS.map(([id, label]) => [`starter:${id}`, t(label)]),
        ...recent().map((profile, index) => [`recent:${index}`, profile.name || t('Imported profile')])];
      menu.replaceChildren(...rows.map(([id, label]) => {
        const button = doc.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-ghost btn-sm';
        button.dataset.profileChoice = id;
        button.textContent = label;
        return button;
      }));
    }

    async function machineState() {
      if (!isDesktop()) return null;
      const response = await win.fetch('/api/performance', { cache: 'no-store' });
      if (!response.ok) throw Error(t('The build settings could not be read'));
      return response.json();
    }

    const comparison = (label, before, after) => t('{setting} · {before} → {after}', {
      setting: t(label), before: describe(before), after: describe(after),
    });

    function review(profile, machine, imported) {
      if (dialog.open || !settingsStore()) return;
      const store = settingsStore();
      const current = store.get();
      const creation = profile.preferences.creation;
      if (creation && !settings.defaults().creation) current.creation = store.readProfileCreation();
      const after = performance(profile.performance, machine || {});
      const performancePatch = machine ? Object.fromEntries(PERFORMANCE.filter(
        key => own(after, key) && !same(machine[key], after[key])).map(key => [key, after[key]])) : {};
      const rows = [];
      for (const [section, fields] of Object.entries(profile.preferences)) {
        const keys = Object.keys(fields).filter(key => !same(current[section]?.[key], fields[key]));
        if (section === 'defaults') {
          const rowsChanged = settings.defaultRows(fields).filter(row => keys.includes(row.group));
          if (rowsChanged.length) rows.push(t('Your defaults'));
          const before = settings.defaultRows(current.defaults);
          for (const row of rowsChanged) rows.push(comparison(row.label,
            before.find(old => old.group === row.group && old.label === row.label)?.value ?? null, row.value));
        } else if (keys.length && section === 'creation') {
          const { GENERATION_BINDINGS, GENERATION_DEFAULTS, boundSource } = settings.surfaceParts;
          for (const key of keys) {
            const source = boundSource(doc, GENERATION_BINDINGS[key]);
            const names = doc.querySelector(`#app-settings select[name="${key}"]`) || source;
            const label = value => {
              const option = [...(names?.options || [])].find(item => item.value === value);
              return option?.textContent.trim() || (key === 'gen-tier' && typeof value === 'string'
                ? t(value[0].toUpperCase() + value.slice(1)) : value);
            };
            rows.push(comparison(GENERATION_DEFAULTS[key][1], label(current.creation[key]), label(fields[key])));
          }
        } else {
          for (const key of keys.filter(key => key !== 'customise')) rows.push(comparison(FIELD_LABELS[key], current[section]?.[key], fields[key]));
        }
        if (keys.includes('customise')) {
          const counts = (choices = {}) => t('Customise · {visibility} visibility choices, {pins} pins, {views} first views', {
            visibility: Object.keys(choices.visibility || {}).length, pins: choices.pins?.length || 0,
            views: Object.keys(choices.firstViews || {}).length,
          });
          rows.push(`${counts(current[section].customise)} → ${counts(fields.customise)}`);
        }
      }
      rows.push(...Object.entries(performancePatch).map(([key, value]) => comparison(FIELD_LABELS[key], machine[key], value)));
      if (!machine && Object.keys(profile.performance).length) rows.push(t('Build settings apply in the desktop app.'));
      if (!rows.length) rows.push(t('This profile matches your settings.'));
      textList(changes, rows);
      heading.textContent = t('Apply {profile}?', { profile: profile.name || t('Imported profile') });
      message.textContent = '';
      pending = {profile, imported, performancePatch};
      titleMenu.open = false;
      dialog.showModal();
    }

    async function prepare(source, id) {
      if (busy || dialog.open || !settingsStore()) return;
      busy = true;
      try {
        const machine = await machineState();
        if (source === 'starter') {
          review(starter(id, machine, settingsStore().defaultProfileCreation()), machine, false);
        } else if (source === 'recent') {
          const profile = recent()[Number(id)];
          if (profile) review(profile, machine, false);
        } else if (source === 'import') {
          if (!id || id.size > MAX_BYTES) throw Error(t('Choose a CartoVox profile file under 512 KB.'));
          let profile;
          try { profile = parse(JSON.parse(await id.text()), settingsStore().normaliseProfileCreation); }
          catch (_error) { /* The import message below covers malformed JSON. */ }
          if (!profile) throw Error(t('Choose a valid CartoVox profile file.'));
          if (!profile.name) profile.name = nameOf(id.name.replace(/\.cvxprofile$/i, ''));
          review(profile, machine, true);
        } else if (source === 'export') {
          const label = t('My CartoVox profile');
          const profile = create(label, settingsStore().get(), machine, settingsStore().readProfileCreation());
          const url = win.URL.createObjectURL(new win.Blob([JSON.stringify(profile, null, 2) + '\n'],
            { type: 'application/json' }));
          const link = doc.createElement('a');
          link.href = url;
          link.download = 'CartoVox.cvxprofile';
          link.click();
          win.setTimeout(() => win.URL.revokeObjectURL(url), 1000);
        }
      } catch (error) {
        const failure = error.message || t('The profile could not be read.');
        importStatus(failure);
        // Export can also start in the reset review, outside Customise.
        const status = doc.getElementById('app-settings-status');
        if (source === 'export' && status) status.textContent = failure;
        doc.getElementById('title-profile-status').textContent = failure;
      } finally { busy = false; }
    }

    confirm.addEventListener('click', async () => {
      if (!pending || busy) return;
      const {profile, imported, performancePatch} = pending;
      busy = true;
      confirm.disabled = true;
      try {
        if (Object.keys(performancePatch).length && isDesktop()) {
          const response = await win.fetch('/api/performance', { method: 'POST',
            headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(performancePatch) });
          if (!response.ok) throw Error(t('The profile’s build settings could not be saved.'));
          win.dispatchEvent(new win.CustomEvent('cartovox:performance-changed', { detail: await response.json() }));
        }
        const store = settingsStore();
        store.set(profile.preferences);
        if (profile.preferences.creation && !settings.defaults().creation) store.applyProfileCreation(profile.preferences.creation);
        if (imported) remember(profile);
        importStatus(t('Profile applied'));
        doc.getElementById('title-profile-status').textContent = t('Profile applied');
        dialog.close();
      } catch (error) {
        message.textContent = error.message;
      } finally { confirm.disabled = false; busy = false; }
    });
    dialog.addEventListener('close', () => { pending = null; });
    dialog.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
    dialog.querySelector('[data-profile-cancel]').addEventListener('click', () => { if (!busy) dialog.close(); });
    titleMenu.addEventListener('toggle', () => { if (titleMenu.open) choices(); });
    doc.addEventListener('click', event => {
      const trigger = event.target.closest('[data-profile-action], [data-profile-choice]');
      if (!trigger) return;
      const action = trigger.dataset.profileAction;
      if (action === 'import') doc.getElementById('profile-file')?.click();
      else if (action === 'export') prepare('export');
      else if (action === 'reset') prepare('starter', 'everything');
      else if (trigger.dataset.profileChoice) prepare(...trigger.dataset.profileChoice.split(':'));
    });
    doc.addEventListener('change', event => {
      if (event.target.id !== 'profile-file') return;
      prepare('import', event.target.files[0]);
      event.target.value = '';
    });

    // When the title screen is up its arrow keys belong to the main menu.
    // A modal review owns its own keyboard events.
    dialog.addEventListener('keydown', event => event.stopPropagation());
  }

  return { KIND, VERSION, create, parse, preferences, performance, starter, mount };
}));

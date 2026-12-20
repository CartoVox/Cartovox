/* Workspace visibility and shortcuts are installation preferences. The map
   catalogue supplies map rows per world, and the registry owns other rows. */
(function attach(root, factory) {
  'use strict';
  const registry = typeof module !== 'undefined' && module.exports
    ? require('./surface-registry.js') : root.AtlasSurfaceRegistry;
  const api = factory(registry);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSurfaceCustomise = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (registry) {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => values[name] ?? match);

  // Each workspace retains a route back to its basic task.
  const REQUIRED_VIEWS = new Set(['archive', 'discover', 'make', 'explorer', 'studio', 'chronicle']);
  const CHILD_VIEWS = new Set(['gallery', 'region-project', 'settlement', 'tabletop', 'empire']);
  const REQUIRED_PANELS = new Set(['map-dock', 'map-viewport', 'world-task-rail']);
  const PRESETS = [
    ['essentials', 'Essentials'], ['everything', 'Everything'],
    ['novelist', 'Novelist'], ['gm', 'Game master'],
    ['cartographer', 'Cartographer'], ['worldbuilder', 'Worldbuilder'],
  ];

  function entry(id) {
    if (/^map:[a-zA-Z0-9_-]{1,120}$/.test(id)) {
      return { id, key: id.slice(4), kind: 'map', parent: 'maps:catalogue', needs: [] };
    }
    return registry.get(id);
  }

  function workspaceOf(row) {
    while (row && row.kind !== 'workspace') row = registry.get(row.parent);
    return row?.key || null;
  }

  function canHide(row) {
    if (!row) return false;
    if (['tool', 'export', 'codex', 'map'].includes(row.kind)) return true;
    if (row.kind === 'view') return !REQUIRED_VIEWS.has(row.key) && !CHILD_VIEWS.has(row.key);
    if (row.kind === 'panel') return Boolean(row.element) && !REQUIRED_PANELS.has(row.key);
    if (row.kind === 'setting') return !['customise', 'desktop-support'].includes(row.key);
    return row.kind === 'create' && Boolean(row.element?.startsWith('btn-'));
  }

  function canPin(row) {
    return row && row.kind !== 'setting' && (canHide(row) || row.kind === 'view');
  }

  function pairs(value, test) {
    const input = value && typeof value === 'object' && !Array.isArray(value) ? value : {};
    return Object.fromEntries(Object.entries(input).filter(([key, item]) => test(key, item)));
  }

  function normalise(value) {
    const visibility = pairs(value?.visibility, (id, visible) => typeof visible === 'boolean' && canHide(entry(id)));
    const pins = Array.isArray(value?.pins) ? [...new Set(value.pins)].filter(
      id => typeof id === 'string' && canPin(entry(id)) && visibility[id] !== false) : [];
    const firstViews = pairs(value?.firstViews, (workspace, key) => {
      const row = registry.get(`view:${key}`);
      return Boolean(row && row.parent === `workspace:${workspace}` && visibility[row.id] !== false);
    });
    return { visibility, pins, firstViews };
  }

  function hidden(row, surface, profile) {
    if (!row) return false;
    const override = profile?.visibility?.[row.id];
    if (typeof override === 'boolean') return !override;
    if (surface !== 'essentials') return false;
    return row.kind === 'map' ? !registry.ESSENTIAL_MAPS.includes(row.key) : row.essentials === false;
  }

  function mapRows(maps) {
    return (maps || []).filter(view => entry(`map:${view.id}`)).map(view => ({
      ...entry(`map:${view.id}`), label: view.title || view.id,
    }));
  }

  function mount({ doc, controller, maps }) {
    const panel = doc.getElementById('settings-panel-customise');
    const scope = doc.getElementById('customise-workspace');
    const preset = doc.getElementById('customise-preset');
    const body = doc.getElementById('customise-surfaces');
    const note = doc.getElementById('customise-status');
    const first = doc.getElementById('customise-first-view');
    const firstField = first?.closest('.settings-field');
    if (!panel || !scope || !preset || !body || !first || !firstField) return null;
    const workspaces = registry.ofKind('workspace');
    const groups = {
      view: 'Workspace sections', mode: 'Map modes', panel: 'Panels', tool: 'Tools',
      export: 'Exports', maps: 'Maps', map: 'Maps', codex: 'Compendium',
      setting: 'Settings sections', create: 'Create',
    };

    function el(tag, text) {
      const node = doc.createElement(tag);
      if (text) node.textContent = text;
      return node;
    }

    function option(label, value, disabled = false) {
      const node = el('option', label);
      node.value = value;
      node.disabled = disabled;
      return node;
    }

    function checkbox(row, operation, checked) {
      const label = t(operation === 'pin' ? 'Pin' : 'Show');
      const holder = el('label');
      const input = el('input');
      input.type = 'checkbox';
      input.dataset[operation === 'pin' ? 'customisePin' : 'customiseShow'] = row.id;
      input.checked = checked;
      const key = operation === 'pin' ? 'Pin {tool}' : 'Show {tool}';
      input.setAttribute('aria-label', t(key, { tool: t(row.label) }));
      holder.dataset.tip = operation === 'pin'
        ? t('Keep {name} visible and add a shortcut to this workspace.', { name: t(row.label) })
        : t('Choose whether {name} appears in this workspace.', { name: t(row.label) });
      holder.append(input, el('span', label));
      return holder;
    }

    let opened = new Set(['view', 'tool']);
    function render() {
      const preferences = controller.get().workspace;
      const profile = normalise(preferences.customise);
      const selected = scope.value || 'world';
      const selection = [...workspaces.map(row => option(t(row.label), row.key)), option(t('App settings'), 'settings')];
      scope.replaceChildren(...selection);
      scope.value = selected;
      const pending = preset.value || (preferences.focus === 'everything' ? preferences.surface : preferences.focus);
      preset.replaceChildren(...PRESETS.map(([id, name]) => option(t(name), id)));
      preset.value = PRESETS.some(([id]) => id === pending) ? pending : preferences.surface;
      const settings = selected === 'settings';
      const views = settings ? [] : registry.children(`workspace:${selected}`);
      firstField.hidden = views.length <= 1;
      first.replaceChildren(option(t('Use workspace defaults'), ''), ...views.map(row =>
        option(t(row.label), row.key, hidden(row, preferences.surface, profile))));
      first.value = profile.firstViews[selected] || '';

      const rows = settings ? registry.ofKind('setting')
        : registry.ENTRIES.filter(row => row.kind !== 'workspace' && workspaceOf(row) === selected);
      if (selected === 'world') rows.push(...mapRows(maps()));
      const seen = new Set();
      const sections = [];
      for (const row of rows) {
        const kind = row.kind === 'map' ? 'maps' : row.kind;
        if (seen.has(kind)) continue;
        seen.add(kind);
        const section = el('details');
        section.className = 'customise-group';
        section.dataset.customiseGroup = kind;
        section.open = opened.has(kind);
        section.append(el('summary', t(groups[kind])));
        const list = el('ul');
        for (const child of rows.filter(item => (item.kind === 'map' ? 'maps' : item.kind) === kind)) {
          if (child.kind === 'maps') continue;
          const line = el('li');
          const name = el('span', t(child.label));
          const controls = el('div');
          controls.className = 'customise-row-controls';
          if (canHide(child)) controls.append(checkbox(child, 'show', !hidden(child, preferences.surface, profile)));
          if (canPin(child)) controls.append(checkbox(child, 'pin', profile.pins.includes(child.id)));
          line.append(name, controls);
          list.append(line);
        }
        if (!list.children.length && kind === 'maps') {
          section.append(el('p', t('Open a world to customise its map list.')));
        } else section.append(list);
        sections.push(section);
      }
      body.replaceChildren(...sections);
    }

    function save(profile, updates = {}) {
      opened = new Set([...body.querySelectorAll('details[open]')].map(node => node.dataset.customiseGroup));
      const active = doc.activeElement;
      const activeId = active?.dataset.customisePin || active?.dataset.customiseShow;
      const key = active?.dataset.customisePin ? 'pin' : 'show';
      controller.set({ workspace: { ...updates, customise: normalise(profile) } });
      render();
      if (activeId) [...body.querySelectorAll(`[data-customise-${key}]`)].find(
        input => input.dataset[key === 'pin' ? 'customisePin' : 'customiseShow'] === activeId)?.focus();
      if (note) note.textContent = t('Saved automatically');
    }

    panel.addEventListener('change', event => {
      const input = event.target;
      if (input === scope) {
        opened = new Set(['view', 'tool', 'setting']);
        render();
        return;
      }
      const profile = normalise(controller.get().workspace.customise);
      if (input === first) profile.firstViews[scope.value] = first.value;
      else if (input.dataset.customiseShow) profile.visibility[input.dataset.customiseShow] = input.checked;
      else if (input.dataset.customisePin) {
        const id = input.dataset.customisePin;
        profile.pins = profile.pins.filter(pin => pin !== id);
        if (input.checked) {
          profile.pins.push(id);
          profile.visibility[id] = true;
        }
      } else return;
      save(profile);
    });
    panel.addEventListener('click', async event => {
      // The map's own layout (ui-layout-editor.js): rearranged on the map
      // itself, so Settings closes first.
      const arrange = event.target.closest('[data-customise-arrange], [data-customise-arrange-reset]');
      if (arrange) {
        const layout = globalThis.AtlasWorkspaceLayout;
        const said = doc.getElementById('arrange-status');
        if (arrange.hasAttribute('data-customise-arrange-reset')) {
          layout?.reset();
          if (said) said.textContent = t('Default layout restored.');
          return;
        }
        if (!layout?.ready()) {
          if (said) said.textContent = t('Open a world to rearrange its map workspace.');
          return;
        }
        if (said) said.textContent = '';
        doc.querySelector('#app-settings [data-app-settings-close]')?.click();
        await layout.start();
        return;
      }
      const button = event.target.closest('[data-customise-preset], [data-customise-reset]');
      if (!button) return;
      const value = button.hasAttribute('data-customise-reset') ? 'everything' : preset.value;
      preset.value = value;
      save({}, { surface: value === 'essentials' ? value : 'everything',
        focus: value === 'essentials' ? 'everything' : value });
    });
    return { render };
  }

  return { normalise, hidden, entry, workspaceOf, canHide, canPin, mapRows, mount };
}));

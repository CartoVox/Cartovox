/*
 * The App settings dialog: everything it does once its markup is in the page.
 *
 * The preferences themselves (app-settings.js) are read before first paint.
 * This half arrives with the dialog's markup, as the `settings` workspace
 * group, the first time Settings opens (`mountLazySurface` there), so the
 * Library paints without it. `AtlasAppSettings.mountSurface` stays the one
 * entry point; it hands a present dialog to `mount` below.
 */
(function (root, factory) {
  'use strict';
  const settings = typeof module !== 'undefined' && module.exports
    ? require('./app-settings.js') : root.AtlasAppSettings;
  const api = Object.freeze(factory(settings));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAppSettingsSurface = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (settings) {
  'use strict';
  const {
    CHANGE_EVENT, CUSTOM_THEME_SCHEMA, CUSTOM_THEME_TOKENS, DEFAULT_GROUPS, MAX_THEME_BYTES,
    PICKER_PRESETS, cleanThemeName, colorScheme, defaultRows, hexToHsl, hslToHex,
    parseHex, readCustomThemes, resolveTheme, themeProperties, validateTheme, writeCustomThemes,
  } = settings;
  const {GENERATION_BINDINGS, GENERATION_DEFAULTS, boundSource, customiseModel} = settings.surfaceParts;

  function mount(context, controller, lazyManaged, dialog) {
    const doc = context.document;
    const backdrop = doc.getElementById('app-settings-backdrop');
    const status = doc.getElementById('app-settings-status');
    // `install()` has its own handle; this one is the surface's, resolved the
    // same guarded way so a blocked store is a missing store, not a throw.
    const storage = (() => {
      try { return context.localStorage; } catch (_error) { return null; }
    })();
    let lastLauncher = null;
    const releaseNotes = context.AtlasReleaseNotes?.mount(context);

    const launchers = () =>
      Array.from(doc.querySelectorAll('[data-app-settings-launcher]'));
    const focusable = () => Array.from(dialog.querySelectorAll(
      'button, input, select, textarea, a[href], [tabindex]:not([tabindex="-1"])'
    )).filter(node => !node.disabled && node.getClientRects().length);

    function say(message) {
      if (!status) return;
      const unsaved = controller.hasUnsavedChanges?.();
      status.classList.toggle('is-error', Boolean(unsaved));
      status.textContent = unsaved ? t('Changes apply here but could not be saved. Check local storage and try again.') : message;
    }
    // A message in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => context.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* Generation defaults are not copied here. They live in the Create header
       controls, with `cartovox.generationOptions` as their mirror, and this
       section drives those same elements — so there is exactly one owner and
       the Create popover updates as a consequence rather than as a second
       write. `GENERATION_BINDINGS` maps a settings input to the control it
       stands in for. */
    function syncGenerationControls() {
      Object.entries(GENERATION_BINDINGS).forEach(([name, spec]) => {
        const here = dialog.querySelector(`[name="${name}"]`);
        const source = boundSource(doc, spec);
        if (!here) return;
        if (!source) { here.disabled = true; return; }
        if (source.type === 'checkbox') here.checked = source.checked;
        else here.value = source.value;
      });
      const cost = doc.getElementById('settings-generation-cost');
      const atlas = doc.getElementById('header-atlas');
      if (cost) {
        const estimate = doc.getElementById('create-build-time')?.textContent.trim();
        cost.textContent = estimate || (atlas && atlas.checked
          ? t('The atlas is the slowest stage: often 20+ minutes.')
          : t('Plates can be added later without re-simulating.'));
      }
    }

    /* Move one of Create's controls the way the author would, so Create's
       own change handler saves its record (cartovox.generationOptions). */
    function setGenerationControl(name, value) {
      const source = boundSource(doc, GENERATION_BINDINGS[name] || '');
      if (!source) return;
      const changed = source.type === 'checkbox'
        ? source.checked !== value : source.value !== value;
      if (!changed) return;
      if (source.type === 'checkbox') source.checked = value;
      else source.value = value;
      source.dispatchEvent(new context.Event('change', { bubbles: true }));
    }

    /* Your defaults (M3): Create's choices that differ from its own, then
       the saved vector map and map look defaults, each with a Forget. */
    function yourDefaultRows() {
      const rows = [];
      Object.entries(GENERATION_DEFAULTS).forEach(([name, [builtIn, label]]) => {
        const here = dialog.querySelector(`[name="${name}"]`);
        const source = boundSource(doc, GENERATION_BINDINGS[name]);
        if (!here || !source) return;
        const value = source.type === 'checkbox' ? source.checked : source.value;
        if (value === builtIn || value === '') return;
        const option = here.selectedOptions?.[0];
        const shown = typeof value === 'boolean' ? t(value ? 'On' : 'Off')
          : option?.title || option?.dataset.tip || option?.textContent.trim() || value;
        rows.push({ forget: `create:${name}`, label: t(label), value: shown });
      });
      defaultRows(controller.get().defaults).forEach(row => {
        const sheet = row.sheet ? t('{width} x {height} {unit}', { width: row.sheet.width,
          height: row.sheet.height, unit: row.sheet.unit === 'mm' ? t('mm') : t('in|length') }) : '';
        rows.push({ forget: `${row.group}:${row.keys.join(',')}`, label: t(row.label),
          value: sheet ? `${t(row.value)}, ${sheet}` : t(row.value) });
      });
      return rows;
    }

    function renderYourDefaults() {
      const list = doc.getElementById('settings-your-defaults-list');
      if (!list) return;
      const rows = yourDefaultRows();
      list.replaceChildren(...rows.map(row => {
        const item = doc.createElement('li');
        const text = doc.createElement('span');
        text.textContent = t('{label}: {value}', { label: row.label, value: row.value });
        const forget = doc.createElement('button');
        forget.type = 'button';
        forget.className = 'text-btn';
        forget.dataset.forgetDefault = row.forget;
        forget.dataset.tip = t('Stop using the remembered choice for {name} in future projects.', {name: row.label});
        forget.textContent = t('Forget');
        forget.setAttribute('aria-label', t('Forget {choice}', { choice: row.label }));
        item.append(text, forget);
        return item;
      }));
      const empty = doc.getElementById('settings-your-defaults-empty');
      if (empty) empty.hidden = rows.length > 0;
    }

    function forgetDefault(spec) {
      const [group, keys] = String(spec || '').split(':');
      if (group === 'create') {
        const builtIn = GENERATION_DEFAULTS[keys]?.[0];
        if (builtIn !== undefined) setGenerationControl(keys, builtIn);
        syncGenerationControls();
      } else if (DEFAULT_GROUPS[group]) {
        const saved = Object.assign({}, controller.get().defaults[group]);
        keys.split(',').forEach(key => { delete saved[key]; });
        controller.set({ defaults: { [group]: saved } });
      }
      renderYourDefaults();
    }

    // Restore defaults on the block: the saved defaults, and Create's
    // listed choices back to Create's own.
    function restoreYourDefaults() {
      controller.resetSection('defaults');
      Object.entries(GENERATION_DEFAULTS).forEach(([name, [builtIn]]) => {
        setGenerationControl(name, builtIn);
      });
      syncGenerationControls();
      renderYourDefaults();
    }

    /* About: what is running, and where it came from.
       `get_app_info()` is a native bridge method, so in an ordinary browser it
       does not exist. Version is not a native capability though — it is just a
       constant — so `/api/app-info` supplies it and only the genuinely native
       facts degrade. */
    let appInfo = null;

    /* The installed shell announces its own details once the native bridge has
       answered; until then, and always in a browser, the version comes from
       the server route. */
    let nativeInfo = doc.getElementById('app-settings-host')?.settingsDesktopInfo || null;
    context.addEventListener?.('atlas:desktop-info', event => {
      nativeInfo = event.detail || null;
      loadAppInfo();
    });
    context.addEventListener?.('atlas:interface-language-changed', () => {
      if (isOpen()) syncControls();
      else syncRenderer();
      if (appInfo) renderAbout();
    });

    async function loadAppInfo() {
      const native = nativeInfo;
      if (native && native.version) {
        appInfo = Object.assign({ mode: native.packaged
          ? 'Installed app' : 'Running from source' }, native);
      } else {
        try {
          const response = await context.fetch('/api/app-info');
          const data = await response.json();
          if (nativeInfo?.version) return loadAppInfo();
          appInfo = { name: data.name, version: data.version, release: data.release,
            mode: 'Browser', climate_kernel: data.climate_kernel };
        } catch (_error) {
          if (nativeInfo?.version) return loadAppInfo();
          appInfo = { name: 'CartoVox', version: 'unknown', mode: 'Browser' };
        }
      }
      renderAbout();
    }

    const CLIMATE_ENGINE = {
      compiled: 'Compiled (fast)',
      missing: 'Not loaded: builds run slower',
      off: 'Off: builds run slower',
    };

    function aboutRows() {
      if (!appInfo) return [];
      // The release name ("CartoVox 1.0") is the version people see; the
      // number stays inside the installers, where operating systems need it.
      const rows = [['Version', appInfo.release || appInfo.version], ['Build', appInfo.mode]];
      if (appInfo.platform) {
        rows.push(['Platform',
          [appInfo.platform, appInfo.architecture].filter(Boolean).join(' · ')]);
      }
      // A build silently on the NumPy fallback is several times slower; say so.
      const engine = CLIMATE_ENGINE[appInfo.climate_kernel];
      if (engine) rows.push(['Climate engine', engine]);
      return rows;
    }

    /* The licences the app is distributed under (GNU AGPL, the artwork
       licence, the third-party notices), read from the build's own files and
       shown as plain text. */
    const legal = (() => {
      const body = doc.getElementById('legal-document-text');
      const meta = doc.getElementById('legal-document-meta');
      let current = 'licence';

      function setMeta(data) {
        if (!meta) return;
        meta.textContent = data.title || '';
      }

      async function show(name) {
        if (!body) return;
        current = name || 'licence';
        body.textContent = t('Loading…');
        if (meta) meta.textContent = '';
        try {
          const response = await context.fetch(
            `/api/legal?document=${encodeURIComponent(current)}`);
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('Unavailable'));
          body.textContent = data.text;
          setMeta(data);
        } catch (error) {
          body.textContent = t('The licence terms could not be read from this build.')
            + (error && error.message ? ` (${error.message})` : '');
          if (meta) meta.textContent = '';
        }
      }

      // The summary is fixed text in the page (app-settings.html).
      async function summarise() {}

      const bind = (id, handler) => {
        const button = doc.getElementById(id);
        if (button) button.addEventListener('click', handler);
      };
      // `showSection` is this surface's own panel switch, hoisted above; the
      // `controller` passed to mountSurface is the preferences API and does
      // not carry it.
      let returnButton;
      const openDocument = name => event => {
        returnButton = event.currentTarget;
        show(name);
        showSection('legal');
        doc.getElementById('legal-close')?.focus();
      };
      bind('btn-view-eula', openDocument('licence'));
      bind('btn-view-assets-licence', openDocument('assets'));
      bind('btn-view-trademarks', openDocument('trademarks'));
      bind('btn-view-third-party', openDocument('third-party-notices'));
      bind('legal-switch-eula', () => show('licence'));
      bind('legal-switch-assets', () => show('assets'));
      bind('legal-switch-trademarks', () => show('trademarks'));
      bind('legal-switch-third-party', () => show('third-party-notices'));
      bind('legal-close', () => {
        showSection('updates');
        returnButton?.focus();
      });

      return { show, summarise, current: () => current };
    })();

    function renderAbout() {
      const host = doc.getElementById('settings-about');
      if (!host) return;
      host.replaceChildren();
      aboutRows().forEach(([label, value]) => {
        const term = doc.createElement('dt');
        // The labels stay English in the copied support text; on screen they
        // are the reader's. "Build" here is the kind of build, a noun, so it
        // has its own key rather than the catalogue's verb.
        term.textContent = t(label === 'Build' ? 'Build|app' : label);
        const detail = doc.createElement('dd');
        // Text nodes, never innerHTML: this renders values that came from the
        // native bridge.
        if (label === 'Build' || label === 'Climate engine') detail.textContent = t(String(value));
        else if (label === 'Version' && (!value || value === 'unknown')) {
          detail.textContent = t('unknown|version');
        } else detail.textContent = String(value);
        host.append(term, detail);
      });
      // Native-only actions explain themselves rather than sitting disabled.
      const browser = !appInfo || appInfo.mode === 'Browser';
      const support = doc.getElementById('desktop-support');
      if (support) support.classList.toggle('hidden', browser);
      ['settings-updates-browser-note', 'settings-data-browser-note', 'settings-downloads-browser-note']
        .forEach(id => { const note = doc.getElementById(id);
          if (note) note.hidden = !browser; });
      const paths = doc.getElementById('settings-data-paths');
      if (paths) {
        paths.replaceChildren();
        [['Worlds', appInfo?.worlds_path], ['App data', appInfo?.data_path],
         ['Logs', appInfo?.logs_path]].forEach(([label, value]) => {
          if (!value) return;
          const row = doc.createElement('div');
          row.className = 'settings-path-row';
          const name = doc.createElement('span');
          name.textContent = t(label);
          const code = doc.createElement('code');
          code.textContent = String(value);
          row.append(name, code);
          paths.appendChild(row);
        });
      }
    }

    function copyAppInfo() {
      // Copy the public release label and allowlisted build details.
      const name = appInfo?.name || 'CartoVox';
      const release = String(appInfo?.release || appInfo?.version || '');
      const lines = [(release.startsWith(name) ? release : `${name} ${release}`).trim()];
      aboutRows().forEach(([label, value]) => {
        if (label === 'Version') return;
        lines.push(`${label}: ${value}`);
      });
      const text = lines.join('\n');
      // `writeText` rejects rather than throws — an unfocused window and a
      // denied clipboard permission both arrive that way — so a bare
      // try/catch would report success and leak an unhandled rejection.
      const failed = () => say(t('Could not copy — select the values above instead'));
      try {
        const wrote = context.navigator?.clipboard?.writeText(text);
        if (wrote && typeof wrote.then === 'function') {
          wrote.then(() => say(t('App info copied')), failed);
        } else {
          failed();
        }
      } catch (_error) {
        failed();
      }
      return text;
    }

    /* --- custom theme editor ---------------------------------------------
       The draft is isolated. The dashboard keeps whatever theme it had until
       **Apply theme**, because a half-edited palette applied one colour at a
       time is a way to make the interface unreadable while you are still in
       the middle of choosing. */
    let customThemes = readCustomThemes(storage);
    let draft = null;
    let appliedCustomId = null;

    const themeReport = () => doc.getElementById('custom-theme-report');

    // Read the actual palette declarations without saving or announcing a
    // theme choice. Restore every touched property before the browser paints.
    function paletteTokens(theme, keys) {
      if (typeof context.getComputedStyle !== 'function') return {};
      const root = doc.documentElement;
      const previous = root.getAttribute('data-app-theme');
      const inline = CUSTOM_THEME_TOKENS.map(key => [key,
        root.style.getPropertyValue?.(key) || '', root.style.getPropertyPriority?.(key) || '']);
      try {
        CUSTOM_THEME_TOKENS.forEach(key => root.style.removeProperty(key));
        root.setAttribute('data-app-theme', theme);
        const computed = context.getComputedStyle(root);
        return Object.fromEntries(keys.map(key => [key, computed.getPropertyValue(key).trim()]));
      } finally {
        if (previous === null) root.removeAttribute('data-app-theme');
        else root.setAttribute('data-app-theme', previous);
        inline.forEach(([key, value, priority]) => {
          if (value) root.style.setProperty(key, value, priority);
          else root.style.removeProperty(key);
        });
      }
    }

    const MINI_KEYS = ['--bg-sunken', '--bg', '--bg-panel', '--ink', '--ink-2',
      '--rule-2', '--accent', '--ink-inverse'];
    const miniaturePalettes = new Map();
    function miniatureTheme(theme) {
      const light = context.matchMedia?.('(prefers-color-scheme: light)')?.matches;
      return resolveTheme(theme, light === undefined ? undefined : !light);
    }

    function paintMiniature(host, theme, custom) {
      if (!host || typeof context.getComputedStyle !== 'function') return;
      const resolved = miniatureTheme(theme);
      if (!miniaturePalettes.has(resolved)) {
        miniaturePalettes.set(resolved, paletteTokens(resolved, MINI_KEYS));
      }
      const palette = { ...miniaturePalettes.get(resolved) };
      if (custom) themeProperties(custom).forEach(([key, value]) => { palette[key] = value; });
      if (!host.dataset.themeMiniature) {
        // Decorative chrome and fixed map colours; no authored world content.
        host.innerHTML = '<span class="theme-mini-sheet"><span class="theme-mini-head"><span>Aa</span><i></i></span><span class="theme-mini-body"><span class="theme-mini-sidebar"><i></i><i></i><i></i></span><span class="theme-mini-map"><i></i><b></b></span></span><span class="theme-mini-foot"><i></i><b></b></span></span>';
        host.dataset.themeMiniature = 'true';
        host.setAttribute('aria-hidden', 'true');
      }
      host.dataset.resolvedTheme = resolved;
      MINI_KEYS.forEach(key => {
        if (palette[key]) host.style.setProperty('--mini-' + key.slice(2), palette[key]);
      });
    }

    function renderMiniatures() {
      dialog.querySelectorAll('[data-theme-preview] .theme-swatch').forEach(host => {
        paintMiniature(host, host.closest('[data-theme-preview]').dataset.themePreview);
      });
    }

    function report(lines) {
      const host = themeReport();
      if (!host) return;
      // Text nodes only. Some of these strings came out of an imported file.
      host.replaceChildren();
      (Array.isArray(lines) ? lines : [lines]).filter(Boolean)
        .forEach((line, index) => {
          if (index) host.appendChild(doc.createElement('br'));
          host.appendChild(doc.createTextNode(String(line)));
        });
    }

    function baseTokensFor(base) {
      const tokens = {};
      const palette = paletteTokens(base === 'light' ? 'parchment-light' : 'cartovox-dark', CUSTOM_THEME_TOKENS);
      CUSTOM_THEME_TOKENS.forEach(key => {
        const value = palette[key];
        if (parseHex(value)) tokens[key] = parseHex(value).value;
      });
      return tokens;
    }

    function previewDraft() {
      const root = doc.documentElement;
      CUSTOM_THEME_TOKENS.forEach(key => root.style.removeProperty(key));
      if (!draft) return;
      // Applied as properties, one validated colour at a time — never as a
      // stylesheet, so there is no point at which this could become a rule.
      themeProperties(draft).forEach(([key, value]) =>
        root.style.setProperty(key, value));
    }

    function renderThemeList() {
      const host = doc.getElementById('custom-theme-list');
      if (!host) return;
      host.replaceChildren();
      if (!customThemes.length) {
        const empty = doc.createElement('p');
        empty.className = 'settings-hint';
        empty.textContent = t('No custom themes yet.');
        host.appendChild(empty);
        return;
      }
      customThemes.forEach(theme => {
        const row = doc.createElement('div');
        row.className = 'custom-theme-row';
        const miniature = doc.createElement('span');
        miniature.className = 'theme-swatch';
        paintMiniature(miniature, theme.base === 'light' ? 'parchment-light' : 'cartovox-dark', theme);
        row.appendChild(miniature);
        const name = doc.createElement('strong');
        name.textContent = theme.name;          // never innerHTML
        row.appendChild(name);
        [['edit', 'Edit', 'Change the colours in a preview of {name}.'],
         ['duplicate', 'Duplicate', 'Start a new theme using the colours from {name}.'],
         ['delete', 'Delete', 'Delete {name} from this device. If it is in use, the system theme takes over.']]
          .forEach(([action, label, help]) => {
            const button = doc.createElement('button');
            button.type = 'button';
            button.className = 'btn btn-ghost btn-sm';
            button.dataset.themeAction = action;
            button.dataset.themeId = theme.id;
            button.textContent = t(label);
            button.dataset.tip = t(help, {name: theme.name});
            row.appendChild(button);
          });
        host.appendChild(row);
      });
    }

    function renderDraftFields() {
      const editor = doc.getElementById('custom-theme-editor');
      const fields = doc.getElementById('custom-theme-fields');
      const nameInput = doc.getElementById('custom-theme-name');
      if (!editor || !fields) return;
      editor.hidden = !draft;
      if (!draft) return;
      if (nameInput && nameInput.value !== draft.name) nameInput.value = draft.name;
      paintMiniature(doc.getElementById('custom-theme-draft-preview'),
        draft.base === 'light' ? 'parchment-light' : 'cartovox-dark', draft);
      fields.replaceChildren();
      CUSTOM_THEME_TOKENS.forEach(key => {
        /* A swatch that opens the native picker, and a hex field beside it
           for people whose picker never closes or who paste values in. Both
           write the same token; the swatch shows the draft's colour. */
        const label = doc.createElement('label');
        label.className = 'custom-theme-field';
        const colour = (draft.tokens[key] || '#000000').slice(0, 7);
        /* The swatch is a button: it opens the in-app picker, which works
           in every shell. The native colour input stays behind it as the
           "System picker" option for people who prefer theirs. */
        const swatch = doc.createElement('button');
        swatch.type = 'button';
        swatch.className = 'custom-theme-swatch';
        swatch.dataset.themePick = key;
        swatch.style.background = colour;
        swatch.setAttribute('aria-label', t('Choose the {token} colour', { token: key.replace(/^--/, '') }));
        swatch.setAttribute('data-tip', t('Click to choose the {token} colour', { token: key.replace(/^--/, '') }));
        const input = doc.createElement('input');
        input.type = 'color';
        input.dataset.themeToken = key;
        input.value = colour;
        input.tabIndex = -1;
        input.setAttribute('aria-hidden', 'true');
        input.className = 'custom-theme-native';
        const caption = doc.createElement('span');
        caption.className = 'custom-theme-token';
        caption.textContent = key.replace(/^--/, '');
        const hex = doc.createElement('input');
        hex.type = 'text';
        hex.className = 'custom-theme-hex';
        hex.dataset.themeHex = key;
        hex.value = colour;
        hex.maxLength = 7;
        hex.spellcheck = false;
        hex.placeholder = '#rrggbb';
        hex.setAttribute('aria-label', t('{token} hex value', { token: key.replace(/^--/, '') }));
        label.append(swatch, input, caption, hex);
        fields.appendChild(label);
      });
      closePicker();
    }

    /* The in-app picker: one popover for whichever token's swatch was
       pressed. Sliders, presets and its hex field all write through
       applyDraftColour, so the preview and the row stay in step. */
    let pickerKey = null, originalColour;
    function pickerNode() { return doc.getElementById('custom-theme-picker'); }

    function openPicker(key, anchor) {
      const picker = pickerNode();
      const editor = doc.getElementById('custom-theme-editor');
      if (!picker || !editor || !draft || !CUSTOM_THEME_TOKENS.includes(key)) return false;
      pickerKey = key;
      originalColour = draft.tokens[key];
      const title = doc.getElementById('custom-theme-picker-token');
      if (title) title.textContent = key.replace(/^--/, '');
      const presets = doc.getElementById('custom-theme-picker-presets');
      if (presets && !presets.childElementCount) {
        PICKER_PRESETS.forEach(colour => {
          const chip = doc.createElement('button');
          chip.type = 'button';
          chip.className = 'custom-theme-picker-chip';
          chip.dataset.themePreset = colour;
          chip.dataset.tip = t('Apply {colour} to the colour being previewed.', {colour});
          chip.style.background = colour;
          chip.setAttribute('aria-label', t('Use {colour}', { colour }));
          presets.appendChild(chip);
        });
      }
      picker.hidden = false;
      if (anchor && typeof anchor.getBoundingClientRect === 'function'
          && typeof editor.getBoundingClientRect === 'function' && picker.style) {
        const box = anchor.getBoundingClientRect();
        const host = editor.getBoundingClientRect();
        const width = picker.offsetWidth || 260;
        const left = Math.max(8, Math.min(box.left - host.left, host.width - width - 8));
        picker.style.left = `${Math.round(left)}px`;
        picker.style.top = `${Math.round(box.bottom - host.top + 6)}px`;
      }
      syncPicker(draft.tokens[key]);
      // The settings body scrolls; a picker opened near its foot is brought into view.
      picker.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
      doc.getElementById('custom-theme-picker-hue')?.focus?.();
      return true;
    }

    function closePicker(restoreFocus = false) {
      const key = pickerKey;
      const picker = pickerNode();
      if (picker) picker.hidden = true;
      pickerKey = null;
      if (restoreFocus && key) dialog.querySelector(`[data-theme-pick="${key}"]`)?.focus();
    }

    function syncPicker(colour) {
      const picker = pickerNode();
      if (!picker || picker.hidden) return;
      const hsl = hexToHsl(colour) || { h: 0, s: 0, l: 0 };
      const set = (id, value) => {
        const input = doc.getElementById(id);
        if (input && doc.activeElement !== input && String(input.value) !== String(value)) input.value = String(value);
      };
      set('custom-theme-picker-hue', hsl.h);
      set('custom-theme-picker-saturation', hsl.s);
      set('custom-theme-picker-lightness', hsl.l);
      const hex = doc.getElementById('custom-theme-picker-hex');
      if (hex && doc.activeElement !== hex && hex.value.toLowerCase() !== String(colour).toLowerCase()) hex.value = colour;
      const preview = doc.getElementById('custom-theme-picker-preview');
      if (preview?.style) preview.style.background = colour;
      const hue = doc.getElementById('custom-theme-picker-hue');
      if (hue?.style) hue.style.setProperty('--picker-hue', String(hsl.h));
      picker.querySelectorAll?.('[data-theme-preset]').forEach(chip => {
        chip.classList?.toggle('is-current', chip.dataset.themePreset === String(colour).toLowerCase());
      });
    }

    function pickerSliderColour() {
      const read = id => Number(doc.getElementById(id)?.value);
      return hslToHex(read('custom-theme-picker-hue'), read('custom-theme-picker-saturation'),
        read('custom-theme-picker-lightness'));
    }

    function syncDraftField(key, colour) {
      const fields = doc.getElementById('custom-theme-fields');
      if (!fields) return;
      const swatch = fields.querySelector(`[data-theme-token="${key}"]`);
      const hex = fields.querySelector(`[data-theme-hex="${key}"]`);
      if (swatch && swatch.value !== colour) swatch.value = colour;
      const pick = fields.querySelector(`[data-theme-pick="${key}"]`);
      if (pick?.style) pick.style.background = colour;
      if (hex && hex.value.toLowerCase() !== colour.toLowerCase()
          && doc.activeElement !== hex) hex.value = colour;
      if (pickerKey === key) syncPicker(colour);
    }

    function openDraft(theme) {
      draft = theme;
      renderDraftFields();
      previewDraft();
      doc.getElementById('custom-theme-editor')
        ?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
      const check = validateTheme(draft, {
        existing: customThemes, replacing: true,
        baseTokens: baseTokensFor(draft.base),
      });
      report(check.problems.length
        ? [t('This theme cannot be applied yet:'), ...check.problems]
        : [t('Previewing a draft. Nothing is saved until you apply it.'),
          ...check.notes]);
    }

    function closeDraft(message) {
      draft = null;
      previewDraft();
      renderDraftFields();
      report(message || '');
    }

    function persistThemes() {
      customThemes = writeCustomThemes(storage, customThemes);
      renderThemeList();
    }

    function syncRenderer() {
      const line = doc.getElementById('settings-map-renderer');
      if (!line) return;
      switch (context.AtlasMapGpu?.active()) {
        case 'gpu': line.textContent = t('GPU · WebGL 2'); break;
        case 'software': line.textContent = t('Picture · Software graphics in Auto'); break;
        case 'off': line.textContent = t('Picture · GPU map is off'); break;
        case 'retry-view': line.textContent = t('Picture · Large GPU view too slow. One retry pending.'); break;
        case 'slow-view': line.textContent = t('Picture · Large GPU view too slow.'); break;
        case 'slow': line.textContent = t('Picture · WebGL was too slow'); break;
        case 'unavailable': line.textContent = t('Picture · WebGL or map data unavailable'); break;
        case 'view': line.textContent = t('Picture · This view needs picture tiles'); break;
        default: line.textContent = t('Open a map to see its renderer.'); break;
      }
    }
    context.addEventListener?.('atlas:map-renderer', syncRenderer);

    // Create owns these defaults. Preview the actual fields and compare
    // with the last saved options before asking Create to persist them.
    async function copyBrief() {
      let saved;
      try { saved = JSON.parse(storage?.getItem('cartovox.generationOptions') || '{}'); }
      catch (_) { saved = {}; }
      const preview = doc.createElement('ul');
      const expected = {};
      for (const [name, spec] of Object.entries(GENERATION_BINDINGS)) {
        const source = boundSource(doc, spec);
        const control = dialog.querySelector(`[name="${name}"]`);
        if (!control || !source) continue;
        const key = name.slice(4).replace(/-(.)/g, (_, c) => c.toUpperCase());
        const label = t(GENERATION_DEFAULTS[name][1]);
        const display = value => typeof value === 'boolean' ? t(value ? 'On' : 'Off')
          : [...control.options || []].find(o => o.value === value)?.textContent || value;
        const next = source.type === 'checkbox' ? source.checked : source.value;
        expected[key] = next;
        const before = saved?.[key] ?? GENERATION_DEFAULTS[name][0];
        const line = doc.createElement('li');
        line.textContent = label + ' · ' + (before != null && before !== next
          ? display(before) + ' → ' : '') + display(next);
        preview.append(line);
      }
      const confirm = context.AtlasEditorBridge?.requestConfirmation;
      if (!await confirm?.({title: 'Copy from current brief', description: t('Applies to new worlds'),
        content: preview, confirmLabel: 'Apply', focusCancel: true})) return;
      doc.getElementById('header-atlas')?.dispatchEvent(new context.Event('change', {bubbles:true}));
      syncGenerationControls();
      try {
        const result = JSON.parse(storage.getItem('cartovox.generationOptions'));
        if (Object.entries(expected).every(([key, value]) => result?.[key] === value)) {
          say(t('Saved for new generation runs'));
          return;
        }
      } catch (_) { /* local storage can be unavailable */ }
      say(t('Changes apply here but could not be saved. Check local storage and try again.'));
    }

    dialog.addEventListener('click', event => {
      if (event.target.closest('[data-copy-brief]')) copyBrief();
      const action = event.target.closest('[data-sample-layers], [data-sample-map]');
      if (!action) return;
      const on = action.getAttribute('aria-pressed') !== 'true';
      action.setAttribute('aria-pressed', String(on));
      action.closest('.settings-specimen').classList.toggle(
        action.hasAttribute('data-sample-map') ? 'sample-open' : 'sample-lines', on);
    });

    function syncControls() {
      syncRenderer();
      renderMiniatures();
      const prefs = controller.get();
      const set = (name, value) => {
        const input = dialog.querySelector(
          `input[name="${name}"][value="${value}"]`);
        if (input) input.checked = true;
      };
      set('app-theme', prefs.appearance.theme);
      const name = dialog.querySelector(`[data-theme-preview="${controller.resolvedTheme()}"] strong`)?.textContent;
      const densityName = t(prefs.appearance.density === 'compact' ? 'Compact' : 'Comfortable');
      dialog.querySelectorAll('[data-sample-name]').forEach(line => {
        line.textContent = [customThemes.find(item => item.id === appliedCustomId)?.name || name,
          densityName, Math.round(prefs.appearance.textScale * 100) + '%'].filter(Boolean).join(' · ');
      });
      const language=doc.getElementById('interface-language');
      if(language) language.value=prefs.appearance.language;
      set('ui-density', prefs.appearance.density);
      const density = dialog.querySelector('select[name="ui-density"]');
      if (density) density.value = prefs.appearance.density;
      set('text-scale', String(prefs.appearance.textScale));
      set('ui-motion', prefs.appearance.motion);
      set('unit-system', prefs.appearance.units);
      set('ringworld-loop', prefs.appearance.ringworldLoop ? 'on' : 'off');
      set('explanations', prefs.appearance.explanations);
      set('startup', prefs.workspace.titleScreen ? 'start' : prefs.workspace.startup);
      const startup = dialog.querySelector(`input[name="startup"][value="${prefs.workspace.startup}"]`);
      doc.getElementById('startup-remembered').textContent =
        t('Remembered destination: {name}', {name: startup?.nextElementSibling?.textContent || ''});
      const plan = context.AtlasWorkspaceFocus?.plan(prefs.workspace.focus);
      const tools = context.AtlasSurfaceRegistry?.ofKind('tool') || [];
      const visible = tools.filter(tool => !customiseModel.hidden(tool, prefs.workspace.surface, prefs.workspace.customise));
      const first = plan ? plan.tools.map(key => visible.find(row => row.key === key)).filter(Boolean) : visible;
      const preview = doc.getElementById('settings-tool-preview');
      const other = plan && visible.find(row => !plan.tools.includes(row.key));
      preview.textContent = [t(plan?.heading || 'Tools'), ...first.slice(0, 3).map(row => t(row.label)),
        ...(other ? [t('Other tools') + ' → ' + t(other.label)] : [])].join(' · ');
      set('remember-tabs', prefs.workspace.rememberWorkspaceTabs ? 'on' : 'off');
      set('surface', prefs.workspace.surface);
      context.AtlasWorkspaceFocus?.paintInterests(doc.getElementById('workspace-focus'), prefs.workspace.focus);
      set('title-sounds', prefs.workspace.titleSounds ? 'on' : 'off');
      set('sounds', prefs.workspace.sounds ? 'on' : 'off');
      set('undo-depth', prefs.workspace.undoDepth);
      set('writing-save', prefs.workspace.writingSave);
      set('map-detail-default', prefs.workspace.mapDetail);
      set('gpu-map', prefs.workspace.gpuMap);
      set('frame-rate', prefs.workspace.frameRate ? 'on' : 'off');
      set('pan-smoothing', prefs.workspace.panSmoothing);
      syncGenerationControls();
      renderYourDefaults();
      // Following the system is only honest if it says what it resolved to.
      const note = doc.getElementById('app-theme-system-note');
      if (note) {
        note.textContent = prefs.appearance.theme === 'system'
          ? t('Currently {theme}', { theme: t(controller.resolvedTheme() === 'atlas-light'
            ? 'Atlas Day' : 'Atlas Dark') })
          // Unchosen, it still says what it is, as every other theme does.
          : t('Light or dark, as your computer is set');
      }
    }

    /* Find a setting in every section at once, as a code editor's settings
       search does: the sections stay where they are, the fields that do not
       match step aside, and the rail marks the sections that hold a match.
       The licence and the release notes are documents, not settings, so a
       search never lists them. */
    const find = doc.getElementById('app-settings-find');
    const findCount = doc.getElementById('app-settings-find-count');
    const noMatches = doc.getElementById('app-settings-no-matches');
    const SEARCHED = ['appearance', 'accessibility', 'workspace', 'customise', 'creation', 'performance', 'editing', 'data', 'updates'];
    const folded = value => String(value || '').normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase();
    let shownSection = 'appearance';
    const panels = dialog.querySelector('.app-settings-panels');
    const scrollPositions = new Map();
    let searching = false;
    function rememberPosition() {
      if (panels && !searching && isOpen()) scrollPositions.set(shownSection, panels.scrollTop);
    }

    function clearFind() {
      dialog.classList.remove('is-finding');
      dialog.querySelectorAll('.is-find-miss').forEach(node => node.classList.remove('is-find-miss'));
      dialog.querySelectorAll('.has-find-match').forEach(node => node.classList.remove('has-find-match'));
      if (findCount) findCount.textContent = '';
      if (noMatches) noMatches.hidden = true;
    }

    function runFind() {
      const terms = folded(find?.value).trim().split(/\s+/).filter(Boolean);
      clearFind();
      if (!terms.length) { showSection(shownSection); return; }
      rememberPosition();
      searching = true;
      if (panels) panels.scrollTop = 0;
      dialog.classList.add('is-finding');
      let count = 0;
      dialog.querySelectorAll('[data-settings-panel]').forEach(panel => {
        const name = panel.dataset.settingsPanel;
        const searched = SEARCHED.includes(name);
        const heading = folded(panel.querySelector('h3')?.textContent);
        let matches = 0;
        // Shown first, so a field is judged by what hides it inside its
        // section and not by the section being the one off screen.
        panel.hidden = !searched;
        if (searched) {
          panel.querySelectorAll('.settings-field').forEach(field => {
            // A section's own name finds all of it ("accessibility").
            const descriptions = Array.from(field.querySelectorAll('option[data-i18n-attrs~="title"]'),
              option => option.title || option.dataset.tip || '').join(' ');
            // A sample is a live result. Its changing theme name must
            // never cause a search for that name to surface Text size.
            const text = Array.from(field.childNodes).filter(child =>
              !child.classList?.contains('settings-specimen')).map(child => child.textContent).join(' ');
            const words = `${heading} ${folded(text)} ${folded(descriptions)}`;
            const hit = terms.every(term => words.includes(term));
            field.classList.toggle('is-find-miss', !hit);
            if (hit && !field.closest('[hidden], .hidden')) matches += 1;
          });
        }
        panel.hidden = !matches;
        count += matches;
        dialog.querySelector(`[data-settings-section="${name}"]`)
          ?.classList.toggle('has-find-match', matches > 0);
      });
      dialog.querySelectorAll('[data-settings-section]').forEach(tab => {
        tab.classList.remove('is-current');
        tab.removeAttribute('aria-current');
      });
      if (noMatches) noMatches.hidden = count > 0;
      if (findCount) {
        findCount.textContent = !count ? t('No setting matches.')
          : count === 1 ? t('1 setting found') : t('{count} settings found', { count });
      }
    }

    dialog.querySelector('[data-clear-settings-search]')?.addEventListener('click', () => {
      find.value = '';
      runFind();
      find.focus();
    });
    find?.addEventListener('input', runFind);
    find?.addEventListener('keydown', event => {
      // The first Escape empties the search; the next one closes the dialog.
      if (event.key !== 'Escape' || !find.value) return;
      event.preventDefault();
      event.stopPropagation();
      find.value = '';
      runFind();
    });

    const customise = customiseModel?.mount({ doc, controller, maps: () =>
      typeof state !== 'undefined' ? state.mapCatalog : [] });

    /* Map workspace layout (ui-layout-editor.js, a World asset): pieces
       are rearranged on the map itself, so Settings closes first; the World
       map is opened, and its assets loaded, if a world is open elsewhere. */
    dialog.addEventListener('click', async event => {
      const button = event.target.closest('[data-customise-arrange], [data-customise-arrange-reset]');
      if (!button) return;
      const said = doc.getElementById('arrange-status');
      if (button.hasAttribute('data-customise-arrange-reset')) {
        controller.set({ workspace: { layout: {} } });
        if (context.AtlasMapDock?.instance?.goHome) {
          context.AtlasMapDock.instance.goHome();
        } else {
          // The dock loads with a world. Until then, still clear a saved
          // drag so the next map opens with the toolbar at home.
          try {
            const key = 'cartovox.mapToolbar';
            const saved = JSON.parse(storage?.getItem(key) || '{}');
            if (saved && typeof saved === 'object') {
              delete saved.x;
              delete saved.y;
              if (Object.keys(saved).length) storage?.setItem(key, JSON.stringify(saved));
              else storage?.removeItem(key);
            }
          } catch (_error) { /* a blocked store keeps the last drag */ }
        }
        if (said) said.textContent = t('Default layout restored.');
        return;
      }
      if (!(typeof state !== 'undefined' && state.activeWorldId)) {
        if (said) said.textContent = t('Open a world to rearrange its map workspace.');
        return;
      }
      if (said) said.textContent = '';
      close();
      if (!context.AtlasWorkspaceLayout) context.switchTab?.('studio');
      for (let wait = 0; wait < 100 && !context.AtlasWorkspaceLayout; wait += 1) {
        await new Promise(resolve => context.setTimeout(resolve, 50));
      }
      context.AtlasWorkspaceLayout?.start();
    });

    function showSection(name) {
      rememberPosition();
      searching = false;
      if (find?.value) { find.value = ''; clearFind(); }
      shownSection = name;
      if (name === 'releases') releaseNotes?.load();
      if (name === 'customise') customise?.render();
      context.AtlasSurfaceDepth?.instance?.paintProfile();
      dialog.querySelectorAll('[data-settings-section]').forEach(tab => {
        tab.dataset.tip = t('Open the {name} section of app settings.', {name: t(tab.dataset.i18n)});
        const current = tab.dataset.settingsSection === name;
        tab.classList.toggle('is-current', current);
        if (current) {
          tab.setAttribute('aria-current', 'page');
          tab.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
        }
        else tab.removeAttribute('aria-current');
      });
      dialog.querySelectorAll('[data-settings-panel]').forEach(panel => {
        panel.hidden = panel.dataset.settingsPanel !== name;
      });
      if (panels) panels.scrollTop = scrollPositions.get(name) || 0;
      if (context.CustomEvent) {
        context.dispatchEvent?.(new context.CustomEvent('atlas:settings-section-shown', { detail: name }));
      }
    }

    function isOpen() { return !dialog.hidden; }

    function open(section, source) {
      // Player-safe presentation is showing a map to people who are not the
      // author. Support paths and author-only controls stay out of it, and the
      // keyboard shortcut must not be a way around that.
      if (doc.body.classList.contains('campaign-player-presenting')) return;
      // The launcher is passed in rather than read from `activeElement`: a
      // click does not always move focus, so the element to give focus back to
      // has to be the one that actually opened this. Opening by shortcut falls
      // back to whatever was focused, which is the right answer there.
      if (!isOpen()) lastLauncher = source || doc.activeElement;
      dialog.hidden = false;
      if (backdrop) backdrop.hidden = false;
      doc.body.classList.add('app-settings-open');
      launchers().forEach(l => l.setAttribute('aria-expanded', 'true'));
      showSection(section || shownSection);
      syncControls();
      say(t('Saved automatically'));
      // Focus waits in the search field, ready for a word; on a touch
      // screen that would raise the keyboard over the dialog, so there it
      // goes to the first control instead.
      const touch = context.matchMedia?.('(pointer: coarse)')?.matches;
      const first = find && !touch && find.getClientRects().length ? find : focusable()[0];
      if (first) first.focus();
    }

    function close() {
      if (!isOpen()) return;
      // The dialog opens again on its sections, not on a search left behind.
      if (find?.value) showSection(shownSection);
      closePicker();
      dialog.hidden = true;
      if (backdrop) backdrop.hidden = true;
      doc.body.classList.remove('app-settings-open');
      launchers().forEach(l => l.setAttribute('aria-expanded', 'false'));
      const usable = lastLauncher && lastLauncher !== doc.body
        && typeof lastLauncher.focus === 'function'
        && lastLauncher.getClientRects().length;
      const target = usable ? lastLauncher
        : launchers().find(l => l.getClientRects().length);
      if (target && typeof target.focus === 'function') target.focus({ preventScroll: true });
    }

    if (!lazyManaged) launchers().forEach(launcher => launcher.addEventListener('click', () => {
      if (isOpen()) close(); else open(null, launcher);
    }));
    backdrop?.addEventListener('click', close);
    dialog.addEventListener('click', async event => {
      // A checked radio does not fire change. Clicking it must still restore
      // its built-in palette when the colour editor is previewing a draft.
      if (event.target.closest('input[name="app-theme"]')) {
        appliedCustomId = null;
        closeDraft();
      }
      if (event.target.closest('#release-notes-tour')) { close(); return; }
      const section = event.target.closest('[data-settings-section]');
      if (section) { showSection(section.dataset.settingsSection); return; }
      if (event.target.closest('[data-app-settings-close]')) { close(); return; }
      // The shortcut sheet is the palette's (atlas-command.js); it opens over
      // the desk once this dialog has given focus back.
      if (event.target.closest('[data-open-shortcuts]')) {
        close();
        context.AtlasCommand?.instance?.showCheat?.(true);
        return;
      }
      const forget = event.target.closest('[data-forget-default]');
      if (forget) {
        forgetDefault(forget.dataset.forgetDefault);
        say(t('Default forgotten'));
        return;
      }
      const sectionReset = event.target.closest('[data-settings-reset-section]');
      if (sectionReset) {
        if (sectionReset.dataset.settingsResetSection === 'defaults') restoreYourDefaults();
        else controller.resetSection(sectionReset.dataset.settingsResetSection);
        syncControls();
        // Not confirmed: it resets the few choices on this page, and says which.
        const RESTORED = {
          appearance: t('Appearance') + ' · ' + t('Saved automatically'),
          accessibility: t('Accessibility defaults restored: text size and motion.'),
          workspace: t('Workspace defaults restored: startup destination, title screen, how much to show and remembered sections.'),
          performance: t('Performance') + ' · ' + t('Saved automatically'),
          editing: t('Editing & recovery') + ' · ' + t('Saved automatically'),
          defaults: t('Your defaults restored: vector maps, map look and new world choices.'),
        };
        // The machine's own settings live with the local server
        // (world/performance.py); the pages that show them follow the event.
        if (sectionReset.dataset.settingsResetSection === 'performance') {
          fetch('/api/performance', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({memory_allowance_gb: null, build_cores: null, build_priority: 'normal', map_pace: 'adaptive'})})
            .then(response => response.ok ? response.json() : null)
            .then(value => { if (value) window.dispatchEvent(new CustomEvent('cartovox:performance-changed', {detail: value})); })
            .catch(() => {});
        }
        say(RESTORED[sectionReset.dataset.settingsResetSection]
          || t('{section} defaults restored', { section: sectionReset.dataset.settingsResetSection }));
        return;
      }
      const layoutAction = event.target.closest('[data-settings-layout]');
      if (layoutAction) {
        const layout = context.atlasLayout;
        const action = layoutAction.dataset.settingsLayout;
        if (action === 'show-everything') { layout?.showEverything?.(); }
        if (action === 'expand-panels') { layout?.resetCollapsedPanels?.(); }
        syncControls();
        say(action === 'show-everything'
          ? t('Every panel is visible again')
          : t('Default panels expanded'));
        return;
      }
      const themeAction = event.target.closest('[data-theme-action]');
      if (themeAction) {
        handleThemeAction(themeAction.dataset.themeAction,
          themeAction.dataset.themeId);
        return;
      }
      const pick = event.target.closest('[data-theme-pick]');
      if (pick) {
        if (pickerKey === pick.dataset.themePick) closePicker();
        else openPicker(pick.dataset.themePick, pick);
        return;
      }
      const preset = event.target.closest('[data-theme-preset]');
      if (preset && draft && pickerKey) {
        applyDraftColour(pickerKey, preset.dataset.themePreset);
        return;
      }
      if (event.target.closest('[data-theme-picker-system]') && pickerKey) {
        doc.querySelector(`[data-theme-token="${pickerKey}"]`)?.click?.();
        return;
      }
      if (pickerKey && event.target.closest('[data-picker-reset]')) {
        applyDraftColour(pickerKey, baseTokensFor(draft.base)[pickerKey] || originalColour);
        return;
      }
      if (pickerKey && event.target.closest('[data-picker-cancel], [data-theme-picker-close]')) {
        applyDraftColour(pickerKey, originalColour);
        closePicker(true);
        return;
      }
      if (event.target.closest('[data-theme-picker-apply]')) {
        closePicker(true);
        return;
      }
      if (pickerKey && !event.target.closest('#custom-theme-picker')) closePicker();
      if (event.target.closest('[data-settings-copy-app-info]')) {
        copyAppInfo();
        return;
      }
      if (event.target.closest('[data-settings-reset-all]')) {
        await reviewReset();
      }
    });

    async function reviewReset() {
      const title = 'Reset every app setting on this computer?';
      const description = t('Your worlds, maps, lore, saved history, named recipes and project backups will not be deleted.');
      const warning = t('Reset also deletes local Create drafts, custom themes, custom biomes and recorded diagnostics.');
      const groups = controller.resetGroups();
      const summary = groups === null ? t('App settings')
        : groups.length ? groups.map(name => t(name)).join(' · ') : t('No saved changes');
      const confirm = context.AtlasEditorBridge?.requestConfirmation;
      let result;
      if (typeof confirm === 'function') {
        const content = doc.createElement('div');
        content.id = 'settings-reset-review';
        const row = (heading, text) => {
          const line = doc.createElement('div');
          const label = doc.createElement('strong');
          label.textContent = t(heading);
          line.append(label, text);
          content.append(line);
          return line;
        };
        row('Saved choices to reset', summary);
        row('Cannot be undone', warning).className = 'settings-reset-warning';
        content.append(t('Export a profile to keep your preferences. It does not include drafts, themes, biomes or diagnostics.'));
        result = await confirm({
          eyebrow: t('Reset app preferences'), title, description, content, wide: true,
          confirmLabel: t('Reset app settings'), alternativeLabel: t('Export profile'), separateAlternative: true, focusCancel: true,
        });
      } else {
        result = context.confirm?.([t(title), summary, warning, description].join('\n\n'));
      }
      if (result === 'alternative') {
        dialog.querySelector('[data-profile-action="export"]').click();
        return;
      }
      if (result !== true) return;
      let failed = false;
      controller.resetAll(() => { failed = true; });
      appliedCustomId = null;
      closeDraft();
      customThemes = readCustomThemes(storage);
      renderThemeList();
      syncControls();
      say(failed ? t('Some settings could not be cleared. Check local storage and review the reset again.')
        : t('All app settings reset. No world was changed.'));
      if (failed) status?.classList.add('is-error');
    }

    function handleThemeAction(action, id) {
      const found = customThemes.find(theme => theme.id === id);
      if (action === 'create') {
        const base = colorScheme(controller.resolvedTheme());
        openDraft({ schemaVersion: CUSTOM_THEME_SCHEMA,
          id: `custom-${Date.now().toString(36)}`, name: 'My theme', base,
          tokens: baseTokensFor(base) });
        return;
      }
      if (action === 'edit' && found) {
        openDraft(JSON.parse(JSON.stringify(found)));
        return;
      }
      if (action === 'duplicate' && found) {
        const copy = JSON.parse(JSON.stringify(found));
        copy.id = `custom-${Date.now().toString(36)}`;
        copy.name = cleanThemeName(`${found.name} copy`);
        openDraft(copy);
        return;
      }
      if (action === 'delete' && found) {
        customThemes = customThemes.filter(theme => theme.id !== id);
        persistThemes();
        // Deleting the theme in use cannot leave the interface wearing it.
        if (appliedCustomId === id) {
          appliedCustomId = null;
          // The draft has to go too, or `previewDraft` immediately paints the
          // theme back on and the message becomes untrue.
          closeDraft();
          controller.set({ appearance: { theme: 'system' } });
          report(t('That theme was in use, so the default theme is back.'));
        } else {
          if (draft && draft.id === id) closeDraft();
          report(t('Theme deleted.'));
        }
        return;
      }
      if (action === 'reset-draft' && draft) {
        openDraft({ ...draft, tokens: baseTokensFor(draft.base) });
        return;
      }
      if (action === 'cancel') { closeDraft(t('Preview cancelled.')); return; }
      if (action === 'export' && draft) { exportDraft(); return; }
      if (action === 'import') {
        doc.getElementById('custom-theme-file')?.click();
        return;
      }
      if (action === 'apply' && draft) { applyDraft(); }
    }

    function applyDraft() {
      const replacing = customThemes.some(theme => theme.id === draft.id);
      const check = validateTheme(draft, {
        existing: customThemes, replacing,
        baseTokens: baseTokensFor(draft.base),
      });
      if (!check.theme) {
        // Blocked, and told exactly which pairs to correct.
        report([t('This theme cannot be applied yet:'), ...check.problems]);
        return;
      }
      customThemes = replacing
        ? customThemes.map(theme => theme.id === check.theme.id ? check.theme : theme)
        : customThemes.concat([check.theme]);
      persistThemes();
      appliedCustomId = check.theme.id;
      draft = check.theme;
      previewDraft();
      report([t('Theme applied and saved.'), ...check.notes]);
    }

    function exportDraft() {
      const payload = JSON.stringify({
        schemaVersion: CUSTOM_THEME_SCHEMA,
        app: 'CartoVox',
        id: draft.id, name: draft.name, base: draft.base, tokens: draft.tokens,
      }, null, 2);
      try {
        const blob = new context.Blob([payload], { type: 'application/json' });
        const url = context.URL.createObjectURL(blob);
        const link = doc.createElement('a');
        link.href = url;
        link.download = `${draft.name.replace(/[^a-z0-9]+/gi, '-')
          .toLowerCase() || 'atlas-theme'}.json`;
        link.click();
        context.URL.revokeObjectURL(url);
        report(t('Theme exported. It contains colours and a name — no paths, no worlds, no other preferences.'));
      } catch (_error) {
        report(t('Could not start the download.'));
      }
    }

    doc.getElementById('custom-theme-file')?.addEventListener('change', event => {
      const file = event.target.files && event.target.files[0];
      event.target.value = '';
      if (!file) return;
      if (file.size > MAX_THEME_BYTES) {
        report(t('That file is larger than the {size} KB a theme may be.', {
          size: Math.round(MAX_THEME_BYTES / 1024) }));
        return;
      }
      const reader = new context.FileReader();
      reader.onerror = () => report(t('That file could not be read.'));
      reader.onload = () => {
        // Parsed as data and previewed. Selecting a file never applies a theme.
        const check = validateTheme(String(reader.result), {
          existing: customThemes,
          baseTokens: baseTokensFor('dark'),
        });
        if (!check.theme) {
          report([t('That theme was not imported:'), ...check.problems]);
          return;
        }
        openDraft(check.theme);
        report([t('Imported as a draft. Review it, then apply it.'),
          ...check.notes]);
      };
      reader.readAsText(file);
    });

    const applyDraftColour = (key, value) => {
      if (!draft || !/^#[0-9a-f]{6}$/i.test(value || '')) return false;
      draft.tokens[key] = value.toLowerCase();
      syncDraftField(key, draft.tokens[key]);
      previewDraft();
      paintMiniature(doc.getElementById('custom-theme-draft-preview'),
        draft.base === 'light' ? 'parchment-light' : 'cartovox-dark', draft);
      return true;
    };
    dialog.addEventListener('keydown', event => {
      if (event.key === 'Escape' && pickerKey) {
        applyDraftColour(pickerKey, originalColour);
        event.preventDefault();
        event.stopPropagation();
        closePicker(true);
      }
    });

    dialog.addEventListener('input', event => {
      const swatch = event.target.closest('[data-theme-token]');
      if (swatch && draft) {
        applyDraftColour(swatch.dataset.themeToken, swatch.value);
        return;
      }
      if (event.target.closest?.('[data-theme-picker-slider]') && draft && pickerKey) {
        applyDraftColour(pickerKey, pickerSliderColour());
        return;
      }
      if (event.target.id === 'custom-theme-picker-hex' && draft && pickerKey) {
        applyDraftColour(pickerKey, event.target.value.trim());
        return;
      }
      const hex = event.target.closest('[data-theme-hex]');
      if (hex && draft) {
        applyDraftColour(hex.dataset.themeHex, hex.value.trim());
        return;
      }
      if (event.target.id === 'custom-theme-name' && draft) {
        draft.name = cleanThemeName(event.target.value);
      }
    });

    dialog.addEventListener('change', event => {
      const input = event.target;
      const swatch = input.closest?.('[data-theme-token]');
      if (swatch && draft) { applyDraftColour(swatch.dataset.themeToken, swatch.value); return; }
      const hex = input.closest?.('[data-theme-hex]');
      if (hex && draft) {
        if (!applyDraftColour(hex.dataset.themeHex, hex.value.trim())) {
          hex.value = draft.tokens[hex.dataset.themeHex] || '';
        }
        return;
      }
      if (!input.name) return;

      // A generation default is not ours to store. Move the control Create
      // already owns and let its own change handler persist and re-label.
      const boundTo = GENERATION_BINDINGS[input.name];
      if (boundTo) {
        const source = boundSource(doc, boundTo);
        const valueChanged = source && (source.type === 'checkbox'
          ? source.checked !== input.checked : source.value !== input.value);
        if (valueChanged) {
          if (source.type === 'checkbox') source.checked = input.checked;
          else source.value = input.value;
          source.dispatchEvent(new context.Event('change', { bubbles: true }));
        }
        syncGenerationControls();
        renderYourDefaults();
        say(t('Saved for new generation runs'));
        return;
      }

      const changes = {
        'app-theme': () => ({ appearance: { theme: input.value } }),
        'interface-language': () => ({ appearance: { language: input.value } }),
        'ui-density': () => ({ appearance: { density: input.value } }),
        'text-scale': () => ({ appearance: { textScale: Number(input.value) } }),
        'ui-motion': () => ({ appearance: { motion: input.value } }),
        'ringworld-loop': () => ({ appearance: { ringworldLoop: input.value === 'on' } }),
        'unit-system': () => ({ appearance: { units: input.value } }),
        explanations: () => ({ appearance: { explanations: input.value } }),
        'startup': () => ({ workspace: input.value === 'start'
          ? {titleScreen: true} : {titleScreen: false, startup: input.value} }),
        'surface': () => ({ workspace: { surface: input.value } }),
        'workspace-focus': () => ({ workspace: {
          focus: context.AtlasWorkspaceFocus.readInterests(doc.getElementById('workspace-focus')),
        } }),
        'remember-tabs': () => ({
          workspace: { rememberWorkspaceTabs: input.value === 'on' } }),
        'title-sounds': () => ({ workspace: { titleSounds: input.value === 'on' } }),
        'sounds': () => ({ workspace: { sounds: input.value === 'on' } }),
        'undo-depth': () => ({ workspace: { undoDepth: input.value } }),
        'writing-save': () => ({ workspace: { writingSave: input.value } }),
        'map-detail-default': () => ({ workspace: { mapDetail: input.value } }),
        'gpu-map': () => ({ workspace: { gpuMap: input.value } }),
        'frame-rate': () => ({ workspace: { frameRate: input.value === 'on' } }),
        'pan-smoothing': () => ({ workspace: { panSmoothing: input.value } }),
      }[input.name];
      if (!changes) return;
      controller.set(changes());
      // Turning remembering off ignores the saved sections rather than
      // destroying them, so turning it back on restores what was there.
      if (input.name === 'remember-tabs' && input.value === 'off') {
        context.atlasLayout?.forgetRememberedTabs?.();
      }
      syncControls();
      say(input.name === 'startup'
        ? t('CartoVox will open on {destination}', { destination: input.nextElementSibling.textContent })
        : t('Saved automatically'));
    });

    // Changing a generation control in Create must move this view too, so the
    // two can never show different answers.
    Object.values(GENERATION_BINDINGS).forEach(spec => {
      const source = boundSource(doc, spec);
      const targets = source?.radios || (source ? [source] : []);
      targets.forEach(target => target.addEventListener?.('change', () => {
        if (isOpen()) { syncGenerationControls(); renderYourDefaults(); }
      }));
    });

    doc.addEventListener('keydown', event => {
      if (event.defaultPrevented || dialog.inert || doc.querySelector('dialog:modal')) return;
      if (!lazyManaged && (event.metaKey || event.ctrlKey) && event.key === ',') {
        event.preventDefault();
        if (isOpen()) close(); else open();
        return;
      }
      if (!isOpen()) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        if (shownSection === 'legal' && !searching) doc.getElementById('legal-close')?.click();
        else close();
        return;
      }
      if ((event.metaKey || event.ctrlKey) && (event.key === 'f' || event.key === 'F') && find) {
        event.preventDefault();
        find.focus();
        find.select();
        return;
      }
      if (event.key !== 'Tab') return;
      // A modal dialog keeps focus inside itself.
      const nodes = focusable();
      if (!nodes.length) return;
      const first = nodes[0], last = nodes[nodes.length - 1];
      if (event.shiftKey && doc.activeElement === first) {
        event.preventDefault(); last.focus();
      } else if (!event.shiftKey && doc.activeElement === last) {
        event.preventDefault(); first.focus();
      }
    });

    // The system may resolve differently while the dialog is open.
    context.addEventListener?.(CHANGE_EVENT, () => { if (isOpen()) syncControls(); });
    context.matchMedia?.('(prefers-color-scheme: light)')?.addEventListener?.('change', () => {
      if (isOpen()) syncControls();
    });

    syncControls();
    renderThemeList();
    loadAppInfo();
    legal.summarise();

    // Anything in the page may ask for a specific section — the Manual's
    // support cross-link is the first caller.
    doc.addEventListener('click', event => {
      if (lazyManaged) return;
      const jump = event.target.closest('[data-open-app-settings-section]');
      if (!jump) return;
      event.preventDefault();
      open(jump.dataset.openAppSettingsSection, jump);
    });

    dialog.settingsSurface = { open, close, isOpen, showSection, refreshAppInfo: loadAppInfo };
    return dialog.settingsSurface;
  }

  return {mount};
}));

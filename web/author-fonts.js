/* The author's own TrueType and OpenType fonts (world/author_fonts.py).
 *
 * Shared across Render Studio lettering, Atlas plate lettering and Manuscript
 * style. Fonts live on this computer (<data_root>/fonts), never inside a world
 * or the app bundle. Live browser @font-face rules let specimens, editors and
 * print views render the actual face immediately after import.
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasAuthorFonts = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

  const FONT_SPEC_RE = /^font:(font_[0-9a-f]{16})$/;
  const FONT_ID_RE = /^font_[0-9a-f]{16}$/;
  const STYLE_ELEMENT_ID = 'cartovox-author-fonts-css';
  const EVENT_NAME = 'atlas:fonts-changed';

  let cache = [];
  let loaded = false;
  let pending = null;

  function isAuthorFont(value) {
    return typeof value === 'string' && FONT_SPEC_RE.test(value);
  }

  function fontId(value) {
    if (typeof value !== 'string') return '';
    const match = FONT_SPEC_RE.exec(value);
    if (match) return match[1];
    return FONT_ID_RE.test(value) ? value : '';
  }

  function browserFamily(specOrId) {
    const id = fontId(specOrId);
    return id ? `cvx-${id}` : '';
  }

  function fontStack(specOrId, fallback = 'Georgia, serif') {
    const fam = browserFamily(specOrId);
    return fam ? `"${fam}", ${fallback}` : '';
  }

  function list() {
    return cache.slice();
  }

  function find(specOrId) {
    const id = fontId(specOrId);
    return id ? cache.find(entry => entry.id === id) || null : null;
  }

  function syncFontFaces(doc) {
    const targetDoc = doc || globalThis.document;
    if (!targetDoc?.head) return;
    let style = targetDoc.getElementById(STYLE_ELEMENT_ID);
    if (!style) {
      style = targetDoc.createElement('style');
      style.id = STYLE_ELEMENT_ID;
      targetDoc.head.appendChild(style);
    }
    const rules = cache.map(entry => {
      const fmt = entry.format === 'otf' ? 'opentype' : 'truetype';
      const url = `/api/fonts/file?id=${encodeURIComponent(entry.id)}`;
      return `@font-face { font-family: "cvx-${entry.id}"; src: url("${url}") format("${fmt}"); font-display: swap; }`;
    });
    style.textContent = rules.join('\n');
  }

  function announce(doc) {
    const win = doc?.defaultView || globalThis.window;
    syncFontFaces(doc);
    if (win?.dispatchEvent && typeof win.CustomEvent === 'function') {
      win.dispatchEvent(new win.CustomEvent(EVENT_NAME, { detail: { fonts: list() } }));
    }
  }

  function applyListing(result, doc) {
    cache = Array.isArray(result?.fonts) ? result.fonts.slice() : [];
    loaded = true;
    announce(doc);
    return result;
  }

  async function refresh(request, doc) {
    const fetcher = request || globalThis.fetch;
    if (typeof fetcher !== 'function') return { fonts: list() };
    pending = (async () => {
      const response = await fetcher('/api/fonts');
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || t('Could not read your fonts.'));
      return applyListing(data, doc);
    })();
    try {
      return await pending;
    } finally {
      pending = null;
    }
  }

  function ensureLoaded(request, doc) {
    if (loaded) {
      syncFontFaces(doc);
      return Promise.resolve({ fonts: list() });
    }
    if (pending) return pending;
    return refresh(request, doc).catch(() => ({ fonts: list() }));
  }

  function populateSelect(select, { doc = null, groupLabel = 'Your fonts' } = {}) {
    if (!select) return;
    const ownerDoc = doc || select.ownerDocument || globalThis.document;
    const current = select.value;
    select.querySelectorAll('optgroup[data-author-fonts="1"]').forEach(node => node.remove());
    const fonts = list();
    if (fonts.length) {
      const group = ownerDoc.createElement('optgroup');
      group.label = t(groupLabel);
      group.dataset.authorFonts = '1';
      for (const entry of fonts) {
        const opt = ownerDoc.createElement('option');
        opt.value = entry.spec;
        opt.textContent = entry.embeddable_pdf === false
          ? `${entry.name} (${t('no PDF embedding')})`
          : entry.name;
        group.appendChild(opt);
      }
      select.appendChild(group);
    }
    if (current && [...select.options].some(opt => opt.value === current)) {
      select.value = current;
    }
  }

  function checkPdfEmbeddable(specs) {
    for (const spec of specs || []) {
      if (!isAuthorFont(spec)) continue;
      const entry = find(spec);
      if (entry && entry.embeddable_pdf === false) {
        return {
          allowed: false,
          font: entry,
          message: t('Cannot export to PDF with “{name}”: the font’s licence flag forbids embedding it in a PDF. Choose another typeface and try again.', { name: entry.name }),
        };
      }
    }
    return { allowed: true };
  }

  function encodeBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = '';
    for (let i = 0; i < bytes.length; i += 0x8000) {
      binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    }
    return btoa(binary);
  }

  function createManager({ document: doc, request, confirm }) {
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    const node = id => doc.getElementById(id);
    const listeners = [];
    let selected = '';
    let busy = false;
    let alive = true;
    let opened = false;
    let started = false;

    const status = text => {
      const el = node('author-font-status');
      if (alive && el) el.textContent = text;
    };

    function listen(id, event, fn) {
      const el = node(id);
      if (el) {
        el.addEventListener(event, fn);
        listeners.push([el, event, fn]);
      }
    }

    async function json(url, body) {
      const response = await request(url, body
        ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
        : {});
      const value = await response.json();
      if (!response.ok) throw new Error(value.error || t('Font request failed.'));
      return value;
    }

    function sync() {
      if (!node('author-fonts-panel')) return;
      const entry = find(selected);
      for (const id of ['author-font-upload', 'author-font-list']) {
        if (node(id)) node(id).disabled = busy;
      }
      for (const id of ['author-font-rename-input', 'author-font-rename', 'author-font-delete']) {
        if (node(id)) node(id).disabled = busy || !entry;
      }
    }

    function render() {
      if (!alive || !node('author-fonts-panel')) return;
      const fonts = list();
      if (!fonts.some(entry => entry.id === selected)) selected = fonts[0]?.id || '';
      const select = node('author-font-list');
      if (select) {
        select.replaceChildren();
        for (const entry of fonts) {
          const opt = doc.createElement('option');
          opt.value = entry.id;
          opt.textContent = `${entry.name} (${entry.format.toUpperCase()})`;
          select.appendChild(opt);
        }
        select.value = selected;
      }
      const entry = find(selected);
      const renameInput = node('author-font-rename-input');
      if (renameInput && doc.activeElement !== renameInput) {
        renameInput.value = entry ? entry.name : '';
      }
      const preview = node('author-font-preview');
      const specimen = node('author-font-specimen');
      const meta = node('author-font-meta');
      if (preview) preview.hidden = !entry;
      if (entry && specimen) {
        specimen.style.fontFamily = fontStack(entry.spec);
      }
      if (entry && meta) {
        const kb = decimalText(Math.max(1, Math.round(entry.bytes / 1024)));
        const parts = [`${entry.family} · ${entry.subfamily}`, entry.format.toUpperCase(), `${kb} KB`];
        if (entry.characters) parts.push(t('Characters supported: {count}', {count: decimalText(entry.characters)}));
        if (!entry.embeddable_pdf) parts.push(t('PDF embedding forbidden by licence flag'));
        meta.textContent = parts.join(' · ');
      }
      sync();
    }

    async function run(action) {
      if (busy || !alive) return;
      busy = true;
      sync();
      try {
        await action();
      } catch (error) {
        status(error.message || t('Font request failed.'));
      } finally {
        busy = false;
        if (alive) sync();
      }
    }

    async function loadFonts(preferred = '') {
      const result = await refresh(request, doc);
      if (!alive) return;
      if (preferred) selected = preferred;
      render();
      const count = result.fonts.length;
      status(count
        ? t('{count} fonts on this computer.', { count })
        : t('No imported fonts yet. Import a .ttf or .otf file above.'));
    }

    function importFile(file) {
      if (!file) return;
      return run(async () => {
        status(t('Checking {name}…', { name: file.name }));
        const data = encodeBase64(await file.arrayBuffer());
        const result = await json('/api/fonts', { action: 'import', filename: file.name, data });
        if (!alive) return;
        applyListing(result, doc);
        selected = result.font?.id || '';
        render();
        status(result.font?.embeddable_pdf === false
          ? t('Imported “{name}”. Its licence flag forbids PDF embedding, so PDF exports using it will be refused.', { name: result.font.name })
          : t('Imported “{name}”. It is now available in Render Studio, Atlas lettering and Manuscript style.', { name: result.font.name }));
      });
    }

    function renameSelected() {
      const entry = find(selected);
      const nextName = (node('author-font-rename-input')?.value || '').trim();
      if (!entry || !nextName) return;
      return run(async () => {
        const result = await json('/api/fonts', { action: 'rename', id: entry.id, name: nextName });
        if (!alive) return;
        applyListing(result, doc);
        selected = result.font?.id || entry.id;
        render();
        status(t('Renamed font to “{name}”.', { name: result.font.name }));
      });
    }

    function removeSelected() {
      const entry = find(selected);
      if (!entry) return;
      Helpers.confirmThen(confirm, {
        title: t('Remove this font?'),
        description: t('Remove “{name}” from this computer? Saved maps and books will fall back to the built-in serif typeface.', { name: entry.name }),
        confirmLabel: t('Remove'),
        tone: 'danger',
      }, () => run(async () => {
        const result = await json('/api/fonts', { action: 'delete', id: entry.id });
        if (!alive) return;
        applyListing(result, doc);
        selected = '';
        render();
        status(t('Removed “{name}”.', { name: entry.name }));
      }));
    }

    function init() {
      if (!node('author-fonts-panel') || started) return;
      started = true;
      listen('author-fonts-panel', 'toggle', () => {
        if (node('author-fonts-panel').open && !opened) {
          opened = true;
          run(() => loadFonts());
        }
      });
      listen('author-font-upload', 'change', event => {
        const file = event.target.files?.[0];
        event.target.value = '';
        if (file) importFile(file);
      });
      listen('author-font-list', 'change', () => {
        selected = node('author-font-list').value;
        render();
      });
      listen('author-font-rename', 'click', () => renameSelected());
      listen('author-font-rename-input', 'keydown', event => {
        if (event.key === 'Enter') {
          event.preventDefault();
          renameSelected();
        }
      });
      listen('author-font-delete', 'click', () => removeSelected());
      if (loaded) render();
      else sync();
    }

    function dispose() {
      alive = false;
      started = false;
      for (const [el, event, fn] of listeners) el.removeEventListener(event, fn);
      listeners.length = 0;
    }

    return { init, dispose, refresh: () => run(() => loadFonts()) };
  }

  /* The page's one font manager. Render Studio's Custom art library holds
     the panel; App settings, Manuscript's Style and the cover builder open
     the same panel in a dialog of its own (openDialog), so there is one
     set of listeners whoever opened it. */
  let pageManager = null;
  function shared(doc = globalThis.document, { request = null, confirm = null } = {}) {
    if (!pageManager) {
      pageManager = createManager({ document: doc, request: request || ((...args) => globalThis.fetch(...args)), confirm });
    }
    return pageManager;
  }

  /* Open Your fonts as a dialog from anywhere in the window: one of the
     app's div modals (modal-focus.js traps focus and closes it on Escape),
     so a removal's confirmation can stand above it, as it does above App
     settings. The panel is moved, not copied, and goes back to its place in
     Render Studio when the dialog closes. */
  function openDialog(doc = globalThis.document, options = {}) {
    const panel = doc?.getElementById?.('author-fonts-panel');
    const dialog = doc?.getElementById?.('author-fonts-dialog');
    const slot = doc?.getElementById?.('author-fonts-dialog-body');
    if (!panel || !dialog || !slot) return false;
    if (!panel.__home) {
      panel.__home = doc.createComment('author-fonts-panel');
      panel.before(panel.__home);
      const close = () => {
        dialog.classList.add('hidden');
        panel.__home.after(panel);
      };
      doc.getElementById('author-fonts-dialog-close')?.addEventListener('click', close);
      dialog.addEventListener('click', event => { if (event.target === dialog) close(); });
    }
    shared(doc, options).init();
    slot.appendChild(panel);
    panel.open = true;
    dialog.classList.remove('hidden');
    doc.getElementById('author-font-upload')?.focus?.();
    return true;
  }

  return Object.freeze({
    EVENT_NAME,
    FONT_SPEC_RE,
    isAuthorFont,
    fontId,
    browserFamily,
    fontStack,
    list,
    find,
    refresh,
    ensureLoaded,
    populateSelect,
    checkPdfEmbeddable,
    createManager,
    shared,
    openDialog,
  });
}));

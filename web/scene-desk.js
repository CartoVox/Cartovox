/* Scene viewport composition. Every adopted control keeps its original owner. */
'use strict';
window.AtlasSceneDesk = {mount({editor, authoring, canvasColumn, toolRail, inspector,
  finder, composition, modeRow, previewButton, backToTools, reveal}) {
  const node = id => document.getElementById(id);
  const make = (tag, name) => {
    const element = document.createElement(tag);
    element.className = name;
    return element;
  };
  // The scene's words in the reader's language (web/interface-language.js).
  const t = key => globalThis.AtlasInterfaceLanguage?.t(key) ?? key;

  /* The canvas as the desk's main piece: the shared shell pans or zooms about the
     pointer with the World map's proportional step and never scroll the page, and
     Fullscreen fills the screen with the canvas and its tools (F, or the
     button; Esc leaves). Zoom goes through the editor's own Canvas zoom
     control, so the drawing, its saved viewpoints and the − / + buttons
     read the same value. */
  function sceneOverview(svg) {
    return {
      listen(refresh) {
        new MutationObserver(refresh).observe(svg, {childList: true, subtree: true});
      },
      async render() {
        const {width, height} = svg.viewBox.baseVal;
        if (!width || !height) return null;
        const copy = svg.cloneNode(true);
        copy.removeAttribute('style');
        const scale = 256 / Math.max(width, height);
        copy.setAttribute('width', Math.round(width * scale));
        copy.setAttribute('height', Math.round(height * scale));
        const file = new Blob([new XMLSerializer().serializeToString(copy)], {type: 'image/svg+xml'});
        const image = new Image();
        image.src = URL.createObjectURL(file);
        try {
          await image.decode();
          return {box: [0, 0, width, height], image};
        } finally { URL.revokeObjectURL(image.src); }
      }
    };
  }
  function mountCanvasView({authoring, canvasActions, zoomGroup}) {
    const port = node('render-object-viewport'), select = node('render-object-zoom');
    const MIN = 1, MAX = 8;
    const stock = new Set([...select.options].map(option => option.value));
    // A zoom between the stock steps is one option of its own, in order, so
    // − and + step from it to the stock steps either side.
    function choose(value) {
      const key = String(Math.round(value * 100) / 100);
      for (const option of [...select.options]) if (!option.hasAttribute('data-whole-sheet') && !stock.has(option.value) && option.value !== key) option.remove();
      if (![...select.options].some(option => option.value === key)) {
        const option = document.createElement('option');
        option.value = key; option.textContent = `${Math.round(value * 100)}%`;
        const after = [...select.options].find(other => Number(other.value) > value);
        select.insertBefore(option, after || null);
      }
      return key;
    }
    function zoomTo(value, at) {
      const before = Number(select.value) || 1;
      // A starter may already fit below 100%. Zooming out there must
      // never move in. At fit width keep the usual 100% wheel stop.
      const minimum = before < MIN ? Number(select.querySelector('[data-whole-sheet]')?.value) || before : MIN;
      const next = Math.max(minimum, Math.min(MAX, value));
      if (Math.abs(next - before) < 0.005) return;
      const ax = at ? at.x : port.clientWidth / 2, ay = at ? at.y : port.clientHeight / 2;
      const x = port.scrollLeft + ax, y = port.scrollTop + ay;
      select.value = choose(next);
      select.dispatchEvent(new Event('change', {bubbles: true}));
      const ratio = (Number(select.value) || next) / before;
      port.scrollLeft = x * ratio - ax; port.scrollTop = y * ratio - ay;
    }
    // A stock step chosen from the list or by − / + drops the in-between one.
    select.addEventListener('change', () => { if (stock.has(select.value)) choose(Number(select.value)); });
    const input = globalThis.CartoVoxSceneCanvas.attach(port, {select, zoomTo});
    globalThis.CartoVoxCanvasDesk.editing(input, {rail: toolRail, overview: sceneOverview(node('render-object-canvas')),
    target({id}) {
      const command = name => node("render-object-canvas").dispatchEvent(new CustomEvent("canvas-command",
        {cancelable: true, detail: {command: name, args: [id]}}));
      const editable = command("editable");
      return {editable, rotatable: editable, select: () => command("select")};
    }, layers() {
      const list = node('render-drawing-layer');
      const request = {command: 'layers', layers: []};
      node('render-object-canvas').dispatchEvent(new CustomEvent('canvas-command', {detail: request}));
      const layers = new Map(request.layers.map(layer => [layer.id, layer]));
      return [...list.options].map(option => {
        const layer = layers.get(option.value);
        return {id: option.value, name: layer?.id === 'base' && layer.name === 'Base' ? t('Base') : layer?.name ?? option.textContent, visible: layer?.visible ?? true,
          toggle(visible) {
            const previous = list.value;
            function activate(id) {
              list.value = id;
              list.dispatchEvent(new Event('change', {bubbles: true}));
            }
            activate(option.value);
            const field = node('render-layer-visible');
            field.checked = visible;
            field.dispatchEvent(new Event('change', {bubbles: true}));
            if (previous !== list.value) activate(previous);
          }};
      });
    }});
    sidebar.append(globalThis.CartoVoxCanvas.wheelControl(input));

    // Fullscreen, as the World map does it (dashboard-shell.js): the page
    // fills at once, and a native request upgrades it when granted.
    const full = make('button', 'btn btn-ghost btn-sm scene-fullscreen-toggle');
    full.type = 'button'; full.id = 'scene-fullscreen'; full.setAttribute('aria-pressed', 'false');
    full.innerHTML = '<svg class="icon icon-expand" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/></svg>'
      + '<svg class="icon icon-collapse" viewBox="0 0 24 24" aria-hidden="true" hidden><path d="M4 9h5V4M20 9h-5V4M4 15h5v5M20 15h-5v5"/></svg>'
      + '<span data-i18n="Fullscreen">Fullscreen</span>';
    zoomGroup.after(full);
    let fallback = false, request = 0;
    const isFull = () => document.fullscreenElement === authoring || fallback;
    function sync() {
      const on = isFull();
      authoring.classList.toggle('is-fullscreen', on);
      document.body.classList.toggle('scene-canvas-fullscreen', on);
      document.documentElement.classList.toggle('scene-canvas-fullscreen', on);
      full.setAttribute('aria-pressed', String(on));
      const word = full.querySelector('span'), key = on ? 'Exit fullscreen' : 'Fullscreen';
      word.dataset.i18n = key; word.textContent = t(key);
      full.title = t(on ? 'Exit fullscreen (Esc)' : 'View the scene canvas fullscreen (F)');
      full.querySelector('.icon-expand').hidden = on; full.querySelector('.icon-collapse').hidden = !on;
    }
    async function toggle() {
      if (isFull()) {
        request++; fallback = false;
        if (document.fullscreenElement) try { await document.exitFullscreen(); } catch { /* already left */ }
        sync(); return;
      }
      const mine = ++request; fallback = true; sync();
      if (document.fullscreenEnabled && authoring.requestFullscreen) {
        try {
          await authoring.requestFullscreen({navigationUI: 'hide'});
          if (mine !== request) { if (document.fullscreenElement === authoring) await document.exitFullscreen(); return; }
          fallback = false; sync();
        } catch { /* The page-filling fallback stays. */ }
      }
    }
    full.addEventListener('click', toggle);
    addEventListener('atlas:interface-language-changed', sync);
    document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement) fallback = false; sync(); });
    const typing = target => target?.closest?.('input,select,textarea,[contenteditable="true"],dialog');
    document.addEventListener('keydown', event => {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === 'Escape' && isFull()) { event.preventDefault(); toggle(); return; }
      if ((event.key === 'f' || event.key === 'F') && !typing(event.target)
          && authoring.getClientRects().length && !port.hidden) { event.preventDefault(); toggle(); }
    });
    sync();
    return {toggle, leave() { if (isFull()) toggle(); }, zoomTo};
  }

  const body = node('render-studio').querySelector('.render-studio-body');
  const documents = editor.querySelector('.map-document-controls');
  const header = editor.querySelector(':scope > .scene-header');
  header.classList.add('scene-document-bar');
  const globalHeader = document.querySelector('main > .scene-header');
  const globalActions = globalHeader.querySelector('.btn-row');
  const statusAnchor = document.createTextNode('');
  node('scene-status').before(statusAnchor);

  // Save, undo and redo stay in the document's event boundary and never scroll
  // away with the inspector. The saved-map selector also stays in plain sight.
  const history = documents.querySelector('.render-command-history');
  const commands = make('div', 'scene-document-commands btn-row');
  commands.setAttribute('role', 'group');
  commands.setAttribute('aria-label', t('Save and edit history'));
  commands.append(node('btn-object-undo'), node('btn-object-redo'),
    node('btn-map-document-save'), previewButton);
  header.append(commands);
  body.prepend(header, finder);
  new ResizeObserver(() => document.documentElement.style.setProperty(
    '--scene-document-bar-h', `${header.getBoundingClientRect().height}px`)).observe(header);
  finder.prepend(node('map-document-select').closest('label'));
  const searchLabel = finder.querySelector('label[for="scene-tool-search"]');
  searchLabel.classList.add('sr-only');
  node('scene-tool-search').placeholder = t('Find a tool or setting');
  const searchResults = make('div', 'scene-search-popover');
  searchResults.append(node('scene-search-status'), node('scene-search-results'));
  finder.append(searchResults);

  const sidebar = make('aside', 'scene-task-sidebar');
  sidebar.id = 'scene-task-sidebar';
  sidebar.setAttribute('aria-label', t('Scene tools and settings'));
  sidebar.append(inspector, composition);
  // A single sidebar can scroll independently of the drawing. The existing
  // task shortcuts reveal their actual fields, without another modal or tab.
  authoring.prepend(toolRail);
  authoring.append(sidebar);
  const inspectorToggle = make('button', 'btn btn-ghost scene-inspector-toggle');
  inspectorToggle.type = 'button'; inspectorToggle.id = 'scene-inspector-toggle';
  inspectorToggle.dataset.i18n = 'Inspector';
  inspectorToggle.textContent = t('Inspector');
  inspectorToggle.setAttribute('aria-controls', `${sidebar.id} ${inspector.id}`);
  const reopen = make('button', 'canvas-dock-handle');
  reopen.type = 'button';
  reopen.id = 'scene-inspector-reopen';
  reopen.dataset.i18n = 'Inspector';
  reopen.textContent = t('Inspector');
  reopen.dataset.i18nAttrs = 'title';
  reopen.dataset.i18nTitle = 'Expand Inspector';
  reopen.title = t('Expand Inspector');
  reopen.setAttribute('aria-controls', sidebar.id);
  authoring.append(reopen);
  const showInspector = globalThis.CartoVoxCanvasDesk.dock({
    panel: sidebar, toggle: inspectorToggle, reopen,
    change(open) {
      if (open) inspector.hidden = false;
      authoring.classList.toggle('is-inspector-collapsed', !open);
    }
  });
  // The inspector's close (and Escape in it) puts only the inspector away:
  // the scene's tasks below it stay in the sidebar. The Inspector button
  // brings it back; pressed with the inspector shown, it folds the sidebar.
  function putInspectorAway() {
    inspector.hidden = true;
    inspectorToggle.setAttribute('aria-expanded', 'false');
  }
  // Explicit task/search choices reveal their controls even after a collapse.
  finder.addEventListener('click', event => {
    if (event.target.closest('nav button, #scene-search-results button')) showInspector(true);
  }, true);
  modeRow.append(inspectorToggle);
  const compact = matchMedia('(max-width: 1280px)');
  compact.addEventListener('change', () => showInspector(!compact.matches));
  showInspector(!compact.matches);
  node('scene-connections').append(node('scene-city-place'));
  const savedMaps = make('details', 'scene-task');
  savedMaps.id = 'scene-saved-maps';
  const savedTitle = document.createElement('summary');
  savedTitle.dataset.i18n = 'Saved maps and versions';
  savedTitle.textContent = t(savedTitle.dataset.i18n);
  savedMaps.append(savedTitle, documents);
  composition.append(savedMaps);
  const savedButton = make('button', 'btn btn-ghost');
  savedButton.type = 'button';
  savedButton.setAttribute('aria-controls', savedMaps.id);
  savedButton.dataset.i18n = 'Saved maps';
  savedButton.textContent = t(savedButton.dataset.i18n);
  savedButton.addEventListener('click', () => reveal(savedMaps));
  finder.querySelector('nav').append(savedButton);
  searchResults.addEventListener('click', event => {
    if (!event.target.closest('button')) return;
    node('scene-tool-search').value = '';
    node('scene-tool-search').dispatchEvent(new Event('input', {bubbles: true}));
  });

  const zoom = node('render-object-view-controls');
  const canvasActions = document.querySelector('.scene-canvas-actions');
  canvasActions.classList.add('scene-canvas-view-bar');
  const floors = node('render-scene-level').closest('label');
  floors.classList.add('scene-floor-picker');
  floors.hidden = node('render-scene-level').options.length < 2;
  canvasActions.prepend(zoom, floors);
  const fullscreen = mountCanvasView({authoring, canvasActions, zoomGroup: zoom});
  const footer = make('footer', 'scene-document-status');
  footer.setAttribute('aria-label', t('Document status'));
  footer.append(node('map-document-status'), node('render-command-history-status'),
    node('render-progress'));
  history.remove(); // Empty presentation wrapper; its controls now live above.
  body.append(footer);

  // Preview shares the main drawing space. Connections, fog and export controls
  // remain usable beside it, and the existing preview image still owns its pins.
  const preview = make('section', 'scene-preview-surface');
  preview.setAttribute('aria-label', t('Scene composition preview'));
  preview.hidden = true;
  const previewHead = make('div', 'scene-preview-head');
  const previewTitle = document.createElement('strong');
  previewTitle.textContent = t('Composition preview');
  previewHead.append(previewTitle, backToTools);
  const previewBody = make('div', 'scene-preview-body');
  const position = node('render-position-target').closest('label');
  const positionNote = position.nextElementSibling;
  const previewStage = node('render-preview-img').closest('.hotspot-stage');
  previewBody.append(node('render-warnings'), position, positionNote, previewStage,
    node('scene-output'));
  preview.append(previewHead, previewBody);
  canvasColumn.append(preview);
  let previewDismissed = false;
  function showPreview(show, {output = false} = {}) {
    preview.hidden = !show;
    canvasColumn.classList.toggle('is-previewing', show);
    for (const child of canvasColumn.children) if (child !== preview) child.inert = show;
    previewStage.hidden = show && output;
    if (show && !output) node('scene-output').hidden = true;
    if (show) { previewBody.scrollTop = 0; canvasColumn.scrollTop = 0; }
  }
  for (const button of [previewButton, node('scene-map-open')]) button.addEventListener('click', () => {
    previewDismissed = false; showPreview(true);
  });
  node('render-preview-img').addEventListener('load', () => {
    if (!previewDismissed && !node('render-preview-img').classList.contains('hidden')) showPreview(true);
  });
  const dismissPreview = () => { previewDismissed = true; showPreview(false); };
  backToTools.addEventListener('click', dismissPreview);
  toolRail.addEventListener('click', dismissPreview);
  preview.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented) {
      event.preventDefault(); dismissPreview(); previewButton.focus();
    }
  });
  node('scene-output').addEventListener('load', () => {
    if (!node('scene-output').hidden) showPreview(true, {output: true});
  });
  // Scene switching and returning to the library retain one set of navigation
  // controls and restore their original location. Nothing is cloned or deleted.
  function syncPage() {
    const editing = !editor.hidden;
    document.body.classList.toggle('scene-desk-open', editing);
    document.documentElement.classList.toggle('scene-desk-open', editing);
    if (editing) {
      header.prepend(globalActions);
      footer.append(node('scene-status'));
    } else {
      globalHeader.append(globalActions);
      statusAnchor.after(node('scene-status'));
      showPreview(false);
      fullscreen.leave();
    }
  }
  new MutationObserver(syncPage).observe(editor, {attributes: true, attributeFilter: ['hidden']});
  syncPage();
  // A viewpoint is a way of looking at the drawing, so going to one (a pin on
  // the preview, or Go to in Viewpoints) puts the drawing back on screen.
  return {refresh() { previewDismissed = false; showPreview(false); sidebar.scrollTop = 0; },
    closePreview: dismissPreview, putInspectorAway};
}};

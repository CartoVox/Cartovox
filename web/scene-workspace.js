/* Scene-only presentation. Move existing controls; retain their listeners and data. */
'use strict';
window.AtlasSceneWorkspace = {init() {
  const node = id => document.getElementById(id);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const said = key => t(key);
  /* Words that stand for the life of the page are written in English and
     marked, as the markup's are, so the catalogue says them now and again
     whenever the language changes. */
  const marked = (element, key) => {element.textContent = key; element.dataset.i18n = key; return element;};
  const named = (element, attribute, key) => {
    const names = new Set((element.dataset.i18nAttrs || '').split(' ').filter(Boolean)).add(attribute);
    element.dataset.i18nAttrs = [...names].join(' ');
    element.setAttribute(attribute, key);
    return element;
  };
  const editor = node('scene-editor');
  const composition = node('render-composition-controls');
  const objects = editor.querySelector('.render-object-editor');
  function group(id, title, items, help = '') {
    const panel = document.createElement('details'); panel.id = id; panel.className = 'scene-task';
    const summary = marked(document.createElement('summary'), title); panel.append(summary);
    if (help) { const note = marked(document.createElement('p'), help); note.className = 'scene-task-help'; panel.append(note); }
    for (const item of items) if (item) panel.append(item);
    return panel;
  }
  function wrap(id, title, items, help) {
    const first = items.find(Boolean); const marker = document.createTextNode(''); first.before(marker);
    const panel = group(id, title, items, help); marker.replaceWith(panel); return panel;
  }
  const appearance = editor.querySelector('.render-appearance');
  const artDirection = node('render-art-direction-panel');
  const showcaseReview = node('render-showcase-review-panel');
  const scene = editor.querySelector('.render-scene-controls');
  scene.id = 'scene-canvas-settings';
  const canvasGuide = scene.querySelector('.side-note');
  wrap('scene-canvas-guide', 'How canvas proportions and units work', [canvasGuide]);
  marked(scene.querySelector('summary'), 'Canvas, grid and starting layout');
  composition.insertBefore(scene, objects);
  const layers = node('render-layers');
  const layerNotes = [];
  for (let item = layers.previousElementSibling; item && item !== appearance; item = item.previousElementSibling) layerNotes.unshift(item);
  layerNotes.push(layers);
  const look = group('scene-look', 'Layers and appearance', [artDirection, showcaseReview, appearance, ...layerNotes]);
  appearance.open = false; composition.insertBefore(look, objects);
  objects.id = 'scene-draw';
  objects.querySelector('.render-drawing-layers').open = false;
  wrap('scene-brush-settings', 'Brush colour and softness', [node('render-brush-color').closest('.render-row')]);
  wrap('scene-object-effects', 'Texture, blending and shadows', [node('render-object-dash').closest('.render-row'),
    node('render-object-dash').closest('.render-row').nextElementSibling]);
  // The selected object's fields are the shared object panel's groups
  // (object-panel.js), as the Sculptor's selected feature is.
  const objectPanel = window.AtlasObjectPanel;
  const fields = node('render-object-fields');
  const fieldRow = fields.querySelector(':scope > .render-row');
  const fieldGroup = (title, ids) => {
    const row = document.createElement('div'); row.className = 'render-row object-panel-fields';
    for (const id of ids) row.append(node(id).closest('label'));
    return objectPanel.group(document, {title, items: [row]});
  };
  const inkGroup = fieldGroup('Ink and fill', ['render-object-opacity', 'render-object-width', 'render-object-stroke', 'render-object-fill']);
  fieldRow.replaceWith(fieldGroup('Name and placement', ['render-object-name', 'render-object-x', 'render-object-y',
    'render-object-size', 'render-object-aspect', 'render-object-across', 'render-object-down', 'render-object-angle',
    'render-object-shear_x', 'render-object-shear_y']), inkGroup);
  // A field added later without a group still shows, after the groups.
  if (fieldRow.children.length) inkGroup.after(fieldRow);
  for (const row of fields.querySelectorAll('.render-row')) row.classList.add('object-panel-fields');
  const propertyGroup = objectPanel.group(document, {id: 'scene-object-properties', title: 'Selected object properties',
    folding: true, className: 'scene-task'});
  fields.before(propertyGroup); propertyGroup.append(fields);
  node('scene-object-effects').classList.add('object-panel-group');
  node('scene-object-effects').querySelector(':scope > summary').classList.add('object-panel-group-title');
  wrap('scene-transform-guide', 'How to move, resize and rotate', [node('render-transform-help')]);
  const selection = node('render-selection-scale').closest('.render-row');
  wrap('scene-selection-transform', 'Exact selection scale and rotation', [selection]);
  // The fog of war (scene-fog.js) is made beside the hotspots and goes with
  // them: left behind, it ended up inside the hidden preview and could not
  // be reached until a preview was open.
  const navigation = group('scene-connections', 'Scene connections', [node('scene-navigation'), node('scene-context'), node('scene-hotspots'), node('scene-fog'), node('scene-atlas-source')]);
  composition.append(navigation);
  node('scene-context').open = false;
  const backupRow = node('scene-backup').parentElement;
  node('scene-title').after(node('scene-back'));
  const play = node('scene-open-tabletop');
  node('scene-back').after(play);
  const badge = document.createElement('span');
  badge.className = 'save-state'; badge.id = 'scene-save-state';
  node('scene-title').after(badge);
  const line = node('map-document-status');
  function playState() {
    const saved = line.dataset.saveState === 'saved';
    const dirty = ['pending', 'error'].includes(line.dataset.saveState);
    badge.dataset.saveState = line.dataset.saveState;
    badge.textContent = saved ? t('Saved · version {version}', {version: line.dataset.saveVersion})
      : dirty ? t('Changes not saved yet') : t('Opening…');
    play.dataset.i18n = dirty ? 'Save and play' : 'Play on tabletop';
    play.textContent = t(play.dataset.i18n);
    play.title = saved ? t('Play saved version {version}.', {version: line.dataset.saveVersion})
      : t('Save the current edits before opening this map on the table.');
    play.disabled = !saved && !dirty;
  }
  new MutationObserver(playState).observe(line, {attributes: true, attributeFilter: ['data-save-state', 'data-save-version']});
  addEventListener('atlas:interface-language-changed', playState);
  playState();
  const exportRow = node('btn-render-preview').parentElement;
  // Preview is always reachable, even when export options are closed.
  const previewButton = node('btn-render-preview');
  /* One brass action per screen. In a scene that is Preview composition, the
     drawing of the finished scene, so the Render Studio's own primaries
     (they lead their panels in the world editor) step down to secondary
     here, including the View buttons it writes into the bundle list. */
  const stepDown = root => {
    for (const control of root.querySelectorAll('.btn-primary')) control.classList.replace('btn-primary', 'btn-secondary');
  };
  stepDown(editor);
  new MutationObserver(() => stepDown(node('render-list'))).observe(node('render-list'), {childList: true, subtree: true});
  previewButton.classList.replace('btn-ghost', 'btn-primary');
  const outputControls = node('render-resolution').closest('.render-row');
  const exportPanel = group('scene-export', 'Export and backups', [outputControls, editor.querySelector('.render-recipes'),
    node('render-output-summary'), exportRow, node('render-list'), backupRow, node('scene-transfer-status'), node('scene-vtt'),
    // The room key (16011c962) downloads beside the tabletop export; left
    // where the markup has it, it stood above the scene's own header.
    node('scene-room-key'), editor.querySelector('.scene-backup-help')]);
  // Keep the paper selector common to both editions. Move the original
  // buttons so keyboard shortcuts and export handlers stay attached.
  const roomKey = exportPanel.querySelector('#scene-room-key');
  const copies = document.createElement('div');
  copies.className = 'btn-row';
  copies.append(...roomKey.querySelectorAll('[id^="scene-room-key-players"]'));
  roomKey.append(marked(document.createElement('h3'), 'Player exports'), copies);
  roomKey.querySelector('#scene-room-key-md').parentElement.before(marked(document.createElement('h3'), 'Game master'));
  const share = backupRow.querySelector('#scene-discover-share');
  exportRow.append(share);
  outputControls.before(marked(document.createElement('h3'), 'Picture'));
  backupRow.before(marked(document.createElement('h3'), 'Editable scene · GM only'));
  exportPanel.querySelector('#scene-vtt').before(marked(document.createElement('h3'), 'VTT package'));
  const present = marked(document.createElement('button'), 'Play on tabletop');
  present.type = 'button'; present.className = 'btn btn-secondary';
  present.addEventListener('click', () => play.click());
  exportPanel.append(marked(document.createElement('h3'), 'Player presentation'), present);
  const recipes = exportPanel.querySelector('.render-recipes');
  wrap('scene-reusable-recipes', 'Reusable scene recipes', [recipes]);
  composition.append(exportPanel);
  exportPanel.prepend(editor.querySelector('.render-scope'));
  node('render-base-note').hidden = true;
  const previewBar = document.createElement('div'); previewBar.className = 'btn-row scene-preview-actions';
  previewBar.append(previewButton); composition.append(previewBar);
  for (const item of [node('render-warnings'), node('render-progress'), node('render-position-target').closest('label'),
      node('render-position-target').closest('label').nextElementSibling, node('render-preview-img').closest('.hotspot-stage')]) composition.append(item);
  const caption = node('render-captions').closest('details'); caption.id = 'scene-captions';
  // Stable workflow order, independent of the world editor's layout.
  for (const item of [scene, objects, caption, look, navigation, exportPanel]) composition.insertBefore(item, previewBar);
  for (const panel of [scene, objects, caption, look, navigation, exportPanel]) panel.classList.add('scene-task');
  // A scene is a visual workspace, so opening one should reveal the drawing
  // rather than a setup form. Canvas and grid remain one click away in the
  // task bar, while the existing authoring controls and storage stay intact.
  scene.open = true;
  objects.open = false;

  const helpText = {
    'render-scene-columns': ['Grid columns across canvas', 'Rows follow the canvas proportions.'],
    'render-scene-cell_size': ['Distance per grid cell'],
    'render-scene-opacity': ['Grid opacity (0–1)'],
    'render-object-snap': ['Grid snap (% of canvas width)', 'Separate from the encounter grid; 0 places freely.'],
    'render-object-aspect': ['Width multiplier'],
    'render-selection-scale': ['Selection size multiplier'],
    'render-object-blend': ['How artwork overlaps', 'Erase removes earlier artwork in the same drawing layer.'],
    'render-layer-opacity': ['Layer opacity (0–1)'],
    'render-layer-blend': ['Blend with layers below'],
    'render-lighting-darkness': ['Overall darkness (0–0.95)', 'Darkens everything outside your placed lights.'],
    'render-light-radius': ['Light radius (% canvas width)'],
    'render-object-blur': ['Soft edges (pixels at 1K)', 'Measured at a 1,000 px canvas; scales with the export.'],
    'render-object-x': ['Position from left (%)'],
    'render-object-y': ['Position from top (%)'],
  };
  for (const [id, [name, text]] of Object.entries(helpText)) {
    const control = node(id); const label = control.closest('label');
    const oldText = [...label.childNodes].find(part => part.nodeType === Node.TEXT_NODE && part.textContent.trim());
    if (oldText) {oldText.textContent = name + ' '; label.dataset.i18n = name;}
    if (!text) continue;
    // On hover (this page has no hint layer, so a native title), and read
    // with the control for a screen reader.
    named(label, 'title', text);
    const note = marked(document.createElement('span'), text); note.id = id + '-help'; note.className = 'sr-only';
    label.append(note);
    control.setAttribute('aria-describedby', [control.getAttribute('aria-describedby'), note.id].filter(Boolean).join(' '));
  }
  const modeHelp = document.createElement('p'); modeHelp.id = 'scene-tool-help'; modeHelp.className = 'scene-task-help'; modeHelp.setAttribute('role','status');
  node('render-object-mode').closest('.render-row').after(modeHelp);
  modeHelp.after(node('render-object-viewport'));
  node('render-object-viewport').after(node('btn-object-add').parentElement);
  const modes = {
    select: 'Handles resize; the round handle rotates.',
    place: 'Click the canvas to place it.',
    structure: 'Click the canvas to place a copy.',
    light: 'Click empty map space to add a light.',
    room: 'Drag to lay floor (Shift for a round room); Alt-drag clears it; click a wall to add or remove a door, or drag along it for doors; or describe a whole dungeon.',
    path: 'Enter or Finish drawing ends the path.',
    polygon: 'Finish drawing closes the area.',
    curve: 'Finish drawing ends the curve.',
    'curve-polygon': 'Finish drawing closes the area.',
    brush: 'Drag to paint; Paint with chooses a colour or a texture.',
    eraser: 'The eraser is an object: undo, move or delete it.',
    'mask-erase': 'Hides parts of the selected object only.',
    'mask-restore': 'Reveals the masked object again.',
    'layer-mask-erase': 'Hides parts of the whole active layer.',
    'layer-mask-restore': 'Reveals the masked layer again.',
    vertices: 'Drag the points of the selected shape.'
  };
  /* The help line under the toolbar, in the interface's language. */
  function toolHelp() {
    const text = modes[node('render-object-mode').value];
    modeHelp.textContent = text ? said(text) : '';
  }
  node('render-object-mode').addEventListener('change', toolHelp); toolHelp();
  addEventListener('atlas:interface-language-changed', toolHelp);

  // Keep the map in view while the author changes tools or edits a selection.
  // These are the existing controls moved into one contextual workspace; their
  // editor listeners and saved data contracts remain authoritative.
  const authoring = document.createElement('section');
  authoring.id = 'scene-authoring-workspace'; authoring.className = 'scene-authoring-workspace';
  named(authoring, 'aria-label', 'Scene canvas and contextual inspector');
  const canvasColumn = document.createElement('section');
  canvasColumn.className = 'scene-canvas-column'; named(canvasColumn, 'aria-label', 'Scene canvas');
  const toolRail = document.createElement('div'); toolRail.className = 'scene-tool-rail canvas-tool-column';
  toolRail.setAttribute('aria-orientation', 'vertical');
  toolRail.setAttribute('role', 'toolbar'); named(toolRail, 'aria-label', 'Canvas tools');
  const primaryModes = [
    ['select', 'Select', 'Select, move, resize or rotate artwork'],
    ['place', 'Stamp', 'Place the chosen stamp, shape or imported artwork'],
    ['room', 'Room', 'Drag to lay a room or corridor with its walls, or press Enter and use the arrow keys; click a wall for a door'],
    ['path', 'Path / wall', 'Draw a route, wall or open line'],
    ['polygon', 'Area', 'Draw a closed filled area'],
    ['brush', 'Brush', 'Paint a freehand stroke'],
    ['eraser', 'Erase', 'Paint an editable object that removes earlier artwork in its layer'],
  ];
  const modeButtons = new Map();
  for (const [value, label, description] of primaryModes) {
    const button = document.createElement('button'); button.type = 'button';
    button.className = 'scene-tool-button'; button.dataset.sceneMode = value;
    button.dataset.shortcutLabel = label;
    const hint = document.createElement('kbd');
    hint.setAttribute('aria-hidden', 'true');
    button.append(hint);
    // The name says the tool and what it does; said again with the language.
    const spoken = () => button.setAttribute('aria-label', t('{tool}: {description}', {tool: t(label), description: t(description)}));
    spoken(); addEventListener('atlas:interface-language-changed', spoken);
    modeButtons.set(value, button); toolRail.append(button);
  }
  const modeRow = node('render-object-mode').closest('.render-row');
  const modeLabel = node('render-object-mode').closest('label');
  const kindLabel = node('render-object-kind').closest('label');
  const authoringMarker = document.createTextNode(''); modeRow.before(authoringMarker);
  const modeText = [...modeLabel.childNodes].find(part => part.nodeType === Node.TEXT_NODE && part.textContent.trim());
  if (modeText) {modeLabel.dataset.i18n = 'All canvas tools'; modeText.textContent = `${modeLabel.dataset.i18n} `;}
  named(modeLabel, 'title', 'Also curves, masks and point editing');
  const canvasActions = node('btn-object-add').parentElement;
  canvasActions.classList.add('scene-canvas-actions');
  const canvasStatus = document.createElement('div'); canvasStatus.className = 'scene-canvas-status';
  for (const item of [node('render-drawing-status'), node('render-transform-status'), node('render-art-snap-status')]) canvasStatus.append(item);
  /* The first minute: an empty scene offers one-click places a writer or GM
     would recognise, using the same starting layouts and undo as the Canvas
     task. They go once the scene has anything on it, so they never crowd a
     scene being drawn. */
  /* The time of day is a scene's sun and ambience together; the choices are
     the ones the catalog already speaks, so no new words are needed. */
  const timeLabel = document.createElement('label'); timeLabel.className = 'scene-time-of-day';
  const timeCaption = marked(document.createElement('span'), 'Time of day');
  const timeSelect = document.createElement('select'); timeSelect.id = 'scene-time-of-day';
  for (const [value, label] of [['custom', 'Custom'], ['morning', 'Morning'], ['day', 'Day'], ['evening', 'Evening'], ['night', 'Night']]) {
    const option = new Option(t(label), value); option.dataset.i18n = label; timeSelect.append(option);
  }
  timeSelect.value = 'custom';
  timeSelect.addEventListener('change', () => {
    if (timeSelect.value !== 'custom') globalThis.CartoVoxSceneStudio?.timeOfDay(timeSelect.value);
  });
  named(timeSelect, 'title', 'Changes the light in this scene. The campaign clock stays where it is.');
  timeLabel.append(timeCaption, timeSelect);
  // Undo, Redo or a History jump moves the sun back: the picker follows it.
  globalThis.CartoVoxSceneStudio?.history?.()?.subscribe?.(() => {
    timeSelect.value = globalThis.CartoVoxSceneStudio?.timeOfDayNow?.() || 'custom';
  });
  editor.querySelector(':scope > .scene-header')?.append(timeLabel);
  const quickStart = document.createElement('section'); quickStart.id = 'scene-quick-start'; quickStart.className = 'scene-quick-start';
  named(quickStart, 'aria-label', 'Start with');
  const quickTitle = marked(document.createElement('strong'), 'Start with');
  const quickRow = document.createElement('div'); quickRow.className = 'btn-row';
  // The same wide layout the default canvas will open. Draw its ground and
  // silhouettes without loading textures or mutating the active document.
  function thumbnail(value) {
    const canvas = document.createElement('canvas');
    canvas.width = 320; canvas.height = 160;
    canvas.setAttribute('aria-hidden', 'true');
    const ctx = canvas.getContext('2d');
    if (!ctx) return canvas;
    ctx.scale(.32, .32);
    if (value === 'blank') {
      ctx.strokeStyle = getComputedStyle(document.body).color;
      ctx.globalAlpha = .3; ctx.lineWidth = 2;
      for (let x = 0; x < 1000; x += 50) ctx.strokeRect(x, 0, 50, 500);
      for (let y = 0; y < 500; y += 50) ctx.strokeRect(0, y, 1000, 50);
      return canvas;
    }
    for (const item of AtlasRenderScenes.layout(value, {angle: 0, aspect: 1})) {
      ctx.save();
      ctx.translate(item.x * 10, item.y * 5);
      ctx.rotate(item.angle * Math.PI / 180);
      const w = item.size * item.aspect * 5, h = item.size * 5;
      ctx.fillStyle = item.fill || item.stroke;
      ctx.strokeStyle = item.stroke || item.fill;
      ctx.lineWidth = Math.max(2, item.width || 0);
      ctx.beginPath();
      if (item.points?.length) {
        for (const [x, y] of item.points) ctx.lineTo(x * w, y * h);
        if (item.kind === 'polygon') ctx.closePath();
      } else if (/canopy|ellipse|barrel|well|round/.test(item.kind)) {
        ctx.ellipse(0, 0, w, h, 0, 0, Math.PI * 2);
      } else ctx.rect(-w, -h, 2 * w, 2 * h);
      if (item.kind !== 'path' && item.kind !== 'line') ctx.fill();
      ctx.stroke();
      ctx.restore();
    }
    return canvas;
  }
  node('scene-choose-blank').prepend(thumbnail('blank'));
  for (const [value, label] of [['tavern', 'Tavern street'], ['market', 'Market'], ['gate', 'Castle'], ['harbour', 'Harbour'], ['battlefield', 'Battlefield']]) {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'btn btn-ghost scene-quick-start-choice';
    button.dataset.sceneQuick = value; button.textContent = label; button.dataset.i18n = label;
    button.addEventListener('click', () => quickChoice(value));
    quickRow.append(button);
    // Use the same canvas, name, grid validation and world link as a blank scene.
    const start = document.createElement('button');
    start.append(thumbnail(value), marked(document.createElement('span'), label));
    start.type = 'submit'; start.setAttribute('form', 'scene-create');
    start.className = 'btn btn-secondary'; start.dataset.starter = value;
    node('scene-starter-choices').append(start);
  }
  /* A scene just created is still being read for a moment after its editor
     shows (scene-studio.js openScene marks it data-opening): a place laid
     then was replaced by the scene as it was read. A
     choice made while it opens waits, says so, and is laid once it is
     ready; it is never lost. */
  const quickWait = document.createElement('span'); quickWait.className = 'scene-quick-start-wait';
  quickWait.setAttribute('role', 'status'); quickWait.hidden = true; marked(quickWait, 'Getting ready…');
  let quickQueued = null;
  const editorOpening = () => editor?.dataset.opening === 'true';
  function quickChoice(value) {
    if (editorOpening()) {
      quickQueued = value;
      quickWait.hidden = false;
      for (const choice of quickRow.querySelectorAll('[data-scene-quick]')) {
        choice.setAttribute('aria-pressed', String(choice.dataset.sceneQuick === value));
      }
      return;
    }
    layQuick(value);
  }
  if (editor) new MutationObserver(() => {
    if (editorOpening() || !quickQueued) return;
    const value = quickQueued; quickQueued = null;
    quickWait.hidden = true;
    for (const choice of quickRow.querySelectorAll('[data-scene-quick]')) choice.removeAttribute('aria-pressed');
    // A scene that failed to open said why; nothing is laid behind it.
    if (!editor.hidden && !quickStart.hidden) layQuick(value);
  }).observe(editor, {attributes: true, attributeFilter: ['data-opening']});
  // A starter is a complete scene. Keep it in view as the dock changes,
  // until the author chooses a zoom. The drawing sets the Whole sheet step
  // after measuring its new aspect ratio and the space left by the desk.
  const zoom = node('render-object-zoom');
  let fitStarter = false;
  function showStarter() {
    if (!fitStarter || zoom.value !== '1') return;
    const whole = zoom.querySelector('[data-whole-sheet]');
    if (whole) {
      whole.selected = true;
      zoom.dispatchEvent(new Event('change', {bubbles: true}));
    }
  }
  new MutationObserver(showStarter).observe(zoom, {childList: true});
  zoom.addEventListener('change', () => {
    if (zoom.value !== '1' && !zoom.selectedOptions[0]?.hasAttribute('data-whole-sheet')) fitStarter = false;
  });
  node('btn-object-zoom-fit').addEventListener('click', () => { fitStarter = false; });
  function layQuick(value) {
    const template = node('render-scene-template');
    if (!template) return;
    template.value = value;
    template.dispatchEvent(new Event('change', {bubbles: true}));
    // The place, its time of day and its lit fires are one undo step.
    const history = globalThis.CartoVoxSceneStudio?.history?.();
    const mark = history?.state().undoCount ?? 0;
    node('btn-scene-create').click();
    const time = {tavern: 'evening', market: 'day', gate: 'morning', battlefield: 'morning', harbour: 'morning'}[value];
    if (time && globalThis.CartoVoxSceneStudio?.timeOfDay(time)) timeSelect.value = time;
    globalThis.CartoVoxSceneStudio?.lightFires();
    history?.fold(history.state().undoCount - mark);
    fitStarter = true;
    showStarter();
  }
  quickStart.append(quickTitle, quickRow, quickWait);
  /* A scene saved from a town (or one an author brought a map into) has its
     ground as a reference picture and no objects yet: it is not empty, and a
     starter would lay a tavern over the town. */
  const syncQuickStart = () => {
    const count = Number((node('render-object-count')?.textContent || '0').match(/\d+/)?.[0] || 0);
    const appearance = globalThis.CartoVoxSceneStudio?.payload?.()?.appearance;
    quickStart.hidden = Boolean(count || appearance?.reference?.data || appearance?.lighting?.lights?.length);
    if (!quickStart.hidden) fitStarter = false;
  };
  canvasColumn.append(toolRail, modeRow, modeHelp, quickStart, node('render-object-viewport'), canvasActions, canvasStatus);

  const inspector = document.createElement('aside'); inspector.id = 'scene-contextual-inspector';
  inspector.className = 'scene-contextual-inspector'; named(inspector, 'aria-label', 'Contextual inspector');
  // The shared object panel's head: kind, name (here the open tab), one line
  // of detail (what is selected), and the close last.
  const inspectorTitle = document.createElement('strong'); inspectorTitle.id = 'scene-inspector-title'; marked(inspectorTitle, 'Selection');
  const inspectorSummary = document.createElement('small'); inspectorSummary.id = 'scene-inspector-summary';
  inspectorSummary.className = 'scene-inspector-summary'; inspectorSummary.setAttribute('role', 'status');
  const inspectorHead = objectPanel.head(document, {panelName: 'Inspector', name: inspectorTitle,
    detail: inspectorSummary, className: 'scene-inspector-head'});
  const tabs = document.createElement('div'); tabs.className = 'scene-inspector-tabs'; tabs.setAttribute('role', 'tablist');
  named(tabs, 'aria-label', 'Inspector context');
  const panelSpecs = [
    ['tool', 'Tool', 'Choose artwork and adjust the active drawing tool.'],
    ['selection', 'Objects', 'Find and select artwork, including hidden or locked objects.'],
    ['arrange', 'Arrange', 'Align, group, transform and reuse the current selection.'],
    ['look', 'Look', 'Edit the active object’s name, geometry, colour and effects.'],
    ['layers', 'Layers', 'Organise drawing layers and position a reference map.'],
  ];
  const inspectorPanels = new Map(), inspectorTabs = new Map();
  for (const [key, label, description] of panelSpecs) {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'scene-inspector-tab';
    button.dataset.sceneInspector = key; marked(button, label); button.setAttribute('role', 'tab');
    button.setAttribute('aria-controls', `scene-inspector-${key}`); named(button, 'title', description);
    const panel = document.createElement('section'); panel.id = `scene-inspector-${key}`;
    panel.className = 'scene-inspector-panel'; panel.dataset.sceneInspectorPanel = key;
    panel.setAttribute('role', 'tabpanel'); named(panel, 'aria-label', label);
    tabs.append(button); inspector.append(panel);
    inspectorTabs.set(key, button); inspectorPanels.set(key, panel);
  }
  // The selection's name and the tabs stay in view while the panel below
  // them scrolls, so a field reached by search is read with what it edits.
  const inspectorTop = document.createElement('div'); inspectorTop.className = 'scene-inspector-top';
  const pin = marked(document.createElement('button'), 'Pin tab');
  pin.type = 'button'; pin.id = 'scene-pin-tab'; pin.className = 'btn btn-ghost';
  named(pin, 'title', 'Keep this inspector tab when you change tools.');
  pin.setAttribute('aria-pressed', 'false');
  pin.addEventListener('click', () => pin.setAttribute('aria-pressed', String(pin.getAttribute('aria-pressed') !== 'true')));
  inspectorHead.close.before(pin);
  inspectorTop.append(inspectorHead.element, tabs);
  inspector.prepend(inspectorTop);
  function activateInspector(key, {focus = false} = {}) {
    if (!inspectorPanels.has(key)) return;
    for (const [name, panel] of inspectorPanels) {
      const active = name === key; panel.classList.toggle('is-inactive', !active);
      panel.setAttribute('aria-hidden', String(!active)); inspectorTabs.get(name).setAttribute('aria-selected', String(active));
      inspectorTabs.get(name).tabIndex = active ? 0 : -1;
    }
    const spec = panelSpecs.find(row => row[0] === key);
    marked(inspectorTitle, spec?.[1] || 'Inspector');
    if (focus) inspectorPanels.get(key).querySelector('input:not(:disabled),select:not(:disabled),button:not(:disabled),summary')?.focus();
  }
  for (const [key, button] of inspectorTabs) button.addEventListener('click', () => activateInspector(key, {focus: true}));
  globalThis.CartoVoxCanvasDesk.tabKeys(tabs, button => activateInspector(button.dataset.sceneInspector));
  function moveTo(key, items) { const panel = inspectorPanels.get(key); for (const item of items) if (item) panel.append(item); }
  const searchRow = node('render-object-search').closest('.render-row');
  const objectListLabel = node('render-object-list').closest('label');
  const pager = node('btn-object-prev').parentElement;
  const multi = node('render-object-multi').closest('label');
  moveTo('tool', [node('btn-object-background'), node('render-object-bg-status'), objects.querySelector('.render-art-library'),
    node('render-object-zoom').closest('.render-row'), node('render-object-art-snap').closest('.render-row')?.nextElementSibling,
    node('scene-brush-settings'), node('render-mask-status').closest('details'), node('render-curve-status').closest('details'),
    node('btn-object-finish').parentElement]);
  moveTo('selection', [node('render-object-count'), searchRow, objectListLabel, node('render-object-page'), pager,
    pager.nextElementSibling, multi, objects.querySelector('.render-selection-actions')]);
  moveTo('arrange', [node('render-arrange-panel'), objects.querySelector('.render-structures'),
    node('render-group-controls'), node('render-clip-controls'), node('render-pivot-controls'), node('scene-selection-transform')]);
  const lockLabel = node('render-object-lock').closest('label');
  const selectionNote = lockLabel.nextElementSibling;
  const propertyPanel = node('scene-object-properties');
  const objectActionRow = node('btn-object-copy').parentElement;
  node('btn-object-delete').className = 'btn btn-danger btn-sm';
  objectPanel.actions(objectActionRow, {label: 'Selected object actions',
    marks: {duplicate: node('btn-object-copy'), delete: node('btn-object-delete')}});
  moveTo('look', [node('render-object-style-controls'), node('render-style-preview-controls'), node('render-side-handle-help'),
    node('scene-transform-guide'), lockLabel, selectionNote, propertyPanel, objectActionRow, objectActionRow.nextElementSibling]);
  moveTo('layers', [objects.querySelector('.render-drawing-layers'), node('render-lighting-controls'), node('render-reference-controls'), node('render-reference-alignment')]);
  authoring.append(canvasColumn, inspector); authoringMarker.replaceWith(authoring);
  // Its close, or Escape inside it, puts the inspector away and leaves the
  // sidebar's scene tasks open (scene-desk.js); focus goes back to where it
  // came from, else to the Inspector button.
  objectPanel.bind(inspector, {close: inspectorHead.close, name: inspectorTitle,
    onClose: () => desk.putInspectorAway(),
    returnFocus: () => node('scene-inspector-toggle')});

  function syncAuthoringContext({switchPanel = false} = {}) {
    const currentMode = node('render-object-mode').value;
    for (const [value, button] of modeButtons) button.setAttribute('aria-pressed', String(value === currentMode));
    kindLabel.hidden = currentMode !== 'place';
    if (node('render-object-kind-tools')) node('render-object-kind-tools').hidden = currentMode !== 'place';
    // What a drawn line or area is, on a scene (render-objects.js LINE_KINDS, AREA_KINDS).
    if (node('render-line-kind-row')) node('render-line-kind-row').hidden = !['path', 'curve'].includes(currentMode);
    if (node('render-room-use-row')) node('render-room-use-row').hidden = currentMode !== 'room';
    if (node('render-dungeon-row')) node('render-dungeon-row').hidden = currentMode !== 'room';
    if (node('render-area-kind-row')) node('render-area-kind-row').hidden = !['polygon', 'curve-polygon'].includes(currentMode);
    // render-objects.js writes the count in the reader's language and the
    // number selected beside it.
    const selectedCount = Number(node('render-object-count').dataset.selected || 0);
    const activeName = selectedCount ? node('render-object-list').selectedOptions?.[0]?.textContent?.replace(/^✓\s*/, '').replace(/\s+\[[\s\S]*$/, '') || '' : '';
    inspectorSummary.textContent = !selectedCount ? t('No objects selected.')
      : activeName ? t('{count} selected · Active: {name}.', {count: selectedCount, name: activeName})
        : t('{count} selected.', {count: selectedCount});
    if (switchPanel && pin.getAttribute('aria-pressed') !== 'true') {
      activateInspector(['select'].includes(currentMode) ? 'selection'
      : ['vertices', 'mask-erase', 'mask-restore'].includes(currentMode) ? 'look'
      : ['light', 'layer-mask-erase', 'layer-mask-restore'].includes(currentMode) ? 'layers' : 'tool');
      inspector.scrollIntoView({block: 'start'});
    }
  }
  function chooseMode(value) {
    node('render-object-mode').value = value;
    node('render-object-mode').dispatchEvent(new Event('change', {bubbles: true}));
    node('render-object-canvas').focus({preventScroll: true});
  }
  for (const [value, button] of modeButtons) button.addEventListener('click', () => chooseMode(value));
  /* One key per tool, as Dungeondraft and Foundry have them: V select,
     S stamp, R room, W path or wall, A area, B brush, E erase, L light. */
  const toolKeys = {v: 'select', s: 'place', r: 'room', w: 'path', a: 'polygon', b: 'brush', e: 'eraser', l: 'light'};
  function keyTitles() {
    for (const [key, value] of Object.entries(toolKeys)) {
      const button = modeButtons.get(value);
      if (!button) continue;
      const label = primaryModes.find(row => row[0] === value)[1];
      button.querySelector('kbd').textContent = key.toUpperCase();
      button.setAttribute('aria-keyshortcuts', key.toUpperCase());
      button.title = `${globalThis.AtlasInterfaceLanguage?.t?.(label) ?? label} (${key.toUpperCase()})`;
    }
  }
  keyTitles();
  addEventListener('atlas:interface-language-changed', keyTitles);
  document.addEventListener('keydown', event => {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
    const value = toolKeys[event.key.toLowerCase()];
    if (!value || event.target?.closest?.('input,select,textarea,[contenteditable="true"],dialog')) return;
    if (!node('render-object-canvas')?.getClientRects().length) return;
    event.preventDefault();
    chooseMode(value);
  });
  node('render-object-mode').addEventListener('change', () => syncAuthoringContext({switchPanel: true}));
  new MutationObserver(() => {syncAuthoringContext(); syncQuickStart();}).observe(node('render-object-count'), {childList: true, characterData: true, subtree: true});
  node('render-object-list').addEventListener('change', () => syncAuthoringContext());
  activateInspector('selection'); syncAuthoringContext(); syncQuickStart();

  editor.querySelector('.map-document-controls .btn-row').append(previewButton);
  editor.querySelector('.map-document-controls').append(node('render-progress'));
  let previewRequested = false;
  previewButton.addEventListener('click', () => {previewRequested = true;});
  node('render-preview-img').addEventListener('load', () => {
    if (previewRequested && !node('render-preview-img').classList.contains('hidden')) node('render-preview-img').scrollIntoView({block:'center'});
    previewRequested = false;
  });
  const finder = document.createElement('section'); finder.className = 'scene-tool-finder'; named(finder, 'aria-label', 'Find scene tools');
  finder.innerHTML = `<label for="scene-tool-search" data-i18n="Find a tool or setting">Find a tool or setting</label>
    <input id="scene-tool-search" type="search" placeholder="Try grid, shadows, import or hotspot" data-i18n-attrs="placeholder">
    <nav aria-label="Scene tasks" class="btn-row" data-i18n-attrs="aria-label"></nav>
    <p id="scene-search-status" role="status"></p><div id="scene-search-results"></div>`;
  node('render-studio').before(finder);
  // The canvas is the scene editor's primary surface. Keep it inside Render
  // Studio's event boundary (canvas keyboard shortcuts delegate there), while
  // moving it ahead of document metadata and the less frequent task panels.
  node('render-studio').querySelector('.render-studio-body').prepend(authoring);
  const backToTools = document.createElement('button'); backToTools.type = 'button';
  backToTools.className = 'btn btn-ghost'; marked(backToTools, 'Back to scene tools');
  node('render-preview-img').closest('.hotspot-stage').after(backToTools);
  backToTools.addEventListener('click', () => {node('scene-tool-search').focus(); finder.scrollIntoView({block:'start'});});
  function reveal(target) {
    const inspectorPanel = target.closest?.('[data-scene-inspector-panel]');
    if (inspectorPanel) activateInspector(inspectorPanel.dataset.sceneInspectorPanel);
    for (let parent = target; parent && parent !== editor; parent = parent.parentElement) if (parent.tagName === 'DETAILS') parent.open = true;
    let focus = target.tagName === 'DETAILS' ? target.querySelector(':scope > summary') : target;
    if (target.tagName === 'LABEL') {
      const control = target.querySelector('input,select,textarea');
      if (control && !control.matches(':disabled,[hidden]')) focus = control;
    }
    if (focus.matches(':disabled')) focus = focus.parentElement;
    if (!focus.matches('input,select,button,a,summary')) focus.tabIndex = -1;
    // A field lands with its label and value together in view (the label
    // used to sit above the visible edge), and in the inspector under the
    // selection's name and tabs, which stay put above it.
    const landing = inspectorPanel && focus.closest('label') ? focus.closest('label') : focus;
    focus.focus({preventScroll: true});
    landing.scrollIntoView({block: inspectorPanel ? 'center' : target.closest('.scene-task-sidebar') ? 'start' : 'center'});
    if (target === inspector && matchMedia('(max-width: 899px)').matches) {
      canvasColumn.scrollIntoView({block: 'start'});
    }
  }
  for (const [title, target] of [['Canvas & grid',scene],['Draw & arrange',inspector],['Text',caption],['Layers & style',look],['Connect scenes',navigation],['Export',exportPanel]]) {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'btn btn-ghost'; marked(button, title);
    button.addEventListener('click', () => reveal(target)); finder.querySelector('nav').append(button);
  }
  function search() {
    const query = node('scene-tool-search').value.trim().toLowerCase(); const results = node('scene-search-results'); results.replaceChildren();
    node('scene-search-status').textContent = ''; if (!query) return;
    const entries = [], listed = new Map(), reached = new Set();
    const text = element => {
      const clone = element.cloneNode(true); clone.querySelectorAll('input,select,textarea,option,.sr-only').forEach(child => child.remove());
      return clone.textContent.trim().replace(/\s+/g,' ');
    };
    for (const element of editor.querySelectorAll('summary,label,button')) {
      // A folded dock is opened by a result. A conditional field inside it
      // still has to be available for the current tool and selection.
      const hidden = element.closest('[hidden],.hidden');
      if (hidden && hidden !== inspector && hidden.id !== 'scene-task-sidebar') continue;
      if (finder.contains(element) || (element.closest('summary') && element.tagName !== 'SUMMARY')) continue;
      const name = element.matches('[data-scene-mode]') ? element.title : text(element);
      // A control in the inspector is under its tab there, not under a task.
      const panel = element.closest('[data-scene-inspector-panel]')?.dataset.sceneInspectorPanel;
      const task = panel ? `${t('Inspector')} · ${t(panelSpecs.find(row => row[0] === panel)?.[1] || panel)}`
        : element.closest('.scene-task')?.querySelector(':scope > summary')?.textContent || t('Saved maps');
      if (!name || !query.split(/\s+/).every(word => (name + ' ' + task).toLowerCase().includes(word))) continue;
      // One control is listed once, however many labels lead to it.
      const control = element.tagName === 'LABEL' ? element.control || element.querySelector('input,select,textarea') : null;
      if (control && reached.has(control)) continue;
      if (control) reached.add(control);
      const entry = {element, name, task, where: ''};
      const same = listed.get(task + '\n' + name);
      if (same) {
        // Two different things that read alike ("Height and shadow", the
        // section and its switch, were two identical results) say what each
        // is, or else which section each sits in.
        const kind = row => row.element.tagName === 'SUMMARY' ? said('section')
          : row.element.querySelector?.('input[type="checkbox"]') ? said('switch')
            : row.element.tagName === 'BUTTON' ? said('button') : said('setting');
        const section = row => {
          const holder = row.element.tagName === 'SUMMARY' ? row.element.parentElement?.parentElement : row.element.parentElement;
          const summary = holder?.closest('details')?.querySelector(':scope > summary');
          const words = summary ? text(summary) : '';
          return words === row.task ? '' : words;
        };
        if (kind(same) !== kind(entry)) {
          same.kind = kind(same); entry.kind = kind(entry);
        } else {
          same.where = same.where || section(same);
          entry.where = section(entry);
          if (entry.where === same.where) continue;
        }
      } else listed.set(task + '\n' + name, entry);
      entries.push(entry);
    }
    node('scene-search-status').textContent = !entries.length ? t('No matching tool.')
      : entries.length > 12 ? t('{count} matches; showing 12.', {count: entries.length}) : t('{count} {count|one:match|other:matches}.', {count: entries.length});
    for (const {element, name, task, where, kind} of entries.slice(0,12)) {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'btn btn-ghost'; button.textContent = [task, where && where !== name ? where : '', kind ? `${name} (${kind})` : name].filter(Boolean).join(' → ');
      button.addEventListener('click', () => reveal(element.tagName === 'SUMMARY' ? element.parentElement : element)); results.append(button);
    }
  }
  node('scene-tool-search').addEventListener('input', search);
  node('scene-tool-search').addEventListener('keydown', event => { if (event.key === 'Escape') {event.target.value = ''; search();} });
  const desk = window.AtlasSceneDesk.mount({editor, authoring, canvasColumn,
    toolRail, inspector, finder, composition, modeRow, previewButton, backToTools, reveal});
  return {closePreview: () => desk.closePreview(), refresh() {
    fitStarter = false;
    desk.refresh();
    previewRequested = false;
    // Keep any task the author deliberately opened visible while moving among
    // parent and child scenes. Initial disclosure is established above; a
    // scene switch must not erase that working context.
    scene.open = true;
    toolHelp(); activateInspector('selection'); syncAuthoringContext(); syncQuickStart();
    node('scene-tool-search').value = ''; search();
  }};
}};

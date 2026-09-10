/* Scene-only presentation. Move existing controls; retain their listeners and data. */
'use strict';
window.AtlasSceneWorkspace = {init() {
  const node = id => document.getElementById(id);
  const editor = node('scene-editor');
  const composition = node('render-composition-controls');
  const objects = editor.querySelector('.render-object-editor');
  function group(id, title, items, help = '') {
    const panel = document.createElement('details'); panel.id = id; panel.className = 'scene-task';
    const summary = document.createElement('summary'); summary.textContent = title; panel.append(summary);
    if (help) { const note = document.createElement('p'); note.className = 'scene-task-help'; note.textContent = help; panel.append(note); }
    for (const item of items) if (item) panel.append(item);
    return panel;
  }
  function wrap(id, title, items, help) {
    const first = items.find(Boolean); const marker = document.createTextNode(''); first.before(marker);
    const panel = group(id, title, items, help); marker.replaceWith(panel); return panel;
  }
  const appearance = editor.querySelector('.render-appearance');
  const scene = editor.querySelector('.render-scene-controls');
  scene.id = 'scene-canvas-settings';
  const canvasGuide = scene.querySelector('.side-note');
  wrap('scene-canvas-guide', 'How canvas proportions and units work', [canvasGuide]);
  const setupHint = document.createElement('p'); setupHint.className = 'scene-task-help';
  setupHint.textContent = 'Choose a layout or keep the blank canvas. Layouts add artwork to what is already here. Apply scene settings updates paper and grid.';
  scene.querySelector('summary').after(setupHint);
  scene.querySelector('summary').textContent = 'Canvas, grid and starting layout';
  composition.insertBefore(scene, objects);
  const layers = node('render-layers');
  const layerNotes = [];
  for (let item = layers.previousElementSibling; item && item !== appearance; item = item.previousElementSibling) layerNotes.unshift(item);
  layerNotes.push(layers);
  const look = group('scene-look', 'Layers and appearance', [appearance, ...layerNotes],
    'Drawing layers organize your objects. Export layers decide which ingredients appear in the finished image.');
  appearance.open = false; composition.insertBefore(look, objects);
  objects.id = 'scene-draw';
  objects.querySelector('.render-drawing-layers').open = false;
  wrap('scene-brush-settings', 'Brush color and softness', [node('render-brush-color').closest('.render-row')]);
  wrap('scene-object-effects', 'Texture, blending and shadows', [node('render-object-dash').closest('.render-row'),
    node('render-object-dash').closest('.render-row').nextElementSibling]);
  wrap('scene-object-properties', 'Selected object properties', [node('render-object-fields')],
    'Select an object first. Drag it on the canvas for placement, or use these exact values and choose Apply object changes.');
  wrap('scene-transform-guide', 'How to move, resize and rotate', [node('render-transform-help')]);
  const selection = node('render-selection-scale').closest('.render-row');
  wrap('scene-selection-transform', 'Exact selection scale and rotation', [selection]);
  const navigation = group('scene-connections', 'Scene connections', [node('scene-navigation'), node('scene-context'), node('scene-hotspots')],
    'Organize parent and child scenes, link this scene to a world, or add clickable entrances to other scenes.');
  composition.append(navigation);
  node('scene-context').open = false;
  const backupRow = node('scene-backup').parentElement;
  node('scene-title').after(node('scene-back'));
  const exportRow = node('btn-render-preview').parentElement;
  // Preview is always reachable, even when export options are closed.
  const previewButton = node('btn-render-preview');
  const outputControls = node('render-resolution').closest('.render-row');
  const exportPanel = group('scene-export', 'Export and backups', [outputControls, editor.querySelector('.render-recipes'),
    node('render-output-summary'), exportRow, node('render-list'), backupRow, node('scene-transfer-status'), editor.querySelector('.scene-backup-help')],
    'Create a render bundle for finished images and editable layers. Export a scene backup to keep an editable project, or a scene tree to include its children.');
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
  scene.open = true;

  const helpText = {
    'render-scene-columns': ['Grid columns across canvas', 'More columns make smaller cells. Rows follow the canvas proportions.'],
    'render-scene-cell_size': ['Distance per grid cell', 'The real or game distance represented by one grid cell, in the scene unit you choose.'],
    'render-scene-opacity': ['Grid opacity (0–1)', '0 hides the grid ink; 1 makes it fully opaque.'],
    'render-object-snap': ['Grid snap (% of canvas width)', '0 allows free placement. A larger value moves objects in larger steps; this is separate from the encounter grid.'],
    'render-object-aspect': ['Width multiplier', '1 keeps the original width. 2 doubles the width while keeping the height.'],
    'render-selection-scale': ['Selection size multiplier', '1 keeps the size. 2 doubles it. Applies to the selected objects together.'],
    'render-object-blend': ['How artwork overlaps', 'Multiply darkens earlier artwork; Screen lightens it. Erase removes earlier artwork in the object stack.'],
    'render-object-blur': ['Soft edges (pixels at 1K)', 'Blur at a 1,000-pixel canvas width. The effect scales with export size.'],
    'render-object-x': ['Position from left (%)', '0 is the left edge; 50 is the center; 100 is the right edge.'],
    'render-object-y': ['Position from top (%)', '0 is the top edge; 50 is the center; 100 is the bottom edge.'],
  };
  for (const [id, [name, text]] of Object.entries(helpText)) {
    const control = node(id); const label = control.closest('label');
    const oldText = [...label.childNodes].find(part => part.nodeType === Node.TEXT_NODE && part.textContent.trim());
    if (oldText) oldText.textContent = name + ' ';
    const help = document.createElement('details'); help.className = 'scene-field-help';
    const summary = document.createElement('summary'); summary.textContent = 'Help'; summary.setAttribute('aria-label', 'Help: ' + name);
    const note = document.createElement('p'); note.id = id + '-help'; note.textContent = text;
    help.append(summary, note);
    const field = document.createElement('div'); field.className = 'scene-help-field';
    label.before(field); field.append(label, help);
    control.setAttribute('aria-describedby', [control.getAttribute('aria-describedby'), note.id].filter(Boolean).join(' '));
  }
  const modeHelp = document.createElement('p'); modeHelp.id = 'scene-tool-help'; modeHelp.className = 'scene-task-help'; modeHelp.setAttribute('role','status');
  node('render-object-mode').closest('.render-row').after(modeHelp);
  modeHelp.after(node('render-object-viewport'));
  node('render-object-viewport').after(node('btn-object-add').parentElement);
  const modes = {
    select: 'Click to select; drag to move. Corner handles resize and the round handle rotates.',
    place: 'Choose a stamp or shape, then click the canvas to place it.',
    structure: 'Load a reusable structure, then click the canvas to place a copy.',
    path: 'Click points to draw a path or wall. Choose Finish drawing, or press Enter on the canvas.',
    polygon: 'Click corners to draw a filled area, then choose Finish drawing.',
    curve: 'Click anchors for a smooth path, then choose Finish drawing. Edit drawing points adjusts its handles.',
    'curve-polygon': 'Click anchors for a smooth filled area, then choose Finish drawing.',
    brush: 'Drag to paint. Open Brush color and softness to change the stroke.',
    eraser: 'Drag to erase earlier artwork. The eraser is an object you can undo, move or delete.',
    'mask-erase': 'Select an unlocked object, then drag to hide parts of it. Other objects stay untouched.',
    'mask-restore': 'Select a masked object, then drag to reveal its original pixels.',
    vertices: 'Select a path or shape, then drag its drawing points. Open Curve and point editing for more actions.'
  };
  function toolHelp() { modeHelp.textContent = modes[node('render-object-mode').value] || ''; }
  node('render-object-mode').addEventListener('change', toolHelp); toolHelp();

  editor.querySelector('.map-document-controls .btn-row').append(previewButton);
  editor.querySelector('.map-document-controls').append(node('render-progress'));
  let previewRequested = false;
  previewButton.addEventListener('click', () => {previewRequested = true;});
  node('render-preview-img').addEventListener('load', () => {
    if (previewRequested && !node('render-preview-img').classList.contains('hidden')) node('render-preview-img').scrollIntoView({block:'center'});
    previewRequested = false;
  });
  const finder = document.createElement('section'); finder.className = 'scene-tool-finder'; finder.setAttribute('aria-label','Find scene tools');
  finder.innerHTML = `<label for="scene-tool-search">Find a tool or setting</label>
    <input id="scene-tool-search" type="search" placeholder="Try grid, shadows, import or hotspot" aria-describedby="scene-search-help">
    <p id="scene-search-help">Choose a task below, or search to open a setting.</p>
    <nav aria-label="Scene tasks" class="btn-row"></nav>
    <p id="scene-search-status" role="status"></p><div id="scene-search-results"></div>`;
  node('render-studio').before(finder);
  const backToTools = document.createElement('button'); backToTools.type = 'button';
  backToTools.className = 'btn btn-ghost'; backToTools.textContent = 'Back to scene tools';
  node('render-preview-img').closest('.hotspot-stage').after(backToTools);
  backToTools.addEventListener('click', () => {node('scene-tool-search').focus(); finder.scrollIntoView({block:'start'});});
  function reveal(target) {
    for (let parent = target; parent && parent !== editor; parent = parent.parentElement) if (parent.tagName === 'DETAILS') parent.open = true;
    let focus = target.tagName === 'DETAILS' ? target.querySelector(':scope > summary') : target;
    if (target.tagName === 'LABEL') {
      const control = target.querySelector('input,select,textarea');
      if (control && !control.matches(':disabled,[hidden]')) focus = control;
    }
    if (focus.matches(':disabled')) focus = focus.parentElement;
    if (!focus.matches('input,select,button,a,summary')) focus.tabIndex = -1;
    focus.focus(); focus.scrollIntoView({block:'center'});
  }
  for (const [title, target] of [['Canvas & grid',scene],['Draw & arrange',objects],['Text',caption],['Layers & style',look],['Connect scenes',navigation],['Export',exportPanel]]) {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'btn btn-ghost'; button.textContent = title;
    button.addEventListener('click', () => reveal(target)); finder.querySelector('nav').append(button);
  }
  function search() {
    const query = node('scene-tool-search').value.trim().toLowerCase(); const results = node('scene-search-results'); results.replaceChildren();
    node('scene-search-status').textContent = ''; if (!query) return;
    const entries = [];
    for (const element of editor.querySelectorAll('summary,label,button')) {
      if (finder.contains(element) || element.closest('[hidden],.hidden,.scene-field-help') || (element.closest('summary') !== null && element.tagName !== 'SUMMARY')) continue;
      const clone = element.cloneNode(true); clone.querySelectorAll('input,select,textarea,option').forEach(child => child.remove());
      const name = clone.textContent.trim().replace(/\s+/g,' ');
      const task = element.closest('.scene-task')?.querySelector(':scope > summary')?.textContent || 'Saved maps';
      if (name && query.split(/\s+/).every(word => (name + ' ' + task).toLowerCase().includes(word))) entries.push({element, name, task});
    }
    node('scene-search-status').textContent = entries.length ? `${entries.length} matches${entries.length > 12 ? '; showing the first 12. Narrow your search for more.' : '.'}` : 'No matching tool. Try grid, brush, layers, import or hotspot.';
    for (const {element, name, task} of entries.slice(0,12)) {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'btn btn-ghost'; button.textContent = task + ' → ' + name;
      button.addEventListener('click', () => reveal(element.tagName === 'SUMMARY' ? element.parentElement : element)); results.append(button);
    }
  }
  node('scene-tool-search').addEventListener('input', search);
  node('scene-tool-search').addEventListener('keydown', event => { if (event.key === 'Escape') {event.target.value = ''; search();} });
  return {refresh() {previewRequested = false; toolHelp(); node('scene-tool-search').value = ''; search();}};
}};

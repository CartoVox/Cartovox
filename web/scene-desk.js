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
  commands.setAttribute('aria-label', 'Save and edit history');
  commands.append(node('btn-object-undo'), node('btn-object-redo'),
    node('btn-map-document-save'), previewButton);
  header.append(commands);
  body.prepend(header, finder);
  new ResizeObserver(() => document.documentElement.style.setProperty(
    '--scene-document-bar-h', `${header.getBoundingClientRect().height}px`)).observe(header);
  finder.prepend(node('map-document-select').closest('label'));
  const searchLabel = finder.querySelector('label[for="scene-tool-search"]');
  searchLabel.classList.add('sr-only');
  node('scene-tool-search').placeholder = 'Find a tool or setting';
  const searchResults = make('div', 'scene-search-popover');
  searchResults.append(node('scene-search-status'), node('scene-search-results'));
  finder.append(searchResults);

  const sidebar = make('aside', 'scene-task-sidebar');
  sidebar.id = 'scene-task-sidebar';
  sidebar.setAttribute('aria-label', 'Scene tools and settings');
  sidebar.append(inspector, composition);
  // A single sidebar can scroll independently of the drawing. The existing
  // task shortcuts reveal their actual fields, without another modal or tab.
  authoring.prepend(toolRail);
  authoring.append(sidebar);
  const inspectorToggle = make('button', 'btn btn-ghost scene-inspector-toggle');
  inspectorToggle.type = 'button'; inspectorToggle.id = 'scene-inspector-toggle';
  inspectorToggle.textContent = 'Inspector';
  inspectorToggle.setAttribute('aria-controls', `${sidebar.id} ${inspector.id}`);
  function showInspector(show) {
    sidebar.hidden = !show;
    if (show) inspector.hidden = false;
    authoring.classList.toggle('is-inspector-collapsed', !show);
    inspectorToggle.setAttribute('aria-expanded', String(show));
  }
  // The inspector's close (and Escape in it) puts only the inspector away:
  // the scene's tasks below it stay in the sidebar. The Inspector button
  // brings it back; pressed with the inspector shown, it folds the sidebar.
  function putInspectorAway() {
    inspector.hidden = true;
    inspectorToggle.setAttribute('aria-expanded', 'false');
  }
  inspectorToggle.addEventListener('click', () => showInspector(sidebar.hidden || inspector.hidden));
  // Explicit task/search choices reveal their controls even after a collapse.
  finder.addEventListener('click', event => {
    if (event.target.closest('nav button, #scene-search-results button')) showInspector(true);
  }, true);
  modeRow.append(inspectorToggle);
  showInspector(true);
  node('scene-connections').append(node('scene-settlement-source').parentElement);
  const savedMaps = make('details', 'scene-task');
  savedMaps.id = 'scene-saved-maps';
  const savedTitle = document.createElement('summary');
  savedTitle.textContent = 'Saved maps and versions';
  savedMaps.append(savedTitle, documents);
  composition.append(savedMaps);
  const savedButton = make('button', 'btn btn-ghost');
  savedButton.type = 'button';
  savedButton.setAttribute('aria-controls', savedMaps.id);
  savedButton.textContent = 'Saved maps';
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
  canvasActions.prepend(zoom);
  const footer = make('footer', 'scene-document-status');
  footer.setAttribute('aria-label', 'Document status');
  footer.append(node('map-document-status'), node('render-command-history-status'),
    node('render-progress'));
  history.remove(); // Empty presentation wrapper; its controls now live above.
  body.append(footer);

  // Preview shares the main drawing space. Connections, fog and export controls
  // remain usable beside it, and the existing preview image still owns its pins.
  const preview = make('section', 'scene-preview-surface');
  preview.setAttribute('aria-label', 'Scene composition preview');
  preview.hidden = true;
  const previewHead = make('div', 'scene-preview-head');
  const previewTitle = document.createElement('strong');
  previewTitle.textContent = 'Composition preview';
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
    if (editing) {
      header.append(globalActions);
      footer.append(node('scene-status'));
    } else {
      globalHeader.append(globalActions);
      statusAnchor.after(node('scene-status'));
      showPreview(false);
    }
  }
  new MutationObserver(syncPage).observe(editor, {attributes: true, attributeFilter: ['hidden']});
  syncPage();
  // A viewpoint is a way of looking at the drawing, so going to one (a pin on
  // the preview, or Go to in Viewpoints) puts the drawing back on screen.
  return {refresh() { previewDismissed = false; showPreview(false); sidebar.scrollTop = 0; },
    closePreview: dismissPreview, putInspectorAway};
}};

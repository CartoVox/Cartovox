/* One panel for a selected object, wherever it is edited.

   The Sculptor's selected-feature panel (a town, a road, a story pin, a
   region on the world map) and Scene Studio's inspector (artwork on a scene
   canvas) grew apart: a different head, a different close, a delete in the
   middle of one and at the end of the other, and different keys. Both now
   build on this (FUTURE-WORKS C-15), so an object reads and behaves the same
   in either place:

   - the head: what kind of panel (an eyebrow), the object's name, one line
     of detail, and the close last, an x marked `data-panel-close` and named
     "Close <panel>" as every panel's close is (tests/test_panel_contract.py);
   - field groups: a titled group of controls, open or folding;
   - numeric and colour fields laid out on one grid (object-panel.css);
   - an action row at the foot: Duplicate first, Delete last and apart;
   - keys and focus: Escape inside the panel lets go (it presses the close),
     and focus goes back to where it was before it entered the panel, or to
     the surface's own control when that is gone. A redraw of the panel
     keeps focus on the same control, or on the name, never on nothing.

   The surfaces keep their own controls, ids and listeners; this only gives
   them one shape and one set of keys. Plain DOM, no state of its own beyond
   the focus it is returning. */
(function attachAtlasObjectPanel(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasObjectPanel = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function objectPanelModule() {
  'use strict';

  /** The close's accessible name: "Close <what this panel is>". */
  function closeLabel(panelName) {
    const name = String(panelName || '').trim();
    return name ? `Close ${name.charAt(0).toLowerCase()}${name.slice(1)}` : 'Close panel';
  }

  /* Duplicate leads the row and Delete ends it, whatever order the surface
     wrote them in; everything else keeps its place between. */
  function actionOrder(kinds) {
    const rank = kind => (kind === 'duplicate' ? 0 : kind === 'delete' ? 2 : 1);
    return kinds.map((kind, index) => ({kind, index}))
      .sort((a, b) => rank(a.kind) - rank(b.kind) || a.index - b.index)
      .map(row => row.index);
  }

  /* Whether an Escape pressed on `target` is the panel's to take. A search
     field's own Escape clears what was typed first; a chord is someone
     else's shortcut. */
  function escapeIsOurs(event) {
    if (!event || event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return false;
    if (event.altKey || event.ctrlKey || event.metaKey) return false;
    const target = event.target;
    if (target?.matches?.('input[type="search"]') && target.value) return false;
    return true;
  }

  function visible(element) {
    return Boolean(element?.isConnected && !element.closest('[hidden]')
      && element.getClientRects().length);
  }

  function make(doc, tag, className, text) {
    const element = doc.createElement(tag);
    if (className) element.className = className;
    if (text != null) element.textContent = text;
    return element;
  }

  /* The head. `name`, `detail` and `close` may be existing elements (their
     ids and listeners stay); anything not given is made. */
  function head(doc, {eyebrow, panelName, name, detail, close, className = ''} = {}) {
    const element = make(doc, 'header', `object-panel-head ${className}`.trim());
    const heading = make(doc, 'div', 'object-panel-heading');
    const type = make(doc, 'span', 'eyebrow object-panel-type', eyebrow || panelName || '');
    type.dataset.i18n = type.textContent;
    const title = name || make(doc, 'strong');
    title.classList.add('object-panel-name');
    if (!title.hasAttribute('tabindex')) title.tabIndex = -1;
    const line = detail || make(doc, 'small');
    line.classList.add('object-panel-detail');
    heading.append(type, title, line);
    const button = close || make(doc, 'button', 'icon-btn', '×');
    button.type = 'button';
    button.classList.add('object-panel-close');
    button.setAttribute('data-panel-close', '');
    button.setAttribute('aria-label', closeLabel(panelName || eyebrow));
    button.dataset.i18nAttrs = 'aria-label';
    element.append(heading, button);
    return {element, type, name: title, detail: line, close: button};
  }

  /* A titled group of controls; folding ones are a <details>. */
  function group(doc, {id, title, items = [], folding = false, open = false, className = ''} = {}) {
    const element = make(doc, folding ? 'details' : 'section', `object-panel-group ${className}`.trim());
    if (id) element.id = id;
    const heading = make(doc, folding ? 'summary' : 'span', 'object-panel-group-title', title);
    heading.dataset.i18n = title;
    element.append(heading);
    for (const item of items) if (item) element.append(item);
    if (folding) element.open = open;
    return element;
  }

  /* Make `row` the action row: kinds come from `data-object-action`
     ("duplicate", "delete", or anything else), named by `marks` when the
     surface's markup does not carry them. */
  function actions(row, {label, marks = {}} = {}) {
    row.classList.add('object-panel-actions');
    row.setAttribute('role', 'group');
    if (label) { row.setAttribute('aria-label', label); row.dataset.i18nAttrs = 'aria-label'; }
    for (const [kind, control] of Object.entries(marks)) {
      if (control) control.dataset.objectAction = kind;
    }
    const buttons = [...row.children];
    const order = actionOrder(buttons.map(button => button.dataset.objectAction || ''));
    order.forEach(index => row.append(buttons[index]));
    return row;
  }

  /* Keys and focus. `onClose` does what closing means on that surface;
     `returnFocus()` names the surface's own control for when the place
     focus came from is gone. Answers {close, keepFocus, dispose}. */
  function bind(panel, {close, name, onClose, returnFocus} = {}) {
    const doc = panel.ownerDocument;
    let opener = null;
    let holding = false;

    function settle() {
      const active = doc.activeElement;
      if (active && active !== doc.body && visible(active) && !panel.contains(active)) return;
      if (active && panel.contains(active) && visible(active)) return;
      const target = [opener, returnFocus?.()].find(candidate => visible(candidate)
        && !candidate.disabled);
      target?.focus({preventScroll: true});
    }

    function shut() {
      const had = panel.contains(doc.activeElement);
      onClose?.();
      if (had || doc.activeElement === doc.body) settle();
    }

    function onFocusIn(event) {
      holding = true;
      const from = event.relatedTarget;
      if (from && !panel.contains(from)) opener = from;
    }
    function onFocusOut(event) {
      if (event.relatedTarget && !panel.contains(event.relatedTarget)) holding = false;
    }
    function onKeyDown(event) {
      if (!escapeIsOurs(event)) return;
      if (close && (close.disabled || !visible(close))) return;
      event.preventDefault();
      shut();
    }
    function onClick(event) {
      event.preventDefault();
      shut();
    }
    // Hidden with focus inside (a selection cleared from elsewhere): the
    // browser drops focus on the page, so hand it back.
    const watch = new (doc.defaultView || globalThis).MutationObserver(() => {
      if (holding && !visible(panel)) { holding = false; settle(); }
    });
    watch.observe(panel, {attributes: true, attributeFilter: ['hidden', 'class']});

    panel.addEventListener('focusin', onFocusIn);
    panel.addEventListener('focusout', onFocusOut);
    panel.addEventListener('keydown', onKeyDown);
    close?.addEventListener('click', onClick);

    /* Redraw without losing the author's place: the same control (by
       `data-focus-key`, else id) takes focus back, else the name does. */
    function keepFocus(render) {
      const active = doc.activeElement;
      const inside = active && active !== doc.body && panel.contains(active);
      const key = inside ? (active.dataset?.focusKey || '') : '';
      const id = inside ? active.id : '';
      const result = render();
      if (!inside) return result;
      const now = doc.activeElement;
      if (now && now !== doc.body && panel.contains(now) && visible(now)) return result;
      const again = key
        ? [...panel.querySelectorAll('[data-focus-key]')].find(node => node.dataset.focusKey === key)
        : id ? doc.getElementById(id) : null;
      if (again && panel.contains(again) && visible(again) && !again.disabled) {
        again.focus({preventScroll: true});
      } else if (visible(panel) && visible(name)) {
        name.focus({preventScroll: true});
      } else {
        settle();
      }
      return result;
    }

    function dispose() {
      watch.disconnect();
      panel.removeEventListener('focusin', onFocusIn);
      panel.removeEventListener('focusout', onFocusOut);
      panel.removeEventListener('keydown', onKeyDown);
      close?.removeEventListener('click', onClick);
    }

    panel.classList.add('object-panel');
    return {close: shut, keepFocus, dispose};
  }

  return {closeLabel, actionOrder, escapeIsOurs, head, group, actions, bind};
}));

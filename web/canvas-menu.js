(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxCanvasMenu = api;
})(globalThis, function() {
  'use strict';
  function items(adapter, hit) {
    const rows = adapter.commands?.contextItems?.(hit) || [];
    const ids = new Set();
    for (const row of rows) {
      if (!row.id || ids.has(row.id) || !row.label || typeof row.run !== 'function' ||
          (row.disabled && !row.reason)) throw TypeError(row.id);
      ids.add(row.id);
    }
    return rows;
  }
  function mount(shell, target, t) {
    const {host, adapter} = shell;
    const actions = adapter.commands;
    actions.contextItems = hit => {
      const rows = [];
      const add = (id, label, run) => rows.push({id, label: t(label), run});
      if (hit) {
        const {select, editable, rotatable} = target(hit);
        add('select', 'Select', select);
        add('zoom', 'Zoom to selection', () => {
          select();
          adapter.fitBox(hit.box, {padPx: 40});
        });
        if (editable) {
          for (const [id, label] of [['copy', 'Copy'], ['duplicate', 'Duplicate'], ['remove', 'Delete']]) {
            add(id, label, () => { if (select()) actions[id](); });
          }
          if (rotatable) add('rotate', 'Rotate 15°', () => { if (select()) actions.rotate(15); });
        }
      }
      add('fit', 'Fit view', () => adapter.fit());
      return rows;
    };
    const panel = document.createElement('div');
    panel.className = 'canvas-context';
    panel.popover = 'auto';
    panel.setAttribute('role', 'menu');
    host.after(panel);
    let epoch = 0;
    const cancel = () => { epoch++; panel.hidePopover(); };
    document.addEventListener('pointerdown', event => {
      if (!panel.contains(event.target)) cancel();
    }, true);
    window.addEventListener('resize', cancel);
    panel.addEventListener('keydown', event => {
      const buttons = [...panel.querySelectorAll('button')];
      const current = buttons.indexOf(event.target);
      const next = {ArrowUp: current-1, ArrowDown: current+1, Home: 0, End: buttons.length-1}[event.key];
      if (next != null) {
        event.preventDefault();
        buttons[(next + buttons.length) % buttons.length].focus();
      }
      event.stopPropagation();
    });
    // Safari and WKWebView never focus a button on a mouse press, so pressing
    // an item blurred the focused one with no related target and the menu
    // closed before the click landed. Keep focus on the menu while pressed.
    panel.addEventListener('mousedown', event => event.preventDefault());
    panel.addEventListener('focusout', event => {
      if (!panel.contains(event.relatedTarget)) cancel();
    });
    async function open(x, y) {
      cancel();
      const ticket = epoch;
      const frame = host.getBoundingClientRect();
      const hit = await adapter.hit(...adapter.toWorld(x-frame.left, y-frame.top), {reachPx: 4});
      if (ticket !== epoch || !host.clientWidth) return;
      shell.clearHover?.();
      panel.replaceChildren();
      const title = document.createElement('strong');
      title.textContent = hit?.label || t('Canvas tools');
      panel.setAttribute('aria-label', title.textContent);
      panel.append(title);
      for (const item of items(adapter, hit)) {
        const button = document.createElement('button');
        button.type = 'button';
        button.setAttribute('role', 'menuitem');
        button.dataset.canvasAction = item.id;
        button.textContent = item.label;
        button.title = item.reason || item.label;
        button.disabled = !!item.disabled;
        button.addEventListener('click', () => { cancel(); item.run(); });
        panel.append(button);
      }
      panel.showPopover();
      panel.style.left = Math.max(0, Math.min(x, innerWidth - panel.offsetWidth - 8)) + 'px';
      panel.style.top = Math.max(0, Math.min(y, innerHeight - panel.offsetHeight - 8)) + 'px';
      panel.querySelector('button:enabled').focus({preventScroll: true});
    }
    host.addEventListener('contextmenu', event => {
      if (event.target.closest('input,button,textarea,select,[data-canvas-tools]')) return;
      event.preventDefault();
      open(event.clientX, event.clientY);
    });
    return () => {
      const frame = host.getBoundingClientRect();
      open(frame.left + frame.width/2, frame.top + frame.height/2);
    };
  }
  return {items, mount};
});

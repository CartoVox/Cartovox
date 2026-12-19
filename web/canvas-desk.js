/* Shared keyboard and dock behaviour for the two standalone drawing desks. */
(function(root) {
  'use strict';
  function tabKeys(list, activate) {
    list.addEventListener('keydown', event => {
      const tabs = [...list.querySelectorAll('[role="tab"]:not(:disabled)')];
      const here = tabs.indexOf(event.target);
      if (here < 0) return;
      const next = {ArrowLeft: here - 1, ArrowRight: here + 1, Home: 0, End: tabs.length - 1}[event.key];
      if (typeof next !== 'number') return;
      event.preventDefault();
      const tab = tabs[(next + tabs.length) % tabs.length];
      activate(tab);
      tab.focus();
    });
  }
  function dock({panel, toggle, reopen, close, change}) {
    function show(open, focus = false) {
      panel.hidden = !open;
      reopen.hidden = open;
      toggle.setAttribute('aria-expanded', String(open));
      reopen.setAttribute('aria-expanded', String(open));
      change(open);
      if (focus) (open ? close || toggle : reopen).focus();
    }
    reopen.addEventListener('click', () => show(true, true));
    close?.addEventListener('click', () => show(false, true));
    toggle.addEventListener('click', () => show(toggle.getAttribute('aria-expanded') !== 'true'));
    return show;
  }
  // Editing controls shared by the two standalone pages.
  const t = key => root.AtlasInterfaceLanguage?.t(key) ?? key;
  function translatedAttribute(element, name, key) {
    element.setAttribute(name, t(key));
    element.setAttribute('data-i18n-' + name, key);
    const attributes = new Set((element.dataset.i18nAttrs || '').split(' ').filter(Boolean));
    attributes.add(name);
    element.dataset.i18nAttrs = [...attributes].join(' ');
  }
  function minimap({host, adapter}, overview) {
    const map = document.createElement('button'), canvas = document.createElement('canvas');
    const frame = document.createElement('span');
    map.type = 'button';
    map.className = 'canvas-minimap';
    for (const attr of ['title', 'aria-label']) translatedAttribute(map, attr, 'Click to centre the view here');
    map.hidden = true;
    map.append(canvas, frame);
    const place = overlay(host, map);
    let bounds, revision = 0, timer;
    function move() {
      if (!bounds || map.hidden) return;
      const [l, top, r, b] = bounds;
      const [x, y, x2, y2] = adapter.view().box;
      const ratio = value => Math.max(0, Math.min(1, value));
      const left = ratio((x-l)/(r-l)), upper = ratio((y-top)/(b-top));
      Object.assign(frame.style, {left: left*100+'%', top: upper*100+'%',
        width: (ratio((x2-l)/(r-l))-left)*100+'%', height: (ratio((y2-top)/(b-top))-upper)*100+'%'});
    }
    function refresh() {
      clearTimeout(timer);
      const ticket = ++revision;
      if (map.hidden) return;
      timer = setTimeout(async () => {
        const shot = await overview.render().catch(() => null);
        if (ticket === revision) map.style.visibility = shot ? '' : 'hidden';
        if (ticket === revision && shot) {
          bounds = shot.box;
          canvas.width = shot.image.width;
          canvas.height = shot.image.height;
          canvas.getContext('2d').drawImage(shot.image, 0, 0);
          move();
        }
        shot?.image.close?.();
      }, 120);
    }
    overview.listen(refresh, move);
    place(move);
    map.addEventListener('click', event => {
      if (!bounds) return;
      const rect = canvas.getBoundingClientRect();
      const u = event.detail ? (event.clientX - rect.left) / rect.width : .5;
      const v = event.detail ? (event.clientY - rect.top) / rect.height : .5;
      const [l, top, r, b] = bounds;
      const [x, y] = adapter.toScreen([l + (r-l)*u, top + (b-top)*v]);
      adapter.panBy(host.clientWidth/2 - x, host.clientHeight/2 - y);
    });
    return active => { map.hidden = !active; map.style.visibility = 'hidden'; refresh(); };
  }
  // A viewport-sized plane follows native sheet scrolling without adding
  // scrollable area or participating in object picks.
  function overlay(host, item) {
    const plane = document.createElement('div');
    plane.className = 'canvas-plane';
    plane.dataset.canvasTools = '';
    plane.append(item);
    host.append(plane);
    return update => {
      function sync() {
        // Parked at the old scroll position, the planes themselves held the
        // scroll range open: a sheet zoomed out stayed scrolled past its
        // own edge. Every plane steps aside so the browser clamps the
        // scroll first (the minimap and the rulers each have one).
        const planes = host.querySelectorAll(':scope > .canvas-plane');
        for (const each of planes) each.style.left = each.style.top = '0px';
        const left = host.scrollLeft + 'px', top = host.scrollTop + 'px';
        for (const each of planes) Object.assign(each.style, {left, top});
        update();
      }
      host.addEventListener('scroll', sync);
      const observer = new ResizeObserver(sync);
      // The sheet shrinking (a zoom out) changes the range without a scroll.
      for (const element of [host, ...host.children]) if (element !== plane) observer.observe(element);
    };
  }
  function rulers({host, adapter}, overview) {
    const item = document.createElement('div'), readout = document.createElement('output');
    item.className = 'canvas-rulers';
    item.hidden = true;
    const axes = ['x', 'y'].map(axis => {
      const bar = document.createElement('div');
      bar.className = 'canvas-ruler-' + axis;
      item.append(bar);
      return bar;
    });
    item.append(readout);
    const format = value => value.toLocaleString(document.documentElement.lang || undefined,
      {maximumFractionDigits: 2});
    let pointer, frame;
    function paint() {
      frame = null;
      if (item.hidden || !host.clientWidth) return;
      const {squareM, squareFt, mPerUnit} = adapter.units();
      const {scale, box} = adapter.view();
      if (!mPerUnit || !Number.isFinite(scale) || scale <= 0) return;
      const unit = squareM || 1, factor = mPerUnit / unit;
      // The next 1, 2 or 5 interval with room for the longest tick label.
      const gap = Math.max(squareM ? 1 : .01, 80 * factor / scale);
      const base = 10 ** Math.floor(Math.log10(gap));
      const stride = [1, 2, 5, 10].find(n => n * base >= gap) * base;
      axes.forEach((bar, axis) => {
        const first = box[axis] * factor;
        const key = [first, scale, factor, stride, box[axis + 2]].join('/');
        if (bar.dataset.range === key) return;
        bar.dataset.range = key;
        bar.replaceChildren();
        for (let i = Math.ceil(first / stride); i * stride < box[axis + 2] * factor; i++) {
          const position = (i * stride - first) * scale / factor;
          if (position < 24 || position > (axis ? host.clientHeight : host.clientWidth) - 64) continue;
          const tick = document.createElement('span');
          tick.style[axis ? 'top' : 'left'] = position + 'px';
          tick.textContent = format(i * stride);
          bar.append(tick);
        }
      });
      const point = adapter.toWorld(...(pointer || [host.clientWidth/2, host.clientHeight/2]));
      const pair = size => point.map(value => format(value * factor * size)).join(' × ');
      readout.textContent = (squareM ? pair(1) + ' ' + t('squares') + ' · ' + pair(squareFt) + " " + t("ft") + " · " : '') + pair(unit) + " " + t("m");
    }
    function refresh() { if (!item.hidden && !frame) frame = requestAnimationFrame(paint); }
    host.addEventListener('pointermove', event => {
      if (item.hidden) return;
      const rect = host.getBoundingClientRect();
      pointer = [event.clientX - rect.left, event.clientY - rect.top];
      refresh();
    }, true);
    host.addEventListener('pointerleave', () => { pointer = null; refresh(); });
    overview.listen(refresh, refresh);
    overlay(host, item)(refresh);
    return visible => {
      item.hidden = !visible;
      item.parentElement?.classList.toggle('rulers-on', visible);
      refresh();
    };
  }
  function editing(shell, {rail, layers, overview, target, dismissMenu}) {
    const launcher = document.createElement('button');
    launcher.type = 'button';
    launcher.className = 'canvas-options';
    translatedAttribute(launcher, 'title', 'Show layers and canvas tools');
    translatedAttribute(launcher, 'aria-label', 'Canvas tools');
    const panel = document.createElement('div');
    panel.className = 'canvas-options-panel';
    panel.popover = 'auto';
    launcher.popoverTargetElement = panel;
    const title = document.createElement('strong');
    title.dataset.i18n = 'Drawing layers';
    title.textContent = t('Drawing layers');
    const list = document.createElement('div');
    panel.append(title, list);
    function toggle(parent, name, title, active, change) {
      const label = document.createElement('label');
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = active;
      translatedAttribute(box, 'title', title);
      box.addEventListener('change', () => change(box.checked));
      const caption = document.createElement('span');
      if (parent !== list) caption.dataset.i18n = name;
      caption.textContent = parent === list ? name : t(name);
      label.append(box, caption);
      parent.append(label);
      return box;
    }
    panel.addEventListener('beforetoggle', event => {
      if (event.newState !== 'open') return;
      panel.style.marginLeft = (rail.getBoundingClientRect().right + 8) + 'px';
      list.replaceChildren();
      for (const layer of layers()) {
        const box = toggle(list, layer.name, 'Show or hide this layer', layer.visible, layer.toggle);
        box.dataset.canvasLayer = layer.id;
        if (layer.controls) list.append(layer.controls());
      }
    });
    rail.append(launcher);
    rail.after(panel);
    const cityHelp = document.getElementById('city-shortcuts');
    const help = cityHelp || document.createElement('dialog');
    function button(key, action) {
      const control = document.createElement('button');
      control.type = 'button';
      control.className = 'btn btn-ghost btn-sm';
      control.dataset.i18n = key;
      translatedAttribute(control, 'title', key);
      control.textContent = t(key);
      control.addEventListener('click', action);
      return control;
    }
    if (!cityHelp) {
      help.className = 'canvas-shortcuts';
      translatedAttribute(help, 'aria-label', 'Keyboard shortcuts');
      help.append(button('Close', () => help.close()), document.createElement('dl'));
      panel.after(help);
    }
    function shortcut(keys, label) {
      const term = document.createElement('dt'), key = document.createElement('kbd');
      key.textContent = keys;
      term.append(key);
      const text = document.createElement('dd');
      text.dataset.i18n = label;
      text.textContent = t(label);
      help.querySelector('dl').append(term, text);
    }
    if (!cityHelp) {
      for (const item of rail.querySelectorAll('[data-scene-mode]')) {
        shortcut(item.querySelector('kbd').textContent, item.dataset.shortcutLabel);
      }
      shortcut('F', 'Fullscreen');
      shortcut('L', 'Lighting');
      shortcut('?', 'Keyboard shortcuts');
    }
    shortcut('Shift + L', 'Show layers and canvas tools');
    const controls = document.createElement("div");
    title.before(controls);
    const mini = toggle(controls, "Minimap", "Show the whole map in a corner and click it to move", false, minimap(shell, overview));
    shortcut("Shift + M", "Minimap");
    const measure = toggle(controls, "Map rulers", "Show coordinates along the edges and at the pointer", false, rulers(shell, overview));
    shortcut("Shift + R", "Map rulers");
    const {adapter} = shell;
    function zoomToSelection() {
      const box = adapter.selectionBox();
      if (box) adapter.fitBox(box, {padPx: 40});
    }
    adapter.commands = {...adapter.commands, zoomToSelection};
    const zoom = button('Zoom to selection', () => { panel.hidePopover(); zoomToSelection(); });
    panel.addEventListener('beforetoggle', () => {
      zoom.disabled = !adapter.selectionBox();
      translatedAttribute(zoom, 'title', zoom.disabled ? 'Select an object to zoom in on it.' : 'Zoom to selection');
    });
    controls.append(button('Fit view', () => { panel.hidePopover(); adapter.fit(); }), zoom);
    shortcut('Shift + 1', 'Fit view');
    shortcut('Shift + 2', 'Zoom to selection');
    const clipboardKeys = {c: 'copy', x: 'cut', v: 'paste', d: 'duplicate'};
    for (const [letter, action] of Object.entries(clipboardKeys)) {
      shortcut('Ctrl/⌘ + ' + letter.toUpperCase(), action[0].toUpperCase() + action.slice(1));
    }
    shortcut('[ / ]', 'Rotate 15° or hold Shift for 1°');
    shortcut('← ↑ ↓ →', 'Move');
    shortcut('⌦ / ⌫', 'Delete');
    function editKey(event, key) {
      const actions = adapter.commands;
      if (event.ctrlKey || event.metaKey) {
        const action = !event.shiftKey && clipboardKeys[key];
        if (!action || (key === 'c' && !document.getSelection().isCollapsed)) return false;
        actions[action]();
        return true;
      }
      if (['[', ']', '{', '}'].includes(key)) {
        actions.rotate((key === '[' || key === '{' ? -1 : 1) * (event.shiftKey ? 1 : 15));
        return true;
      }
      const step = event.shiftKey ? 5 : 1;
      const delta = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step]}[event.key];
      if (delta && actions.nudge && adapter.selectionBox() && (event.target === shell.host || event.target === document.body)) {
        actions.nudge(...delta);
        return true;
      }
      return false;
    }
    const menu = root.CartoVoxCanvasMenu.mount(shell, target, t);
    shortcut('Shift + F10', 'Open context menu');
    const showHelp = () => { panel.hidePopover(); help.showModal(); };
    panel.prepend(button('Keyboard shortcuts', showHelp));
    launcher.setAttribute('aria-keyshortcuts', 'Shift+L');
    // WebKit can leave focus on the body after a pointer choice. Dismiss
    // the top canvas menu before any map shortcut sees the same Escape.
    root.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || event.defaultPrevented || document.querySelector('dialog:modal')) return;
      const popup = document.querySelector('.canvas-options-panel:popover-open, .canvas-context:popover-open');
      if (popup) popup.hidePopover();
      else if (!dismissMenu?.()) return;
      event.preventDefault();
      event.stopImmediatePropagation();
    }, true);
    document.addEventListener('keydown', event => {
      if (event.defaultPrevented || event.altKey || !shell.host.clientWidth || event.target.closest('.canvas-context') ||
          event.target.closest('input,textarea,select,[contenteditable="true"]') || document.querySelector('dialog[open]')) return;
      const key = event.key.toLowerCase();
      if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
        event.preventDefault(); menu(); return;
      }
      if (editKey(event, key)) { event.preventDefault(); event.stopImmediatePropagation(); return; }
      if (event.ctrlKey || event.metaKey) return;
      if (event.shiftKey && key === 'l') panel.togglePopover();
      else if (event.shiftKey && key === "m") mini.click();
      else if (event.shiftKey && key === "r") measure.click();
      else if (event.shiftKey && event.code === "Digit1") adapter.fit();
      else if (event.shiftKey && event.code === "Digit2") zoomToSelection();
      else if (!cityHelp && key === '?') showHelp();
      else return;
      event.preventDefault();
      event.stopImmediatePropagation();
    }, true);
  }
  root.CartoVoxCanvasDesk = {tabKeys, dock, editing};
})(globalThis);

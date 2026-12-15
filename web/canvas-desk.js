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
  function editing(shell, {rail, layers}) {
    const launcher = document.createElement('button');
    launcher.type = 'button';
    launcher.className = 'canvas-options';
    launcher.title = t('Show layers and canvas tools');
    launcher.setAttribute('aria-label', t('Canvas tools'));
    const panel = document.createElement('div');
    panel.className = 'canvas-options-panel';
    panel.popover = 'auto';
    launcher.popoverTargetElement = panel;
    const title = document.createElement('strong');
    title.textContent = t('Drawing layers');
    const list = document.createElement('div');
    panel.append(title, list);
    function toggle(parent, name, title, active, change) {
      const label = document.createElement('label');
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = active;
      box.title = t(title);
      box.addEventListener('change', () => change(box.checked));
      label.append(box, document.createTextNode(name));
      parent.append(label);
      return box;
    }
    panel.addEventListener('beforetoggle', event => {
      if (event.newState !== 'open') return;
      list.replaceChildren();
      for (const layer of layers()) {
        const box = toggle(list, layer.name, 'Show or hide this layer', layer.visible, layer.toggle);
        box.dataset.canvasLayer = layer.id;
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
      control.title = control.textContent = t(key);
      control.addEventListener('click', action);
      return control;
    }
    if (!cityHelp) {
      help.className = 'canvas-shortcuts';
      help.setAttribute('aria-label', t('Keyboard shortcuts'));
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
        shortcut(item.querySelector('kbd').textContent, item.getAttribute('aria-label').split(':')[0]);
      }
      shortcut('F', 'Fullscreen');
      shortcut('?', 'Keyboard shortcuts');
    }
    shortcut('Shift + L', 'Show layers and canvas tools');
    const showHelp = () => { panel.hidePopover(); help.showModal(); };
    panel.prepend(button('Keyboard shortcuts', showHelp));
    launcher.setAttribute('aria-keyshortcuts', 'Shift+L');
    document.addEventListener('keydown', event => {
      if (event.defaultPrevented || event.altKey || !shell.host.clientWidth ||
          event.target.closest('input,textarea,select,[contenteditable="true"]') || document.querySelector('dialog[open]')) return;
      const key = event.key.toLowerCase();
      if (event.ctrlKey || event.metaKey) return;
      if (event.shiftKey && key === 'l') panel.togglePopover();
      else if (!cityHelp && key === '?') showHelp();
      else return;
      event.preventDefault();
      event.stopImmediatePropagation();
    }, true);
  }
  root.CartoVoxCanvasDesk = {tabKeys, dock, editing};
})(globalThis);

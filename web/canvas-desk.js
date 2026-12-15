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
  root.CartoVoxCanvasDesk = {tabKeys, dock};
})(globalThis);

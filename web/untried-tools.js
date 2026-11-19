/* CartoVox "You have not tried N of these".

   The capability tour names eleven things the app can do that sit beyond the
   first committed-world loop, each ending on a real control. It was reached
   only from Help, the footer and a card, and testers said they were
   overwhelmed and did not know most of the tools existed. This is the tour
   promoted into the World workspace: one quiet line that counts the tour's
   tools this author has never used, opens into the list of them, and sends
   the author to each exactly as the tour's "Show me" does.

   "Used" is decided by the author's own clicks, named by the usage counter
   (`AtlasUsage.nameFor` in usage.js) and matched against each task's
   `used_by` in world/workflows.py. The tour selecting a map or opening a menu
   for the author does that without a click, so being shown a tool never
   counts as having tried it. What has been tried, and whether the line was
   dismissed, is remembered on this machine only (`STORE_KEY`); it is never
   sent anywhere, and the line goes away for good once everything is tried.

   The same record keeps every control name the author has used (`used`),
   clicked or changed, in the counter's vocabulary. It is how the hint layer
   (ui-hints.js) knows which explanations the author has outgrown: a note
   folds under Auto once its own control is in this list, not after some
   number of launches. One record, one naming scheme, two readers.

   It is an overlay beside the World/Maps pill: it never takes space from the
   map, and opening the list does not move or resize anything under it.

   It floats there for one session only (1.0 polish item 32). A line over the
   map on every open is a nag, however quiet: once it has been shown
   (`floated` in the record) the next session leaves the map alone, and the
   same list lives on where an author goes looking for more -- the Help
   manual's "Tools you have not tried" and the command palette's "Not tried
   yet" (atlas-command.js reads `remaining()` and `open()`). */
(function attachAtlasUntriedTools(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasUntriedTools = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function untriedToolsModule() {
  'use strict';

  // The strip's words in the reader's language (web/interface-language.js);
  // each tool's label and summary (world/workflows.py) are catalog messages.
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const STORE_KEY = 'cartovox.untriedTools.v1';
  /* A ceiling, not an expectation: the page has about two thousand named
     controls, and a damaged record must not grow without bound. */
  const USED_LIMIT = 4000;

  function cleanNames(value) {
    return Array.isArray(value)
      ? value.filter(name => typeof name === 'string' && name).slice(0, USED_LIMIT)
      : [];
  }

  /* The control names this author has used, as the record holds them.
     Read by ui-hints.js once per load; written without optional chaining on
     the receiver so the storage-key contract can see the key. */
  function familiarNames(storage) {
    if (!storage) return [];
    try {
      const saved = JSON.parse(storage.getItem(STORE_KEY) || 'null');
      return saved && typeof saved === 'object' ? cleanNames(saved.used) : [];
    } catch (_error) { return []; }
  }

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, character => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[character]);
  }

  function create(context = {}) {
    const doc = context.document || {};
    const win = context.window || {};
    const storage = context.storage || null;
    /* The tour's tasks as the app currently offers them (Essentials hides
       the ones whose controls it hides), each with `used_by`. */
    const tasks = context.tasks || (() => []);
    /* Sends the author to a task's control, exactly as the tour does. */
    const go = context.go || (() => {});
    const nameFor = context.nameFor || (() => null);
    /* True while something else is teaching: the capability tour card or
       the welcome. Two guides at once is one too many. */
    const suppressed = context.suppressed || (() => false);
    const hasWorld = context.hasWorld || (() => false);

    let tried = new Set();
    let used = new Set();
    let dismissed = false;
    // Shown floating in an earlier session: this one keeps it off the map.
    let floated = false;
    let docked = false;
    let open = false;
    let bound = false;

    function node(id) { return doc.getElementById?.(id) || null; }

    function load() {
      if (!storage) return;
      try {
        const saved = JSON.parse(storage.getItem(STORE_KEY) || 'null');
        if (saved && typeof saved === 'object') {
          tried = new Set(Array.isArray(saved.tried)
            ? saved.tried.filter(id => typeof id === 'string') : []);
          used = new Set(cleanNames(saved.used));
          dismissed = saved.dismissed === true;
          floated = saved.floated === true;
          docked = floated;
        }
      } catch (_error) { /* a damaged record starts over, nothing worse */ }
    }

    /* Written without optional chaining on the receiver: the storage-key
       contract in tests/test_app_settings.py reads `<receiver>.setItem(`. */
    function save() {
      if (!storage) return;
      try {
        storage.setItem(STORE_KEY, JSON.stringify({
          tried: [...tried].sort(), dismissed, floated, used: [...used].sort(),
        }));
      } catch (_error) { /* a blocked store only forgets after a restart */ }
    }

    function untried() {
      return (tasks() || []).filter(task => task && !tried.has(task.id));
    }

    /* A click the usage counter can name, matched against every task, and
       kept as a control the author has now used. */
    function record(name) {
      if (!name) return false;
      let changed = false;
      if (!used.has(name) && used.size < USED_LIMIT) {
        used.add(name);
        save();
      }
      for (const task of tasks() || []) {
        if (tried.has(task.id)) continue;
        if ((task.used_by || []).includes(name)) {
          tried.add(task.id);
          changed = true;
        }
      }
      if (changed) {
        save();
        render();
      }
      return changed;
    }

    function setOpen(next) {
      open = Boolean(next);
      const list = node('untried-tools-list');
      const toggle = node('untried-tools-toggle');
      list?.classList.toggle('hidden', !open);
      toggle?.setAttribute('aria-expanded', String(open));
    }

    function dismiss() {
      dismissed = true;
      save();
      setOpen(false);
      render();
    }

    /* Beside the World/Maps pill, whose width is its labels'. Measured
       rather than guessed so the line never sits on the pill, and only
       while both are on screen: a hidden tab measures zero. */
    function place() {
      const strip = node('untried-tools');
      const rail = node('world-task-rail');
      const host = strip?.parentElement;
      const pill = rail?.getBoundingClientRect?.();
      const box = host?.getBoundingClientRect?.();
      if (!pill?.width || !box) return;
      strip.style?.setProperty?.('--untried-tools-left',
        `${Math.round(pill.right - box.left + 6)}px`);
    }

    /* The same list in the Help manual, for as long as anything is left:
       each tool a button that goes to it, as the strip's rows do. */
    function renderHelp(remaining) {
      const section = node('help-untried-tools');
      if (!section) return;
      section.hidden = remaining.length === 0;
      const count = node('help-untried-tools-count');
      if (count) {
        count.textContent = t('{count} of {total} tools are new to you', {
          count: remaining.length, total: (tasks() || []).length });
      }
      const list = node('help-untried-tools-items');
      if (list) {
        list.innerHTML = remaining.map(task => `<li>
          <button type="button" class="untried-tools-item"
                  data-untried-task="${escapeHtml(task.id)}">
            <strong>${escapeHtml(t(task.label))}</strong>
            <span>${escapeHtml(t(task.summary))}</span>
          </button></li>`).join('');
      }
    }

    function render() {
      const strip = node('untried-tools');
      const remaining = untried();
      renderHelp(remaining);
      if (!strip) return;
      const visible = !dismissed && !docked && remaining.length > 0 && hasWorld()
        && !suppressed();
      if (visible && !floated) {
        // Once shown, the next session keeps it in Help and the palette.
        floated = true;
        save();
      }
      strip.classList.toggle('hidden', !visible);
      strip.setAttribute('aria-hidden', String(!visible));
      if (!visible) {
        if (open) setOpen(false);
        return;
      }
      place();
      const total = (tasks() || []).length;
      const count = node('untried-tools-count');
      if (count) {
        count.textContent = t('Discover {count} tools', { count: remaining.length });
      }
      node('untried-tools-toggle')?.setAttribute('aria-label',
        t('You have not tried {count} of {total} tools. Show them.', { count: remaining.length, total }));
      const list = node('untried-tools-items');
      if (list) {
        list.innerHTML = remaining.map(task => `<li>
          <button type="button" class="untried-tools-item"
                  data-untried-task="${escapeHtml(task.id)}">
            <strong>${escapeHtml(t(task.label))}</strong>
            <span>${escapeHtml(t(task.summary))}</span>
          </button></li>`).join('');
      }
    }

    function init() {
      load();
      if (bound) { render(); return controller; }
      bound = true;
      doc.addEventListener?.('click', event => {
        const target = event.target;
        const helpItem = target?.closest?.('#help-untried-tools [data-untried-task]');
        if (helpItem) {
          doc.querySelector?.('[data-close-manual]')?.click?.();
          go(helpItem.getAttribute('data-untried-task'));
          return;
        }
        const strip = node('untried-tools');
        if (strip && target && typeof strip.contains === 'function'
            && strip.contains(target)) {
          if (target.closest?.('#untried-tools-dismiss')) { dismiss(); return; }
          if (target.closest?.('#untried-tools-toggle')) { setOpen(!open); return; }
          const item = target.closest?.('[data-untried-task]');
          if (item) {
            setOpen(false);
            go(item.getAttribute('data-untried-task'));
          }
          return;
        }
        if (open) setOpen(false);
        // Asking a control to explain itself is not using it.
        if (target?.closest?.('.hint-mark')) return;
        record(nameFor(target));
      }, true);
      /* A select or field changed from the keyboard is used as surely as one
         that was clicked, and it raises no click. */
      doc.addEventListener?.('change', event => {
        record(nameFor(event.target));
      }, true);
      win.addEventListener?.('resize', place);
      doc.addEventListener?.('keydown', event => {
        if (open && event.key === 'Escape') {
          setOpen(false);
          node('untried-tools-toggle')?.focus?.();
        }
      });
      render();
      return controller;
    }

    const controller = {
      init, render, record, dismiss, setOpen,
      untried: () => untried().map(task => task.id),
      /* The tools still to try, as the palette lists them, and the way to
         one of them (the tour's own "Show me"). */
      remaining: () => untried().map(task => ({ id: task.id, label: task.label, summary: task.summary })),
      open: taskId => go(taskId),
      isDocked: () => docked,
      tried: () => [...tried].sort(),
      used: () => [...used].sort(),
      isDismissed: () => dismissed,
      isOpen: () => open,
    };
    return controller;
  }

  return { create, familiarNames, STORE_KEY };
}));

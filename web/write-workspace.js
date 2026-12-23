/* Sheet-first Write workspace.

   The manuscript is the page; controls wrap to fit the available space. This shell
   moves the original controls and never clones one, so manuscript.js and its
   parts remain the only owners of their state.

   - One strip, in three labelled groups: Chapter tools beside the
     chapter's name (what can be done to the chapter, and the tools used
     while writing it), Format (the marks a writer uses constantly, and a
     Format menu for the rarer ones), Book tools (reading, measuring and
     exporting the whole book), followed by Save. The save state stays on
     the status line below the page.
   - The left column is the book: one Book group (its selector and a
     Manage menu that makes, imports, renames and trashes books), its
     chapters, and the two buttons under them. With no book yet, the ways
     in stand open under the selector instead of behind the menu.
   - The panel's original tabs stay visible above the page. Chapters and
     the panel can each be closed without losing the way back into them.

   Emphasis follows the state manuscript.js writes to `data-write-state`:
   the empty desk carries the one brass action (Open the Library, New book,
   Add chapter or Resume), and while a chapter is open nothing here is
   brass -- the page is the work.

   Nothing is put behind a menu that has nowhere else to be found: the way
   into a first book stays open, and the chapter's own actions are one
   click from its title rather than only at the foot of a panel that has to
   be opened first. */
(function attachAtlasWriteWorkspace(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWriteWorkspace = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function writeWorkspaceModule() {
    'use strict';

    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* The marks that stay on the strip. The rest of the formatting moves
       into the Format menu, in the order it was written. Undo and redo are
       here because they are pressed as often as bold is, and a menu is a
       poor place for a mistake; Suggest because whether an edit is a
       change or a suggestion must be seen at a glance. */
    const KEEP_MARKS = Object.freeze([
      'bold', 'italic', 'heading', 'quote', 'list', 'scene', 'link',
      'suggest', 'undo', 'redo',
    ]);
    /* Book tools: ways of looking at the whole book, and of getting it
       out. They belong above the page they act on, not in the column. */
    const BOOK_CONTROLS = Object.freeze([
      'manuscript-brew-toggle', 'manuscript-read-toggle', 'manuscript-outline-toggle',
      'manuscript-insights-toggle', 'manuscript-story-canvas',
      'manuscript-rename-review', 'manuscript-refresh-maps',
      'btn-open-import-export-manuscript', 'manuscript-export',
    ]);
    /* Chapter tools, first half: what can be done to the chapter being
       written. These were only at the foot of the Chapter panel, which had
       to be opened first; on the strip they sit beside the title they act
       on. Move to trash is last and set apart. */
    const CHAPTER_CONTROLS = Object.freeze([
      'manuscript-rename-chapter', 'manuscript-duplicate-chapter',
      'manuscript-move-up', 'manuscript-move-down',
      'manuscript-history', 'manuscript-source-return', 'manuscript-delete-chapter',
    ]);
    /* Chapter tools, second half: what is used on the chapter while it is
       being written -- a note on the selected words, a timed sprint, the
       shortcuts sheet. They sat among the marks in the old More popover,
       where a writer looking for formatting had to read past them. Each is
       bound by id, never through the format row's delegated listener. */
    const CHAPTER_WRITING_TOOLS = Object.freeze([
      'manuscript-figure',
      'manuscript-note-add-toolbar', 'manuscript-sprint-toggle',
      'manuscript-darling-keep-toolbar', 'manuscript-placeholder-toolbar',
      'manuscript-shortcuts-open',
    ]);
    /* The column's Book group: what makes and manages books. With a book
       open they sit behind the group's Manage menu so the chapter list
       rises; with no book they stand open, because that row is the way in. */
    const BOOK_MANAGEMENT = Object.freeze([
      'manuscript-new-book', 'manuscript-import-book',
      'manuscript-import-scrivener', 'manuscript-rename-book',
      'manuscript-delete-book',
    ]);
    /* The states in which the column has no book to manage, so the ways
       into one stand open. `data-write-state` is written by manuscript.js;
       before it has rendered, there is no book either. */
    const OPEN_BOOK_STATES = Object.freeze(['', 'no-world', 'no-book']);
    const GROUP_LABELS = Object.freeze({
      format: 'Format', chapter: 'Chapter tools', book: 'Book tools',
      manage: 'Manage',
    });
    const PANEL_NAMES = Object.freeze({
      plan: 'Chapter', draft: 'Draft', world: 'World', search: 'Find',
      style: 'Style', insights: 'Insights', trash: 'Trash',
    });

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const node = id => doc.getElementById?.(id) || null;
      const listeners = [];
      let active = false;
      let strip = null;
      let panelToggle = null;
      let panelBar = null;
      let tabsHome = null;
      let observer = null;
      let stateObserver = null;
      let sizes = null;
      const startingActions = new Map();

      function listen(target, type, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      function element(tag, className, text) {
        const item = doc.createElement(tag);
        if (className) item.className = className;
        if (text != null) item.textContent = text;
        return item;
      }

      /* A labelled menu. `body` is an existing container to adopt whole
         (the column's row of book buttons); otherwise a new one. */
      function menu(label, className, hint, body = null) {
        const details = element('details', `write-menu ${className}`);
        const summary = element('summary', 'write-menu-trigger', t(label));
        if (hint) summary.title = t(hint);
        if (body) body.classList.add('write-menu-body');
        else body = element('div', 'write-menu-body');
        const close = element('button', 'btn btn-ghost btn-sm write-sheet-close', t('Close'));
        close.type = 'button';
        close.dataset.i18n = 'Close';
        close.dataset.tip = 'Dismiss this menu and return to its button.';
        close.dataset.i18nAttrs = 'data-tip';
        body.prepend(close);
        listen(close, 'click', () => {
          details.open = false;
          summary.focus();
        });
        details.append(summary, body);
        // A menu closes when it is used: the control the author just chose
        // often puts something else on screen, and a popover left open sits
        // over it. A nested summary and a checkbox are still choices being
        // made inside the menu, so they leave it open, and a menu standing
        // open as a plain row is not a popover at all.
        listen(body, 'click', event => {
          const control = event.target?.closest?.('button, a');
          if (!control || control.tagName === 'SUMMARY') return;
          if (event.target.closest('label')) return;
          if (details.classList.contains('is-inline')) return;
          details.open = false;
        });
        listen(body, 'change', event => {
          if (event.target?.matches?.('select')) details.open = false;
        });
        return [details, body];
      }

      /* Move the named controls into a menu body, label and all. Moving,
         never cloning: the controller that bound them stays their owner. */
      function adopt(body, ids) {
        for (const id of ids) {
          const control = node(id);
          if (!control) continue;
          const label = control.labels?.[0] || null;
          body.appendChild(label || control);
          if (label && !label.contains(control)) body.appendChild(control);
        }
      }

      const MENUS = '#write-strip .write-menu, #write-rail-book .write-menu, #write-status #manuscript-lens-menu';

      function closeMenus(except) {
        for (const details of doc.querySelectorAll?.(MENUS) || []) {
          if (details !== except && !details.classList.contains('is-inline')) details.open = false;
        }
      }

      function side() { return node('manuscript-side'); }

      function activeTab() {
        const selected = doc.querySelector?.(
          '#manuscript-side-tabs [data-side-tab][aria-selected="true"]');
        return selected?.dataset.sideTab || 'plan';
      }

      function panelOpen() {
        const panel = side();
        return Boolean(panel && !panel.classList.contains('hidden'));
      }

      /* One toggle in place of four. It names the tab it would show, so the
         strip still says where the panel is pointed. */
      function syncPanelToggle() {
        if (!panelToggle) return;
        const open = panelOpen();
        const name = t(PANEL_NAMES[activeTab()] || 'Panel');
        const label = panelToggle.querySelector('.write-toggle-name');
        if (label) label.textContent = name;
        // A narrow strip shows only the word "panel"; the name is still the
        // button's name.
        panelToggle.setAttribute('aria-label', t('{name} panel', { name }));
        panelToggle.setAttribute('aria-pressed', String(open));
        panelToggle.setAttribute('aria-expanded', String(open));
        panelToggle.setAttribute('aria-controls', 'manuscript-side');
        if (panelBar) panelBar.dataset.panelOpen = String(open);
        for (const button of node('manuscript-side-tabs')?.querySelectorAll('[data-side-tab]') || []) {
          button.tabIndex = button.dataset.sideTab === activeTab() ? 0 : -1;
        }
        panelToggle.title = open
          ? t('Hide the panel beside the chapter')
          : t('Show the {name} panel beside the chapter', { name });
      }

      /* The panel's own controls own its state and its persistence: its
         tabs open it on a tab, its × closes it. The strip only presses
         them, so nothing here has to know how the panel is stored. */
      function togglePanel() {
        if (panelOpen()) {
          node('manuscript-side-close')?.click();
          return;
        }
        const tab = activeTab();
        const button = doc.querySelector?.(
          `#manuscript-side-tabs [data-side-tab="${tab}"]`)
          || doc.querySelector?.('#manuscript-side-tabs [data-side-tab]');
        button?.click();
      }

      function chaptersToggle() {
        return doc.querySelector?.('.manuscript-rail > .panel-collapse-bar .panel-collapse-toggle');
      }

      function syncChaptersToggle() {
        const rail = doc.querySelector?.('#tab-manuscript .manuscript-rail');
        const button = node('write-chapters-toggle');
        if (!rail || !button) return;
        const open = !rail.classList.contains('is-panel-collapsed');
        button.setAttribute('aria-expanded', String(open));
        button.setAttribute('aria-pressed', String(open));
        button.title = open ? t('Hide the book and its chapters') : t('Show the book and its chapters');
      }

      function buildPanelBar() {
        const main = node('manuscript-main');
        const tabs = node('manuscript-side-tabs');
        if (!main || !tabs) return;
        tabsHome = doc.createComment('Home of manuscript panel tabs');
        tabs.before(tabsHome);
        panelBar = element('div', 'write-panel-bar');
        panelBar.id = 'write-panel-bar';
        panelBar.setAttribute('aria-label', t('Writing panels'));
        const chapters = element('button', 'btn btn-ghost btn-sm', t('Chapters'));
        chapters.id = 'write-chapters-toggle';
        chapters.type = 'button';
        listen(chapters, 'click', () => { chaptersToggle()?.click(); syncChaptersToggle(); });
        panelBar.append(chapters, tabs, panelToggle);
        main.insertBefore(panelBar, main.firstChild);
        listen(tabs, 'keydown', event => {
          const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
          if (!keys.includes(event.key)) return;
          const buttons = Array.from(tabs.querySelectorAll('[data-side-tab]'));
          const at = buttons.indexOf(event.target);
          if (at < 0) return;
          event.preventDefault();
          const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
            : (at + (event.key === 'ArrowRight' ? 1 : -1) + buttons.length) % buttons.length;
          buttons[next].focus();
          buttons[next].click();
        });
        syncChaptersToggle();
      }

      function syncPanelPlacement() {
        if (!panelBar) return;
        const tabs = node('manuscript-side-tabs');
        const chapters = node('write-chapters-toggle');
        const shortBrew = win.innerWidth > 0 && win.innerWidth <= 760
          && win.innerHeight > 0 && win.innerHeight <= 650
          && node('manuscript-layout')?.classList.contains('ms-brew-open');
        // The existing short rulebook desk needs its single toolbar row.
        // Its Panel button still opens all seven original tabs in one step.
        if (shortBrew && tabs?.parentNode === panelBar) {
          tabsHome.after(tabs);
          strip.insertBefore(chapters, node('manuscript-save'));
          strip.insertBefore(panelToggle, node('manuscript-save'));
        } else if (!shortBrew && tabs?.parentNode !== panelBar) {
          panelBar.append(chapters, tabs, panelToggle);
        }
        panelBar.hidden = Boolean(shortBrew);
      }

      function buildStrip() {
        const toolbar = doc.querySelector?.('#tab-manuscript .manuscript-toolbar');
        const format = node('manuscript-format');
        const heading = toolbar?.querySelector('.manuscript-heading');
        const tools = toolbar?.querySelector('.manuscript-tools');
        if (!toolbar || !format || !heading || !tools) return false;

        toolbar.classList.add('write-strip');
        strip = element('div', 'write-strip-row');
        strip.id = 'write-strip';

        heading.classList.add('write-strip-identity');
        strip.appendChild(heading);

        /* Chapter tools, beside the chapter's name: what can be done to it,
           then what is used on it while writing, then the trash. */
        const [chapter, chapterBody] = menu(
          GROUP_LABELS.chapter, 'write-chapter');
        chapter.id = 'write-chapter-menu';
        chapterBody.setAttribute('aria-label', t(GROUP_LABELS.chapter));
        adopt(chapterBody, CHAPTER_CONTROLS.filter(id => id !== 'manuscript-delete-chapter'));
        const writing = element('p', 'write-menu-label', t('While writing'));
        writing.setAttribute('aria-hidden', 'true');
        chapterBody.appendChild(writing);
        adopt(chapterBody, CHAPTER_WRITING_TOOLS);
        adopt(chapterBody, ['manuscript-delete-chapter']);
        strip.appendChild(chapter);
        // Keyboard commands belong beside their actions for touch users too.
        for (const id of CHAPTER_WRITING_TOOLS) {
          const control = chapterBody.querySelector?.(`#${id}`);
          const keys = id === 'manuscript-shortcuts-open' ? '?'
            : control?.title?.match(/Ctrl\/Cmd[^)]*/)?.[0];
          if (!control || !keys) continue;
          if (id === 'manuscript-shortcuts-open') control.textContent = t('Keyboard shortcuts');
          control.setAttribute('aria-label', control.textContent);
          control.classList.add('write-shortcut-action');
          const hint = element('kbd', 'write-shortcut-keys', keys);
          hint.setAttribute('aria-hidden', 'true');
          control.appendChild(hint);
        }
        /* Format: the format row itself becomes the marks area, and the
           Format menu lives inside it. Every `[data-format]` control is
           handled by one delegated listener on this container — including
           the mousedown that keeps the editor's selection while a button is
           pressed — so a control moved out of it would look right and do
           nothing. Only the Chapter tools above leave it. */
        const [more, moreBody] = menu(
          GROUP_LABELS.format, 'write-more');
        more.id = 'write-more';
        moreBody.setAttribute('aria-label', t(GROUP_LABELS.format));
        const keep = new Set(KEEP_MARKS);
        const leaving = new Set(CHAPTER_WRITING_TOOLS);
        for (const child of [...format.children]) {
          if (child.classList?.contains('manuscript-format-gap')) { child.remove(); continue; }
          if (keep.has(child.dataset?.format) || child.id === 'manuscript-lens-menu') continue;
          if (leaving.has(child.id)) continue;
          moreBody.appendChild(child);
        }
        format.classList.add('write-strip-marks');
        format.appendChild(more);
        strip.appendChild(format);

        const [book, bookBody] = menu(
          GROUP_LABELS.book, 'write-book');
        book.id = 'write-book-menu';
        bookBody.setAttribute('aria-label', t(GROUP_LABELS.book));
        adopt(bookBody, BOOK_CONTROLS);
        strip.appendChild(book);

        panelToggle = element('button', 'btn btn-ghost btn-sm write-panel-toggle');
        panelToggle.type = 'button';
        panelToggle.id = 'write-panel-toggle';
        panelToggle.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-chevron"></use></svg>';
        // The Write sheet owns this labelled disclosure. Narrow windows keep
        // "Panel" visible; wide windows also show its selected tab.
        panelToggle.append(
          element('span', 'write-toggle-name'), element('span', 'write-toggle-word', ` ${t('panel')}`));
        listen(panelToggle, 'click', togglePanel);
        strip.appendChild(panelToggle);

        /* Save is quiet: an idle pause saves on its own, so the button is
           the exception, not the task. Its state is shown on the status
           line under the page (buildStatus), not shouted from here. */
        const save = node('manuscript-save');
        if (save) strip.appendChild(save);

        // All remaining toolbar actions have been adopted by the strip.
        tools.remove();

        toolbar.insertBefore(strip, toolbar.firstChild);
        return true;
      }

      /* A desk has a status line: how much has been written, and the size
         it is being written at. Word processors have put both at the foot of
         the page for thirty years, and the zoom was otherwise three clicks
         deep in a panel. The page keeps its own scroll; the line does not
         move with it. */
      function buildStatus() {
        const body = node('manuscript-body');
        const pane = node('manuscript-editor-pane');
        if (!body || !pane || node('write-status')) return;
        const desk = element('div', 'write-desk');
        desk.id = 'write-desk';
        body.insertBefore(desk, pane);
        desk.appendChild(pane);
        /* The chapter open beside the page shares the desk. It goes in
           before the page so the status line still follows the page
           directly; the desk's grid places it to the right. */
        const beside = node('manuscript-beside-pane');
        if (beside) desk.insertBefore(beside, pane);

        const status = element('div', 'write-status');
        status.id = 'write-status';
        const counts = element('div', 'write-status-counts');
        for (const id of ['manuscript-words', 'manuscript-session']) {
          const control = node(id);
          if (control) counts.appendChild(control);
        }
        /* The save state, in the one place it is shown: after the counts,
           where a writer already glances, so its words changing moves
           nothing that comes before it. */
        const saveState = node('manuscript-status');
        if (saveState) {
          saveState.classList.add('write-save-state');
          counts.appendChild(saveState);
          const retry = node('manuscript-retry');
          if (retry) counts.appendChild(retry);
        }
        status.appendChild(counts);
        const views = element('div', 'write-status-views');
        const lenses = node('manuscript-lens-menu');
        if (lenses) views.appendChild(lenses);
        const focus = node('manuscript-focus-toggle');
        if (focus) views.appendChild(focus);
        const fullScreen = node('manuscript-fullscreen-toggle');
        if (fullScreen) views.appendChild(fullScreen);
        /* Text width stays in the Style panel. Every `[data-style-key]`
           control is run by one delegated `change` listener on the
           `#manuscript-side-style` form, so a select moved onto this line
           would look right and save nothing. */
        const zoom = doc.querySelector?.('.manuscript-zoom-controls');
        if (zoom) views.appendChild(zoom);
        status.appendChild(views);
        desk.appendChild(status);
      }

      /* The column's Book group: the selector and, beside it, a Manage menu
         holding the row of book buttons -- moved whole, file inputs and
         all, so every button keeps its id, its name and its listener. */
      function buildBookGroup(rail) {
        const select = node('manuscript-book-select');
        const field = select?.closest?.('label') || select;
        const actions = rail.querySelector('.manuscript-book-actions');
        if (!field || !actions || node('write-rail-book')) return;
        const group = element('div', 'write-rail-book');
        group.id = 'write-rail-book';
        group.setAttribute('role', 'group');
        group.setAttribute('aria-label', t('Book'));
        rail.insertBefore(group, field);
        group.appendChild(field);
        actions.classList.add('write-rail-books');
        actions.setAttribute('aria-label', t('Manage books'));
        const [manage] = menu(
          GROUP_LABELS.manage, 'write-rail-book-menu',
          'Start, import, rename or trash a book', actions);
        manage.id = 'write-rail-book-menu';
        group.appendChild(manage);
        syncBookGroup();
      }

      /* With no book to manage, the ways into one stand open under the
         selector: a first book is not something to look for in a menu. */
      function syncBookGroup() {
        const manage = node('write-rail-book-menu');
        if (!manage) return;
        const state = node('tab-manuscript')?.dataset?.writeState || '';
        const inline = OPEN_BOOK_STATES.includes(state);
        const was = manage.classList.contains('is-inline');
        manage.classList.toggle('is-inline', inline);
        node('write-rail-book')?.classList.toggle('is-open-row', inline);
        if (inline) manage.open = true;
        else if (was) manage.open = false;
        syncEmptyAction();
      }

      /* Use the original starting button on the empty desk, rather than
         showing a second proxy for it. Restore it to its rail slot once
         writing starts or the reference/trash panel takes the desk. */
      function syncEmptyAction() {
        const empty = node('manuscript-empty');
        const proxy = empty?.querySelector('[data-manuscript-empty-action]');
        const copy = empty?.querySelector('.manuscript-empty-copy');
        if (!proxy || !copy) return;
        for (const id of ['manuscript-new-book', 'manuscript-import-book', 'manuscript-import-scrivener', 'manuscript-new-chapter']) {
          const control = node(id);
          if (!control || startingActions.has(id)) continue;
          const anchor = doc.createComment(`Home of ${id}`);
          control.before(anchor);
          startingActions.set(id, { control, anchor, className: control.className });
        }
        const key = proxy.getAttribute('data-manuscript-empty-action');
        const id = !empty.classList.contains('hidden')
          ? ({ 'new-book': 'manuscript-new-book', 'new-chapter': 'manuscript-new-chapter' }[key])
          : null;
        let host = copy.querySelector('.write-empty-action');
        // Making the first book swaps the button the keyboard stands on for
        // the next step's: the focus goes on with it.
        const held = Boolean(host?.contains(doc.activeElement));
        if (id && !host) {
          host = element('div', 'write-empty-action');
          copy.appendChild(host);
        }
        for (const [name, home] of startingActions) {
          const here = name === id || (id === 'manuscript-new-book' && name.startsWith('manuscript-import-'));
          if (here) {
            if (home.control.parentElement !== host) {
              host.appendChild(home.control);
              home.control.className = name === id ? 'btn btn-primary' : 'btn btn-ghost';
            }
          } else if (home.control.parentElement !== home.anchor.parentElement) {
            home.anchor.after(home.control);
            home.control.className = home.className;
          }
        }
        proxy.hidden = Boolean(id && startingActions.has(id));
        if (host) host.hidden = !proxy.hidden;
        if (held && id && !host.contains(doc.activeElement)) node(id)?.focus({ preventScroll: true });
      }

      /* The left column is the book: its Book group, its chapters, and the
         two buttons under them. */
      function trimRail() {
        const rail = doc.querySelector?.('#tab-manuscript .manuscript-rail');
        if (!rail) return;
        rail.classList.add('write-rail');
        buildBookGroup(rail);
        // A row the strip emptied leaves its box, its padding and its rule
        // behind.
        for (const row of doc.querySelectorAll?.(
          '#tab-manuscript .manuscript-book-actions, #tab-manuscript .manuscript-book-tools,'
          + ' #tab-manuscript .manuscript-plan-actions, #tab-manuscript .manuscript-zoom-row') || []) {
          if (!row.querySelector('button, select, input:not([hidden]), a')) {
            row.classList.add('write-emptied');
          }
        }
      }

      /* Keep compact sheets between the visible panel tabs and status line,
         accounting for wrapping controls and the fixed workspace nav. */
      function syncMetrics() {
        syncPanelPlacement();
        const main = node('manuscript-main');
        // The side-by-side desk needs a 590 px writing area and a 280 px panel.
        if (main) main.dataset.writeDeskWide = String(main.clientWidth >= 590 + 280);
        const nav = doc.querySelector?.('.workspace-nav');
        const rect = nav?.getBoundingClientRect?.();
        const fixed = rect && rect.height > 0
          && win.getComputedStyle?.(nav)?.position === 'fixed'
          && rect.bottom >= (win.innerHeight || 0) - 2;
        const status = node('write-status')?.getBoundingClientRect?.();
        const bar = panelBar?.getBoundingClientRect?.();
        // Only the part of the status line inside the desk is kept clear. On
        // a short phone the toolbar pushes the status below the desk's edge,
        // and a panel stopping its whole height short of that edge left the
        // writing toolbar showing in the gap under it.
        const desk = main?.getBoundingClientRect?.();
        // Book tools can wrap to the start of a new line at larger text sizes.
        // Open towards the page so the chapter rail cannot cover its commands.
        for (const id of ['write-book-menu', 'write-chapter-menu']) {
          const menu = node(id);
          if (desk && menu) {
            const trigger = menu.getBoundingClientRect();
            menu.dataset.alignStart = String(trigger.left - desk.left < desk.right - trigger.right);
          }
        }
        const statusInside = status && desk
          ? Math.max(0, Math.min(status.bottom, desk.bottom) - status.top) : status?.height || 0;
        doc.body?.style?.setProperty(
          '--write-sheet-floor', fixed ? `${Math.round(rect.height)}px` : '0px');
        doc.body?.style?.setProperty('--write-status-h', `${Math.round(statusInside)}px`);
        doc.body?.style?.setProperty(
          '--write-panel-bar-h', bar ? `${Math.ceil(bar.height)}px` : '0px');
      }

      function observePanel() {
        const panel = side();
        const tabs = node('manuscript-side-tabs');
        const tab = node('tab-manuscript');
        if (tab && win.MutationObserver) {
          stateObserver = new win.MutationObserver(syncBookGroup);
          stateObserver.observe(tab, { attributes: true, attributeFilter: ['data-write-state'] });
          const empty = node('manuscript-empty');
          if (empty) stateObserver.observe(empty, {
            attributes: true, attributeFilter: ['class', 'data-manuscript-empty-action'], subtree: true,
          });
        }
        if (!panel || !win.MutationObserver) return;
        observer = new win.MutationObserver(() => {
          syncPanelToggle(); syncChaptersToggle(); syncMetrics();
        });
        observer.observe(panel, { attributes: true, attributeFilter: ['class'] });
        const rail = doc.querySelector?.('#tab-manuscript .manuscript-rail');
        if (rail) observer.observe(rail, { attributes: true, attributeFilter: ['class'] });
        const layout = node('manuscript-layout');
        if (layout) observer.observe(layout, { attributes: true, attributeFilter: ['class'] });
        if (tabs) {
          observer.observe(tabs, {
            subtree: true, attributes: true, attributeFilter: ['aria-selected'],
          });
        }
      }

      function init() {
        if (active || !buildStrip()) return controller;
        active = true;
        doc.body?.classList.add('write-workspace-ready');
        buildStatus();
        trimRail();
        buildPanelBar();
        syncEmptyAction();
        observePanel();
        syncPanelToggle();
        syncMetrics();
        listen(win, 'resize', syncMetrics);
        // The tab is hidden when this runs, so the status line measures zero
        // until the workspace is shown. Watch it rather than guess.
        if (win.ResizeObserver && node('write-status')) {
          sizes = new win.ResizeObserver(syncMetrics);
          sizes.observe(node('write-status'));
          if (panelBar) sizes.observe(panelBar);
          if (node('write-strip')) sizes.observe(node('write-strip'));
          if (node('manuscript-main')) sizes.observe(node('manuscript-main'));
        }
        // One menu at a time, and none of them outlive a click elsewhere.
        listen(doc, 'click', event => {
          closeMenus(event.target?.closest?.(MENUS) || null);
        }, true);
        listen(doc, 'keydown', event => {
          if (event.key === 'Escape') closeMenus();
          if (event.key !== '?' || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey
              || doc.body?.dataset.activeWorkspace !== 'write') return;
          // A question mark in prose or any form field remains text.
          if (event.target?.closest?.('input, textarea, select, [contenteditable="true"]')) return;
          const help = node('manuscript-shortcuts-open');
          if (help) { event.preventDefault(); help.click(); }
        });
        return controller;
      }

      function dispose() {
        for (const entry of listeners.splice(0).reverse()) {
          entry.target.removeEventListener?.(
            entry.type, entry.handler, entry.options);
        }
        observer?.disconnect?.();
        observer = null;
        if (tabsHome) {
          tabsHome.after(node('manuscript-side-tabs'));
          tabsHome.remove();
          tabsHome = null;
        }
        if (panelToggle) strip?.appendChild(panelToggle);
        node('write-chapters-toggle')?.remove();
        panelBar?.remove();
        panelBar = null;
        stateObserver?.disconnect?.();
        stateObserver = null;
        for (const { control, anchor, className } of startingActions.values()) {
          anchor.after(control); control.className = className; anchor.remove();
        }
        startingActions.clear();
        const empty = node('manuscript-empty');
        const proxy = empty?.querySelector('[data-manuscript-empty-action]');
        if (proxy) proxy.hidden = false;
        empty?.querySelector('.write-empty-action')?.remove();
        sizes?.disconnect?.();
        sizes = null;
        doc.body?.style?.removeProperty('--write-sheet-floor');
        doc.body?.style?.removeProperty('--write-status-h');
        doc.body?.style?.removeProperty('--write-panel-bar-h');
        if (node('manuscript-main')) delete node('manuscript-main').dataset.writeDeskWide;
        doc.body?.classList.remove('write-workspace-ready');
        active = false;
      }

      const controller = Object.freeze({
        init,
        dispose,
        togglePanel,
        syncPanelToggle,
        syncMetrics,
        syncBookGroup,
        activeTab,
        isInitialized: () => active,
      });
      return controller;
    }

    return {
      create, KEEP_MARKS, BOOK_CONTROLS, CHAPTER_CONTROLS, CHAPTER_WRITING_TOOLS,
      BOOK_MANAGEMENT, OPEN_BOOK_STATES, GROUP_LABELS,
      PANEL_NAMES,
    };
  }));

if (typeof document !== 'undefined') {
  const start = () => {
    const controller = globalThis.AtlasWriteWorkspace.create({ document, window });
    globalThis.AtlasWriteWorkspaceController = controller;
    controller.init();
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start, { once: true });
  } else {
    start();
  }
}

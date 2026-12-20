/* Presentation for the Compendium. Original links, forms and controllers
   remain the owners of navigation, searches, edits and transfers. */
(function (win, doc) {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function init() {
    const tab = doc.getElementById('tab-dossier');
    if (!tab || tab.dataset.compendiumReady) return;
    const side = tab.querySelector('.side-panel');
    const nav = doc.getElementById('codex-category-list');
    const content = doc.getElementById('dossier-content');
    const search = side?.querySelector('.search-field');
    const editor = doc.getElementById('lore-editor');
    const transfer = side?.querySelector('.codex-transfer-group');
    if (!nav || !content || !search || !editor || !transfer) return;
    tab.dataset.compendiumReady = 'true';
    /* The words this script writes are said again when the reader picks
       another language: the Compendium is built before the catalogue loads. */
    const sayings = [];
    const say = write => { write(); sayings.push(write); };
    const make = (tag, cls) => {
      const el = doc.createElement(tag);
      if (cls) el.className = cls;
      return el;
    };
    const icon = name => {
      const svg = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.classList.add('icon'); svg.setAttribute('aria-hidden', 'true');
      const use = doc.createElementNS(svg.namespaceURI, 'use');
      use.setAttribute('href', '#i-' + name); svg.appendChild(use);
      return svg;
    };
    const desktop = () => win.matchMedia('(min-width: 900px)').matches;
    const sectionIcons = { overview: 'globe', questions: 'target', story_hooks: 'star',
      lands: 'brief-land', gazetteer: 'atlas', maps: 'atlas', cultures: 'brief-peoples',
      world: 'library', timeline: 'rotate', religions: 'generate', trade: 'route',
      places_of_power: 'star', relations: 'disks', lore: 'lore',
      companion: 'brief-story', impact: 'search', notes: 'library', your_pages: 'lore', names: 'wc-annotate',
      lexicon: 'brief-tongues', renames: 'shuffle', descriptions: 'lore', lore_import: 'download' };
    const authoringIcons = { 'btn-open-lineages': 'disks', 'btn-open-flags': 'wc-territory',
      'btn-open-arms': 'sc-realm', 'btn-open-dynasty': 'brief-peoples', 'btn-open-token-composer': 'target', 'btn-open-tongue-studio': 'brief-tongues',
      'btn-open-magic': 'generate', 'btn-open-pantheon': 'star', 'btn-open-factions': 'disks' };
    for (const link of nav.querySelectorAll('.codex-nav-link, .codex-authoring-link')) {
      const caption = make('span'); caption.append(...link.childNodes);
      // Keep translated captions separate from their decorative icons.
      if (link.hasAttribute('data-i18n')) {
        caption.setAttribute('data-i18n', link.getAttribute('data-i18n'));
        link.removeAttribute('data-i18n');
      }
      if (link.dataset.view && !link.title && !link.dataset.tip) {
        const section = caption.dataset.i18n || caption.textContent.trim();
        say(() => { link.dataset.tip = t('Read the {name} section of this world’s Compendium.', {name: t(section)}); });
      }
      link.append(icon(authoringIcons[link.id] || sectionIcons[link.dataset.view] || 'lore'), caption);
    }
    const groups = [];
    const icons = { overview: 'target', reference: 'globe', studios: 'wc-annotate', writing: 'lore', canon: 'chronicle' };
    for (const group of nav.querySelectorAll('.codex-nav-group')) {
      const heading = group.querySelector('.codex-nav-heading');
      const list = group.querySelector('.toc-list');
      const details = make('details', 'compendium-section');
      const summary = make('summary');
      const count = make('span', 'compendium-section-count');
      count.setAttribute('aria-hidden', 'true');
      summary.append(icon(icons[group.dataset.codexGroup]), heading, count);
      details.append(summary, list); group.appendChild(details);
      details.open = !desktop() || Boolean(group.querySelector('.active'));
      groups.push({ group, details, heading, count, links: [...list.querySelectorAll('.codex-nav-link, .codex-authoring-link')] });
    }

    /* The one World reference page (UF20) merged World charts, World facts
       and the Physical dossier. The finder still answers to the old names:
       typing one finds the page, and the click opens that section. The same
       names are the command palette's words for the page. */
    const WORLD_SECTIONS = Object.freeze([
      ['charts', 'World charts'], ['facts', 'World facts'], ['dossier', 'Physical dossier'],
    ]);
    const worldLink = nav.querySelector('.codex-nav-link[data-view="world"]');
    function worldSectionFor(query) {
      if (!query) return '';
      const found = WORLD_SECTIONS.find(([, label]) =>
        t(label).toLocaleLowerCase().includes(query));
      return found ? found[0] : '';
    }
    say(() => {
      if (!worldLink) return;
      worldLink.dataset.search = WORLD_SECTIONS.map(([, label]) => t(label)).join(' ');
    });

    // A section finder does not overwrite the original page-text query.
    const finder = make('div', 'search-field compendium-section-finder');
    const input = make('input'); input.type = 'search'; input.id = 'compendium-section-search';
    say(() => { input.placeholder = t('Find a section or page'); input.setAttribute('aria-label', t('Find a Compendium section or page')); });
    finder.append(icon('search'), input); side.insertBefore(finder, nav);
    const status = make('p', 'compendium-section-status');
    status.setAttribute('role', 'status'); status.hidden = true; nav.after(status);
    const importLink = transfer.querySelector('.codex-nav-link');
    /* In the Import & export menu, Import lore is a button like the exports
       under it, not a plain link that reads as a subheading. */
    const importCaption = make('span');
    importCaption.append(...importLink.childNodes);
    if (importLink.hasAttribute('data-i18n')) {
      importCaption.setAttribute('data-i18n', importLink.getAttribute('data-i18n'));
      importLink.removeAttribute('data-i18n');
    }
    importLink.classList.add('btn', 'btn-ghost', 'btn-block');
    importLink.append(icon('folder'), importCaption);
    const importResult = make('button', 'btn btn-ghost compendium-transfer-result');
    importResult.type = 'button'; importResult.hidden = true;
    importResult.append(icon('download'), importLink.textContent.trim()); status.after(importResult);
    importResult.addEventListener('click', () => importLink.click());
    /* The one box also searches every page: the gazetteer reads its index
       of every named thing and the author's lore for the words typed. */
    const everyPage = make('button', 'btn btn-ghost compendium-transfer-result compendium-every-page');
    everyPage.type = 'button'; everyPage.hidden = true;
    const everyPageCaption = make('span');
    everyPage.append(icon('search'), everyPageCaption); importResult.after(everyPage);
    everyPage.addEventListener('click', () => {
      const query = input.value.trim();
      const gazetteer = nav.querySelector('.codex-nav-link[data-view="gazetteer"]');
      const pageSearch = doc.getElementById('codex-search');
      if (!query || !gazetteer || !pageSearch) return;
      gazetteer.click();
      pageSearch.value = query;
      pageSearch.dispatchEvent(new win.Event('input', { bubbles: true }));
    });
    let beforeFilter = null;
    const app = doc.getElementById('app');
    function available(link) {
      return app.dataset.surface !== 'essentials'
        || app.dataset.depthOpen?.split(' ').includes('codex')
        || link.closest('li').dataset.depth !== 'advanced';
    }
    function filter() {
      const query = input.value.trim().toLocaleLowerCase();
      if (query && !beforeFilter) beforeFilter = new Map(groups.map(row => [row.details, row.details.open]));
      let total = 0;
      for (const row of groups) {
        const groupMatches = row.heading.textContent.toLocaleLowerCase().includes(query);
        let matches = 0;
        for (const link of row.links) {
          const section = link === worldLink ? worldSectionFor(query) : '';
          if (link === worldLink) {
            if (query && section) link.dataset.section = section;
            else delete link.dataset.section;
          }
          const matchesText = !query || groupMatches || Boolean(section)
            || link.textContent.toLocaleLowerCase().includes(query);
          link.closest('li').hidden = !matchesText;
          if (matchesText && available(link)) matches++;
        }
        row.count.textContent = String(matches);
        row.group.hidden = Boolean(query && !matches);
        if (query) row.details.open = matches > 0;
        else if (beforeFilter) row.details.open = beforeFilter.get(row.details);
        total += matches;
      }
      const importMatches = Boolean(query && importLink.textContent.toLocaleLowerCase().includes(query));
      importResult.hidden = !importMatches;
      if (importMatches) total++;
      everyPage.hidden = !query;
      if (query) everyPageCaption.textContent = t('Search every page for “{query}”', { query: input.value.trim() });
      status.hidden = !query;
      status.textContent = total ? (total === 1 ? t('1 section found') : t('{count} sections found', { count: total }))
        : t('No matching sections. Try another name.');
      if (!query) beforeFilter = null;
    }
    input.addEventListener('input', filter);
    input.addEventListener('keydown', event => {
      if (event.key === 'Escape' && input.value) { input.value = ''; filter(); }
    });

    /* The workspace focus's sections (workspace-focus.js), pinned above the
       five groups as shortcuts to the sections themselves: each opens its
       own link, which stays where it is. Under a focus the groups start
       folded, the one holding the open section excepted, so the pins lead;
       every section is still one click away and the finder reads them all. */
    const pins = make('div', 'codex-nav-group compendium-focus');
    pins.setAttribute('role', 'group');
    pins.setAttribute('aria-labelledby', 'codex-group-focus');
    const pinsHeading = make('span', 'side-label codex-nav-heading');
    pinsHeading.id = 'codex-group-focus';
    const pinsList = make('ul', 'toc-list compendium-focus-list');
    pins.append(pinsHeading, pinsList);
    pins.hidden = true;
    nav.prepend(pins);
    let pinnedFocus = null;
    function renderFocus() {
      const focus = win.AtlasWorkspaceFocus?.instance;
      const current = focus?.current?.() || 'everything';
      const views = current === 'everything' ? [] : focus.lead('codex');
      pinsList.replaceChildren();
      for (const view of views) {
        const link = nav.querySelector(`.codex-nav-link[data-view="${view}"]`);
        if (!link) continue;
        const item = make('li');
        // Essentials holds a pin back with its section.
        const holder = link.closest('li');
        for (const name of ['data-depth', 'data-depth-scope']) {
          if (holder?.hasAttribute(name)) item.setAttribute(name, holder.getAttribute(name));
        }
        const pin = make('button', 'btn btn-ghost btn-sm compendium-focus-link');
        pin.type = 'button';
        pin.dataset.focusView = view;
        const caption = make('span');
        caption.textContent = link.textContent.trim();
        pin.append(icon(sectionIcons[view] || 'lore'), caption);
        pin.addEventListener('click', () => link.click());
        item.appendChild(pin);
        pinsList.appendChild(item);
      }
      pinsHeading.textContent = focus?.heading?.() ? t(focus.heading()) : '';
      pins.hidden = !pinsList.children.length || Boolean(input.value.trim());
      // A change of focus folds the groups again; a language change does not.
      if (pinnedFocus !== current && current !== 'everything') {
        for (const row of groups) row.details.open = Boolean(row.group.querySelector('.active'));
      }
      pinnedFocus = current;
    }
    say(renderFocus);
    input.addEventListener('input', () => {
      pins.hidden = !pinsList.children.length || Boolean(input.value.trim());
    });
    win.addEventListener('atlas:workspace-focus-changed', renderFocus);

    // Both tools stay at the foot. Their original forms open beside the
    // navigation, where controls and labels have useful width.
    const footer = make('div', 'compendium-side-actions');
    const transfers = make('details', 'compendium-transfer-menu');
    transfers.id = 'compendium-transfers';
    const transferTrigger = make('summary'), transferCaption = make('span');
    say(() => { transferCaption.textContent = t('Import & export'); });
    transferTrigger.append(icon('download'), transferCaption);
    transfers.append(transferTrigger, transfer); footer.append(editor, transfers); side.appendChild(footer);
    editor.querySelector(':scope > summary').prepend(icon('lore'));
    for (const menu of [editor, transfers]) menu.addEventListener('toggle', () => {
      if (menu.open) for (const other of [editor, transfers]) if (other !== menu) other.open = false;
    });
    let opener = null;
    // A jump menu adopts the original sections without replacing their
    // forms. Drafts, lazy tool mounting and direct authoring links keep the
    // same DOM nodes and the same save/undo owners.
    function initLoreDesk() {
      const body = doc.getElementById('lore-editor-body');
      if (!body) return;
      body.classList.add('lore-desk');
      const head = make('header', 'lore-desk-head');
      const titleRow = make('div', 'lore-desk-title-row');
      const title = make('h3');
      const close = make('button', 'icon-btn'); close.type = 'button';
      close.textContent = '×';
      /* A studio whose forms live in this desk (Arms, Flag maker, the trees)
         is named in the title while its section is shown, as the studios
         with dialogs of their own are (UF23). */
      let studioName = '';
      const sayTitle = () => {
        title.textContent = studioName ? t(studioName) : t('Lore editor');
        close.setAttribute('aria-label', studioName ? t('Close {name}', { name: t(studioName) }) : t('Close lore editor'));
      };
      say(sayTitle);
      close.dataset.panelClose = ''; close.dataset.lorePresentation = '';
      close.addEventListener('click', () => closeTools(true));
      // The desk is entered at its title, so Escape and Tab start inside it.
      title.tabIndex = -1;
      titleRow.append(title, close);
      const commands = make('div', 'lore-desk-commands');
      const label = make('label', 'lore-desk-jump');
      const caption = make('span');
      const jump = make('select'); jump.dataset.lorePresentation = '';
      jump.dataset.tip = 'Go directly to the selected section of the lore editor.';
      say(() => { caption.textContent = t('Section'); jump.setAttribute('aria-label', t('Jump to a Lore editor section')); });
      label.append(caption, jump); commands.append(label);
      /* Arms, diplomacy, armies and markets edit "the chosen realm", and the
         realm list belongs to Realm details, which the one-section desk
         hides. Those sections show this copy of it beside Section, so the
         author can change realm without leaving the section they are in. */
      const realmLabel = make('label', 'lore-desk-jump lore-desk-realm');
      const realmCaption = make('span'); realmCaption.textContent = t('Realm');
      realmCaption.dataset.i18n = 'Realm';
      const realmPick = make('select'); realmPick.id = 'lore-desk-realm';
      realmPick.setAttribute('aria-label', t('Realm to edit'));
      realmPick.dataset.i18nAttrs = 'aria-label';
      realmLabel.append(realmCaption, realmPick); realmLabel.hidden = true;
      commands.append(realmLabel);
      const realmSource = doc.getElementById('le-realm-select');
      function syncRealmPick() {
        if (!realmSource) return;
        realmPick.innerHTML = realmSource.innerHTML;
        realmPick.value = realmSource.value;
        realmPick.disabled = realmSource.disabled;
      }
      if (realmSource) {
        new win.MutationObserver(syncRealmPick).observe(realmSource,
          { childList: true, attributes: true, attributeFilter: ['disabled'] });
        realmSource.addEventListener('change', syncRealmPick);
        realmPick.addEventListener('change', () => {
          realmSource.value = realmPick.value;
          realmSource.dispatchEvent(new win.Event('change', { bubbles: true }));
        });
      }
      const history = body.querySelector('.le-history');
      if (history) commands.append(history);
      head.append(titleRow, commands);
      // A save refused because the lore changed elsewhere is said where it
      // stays in view, whichever section the author is in.
      const conflict = body.querySelector('#le-conflict');
      if (conflict) head.append(conflict);
      body.prepend(head);
      const sections = [
        ['World', 'World name', 'le-world-name'],
        ['World', 'Rename a place or people', 'le-rename-kind'],
        ['World', 'Suggested lore', 'le-generated-lore'],
        ['World', 'Realms & settlements', 'le-peoples'],
        ['Realm', 'Realm details', 'le-realm-select'],
        ['Realm', 'Arms', 'le-arms'], ['Realm', 'Flags', 'le-flags'],
        ['Realm', 'Diplomacy', 'le-diplomacy'], ['Realm', 'Political hierarchy', 'le-provinces'],
        ['Realm', 'Armies & fleets', 'le-regiments'], ['Realm', 'Markets', 'le-markets'],
        ['Realm', 'Political detail', 'le-political-detail'],
        ['Records', 'Timeline events', 'le-era-select'],
        ['Records', 'Story hooks', 'le-hook-title'], ['Records', 'Author notes', 'le-note-slug'],
        ['Records', 'Religion & language trees', 'le-lineages'],
        ['Records', 'Faiths of the realms', 'le-faith-select'],
        ['Advanced', 'Raw JSON overrides', 'le-json'],
      ];
      const targets = new Map();
      // The sections that edit the realm chosen in Realm details.
      const REALM_SECTIONS = new Set(['le-arms', 'le-diplomacy', 'le-regiments', 'le-markets']);
      function syncSections() {
        const prior = jump.value;
        const blank = make('option'); blank.value = ''; blank.textContent = t('Choose a section…'); blank.disabled = true;
        const options = [blank], categories = new Map(); targets.clear();
        for (const [category, name, anchor] of sections) {
          const node = doc.getElementById(anchor);
          const section = node?.closest('.le-group');
          if (!section || !body.contains(section)) continue;
          if (!section.id) section.id = 'lore-section-' + anchor;
          section.classList.add('lore-desk-section');
          if (section.tagName === 'DETAILS' && !section.dataset.loreSectionNavigation) {
            section.dataset.loreSectionNavigation = '';
            section.addEventListener('toggle', () => {
              if (section.open && editor.open && section.hidden) showSection(section);
            });
          }
          // Section headings are content, while labels that contain a
          // field remain labels. Keep translation attributes and hint nodes.
          const old = section.querySelector(':scope > label');
          if (old && !old.htmlFor && !old.querySelector('input, select, textarea')) {
            const heading = make('h3', 'lore-desk-section-title');
            for (const attr of old.attributes) heading.setAttribute(attr.name, attr.value);
            heading.classList.add('lore-desk-section-title');
            heading.append(...old.childNodes); old.replaceWith(heading);
          }
          if (!categories.has(category)) {
            const group = make('optgroup'); group.label = t(category);
            categories.set(category, group); options.push(group);
          }
          const option = make('option'); option.value = section.id; option.textContent = t(name);
          categories.get(category).append(option); targets.set(section.id, section);
        }
        // The same index also opens tools with a home outside this desk.
        // Reuse their buttons so subject choice and loading stay with the owner.
        const studios = make('optgroup');
        studios.label = t('Studios');
        for (const door of nav.querySelectorAll('[data-codex-group="studios"] .codex-authoring-link:not([data-lore-section])')) {
          const option = make('option');
          option.value = door.id;
          option.textContent = t(door.querySelector('[data-i18n]').dataset.i18n);
          option.title = door.dataset.tip || door.title;
          studios.append(option);
        }
        options.push(studios);
        jump.replaceChildren(...options);
        // Visibility must be settled before the native editor toggle. A
        // saved preview can observe the disclosure opening before that event.
        showSection(targets.get(prior));
      }
      function studioFor(section) {
        if (!section) return '';
        for (const door of nav.querySelectorAll('[data-codex-group="studios"] [data-lore-section]')) {
          if (doc.getElementById(door.dataset.loreSection)?.closest('.le-group') === section) {
            return door.querySelector('[data-i18n]')?.dataset.i18n || door.dataset.i18n || '';
          }
        }
        return '';
      }
      function showSection(section) {
        for (const candidate of new Set(targets.values())) candidate.hidden = candidate !== section;
        studioName = studioFor(section);
        sayTitle();
        if (section?.tagName === 'DETAILS') section.open = true;
        jump.value = section?.id || '';
        realmLabel.hidden = !REALM_SECTIONS.has(section?.id);
        if (!realmLabel.hidden) syncRealmPick();
      }
      function headSize() {
        if (head.offsetHeight) body.style.setProperty('--lore-desk-head-h', head.offsetHeight + 'px');
      }
      // A tool shortcut selects its section before opening the shared editor.
      // Native details toggle events arrive later than visibility observers.
      body.addEventListener('atlas:lore-section-request', event => {
        const section = event.target;
        if (side.classList.contains('is-panel-collapsed')) side.querySelector('.panel-collapse-toggle')?.click();
        if (!targets.has(section.id)) syncSections();
        if (targets.get(section.id) === section) {
          if (event.detail?.opener) opener = event.detail.opener;
          showSection(section);
        }
      });
      // Import/Export and the palette can invoke these same buttons from
      // another workspace. Open the desk before presenting its selected form.
      for (const door of nav.querySelectorAll('[data-lore-section]')) {
        door.addEventListener('click', async () => {
          if (!tab.classList.contains('active')) await win.switchTab('dossier');
          const section = doc.getElementById(door.dataset.loreSection);
          if (!section || !tab.classList.contains('active')) return;
          section.dispatchEvent(new win.CustomEvent('atlas:lore-section-request', {
            bubbles: true, detail: { opener: door },
          }));
          editor.open = true;
          body.scrollTop = 0;
          jump.focus({ preventScroll: true });
        });
      }
      jump.addEventListener('change', () => {
        const section = targets.get(jump.value);
        if (!section) {
          const door = doc.getElementById(jump.value);
          if (door && nav.contains(door)) {
            jump.value = [...targets.values()].find(row => !row.hidden)?.id || '';
            closeTools(true);
            door.click();
          }
          return;
        }
        showSection(section);
        headSize();
        if (body.scrollHeight > body.clientHeight) {
          body.scrollTop += section.getBoundingClientRect().top
            - head.getBoundingClientRect().bottom - 12;
        } else section.scrollIntoView({ block: 'start' });
      });
      new win.MutationObserver(syncSections).observe(body, { childList: true });
      if (win.ResizeObserver) new win.ResizeObserver(headSize).observe(head);
      editor.addEventListener('toggle', () => {
        headSize();
        if (editor.open && !jump.value) {
          const section = [...targets.values()].find(candidate => candidate.tagName === 'DETAILS' && candidate.open)
            || targets.values().next().value;
          if (section) showSection(section);
        }
      });
      doc.getElementById('btn-open-suggested-lore')?.addEventListener('click', () => {
        syncSections();
        showSection(targets.get('le-generated-lore'));
        editor.open = true;
        doc.getElementById('le-generated-lore-toggle')?.focus();
      });
      syncSections(); headSize();
      sayings.push(syncSections);
    }
    initLoreDesk();
    // World Bible: the World workspace's export, whose dialog and script
    // load with that workspace; a writer here need not have opened it.
    doc.getElementById('btn-compendium-world-bible')?.addEventListener('click', async () => {
      closeTools();
      try {
        if (typeof workspaceAssets !== 'undefined') await workspaceAssets.ensure('world');
      } catch (error) { /* the button below says what failed */ }
      doc.getElementById('btn-dl-world-bible')?.click();
    });
    /* A Studios link (Arms, Flag maker, the trees) opens
       the Lore editor from the reference list. Focus goes into the desk, so
       Escape closes it, and comes back to that link afterwards. */
    editor.addEventListener('toggle', () => {
      if (!editor.open) return;
      const from = doc.activeElement?.closest?.('.codex-authoring-link');
      if (!from) return;
      opener = from;
      win.requestAnimationFrame(() => {
        if (editor.open && !editor.contains(doc.activeElement)) {
          editor.querySelector('.lore-desk-title-row h3')?.focus({ preventScroll: true });
        }
      });
    });
    nav.addEventListener('click', event => {
      const door = event.target.closest('.codex-authoring-link');
      if (door && !door.dataset.loreSection) closeTools();
    }, true);
    function closeTools(restore = false) {
      for (const menu of [editor, transfers]) if (menu.open) {
        menu.open = false;
        if (!restore) continue;
        const back = menu === editor && opener?.isConnected && opener.offsetParent ? opener
          : menu.querySelector(':scope > summary');
        back.focus();
      }
      opener = null;
    }
    doc.addEventListener('click', event => {
      // Authoring links open one of these tools from the reference list.
      if (event.target.closest('.codex-authoring-link, [data-record-studio]')) return;
      // Other app dialogs can be part of an editor operation.
      // A row handler can replace its button before the click reaches this
      // listener. The original event path still identifies the open tool.
      const path = event.composedPath?.() || [];
      const inTool = path.includes(footer) || footer.contains(event.target);
      const inDialog = path.some(node => node.matches?.('dialog, .modal, [role="dialog"]'))
        || event.target.closest('dialog, .modal, [role="dialog"]');
      if (event.target.closest('.codex-nav-link')
          || (!inTool && !inDialog)) closeTools();
    });
    doc.addEventListener('keydown', event => {
      if (event.key === 'Escape' && footer.contains(doc.activeElement)) {
        closeTools(true); event.preventDefault();
      }
    });

    const desk = make('div', 'compendium-desk');
    const head = make('header', 'compendium-page-tools');
    const current = make('span', 'compendium-current-section');
    current.setAttribute('aria-live', 'polite');
    // Find in page: words on the page shown, beside Find a section or page,
    // which searches the whole Compendium.
    say(() => {
      search.querySelector('input').placeholder = t('Find in page');
      search.querySelector('input').setAttribute('aria-label', t('Search text in the current Compendium view'));
    });
    // Any page on paper, or saved as a PDF from the print dialog (web/gazetteer.js printView).
    const print = make('button', 'btn btn-ghost btn-sm compendium-print');
    print.type = 'button';
    print.textContent = t('Print or PDF');
    print.dataset.i18n = 'Print or PDF';
    print.title = t('Print this page, or save it as a PDF from the print dialog');
    print.dataset.i18nAttrs = 'title';
    print.addEventListener('click', () => doc.dispatchEvent(new win.CustomEvent('cartovox:compendium-print')));
    content.before(desk); head.append(current, print, search); desk.append(head, content);
    // On a phone the section index and reading pane share one scroll area.
    // Move the reader, including keyboard focus, to the page they chose.
    current.tabIndex = -1;
    side.addEventListener('click', event => {
      if (desktop() || !event.target.closest('.codex-nav-link[data-view]')) return;
      win.requestAnimationFrame(() => {
        if (!desk.getClientRects().length) return;
        current.focus({ preventScroll: true });
        desk.scrollIntoView({ block: 'start', behavior: 'instant' });
      });
    });
    let lastView = null;
    function selected() {
      const link = tab.querySelector('.codex-nav-link.active');
      if (!link) return;
      current.textContent = link.textContent.trim();
      transfers.querySelector(':scope > summary').classList.toggle('is-current', link === importLink);
      for (const item of tab.querySelectorAll('.codex-nav-link')) {
        if (item === link) item.setAttribute('aria-current', 'page');
        else item.removeAttribute('aria-current');
      }
      if (lastView !== link.dataset.view) {
        if (input.value) { input.value = ''; filter(); }
        const row = groups.find(row => row.links.includes(link));
        if (row) row.details.open = true;
        lastView = link.dataset.view;
      }
    }
    // Only observe original links, so styling the surrounding groups never
    // feeds back into the observer or into the feature controllers.
    const selection = new win.MutationObserver(selected);
    for (const link of tab.querySelectorAll('.codex-nav-link')) selection.observe(link, { attributes: true, attributeFilter: ['class'] });
    new win.MutationObserver(filter).observe(app, { attributes: true, attributeFilter: ['data-surface', 'data-depth-open'] });

    function cards() {
      const compact = [...content.querySelectorAll(':scope > .author-question-card.is-compact')];
      if (!compact.length) return;
      const grid = make('div', 'compendium-question-grid'); compact[0].before(grid);
      for (const card of compact) {
        const heading = card.querySelector(':scope > h3');
        const context = card.querySelector(':scope > p');
        if (heading && context) {
          const detail = make('details', 'compendium-question-context');
          const summary = make('summary'); summary.title = t('Show the context for this question');
          heading.before(detail); summary.appendChild(heading); detail.append(summary, context);
        }
        grid.appendChild(card);
      }
    }
    new win.MutationObserver(cards).observe(content, { childList: true });
    cards(); filter(); selected();
    win.addEventListener('atlas:interface-language-changed', () => {
      for (const write of sayings) write();
      // The section line and the finder's count are read from the links.
      selected();
      if (input.value) filter();
    });
  }
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
}(window, document));

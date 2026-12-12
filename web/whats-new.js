/* What's new in CartoVox, written for one version: its edition.

   The cards say what that version brought (first-run-tour.js holds the
   edition, WHATS_NEW_EDITION). After an update the small update card
   offers it with "Take the tour" (update-card.js); it never opens by
   itself. Help, the command palette, the desktop Help menu and the title
   screen open it at any time.

   A card, not a sheet (the welcome's rule, "onboarding never traps"): the
   list of what came down the left, one picture and three sentences for the
   one chosen, and a Show me that opens it on the world that is open. Show
   me never does the work: it opens the panel, the sheet or the tool and
   outlines the control to start with. A feature that needs a world says so
   and offers the Library instead. Its close is in its corner, Skip leaves
   at any card, and the last card's own path is the author's worlds.

   It loads on demand (index.html, data-workspace-asset="whats-new"); the
   Library never pays for it. */
(function attachCartoVoxWhatsNew(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxWhatsNew = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function whatsNewModule() {
    'use strict';

    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* How long Show me waits for a workspace that is still loading its
       scripts before it gives up and leaves the reader there. */
    const WAIT_MS = 8000;
    const POLL_MS = 120;

    /* --- what this version brings -----------------------------------------
       Each card: its words (catalog messages), its picture (taken from a
       world built in CartoVox itself, assets/whats-new/1.2/), whether Show
       me needs an open world, and the Show me itself. */
    const PICTURES = 'assets/whats-new/1.2/';
    const FEATURES = Object.freeze([
      {
        id: 'rings', title: 'Planet + ring',
        text: 'Build a simulated planet with an inhabited ring in the same sky, or a system of two to five rings round one star. Neighbouring rings cast moving eclipse bands, and a 3D view shows them all turning.',
        needsWorld: false,
      },
      {
        id: 'earth', title: 'Real Earth',
        text: 'Build Earth itself from Create: Quick or Full Earth, or one of eight regions. Observed Earth adds measured climate and Earth’s own names for seas, ranges and rivers. Lakes hold their water, polar seas keep their ice, and no real cities are placed.',
        needsWorld: false,
      },
      {
        id: 'growth', title: 'Cities that grow',
        text: 'Watch a town grow from a hamlet. In the City builder, How the city grew plays it from where it began, at a river crossing, a harbour or under a castle, through the market town and its walls to faubourgs along the roads out of the gates, then the suburbs. Towns your world’s history dates grow by its dates, and six named city styles set the plan.',
        needsWorld: true,
      },
      {
        id: 'family', title: 'Family trees',
        text: 'Open a character’s family tree from their dossier. Add a parent, partner or child from a card, or drag one person onto another. Adoptive and foster families come in through GEDCOM.',
        needsWorld: true,
      },
      {
        id: 'arms', title: 'Heraldry workshop',
        text: 'Design arms for realms, houses and places: 15 shields, 30 divisions, 12 line styles and 164 charges, with helm, crest, supporters and motto. Or import a picture of your own.',
        needsWorld: true,
      },
      {
        id: 'stars', title: 'Edit the star system',
        text: 'In Sky & planet, change the star, the planets and their moons on the live orrery. Their orbits move as you edit, before anything is saved.',
        needsWorld: true,
      },
      {
        id: 'vault', title: 'Live vault',
        text: 'Link a folder, such as your Obsidian vault, and the Compendium keeps it in step both ways. Edits to CartoVox’s pages come back as lore edits, and nothing is lost when both sides change. Your pages reads the notes you keep there.',
        needsWorld: true,
      },
      {
        id: 'scenes', title: 'Ready-made scenes',
        text: 'Start a scene as a Tavern, Market, Castle, Harbour or Battlefield, already furnished and lit for its time of day. A hotspot can hold a note only the game master sees.',
        needsWorld: true,
      },
      {
        id: 'chronicle', title: 'Living history',
        text: 'Each event in a history run says what led to it and what followed, and each era tells its own story. Drag events along the years, then print a Player chronicle with no secrets in it.',
        needsWorld: true,
      },
      {
        id: 'zoom', title: 'Deep zoom',
        text: 'Zoom far into the World map and the ground stays natural: no blocky cells, no grid lines, and valleys run as continuous grooves.',
        needsWorld: true,
      },
      {
        id: 'projections', title: 'More projections',
        text: 'Read the World map, atlas and exports in six projections, or unfold the world as a Dymaxion map with a seam editor. Export twelve monthly satellite-look plates and a looping GIF.',
        needsWorld: true,
      },
    ].map(feature => Object.freeze({ ...feature, image: `${PICTURES}${feature.id}.webp`,
      art: () => `<img src="${PICTURES}${feature.id}.webp" alt="" decoding="async">` })));

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const appState = context.state || (() => null);
      const go = context.switchTab || (() => {});
      const edition = String(context.edition || '');
      const focusFallback = context.focusFallback || (() => {});
      const onOwnWorlds = context.onOwnWorlds || (() => go('archive'));
      const onClose = context.onClose || (() => {});
      const later = context.setTimeout || ((callback, delay) => setTimeout(callback, delay));

      let index = 0;
      let open = false;
      let returnFocus = null;
      let initialized = false;
      /* Each Show me gets a number; a later one, or closing, stops an
         earlier one still waiting for its workspace. */
      let showing = 0;

      function node(id) { return doc.getElementById?.(id) || null; }
      function current() { return FEATURES[index] || FEATURES[0]; }
      function hasWorld() { return Boolean(appState()?.activeWorldId); }

      function escapeText(value) {
        return String(value ?? '').replace(/[&<>"']/g, character => ({
          '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
        })[character]);
      }

      /* --- drawing the card ------------------------------------------- */
      function renderList() {
        const list = node('whats-new-list');
        if (!list) return;
        list.innerHTML = FEATURES.map((feature, position) => `<button type="button"
            class="whats-new-item${position === index ? ' is-current' : ''}" role="tab"
            data-whats-new-go="${position}" aria-selected="${position === index}"
            aria-controls="whats-new-card">${escapeText(t(feature.title))}</button>`).join('');
      }

      function render() {
        const feature = current();
        const last = index === FEATURES.length - 1;
        renderList();
        const eyebrow = node('whats-new-eyebrow');
        if (eyebrow) {
          // Said through t() with the number, and marked live so a language
          // change says it again (as the title screen's pill is).
          eyebrow.removeAttribute?.('data-i18n');
          eyebrow.setAttribute?.('data-i18n-live', '');
          eyebrow.textContent = edition
            ? t('What’s new in CartoVox {version}', { version: edition }) : t('What’s new');
        }
        const title = node('whats-new-title');
        if (title) title.textContent = t(feature.title);
        const text = node('whats-new-text');
        if (text) text.textContent = t(feature.text);
        const figure = node('whats-new-figure');
        if (figure) {
          figure.innerHTML = feature.art();
          figure.dataset.feature = feature.id;
        }
        const count = node('whats-new-count');
        if (count) count.textContent = t('{number} of {count}', { number: index + 1, count: FEATURES.length });
        renderShowMe();
        const back = node('whats-new-back');
        if (back) back.disabled = index === 0;
        node('whats-new-next')?.classList.toggle('hidden', last);
        node('whats-new-own')?.classList.toggle('hidden', !last);
        node('whats-new-skip')?.classList.toggle('hidden', last);
      }

      /* Show me, or what it needs first. */
      function renderShowMe() {
        const feature = current();
        const button = node('whats-new-show');
        const note = node('whats-new-note');
        const blocked = feature.needsWorld && !hasWorld();
        if (button) {
          button.textContent = blocked ? t('Open a world first') : t('Show me');
          button.setAttribute?.('data-tip', blocked ? t('Open World Library') : t('Open this feature in the studio.'));
        }
        if (note) {
          note.textContent = blocked
            ? t('This one works on a saved world. Open one from the Library, or build the example world there.')
            : '';
        }
      }

      function show(position) {
        const list = node('whats-new-list');
        const inList = Boolean(list?.contains?.(doc.activeElement));
        index = Math.max(0, Math.min(Number(position) || 0, FEATURES.length - 1));
        render();
        /* Redrawing the list, disabling Back on the first card or hiding
           Next on the last dropped the focus to the page, where Esc then
           closed the title screen beneath the card too. Keep it on the
           card: the current title, or the step button that replaced it. */
        const active = doc.activeElement;
        const lost = !active || active === doc.body || active.disabled
          || active.classList?.contains?.('hidden');
        if (inList) list.querySelector?.('.is-current')?.focus?.({ preventScroll: true });
        else if (lost) {
          const last = index === FEATURES.length - 1;
          node(last ? 'whats-new-own' : 'whats-new-next')?.focus?.({ preventScroll: true });
        }
      }

      /* --- Show me ----------------------------------------------------- */
      function until(test, ticket) {
        return new Promise(resolve => {
          const started = Date.now();
          const look = () => {
            if (ticket !== showing) { resolve(null); return; }
            let found = null;
            try { found = test(); } catch (_error) { found = null; }
            if (found) { resolve(found); return; }
            if (Date.now() - started > WAIT_MS) { resolve(null); return; }
            later(look, POLL_MS);
          };
          look();
        });
      }

      /* Outline the control to start with, as Help's tool tour does. */
      function point(target) {
        if (!target) return;
        const reduced = doc.documentElement?.getAttribute?.('data-motion') === 'reduced';
        target.scrollIntoView?.({ block: 'center', behavior: reduced ? 'auto' : 'smooth' });
        target.classList?.add('route-highlight');
        later(() => target.classList?.remove('route-highlight'), 2200);
        target.focus?.({ preventScroll: true });
      }

      const visible = selector => [...(doc.querySelectorAll?.(selector) || [])]
        .find(element => !element.hidden && element.getClientRects?.().length) || null;

      /* Opens a world tool from the map's dock, once the World workspace
         has put its button there. */
      async function openTool(id, ticket) {
        await go('studio');
        const button = await until(() => node(id), ticket);
        button?.click();
        return button;
      }

      /* The world map's View menu, open, for the controls kept in it. */
      async function viewMenu(ticket) {
        await go('studio');
        const trigger = await until(() => visible('#map-view-menu > summary'), ticket);
        if (trigger && !trigger.parentElement.open) trigger.click();
        return trigger;
      }

      /* A studio that runs in its own page (the City builder, Scene Studio):
         opened in its frame, the frame outlined and the control to start
         with outlined inside it (the first showing of `selector`, one or a
         list in order). */
      async function studioPage(path, frameId, selector, ticket) {
        const world = appState()?.activeWorldId;
        const opened = await context.openPage?.(`${path}${path.includes('?') ? '&' : '?'}world_id=${encodeURIComponent(world || '')}`);
        if (!opened || ticket !== showing) return;
        const frame = await until(() => visible(`#${frameId}`), ticket);
        point(frame);
        // The first of the controls (in the order given) that is showing.
        const inner = await until(() => {
          const page = frame?.contentDocument;
          for (const each of [].concat(selector)) {
            const found = page?.querySelector?.(each);
            if (found && found.getClientRects?.().length) return found;
          }
          return null;
        }, ticket);
        point(inner);
      }

      /* A Compendium section, opened from its contents. */
      async function compendium(view, ticket) {
        await go('dossier');
        const link = await until(() => doc.querySelector?.(`.codex-nav-link[data-view="${view}"]`), ticket);
        const group = link?.closest?.('details');
        if (group && !group.open) group.open = true;
        link?.click();
        return link;
      }

      const RUN = {
        async rings(ticket) {
          await go('archive');
          const opener = await until(() => visible('#home-start-shapes'), ticket);
          if (opener && node('home-shapes-menu')?.hidden) opener.click();
          point(await until(() => visible('[data-open-planet-ring]'), ticket) || opener);
        },
        async earth(ticket) {
          await go('explorer');
          point(await until(() => visible('#btn-create-earth'), ticket));
        },
        // On a world's town; a city already planned there shows its growth.
        growth: ticket => studioPage('/city-builder.html?start=world', 'settlement-frame',
          ['#city-growth-play', '#city-generate'], ticket),
        async family(ticket) {
          await compendium('gazetteer', ticket);
          // The page redraws when its index arrives: point after that.
          const ready = () => doc.querySelector?.('[data-gazetteer-action="random"]:not([disabled])');
          point(await until(() => visible('[data-family-chart]') || (ready() && visible('#gazetteer-search')), ticket)
            || visible('#gazetteer-search'));
        },
        async arms(ticket) {
          await go('dossier');
          const button = await until(() => node('btn-open-arms'), ticket);
          const group = button?.closest?.('details');
          if (group && !group.open) group.open = true;
          point(await until(() => visible('#btn-open-arms'), ticket));
        },
        async stars(ticket) {
          await openTool('btn-sky-observatory', ticket);
          // The editor sits in the Orrery fold, shown once the orrery loads.
          const orrery = await until(() => node('sky-orrery'), ticket);
          if (orrery && !orrery.open) orrery.open = true;
          point(await until(() => visible('#sky-edit-system'), ticket) || visible('#sky-title'));
        },
        async vault(ticket) {
          await go('dossier');
          const menu = await until(() => node('compendium-transfers'), ticket);
          if (menu && !menu.open) menu.open = true;
          const panel = await until(() => node('live-vault-panel'), ticket);
          if (panel && !panel.open) panel.open = true;
          point(await until(() => visible('#live-vault-panel > summary'), ticket));
        },
        scenes: ticket => studioPage('/scene-studio.html?start=blank', 'scenes-frame', '.scene-quick-start-choice, .scene-starters', ticket),
        async chronicle(ticket) {
          await go('chronicle');
          point(await until(() => visible('#chronicle-player-chronicle') || visible('#chronicle-heading'), ticket));
        },
        async zoom(ticket) {
          await viewMenu(ticket);
          point(await until(() => visible('.map-sharpen-control'), ticket));
        },
        async projections(ticket) {
          await viewMenu(ticket);
          point(await until(() => visible('#map-projection-select'), ticket));
        },
      };

      function showMe() {
        const feature = current();
        if (feature.needsWorld && !hasWorld()) {
          setOpen(false, { restore: false });
          onOwnWorlds();
          return null;
        }
        showing += 1;
        const ticket = showing;
        setOpen(false, { restore: false });
        // The Show me click still has to bubble past the map's outside-click
        // handler. Open the destination after that event has finished.
        return new Promise(resolve => later(resolve, 0))
          .then(() => ticket === showing && RUN[feature.id]?.(ticket)).catch(() => {});
      }

      /* --- opening and closing ---------------------------------------- */
      /* `restore` false leaves focus where Show me puts it. */
      function setOpen(next, { restore = true } = {}) {
        const modal = node('whats-new-modal');
        if (!modal) return;
        const wasOpen = open;
        open = Boolean(next);
        modal.classList.toggle('hidden', !open);
        modal.setAttribute('aria-hidden', String(!open));
        if (open) {
          if (!wasOpen) returnFocus = doc.activeElement || null;
          markSeen();
          render();
          node('whats-new-show')?.focus?.({ preventScroll: true });
          return;
        }
        if (!wasOpen) return;
        // Opened from the update card, which has gone, or from the manual,
        // which closed under it: the fallback has the keys instead of the
        // page. After the modal manager (modal-focus.js) has let the app out
        // of inert, or the focus would land on nothing.
        const opener = returnFocus;
        if (restore) later(() => {
          const back = opener && opener !== doc.body && doc.contains?.(opener)
            && opener.getClientRects?.().length ? opener : null;
          if (typeof back?.focus === 'function') back.focus();
          else focusFallback();
        }, 0);
        returnFocus = null;
        onClose();
      }

      /* Seen as soon as it is shown: closing it at the first card must not
         bring it back at the next launch. */
      function markSeen() {
        context.markSeen?.();
      }

      function init() {
        if (initialized) return controller;
        const modal = node('whats-new-modal');
        if (!modal) return controller;
        initialized = true;
        modal.addEventListener('click', event => {
          const target = event.target;
          const jump = target?.closest?.('[data-whats-new-go]');
          if (jump) { show(jump.getAttribute('data-whats-new-go')); return; }
          if (target?.closest?.('#whats-new-show')) { showMe(); return; }
          if (target?.closest?.('[data-close-whats-new]') || target?.closest?.('#whats-new-skip')) {
            setOpen(false);
            return;
          }
          if (target?.closest?.('#whats-new-back')) { show(index - 1); return; }
          if (target?.closest?.('#whats-new-next')) { show(index + 1); return; }
          if (target?.closest?.('#whats-new-own')) {
            setOpen(false, { restore: false });
            onOwnWorlds();
            return;
          }
          // The full release notes open in Settings, over the app.
          if (target?.closest?.('[data-open-app-settings-section]')) setOpen(false, { restore: false });
        });
        doc.addEventListener?.('keydown', event => {
          if (!open) return;
          if (event.key === 'Escape') { setOpen(false); return; }
          // The arrows walk the cards unless a field or the list has them.
          if (event.target?.closest?.('input, select, textarea')) return;
          if (event.key === 'ArrowRight' || event.key === 'ArrowDown') { event.preventDefault?.(); show(index + 1); }
          if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') { event.preventDefault?.(); show(index - 1); }
        });
        return controller;
      }

      const controller = Object.freeze({
        init,
        open: position => { init(); index = Math.max(0, Number(position) || 0); setOpen(true); },
        close: () => setOpen(false),
        show,
        showMe,
        isOpen: () => open,
        at: () => index,
        features: () => FEATURES,
      });
      return controller;
    }

    return { create, FEATURES };
  }));

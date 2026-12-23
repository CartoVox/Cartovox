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
       world built in CartoVox itself, assets/whats-new/1.3/, cut by
       tools/build_tour_art.py), whether Show me needs an open world, and the
       Show me itself. */
    const PICTURES = 'assets/whats-new/1.3/';
    const FEATURES = Object.freeze([
      {
        id: 'shape', title: 'Shape before you build',
        text: 'Choose a globe in Create, then Shape it: move, turn, resize, copy or delete its continents and islands, and paint coasts in or out. Every edit can be undone or compared with the original, and the land keeps its relief, shelves and plates.',
        needsWorld: false,
      },
      {
        id: 'rivers', title: 'Rivers that wander',
        text: 'Rivers now meander, leave oxbows and braid across flat valleys and floodplains. In Sculpt › River line, reshape any river as a curve, or set a River source and watch its water run downhill live, through lakes and on to the sea.',
        needsWorld: true,
      },
      {
        id: 'atlas', title: 'Shaded atlas',
        text: 'A new map look in the Swiss style: a warm north-west sun, cool indigo shadows, valleys carved down from the peaks and an inked shore. Choose it in Map look and the whole planet wears it, down to the closest zoom.',
        needsWorld: true,
      },
      {
        id: 'weather', title: 'Weather by the hour',
        text: 'Radar, cloud, pressure and wind play hour by hour on any day of the year, with cold and warm fronts, showers and five kinds of cloud. The Sea level layer raises and lowers the tide that this world’s own moons and sea floor make.',
        needsWorld: true,
      },
      {
        id: 'planet', title: 'Change the planet',
        text: 'In Climate, lean the axis, change the day, the star or the orbit, and see this world’s climates, biomes, heat and rain beside the world as it is. The preview saves nothing; Review and rebuild applies it with a restore point.',
        needsWorld: true,
      },
      {
        id: 'trade', title: 'Trade and empires',
        text: 'Trade & empire growth, in the Chronicle’s Run history, sends each realm out for the goods it lacks. Busy links harden into roads, sea lanes and railways, towns grow at ports, passes and markets, and realms change how they rule. Scrub the years on the map, then accept: one Undo takes it all back.',
        needsWorld: true,
      },
      {
        id: 'underworld', title: 'Edit the Underworld',
        text: 'On the Underworld map, draw caverns, underground seas, tunnels and rivers at each depth, and place, move or rename portals. Your edits reach the gazetteer, search, journeys and exports.',
        needsWorld: true,
      },
      {
        id: 'towns', title: 'Towns on their ground',
        text: 'Make a town in three steps: a site, a size and a look. Streets wind up hills and along valleys, harbours sit in sheltered water, and twenty sites run from coast to volcano. Another one lays a new town, and Undo brings back the last.',
        needsWorld: false,
      },
      {
        id: 'inside', title: 'Step inside',
        text: 'Every building in a town has a purpose that fits its street and ward: the smithy by the gate, the tannery downstream. Choose one to meet the people who live or work there, then step inside its furnished floors on five-foot squares.',
        needsWorld: true,
      },
      {
        id: 'iso', title: 'Isometric towns',
        text: 'See any town in true 2:1 isometric, with buildings as tall as their purpose and real cast shadows; turn it a quarter at a time and save a 4K picture. Export › Animation films the town with drifting clouds, rain or snow, and day into lamp-lit night.',
        needsWorld: true,
      },
      {
        id: 'vtt', title: 'Bring your battle maps',
        text: 'Scene Studio imports Universal VTT battle maps (.dd2vtt, .uvtt) from Dungeondraft, Dungeon Alchemist and others. The grid, walls, doors and lights arrive as pieces you can edit over the picture, and export again exactly where they were.',
        needsWorld: false,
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
            ? t('Open a world from the Library or choose one in Discover to continue.')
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
      async function studioPage(path, frameId, selector, ticket, { world = true } = {}) {
        // On the open world, unless the page starts from blank ground.
        const address = world
          ? `${path}${path.includes('?') ? '&' : '?'}world_id=${encodeURIComponent(appState()?.activeWorldId || '')}`
          : path;
        const opened = await context.openPage?.(address);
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

      /* A Sculpt tool, chosen in the open Sculpt panel. */
      async function sculptTool(tool, ticket) {
        await openTool('btn-open-sculptor', ticket);
        const button = await until(() => visible(`.editor-tool-btn[data-tool="${tool}"]`), ticket);
        if (button && button.getAttribute('aria-pressed') !== 'true') button.click();
        return button;
      }

      const RUN = {
        async shape(ticket) {
          await go('explorer');
          // Create may still be asking how to begin; the steps are past that.
          const step = await until(() => visible('#create-start-skip') || visible('#create-step-candidates'), ticket);
          if (step?.id === 'create-start-skip') step.click();
          // The Candidates step: Shape is there once a globe is chosen,
          // and the search that finds the globes is there before that.
          (await until(() => visible('#create-step-candidates'), ticket))?.click();
          point(await until(() => visible('#btn-candidate-shape') || visible('#btn-roll-batch'), ticket));
        },
        async rivers(ticket) {
          await sculptTool('river-line', ticket);
          point(await until(() => visible('#editor-river-line-mode'), ticket));
        },
        async atlas(ticket) {
          await viewMenu(ticket);
          point(await until(() => visible('#map-style-select'), ticket));
        },
        async weather(ticket) {
          await openTool('btn-weather-year', ticket);
          point(await until(() => visible('#weather-year-layer'), ticket));
        },
        async planet(ticket) {
          await openTool('btn-climate-lab', ticket);
          // A world the preview cannot read says why in the same section.
          point(await until(() => visible('#planet-whatif-tilt') || visible('#planet-whatif-unavailable'), ticket));
        },
        async trade(ticket) {
          await go('chronicle');
          (await until(() => visible('#chronicle-context-run'), ticket))?.click();
          const panel = await until(() => node('trade-panel'), ticket);
          if (panel && !panel.open) panel.open = true;
          point(await until(() => visible('#trade-run'), ticket));
        },
        async underworld(ticket) {
          await go('studio');
          // The Underworld map opens its editor beside it, once the
          // world's maps are listed. A world with no Underworld keeps its map.
          const shown = await until(() => appState()?.activeLayer === 'underworld'
            || context.selectMapView?.('underworld'), ticket);
          if (shown) point(await until(() => visible('#underworld-tool'), ticket));
        },
        // Town in 3 steps shows on blank ground; Make a town brings it back
        // once it has been put away.
        towns: ticket => studioPage('/city-builder.html', 'settlement-frame',
          ['#city-quick-sites', '#city-quick-return'], ticket, { world: false }),
        // A building is chosen with the Select tool, on a world's town.
        inside: ticket => studioPage('/city-builder.html?start=world', 'settlement-frame',
          '.city-tool[data-tool="select"]', ticket),
        // The Isometric view is kept in the map's More menu.
        iso: ticket => studioPage('/city-builder.html?start=world', 'settlement-frame', '#city-view-more', ticket),
        vtt: ticket => studioPage('/scene-studio.html', 'scenes-frame', 'label:has(#scene-vtt-import)', ticket,
          { world: false }),
      };

      function offerReturn() {
        if (!doc.createElement || !doc.body?.append) return;
        const bar = doc.createElement('div');
        bar.id = 'whats-new-return';
        for (const label of ['Back to What’s new', 'Dismiss']) {
          const button = doc.createElement('button');
          button.type = 'button';
          button.className = 'btn btn-secondary btn-sm';
          button.textContent = t(label);
          button.addEventListener('click', () => {
            bar.remove();
            if (label !== 'Dismiss') setOpen(true);
          });
          bar.append(button);
        }
        doc.body.append(bar);
      }
      function showMe() {
        const feature = current();
        offerReturn();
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
          node('whats-new-return')?.remove();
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

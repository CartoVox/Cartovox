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

    // Each illustration is a bundled CartoVox render or a diagram of the control.
    const ART = Object.freeze({
      create: () => `<div class="wn-create-rail" aria-hidden="true" data-wn-create-rail>
        ${['Planet', 'Land', 'Peoples', 'Tongues', 'Tectonics', 'Limits', 'Advanced']
          .map((label, index) => `<span><svg class="icon" aria-hidden="true"><use href="#i-brief-${label.toLowerCase()}"/></svg>
            <strong>${t(label)}</strong><small>${t(index ? 'default' : 'From your story')}</small></span>`).join('')}
      </div>`,
      privacy: () => `<svg viewBox="0 0 560 350" aria-hidden="true">
        <rect width="560" height="350" class="wn-board"/>
        <use href="#i-lock" x="180" y="75" width="200" height="200" class="wn-ink"/>
      </svg>`,
    });

    /* --- what this version brings -----------------------------------------
       Each card: its words (catalog messages), its picture, whether Show me
       needs an open world, and the Show me itself. */
    const FEATURES = Object.freeze([
      {
        id: 'create',
        title: 'Set up your world in Create',
        text: 'Open Planet, Land or another section to set up the world yourself, or write a few sentences. CartoVox reads the story on your computer and shows the settings it can fill from your words. Click any of those settings to review it.',
        needsWorld: false,
      },
      {
        id: 'history', title: 'Deep Time',
        text: 'Simulate up to a billion years before looking ahead. See the time estimate before you start.',
        image: 'start-deep-time.jpg', needsWorld: false,
      },
      {
        id: 'age', title: 'Age my world',
        text: 'Choose a saved globe and run its plates forward 100 to 400 million years. Keep an era to build a separate world.',
        image: 'assets/discover/supercontinent/globe.webp', needsWorld: false,
      },
      {
        id: 'follow', title: 'Follow a continent',
        text: 'Track land as it splits or joins another continent. Timeline markers take you straight to rifts, collisions and ice ages.',
        image: 'assets/discover/rift-valleys/map.webp', needsWorld: false,
      },
      {
        id: 'film', title: 'Export video / GIF',
        text: 'Open a saved history and export the whole timeline as an MP4 or GIF. Include event captions to show what happened along the way.',
        image: 'assets/discover/hotspot-chains/map.webp', needsWorld: false,
      },
      {
        id: 'moons', title: 'Sky setup',
        text: 'Add up to eight extra moons. See how their combined pull shapes tides and steadies the planet’s tilt, then check whether their orbits hold.',
        image: 'assets/discover/great-moon/globe.webp', needsWorld: true,
      },
      {
        id: 'detail', title: 'Map detail',
        text: 'Zoom in on the World map. CartoVox reuses drawing workers and terrain data so new detail appears sooner.',
        image: 'start-atlas.jpg', needsWorld: true,
      },
      {
        id: 'islands', title: 'Continents & regions',
        text: 'Continent maps leave sea around the mainland and keep islands at the edge whole. Rebuild an existing continent map to update its frame.',
        image: 'assets/discover/glasswater-isles/map.webp', needsWorld: true,
      },
      {
        id: 'zoom', title: 'Zoom to a spot',
        text: 'On the World map, Area preview frames a place. On a continent or region, Zoom to a spot moves the map closer to the point you click.',
        image: 'start-region.jpg', needsWorld: true,
      },
      {
        id: 'names', title: 'Map names',
        text: 'Choose the size, font and outline of names in Map appearance. Your world, continent and region exports keep the same lettering.',
        image: 'assets/discover/fjord-coast/plate.webp', needsWorld: true,
      },
      {
        id: 'chart', title: 'Sea chart poster',
        text: 'Open a print-ready butterfly sea chart from Make or Export. Soundings, harbours and sea lanes are already selected.',
        image: 'assets/discover/bellglass-strait/map.webp', needsWorld: true,
      },
      {
        id: 'privacy', title: 'Data & privacy',
        text: 'Anonymous usage reports are off by default. Preview the next report, turn reporting off or delete what you sent in Settings. Your worlds and writing stay on your computer.',
        needsWorld: false,
      },
    ].map(feature => Object.freeze({ ...feature, art: ART[feature.id] || (() => `<img src="${feature.image}" alt="" decoding="async">`) })));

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

      // A new Deep Time session has no timeline yet. Offer a saved history or
      // the simulation controls without starting a job on the author's behalf.
      async function historyControl(selector, ticket) {
        await go('history');
        point(await until(() => visible(selector) || visible('#history-saved')
          || visible('#history-duration'), ticket));
      }

      const RUN = {
        async create(ticket) {
          go('explorer');
          const control = await until(() => visible('#btn-brief-set'), ticket);
          control?.click();
          point(control);
        },
        history: ticket => historyControl('#history-duration', ticket),
        async age(ticket) {
          await go('history');
          const section = await until(() => visible('#history-age-world > summary'), ticket);
          if (section) {
            section.parentElement.open = true;
            point(section);
          }
        },
        follow: ticket => historyControl('#history-follow-continent', ticket),
        film: ticket => historyControl('#history-animation-export > summary', ticket),
        async moons(ticket) {
          await openTool('btn-sky-observatory', ticket);
          const setup = await until(() => visible('#sky-setup-section > summary'), ticket);
          if (setup) {
            setup.parentElement.open = true;
            point(visible('#sky-setup [data-sky-add="moons"]') || setup);
          }
        },
        async detail(ticket) {
          await go('studio');
          point(await until(() => visible('#btn-zoom-in'), ticket));
        },
        async islands(ticket) {
          await openTool('btn-continents', ticket);
          const title = await until(() => visible('#continents-title'), ticket);
          if (title) {
            title.tabIndex = -1;
            point(title);
          }
        },
        async zoom(ticket) {
          await go('studio');
          const trigger = await until(() => visible('#map-tools-menu > summary'), ticket);
          if (trigger) {
            if (!trigger.parentElement.open) trigger.click();
            point(await until(() => visible('#btn-region-lens'), ticket));
          }
        },
        async names(ticket) {
          await go('studio');
          const trigger = await until(() => visible('#map-view-menu > summary'), ticket);
          if (trigger) {
            if (!trigger.parentElement.open) trigger.click();
            node('map-name-style').open = true;
            point(await until(() => visible('#map-name-size'), ticket));
          }
        },
        async chart(ticket) {
          await openTool('btn-dl-sea-chart', ticket);
          point(await until(() => visible('#vector-map-format'), ticket));
        },
        async privacy(ticket) {
          await win.atlasAppSettingsSurface?.open?.('data');
          point(await until(() => visible('#settings-usage-report-on')
            || visible('[data-settings-section="data"][aria-current="page"]'), ticket));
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

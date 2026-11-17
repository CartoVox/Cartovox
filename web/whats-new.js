/* What's new in CartoVox 1.0.

   Shown once to someone who used a Delta build before, the first time 1.0
   opens (first-run-tour.js decides: a newcomer gets the welcome, a returning
   author gets this), and from Help, the command palette, the desktop Help
   menu and the title screen at any time after.

   A card, not a sheet (the welcome's rule, "onboarding never traps"): the
   list of what came in 1.0 down the left, one picture and three sentences
   for the one chosen, and a Show me that opens it on the world that is
   open. Show me never does the work: it opens the panel, the sheet or the
   tool and outlines the control to start with. A feature that needs a world
   says so and offers the Library instead. Its close is in its corner, Skip
   leaves at any card, and the last card's own path is the author's worlds.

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

    /* --- the pictures ----------------------------------------------------
       Real renders from CartoVox where one shows the feature (the city and
       the village are the city engine's own, tools/build_whats_new_art.py),
       with the gesture drawn over it in the theme's accent; the night sky
       is drawn, because a star chart is a drawing. Each overlay is an SVG in a
       560 x 350 frame laid exactly over its picture. */
    function stars(count, seed) {
      let state = seed;
      const random = () => {
        state = (state * 16807) % 2147483647;
        return state / 2147483647;
      };
      const out = [];
      for (let index = 0; index < count; index += 1) {
        const x = (random() * 560).toFixed(1);
        const y = (random() * 350).toFixed(1);
        const r = (0.4 + random() * random() * 1.8).toFixed(2);
        out.push(`<circle cx="${x}" cy="${y}" r="${r}" class="wn-star"/>`);
      }
      return out.join('');
    }

    const FIGURE = [[150, 92], [212, 70], [268, 118], [330, 104], [362, 170], [300, 214], [232, 196]];
    const ART = Object.freeze({
      constellations: () => `<svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" class="wn-sky" aria-hidden="true">
          <rect width="560" height="350" class="wn-night"/>
          <circle cx="280" cy="175" r="160" class="wn-chart"/>
          <circle cx="280" cy="175" r="104" class="wn-chart wn-faint"/>
          <path d="M120 175H440M280 15V335" class="wn-chart wn-faint"/>
          ${stars(150, 1789)}
          <polyline points="${FIGURE.map(point => point.join(',')).join(' ')}" class="wn-line"/>
          <path d="M268 118L232 196" class="wn-line"/>
          ${FIGURE.map(([x, y], index) => `<circle cx="${x}" cy="${y}" r="${index === 4 ? 4.6 : 3.2}" class="wn-bright"/>`).join('')}
          <circle cx="362" cy="170" r="11" class="wn-ring"/>
          <path d="M362 170l46 22" class="wn-ink wn-dash"/>
        </svg>`,
      atlas: () => `<img src="tour/draw.webp" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <rect x="70" y="62" width="168" height="34" class="wn-select"/>
          <circle cx="70" cy="62" r="4" class="wn-handle"/><circle cx="238" cy="96" r="4" class="wn-handle"/>
          <path d="M254 52a12 12 0 1 1 -6 -8" class="wn-ink"/>
          <circle cx="420" cy="214" r="78" class="wn-loupe"/>
          <path d="M475 269l38 38" class="wn-ink wn-thick"/>
        </svg>`,
      regions: () => `<img src="start-region.jpg" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <path d="M62 84C120 40 214 48 262 92S318 196 270 244 132 300 84 252 18 136 62 84Z" class="wn-region"/>
          <path d="M300 120C350 96 430 104 476 140S500 236 446 262 330 250 306 210 268 136 300 120Z" class="wn-region wn-second"/>
          <circle cx="62" cy="84" r="5" class="wn-handle"/>
          <path d="M84 252l-22 34" class="wn-ink wn-dash"/>
        </svg>`,
      biomes: () => `<img src="start-artwork.jpg" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <rect x="356" y="24" width="180" height="128" rx="2" class="wn-card"/>
          <rect x="372" y="42" width="22" height="22" class="wn-swatch wn-s1"/>
          <rect x="372" y="74" width="22" height="22" class="wn-swatch wn-s2"/>
          <rect x="372" y="106" width="22" height="22" class="wn-swatch wn-s3"/>
          <path d="M404 53h112M404 85h96M404 117h104" class="wn-rule"/>
          <rect x="356" y="166" width="180" height="34" rx="2" class="wn-card"/>
          <path d="M372 183h18m8 0h18m8 0h18m8 0h18m8 0h18" class="wn-code"/>
        </svg>`,
      city: () => `<img src="whats-new/city.webp" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <path d="M0 0H560V90C420 60 140 60 0 90Z" class="wn-horizon"/>
          <circle cx="492" cy="42" r="16" class="wn-sun"/>
        </svg>`,
      disc: () => `<img src="start-disc.jpg" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <circle cx="280" cy="175" r="62" class="wn-ring wn-warm"/>
          <circle cx="280" cy="175" r="128" class="wn-ring wn-cold"/>
          <path d="M280 0V350" class="wn-terminator"/>
          <path d="M280 0H560V350H280Z" class="wn-night-side"/>
        </svg>`,
      flat: () => `<img src="title/starter-world.webp" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <rect x="6" y="6" width="548" height="338" class="wn-edge"/>
          <circle cx="412" cy="92" r="16" class="wn-sun"/>
          <path d="M412 60v-12M412 136v-12M380 92h-12M456 92h-12" class="wn-ink"/>
          <path d="M28 318h120M28 312v12M88 314v8M148 312v12" class="wn-scale"/>
        </svg>`,
      streets: () => `<img src="whats-new/town.webp" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <circle cx="300" cy="182" r="128" class="wn-loupe"/>
        </svg>`,
      usage: () => `<svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <rect width="560" height="350" class="wn-well"/>
          <rect x="110" y="104" width="340" height="142" rx="2" class="wn-card"/>
          <rect x="138" y="140" width="26" height="26" rx="2" class="wn-box"/>
          <path d="M184 153h220M184 186h180M184 212h140" class="wn-rule"/>
          <path d="M386 54c34 12 60 12 60 12v34c0 30-26 48-60 60-34-12-60-30-60-60V66s26 0 60-12Z" class="wn-shield"/>
        </svg>`,
    });

    /* --- what 1.0 brings --------------------------------------------------
       Each card: its words (catalog messages), its picture, whether Show me
       needs an open world, and the Show me itself. */
    const FEATURES = Object.freeze([
      {
        id: 'constellations',
        title: 'Shape the night sky',
        text: 'Sky & planet’s Night sky layer has Edit constellations: drag stars, add your own, draw lines into figures and name them. Each constellation can carry a story and the name every people gives it.',
        needsWorld: true,
      },
      {
        id: 'atlas',
        title: 'Edit the atlas, then zoom in',
        text: 'On an Atlas plate, Edit labels moves, turns, resizes or hides any name, and Edit plate moves stamps, the frame, the title and the layers. Zoom in and the plate is drawn again in finer detail.',
        needsWorld: true,
      },
      {
        id: 'regions',
        title: 'Regions of your own',
        text: 'Tools › Regions draws a region with a lasso, a polygon or a brush: a West Coast, an old kingdom’s bounds. It is named on the map, found by Find places and has its own page.',
        needsWorld: true,
      },
      {
        id: 'biomes',
        title: 'Your own biomes and rules',
        text: 'Add up to twelve biomes with their own colour, symbol and climate, move the lines between the biomes, and share a whole set of rules as a short code.',
        needsWorld: false,
      },
      {
        id: 'city',
        title: 'City builder, round two',
        text: 'The tilted city has skies, light and seasons of its own, and buildings stand at heights that suit them. A city you build is drawn on the World, continent and region maps as you left it.',
        needsWorld: false,
      },
      {
        id: 'disc',
        title: 'Disc worlds, round two',
        text: 'Put the warm and cold rings where you want them, watch day and night cross the disc, and read climate charts, profiles and viewsheds on the disc’s own map.',
        needsWorld: false,
      },
      {
        id: 'flat',
        title: 'Flat worlds (experimental)',
        text: 'A world that is a flat map with no planet behind it, with its own sun, winds, rain, rivers and biomes. It is kept in your Library and opens on the World map with a scale in kilometres.',
        needsWorld: false,
      },
      {
        id: 'streets',
        title: 'Every town has streets',
        text: 'Zoom in on any town or village on the World map and its plan fades in at its true size: blocks, houses, square, temple and, where it has them, walls and gates.',
        needsWorld: true,
      },
      {
        id: 'usage',
        title: 'Usage reports are your choice',
        text: 'CartoVox sends nothing until you tick Send anonymous usage and crash reports in Settings › Data & privacy, which lists exactly what a report holds.',
        needsWorld: false,
      },
    ].map(feature => Object.freeze({ ...feature, art: ART[feature.id] })));

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const appState = context.state || (() => null);
      const go = context.switchTab || (() => {});
      const openAdvanced = context.openAdvancedSettings || (() => {});
      const openPage = context.openPage || (() => {});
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

      /* Show me, or what it needs first. Usage's goes through Settings'
         own section links, so its button carries the section. */
      function renderShowMe() {
        const feature = current();
        const button = node('whats-new-show');
        const note = node('whats-new-note');
        const blocked = feature.needsWorld && !hasWorld();
        if (button) {
          button.textContent = blocked ? t('Open a world first') : t('Show me');
          if (feature.id === 'usage') button.setAttribute('data-open-app-settings-section', 'data');
          else button.removeAttribute?.('data-open-app-settings-section');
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

      const RUN = {
        async constellations(ticket) {
          go('studio');
          // Sky & planet answers this event once the World workspace is up
          // (weather-year.js); asked again until it has opened.
          const opened = await until(() => {
            if (node('sky-observatory')?.open) return true;
            doc.dispatchEvent?.(new win.CustomEvent('cartovox:open-sky', { detail: { layer: 'stars' } }));
            return node('sky-observatory')?.open;
          }, ticket);
          if (opened) point(await until(() => visible('#sky-edit-constellations'), ticket));
        },
        async atlas(ticket) {
          go('atlas');
          const toggle = await until(() => visible('.atlas-label-toggle, .atlas-plate-toggle'), ticket);
          point(toggle);
          const other = visible('.atlas-plate-toggle');
          if (other && other !== toggle) {
            other.classList.add('route-highlight');
            later(() => other.classList.remove('route-highlight'), 2200);
          }
        },
        async regions(ticket) {
          go('studio');
          const button = await until(() => node('btn-regions'), ticket);
          button?.click();
        },
        async biomes(ticket) {
          // On a built world the Climate Lab holds its rules and biomes and
          // rebuilds under them; before one, Create's Advanced does.
          if (hasWorld()) {
            go('studio');
            const lab = await until(() => node('btn-climate-lab'), ticket);
            lab?.click();
            return;
          }
          await openAdvanced({ group: 'RULES OF THE WORLD' });
          point(await until(() => visible('#custom-biomes-editor .btn, #custom-biomes-editor'), ticket));
        },
        async city() {
          const world = appState()?.activeWorldId;
          openPage(world
            ? `/city-builder.html?${new URLSearchParams({ world_id: world })}`
            : '/city-builder.html');
        },
        async disc(ticket) {
          go('explorer');
          const shell = await until(() => win.AtlasCreateWorkspaceController, ticket);
          shell?.chooseSegment?.('disc');
        },
        async flat(ticket) {
          go('explorer');
          await until(() => {
            if (node('flat-world-dialog')?.open) return true;
            node('btn-flat-world')?.click();
            return node('flat-world-dialog')?.open;
          }, ticket);
        },
        async streets(ticket) {
          go('studio');
          const finder = await until(() => node('btn-place-finder'), ticket);
          finder?.click();
        },
        // Settings' own section link carries it (renderShowMe).
        async usage() {},
      };

      function showMe() {
        const feature = current();
        if (feature.needsWorld && !hasWorld()) {
          setOpen(false);
          onOwnWorlds();
          return null;
        }
        showing += 1;
        const ticket = showing;
        setOpen(false);
        return Promise.resolve(RUN[feature.id]?.(ticket)).catch(() => {});
      }

      /* --- opening and closing ---------------------------------------- */
      function setOpen(next) {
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
        if (typeof returnFocus?.focus === 'function' && doc.contains?.(returnFocus)) returnFocus.focus();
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
            setOpen(false);
            onOwnWorlds();
            return;
          }
          // The full release notes open in Settings, over the app.
          if (target?.closest?.('[data-open-app-settings-section]')) setOpen(false);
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

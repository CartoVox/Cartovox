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

    /* --- the pictures ----------------------------------------------------
       Real pictures from CartoVox wherever one shows the feature: Discover's
       own world cards, and renders made with the app on a Sketch world in a
       sandbox (the Underworld map, a city's Underground and its Explore in
       3D, a broadsheet and a charter from the Props Studio) in whats-new/.
       The gesture is drawn over each in the theme's accent; a voice and a
       board of string are drawn, because they are drawings. Each overlay is
       an SVG in a 560 x 350 frame laid exactly over its picture. */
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

    /* Discover's cards, fanned: [world, x, y, turn]. */
    const DISCOVER_CARDS = [['tidally-locked', 70, 76, -9], ['waterworld', 340, 76, 9], ['supercontinent', 205, 50, 0]];
    /* The voice: bar heights of one spoken name. */
    const VOICE = [8, 18, 34, 52, 40, 22, 30, 58, 70, 46, 24, 12, 26, 44, 36, 18, 10, 6];

    const ART = Object.freeze({
      create: () => `<div class="wn-create-rail" aria-hidden="true" data-wn-create-rail>
        ${['Planet', 'Land', 'Peoples', 'Tongues', 'Tectonics', 'Limits', 'Advanced']
          .map((label, index) => `<span><svg class="icon" aria-hidden="true"><use href="#i-brief-${label.toLowerCase()}"/></svg>
            <strong>${t(label)}</strong><small>${t(index ? 'default' : 'From your story')}</small></span>`).join('')}
      </div>`,
      discover: () => `<svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" class="wn-sky" aria-hidden="true">
          <rect width="560" height="350" class="wn-night"/>
          ${stars(110, 2311)}
          ${DISCOVER_CARDS.map(([world, x, y, turn]) => `<g transform="rotate(${turn} ${x + 75} ${y + 200})">
            <rect x="${x - 4}" y="${y - 4}" width="158" height="211" class="wn-card"/>
            <image href="assets/discover/${world}/card.webp" x="${x}" y="${y}" width="150" height="203"
                   preserveAspectRatio="xMidYMid slice"/>
          </g>`).join('')}
          <circle cx="508" cy="300" r="14" class="wn-ring"/>
          <path d="M498 300h20M508 290v20" class="wn-ink"/>
        </svg>`,
      underworld: () => `<img src="whats-new/underworld.webp" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <path d="M0 24C120 14 300 30 560 18" class="wn-ink wn-dash"/>
          <path d="M156 24V112" class="wn-ink wn-dash"/>
          <circle cx="156" cy="132" r="20" class="wn-ring"/>
          <path d="M438 22V150" class="wn-ink wn-dash"/>
          <circle cx="438" cy="168" r="18" class="wn-ring wn-cold"/>
        </svg>`,
      cataclysm: () => `<img src="tour/why.webp" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <circle cx="232" cy="150" r="7" class="wn-bright"/>
          <circle cx="232" cy="150" r="30" class="wn-ring"/>
          <circle cx="232" cy="150" r="64" class="wn-ring wn-warm"/>
          <circle cx="232" cy="150" r="104" class="wn-ring wn-cold"/>
          <path d="M240 140C300 104 372 100 452 70" class="wn-plume"/>
          <rect x="40" y="306" width="480" height="4" rx="2" class="wn-track"/>
          <rect x="40" y="306" width="188" height="4" rx="2" class="wn-s1"/>
          <circle cx="228" cy="308" r="8" class="wn-handle"/>
        </svg>`,
      explore3d: () => `<img src="whats-new/explore-3d.webp" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <path d="M60 300C120 230 170 120 280 110S470 150 520 70" class="wn-ink wn-dash"/>
          <circle cx="60" cy="300" r="6" class="wn-handle"/>
          <circle cx="280" cy="110" r="6" class="wn-handle"/>
          <circle cx="520" cy="70" r="6" class="wn-handle"/>
          <circle cx="500" cy="34" r="12" class="wn-sun"/>
        </svg>`,
      city: () => `<img src="whats-new/underground.webp" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <rect x="384" y="22" width="156" height="112" rx="2" class="wn-card"/>
          <circle cx="402" cy="44" r="6" class="wn-handle"/>
          <path d="M416 44h104" class="wn-rule"/>
          <circle cx="402" cy="70" r="6" class="wn-handle"/>
          <path d="M416 70h86" class="wn-rule"/>
          <circle cx="402" cy="96" r="6" class="wn-handle"/>
          <path d="M416 96h96" class="wn-rule"/>
          <rect x="396" y="112" width="60" height="10" rx="2" class="wn-s1"/>
          <circle cx="350" cy="208" r="40" class="wn-loupe"/>
        </svg>`,
      war: () => `<img src="assets/discover/inland-sea/plate.webp" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <path d="M300 40C290 100 320 150 300 210S318 290 304 330" class="wn-front"/>
          <path d="M200 120C236 132 262 140 286 150" class="wn-ink wn-thick"/>
          <path d="M276 138l12 12-16 4" class="wn-ink"/>
          <path d="M210 250C240 240 262 236 288 232" class="wn-ink wn-dash"/>
          <path d="M420 96C384 112 352 128 318 150" class="wn-ink wn-cold-ink wn-thick"/>
          <path d="M330 136l-14 14 18 2" class="wn-ink wn-cold-ink"/>
          <circle cx="396" cy="236" r="18" class="wn-ring wn-warm"/>
          <rect x="40" y="306" width="480" height="4" rx="2" class="wn-track"/>
          <rect x="40" y="306" width="300" height="4" rx="2" class="wn-s1"/>
        </svg>`,
      tongues: () => `<svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" class="wn-sky" aria-hidden="true">
          <rect width="560" height="350" class="wn-night"/>
          ${stars(60, 977)}
          <path d="M70 160h18l24-20v70l-24-20H70Z" class="wn-bright"/>
          <path d="M126 152a28 28 0 0 1 0 46M140 138a48 48 0 0 1 0 74" class="wn-ink"/>
          ${VOICE.map((height, index) => `<rect x="${186 + index * 18}" y="${175 - height / 2}" width="8" height="${height}" rx="4" class="${index > 6 && index < 11 ? 'wn-s1' : 'wn-bar'}"/>`).join('')}
          <path d="M190 262h22l-8 14M224 262v14m0-7h14M252 262l12 14l12-14M290 262h18v14h-18M320 262l10 14M344 262h22M355 262v14M380 262l12 7-12 7M408 262h18l-18 14h18M440 262v14m10-14v14m-10-7h10" class="wn-glyph"/>
          <path d="M186 296h290" class="wn-rule"/>
        </svg>`,
      props: () => `<img src="whats-new/props.webp" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <circle cx="489" cy="321" r="26" class="wn-ring"/>
          <path d="M440 258l-20 -30" class="wn-ink wn-dash"/>
        </svg>`,
      canvas: () => `<svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <rect width="560" height="350" class="wn-board"/>
          <path d="M140 92C200 60 262 70 300 112M150 116C190 210 250 250 324 238M348 114C390 140 420 170 432 214" class="wn-string"/>
          <rect x="60" y="54" width="120" height="78" rx="2" class="wn-card"/>
          <image href="start-atlas.jpg" x="66" y="60" width="108" height="66" preserveAspectRatio="xMidYMid slice"/>
          <rect x="270" y="80" width="112" height="70" rx="2" class="wn-note"/>
          <path d="M284 100h80M284 116h64M284 132h72" class="wn-rule"/>
          <rect x="290" y="206" width="124" height="66" rx="2" class="wn-card"/>
          <circle cx="314" cy="239" r="14" class="wn-s2"/>
          <path d="M338 230h60M338 248h44" class="wn-rule"/>
          <rect x="400" y="190" width="104" height="104" rx="2" class="wn-frame"/>
          <rect x="414" y="214" width="76" height="40" rx="2" class="wn-note wn-faded"/>
          <circle cx="140" cy="92" r="4" class="wn-pin"/><circle cx="300" cy="112" r="4" class="wn-pin"/>
          <circle cx="150" cy="116" r="4" class="wn-pin"/><circle cx="324" cy="238" r="4" class="wn-pin"/>
          <circle cx="348" cy="114" r="4" class="wn-pin"/><circle cx="432" cy="214" r="4" class="wn-pin"/>
        </svg>`,
      search: () => `<img src="start-atlas.jpg" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <rect x="120" y="36" width="320" height="172" rx="4" class="wn-card"/>
          <circle cx="146" cy="62" r="8" class="wn-ring"/>
          <path d="M152 68l8 8" class="wn-ink"/>
          <path d="M172 64h120" class="wn-code"/>
          <path d="M136 88H424" class="wn-rule"/>
          <rect x="132" y="100" width="296" height="26" rx="2" class="wn-select"/>
          <path d="M148 113h132M148 147h104M148 177h146" class="wn-rule"/>
          <rect x="356" y="104" width="62" height="18" rx="2" class="wn-s1"/>
          <circle cx="384" cy="262" r="16" class="wn-ring"/>
          <path d="M384 208V246" class="wn-ink wn-dash"/>
        </svg>`,
      focus: () => `<img src="tour/example.webp" alt="" decoding="async">
        <svg viewBox="0 0 560 350" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <rect x="300" y="30" width="220" height="290" rx="4" class="wn-card"/>
          ${[0, 1, 2].map(row => `<rect x="316" y="${50 + row * 40}" width="188" height="30" rx="2" class="wn-select"/>
          <circle cx="334" cy="${65 + row * 40}" r="7" class="wn-s1"/>
          <path d="M350 ${65 + row * 40}h${110 - row * 16}" class="wn-code"/>`).join('')}
          <path d="M316 184H504" class="wn-rule"/>
          ${[0, 1, 2].map(row => `<circle cx="334" cy="${212 + row * 34}" r="6" class="wn-s3"/>
          <path d="M350 ${212 + row * 34}h${96 - row * 12}" class="wn-rule"/>`).join('')}
          <circle cx="80" cy="74" r="22" class="wn-ring"/>
          <path d="M80 52v-10M80 106v-10M58 74h-10M112 74h-10" class="wn-ink"/>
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
        id: 'discover',
        title: 'Discover worlds to build',
        text: 'Discover, in the side rail and on the title screen, shows 47 hand-picked worlds that play to what CartoVox does best, from a supercontinent to a planet locked to its star. Each has its pictures, its world card and how long it takes to build. Build this world makes the very same world on your computer and keeps it in your Library.',
        needsWorld: false,
      },
      {
        id: 'underworld',
        title: 'The Underworld beneath every world',
        text: 'Every world now has an Underworld read from its own rock, water and heat: caverns, tunnels, underground rivers and seas at three depths. The Underworld map, under Terrain, draws it in its own dark style with a key and names. Turn on Underworld portals in Landmarks and routes to see the cenotes, caves and shafts that lead down.',
        needsWorld: true,
      },
      {
        id: 'cataclysm',
        title: 'Cataclysm Lab',
        text: 'In the World map’s Tools, click a place and play a supervolcano, an asteroid, a great earthquake or a rising sea over your world. The tsunami crosses your own seas, the ash drifts on your own winds and the panel lists the towns struck. Nothing changes until you keep it in the Chronicle, and the event exports as an animation.',
        needsWorld: true,
      },
      {
        id: 'explore3d',
        title: 'Explore in 3D',
        text: 'On a continent or region map, Tools › Viewing › Explore in 3D turns the map into ground to fly over; a built city stands in 3D from the city builder’s More menu. Fly with the keys and the mouse, set the time of day and the season, and click a pin for its card. Keep views as you go and export the flight as a video.',
        needsWorld: true,
      },
      {
        id: 'city',
        title: 'City builder: underground, gazetteer and plots',
        text: 'Underground, beside the zoom buttons, shows the sewers, cisterns, catacombs and smugglers’ tunnels beneath a city’s streets. The Gazetteer numbers every building along its street and names the inns, the shops and their keepers. You can split, join or reshape a plot by hand, stamp a landmark of your own and pull a building down.',
        needsWorld: false,
      },
      {
        id: 'war',
        title: 'War animator',
        text: 'A campaign’s War animator tells a war on the map: armies march along the roads and fleets sail the sea lanes, day by day. Frontlines move, sieges count their days and battles flash where they were fought. Play it on the panel, then export it as a video or a GIF.',
        needsWorld: true,
      },
      {
        id: 'tongues',
        title: 'Tongue studio, and names spoken aloud',
        text: 'The Compendium’s Tongue studio holds each tongue’s script, its grammar and its family, with every sound change from mother to daughter. A small speaker beside a town’s, river’s, realm’s or character’s name says it in its own tongue. The voice is made on your computer, and each tongue has a voice of its own.',
        needsWorld: true,
      },
      {
        id: 'props',
        title: 'Props Studio',
        text: 'Print in-world props from your world on A4 or Letter: a town’s broadsheet with its news, weather and prices, a sealed royal charter, a wanted poster or a naturalist’s field plate. It also prints a GM screen and cut-and-fold paper standees. Find it in Export › In-world props, in Play’s player exports and under More on a town’s or a character’s page.',
        needsWorld: true,
      },
      {
        id: 'canvas',
        title: 'Story canvas',
        text: 'An endless board for a mystery campaign or a novel’s plot, opened from Play, from Write or from the command palette. Pin notes, cards for your characters, places and lore, crops of your own maps and pictures, and tie them with red string. Hide any card from the players, and export the board as a picture, a PDF or an Obsidian canvas.',
        needsWorld: true,
      },
      {
        id: 'search',
        title: 'Search everything',
        text: 'The command palette, Ctrl or ⌘ K, searches everything in the open world as you type: places, the Underworld, your cities’ streets and shops, characters, lore, Chronicle events and every line of your manuscript. A misspelt name is still found, and a preview shows the words around the match. Enter goes there: a chapter opens at the passage and a place flies the map to it.',
        needsWorld: false,
      },
      {
        id: 'focus',
        title: 'Workspace focus',
        text: 'In App settings, under Workspace & layout, choose Novelist, Game master, Cartographer or Worldbuilder to put that work first. Its tools lead the World map’s Tools menu, its exports lead Export and its sections lead each workspace, with the rest one click away. Nothing is hidden or turned off, and Everything, the default, keeps CartoVox as it was.',
        needsWorld: false,
      },
    ].map(feature => Object.freeze({ ...feature, art: ART[feature.id] })));

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const appState = context.state || (() => null);
      const go = context.switchTab || (() => {});
      const selectMapView = context.selectMapView || (() => {});
      const edition = String(context.edition || '');
      const focusFallback = context.focusFallback || (() => {});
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
        go('studio');
        const button = await until(() => node(id), ticket);
        button?.click();
        return button;
      }

      const RUN = {
        async create(ticket) {
          go('explorer');
          const control = await until(() => visible('#btn-brief-set'), ticket);
          control?.click();
          point(control);
        },
        async discover(ticket) {
          go('discover');
          point(await until(() => visible('#discover-grid .discover-card'), ticket));
        },
        async underworld(ticket) {
          go('studio');
          // The map library answers once the world's catalogue is read.
          await until(() => appState()?.mapCatalog?.some?.(row => row.id === 'underworld'), ticket);
          selectMapView('underworld');
          // Landmarks holds the Underworld portals switch.
          await openTool('btn-lore-overlay', ticket);
          const portals = await until(() => visible('#lore-overlay-panel [data-lore-category="underworld_portals"]'), ticket);
          point(portals?.closest?.('label') || portals);
          portals?.focus?.({ preventScroll: true });
        },
        async cataclysm(ticket) {
          await openTool('btn-cataclysm-lab', ticket);
          point(await until(() => visible('#btn-cataclysm-pick'), ticket));
        },
        async explore3d(ticket) {
          // On a continent or region map, its own button; on the World map,
          // the Continents panel where one is built or opened.
          if (doc.body?.classList?.contains('continent-map-open')) {
            go('studio');
            point(await until(() => node('continent-explore-3d'), ticket));
            return;
          }
          await openTool('btn-continents', ticket);
          // Each continent's Build or Open, listed once the drawer has read them.
          point(await until(() => visible('#continents-body button'), ticket));
        },
        async city() {
          const world = appState()?.activeWorldId;
          openPage(world
            ? `/city-builder.html?${new URLSearchParams({ world_id: world, start: 'world' })}`
            : '/city-builder.html');
        },
        async war(ticket) {
          go('campaign');
          // The War animator belongs to a campaign: without one, New campaign.
          const found = await until(() => visible('#campaign-war-open')
            || visible('#campaign-empty-action') || visible('#campaign-new'), ticket);
          if (found?.id === 'campaign-war-open') found.click();
          else point(found);
        },
        async tongues(ticket) {
          go('dossier');
          const studio = await until(() => node('btn-open-tongue-studio'), ticket);
          studio?.click();
          point(await until(() => visible('.tongue-voice-btn') || visible('#tongue-studio-tab-script'), ticket));
        },
        async props(ticket) {
          // Export › In-world props; the Export menu's script listens once
          // the World workspace has loaded.
          go('studio');
          const props = await until(() => win.AtlasPropsStudio && node('btn-dl-props'), ticket);
          props?.click();
        },
        async canvas(ticket) {
          go('manuscript');
          const opener = await until(() => node('manuscript-story-canvas'), ticket);
          opener?.click();
        },
        async focus(ticket) {
          // App settings at Workspace & layout, the choice outlined.
          await win.atlasAppSettingsSurface?.open?.('workspace');
          const choice = await until(() => visible('#app-settings input[name="workspace-focus"]:checked')
            || visible('#app-settings input[name="workspace-focus"]'), ticket);
          point(choice?.closest?.('fieldset') || choice);
          choice?.focus?.({ preventScroll: true });
        },
        async search(ticket) {
          const opener = await until(() => node('rail-search'), ticket);
          opener?.click();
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
        return Promise.resolve(RUN[feature.id]?.(ticket)).catch(() => {});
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

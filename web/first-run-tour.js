/* CartoVox first-run tour.

   What this replaced: a modal field guide of 1,587 words in twenty paragraphs
   with no pictures, opened automatically on the first launch of each version.
   It was the worst possible first impression of a product whose entire value is
   visual, and the one thing a newcomer needed -- a finished world to look at --
   was not in it.

   The guide itself is still good and still here, reached from Help, from the
   footer and from the first-world card. It stopped being the greeting; it did
   not stop being the manual.

   Six panels, each one drawing and two sentences, following the order the work
   actually happens in. The last panel hands over the example world rather than
   describing it; its button carries `data-example-world-action`, so
   `example-world.js` owns the label, the cost and the click, and this module
   never learns what state that world is in.

   The six drawings that replaced it were inline SVG, on the reasoning that a
   drawing follows the theme, downloads free and cannot go stale against a
   redesigned screenshot. A tester read the result as machine generated, and
   they were right about the worst of it: the panel promising an atlas that
   "looks like a published fantasy map" was illustrating that promise with a
   zigzag inside a rectangle, on a first run whose whole job is to show what
   the product makes.

   Four panels now carry real renders instead. The staleness argument only
   ever applied to pictures of the interface — a redesigned dashboard does not
   age a world plate — so these are maps, and there is still not one
   screenshot of the app in here. 208 KB for the four.

   Two panels keep their drawings on purpose. The brief panel is about writing
   a sentence, and the tier panel claims that Sketch, Quick and Full differ in
   grid resolution: two real reliefs of the same ground, shrunk to 380px, look
   identical, so a photograph there would quietly contradict the sentence
   beside it. The drawn grids say it honestly. */
(function attachCartoVoxFirstRunTour(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxFirstRunTour = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function firstRunTourModule() {
    'use strict';

    const SEEN_KEY = 'cartovox.tourSeenVersion.v1';

    /* Every panel draws inside the same 240x120 box so the modal does not
       resize as the reader moves through it. */
    const FRAME = 'viewBox="0 0 240 120" xmlns="http://www.w3.org/2000/svg"';

    /* A real render, at twice the width the panel shows, in the same 2:1 box
       as the drawings. Built by tools/build_tour_art.py from the plates in
       docs/screenshots, so the art is regenerated rather than retouched. */
    function plate(name, alt) {
      return `<img class="tour-art tour-plate" src="tour/${name}.webp"
                   width="760" height="380" decoding="async" alt="${alt}">`;
    }

    const PANELS = Object.freeze([
      {
        id: 'simulated',
        title: 'A world, not a picture of one',
        text: 'CartoVox moves tectonic plates, runs the winds over them, '
          + 'lets the rain fall and the rivers find the sea. Everything you '
          + 'see downstream — coastlines, deserts, forests, where people '
          + 'settled — is a consequence of that, not a texture painted on.',
        art: plate('simulated',
          'A simulated world: relief, rivers and lakes across three continents'),
      },
      {
        id: 'brief',
        title: 'Say what the world is for',
        text: 'Write a sentence or two about the story you want to tell, and '
          + 'name the peoples who live there. CartoVox reads it and steers the '
          + 'simulation toward worlds that could carry it.',
        art: `<svg ${FRAME} class="tour-art" role="img"
                   aria-label="A written brief beside a quill">
          <rect x="40" y="18" width="116" height="84" rx="5" class="art-page"/>
          <path d="M54 38 H142 M54 50 H142 M54 62 H126 M54 74 H134 M54 86 H108"
                class="art-rule"/>
          <path d="M176 26 Q206 42 188 80 Q182 94 170 98" class="art-quill"/>
          <path d="M170 98 L164 106" class="art-line"/>
        </svg>`,
      },
      {
        id: 'seeds',
        title: 'Look before you commit',
        text: 'Preview a seed in seconds, or search several at once and keep a '
          + 'shortlist. Only the one you actually like has to be simulated in '
          + 'full.',
        art: plate('seeds',
          'Two candidate worlds shown side by side as globes'),
      },
      {
        id: 'build',
        title: 'Build it at the size you need',
        text: 'A Sketch is a whole world in about half a minute; Quick is a '
          + 'minute and a half; Full is the production grid every published '
          + 'map is drawn from. A coarser world can be rebuilt finer later.',
        art: `<svg ${FRAME} class="tour-art" role="img"
                   aria-label="Three grids of increasing detail">
          <rect x="16" y="34" width="56" height="52" rx="3" class="art-page"/>
          <path d="M44 34 V86 M16 60 H72" class="art-rule"/>
          <rect x="92" y="34" width="56" height="52" rx="3" class="art-page"/>
          <path d="M106 34 V86 M120 34 V86 M134 34 V86 M92 47 H148 M92 60 H148 M92 73 H148"
                class="art-rule"/>
          <rect x="168" y="34" width="56" height="52" rx="3" class="art-page art-chosen"/>
          <path d="M175 34 V86 M182 34 V86 M189 34 V86 M196 34 V86 M203 34 V86 M210 34 V86 M217 34 V86
                   M168 41 H224 M168 48 H224 M168 55 H224 M168 62 H224 M168 69 H224 M168 76 H224"
                class="art-line"/>
        </svg>`,
      },
      {
        id: 'draw',
        title: 'Then draw it properly',
        text: 'The illustrated atlas turns the simulation into plates that look '
          + 'like a published fantasy map — relief, labels, borders, a compass '
          + 'and a scale. You choose the style and what gets named.',
        art: plate('draw',
          'An illustrated atlas plate drawn in ink on parchment, its coasts named'),
      },
      {
        id: 'example',
        title: 'Here is one already finished',
        text: 'Eldrebrenn is a complete world — its maps, its illustrated '
          + 'plates, its dossier, its codex and its gazetteer. It goes into '
          + 'your library like any other project, so you can open it, change '
          + 'it, or throw it away.',
        art: plate('example',
          'A finished atlas plate with named seas, a compass rose and a legend'),
        final: true,
      },
    ]);

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || context;
      const storage = context.storage;
      const onClose = context.onClose || (() => {});

      let index = 0;
      let open = false;
      let returnFocus = null;
      /* The version this tour is being shown for. Held here rather than
         captured by `init`, because the handlers are bound before the version
         is known: marking it seen under the wrong name would mean the tour
         reappeared on every launch. */
      let version = '';

      function node(id) { return doc.getElementById?.(id) || null; }

      function panel() { return PANELS[index] || PANELS[0]; }

      function render() {
        const current = panel();
        const title = node('tour-title');
        const text = node('tour-text');
        const figure = node('tour-figure');
        if (title) title.textContent = current.title;
        if (text) text.textContent = current.text;
        if (figure) figure.innerHTML = current.art;

        const back = node('tour-back');
        const next = node('tour-next');
        const example = node('tour-example');
        if (back) back.disabled = index === 0;
        /* On the last panel the only forward action is the world itself; a
           "Next" that closes the modal would be a button that lies. */
        next?.classList.toggle('hidden', Boolean(current.final));
        example?.classList.toggle('hidden', !current.final);
        node('tour-example-note')?.classList.toggle(
          'hidden', !current.final);
        node('tour-skip')?.classList.toggle('hidden', Boolean(current.final));

        const dots = node('tour-dots');
        if (dots) {
          dots.innerHTML = PANELS.map((entry, position) => (
            `<button type="button" role="tab" class="tour-dot${
              position === index ? ' is-current' : ''}"
              data-tour-go="${position}"
              aria-selected="${position === index}"
              aria-label="Panel ${position + 1} of ${PANELS.length}: ${
                entry.title}"></button>`
          )).join('');
        }
      }

      function show(position) {
        index = Math.max(0, Math.min(Number(position) || 0, PANELS.length - 1));
        render();
      }

      /* Written without optional chaining on the receiver: the storage-key
         contract in `tests/test_app_settings.py` resolves keys by reading
         `<receiver>.setItem(...)`, and `storage?.setItem(...)` is invisible to
         it -- a key it cannot see is a key nobody has classified. */
      function markSeen() {
        if (!storage || !version) return;
        try {
          storage.setItem(SEEN_KEY, version);
        } catch (_error) { /* a blocked store only means it opens again */ }
      }

      function hasSeen(candidate) {
        if (!storage || !candidate) return false;
        try {
          return storage.getItem(SEEN_KEY) === String(candidate);
        } catch (_error) { return false; }
      }

      function setOpen(next) {
        const modal = node('tour-modal');
        if (!modal) return;
        open = Boolean(next);
        modal.classList.toggle('hidden', !open);
        modal.setAttribute('aria-hidden', String(!open));
        if (open) {
          returnFocus = doc.activeElement || null;
          show(0);
          node('tour-next')?.focus?.();
          return;
        }
        /* Seen means seen: closing at panel two must not reopen it tomorrow. */
        markSeen();
        if (typeof returnFocus?.focus === 'function') returnFocus.focus();
        returnFocus = null;
        onClose();
      }

      function isOpen() { return open; }

      /* Opened once per version, and only when the author has not already
         dismissed that version's tour. */
      function offer(candidate) {
        const name = String(candidate || '').trim();
        /* Without a version there is nothing to remember having seen, and a
           tour that cannot be dismissed for good is worse than no tour. */
        if (!name || hasSeen(name)) return false;
        version = name;
        setOpen(true);
        return true;
      }

      function init() {
        const modal = node('tour-modal');
        if (!modal) return;
        modal.addEventListener('click', event => {
          const dot = event.target?.closest?.('[data-tour-go]');
          if (dot) { show(dot.getAttribute('data-tour-go')); return; }
          if (event.target?.closest?.('[data-close-tour]')
              || event.target?.closest?.('#tour-skip')) {
            setOpen(false);
            return;
          }
          if (event.target?.closest?.('#tour-back')) { show(index - 1); return; }
          if (event.target?.closest?.('#tour-next')) { show(index + 1); return; }
          /* The example button belongs to `example-world.js`; closing here
             lets the reader watch it build or land in the world it opened. */
          if (event.target?.closest?.('[data-example-world-action]')) {
            setOpen(false);
          }
        });
        doc.addEventListener?.('keydown', event => {
          if (!open) return;
          if (event.key === 'Escape') { setOpen(false); return; }
          if (event.key === 'ArrowRight') show(index + 1);
          if (event.key === 'ArrowLeft') show(index - 1);
        });
        render();
      }

      return { init, offer, setOpen, show, render, isOpen,
               panels: () => PANELS, at: () => index };
    }

    return { create, PANELS, SEEN_KEY };
  }));

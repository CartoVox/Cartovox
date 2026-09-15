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

   The illustrations are inline SVG using the app's own tokens rather than
   images: they follow the theme, cost nothing to download, and cannot go stale
   against a redesigned screenshot. */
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

    const PANELS = Object.freeze([
      {
        id: 'simulated',
        title: 'A world, not a picture of one',
        text: 'CartoVox moves tectonic plates, runs the winds over them, '
          + 'lets the rain fall and the rivers find the sea. Everything you '
          + 'see downstream — coastlines, deserts, forests, where people '
          + 'settled — is a consequence of that, not a texture painted on.',
        art: `<svg ${FRAME} class="tour-art" role="img"
                   aria-label="Plates raising mountains, clouds crossing them, a river running to the sea">
          <rect x="8" y="76" width="224" height="34" rx="4" class="art-sea"/>
          <path d="M8 76 L58 44 L96 62 L134 30 L178 60 L232 46 L232 76 Z" class="art-land"/>
          <path d="M120 30 L134 30 L148 44" class="art-line"/>
          <circle cx="52" cy="28" r="9" class="art-cloud"/>
          <circle cx="66" cy="26" r="12" class="art-cloud"/>
          <circle cx="80" cy="29" r="8" class="art-cloud"/>
          <path d="M92 26 L114 26" class="art-arrow"/>
          <path d="M108 22 L114 26 L108 30" class="art-arrow"/>
          <path d="M134 34 Q128 56 140 70 Q150 82 138 96" class="art-river"/>
        </svg>`,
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
        art: `<svg ${FRAME} class="tour-art" role="img"
                   aria-label="Three candidate worlds, one chosen">
          <circle cx="54" cy="60" r="26" class="art-globe"/>
          <path d="M34 50 Q54 60 74 48 M32 68 Q56 74 76 64" class="art-rule"/>
          <circle cx="186" cy="60" r="26" class="art-globe"/>
          <path d="M166 52 Q188 62 206 50 M164 70 Q188 76 208 66" class="art-rule"/>
          <circle cx="120" cy="60" r="32" class="art-globe art-chosen"/>
          <path d="M96 48 Q120 60 144 44 M94 70 Q120 80 146 66" class="art-line"/>
          <path d="M120 20 L124 30 L134 30 L126 37 L129 47 L120 41 L111 47 L114 37 L106 30 L116 30 Z"
                class="art-star"/>
        </svg>`,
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
        art: `<svg ${FRAME} class="tour-art" role="img"
                   aria-label="An illustrated map plate with a compass rose">
          <rect x="24" y="14" width="192" height="92" rx="4" class="art-page"/>
          <rect x="32" y="22" width="176" height="76" rx="2" class="art-sea"/>
          <path d="M44 84 L74 52 L104 66 L132 40 L164 62 L196 50 L196 84 Z" class="art-land"/>
          <path d="M132 44 Q126 62 138 74" class="art-river"/>
          <circle cx="186" cy="34" r="11" class="art-globe"/>
          <path d="M186 25 L189 34 L186 43 L183 34 Z" class="art-star"/>
          <path d="M44 92 H92" class="art-line"/>
        </svg>`,
      },
      {
        id: 'example',
        title: 'Here is one already finished',
        text: 'Eldrebrenn is a complete world — its maps, its illustrated '
          + 'plates, its dossier, its codex and its gazetteer. It goes into '
          + 'your library like any other project, so you can open it, change '
          + 'it, or throw it away.',
        art: `<svg ${FRAME} class="tour-art" role="img"
                   aria-label="An open book beside a map">
          <path d="M120 30 Q92 18 40 24 V94 Q92 88 120 100 Q148 88 200 94 V24 Q148 18 120 30 Z"
                class="art-page"/>
          <path d="M120 30 V100" class="art-line"/>
          <path d="M54 42 H104 M54 54 H104 M54 66 H96 M136 42 H186 M136 54 H186 M136 66 H178"
                class="art-rule"/>
          <circle cx="160" cy="82" r="8" class="art-chosen"/>
          <path d="M160 74 V90 M152 82 H168" class="art-line"/>
        </svg>`,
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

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

   Four panels carry real world renders and two show actual interface controls.
   Delta V9 recaptures Describe and the build choices from stepped Create.
   tools/build_tour_art.py frames their complete control captures without the
   old fixed crop coordinates. World plates keep their saved geography.

   The last panel used to offer exactly one way forward: build the example
   world. A tester who wanted to close the tour, or to start their own world,
   had nothing to press -- the close control was positioned against the
   viewport, outside the sheet. Now `tour-own` closes the tour and hands the
   reader to Create through `onOwnWorld`, and the sheet itself is a card of
   840px, not a 1180px spread that swallowed a laptop screen.

   Delta V5: the first panel stopped describing the product and started
   demonstrating it. It is the example world's biome map, and a click on its
   land answers "why is it wet (or dry) here?" with what the cell inspector
   says about that place -- rainfall against its latitude, the strongest
   measured cause, where the air came from. The readings are baked by
   tools/build_tour_why.py into tour/why.json, fetched as the welcome opens
   (about 10 ms from the local server), so a first run never waits. "A dry
   place" and "a wet place" are the guided and keyboard way in. */
(function attachCartoVoxFirstRunTour(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxFirstRunTour = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function firstRunTourModule() {
    'use strict';

    /* The tour's words in the reader's language (web/interface-language.js):
       each panel's title, text and picture description are catalog
       messages, said as the panel is drawn. */
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* A baked reading's two lines in the reader's language: its rainfall
       against the latitude's, then its strongest cause, said from the
       pieces tools/build_tour_why.py saved beside the English ([cause,
       effect, note, the note's figure], indexing the readings' messages).
       In English they are the baked lines, the cause's effect worded as
       drier or wetter; a cell baked without the pieces keeps its English. */
    function whyLines(data, cell) {
      const lines = (cell?.lines || []).slice(0, 2);
      if (!lines.length) return lines;
      lines[0] = t('{label} is {value} {unit}, against {average} {unit} for this latitude.',
        { label: t('Annual rainfall'), value: cell.rain, unit: 'mm', average: cell.average });
      const said = cell.said, messages = data?.messages || [];
      if (lines.length > 1 && Array.isArray(said) && messages[said[0]] && messages[said[2]]) {
        // What the cause does, as the cell inspector says it: "736 mm
        // drier", not a signed "-736 mm" that read as a negative amount of
        // sea crossed.
        const effect = Number(said[1]);
        lines[1] = t('{cause}: {effect}. {note}', {
          cause: t(messages[said[0]]),
          effect: t(effect < 0 ? '{amount} drier' : '{amount} wetter', { amount: `${Math.abs(effect)} mm` }),
          note: t(messages[said[2]], { value: said[3] }) });
      }
      return lines;
    }

    const SEEN_KEY = 'cartovox.tourSeenVersion.v1';
    /* Whether the last panel has offered Tools shown (Essentials or
       Everything). Offered once, ever: a later version's welcome does not
       ask again, because the answer is already in Layout. */
    const TOOLS_OFFERED_KEY = 'cartovox.toolsShownOffered.v1';
    /* The release whose What's new (whats-new.js) has been shown, so it is
       shown once. Releases that have one are listed here: an author who
       used an earlier build gets it in place of the welcome the first time
       that release opens. */
    const WHATS_NEW_KEY = 'cartovox.whatsNewSeen.v1';
    const WHATS_NEW_RELEASES = Object.freeze(['1.0']);

    /* "1.0.0", "1.0.3" and "1.0" are all release 1.0. */
    function releaseOf(version) {
      const match = /^(\d+)\.(\d+)/.exec(String(version || '').trim());
      return match ? `${Number(match[1])}.${Number(match[2])}` : '';
    }

    /* What a launch of `version` opens with: the welcome tour for someone
       new (or a release without a What's new), What's new for an author
       who has opened an earlier build and has not seen this release's, or
       nothing when this version's welcome has been seen. */
    function welcomeFor(version, storage) {
      const name = String(version || '').trim();
      if (!name) return null;
      let seen = null;
      let whatsNew = null;
      try {
        seen = storage ? storage.getItem(SEEN_KEY) : null;
        whatsNew = storage ? storage.getItem(WHATS_NEW_KEY) : null;
      } catch (_error) { seen = null; }
      if (seen === name) return null;
      const release = releaseOf(name);
      if (seen && WHATS_NEW_RELEASES.includes(release) && whatsNew !== release) return 'whats-new';
      return 'tour';
    }

    /* Written without optional chaining on the receiver, for the
       storage-key contract (see markSeen below). */
    function markWhatsNewSeen(storage, version) {
      const release = releaseOf(version);
      if (!storage || !release) return;
      try {
        storage.setItem(WHATS_NEW_KEY, release);
      } catch (_error) { /* a blocked store only means it shows again */ }
    }

    /* A real plate for every panel: four map renders and two captures of
       the interface, built by tools/build_tour_art.py from docs/screenshots
       so the art is regenerated rather than retouched. */
    function plate(name, alt) {
      return `<img class="tour-art tour-plate" src="tour/${name}.webp"
                   width="960" height="840" decoding="async" alt="${alt}" data-i18n-attrs="alt">`;
    }

    /* The first panel's readings, baked by tools/build_tour_why.py from the
       example world: per sampled cell, what the cell inspector and its "Why
       is the climate here?" section say. Fetched when the welcome opens, so
       it is there before anyone can click; nothing is computed live. */
    const WHY_URL = 'tour/why.json';

    const PANELS = Object.freeze([
      {
        /* It used to say "a world, not a picture of one" over a relief
           plate. Saying it is the weaker half; the reader now asks the map
           why and the map answers, before they have made anything. */
        id: 'why',
        title: 'Click a place. Ask it why.',
        text: 'A finished world, simulated from its plates up. Click its '
          + 'land and it tells you why a place is wet or dry.',
        art: plate('why',
          'A finished world: deserts, grassland and forest around an inland sea. Click its land to ask why it is wet or dry'),
        why: true,
      },
      {
        id: 'brief',
        title: 'Say what the world is for',
        text: 'Say what the story needs. CartoVox steers the simulation '
          + 'toward worlds that could carry it.',
        art: plate('brief',
          'Describe your world: Story and the other sections beside the reading of your idea'),
      },
      {
        id: 'seeds',
        title: 'Look before you commit',
        text: 'Preview a dozen candidate worlds in seconds and keep a shortlist. Only the one '
          + 'you like is simulated in full.',
        art: plate('seeds',
          'Two candidate worlds shown side by side as globes'),
      },
      {
        id: 'build',
        title: 'Build it at the size you need',
        text: 'Sketch takes about 15 seconds, Quick about 30 seconds, '
          + 'Full about 1½ minutes. Rebuild finer later.',
        art: plate('build',
          'What to make: Sketch world, Quick world, Full world or a publication atlas'),
      },
      {
        id: 'draw',
        title: 'Then draw it properly',
        text: 'The illustrated atlas draws the simulation as published '
          + 'map plates, in the style you choose.',
        art: plate('draw',
          'An illustrated atlas plate drawn in ink on parchment, its coasts named'),
      },
      {
        id: 'example',
        title: 'Here is one already finished',
        text: 'The world from the first page is the example. It joins your '
          + 'library like any other world.',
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
      /* Where "Start my own world" leads. The tour does not know the tabs;
         app.js does, and hands over a function that opens Create. */
      const onOwnWorld = context.onOwnWorld || (() => {});
      /* A returning author's What's new (whats-new.js, loaded on demand);
         without it they get the welcome as before. */
      const onWhatsNew = context.onWhatsNew || null;
      /* Holds the welcome back while something it would cover is up (the
         title screen): called with the opening, it opens when that has
         gone. Without it the welcome opens at once. */
      const whenClear = context.whenClear || (open => open());
      /* Tools shown is the preferences record's; the tour only reads and
         writes it through these. Without them the offer is never made. */
      const toolsShown = context.toolsShown || null;
      const chooseToolsShown = context.chooseToolsShown || null;
      const request = context.fetch
        || (typeof win.fetch === 'function' ? url => win.fetch(url) : null);

      let index = 0;
      let open = false;
      let returnFocus = null;
      /* The version this tour is being shown for. Held here rather than
         captured by `init`, because the handlers are bound before the version
         is known: marking it seen under the wrong name would mean the tour
         reappeared on every launch. */
      let version = '';
      /* Decided as the tour opens and kept for its length, so going back
         and forth past the last panel does not take the choice away. */
      let offering = false;

      function node(id) { return doc.getElementById?.(id) || null; }

      function panel() { return PANELS[index] || PANELS[0]; }

      /* --- the first panel: ask the map why -------------------------------- */
      let why = null;
      let whyLoading = null;
      /* The reading on screen, so a revisit to the panel shows it again
         rather than starting the reader over. */
      let asked = null;

      function loadWhy() {
        if (why || whyLoading || typeof request !== 'function') return whyLoading;
        whyLoading = Promise.resolve()
          .then(() => request(WHY_URL))
          .then(response => (response && response.ok !== false
            ? response.json() : null))
          .then(data => {
            why = data && Array.isArray(data.cells) ? data : null;
            if (open && panel().why) render();
            return why;
          })
          .catch(() => null);
        return whyLoading;
      }

      function escapeText(value) {
        return String(value ?? '').replace(/[&<>"']/g, character => ({
          '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
        })[character]);
      }

      /* The inspector's words for one cell: its rainfall against the
         latitude's, the strongest named cause, where the air came from, and
         what it is called. */
      function readingHtml(cell) {
        if (!cell) {
          return `<p class="tour-why-line">${escapeText(t('Open water. The question is about the land: click it.'))}</p>`;
        }
        const names = why?.names || [];
        const dry = cell.rain < cell.average;
        const lines = whyLines(why, cell)
          .map(line => `<p class="tour-why-line">${escapeText(line)}</p>`).join('');
        /* The inspector's "Where the air came from" rows that carry the
           answer: what the air lost and what it climbed. Over open water the
           share of the way is the story instead. */
        const air = cell.air;
        const path = air ? [
          ...(air.gave_up_mm ? [t('rain it gave up on the way {amount} mm', { amount: air.gave_up_mm })] : []),
          ...(air.above_m ? [t('highest ground crossed {height} m above here', { height: air.above_m })] : []),
        ].join(' · ') || t('crossed water {percent}% of the way', { percent: air.over_water }) : '';
        /* The Köppen class and biome are catalog names ("BWh · Hot desert"
           keeps its code); the natural region's is the world's own. */
        const named = text => {
          const [code, name] = String(text).split(' · ');
          return name === undefined ? t(code) : `${code} · ${t(name)}`;
        };
        const climate = names[cell.k] && named(names[cell.k]);
        const biome = names[cell.b] && named(names[cell.b]);
        // A dry cell read "BWk · Cold desert · Cold desert": the biome is
        // said once when the climate class already names it.
        const sameName = climate && biome && climate.endsWith(` · ${biome}`);
        const where = [names[cell.g], climate, sameName ? '' : biome]
          .filter(Boolean).map(escapeText).join(' · ');
        return `<span class="tour-why-ask">${escapeText(dry
            ? t('Why is it dry here?') : t('Why is it wet here?'))}</span>
          ${lines}
          ${path ? `<p class="tour-why-air">${escapeText(t('Where the air came from: {path}', { path }))}</p>` : ''}
          ${where ? `<p class="tour-why-where">${where}</p>` : ''}`;
      }

      /* Where a fraction of the drawn map is, in sample blocks. */
      function sampleAt(fx, fy) {
        if (!why) return -1;
        const col = Math.min(why.columns - 1, Math.max(0, Math.floor(fx * why.columns)));
        const row = Math.min(why.rows - 1, Math.max(0, Math.floor(fy * why.rows)));
        return row * why.columns + col;
      }

      function ask(fx, fy, index = sampleAt(fx, fy)) {
        if (!why || index < 0) return;
        asked = { fx, fy, index };
        renderWhy();
      }

      function askSuggested(kind) {
        const index = Number(why?.suggested?.[kind]);
        if (!why || !Number.isInteger(index) || index < 0) return;
        const col = index % why.columns;
        const row = Math.floor(index / why.columns);
        ask((col + 0.5) / why.columns, (row + 0.5) / why.rows, index);
      }

      function renderWhy() {
        const box = node('tour-why');
        const figure = node('tour-figure');
        const showing = Boolean(panel().why);
        box?.classList.toggle('hidden', !showing);
        figure?.classList.toggle('is-asking', showing && Boolean(why));
        /* The figure is decoration on every other panel; here it is the
           thing to click, and the two buttons beside it are its keyboard
           way in. */
        figure?.setAttribute?.('aria-hidden', String(!showing));
        /* Once the reader has asked, the answer takes the introduction's
           place in the same column, so the card never grows to hold both. */
        node('tour-text')?.classList.toggle('hidden', showing && Boolean(asked));
        if (!showing || !box) return;
        const reading = node('tour-why-reading');
        for (const button of box.querySelectorAll?.('[data-tour-why-pick]') || []) {
          button.disabled = !why;
        }
        if (reading) {
          reading.innerHTML = asked && why
            ? readingHtml(why.cells[asked.index])
            : '';
        }
        const mark = node('tour-why-mark');
        if (mark) {
          mark.classList.toggle('hidden', !asked);
          if (asked) {
            mark.style.left = `${(asked.fx * 100).toFixed(2)}%`;
            mark.style.top = `${(asked.fy * 100).toFixed(2)}%`;
          }
        }
      }

      /* The plate fills its frame by `object-fit: cover`; a click is read
         against the drawn picture, not the box around it. */
      function fractionOf(event) {
        const image = event.target?.closest?.('[data-tour-why-map]');
        const box = image?.getBoundingClientRect?.();
        if (!box?.width || !box?.height) return null;
        const natural = { width: image.naturalWidth || 960, height: image.naturalHeight || 840 };
        const scale = Math.max(box.width / natural.width, box.height / natural.height);
        const width = natural.width * scale;
        const height = natural.height * scale;
        const fx = (event.clientX - box.left - (box.width - width) / 2) / width;
        const fy = (event.clientY - box.top - (box.height - height) / 2) / height;
        if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return null;
        return { fx, fy };
      }

      function render() {
        const current = panel();
        const title = node('tour-title');
        const text = node('tour-text');
        const figure = node('tour-figure');
        if (title) title.textContent = t(current.title);
        if (text) text.textContent = t(current.text);
        // The plate's description is a catalog message too.
        const art = current.art.replace(/alt="([^"]*)"/, (match, alt) => `alt="${escapeText(t(alt))}"`);
        if (figure) {
          figure.innerHTML = current.why
            ? art.replace('<img ', '<img data-tour-why-map ')
              + '<span class="tour-why-mark hidden" id="tour-why-mark" aria-hidden="true"></span>'
            : art;
        }
        renderWhy();

        const back = node('tour-back');
        const next = node('tour-next');
        const example = node('tour-example');
        const own = node('tour-own');
        if (back) back.disabled = index === 0;
        /* On the last panel the forward actions are the two worlds the reader
           could have next: the example, or their own. A "Next" that closes
           the modal would be a button that lies. */
        next?.classList.toggle('hidden', Boolean(current.final));
        example?.classList.toggle('hidden', !current.final);
        own?.classList.toggle('hidden', !current.final);
        node('tour-example-note')?.classList.toggle(
          'hidden', !current.final);
        node('tour-skip')?.classList.toggle('hidden', Boolean(current.final));
        /* The guided path: the same first world, a step at a time on the
           real controls (guided-tutorial.js starts it from the button). */
        node('tour-tutorial-offer')?.classList.toggle('hidden', !current.final);
        renderToolsShown(Boolean(current.final));

        const dots = node('tour-dots');
        if (dots) {
          dots.innerHTML = PANELS.map((entry, position) => (
            `<button type="button" role="tab" class="tour-dot${
              position === index ? ' is-current' : ''}"
              data-tour-go="${position}"
              aria-selected="${position === index}"
              aria-label="${escapeText(t('Panel {number} of {count}: {title}', {
                number: position + 1, count: PANELS.length, title: t(entry.title) }))}">${String(position + 1).padStart(2, '0')}</button>`
          )).join('');
        }
      }

      /* The last panel asks how much of CartoVox to show, once. It is a
         choice, not a step: Build the example and Start my own world work
         without it, and leaving it leaves Everything. */
      function renderToolsShown(onFinal) {
        const box = node('tour-tools-shown');
        if (!box) return;
        const showing = onFinal && offering;
        box.classList.toggle('hidden', !showing);
        if (!showing) return;
        markOffered();
        const current = typeof toolsShown === 'function' ? toolsShown() : 'everything';
        for (const input of box.querySelectorAll?.('input[name="tour-tools-shown"]') || []) {
          input.checked = input.value === current;
        }
      }

      function hasOffered() {
        if (!storage) return false;
        try {
          return storage.getItem(TOOLS_OFFERED_KEY) === 'true';
        } catch (_error) { return false; }
      }

      function markOffered() {
        if (!storage) return;
        try {
          storage.setItem(TOOLS_OFFERED_KEY, 'true');
        } catch (_error) { /* a blocked store only means it is offered again */ }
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
          asked = null;
          offering = typeof chooseToolsShown === 'function' && !hasOffered();
          loadWhy();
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
        const welcome = welcomeFor(name, storage);
        if (!welcome) return false;
        version = name;
        if (welcome === 'whats-new' && typeof onWhatsNew === 'function') {
          // The welcome for this version is answered by What's new: seen
          // once it is offered, so the next launch opens on neither.
          markSeen();
          markWhatsNewSeen(storage, name);
          whenClear(() => onWhatsNew(name));
          return true;
        }
        whenClear(() => { if (!open && !hasSeen(name)) setOpen(true); });
        return true;
      }

      function init() {
        const modal = node('tour-modal');
        if (!modal) return;
        modal.addEventListener('change', event => {
          const input = event.target;
          if (input?.name !== 'tour-tools-shown' || !input.checked) return;
          chooseToolsShown?.(input.value);
        });
        modal.addEventListener('click', event => {
          const dot = event.target?.closest?.('[data-tour-go]');
          if (dot) { show(dot.getAttribute('data-tour-go')); return; }
          const pick = event.target?.closest?.('[data-tour-why-pick]');
          if (pick) { askSuggested(pick.getAttribute('data-tour-why-pick')); return; }
          if (event.target?.closest?.('[data-tour-why-map]')) {
            const at = fractionOf(event);
            if (at) ask(at.fx, at.fy);
            return;
          }
          if (event.target?.closest?.('[data-close-tour]')
              || event.target?.closest?.('#tour-skip')) {
            setOpen(false);
            return;
          }
          if (event.target?.closest?.('#tour-back')) { show(index - 1); return; }
          if (event.target?.closest?.('#tour-next')) { show(index + 1); return; }
          if (event.target?.closest?.('#tour-own')) {
            setOpen(false);
            onOwnWorld();
            return;
          }
          /* The example button belongs to `example-world.js`, and the
             tutorial's to app-help.js; closing here lets the reader watch
             the world build, or the tutorial's first step, unobstructed. */
          if (event.target?.closest?.('[data-example-world-action]')
              || event.target?.closest?.('[data-start-tutorial]')) {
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
               panels: () => PANELS, at: () => index,
               ask, askSuggested, loadWhy, asked: () => asked };
    }

    return { create, PANELS, SEEN_KEY, TOOLS_OFFERED_KEY, WHATS_NEW_KEY, WHATS_NEW_RELEASES,
             WHY_URL, whyLines, releaseOf, welcomeFor, markWhatsNewSeen };
  }));

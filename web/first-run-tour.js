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
   place" and "a wet place" are the guided and keyboard way in.

   1.0: the welcome stopped being a second greeting. A newcomer met the title
   screen, then a six-panel modal over a dimmed Library, then the example's
   build, then the Library again. Now the welcome is one card on the title
   screen itself (#title-welcome in index.html, title-screen.css): the map
   to ask why, three short sentences that say what panels two to five said,
   and the three ways on that are always in view -- build the example world,
   start my own world, or the guided first world -- with its close beside
   them. Its markup is static and the head's bootstrap shows it from first
   paint for a newcomer (data-title-welcome), so nothing pops in; this
   module binds it, answers the map and remembers that it was seen. Leaving
   the title screen by any door counts as seen. */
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
        // sea crossed; and as two sentences, the cause's own and what it
        // does, not the inspector's row label before a colon.
        const effect = Number(said[1]);
        lines[1] = t('{note} That makes it {effect}.', {
          effect: t(effect < 0 ? '{amount} drier' : '{amount} wetter', { amount: `${Math.abs(effect)} mm` }),
          note: t(messages[said[2]], { value: said[3] }) });
      }
      return lines;
    }

    /* A baked climate class or biome in plain words, in the reader's
       language. A class is baked with its code ("BWh · Hot desert"); a
       newcomer is told only "Hot desert": the code is the cell inspector's,
       for those who already read Köppen. */
    function plainName(text) {
      const parts = String(text).split(' · ');
      return t(parts[parts.length - 1]);
    }

    const SEEN_KEY = 'cartovox.tourSeenVersion.v1';
    /* Whether the last panel has offered Tools shown (Essentials or
       Everything). Offered once, ever: a later version's welcome does not
       ask again, because the answer is already in Layout. */
    const TOOLS_OFFERED_KEY = 'cartovox.toolsShownOffered.v1';
    /* Whether the welcome has offered the minute's tour of the focus just
       put first (guided-tutorial.js, its focus tours). Offered once, ever:
       Help and the command palette start it again ("Tour for my focus"). */
    const FOCUS_TOUR_KEY = 'cartovox.focusTourOffered.v1';
    /* What's new (whats-new.js) is written for one version, its edition:
       the cards say what that version brought. The key holds the edition
       whose tour has been shown ("1.0" from the 1.0 tour, which was keyed by
       release), so a later edition is a tour not yet seen. It is offered on
       the update card ("Take the tour", update-card.js), never opened by
       itself: after an update the card is the one thing that shows. */
    const WHATS_NEW_KEY = 'cartovox.whatsNewSeen.v1';
    const WHATS_NEW_EDITION = '1.1.5';

    /* What a launch of `version` opens with: the welcome tour for someone
       new, the update card for an author who last ran an earlier build, or
       nothing. An author who has opened any earlier build is never shown the
       newcomer's welcome again: 1.0.1 opened it for everyone updating from
       1.0 who had read What's new in 1.0. */
    function welcomeFor(version, storage) {
      const name = String(version || '').trim();
      if (!name) return null;
      let seen = null;
      try {
        seen = storage ? storage.getItem(SEEN_KEY) : null;
      } catch (_error) { seen = null; }
      if (seen === name) return null;
      if (!seen) return 'tour';
      // Later than the build last run: its card (update-card.js).
      return isNewer(name, seen) ? 'updated' : 'returning';
    }

    function isNewer(a, b) {
      const version = /^\d+\.\d+(?:\.\d+)?$/;
      if (!version.test(a) || !version.test(b)) return false;
      const [left, right] = [a, b].map(value => String(value).split('.').map(Number));
      for (let index = 0; index < 3; index++) {
        const difference = (left[index] || 0) - (right[index] || 0);
        if (difference) return difference > 0;
      }
      return false;
    }

    /* Whether the update card from `previous` to `version` offers the tour:
       its edition came after the build last run and is not later than this
       one, and its tour has not been shown yet. Updating from 1.0.2 to a
       1.0.3 with no tour of its own offers nothing; skipping from 1.0.1
       straight to 1.0.3 still offers 1.0.2's. */
    function offersTour(previous, version, storage) {
      if (!isNewer(WHATS_NEW_EDITION, String(previous || ''))) return false;
      if (isNewer(WHATS_NEW_EDITION, String(version || ''))) return false;
      let shown = null;
      try {
        shown = storage ? storage.getItem(WHATS_NEW_KEY) : null;
      } catch (_error) { shown = null; }
      return shown !== WHATS_NEW_EDITION;
    }

    /* Written without optional chaining on the receiver, for the
       storage-key contract (see markSeen below). */
    function markWhatsNewSeen(storage) {
      if (!storage) return;
      try {
        storage.setItem(WHATS_NEW_KEY, WHATS_NEW_EDITION);
      } catch (_error) { /* a blocked store only means it is offered again */ }
    }

    /* The welcome's map: the example world's biome map, baked with its
       readings by tools/build_tour_why.py. Fetched when the welcome
       opens, so it is there before anyone can click; nothing is computed
       live. */
    const WHY_URL = 'tour/why.json';

    /* Set on the root while the welcome card shows on the title screen:
       by the head's bootstrap for a newcomer, before first paint, or by
       `offer` for a version that earns a welcome later. */
    const WELCOME_ATTRIBUTE = 'data-title-welcome';

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || context;
      const storage = context.storage;
      const root = doc.documentElement || null;
      const onClose = context.onClose || (() => {});
      /* Where "Start my own world" leads. The welcome does not know the
         tabs; app.js does, and hands over a function that opens Create. */
      const onOwnWorld = context.onOwnWorld || (() => {});
      /* After an update, the small card (update-card.js), told the build
         last run, this one and whether it offers the tour. */
      const onUpdated = context.onUpdated || null;
      /* Puts the title screen back up when the welcome is offered with it
         gone (turned off, or left before the version was known): the card
         lives there and nowhere else. */
      const showTitle = context.showTitle || (() => {});
      /* Tools shown is the preferences record's; the welcome only reads and
         writes it through these. Without them the offer is never made. */
      const toolsShown = context.toolsShown || null;
      const chooseToolsShown = context.chooseToolsShown || null;
      // The workspace focus is asked beside it, under the same offer.
      const focusShown = context.focus || null;
      const chooseFocus = context.chooseFocus || null;
      const request = context.fetch
        || (typeof win.fetch === 'function' ? url => win.fetch(url) : null);

      let open = false;
      /* Closed in this page already: an offer that arrives later (the
         version is read after first paint) only marks it seen. */
      let dismissed = false;
      /* The version this welcome is being shown for. Held here rather than
         captured by `init`, because the card is up before the version is
         known: marking it seen under the wrong name would mean it
         reappeared on every launch. */
      let version = '';
      /* Decided as the welcome opens and kept while it shows. */
      let offering = false;
      /* Whether the Library holds saved worlds, once it has answered (null
         until then). Someone with worlds is not new, whatever this
         browser's storage says (a fresh profile, a cleared cache): the
         newcomer's card steps aside for them. */
      let libraryWorlds = null;
      /* The reader has used the card: an answer arriving later never takes
         it from under them. */
      let touched = false;

      function node(id) { return doc.getElementById?.(id) || null; }

      const titleShown = () => root?.getAttribute?.('data-title-screen') === 'shown';
      const cardShown = () => Boolean(root?.hasAttribute?.(WELCOME_ATTRIBUTE));

      /* --- the map: ask it why ---------------------------------------------- */
      let why = null;
      let whyLoading = null;
      /* The reading on screen. */
      let asked = null;

      function loadWhy() {
        if (why || whyLoading || typeof request !== 'function') return whyLoading;
        whyLoading = Promise.resolve()
          .then(() => request(WHY_URL))
          .then(response => (response && response.ok !== false
            ? response.json() : null))
          .then(data => {
            why = data && Array.isArray(data.cells) ? data : null;
            render();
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
        /* The Köppen class and biome are catalog names, said plainly
           (plainName); the natural region's is the world's own. */
        const climate = names[cell.k] && plainName(names[cell.k]);
        const biome = names[cell.b] && plainName(names[cell.b]);
        // A dry cell read "Cold desert · Cold desert": the biome is said
        // once when the climate class already names it.
        const sameName = climate && biome && climate === biome;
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
        render();
      }

      function askSuggested(kind) {
        const index = Number(why?.suggested?.[kind]);
        if (!why || !Number.isInteger(index) || index < 0) return;
        const col = index % why.columns;
        const row = Math.floor(index / why.columns);
        ask((col + 0.5) / why.columns, (row + 0.5) / why.rows, index);
      }

      /* Back to the three sentences from a reading. */
      function unask() {
        asked = null;
        render();
      }

      function render() {
        const figure = node('tour-figure');
        figure?.classList.toggle('is-asking', Boolean(why));
        /* Once the reader has asked, the answer takes the sentences' place
           in the same column, so the card never grows to hold both. */
        node('tour-text')?.classList.toggle('hidden', Boolean(asked));
        node('tour-why-again')?.classList.toggle('hidden', !asked);
        for (const button of doc.querySelectorAll?.('[data-tour-why-pick]') || []) {
          button.disabled = !why;
        }
        const reading = node('tour-why-reading');
        if (reading) reading.innerHTML = asked && why ? readingHtml(why.cells[asked.index]) : '';
        const mark = node('tour-why-mark');
        if (mark) {
          mark.classList.toggle('hidden', !asked);
          if (asked) {
            mark.style.left = `${(asked.fx * 100).toFixed(2)}%`;
            mark.style.top = `${(asked.fy * 100).toFixed(2)}%`;
          }
        }
        renderToolsShown();
      }

      /* The map fills its frame by `object-fit: cover`; a click is read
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

      /* The welcome asks how much of CartoVox to show, once. It is a
         choice, not a step: the three ways on work without it, and leaving
         it leaves Everything. */
      function renderToolsShown() {
        const box = node('tour-tools-shown');
        if (!box) return;
        const showing = open && offering;
        box.classList.toggle('hidden', !showing);
        if (!showing) { renderFocus(); return; }
        markOffered();
        const current = typeof toolsShown === 'function' ? toolsShown() : 'everything';
        for (const input of box.querySelectorAll?.('input[name="tour-tools-shown"]') || []) {
          input.checked = input.value === current;
        }
        renderFocus();
      }

      function renderFocus() {
        const row = node('tour-focus-row');
        const select = node('tour-focus');
        if (!row || !select) return;
        const showing = open && offering && typeof chooseFocus === 'function';
        row.classList.toggle('hidden', !showing);
        if (showing) select.value = typeof focusShown === 'function' ? focusShown() : 'everything';
        renderFocusTour(showing ? select.value : 'everything');
      }

      /* Right after a focus other than Everything is put first, the welcome
         offers a minute's tour of it. Once offered it stays while this card
         shows, and is not offered by a later welcome. */
      let focusTourShown = false;
      function renderFocusTour(focus) {
        const button = node('tour-focus-tour');
        if (!button) return;
        const chosen = Boolean(focus) && focus !== 'everything';
        const showing = open && chosen && (focusTourShown || !hasOfferedFocusTour());
        button.classList.toggle('hidden', !showing);
        if (!showing || focusTourShown) return;
        focusTourShown = true;
        if (!storage) return;
        try {
          storage.setItem(FOCUS_TOUR_KEY, 'true');
        } catch (_error) { /* a blocked store only means it is offered again */ }
      }

      function hasOfferedFocusTour() {
        if (!storage) return false;
        try {
          return storage.getItem(FOCUS_TOUR_KEY) === 'true';
        } catch (_error) { return false; }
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

      /* Shows the card on the title screen, or takes it away. Closing it
         leaves the title screen's menu where it was. */
      function setOpen(next) {
        const showing = Boolean(next);
        if (showing === open && showing === cardShown()) return;
        open = showing;
        if (open) {
          root?.setAttribute?.(WELCOME_ATTRIBUTE, 'shown');
          asked = null;
          offering = typeof chooseToolsShown === 'function' && !hasOffered();
          if (!titleShown()) showTitle();
          loadWhy();
          render();
          return;
        }
        dismissed = true;
        const card = node('title-welcome');
        const hadFocus = Boolean(card?.contains?.(doc.activeElement));
        root?.removeAttribute?.(WELCOME_ATTRIBUTE);
        /* Seen means seen: closing it without a click must not reopen it
           tomorrow. */
        markSeen();
        render();
        onClose({ hadFocus });
      }

      function isOpen() { return open && titleShown(); }

      /* Offered once per version, and only when the author has not already
         dismissed that version's welcome. */
      function offer(candidate) {
        const name = String(candidate || '').trim();
        /* Without a version there is nothing to remember having seen, and a
           welcome that cannot be dismissed for good is worse than none. */
        if (!name || hasSeen(name)) {
          if (cardShown() && !open) setOpen(false);
          return false;
        }
        const welcome = welcomeFor(name, storage);
        if (!welcome) return false;
        if (welcome === 'tour' && libraryWorlds && !touched) {
          // Worlds already saved: not a newcomer. Seen, and no card.
          version = name;
          if (cardShown()) setOpen(false);
          markSeen();
          return false;
        }
        if (welcome === 'updated' && onUpdated) {
          // Once per version, read or not.
          const previous = storage.getItem(SEEN_KEY);
          version = name;
          markSeen();
          onUpdated(previous, name, { tour: offersTour(previous, name, storage) });
          return true;
        }
        if (welcome === 'returning' || welcome === 'updated') {
          // Nothing to show an author updating within a release: this
          // version counts as seen, and an open card closes.
          version = name;
          if (cardShown() && !open) setOpen(false);
          markSeen();
          return false;
        }
        version = name;
        if (dismissed) {
          // Already closed, or the title screen already left, before the
          // version was known: that was seeing it.
          markSeen();
          return true;
        }
        setOpen(true);
        return true;
      }

      /* The Library has listed its worlds. With any saved, the welcome card
         put up at first paint goes (seen, as a close is); it rises after
         half a second, so a quick answer takes it down unseen. */
      function libraryAnswered(hasWorlds) {
        libraryWorlds = Boolean(hasWorlds);
        if (libraryWorlds && open && cardShown() && !touched) setOpen(false);
      }

      function init() {
        const card = node('title-welcome');
        if (!card) return;
        card.addEventListener('pointerdown', () => { touched = true; });
        card.addEventListener('keydown', () => { touched = true; });
        card.addEventListener('change', event => {
          const input = event.target;
          if (input?.name === 'tour-focus') {
            chooseFocus?.(input.value);
            renderFocusTour(input.value);
            return;
          }
          if (input?.name !== 'tour-tools-shown' || !input.checked) return;
          chooseToolsShown?.(input.value);
        });
        card.addEventListener('click', event => {
          const pick = event.target?.closest?.('[data-tour-why-pick]');
          if (pick) { askSuggested(pick.getAttribute('data-tour-why-pick')); return; }
          if (event.target?.closest?.('#tour-why-again')) { unask(); return; }
          if (event.target?.closest?.('[data-tour-why-map]')) {
            const at = fractionOf(event);
            if (at) ask(at.fx, at.fy);
            return;
          }
          /* The example's plate opens it, as its button does; the button
             belongs to example-world.js, which owns its label and click. */
          if (event.target?.closest?.('[data-tour-example-plate]')) {
            node('tour-example')?.click();
            return;
          }
          if (event.target?.closest?.('[data-close-tour]')) {
            setOpen(false);
            return;
          }
          if (event.target?.closest?.('#tour-own')) {
            setOpen(false);
            onOwnWorld();
            return;
          }
          /* The example's button belongs to `example-world.js`, and the
             guided tutorial's to app-help.js; the welcome only counts as
             seen. The title screen decides whether it leaves with them. */
          if (event.target?.closest?.('[data-example-world-action]')
              || event.target?.closest?.('[data-start-tutorial]')) {
            setOpen(false);
          }
        });
        /* Leaving the title screen by any door is seeing the welcome. */
        if (root && typeof win.MutationObserver === 'function') {
          new win.MutationObserver(() => {
            if (open && !titleShown()) setOpen(false);
          }).observe(root, { attributes: true, attributeFilter: ['data-title-screen'] });
        }
        /* Put up by the head's bootstrap before this script ran: it is open
           already, and fetches its readings now. */
        if (cardShown() && titleShown()) {
          open = true;
          offering = typeof chooseToolsShown === 'function' && !hasOffered();
          loadWhy();
        } else if (cardShown()) {
          // The title screen left before this script ran: seen.
          root.removeAttribute(WELCOME_ATTRIBUTE);
          dismissed = true;
        }
        render();
      }

      return { init, offer, setOpen, render, isOpen, libraryAnswered,
               ask, askSuggested, loadWhy, asked: () => asked };
    }

    return { create, SEEN_KEY, TOOLS_OFFERED_KEY, FOCUS_TOUR_KEY, WHATS_NEW_KEY, WHATS_NEW_EDITION, offersTour,
             WELCOME_ATTRIBUTE, WHY_URL, whyLines, plainName, welcomeFor, isNewer, markWhatsNewSeen };
  }));

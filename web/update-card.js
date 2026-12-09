/* What an update brought: "Updated to CartoVox 1.0.2".

   Shown once, the first launch of a version later than the one the author
   last ran (first-run-tour.js decides, by cartovox.tourSeenVersion.v1, and
   has already counted the version seen: closed or not, it does not come
   back). Never to someone new -- they get the welcome -- and never with the
   welcome or the 1.0 What's new: welcomeFor gives one of the three.

   A small card, not a sheet: a few highlights of this version, written in a
   "## Highlights" section at the top of its notes (desktop/release_notes.py
   reads them out), and "See everything new", which shows in the same card
   the full notes of every version since the one last run, so a skipped
   version is not lost. When this version has a What's new tour the author
   has not seen (first-run-tour.js offersTour), "Take the tour" opens it
   (whats-new.js); the tour never opens by itself after an update, so the
   two never stack. On the title screen it sits on the planet's side,
   under the planet; with the title screen turned off it waits in a corner
   of the window and holds nothing up. Its close and Esc put it away.

   Text only, in a single column of its own width: a column sized by a
   picture is what pushed the welcome's text off the window on macOS
   WebKit. Loaded on demand (index.html, data-workspace-asset="update-card"). */
(function attachCartoVoxUpdateCard(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxUpdateCard = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function updateCardModule() {
    'use strict';

    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* Set on the root while the card shows on the title screen, so the
       planet makes room for it (title-screen.css). */
    const ATTRIBUTE = 'data-title-updated';
    const MAX_HIGHLIGHTS = 5;
    const MAX_HEADLINE_LENGTH = 80;
    const VERSION = /^\d+\.\d+(?:\.\d+)?$/;

    /* -1, 0 or 1, by number: "1.0.10" comes after "1.0.9". */
    function compareVersions(a, b) {
      const left = String(a).split('.').map(Number);
      const right = String(b).split('.').map(Number);
      for (let index = 0; index < 3; index += 1) {
        const difference = (left[index] || 0) - (right[index] || 0);
        if (difference) return difference > 0 ? 1 : -1;
      }
      return 0;
    }

    /* Every release the author has not run yet: later than `previous`, up
       to and including `current`, newest first. Upcoming notes are not a
       release. */
    function releasesSince(releases, previous, current) {
      return (Array.isArray(releases) ? releases : [])
        .filter(note => VERSION.test(String(note?.version))
          && compareVersions(note.version, previous) > 0
          && compareVersions(note.version, current) <= 0)
        .sort((a, b) => compareVersions(b.version, a.version));
    }

    /* This version's highlights; a version written without any borrows the
       newest skipped one's. */
    function highlightsFor(notes) {
      const source = notes.find(note => Array.isArray(note.highlights) && note.highlights.length);
      // Full notes stay in the reader. A long bullet can supply its own
      // short heading before a colon, including while a release is in draft.
      const headlines = [];
      for (const line of source?.highlights || []) {
        if (typeof line !== 'string') continue;
        const heading = line.length <= MAX_HEADLINE_LENGTH ? line : line.match(/^([^:]+):\s/)?.[1];
        if (heading?.trim() && heading.length <= MAX_HEADLINE_LENGTH) headlines.push(heading.trim());
        if (headlines.length === MAX_HIGHLIGHTS) break;
      }
      return headlines;
    }

    function escapeText(value) {
      return String(value ?? '').replace(/[&<>"']/g, character => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
      })[character]);
    }

    let current = null;

    function close() {
      current?.close();
    }

    function isOpen() {
      return Boolean(current);
    }

    /* Puts the card up for `version`, saying what came since `previous`.
       Resolves once it shows. */
    async function open(context = {}) {
      const doc = context.document;
      const win = context.window || globalThis;
      if (!doc?.body) return null;
      close();
      const previous = String(context.previous || '');
      const version = String(context.version || '');
      const request = context.fetch || (url => win.fetch(url));
      let releases = [];
      try {
        const response = await request('/api/release-notes');
        if (response?.ok) releases = (await response.json())?.releases || [];
      } catch (_error) { /* the card still says what happened; Settings has the notes */ }
      const notes = releasesSince(releases, previous, version);
      const highlights = highlightsFor(notes);

      const root = doc.documentElement;
      const screen = doc.getElementById('title-screen');
      const onTitle = () => root.getAttribute('data-title-screen') === 'shown';
      const placedOnTitle = Boolean(screen) && onTitle();

      const card = doc.createElement('aside');
      card.className = `update-card${placedOnTitle ? '' : ' is-notice'}`;
      card.id = 'update-card';
      card.setAttribute('aria-labelledby', 'update-card-title');
      card.setAttribute('data-panel', 'floating');
      card.setAttribute('data-panel-escape', 'own');
      const list = highlights.length
        ? `<ul class="update-card-highlights">${highlights
          .map(line => `<li>${escapeText(t(line))}</li>`).join('')}</ul>`
        : `<p class="update-card-text">${escapeText(t('See what changed since the version you last ran.'))}</p>`;
      // The tour, when offered, is the first thing to do; the notes follow.
      const onTour = typeof context.onTour === 'function' ? context.onTour : null;
      const tour = onTour
        ? `<button type="button" class="btn btn-primary btn-sm" data-update-card-tour data-tip="${escapeText(t('Explore the features in this update.'))}">${escapeText(t('Take the tour'))}</button>`
        : '';
      const kind = onTour ? 'btn-ghost' : 'btn-primary';
      // With no notes to read here, the whole archive in Settings.
      const more = notes.length
        ? `<button type="button" class="btn ${kind} btn-sm" data-update-card-more data-tip="${escapeText(t('See what changed since the version you last ran.'))}">${escapeText(t('See everything new'))}</button>`
        : `<button type="button" class="btn ${kind} btn-sm" data-open-app-settings-section="releases" data-tip="${escapeText(t('Read the release history in Settings.'))}">${escapeText(t('See everything new'))}</button>`;
      card.innerHTML = `
        <div class="update-card-head">
          <div class="update-card-heading">
            ${previous ? `<span class="update-card-eyebrow">${escapeText(t('New since {version}', { version: previous }))}</span>` : ''}
            <h2 class="update-card-title" id="update-card-title">${escapeText(t('Updated to CartoVox {version}', { version }))}</h2>
          </div>
          <button type="button" class="update-card-close" data-update-card-close data-panel-close
                  aria-label="${escapeText(t('Close update card'))}"><svg class="icon" aria-hidden="true"><use href="#i-close"/></svg></button>
        </div>
        <div class="update-card-body">
          <div class="update-card-summary">${list}</div>
          <div class="update-card-notes" hidden tabindex="-1" aria-label="${escapeText(t('Release notes'))}"></div>
          <div class="update-card-actions">
            ${tour}
            ${more}
            <button type="button" class="text-btn" data-update-card-back hidden data-tip="${escapeText(t('Return to the short list of changes.'))}">${escapeText(t('Back to the highlights'))}</button>
          </div>
        </div>`;

      const summary = card.querySelector('.update-card-summary');
      const reader = card.querySelector('.update-card-notes');
      const moreButton = card.querySelector('[data-update-card-more]');
      const tourButton = card.querySelector('[data-update-card-tour]');
      const backButton = card.querySelector('[data-update-card-back]');
      let filled = false;

      /* The notes are written in English; a reader in another language is
         told so rather than left to wonder. */
      function fillNotes() {
        if (filled) return;
        filled = true;
        const language = String(root.getAttribute('lang') || 'en');
        if (!language.startsWith('en')) {
          const said = doc.createElement('p');
          said.className = 'update-card-language';
          said.textContent = t('The full release notes are written in English.');
          reader.append(said);
        }
        for (const note of notes) {
          const section = doc.createElement('section');
          section.className = 'update-card-release';
          const heading = doc.createElement('h3');
          heading.textContent = note.title || note.label || note.version;
          const body = doc.createElement('div');
          body.className = 'update-card-release-body';
          const markdown = win.AtlasReleaseNotes?.renderMarkdown;
          if (markdown) markdown({ document: doc, marked: win.marked }, body, note.body || '');
          else body.textContent = note.body || '';
          section.append(heading, body);
          reader.append(section);
        }
      }

      function read(reading) {
        if (reading) fillNotes();
        card.classList.toggle('is-reading', reading);
        summary.hidden = reading;
        reader.hidden = !reading;
        if (moreButton) moreButton.hidden = reading;
        if (tourButton) tourButton.hidden = reading;
        backButton.hidden = !reading;
        (reading ? reader : tourButton || moreButton)?.focus({ preventScroll: true });
        if (reading) reader.scrollTop = 0;
      }

      function onKey(event) {
        if (event.key !== 'Escape' || event.defaultPrevented) return;
        const target = event.target;
        const onCard = card.contains(target);
        // On the title screen the card is the top panel, as the welcome is:
        // Esc puts it away before it goes to the Library.
        const onMenu = card.parentElement === screen && onTitle()
          && (target === doc.body || target === root || screen.contains(target));
        if (!onCard && !onMenu) return;
        event.preventDefault();
        event.stopPropagation();
        handle.close();
      }

      const observer = typeof win.MutationObserver === 'function'
        ? new win.MutationObserver(() => { if (!onTitle()) handle.close(); })
        : null;

      const handle = {
        card,
        close() {
          if (current !== handle) return;
          current = null;
          const hadFocus = card.contains(doc.activeElement);
          doc.removeEventListener('keydown', onKey, true);
          observer?.disconnect();
          root.removeAttribute(ATTRIBUTE);
          card.remove();
          context.onClose?.({ hadFocus });
        },
      };

      card.addEventListener('click', event => {
        const target = event.target;
        if (target?.closest?.('[data-update-card-tour]')) {
          // The card has said its piece; the tour opens over the app.
          handle.close();
          onTour();
        } else if (target?.closest?.('[data-update-card-more]')) read(true);
        else if (target?.closest?.('[data-update-card-back]')) read(false);
        else if (target?.closest?.('[data-update-card-close]')) handle.close();
        // Settings opens over it; the card has said its piece.
        else if (target?.closest?.('[data-open-app-settings-section]')) {
          win.setTimeout?.(() => handle.close(), 0);
          return;
        } else return;
        // The title screen's own close (to the Library) is not this one.
        event.stopPropagation();
      });

      current = handle;
      if (placedOnTitle) {
        screen.append(card);
        root.setAttribute(ATTRIBUTE, 'shown');
        // Leaving the title screen takes the card with it.
        observer?.observe(root, { attributes: true, attributeFilter: ['data-title-screen'] });
      } else {
        doc.body.append(card);
      }
      doc.addEventListener('keydown', onKey, true);
      return handle;
    }

    return { open, close, isOpen, releasesSince, highlightsFor, compareVersions, ATTRIBUTE };
  }));

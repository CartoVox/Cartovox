/*
 * CartoVox Library and recoverable-trash domain.
 *
 * The controller owns Library rendering, trash commands, and the listeners on
 * the Trash surface. Dependencies that cross into another domain are injected
 * so this file does not acquire app.js's global state by accident.
 */
(function (root, factory) {
  'use strict';
  const formatting = typeof module !== 'undefined' && module.exports
    ? require('./formatting.js') : root?.AtlasFormatting;
  const design = typeof module !== 'undefined' && module.exports ? require('./manuscript-design.js') : root?.AtlasManuscriptDesign;
  const api = Object.freeze(factory(formatting, design));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLibrary = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (formatting, design) {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // A count grouped the way the units write their figures (web/formatting.js
  // number): "2 642 villages" beside "3 141 593 km²", not "2642 villages".
  const countText = value => (formatting?.number
    ? formatting.number(Number(value) || 0, { maximumFractionDigits: 0 }) : String(value));

  // The Library's words in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const PENDING = ['generating', 'editing', 'interrupted', 'failed', 'incomplete', 'cancelled'];
  const isPending = w => PENDING.includes(w?.project_status);
  const lastActivity = w => Number(w.updated_at) || Number(w.created_at) || 0;
  const searchText = value => String(value ?? '').normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase();
  // Every ring keeps its own name (world/ring_system.py), and the Library
  // searches and sorts by them too.
  const ringNames = world => world?.flat_world?.ring_system?.ring_names || [];

  /* A shelf view never changes the complete list used by Resume, updates,
     recovery or the workspace count. Sorting also leaves the server list alone. */
  function selectWorlds(worlds, view = {}) {
    const terms = searchText(view.query).trim().split(/\s+/).filter(Boolean);
    return (worlds || []).filter(world => {
      // The Archived shelf is the only one an archived world is on.
      if ((view.filter === 'archived') !== Boolean(world.archived)) return false;
      if (view.filter === 'favourites' && !world.is_favorite) return false;
      if (view.filter === 'unfinished' && !isPending(world)) return false;
      if (view.filter === 'updates' && !(world.version_update && !isPending(world))) return false;
      const haystack = searchText([world.name, world.seed == null ? '' : `#${world.seed}`,
        world.brief?.thesis, ...ringNames(world)]
        .filter(value => value != null).join(' '));
      return terms.every(term => haystack.includes(term));
    }).sort((a, b) => {
      const label = world => [world.name, ...ringNames(world)].filter(Boolean).join(' ');
      const names = String(label(a) || a.id).localeCompare(String(label(b) || b.id));
      if (view.order === 'name') return names || String(a.id).localeCompare(String(b.id));
      // Largest first: the whole folder, as the server last measured it.
      if (view.order === 'size') {
        return (Number(b.disk_bytes) || 0) - (Number(a.disk_bytes) || 0)
          || names || String(a.id).localeCompare(String(b.id));
      }
      const stamp = view.order === 'created' ? w => Number(w.created_at) || 0 : lastActivity;
      return stamp(b) - stamp(a) || names || String(a.id).localeCompare(String(b.id));
    });
  }

  /* What an empty shelf says when nothing was searched for. */
  const SHELF_EMPTY = Object.freeze({
    favourites: ['No favourites yet.', 'Star a world’s card to keep it here.'],
    archived: ['Nothing is archived.',
      'Archive a world from its card’s More menu to take it off the main shelf without deleting anything.'],
    unfinished: ['No unfinished projects.', 'Every build in the Library finished.'],
    updates: ['Every world is up to date.',
      'A world made by an older CartoVox appears here when an update is offered for it.'],
  });

  /* When a world was last touched, as a shelf heading: the bands a file
     browser sorts its recent files under. `now` is passed in so the bands
     can be tested on any day. */
  const WHEN_BANDS = Object.freeze(['Today', 'Yesterday', 'This week', 'This month', 'Earlier']);
  function whenBand(seconds, now = Date.now()) {
    const stamp = Number(seconds) * 1000;
    if (!stamp) return 'Earlier';
    const today = new Date(now);
    today.setHours(0, 0, 0, 0);
    const day = 24 * 3600 * 1000;
    if (stamp >= today.getTime()) return 'Today';
    if (stamp >= today.getTime() - day) return 'Yesterday';
    if (stamp >= today.getTime() - 6 * day) return 'This week';
    if (stamp >= today.getTime() - 30 * day) return 'This month';
    return 'Earlier';
  }

  // A server's sentence from the message it sent beside its English
  // (world/ui_text.py), or that English.
  const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say(message, english) ?? english;

  function durationText(seconds) {
    const minutes = Math.max(1, Math.round(Number(seconds) / 60));
    return minutes === 1 ? t('about 1 minute')
      : minutes < 60 ? t('about {minutes} minutes', { minutes })
        : t('about {hours} hours', { hours: decimalText((minutes / 60).toFixed(1)) });
  }

  /* What the confirmation says before a world is updated to this version
     (world/version_update.py): how long, what the generator changed since
     the world's build, what is carried, and where the world as it is now
     will be. ``batch`` is the shelf's "Update all". A generator change's
     note is said from the catalog when it has been translated; the release
     name is a name. */
  const SHOWN_CHANGES = 8;

  /* Library cards built at a time (buildMoreCards): four or five rows at
     the widest shelf, the rest as it scrolls near them. */
  const LIBRARY_CARD_STEP = 24;

  /* The widths a world's card picture is drawn at (world/card_picture.py
     SIZES), and how far ahead of the shelf's visible edge a card's picture
     is fetched. A shelf of 60 worlds fetched every built card's picture on
     open, off screen too; now only the cards in view and the next row. */
  const CARD_PICTURE_SIZES = [360, 720, 1600, 2560];
  const CARD_PICTURE_AHEAD = '320px 0px';

  /* The confirmation's parts, already in the reader's language. The changes
     come newest first, grouped under their release's name; a world several
     releases behind lacks dozens, so the latest SHOWN_CHANGES are listed and
     the older rest counted (Settings › Release notes holds them all). The
     server lists them in the order they were made. */
  function versionUpdateParts(plan, batch = null) {
    const estimate = plan.estimate?.text
      ? say(plan.estimate.i18n?.text, String(plan.estimate.text)) : t('As long as building it took');
    const changes = [...(plan.changes || [])].reverse();
    const releases = [];
    changes.slice(0, SHOWN_CHANGES).forEach(row => {
      const name = String(row.release ?? '');
      const last = releases[releases.length - 1];
      const text = t(String(row.text ?? ''));
      if (last && last.name === name) last.changes.push(text);
      else releases.push({ name, changes: [text] });
    });
    const hidden = changes.length - SHOWN_CHANGES;
    const more = hidden <= 0 ? ''
      : hidden === 1 ? t('…and 1 more change (see Settings › Release notes)')
        : t('…and {count} more changes (see Settings › Release notes)', { count: hidden });
    const closing = [];
    if (plan.imported) {
      closing.push(batch
        ? t('Imported and drawn maps are read again by this version, so their coastlines can change too.')
        : t('Your imported or drawn map is read again by this version, so its coastline can change too.'));
    }
    closing.push(t('Your edits are replayed, and names and notes follow their places; any whose place is gone wait for your review.'));
    if (batch) {
      closing.push(t('Each world is first kept as it is now, as a copy in your Library.'));
      if (batch.skipped) {
        closing.push(batch.skipped === 1
          ? t('1 other needs attention first and stay as they are.')
          : t('{count} others need attention first and stay as they are.', { count: batch.skipped }));
      }
    } else if (plan.keep?.name) {
      closing.push(t('The world as it is now stays in your Library as “{name}”.', { name: plan.keep.name }));
    }
    return {
      lead: [!batch && plan.made_with ? t('From {version}', { version: t(plan.made_with) }) : '',
        estimate.replace(/\.$/, '')].filter(Boolean).join(' · ') + '.',
      intro: t('Continents, coasts, rivers and lakes may move.'),
      releases, more, closing,
    };
  }

  /* The confirmation as plain text, one line per part: a release's name on
     its own line, each change after "· ". */
  function versionUpdateText(plan, batch = null) {
    const parts = versionUpdateParts(plan, batch);
    const lines = [parts.lead, parts.intro];
    parts.releases.forEach(release => {
      if (release.name) lines.push(release.name);
      release.changes.forEach(text => lines.push(`· ${text}`));
    });
    if (parts.more) lines.push(parts.more);
    lines.push(...parts.closing);
    return lines.join('\n');
  }

  /* The same confirmation as a block for the dialog (web/dialogs.js
     ``content``): each release's name a small heading over a real list, the
     count of the rest a quiet line, the closing notes paragraphs. The lead
     line stays the dialog's description. Null where there is no document
     to build it in; the caller then says the plain text. */
  function versionUpdateContent(plan, batch = null, doc = globalThis.document) {
    if (typeof doc?.createElement !== 'function') return null;
    const parts = versionUpdateParts(plan, batch);
    const element = (tag, className, text) => {
      const node = doc.createElement(tag);
      if (className) node.className = className;
      if (text != null) node.textContent = text;
      return node;
    };
    const block = element('div', 'version-update-notes');
    block.id = 'version-update-notes';
    block.append(element('strong', '', t('What may change')), element('p', 'version-update-intro', parts.intro));
    if (plan.imported) block.append(element('p', '', parts.closing.shift()));
    block.append(element('strong', '', t('What stays safe')));
    parts.closing.forEach(text => block.append(element('p', 'version-update-closing', text)));
    if (!parts.releases.length) return block;
    const notes = element('details', 'version-update-technical');
    notes.append(element('summary', '', t('Technical changes')));
    parts.releases.forEach(release => {
      const section = element('section', 'version-update-release');
      if (release.name) section.append(element('h3', 'version-update-release-name', release.name));
      const list = element('ul', 'version-update-changes');
      release.changes.forEach(text => list.append(element('li', '', text)));
      section.append(list);
      notes.append(section);
    });
    if (parts.more) notes.append(element('p', 'version-update-more', parts.more));
    block.append(notes);
    return block;
  }

  /* The update confirmation's words: the lead line as the description and
     the rest as structured content, or the whole plain text without a
     document. */
  function versionUpdateDialog(plan, batch = null, doc = globalThis.document) {
    const content = versionUpdateContent(plan, batch, doc);
    return content
      ? { description: versionUpdateParts(plan, batch).lead, content, wide: true, focusCancel: true }
      : { description: versionUpdateText(plan, batch), wide: true, focusCancel: true };
  }

  function create(context = {}) {
    const doc = context.document;
    const state = context.state || {};
    const elements = context.elements || {};
    const request = context.fetch;
    let initialized = false;
    /* The shelf being built in steps (buildMoreCards). */
    let shelfBuild = null;
    /* How the shelf is sorted and laid out is remembered on this computer;
       what it is searched for and filtered by is not, so a returning author
       never opens the Library to a shelf that seems to have lost worlds. */
    const VIEW_KEY = 'cartovox.libraryView.v1';
    const ORDERS = ['recent', 'created', 'name', 'size'];
    const LAYOUTS = ['cards', 'list'];
    function readView() {
      try {
        const store = globalThis.localStorage;
        const saved = JSON.parse(store?.getItem(VIEW_KEY) || '{}') || {};
        return {
          order: ORDERS.includes(saved.order) ? saved.order : 'recent',
          layout: LAYOUTS.includes(saved.layout) ? saved.layout : 'cards',
        };
      } catch (_error) {
        return { order: 'recent', layout: 'cards' };
      }
    }
    function saveView() {
      try {
        const store = globalThis.localStorage;
        store?.setItem(VIEW_KEY, JSON.stringify({ order: shelfView.order, layout: shelfView.layout }));
      } catch (_error) { /* private mode: the view lasts this session */ }
    }
    const shelfView = Object.assign({ query: '', filter: 'all' }, readView());
    /* When the newest world the shelf has held was made, so the "New" stamp
       stays with that world and goes when it is deleted. */
    const NEWEST_KEY = 'cartovox.libraryNewestSeen.v1';
    let newestSeenMemory = 0;
    function newestSeen() {
      try {
        return Math.max(newestSeenMemory, Number(globalThis.localStorage?.getItem(NEWEST_KEY)) || 0);
      } catch (_error) {
        return newestSeenMemory;
      }
    }
    function rememberNewest(stamp) {
      newestSeenMemory = Math.max(newestSeenMemory, stamp);
      try {
        globalThis.localStorage?.setItem(NEWEST_KEY, String(newestSeenMemory));
      } catch (_error) { /* private mode: remembered this session */ }
    }
    function syncShelfControls() {
      const sort = doc?.getElementById?.('library-sort');
      if (sort && sort.value !== shelfView.order) sort.value = shelfView.order;
      doc?.querySelectorAll?.('[data-library-layout]')?.forEach(button => {
        button.setAttribute('aria-pressed', String(button.dataset.libraryLayout === shelfView.layout));
      });
    }

    /* Every Library action that waits on the server says so on the control
       that started it. Node tests run this module with no window, so the
       task simply runs there. */
    const trackWork = (task, options) => Helpers.trackWork(task, options);

    function cardControl(action, worldId) {
      const id = typeof CSS !== 'undefined' && CSS.escape
        ? CSS.escape(String(worldId)) : String(worldId).replace(/"/g, '\\"');
      return elements.archiveGrid?.querySelector?.(
        `[data-ui-action="${action}"][data-world-id="${id}"]`) || null;
    }

    function escapeHtml(value) {
      return formatting.escapeHtml(value);
    }

    function formatBytes(bytes) {
      return formatting.bytes(bytes);
    }

    function formatExpiry(entry) {
      return formatting.expiry(entry);
    }

    function trashElements() {
      return {
        list: doc?.getElementById('trash-list'),
        status: doc?.getElementById('trash-status'),
        policy: doc?.getElementById('trash-policy'),
        warning: doc?.getElementById('trash-warning'),
        empty: doc?.getElementById('btn-trash-empty'),
        refresh: doc?.getElementById('btn-trash-refresh'),
        count: doc?.getElementById('trash-count'),
        section: doc?.getElementById('trash-section'),
      };
    }

    /* A trash row names what kind of project it held, not its status key. */
    const TRASH_KINDS = Object.freeze({
      completed: 'Saved world',
      generating: 'Unfinished generation',
      interrupted: 'Interrupted generation',
      failed: 'Failed generation',
      incomplete: 'Incomplete project',
      cancelled: 'Cancelled generation',
      editing: 'Interrupted rebuild',
    });
    const trashKind = status => t(TRASH_KINDS[status] || 'Project');

    function renderQuickstartCard() {
      const card = doc?.getElementById('quickstart-card');
      if (!card) return;
      card.hidden = Boolean(state.savedWorlds?.length);
    }

    /* A failed run keeps what went wrong in its checkpoint, so the card can
       still say it after CartoVox restarts. */
    function failureSentence(failure) {
      // The checkpoint's messages, said in the reader's language (world/jobs.py).
      const said = name => globalThis.AtlasInterfaceLanguage?.say?.(failure.i18n?.[name], failure[name] || '')
        ?? String(failure[name] || '');
      const stage = said('stage').replace(/…$/, '').trim();
      const error = said('error');
      return (stage ? t('It stopped during “{stage}”: {error}', { stage, error })
        : t('It stopped: {error}', { error }))
        + (failure.advice ? ` ${said('advice')}` : '');
    }

    function statusLabelFor(w) {
      if (updates.current === w.id) {
        return updates.recovering ? t('Rebuilding saved world')
          : updates.running ? t('Updating to {version}', { version: updates.running }) : t('Updating to this version');
      }
      return w.project_status === 'generating'
        ? t('Generation in progress')
        : w.project_status === 'editing' ? t('Rebuilding edits')
        : w.project_status === 'interrupted' ? t('Generation interrupted')
        : w.project_status === 'failed' ? t('Generation failed')
        : w.project_status === 'cancelled' ? t('Generation cancelled')
        : w.project_status === 'incomplete' ? t('Incomplete project')
        : t('Saved');
    }

    /* A date in the device's own clock, so a shelf of worlds reads in order,
       written as the interface language writes dates. */
    function when(stamp) {
      return formatting.dateText(stamp, { dateStyle: 'medium', timeStyle: 'short' });
    }
    /* Which kind of map a world has, so its card and Continue picture show
       the whole map without cropping discs, flat sheets or regions. */
    function worldShape(w) {
      if (w?.region_world?.shape === 'disc' || w?.region_world?.disc) return 'disc';
      if (w?.region_world) return 'region';
      if (w?.flat_world) return 'flat';
      return 'globe';
    }

    /* Every world is shown by one picture, drawn the same way for globes,
       discs, regions and flat worlds and never from the map look or the
       last view (world/card_picture.py): it fills the card edge to edge, a
       disc whole on a soft backdrop of itself. An author's chosen showcase
       cover is the only thing shown instead. */
    function coverFor(w) {
      const showcase = w.showcase;
      const coverUrl = showcase && design?.imageUrl(w.id, showcase.style?.cover_image);
      const card = !coverUrl && w.card ? cardUrl(w, 720) : '';
      const earlier = earlierPicture(w);
      return {
        showcase,
        shape: worldShape(w),
        book: showcase?.kind === 'book' && design ? design.coverHtml(w.id, showcase, showcase.style) : '',
        thumb: coverUrl || card || earlier,
        fallback: card ? earlier : '',
        // A world saved before the picture existed has it drawn on its
        // first view; the picture it had stands in while it is.
        placeholder: card && !w.card.ready ? earlier : '',
        chosen: Boolean(coverUrl),
      };
    }

    function cardUrl(w, size) {
      return `/api/worlds/${encodeURIComponent(w.id)}/card-picture?size=${size}&v=${encodeURIComponent(String(w.card?.v ?? ''))}`;
    }

    /* The picture a card showed before: shown only while a world's own is
       drawn for the first time, or should it not draw. */
    function earlierPicture(w) {
      const region = w.region_world;
      return region ? region.picture || '' : `/api/worlds/${encodeURIComponent(w.id)}/file/02_biomes.png?caption=0`;
    }

    /* The Continue band's picture: the card's own, drawn larger for the
       band's size, with the card's standing in while it is drawn. */
    function heroCover(w) {
      const cover = coverFor(w);
      if (cover.book || cover.chosen || !w.card) return cover;
      const wide = (globalThis.innerWidth || 0) * (globalThis.devicePixelRatio || 1) > 3000;
      return {
        ...cover,
        thumb: cardUrl(w, wide ? 2560 : 1600),
        fallback: cover.placeholder ? earlierPicture(w) : cover.thumb,
        placeholder: cover.placeholder || cover.thumb,
      };
    }

    function missingCover() {
      return `<span class="card-media-missing">${escapeHtml(t('No picture'))}</span>`;
    }

    /* The card picture at the smallest drawn width that still fills `width`
       CSS pixels at this screen's density, never larger than asked for:
       a 255 px card on a 1x screen takes the 360 picture, not the 720. Any
       other picture is returned as it is. */
    function fittedPicture(url, width) {
      const match = /\/card-picture\?size=(\d+)/.exec(url || '');
      if (!match || !(width > 0)) return url;
      const asked = Number(match[1]);
      const needed = width * (globalThis.devicePixelRatio || 1);
      const size = CARD_PICTURE_SIZES.find(each => each >= needed && each <= asked) || asked;
      return size === asked ? url : url.replace(`/card-picture?size=${asked}`, `/card-picture?size=${size}`);
    }

    function placeholderStyle(url) {
      return `url('${encodeURI(url)}')`;
    }

    /* A shelf card's picture waits in data-src until the card is near the
       shelf's visible edge (watchPicture), then is asked for at the card's
       size. Without IntersectionObserver it loads as before. */
    function coverImage(cover, { eager = false, width = 0 } = {}) {
      if (!cover.thumb) return missingCover();
      const deferred = !eager && typeof globalThis.IntersectionObserver === 'function';
      const shape = cover.shape ? ` data-world-shape="${escapeHtml(cover.shape)}"` : '';
      const behind = cover.placeholder && cover.placeholder !== cover.thumb;
      const placeholder = !behind ? ''
        : deferred ? ` data-placeholder="true" data-placeholder-src="${escapeHtml(cover.placeholder)}"`
          : ` data-placeholder="true" style="background-image: url('${escapeHtml(encodeURI(cover.placeholder))}')"`;
      const source = deferred ? `data-src="${escapeHtml(cover.thumb)}"`
        : `src="${escapeHtml(eager ? fittedPicture(cover.thumb, width) : cover.thumb)}"`;
      return `<img ${source} alt=""${shape}${placeholder}${eager ? '' : ' loading="lazy" decoding="async"'} data-thumb-fallback="${escapeHtml(cover.fallback)}">`;
    }

    function revealPicture(img) {
      const source = img.getAttribute('data-src');
      if (!source) return;
      img.removeAttribute('data-src');
      const behind = img.getAttribute('data-placeholder-src');
      if (behind) {
        img.removeAttribute('data-placeholder-src');
        img.style?.setProperty?.('background-image', placeholderStyle(behind));
      }
      const box = img.closest?.('.card-media')?.getBoundingClientRect?.() || img.getBoundingClientRect?.();
      img.src = fittedPicture(source, box?.width || 0);
    }

    /* The shelf scrolls in its tab's .page pane (overflow: auto): the
       observer watches that pane, so its margin reaches the next row below
       the pane's edge (with the window as root, the pane's own clip would
       hide that row until it scrolled into view). */
    let pictureWatch = null;
    function watchPicture(img) {
      const Observer = globalThis.IntersectionObserver;
      if (typeof Observer !== 'function') return revealPicture(img);
      const root = img.closest?.('.page') || null;
      if (!pictureWatch || pictureWatch.root !== root) {
        pictureWatch?.observer.disconnect();
        pictureWatch = {
          root,
          observer: new Observer(entries => entries.forEach(entry => {
            if (!entry.isIntersecting) return;
            pictureWatch?.observer.unobserve(entry.target);
            revealPicture(entry.target);
          }), { root, rootMargin: CARD_PICTURE_AHEAD }),
        };
      }
      pictureWatch.observer.observe(img);
    }

    function fitPictureAspect(img) {
      if (img?.naturalWidth > 0 && img?.naturalHeight > 0) {
        const aspect = String(img.naturalWidth / img.naturalHeight);
        img.style?.setProperty?.('--picture-aspect', aspect);
        if (img.dataset) img.dataset.pictureSized = 'true';
        // The Continue band gives its picture a column (or, stacked, a
        // height) of the picture's own shape, so no bars stand round it.
        img.closest?.('.library-continue')?.style?.setProperty?.('--continue-aspect', aspect);
      }
    }

    function wireThumbFallbacks(rootNode) {
      // Size whole-map pictures to their exact natural aspect ratio inside
      // their container, and stop after one fallback on missing thumbnails.
      rootNode?.querySelectorAll?.('img[data-src]').forEach(watchPicture);
      rootNode?.querySelectorAll?.('img[data-thumb-fallback]')
        .forEach(img => {
          // Drawn: the placeholder behind it goes (a disc's transparent
          // corners would show the card's picture through them).
          const drawn = () => {
            fitPictureAspect(img);
            if (img.dataset?.placeholder) {
              img.style?.removeProperty?.('background-image');
              delete img.dataset.placeholder;
            }
          };
          img.addEventListener?.('load', drawn);
          if (img.complete && img.naturalWidth > 0) drawn();
          img.addEventListener('error', () => {
            const fallback = img.getAttribute('data-thumb-fallback');
            img.removeAttribute('data-thumb-fallback');
            if (fallback && img.getAttribute('src') !== fallback) {
              img.style?.removeProperty?.('--picture-aspect');
              img.closest?.('.library-continue')?.style?.removeProperty?.('--continue-aspect');
              if (img.dataset) delete img.dataset.pictureSized;
              img.src = fallback;
              return;
            }
            img.outerHTML = missingCover();
          }, { once: false });
        });
    }

    /* A region or disc world whose own map is being built now: its globe
       is saved, so it reads as ready, but there is no map to show yet. */
    function mapBuilding(w) {
      return Boolean(w?.region_world) && Boolean(state.activeJobId) && state.activeJobId === w.id;
    }

    /* A region or disc world with no map of its own yet: building now, or
       never built (a build stopped before its first picture). */
    function mapUnbuilt(w) {
      const region = w?.region_world;
      return Boolean(region) && (mapBuilding(w) || (!region.built && !region.picture));
    }

    /* The world a returning author most likely wants back: the one they last
       had open, else the one most recently saved. A run still generating has
       nothing to resume yet, nor has a disc or region whose map is still
       being built: it waits on its card, saying so. */
    function lastWorldId() {
      if (state.activeWorldId) return state.activeWorldId;
      try {
        const saved = globalThis.localStorage?.getItem?.('fantasymap.activeWorldId');
        return saved && (globalThis.AtlasWorldFolder?.current(saved) || saved);
      } catch (_) { return null; }
    }

    function continueWorld(worlds) {
      const usable = (worlds || []).filter(w => !isPending(w) && w.ready && !w.archived && !mapUnbuilt(w));
      if (!usable.length) return null;
      const wanted = lastWorldId();
      if (wanted && !worlds.some(world => world.id === wanted)) return null;
      // A previous version an update kept is never what to resume unless
      // the author opened it last.
      const current = usable.filter(w => !w.kept_version);
      return usable.find(w => w.id === wanted)
        || (current.length ? current : usable).slice()
          .sort((a, b) => lastActivity(b) - lastActivity(a))[0];
    }

    /* A world's recorded builds (world.json), and how one is said. */
    const recordedBuilds = world => (Array.isArray(world.builds) ? world.builds : [])
      .filter(row => Helpers.BUILD_KINDS[row?.kind] && Number(row.seconds) > 0);
    const buildTier = row => (Helpers.BUILD_TIERS[row.tier] ? t(Helpers.BUILD_TIERS[row.tier]) : '');
    const BUILT_IN = Helpers.BUILT_IN;

    /* What a world's region and continent maps take on disk, each said when
       it has any, with the whole world's size (those maps included). */
    function mapDisk(world) {
      const disk = world.map_disk;
      // The breakdown belongs in Details. Sorting by size also brings the
      // total out beside each world so the shelf order can be read.
      if (!disk) return [];
      const tip = escapeHtml(t('{size} on disk in all, these maps included', { size: formatBytes(disk.world) }));
      return [
        disk.regions > 0 ? `<span data-tip="${tip}">${escapeHtml(t('Region maps {size}', { size: formatBytes(disk.regions) }))}</span>` : '',
        disk.continents > 0 ? `<span data-tip="${tip}">${escapeHtml(t('Continent maps {size}', { size: formatBytes(disk.continents) }))}</span>` : '',
      ];
    }

    /* What the island counts count, said beside them: "1 island over
       40,000 km² · 13 over 8,000 km²". The Library once said "1 island" of
       a world whose landmass table listed thirteen; both were right, at two
       sizes nobody was told (world/analysis.py). */
    function islandCounts(stats, number, unit) {
      const finite = value => value !== null && value !== undefined && Number.isFinite(Number(value));
      if (!finite(stats.island_count)) return '';
      const islands = Number(stats.island_count);
      const listed = finite(stats.listed_island_count) ? Number(stats.listed_island_count) : null;
      if (!islands && !listed) return '';
      const area = unit('area-km2', finite(stats.island_min_area_km2) ? stats.island_min_area_km2 : 40000, 0)
        || '40,000 km²';
      const counted = islands === 1 ? t('{count} island over {area}', { count: number(islands), area })
        : t('{count} islands over {area}', { count: number(islands), area });
      if (listed === null || listed <= islands) return counted;
      const smallest = unit('area-km2', finite(stats.listed_min_area_km2) ? stats.listed_min_area_km2 : 8000, 0)
        || '8,000 km²';
      return `${counted} · ${t('{count} over {area}', { count: number(listed), area: smallest })}`;
    }

    /* The Continue readout, in two parts: the measured geography (land,
       continents, highest peak) as figures under the name, and the world's
       record (seed, folder, revisions, builds, when it was made) in the
       details column. A figure the summary lacks is left out rather than
       shown as a dash. The design brief is not repeated here: the world's
       overview says it whole, beside what the build made of it. */
    /* A region world's region in words (shared-helpers.js regionFacts). */
    function regionSaid(facts) {
      return Helpers.regionFacts(facts, {
        say: t,
        number: countText,
        unit: (kind, value, digits) => (typeof context.displayUnit === 'function'
          ? context.displayUnit(kind, value, digits) : String(value)),
      });
    }

    function continueFacts(world) {
      const system = world.flat_world?.ring_system;
      const totals = system?.totals;
      const stats = system ? (totals ? {
        total_land_mkm2: totals.land_area_km2 / 1e6,
        land_fraction_pct: totals.world_area_km2 ? 100 * totals.land_area_km2 / totals.world_area_km2 : null,
        continent_count: totals.continents, island_count: totals.islands,
        highest_peak_m: totals.highest_peak_m,
      } : {}) : world.stats || {};
      const number = countText;
      const unit = (kind, value, digits) => (typeof context.displayUnit === 'function'
        ? context.displayUnit(kind, value, digits) : '');
      const finite = value => value !== null && value !== undefined && Number.isFinite(Number(value));
      // The terms are catalog messages, said as the lists are drawn. A
      // figure may carry a note in small print: what its count counts.
      const figures = [];
      if (world.region_world) {
        // A region world's figures are its region's: its area, places, realm
        // and year, never the host planet's continents (world/region_worlds.py).
        for (const [term, value] of regionSaid(world.region_world.facts).rows) {
          // Said in words, a row each, rather than as one large figure.
          figures.push([term, value, '', value.length > 16]);
        }
      } else if (finite(stats.total_land_mkm2)) {
        // The share goes in the small print: beside the area it wrapped
        // onto a line of its own ("· 30%") in the figure's column.
        const share = finite(stats.land_fraction_pct)
          ? t('{share} of the surface', { share: `${Math.round(Number(stats.land_fraction_pct))}%` }) : '';
        const area = unit('million-area-km2', stats.total_land_mkm2, 2);
        if (area) figures.push(['Land', area, share]);
      }
      if (!world.region_world && finite(stats.continent_count)) {
        figures.push(['Continents', number(Number(stats.continent_count)), islandCounts(stats, number, unit)]);
      }
      if (!world.region_world && finite(stats.highest_peak_m)) {
        const peak = unit('length-m', stats.highest_peak_m, 0);
        if (peak) figures.push(['Highest peak', peak, '']);
      }
      const rows = [];
      if (system) rows.push([system.planet ? 'Planet + ring' : 'Ring system', ringNames(world).join(', ')]);
      const unknown = t('Not recorded');
      const version = stamp => stamp?.release || stamp?.app_version || unknown;
      rows.push(['Created', formatting.dateText(world.created_at) || unknown],
        ['Created with', version(world.manifest?.created_with)],
        ['Last saved', when(world.updated_at) || unknown],
        ['Last built with', version(world.last_built_with)]);
      const reason = updateReason(world);
      if (reason) rows.push(['Review update', reason]);
      rows.push(['Seed', finite(world.seed) ? `#${world.seed}` : unknown]);
      // The folder it is saved in, named for it; Show folder opens it.
      if (world.id) rows.push(['Folder', world.id]);
      if (finite(world.revision_count) && Number(world.revision_count) > 1) {
        rows.push(['Revisions', number(Number(world.revision_count))]);
      }
      // How long its builds took, newest first; a world from before the
      // record began has none. Its missing history is labelled explicitly.
      const buildRows = [];
      const builds = recordedBuilds(world);
      if (builds.length) {
        const [last, ...earlier] = builds;
        // One phrase per build, as the card says it ("Rebuilt locally in
        // 3m 10s"), not "New build · Quick · 1m 25s".
        const said = row => t(BUILT_IN[row.kind] || 'Built in {time}', { time: formatting.duration(row.seconds) });
        buildRows.push(['Last build', [said(last), world.region_world ? '' : buildTier(last)]
          .filter(Boolean).join(' · ')]);
        if (earlier.length) {
          buildRows.push(['Earlier builds', earlier.map(said).join('\n')]);
        }
      }
      if (world.fit_memory) {
        const fit = formatting.fitMemoryText(world.fit_memory, t);
        if (fit) buildRows.push(['Fit to my memory', fit]);
      }
      if (!builds.length) buildRows.push(['Last build', unknown]);
      const figure = ([term, value, note, words]) => `<div class="library-continue-figure${note ? ' has-note' : ''}${words ? ' is-words' : ''}">`
        + `<dt>${escapeHtml(t(term))}</dt><dd>${escapeHtml(value)}`
        + `${note ? `<small class="library-continue-figure-note">${escapeHtml(note)}</small>` : ''}</dd></div>`;
      const record = entries => entries.map(([term, value]) =>
        `<dt>${escapeHtml(t(term))}</dt><dd>${escapeHtml(value)}</dd>`).join('');
      return {
        figures: figures.map(figure).join(''),
        record: record(rows),
        builds: record(buildRows),
      };
    }

    /* Continue as the title screen says it: the same world, its name, its
       last-saved line, its shape and its picture. Null when there is
       nothing to resume. A globe's map is the planet's own texture (the
       World map's globe asks for the same, frame removed and seams
       closed); a disc, a region or a flat world is its own sheet, never
       wrapped round a ball. */
    /* Aspect of the ring's mapped floor: belt width over sheet length. */
    function ringAspect(flat) {
      const [around, across] = Array.isArray(flat?.sheet_km) ? flat.sheet_km.map(Number) : [];
      return flat?.edge === 'ring' && around > 0 && across > 0 ? across / around : 0;
    }

    /* Width over height of the title sheet: a disc is round, a flat world
       follows its sheet, a region its chosen size. */
    function summaryAspect(kind, region, flat) {
      if (kind === 'disc') return 1;
      const sheet = flat?.sheet_km;
      if (Array.isArray(sheet) && Number(sheet[0]) > 0 && Number(sheet[1]) > 0) {
        return Number(sheet[0]) / Number(sheet[1]);
      }
      const width = Number(region?.sheet_km?.[0]);
      const height = Number(region?.sheet_km?.[1]);
      if (width > 0 && height > 0) return width / height;
      return 1;
    }

    function continueSummary() {
      const wanted = lastWorldId();
      if (wanted && !(state.savedWorlds || []).some(world => world.id === wanted)) return {missing:wanted};
      const world = continueWorld(state.savedWorlds);
      if (!world) return null;
      const saved = when(lastActivity(world));
      const file = name => `/api/worlds/${encodeURIComponent(world.id)}/file/${name}`;
      const region = world.region_world;
      const flat = world.flat_world;
      const primary = flat?.ring_system?.primary_ring_id;
      const ringQuery = primary ? `?ring=${encodeURIComponent(primary)}` : '';
      const shape = region ? (region.disc ? 'disc' : 'region') : (flat ? 'flat' : 'globe');
      const system = flat?.ring_system && Array.isArray(flat.ring_system.rings)
        && (flat.ring_system.rings.length >= 2 || flat.ring_system.planet)
        ? {
          ...flat.ring_system,
          planet: flat.ring_system.planet ? {
            ...flat.ring_system.planet,
            sheet: `/api/worlds/${encodeURIComponent(world.id)}/title-picture?size=1600&ring=planet`,
            sheetFallback: file('01_relief.png?globe=1&ring=planet'),
          } : null,
          rings: flat.ring_system.rings.map(r => ({
            ...r,
            sheet: file(`maps/relief.png?ring=${encodeURIComponent(r.id)}`),
            sheetFallback: file(`01_relief.png?ring=${encodeURIComponent(r.id)}`),
          })),
        } : null;
      const systemStill = system
        ? `/api/worlds/${encodeURIComponent(world.id)}/title-picture?size=1600`
        : '';
      return {
        id: world.id,
        name: world.name || world.id,
        saved: saved ? t('Last saved {when}', { when: saved }) : statusLabelFor(world),
        thumbnail: world.card ? cardUrl(world, 720) : earlierPicture(world),
        shape,
        map: shape === 'globe' ? file('01_relief.png?globe=1') : '',
        fallback: shape === 'globe' ? file('02_biomes.png?globe=1') : '',
        sheet: region ? region.picture || '' : (system ? systemStill : (flat ? file('maps/relief.png') + ringQuery : '')),
        sheetFallback: flat ? file('01_relief.png') + ringQuery : '',
        region: Boolean(region),
        // A ringworld is a flat world whose sheet is its belt unrolled, east
        // joined to west: the title screen turns it as a band (title-ring.js),
        // or every ring of a ring system nested round its star (K10b).
        ring: Boolean(flat && flat.edge === 'ring'),
        ringAspect: ringAspect(flat),
        torus: flat?.edge === 'torus' ? (flat.sheet_km?.[1] / flat.sheet_km?.[0] || 0.5) : 0,
        // The sheet's own kilometres, and the region a disc or region world
        // flies over, so the title screen can open Explore on that ground.
        discRim: region?.picture_rim_share || 1,
        tileOffsets: flat?.tile_offsets,
        ringSystem: system || flat?.ring_system || null,
        sheetKm: Array.isArray(flat?.sheet_km) ? flat.sheet_km.map(Number) : null,
        regionId: region?.region ? String(region.region) : '',
        regionLevel: region?.level ? String(region.level) : '',
        aspect: summaryAspect(shape, region, flat),
      };
    }

    /* The Library's secondary actions (Scenes, Tabletop, Map gallery, Import
       project backup) sit below Continue when there is a world to continue, and on
       the shelf's heading otherwise. They are moved, never copied: their ids
       and listeners stay with them. */
    function libraryActions() { return doc?.getElementById?.('library-actions') || null; }
    function renderContinue(worlds) {
      const section = doc?.getElementById?.('library-continue');
      if (!section) return;
      const world = continueWorld(worlds);
      if (!world) {
        section.hidden = true;
        section.innerHTML = '';
        return;
      }
      const cover = heroCover(world);
      const worldId = escapeHtml(world.id);
      const name = escapeHtml(world.name || world.id);
      const saved = when(lastActivity(world));
      // The launch's quiet reopen is not the author's open: the world chip
      // stays empty until they choose it (app-library.js), and so does this.
      const openNow = state.activeWorldId === world.id && state.quietWorldId !== world.id;
      section.classList?.toggle?.('book-cover', Boolean(cover.book));
      // Drawn again under the keyboard (pressing Resume does): the same
      // button of the new card keeps the focus.
      const held = [...(section.querySelectorAll?.('button') || [])].indexOf(doc.activeElement);
      section.innerHTML = `
        <button type="button" class="library-continue-media${cover.book ? ' has-book-cover' : ''}"
                data-world-shape="${escapeHtml(cover.shape || 'globe')}"
                aria-label="${escapeHtml(t('Resume {name}', { name: world.name || '' }))}" tabindex="-1"
                data-tip="Open this saved world in the World workspace." data-ui-action="open-world" data-world-id="${worldId}">
          ${cover.book || coverImage(cover, { eager: true })}
        </button>
        <div class="library-continue-body">
          <div class="library-continue-lead">
            <span class="eyebrow">${escapeHtml(t('Last opened world'))}</span>
            <h2 id="library-continue-name">${name}</h2>
            <p class="library-continue-when">${openNow ? `${escapeHtml(t('Open now'))} · ` : ''}${saved ? escapeHtml(t('Last saved {when}', { when: saved })) : escapeHtml(statusLabelFor(world))}</p>
          </div>
          <div class="library-continue-actions">
            <button type="button" class="btn btn-primary" data-tip="Open this saved world in the World workspace." data-ui-action="open-world" data-world-id="${worldId}">${escapeHtml(t('Resume'))}</button>
            <button type="button" class="btn btn-ghost" data-tip="${escapeHtml(t('Check dates, versions and stored copies of this world.'))}" data-world-details="${worldId}" aria-controls="library-details">${escapeHtml(t('Details'))}</button>
          </div>
        </div>`;
      section.hidden = false;
      if (held >= 0) section.querySelectorAll('button')[held]?.focus?.({ preventScroll: true });
      wireThumbFallbacks(section);
    }

    function updateReason(world) {
      const offer = world.version_update;
      if (!offer) return '';
      if (!offer.available) return say(offer.i18n?.reason, offer.reason) || t('This world cannot be updated yet');
      return updates.current ? t('Another world is updating.') : '';
    }

    function updateButton(world, menu = false) {
      if (!world.version_update || isPending(world)) return '';
      const reason = updateReason(world);
      const version = menu && reason
        ? `<small>${escapeHtml(t('Made with {version}', {version: t(world.version_update.made_with)}))} · ${escapeHtml(reason)}</small>`
        : '';
      // In a card's More menu it wears an icon like its neighbours (the
      // one the shelf's Update all uses); on a button row it is words.
      const label = menu
        ? `<svg class="icon" aria-hidden="true"><use href="#i-rotate"/></svg><span>${escapeHtml(t('Review update'))}${version}</span>`
        : escapeHtml(t('Review update'));
      return `<button ${menu ? 'role="menuitem" tabindex="-1" ' : ''}type="button" class="btn btn-ghost" data-tip="${escapeHtml(t('Review the update plan before rebuilding this world with the current version.'))}" data-ui-action="update-world-version" data-world-id="${escapeHtml(world.id)}"${reason ? ' disabled' : ''}>${label}</button>`;
    }

    const drawer = () => doc?.getElementById?.('library-details');
    let detailSource = null;
    function closeDetails(focus = true) {
      const panel = drawer();
      if (!panel || panel.hidden) return false;
      const row = cardControl('open-world', panel.dataset.worldId);
      panel.hidden = true;
      panel.replaceChildren();
      delete panel.dataset.worldId;
      if (focus) (detailSource?.isConnected ? detailSource : row)?.focus({ preventScroll: true });
      detailSource = null;
      return true;
    }

    function showDetails(id, source) {
      const panel = drawer();
      const world = state.savedWorlds.find(row => row.id === id);
      if (!panel || !world) return closeDetails(false);
      if (source) detailSource = source;
      const facts = continueFacts(world);
      const link = row => `<button class="text-btn" type="button" data-tip="${escapeHtml(t('Check dates, versions and stored copies of this world.'))}" data-world-details="${escapeHtml(row.id)}">${escapeHtml(row.name || row.id)} ↗</button>`;
      const copies = state.savedWorlds.filter(row => row.kept_version?.world_id === id);
      const parent = state.savedWorlds.find(row => row.id === world.kept_version?.world_id);
      const storage = [world.disk_bytes ? escapeHtml(t('{size} on disk', {size: formatBytes(world.disk_bytes)})) : '', ...mapDisk(world)].filter(Boolean);
      const system = world.flat_world?.ring_system;
      const ringFacts = [system?.planet, ...(system?.rings || [])].filter(Boolean).map(ring => {
        const info = ring.built ? [t(Number(ring.continents) === 1 ? '{count} continent' : '{count} continents', {count:countText(ring.continents)}), t('Landmasses'), countText(ring.landmasses), context.displayUnit('million-area-km2', ring.land_area_km2 / 1e6, 2)].join(' · ') : t('Land not solved yet');
        return `<p class="card-ring-facts">${escapeHtml(ring.name || ring.id)} · ${escapeHtml(info)}</p>`;
      }).join('');
      const worldId = escapeHtml(world.id);
      const art = heroCover({...world, showcase: null});
      const prior = panel.dataset.worldId === id && panel.querySelector('details');
      panel.dataset.worldId = id;
      panel.hidden = false;
      // The panel's picture at the panel's width: on a 1x screen that is
      // the card's own, already fetched, not the Continue band's 1600.
      const artWidth = panel.clientWidth || 0;
      panel.innerHTML = `
        <header><span class="eyebrow">${escapeHtml(t('Library'))} / ${escapeHtml(t('World details'))}</span>
          <button type="button" class="icon-btn" aria-label="${escapeHtml(t('Close'))}" data-tip="${escapeHtml(t('Return to the list of worlds.'))}" data-close-details>×</button></header>
        <h2 id="library-detail-name">${escapeHtml(world.name || id)}</h2>
        ${coverImage(art, {eager: true, width: artWidth})}
        ${facts.figures ? `<dl class="library-continue-figures">${facts.figures}</dl>` : ''}
        ${ringFacts}<dl class="library-continue-facts">${facts.record}
          ${copies.map(copy => `<dt>${escapeHtml(t('Previous copy'))}</dt><dd>${link(copy)}</dd>`).join('')}
          ${world.kept_version ? `<dt>${escapeHtml(t('Original world'))}</dt><dd>${parent ? link(parent) : escapeHtml(world.kept_version.name || t('Not recorded'))}</dd>` : ''}
        </dl>
        <details class="library-build-history"${prior?.open ? ' open' : ''}>
          <summary>${escapeHtml(t('Build history and storage'))}</summary>
          <dl class="library-build-facts">${facts.builds}</dl>
          <p>${storage.join(' · ')}</p>
          <button type="button" class="text-btn" data-ui-action="show-world-folder" data-tip="${escapeHtml(t('Open the folder containing this world’s files.'))}" data-world-id="${worldId}">${escapeHtml(t('Show folder'))}</button>
        </details>
        <div class="btn-row">
          <button type="button" class="btn btn-primary" data-ui-action="open-world" data-tip="Open this saved world in the World workspace." data-world-id="${worldId}">${escapeHtml(t('Open world'))}</button>
          ${updateButton(world)}
          <button type="button" class="btn btn-ghost" data-ui-action="rename-world" data-tip="${escapeHtml(t('Change the name shown in the Library and on the map.'))}" data-world-id="${worldId}">${escapeHtml(t('Rename'))}</button>
        </div>`;
      wireThumbFallbacks(panel);
      if (!prior) panel.scrollTop = 0;
      if (source) panel.querySelector('[data-close-details]').focus({preventScroll:true});
    }

    // Read the other libraries on demand. A slow gallery or a missing
    // catalogue must never hold up the shelf or masquerade as zero saves.
    async function shelfRows(url, key, options) {
      const response = await request(url, options);
      if (!response.ok) throw new Error(response.status);
      return (await response.json())[key];
    }

    async function savedCounts() {
      const count = async (name, rows) => {
        const node = doc.getElementById(`library-${name}-count`);
        node.textContent = '…';
        try { node.textContent = `(${countText((await rows).length)})`; }
        catch { node.textContent = t('Unavailable'); }
      };
      await Promise.all([
        count('gallery', shelfRows('/api/gallery', 'items')),
        count('series', shelfRows('/api/series', 'series')),
        count('drawings', shelfRows('/api/drawing-drafts', 'drafts', {
          method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({action:'list'}),
        })),
      ]);
    }

    function studios(panel) {
      // Each studio's name opens it as its own button on the bar did: the
      // tabletop through its scene chooser (tabletop-launch.js).
      const kinds = [
        ['scene', 'Scene Studio', '/scene-studio.html', 'i-wc-territory', 'Set up a blank scene in feet or metres, or bring a map image of your own.'],
        ['city', 'City builder', '/city-builder.html', 'i-sc-settlement', 'The city builder grows streets, plots and buildings on the town’s own ground, rivers and roads. Open the town from the map, or start a blank one.'],
        ['table', 'Tabletop', '/tabletop.html', 'i-dice', 'Choose a saved scene to start or resume a table.'],
      ];
      panel.innerHTML = kinds.map(([key, title, path, icon, tip]) => `<section>
        <h3><button type="button" class="library-studio-open"${key === 'table' ? ' id="library-open-tabletop" data-open-tabletop=""' : ` data-studio-href="${path}"`}
                data-tip="${escapeHtml(t(tip))}"><svg class="icon" aria-hidden="true"><use href="#${icon}"/></svg><span>${escapeHtml(t(title))}</span></button></h3>
        <button type="button" class="btn btn-ghost" data-studio-href="${path}?start=new">${escapeHtml(t('New'))} · ${escapeHtml(t('Standalone'))}</button>
        ${key === 'city' ? `<button type="button" class="btn btn-ghost library-studio-showcase" data-studio-href="${path}?showcase=1"
                data-tip="${escapeHtml(t('Finished example cities: look them over and open a copy to edit'))}"><svg class="icon" aria-hidden="true"><use href="#i-star"/></svg><span>${escapeHtml(t('Showcase'))}</span></button>` : ''}
        <h4>${escapeHtml(t('Recent'))}</h4>
        <div data-recent="${key}">…</div>
      </section>`).join('');
      const scenes = shelfRows('/api/scenes', 'scenes');
      const cities = shelfRows('/api/cities?recent=1', 'cities');
      kinds.forEach(async ([key, , path]) => {
        const node = panel.querySelector(`[data-recent="${key}"]`);
        const city = key === 'city';
        const time = row => key === 'table' ? row.table_saved_at : row.modified_at || row.updated_at || row.created_at;
        try {
          const rows = await (city ? cities : scenes);
          const recent = rows.filter(row => key !== 'table' || row.table_saved_at)
            .sort((a, b) => time(b) - time(a)).slice(0, 4);
          node.innerHTML = recent.map(row => {
            const worldId = row.link?.world_id || row.world_id;
            const name = state.savedWorlds.find(world => world.id === worldId)?.name || row.link?.world_name || worldId;
            const query = new URLSearchParams(city ? {city:row.id} : {scene:row.id});
            if (worldId) query.set('world_id', worldId);
            return `<button type="button" class="btn btn-ghost" data-studio-href="${escapeHtml(path + '?' + query)}">
              <strong>${escapeHtml(row.name)}</strong>
              <small>${escapeHtml(name ? t('Linked to {name}', {name}) : t('Standalone'))}</small>
            </button>`;
          }).join('') || `<p class="library-studio-empty">${escapeHtml(t('No recent work'))}</p>`;
        } catch { node.textContent = t('Unavailable'); }
      });
    }

    function onShelfToggle(event) {
      libraryActions()?.querySelector(`[popovertarget="${event.target.id}"]`)
        ?.setAttribute('aria-expanded', String(event.newState === 'open'));
      if (event.newState !== 'open') return;
      showShelfMenu(event.target);
    }

    function showShelfMenu(panel) {
      const anchor = libraryActions().querySelector(`[popovertarget="${panel.id}"]`);
      const rect = anchor.getBoundingClientRect();
      panel.style.left = Math.min(rect.left, doc.defaultView.innerWidth - panel.offsetWidth - 12) + 'px';
      const top = Math.min(rect.bottom + 4, doc.defaultView.innerHeight - 280);
      panel.style.top = top + 'px';
      panel.style.maxHeight = doc.defaultView.innerHeight - top - 12 + 'px';
      if (panel.id === 'library-studios') studios(panel);
      else savedCounts();
    }

    function libraryClick(event) {
      const target = event.target;
      const choice = target.closest('.library-popover button');
      if (choice) {
        choice.closest('.library-popover').hidePopover();
        if (choice.dataset.studioHref) context.openStudio(choice.dataset.studioHref);
      }
      const trigger = target.closest('[data-world-details]');
      if (trigger) {
        const more = trigger.closest('.card-more')?.querySelector('[data-card-more]');
        showDetails(trigger.dataset.worldDetails, more || trigger);
      } else if (target.closest('[data-close-details]')) closeDetails();
      else if (!target.closest('#library-details, [data-ui-action="open-world"], [data-ui-action="open-submap"]')) closeDetails(false);
      const chooser = doc.getElementById('library-chooser');
      if (target.closest('#library-new-world')) {
        if (chooser.querySelector('.home-hero')) chooser.showModal();
        else context.newWorld();
      }
      else if (chooser.open && target.closest('[data-panel-close], .home-start-card:not([data-home-shapes]), .home-shape-item')) chooser.close();
    }

    function onLibraryKey(event) {
      if (event.key === 'Escape' && !event.defaultPrevented && !event.target.closest('.card-more-menu, .library-popover') && closeDetails()) event.preventDefault();
    }

    function arrangeLibrary(worlds) {
      const tab = doc?.getElementById?.('tab-archive');
      const page = tab?.querySelector?.('.page');
      const hero = page?.querySelector?.('.home-hero');
      const head = page?.querySelector?.('.page-head');
      const trash = page?.querySelector?.('.trash-section');
      if (!tab || !page || !hero || !head || !trash) return;
      const returning = (worlds || []).length > 0;
      tab.classList.toggle('is-returning', returning);
      tab.dataset.librarySize = returning ? 'collection' : 'empty';
      hero.classList.toggle('is-compact', returning);
      hero.setAttribute('aria-labelledby', returning ? 'home-start-title' : 'home-heading');
      const chooser = doc.getElementById('library-chooser');
      const welcome = doc.getElementById('library-welcome-actions');
      const start = doc.getElementById('library-new-world');
      const backup = doc.getElementById('btn-import-project');
      if (chooser && welcome && start && backup) {
        if (returning) {
          start.setAttribute('aria-haspopup', 'dialog');
          start.setAttribute('aria-controls', chooser.id);
          if (hero.parentElement !== chooser) chooser.append(hero);
          head.querySelector('.library-head-actions').prepend(start);
          libraryActions().append(backup);
        } else {
          start.removeAttribute('aria-haspopup');
          start.removeAttribute('aria-controls');
          if (chooser.open) chooser.close();
          page.insertBefore(hero, head);
          welcome.append(start, backup);
        }
      }
      const actions = libraryActions();
      const slot = doc?.getElementById?.('library-continue-more');
      const home = returning && slot ? slot : head;
      if (actions && actions.parentElement !== home) home.appendChild(actions);
      tab.classList.toggle('has-continue-actions', home === slot);
    }

    const pageNode = () => doc?.getElementById?.('tab-archive')?.querySelector?.('.page');
    function bookmark(previous) {
      const row = doc.activeElement?.closest?.('.world-card');
      return { ...shelfView, scroll: pageNode().scrollTop, details: drawer().dataset.worldId,
        expanded: Boolean(drawer().querySelector('details')?.open), drawerScroll: drawer().scrollTop,
        row: row?.querySelector('[data-world-id]')?.dataset.worldId || previous?.row };
    }

    function focusCard(id) {
      if (!id) return;
      const index = shelfBuild?.worlds.findIndex(row => row.id === id);
      if (index >= shelfBuild?.built) buildMoreCards(index + LIBRARY_CARD_STEP - shelfBuild.built);
      cardControl('open-world', id)?.focus({preventScroll:true});
    }

    function restore(saved, fromWorld) {
      if (!saved) return focusCard(fromWorld);
      for (const key of Object.keys(shelfView)) shelfView[key] = saved[key];
      doc.getElementById('library-search').value = saved.query;
      doc.getElementById('library-filter').value = saved.filter;
      syncShelfControls();
      renderArchiveGrid(state.savedWorlds);
      if (saved.details) {
        showDetails(saved.details);
        const history = drawer().querySelector('details');
        if (history) history.open = saved.expanded;
        drawer().scrollTop = saved.drawerScroll;
      } else closeDetails(false);
      focusCard(fromWorld || saved.row);
      pageNode().scrollTop = saved.scroll;
    }

    function renderArchiveGrid(worlds) {
      if (!elements.archiveGrid) return;
      // A background refresh can replace the shelf while its More menu is in use.
      const menu = elements.archiveGrid.querySelector?.('.card-more-menu:not([hidden])');
      const menuWorldId = menu?.querySelector('[data-world-id]')?.dataset.worldId;
      const focused = doc?.activeElement;
      const returnTo = focused?.matches?.('.card-media-open') ? focused.dataset.worldId : null;
      const position = returnTo && pageNode().scrollTop;
      const restoreFocus = focused && menu?.parentElement?.contains(focused);
      const allWorlds = worlds || [];
      worlds = selectWorlds(allWorlds, shelfView);
      const tools = doc?.getElementById?.('library-shelf-tools');
      if (tools) tools.hidden = !allWorlds.length;
      const count = doc?.getElementById?.('library-shelf-status');
      if (count) {
        count.textContent = allWorlds.length === 1
          ? t('{shown} of 1 world', { shown: worlds.length })
          : t('{shown} of {count} worlds', { shown: worlds.length, count: allWorlds.length });
      }
      const reset = doc?.getElementById?.('btn-library-reset-view');
      if (reset) reset.hidden = !shelfView.query && shelfView.filter === 'all' && shelfView.order === 'recent';
      if (!allWorlds.length) {
        // The one screen a newcomer reaches before deciding whether any of
        // this is worth their afternoon. The offer belongs here, not only
        // behind Create's third step.
        elements.archiveGrid.innerHTML = `
          <div class="library-example-entry">
            <picture>
              <source media="(min-width: 1521px)" srcset="title/starter-world.webp" width="4096" height="2048">
              <img src="help/world.webp" alt="" width="720" height="270" loading="lazy" decoding="async">
            </picture>
            <div class="library-example-copy">
              <p class="library-example-title">${escapeHtml(t('No worlds yet.'))}</p>
              <p class="library-example-lede">${escapeHtml(t('Curated worlds to build in one click'))}</p>
              <button type="button" class="btn btn-primary" data-open-workspace="discover" data-i18n="Browse Discover"
                      title="${escapeHtml(t('Curated worlds to build in one click'))}">${escapeHtml(t('Browse Discover'))}</button>
            </div>
          </div>
        `;
        return;
      }
      if (!worlds.length) {
        // A shelf that is empty by its nature says what would put a world
        // on it; one emptied by a search says how to undo the search.
        const shelf = !String(shelfView.query || '').trim() && SHELF_EMPTY[shelfView.filter];
        const [said, next] = shelf || ['No worlds match this view.', 'Change your search or choose Reset view above.'];
        elements.archiveGrid.innerHTML = `<div class="empty-state"><p>${escapeHtml(t(said))}</p>`
          + `<p class="side-note">${escapeHtml(t(next))}</p></div>`;
        return;
      }

      elements.archiveGrid.classList?.toggle?.('is-list', shelfView.layout === 'list');
      // Headings by when, in the list while it is in time order and spans
      // more than one band; a shelf all saved today needs no "Today" over
      // it. Cards go without: a heading over one card left the rest of its
      // row empty.
      const stampOf = shelfView.order === 'created' ? w => Number(w.created_at) || 0 : lastActivity;
      const now = Date.now();
      const bands = ['name', 'size'].includes(shelfView.order) || shelfView.layout !== 'list' ? []
        : worlds.map(w => whenBand(stampOf(w), now));
      const banded = shelfView.layout === 'list' && new Set(bands).size > 1;
      // The newest generation wears a stamp, but only while it is the newest
      // the shelf has held: deleting it must not pass the stamp to an older
      // world.
      let newestCreated = Math.max(0, ...allWorlds
        .filter(w => !isPending(w))
        .map(w => Number(w.created_at) || 0));
      if (newestCreated < newestSeen()) newestCreated = 0;
      else rememberNewest(newestCreated);
      const cardHtml = (w, index) => {
        // A first build has measured nothing yet, whatever a cache holds.
        const stats = w.project_status === 'generating' ? {} : (w.stats || {});
        const isNewest = newestCreated > 0 && Number(w.created_at) === newestCreated;
        const worldId = escapeHtml(w.id);
        const cover = coverFor(w);
        const showcase = cover.showcase;
        const building = !isPending(w) && mapBuilding(w);
        const pending = isPending(w) || building;
        const statusLabel = building
          ? (w.region_world.disc ? t('Building the disc map') : t('Building the region map'))
          : statusLabelFor(w);
        const saved = when(lastActivity(w));
        const continents = Number(stats.continent_count);
        // A region world's card describes its region, never its hidden host
        // planet's continents and land (world/region_worlds.py). A ring
        // system's card answers for all its rings (world/ring_system.py
        // library_summary), not only the primary one.
        const region = w.region_world ? regionSaid(w.region_world.facts) : null;
        const ringSystem = w.flat_world?.ring_system || null;
        const ringTotals = ringSystem?.totals || null;
        const sheetLabel = w.flat_world?.mapped_stretch ? 'Ringworld · mapped stretch {width} × {height} km'
          : { ring: 'Ringworld · {width} × {height} km', torus: 'Doughnut planet · {width} × {height} km' }[w.flat_world?.edge]
            || 'Flat world · {width} × {height} km';
        const planetFigures = !w.region_world && !ringSystem;
        const ringNameList = (ringSystem?.ring_names || []).join(', ');
        const ringCount = (count, singular, plural) => String(count) === '1' ? t(singular, { count: countText(count) })
          : t(plural, { count: countText(count) });
        const ringLand = value => context.displayUnit('million-area-km2', value, 2);
        const ringBodies = ringSystem
          ? (ringSystem.planet ? [ringSystem.planet, ...(ringSystem.rings || [])] : (ringSystem.rings || []))
          : [];
        // The measured figures are the card's small print: who the world is
        // comes first, then when it was last touched, then these.
        const totalBytes = Number(w.map_disk?.world || w.disk_bytes) || 0;
        const totalDisk = totalBytes > 0
          ? `<span>${escapeHtml(t('{size} on disk', { size: formatBytes(totalBytes) }))}</span>` : '';
        const sortedBySize = shelfView.order === 'size';
        const details = [
          w.real_earth ? `<span>${escapeHtml(w.real_earth === 'observed' ? t('Observed Earth') : t('Simulated Earth'))}</span>` : '',
          // A disc world says it is a disc (world/disc_worlds.py), not a region.
          w.region_world ? `<span class="card-region">${escapeHtml(w.region_world.disc
            ? t('Disc world · {size} km across', { size: localeNumber(Number(w.region_world.disc.diameter_km || 0)) })
            : t('Region · {size}', { size: w.region_world.size }))}</span>` : '',
          // A flat world (experimental) says it is a sheet (world/flat_library.py).
          ringSystem ? `<span class="card-region">${escapeHtml((ringSystem.planet ? t('Planet + ring') : t('Ring system · {count} rings', {
            count: localeNumber(Number(ringSystem.ring_count || 0)),
          })) + (ringNameList ? `: ${ringNameList}` : ''))}</span>`
            : w.flat_world?.sheet_km ? `<span class="card-region">${escapeHtml(t(sheetLabel, {
              width: localeNumber(Number(w.flat_world.sheet_km[0] || 0)),
              height: localeNumber(Number(w.flat_world.sheet_km[1] || 0)) }))}</span>` : '',
          // A ring system's totals across its rings: land, continents, the
          // peoples and places if it has them, and how many biomes.
          ringTotals
            ? `<span title="${escapeHtml(t('Land area'))}">${escapeHtml(ringLand(ringTotals.land_area_km2 / 1e6))}</span>` : '',
          ringTotals
            ? `<span>${escapeHtml(ringCount(Number(ringTotals.continents), '{count} continent', '{count} continents'))}</span>` : '',
          ringTotals?.peoples != null
            ? `<span>${escapeHtml(t('{peoples} peoples · {nations} nations · {cities} cities', {
              peoples: localeNumber(Number(ringTotals.peoples) || 0),
              nations: localeNumber(Number(ringTotals.nations) || 0),
              cities: localeNumber(Number(ringTotals.cities) || 0),
            }))}</span>` : '',
          ringTotals ? `<span>${escapeHtml(t('Landmasses'))} · ${escapeHtml(countText(ringTotals.landmasses))}</span>` : '',
          ringSystem && !ringTotals ? `<span>${escapeHtml(t('Continents and land not solved yet'))}</span>` : '',
          ringTotals && Number(ringTotals.biomes) > 0
            ? `<span>${escapeHtml(t('{count} biomes', { count: localeNumber(Number(ringTotals.biomes)) }))}</span>` : '',
          // Its region is built again as it opens (continent-maps.js openHome).
          w.region_world?.status === 'rebuild_needed' && !pending
            ? `<span class="card-made-with" data-tip="${escapeHtml(t('Its region map is built again from the saved world when you open it.'))}">${escapeHtml(t('Region rebuild needed'))}</span>` : '',
          ...(region?.card || []).map(line => `<span class="card-region-fact">${escapeHtml(line)}</span>`),
          sortedBySize ? totalDisk : '',
          w.seed === null || w.seed === undefined ? ''
            : `<span title="${escapeHtml(t('Seed'))}">#${escapeHtml(w.seed)}</span>`,
          planetFigures && stats.continent_count != null && Number.isFinite(continents)
            ? `<span>${escapeHtml(continents === 1 ? t('{count} continent', { count: countText(stats.continent_count) })
              : t('{count} continents', { count: countText(stats.continent_count) }))}</span>` : '',
          planetFigures && stats.total_land_mkm2 != null
            ? `<span title="${escapeHtml(t('Land area'))}">${escapeHtml(context.displayUnit('million-area-km2', stats.total_land_mkm2, 2))}</span>` : '',
          // A world still being built says so, not "0 continents · 0 M km²".
          planetFigures && (stats.continent_count == null || stats.total_land_mkm2 == null)
            ? `<span class="card-unsolved">${escapeHtml(stats.continent_count == null && stats.total_land_mkm2 == null
              ? t('Continents and land not solved yet')
              : stats.continent_count == null ? t('Continents not solved yet') : t('Land not solved yet'))}</span>` : '',
          // Which build made it, when that is not this one; and whose
          // previous version a kept copy is (world/version_update.py).
          w.version_update && !pending
            ? `<span class="card-made-with" data-tip="${escapeHtml(say(w.version_update.i18n?.reason, w.version_update.reason || t("This version's generator may move its continents.")))}">${escapeHtml(t('Made with {version}', { version: t(w.version_update.made_with) }))} ${escapeHtml(updateReason(w))}</span>` : '',
          w.kept_version
            ? `<span class="card-made-with" data-tip="${escapeHtml(t('Kept as it was when {name} was updated to {version}.', { name: w.kept_version.name || t('its world'), version: w.kept_version.updated_to || t('a newer version') }))}">${escapeHtml(t('Previous version'))}</span>` : '',
        ].filter(Boolean);

        const recovery = w.rebuild_recovery;
        const unfinishedMessage = recovery?.reason || (w.project_status === 'failed' && w.last_failure?.error
          ? failureSentence(w.last_failure) : t('The saved outputs could not be verified as a finished world.'));
        const inMenu = shelfView.layout === 'cards';
        const secondary = `${(w.submaps || []).slice(0, 3).map(map => `<button ${inMenu ? 'role="menuitem" tabindex="-1" ' : ''}class="btn btn-ghost" data-tip="Open this saved world on this closer map." data-ui-action="open-submap" data-world-id="${worldId}" data-submap-kind="${escapeHtml(map.kind)}" data-submap-id="${escapeHtml(map.id)}" data-submap-level="${escapeHtml(map.level || '')}" aria-label="${escapeHtml(t('Open the closer map {name}', { name: map.name || t(map.kind === 'region' ? 'Region' : 'Continent') }))}">${inMenu ? '<svg class="icon" aria-hidden="true"><use href="#i-map"/></svg>' : ''}<span>${escapeHtml(t('Open {name}', { name: map.name || t(map.kind === 'region' ? 'Region' : 'Continent') }))}</span></button>`).join('')}
                ${pending ? '' : updateButton(w, inMenu)}`;
        const heading = banded && (index === 0 || bands[index - 1] !== bands[index])
          ? `<h3 class="library-when">${escapeHtml(t(bands[index]))}</h3>` : '';
        return `${heading}
          <article class="world-card${pending ? ' world-card-pending' : ''}">
            <div class="card-media${showcase?.kind === 'book' ? ' has-book-cover' : ''}" data-world-shape="${escapeHtml(cover.shape || 'globe')}">
              ${pending ? `<div class="world-card-progress">${building || w.project_status === 'generating' || w.project_status === 'editing' ? '<span class="spinner"></span>' : ''}<strong>${escapeHtml(statusLabel)}</strong><span>${building || w.project_status === 'generating' ? '' : w.project_status === 'editing' ? escapeHtml(t('Its maps update when the rebuild finishes.')) : escapeHtml(unfinishedMessage)}</span></div>`
                : `<button class="card-media-open" type="button"
                           data-world-shape="${escapeHtml(cover.shape || 'globe')}"
                           aria-label="${escapeHtml(t('Open {name}', { name: w.name }))}"
                           data-tip="Open this saved world in the World workspace." data-ui-action="open-world" data-world-id="${worldId}">
                     ${cover.book || coverImage(cover)}
                   </button>`}
              ${pending ? '' : `<button class="card-fav ${w.is_favorite ? 'starred' : ''}"
                      title="${escapeHtml(w.is_favorite ? t('Remove this world from your favourites.') : t('Add this world to your favourites so it is easy to find in the Library.'))}"
                      aria-label="${escapeHtml(w.is_favorite ? t('Remove from favourites') : t('Add to favourites'))}"
                      data-ui-action="favorite-world" data-world-id="${worldId}" data-favorite="${!w.is_favorite}">
                <svg class="icon"><use href="#i-star"/></svg>
              </button>`}
            </div>
            <div class="card-body">
              <div class="card-title-row">
                <h3 class="card-title">${escapeHtml(w.name)}${isNewest ? ` <span class="card-new">${escapeHtml(t('New'))}</span>` : ''}</h3>
              </div>
              <p class="card-activity"><span class="card-status">${escapeHtml(statusLabel)}</span>${saved && !pending ? ` · <time>${escapeHtml(saved)}</time>` : ''}</p>
              ${details.length ? `<p class="card-details">${details.join('<span aria-hidden="true"> · </span>')}</p>` : ''}
              ${pending ? '' : `<button type="button" class="text-btn card-record" data-tip="${escapeHtml(t('Check dates, versions and stored copies of this world.'))}" data-world-details="${worldId}">${escapeHtml(t('Details'))}</button>`}
              <div class="card-actions">
                ${building ? `<button class="btn btn-ghost" disabled>${escapeHtml(t('Open'))}</button>`
                  : pending ? recovery?.available
                  ? `<button class="btn btn-primary btn-sm" data-ui-action="rebuild-world" data-world-id="${worldId}"${updates.current ? ` disabled data-disabled-reason="${escapeHtml(t('Another world is being rebuilt.'))}"` : ''}>${escapeHtml(t('Rebuild saved world'))}</button>`
                  : `<button class="btn btn-primary" disabled>${escapeHtml(t('Unavailable until committed'))}</button>`
                  : `<button class="btn btn-ghost" data-tip="Open this saved world in the World workspace." data-ui-action="open-world" data-world-id="${worldId}" data-i18n="Open">Open</button>`}
                ${shelfView.layout === 'list' ? secondary : ''}
                ${w.archived && !pending ? `<button class="btn btn-ghost" data-ui-action="archive-world" data-world-id="${worldId}" data-archived="false"
                        title="${escapeHtml(t('Restore to the shelf'))}">${escapeHtml(t('Restore'))}</button>` : ''}
                ${cardMoreMenu(w, worldId, index, w.id === menuWorldId, pending, building, shelfView.layout === 'cards' ? secondary : '')}
              </div>
            </div>
          </article>
        `;
      };
      // Built in steps: the first cards now, the rest as the shelf scrolls
      // near them. Every card at once (150 worlds) doubled the launch's
      // main-thread time and asked for every picture together.
      shelfBuild?.observer?.disconnect?.();
      shelfBuild = { worlds, cardHtml, built: 0, observer: null };
      elements.archiveGrid.innerHTML = '';
      buildMoreCards(restoreFocus ? Math.max(LIBRARY_CARD_STEP,
        worlds.findIndex(world => world.id === menuWorldId) + 1) : LIBRARY_CARD_STEP);
      if (returnTo) {
        focusCard(returnTo);
        pageNode().scrollTop = position;
      }
      if (restoreFocus) {
        const index = worlds.findIndex(world => world.id === menuWorldId);
        const replacement = index < 0 ? null : doc.getElementById(`card-more-${index}`);
        if (replacement) positionMenu(replacement);
        const item = replacement && [...replacement.querySelectorAll('[role="menuitem"]')]
          .find(button => button.dataset.uiAction === focused.dataset.uiAction);
        (item || replacement?.parentElement?.querySelector('[data-card-more]'))?.focus({ preventScroll: true });
      }
    }

    /* The next `count` cards of the shelf (all of them with Infinity), and
       a marker after them that builds the next step as it scrolls near.
       Without IntersectionObserver every card is built at once. */
    function buildMoreCards(count = LIBRARY_CARD_STEP) {
      const grid = elements.archiveGrid;
      const build = shelfBuild;
      if (!grid || !build) return;
      const Observer = globalThis.IntersectionObserver;
      if (typeof Observer !== 'function' || typeof doc?.createElement !== 'function'
          || typeof grid.append !== 'function') {
        // Everything at once, as before.
        grid.innerHTML = build.worlds.map((w, index) => build.cardHtml(w, index)).join('');
        build.built = build.worlds.length;
        wireThumbFallbacks(grid);
        return;
      }
      grid.querySelector?.(':scope > .library-more-cards')?.remove?.();
      const end = Math.min(build.worlds.length, build.built + count);
      if (end > build.built) {
        const holder = doc.createElement('div');
        holder.innerHTML = build.worlds.slice(build.built, end)
          .map((w, offset) => build.cardHtml(w, build.built + offset)).join('');
        const added = [...holder.children];
        grid.append(...added);
        added.forEach(node => wireThumbFallbacks(node));
        build.built = end;
      }
      if (build.built >= build.worlds.length) {
        build.observer?.disconnect?.();
        build.observer = null;
        return;
      }
      const marker = doc.createElement('div');
      marker.className = 'library-more-cards';
      marker.setAttribute('aria-hidden', 'true');
      grid.append?.(marker);
      if (!build.observer) {
        build.observer = new Observer(entries => {
          if (shelfBuild === build && entries.some(entry => entry.isIntersecting)) buildMoreCards();
        }, { rootMargin: '1200px 0px' });
      }
      build.observer.observe(marker);
    }

    /* A card's less frequent actions sit behind More, so Open, Update,
       More and Delete keep to one row at 1280x720 (a card there is about
       250 px wide). The items keep their data-ui-action: app-shell.js runs
       them as it ran the icons they replace. */
    function cardMoreMenu(w, worldId, index, open, pending, building, secondary) {
      const item = (action, icon, label, tip, extra = '') => `<button type="button" role="menuitem" tabindex="-1"
                  data-ui-action="${action}" data-world-id="${worldId}"${extra} data-tip="${escapeHtml(tip)}">
                <svg class="icon" aria-hidden="true"><use href="#${icon}"/></svg><span>${escapeHtml(label)}</span>
              </button>`;
      const menu = `card-more-${index}`;
      return `<div class="card-more">
            <button class="icon-btn" type="button" data-card-more aria-haspopup="menu" aria-expanded="${open}"
                    aria-controls="${menu}" title="${escapeHtml(t('Open the other actions for this world: rename, duplicate, archive, back up and more.'))}"
                    aria-label="${escapeHtml(t('More actions for {name}', { name: w.name }))}">
              <svg class="icon"><use href="#i-more"/></svg>
            </button>
            <div class="dropdown-menu card-more-menu" id="${menu}" role="menu"
                 aria-label="${escapeHtml(t('More actions for {name}', { name: w.name }))}"${open ? '' : ' hidden'}>
              ${pending ? '' : `<button type="button" role="menuitem" tabindex="-1" data-world-details="${worldId}" data-tip="${escapeHtml(t('Check dates, versions and stored copies of this world.'))}"><svg class="icon"><use href="#i-library"/></svg>${escapeHtml(t('Details'))}</button>
              ${secondary}
              ${item('rename-world', 'i-rename', t('Rename'), t('Rename the world'))}
              ${item('duplicate-world', 'i-copy', t('Duplicate'), t('Keep a separate copy of this saved world.'))}
              ${item('archive-world', w.archived ? 'i-unarchive' : 'i-archive',
                w.archived ? t('Restore to the shelf') : t('Archive'),
                w.archived ? t('Return this world to the main Library shelf.') : t('Move this world to the Archived shelf.'), ` data-archived="${!w.archived}"`)}
              ${w.ready ? item('edit-world-setup', 'i-settings', t('Edit world setup'), t('Review and edit the saved settings used to build this world.')) : ''}
              ${item('replicate-library-world', 'i-generate', t('Build another like this'),
                t('Start a new world with these settings and a new seed.'), ` data-world-name="${escapeHtml(w.name)}"`)}
              ${item('show-world-folder', 'i-folder', t('Show folder'), t('Open the folder containing this world’s files.'))}
              ${item('backup-world', 'i-download', t('Back up'), t('Download a complete backup of this world.'))}
              <button type="button" role="menuitem" tabindex="-1" data-share-world="${worldId}" data-tip="${escapeHtml(t('Choose what to include in a Discover sharing file.'))}">
                <svg class="icon" aria-hidden="true"><use href="#i-download"/></svg><span>${escapeHtml(t('Share to Discover'))}</span>
              </button>
              <hr>`}
              ${item('delete-world', 'i-trash', t('Move to trash'), t('Move this world to the Trash; you can restore it from the Library’s Trash.'),
                w.project_status === 'generating' || building ? ' disabled' : '')}
            </div>
          </div>`;
    }

    /* The More menu: Enter, Space or a click opens it on its first item;
       the arrows, Home and End move, Escape or Tab closes it, back on More. */
    function closeCardMenus(except = null) {
      elements.archiveGrid?.querySelectorAll?.('.card-more-menu:not([hidden])').forEach(menu => {
        if (menu === except) return;
        menu.hidden = true;
        menu.parentElement?.querySelector?.('[data-card-more]')?.setAttribute('aria-expanded', 'false');
      });
    }

    function positionMenu(menu) {
      const box = menu.parentElement.getBoundingClientRect();
      const win = doc.defaultView;
      menu.style.top = Math.max(8, Math.min(box.bottom, win.innerHeight - menu.offsetHeight - 8)) + 'px';
      menu.style.left = Math.max(8, Math.min(box.right - menu.offsetWidth, win.innerWidth - menu.offsetWidth - 8)) + 'px';
    }

    function onCardMenuClick(event) {
      const toggle = event.target?.closest?.('[data-card-more]');
      if (toggle) {
        const menu = doc?.getElementById?.(toggle.getAttribute('aria-controls'));
        if (!menu) return;
        const opening = menu.hidden;
        closeCardMenus(menu);
        menu.hidden = !opening;
        toggle.setAttribute('aria-expanded', String(opening));
        if (opening) {
          positionMenu(menu);
          menu.querySelector('[role="menuitem"]')?.focus({ preventScroll: true });
        }
        return;
      }
      // A chosen item runs (app-shell.js, on the document) and the menu closes.
      // The update preview is asynchronous. Give the dialog a visible
      // return target before hiding its menu item.
      const review = event.target?.closest?.('.card-more-menu [data-ui-action="update-world-version"]');
      review?.closest('.card-more')?.querySelector('[data-card-more]')?.focus({preventScroll: true});
      closeCardMenus();
    }

    /* The arrows walk the shelf from a card's picture, as a file
       browser's do: left and right through the shelf's order, up and down
       to the nearest card in the row above or below (one row in the list).
       Home and End go to the first and last world. */
    function moveOnShelf(event) {
      const from = event.target?.closest?.('.card-media-open');
      const keys = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'];
      if (!from || !keys.includes(event.key) || event.altKey || event.ctrlKey || event.metaKey) return false;
      if (event.key === 'End' || event.key === 'ArrowRight' || event.key === 'ArrowDown') {
        const shown = elements.archiveGrid.querySelectorAll('.world-card .card-media-open');
        // The last world is asked for, or the next one has not been built.
        if (event.key === 'End' || shown[shown.length - 1] === from
            || (event.key === 'ArrowDown' && shown.length - [...shown].indexOf(from) <= 8)) {
          buildMoreCards(event.key === 'End' ? Infinity : LIBRARY_CARD_STEP);
        }
      }
      const targets = [...elements.archiveGrid.querySelectorAll('.world-card .card-media-open')];
      const at = targets.indexOf(from);
      if (at < 0) return false;
      let next = null;
      if (event.key === 'Home') next = targets[0];
      else if (event.key === 'End') next = targets[targets.length - 1];
      else if (event.key === 'ArrowLeft') next = targets[at - 1];
      else if (event.key === 'ArrowRight') next = targets[at + 1];
      else {
        const here = from.getBoundingClientRect();
        const down = event.key === 'ArrowDown';
        const rows = targets.map(target => ({ target, box: target.getBoundingClientRect() }))
          .filter(({ box }) => (down ? box.top > here.top + 4 : box.top < here.top - 4));
        const rowTop = rows.length ? (down ? Math.min(...rows.map(row => row.box.top))
          : Math.max(...rows.map(row => row.box.top))) : null;
        const centre = here.left + here.width / 2;
        next = rows.filter(({ box }) => Math.abs(box.top - rowTop) <= 4)
          .sort((a, b) => Math.abs(a.box.left + a.box.width / 2 - centre)
            - Math.abs(b.box.left + b.box.width / 2 - centre))[0]?.target || null;
      }
      event.preventDefault();
      if (next) {
        next.focus();
        next.scrollIntoView?.({ block: 'nearest' });
      }
      return true;
    }

    function onCardMenuKey(event) {
      if (moveOnShelf(event)) return;
      const menu = event.target?.closest?.('.card-more-menu');
      if (!menu) return;
      const items = [...menu.querySelectorAll('[role="menuitem"]:not(:disabled)')];
      const at = items.indexOf(event.target);
      const toggle = menu.parentElement?.querySelector?.('[data-card-more]');
      const move = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: items.length - 1 }[event.key];
      if (move !== undefined) {
        event.preventDefault();
        items[(move + items.length) % items.length]?.focus();
      } else if (event.key === 'Escape' || event.key === 'Tab') {
        if (event.key === 'Escape') event.preventDefault();
        closeCardMenus();
        toggle?.focus();
      }
    }

    function onOutsideCardMenu(event) {
      if (!event.target?.closest?.('.card-more')) closeCardMenus();
      if (!event.target?.closest?.('.home-start-shapes')) setShapesOpen(false);
    }

    /* World shapes: the start card whose menu holds the worlds that are not
       a globe (index.html). Enter, Space or a click opens it on its first
       row and the arrows, Home and End move; Escape closes it back on the
       card, and Tab or a press elsewhere puts it away. A chosen row's own
       attributes open its start (dashboard-shell.js, on the document). */
    function shapesParts() {
      return {
        toggle: doc?.getElementById?.('home-start-shapes'),
        menu: doc?.getElementById?.('home-shapes-menu'),
      };
    }

    // The rows the depth leaves on screen, in order.
    function shapeRows(menu) {
      return [...menu.querySelectorAll('[role="menuitem"]')]
        .filter(item => item.getClientRects().length > 0);
    }

    function setShapesOpen(open, focus = '') {
      const { toggle, menu } = shapesParts();
      if (!toggle || !menu || (menu.hidden === !open && !focus)) return;
      menu.hidden = !open;
      toggle.setAttribute('aria-expanded', String(open));
      if (open) {
        // It hangs from the card's left edge, or from its right edge when
        // the left would carry it past the page.
        delete menu.dataset.align;
        const page = toggle.closest('.page')?.getBoundingClientRect();
        if (page && menu.getBoundingClientRect().right > page.right) menu.dataset.align = 'end';
        const rows = shapeRows(menu);
        (focus === 'last' ? rows.at(-1) : rows[0])?.focus({ preventScroll: true });
      } else if (focus === 'toggle') {
        toggle.focus({ preventScroll: true });
      }
    }

    function onShapesClick(event) {
      if (event.target?.closest?.('[data-home-shapes]')) {
        setShapesOpen(shapesParts().menu?.hidden === true);
      } else if (event.target?.closest?.('#home-shapes-menu [role="menuitem"]')) {
        setShapesOpen(false);
      }
    }

    function onShapesKey(event) {
      const { menu } = shapesParts();
      if (!menu) return;
      if (event.target?.closest?.('[data-home-shapes]')) {
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
        event.preventDefault();
        setShapesOpen(true, event.key === 'ArrowUp' ? 'last' : 'first');
        return;
      }
      if (!menu.contains(event.target)) return;
      const rows = shapeRows(menu);
      const at = rows.indexOf(event.target?.closest?.('[role="menuitem"]'));
      const move = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: rows.length - 1 }[event.key];
      if (move !== undefined) {
        event.preventDefault();
        rows[(move + rows.length) % rows.length]?.focus();
      } else if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        setShapesOpen(false, 'toggle');
      } else if (event.key === 'Tab') {
        setShapesOpen(false);
      }
    }

    /* The page ships blank behind data-library-state="loading" (index.html);
       the first answer, a list or a failure, is what reveals it. */
    function settle(outcome) {
      const tab = doc?.getElementById?.('tab-archive');
      if (!tab || tab.dataset?.libraryState === outcome) return;
      if (tab.dataset) tab.dataset.libraryState = outcome;
      tab.removeAttribute?.('aria-busy');
    }

    function render(worlds) {
      state.savedWorlds = Array.isArray(worlds) ? worlds : [];
      if (elements.archiveCount) {
        elements.archiveCount.textContent = state.savedWorlds.length;
      }
      renderContinue(state.savedWorlds);
      renderArchiveGrid(state.savedWorlds);
      renderUpdateStrip();
      arrangeLibrary(state.savedWorlds);
      if (drawer()?.dataset?.worldId) showDetails(drawer().dataset.worldId);
      renderQuickstartCard();
      settle('ready');
    }

    function renderTrash(data) {
      const el = trashElements();
      if (!el.list) return;
      state.trashData = data;
      const entries = data?.entries || [];
      const retention = data?.retention || {};
      const shortcut = doc?.getElementById?.('library-trash-count');
      if (shortcut) shortcut.textContent = entries.length ? ` (${entries.length})` : '';

      if (el.policy) {
        el.policy.textContent = t('Worlds are kept {days} days; builds that never finished, {unfinished} days.',
          { days: retention.completed_days || 30, unfinished: retention.incomplete_days || 7 });
      }
      if (el.warning) {
        el.warning.textContent = data?.warning || '';
        el.warning.classList.toggle('hidden', !data?.warning);
        // A warning about the trash's size is not folded away.
        if (data?.warning && el.section && 'open' in el.section) el.section.open = true;
      }
      if (el.empty) el.empty.disabled = !entries.length;
      // The folded Trash still says what it holds, so recovery is never a
      // guess about whether opening it is worth the click.
      if (el.count) {
        el.count.textContent = entries.length
          ? t('{count} recoverable · {size}', { count: entries.length, size: formatBytes(data?.total_bytes) })
          : t('Nothing to recover');
      }

      if (!entries.length) {
        el.list.innerHTML = `<p class="side-note">${escapeHtml(t('Trash is empty.'))}</p>`;
        if (el.status) el.status.textContent = '';
        return;
      }

      el.list.innerHTML = entries.map(entry => `
        <div class="trash-row">
          <div class="trash-row-main">
            <strong>${escapeHtml(entry.name || entry.world_id)}</strong>
            <span>${escapeHtml(trashKind(entry.project_status))} · ${formatBytes(entry.size_bytes)} · ${escapeHtml(formatExpiry(entry))}</span>
          </div>
          <div class="btn-row">
            <button type="button" class="btn btn-ghost btn-sm" data-trash-restore="${escapeHtml(entry.entry_id)}" data-i18n="Restore">Restore</button>
            <button type="button" class="btn btn-ghost btn-sm" data-trash-delete="${escapeHtml(entry.entry_id)}">${escapeHtml(t('Delete permanently'))}</button>
          </div>
        </div>`).join('');

      if (el.status) {
        const expired = data?.expired_now?.length || 0;
        const size = formatBytes(data.total_bytes);
        el.status.textContent = (entries.length === 1
          ? t('1 deleted project · {size} recoverable', { size })
          : t('{count} deleted projects · {size} recoverable', { count: entries.length, size }))
          + (expired
            ? ` · ${t('{count} past its retention window was removed just now', { count: expired })}` : '');
      }
    }

    async function loadTrash() {
      const el = trashElements();
      if (!el.list) return;
      try {
        const response = await request('/api/trash');
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('Could not read the trash'));
        renderTrash(data);
        return data;
      } catch (error) {
        if (el.status) el.status.textContent = error.message;
        return null;
      }
    }

    /* The shelf says it is still being read, and says so if it could not be:
       a list that failed used to leave an empty shelf with no word, which
       reads as "your worlds are gone". A refresh that fails after a good
       read keeps the cards already shown. */
    let listed = false;
    function renderLoadFailure(error) {
      if (!elements.archiveGrid || listed) return;
      settle('failed');
      elements.archiveGrid.innerHTML = `
        <div class="empty-state" role="alert">
          <p>${escapeHtml(error?.message
            ? t('Your worlds could not be listed just now: {reason}. Nothing has been deleted; they are still in the library folder.', { reason: error.message })
            : t('Your worlds could not be listed just now. Nothing has been deleted; they are still in the library folder.'))}</p>
          <button type="button" class="btn btn-ghost btn-sm" data-library-retry data-i18n="Try again">Try again</button>
        </div>
      `;
      elements.archiveGrid.querySelector('[data-library-retry]')
        ?.addEventListener('click', () => loadArchive());
    }

    /* A world whose own file is damaged cannot have a card. Without this its
       card was gone and nothing said why, which reads as a deleted world. */
    function renderUnreadable() {
      const note = doc?.getElementById?.('library-unreadable');
      const folders = state.unreadableWorlds || [];
      if (!note) return;
      note.hidden = !folders.length;
      note.replaceChildren(...folders.map(folder => {
        const line = doc.createElement('p');
        const root = state.libraryFolder;
        line.textContent = t('A saved world could not be read, so it has no card here. Nothing has been deleted: its files are in {path}.', {
          path: root ? `${root.path}${root.separator}${folder}` : folder,
        });
        return line;
      }));
    }

    let collectionCards = [];
    let collectionReadVersion = 0;
    let selectedCard = null;
    let collectionBusy = false;
    const expandedCollectionCards = new Set();
    const collectionNode = id => doc?.getElementById?.(id);
    function collectionStatus(message) {
      const node = collectionNode('collection-status');
      if (node) node.textContent = message;
    }
    // Edition, origin and state are stored as words of the card file; these
    // are what a reader sees for them.
    function editionName(edition) {
      return {
        standard: t('Standard edition'), common: t('Common edition'), uncommon: t('Uncommon edition'),
        rare: t('Rare edition'), legendary: t('Legendary edition'), mythic: t('Mythic edition'),
      }[edition] || edition;
    }
    function originName(origin) {
      return { saved: t('Saved'), imported: t('Imported'), discovered: t('Discovered') }[origin] || origin;
    }
    function stateName(cardState) {
      return { active: t('Available'), archived: t('Backed up'), unavailable: t('Unavailable') }[cardState] || cardState;
    }
    // An icon-only action: the artwork keeps the browsing space, and the
    // shared tooltip (ui-hints.js) names the action on hover and focus.
    // `label` is already in the reader's language.
    function collectionIcon(action, label, attributes = '') {
      const icons = {
        open: '<use href="#i-open"/>',
        archive: '<path d="M4 8h16v12H4zM3 4h18v4H3zM9 12h6"/>',
        restore: '<path d="M4 8h16v12H4zM3 4h18v4H3zM12 17v-6m-3 3 3-3 3 3"/>',
        favorite: '<use href="#i-star"/>',
        share: '<path d="M5 13v7h14v-7M12 16V3m-4 4 4-4 4 4"/>',
        info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v1"/>',
      };
      const help = {
        open: 'Open this saved world in the World workspace.',
        archive: 'Keep a verified backup on this card and move the world to the Trash.',
        restore: 'Restore the world from this backup and open it with its maps and edits.',
        favorite: 'Add or remove this card from your favourites.',
        share: 'Save a picture of this world card to share.',
        info: 'Show or fold the details and backup options for this card.',
      };
      return `<button type="button" class="icon-btn collection-action" data-tip="${escapeHtml(t(help[action]))}" data-collection-action="${action}"
        aria-label="${escapeHtml(label)}" data-tip-name="${escapeHtml(label)}" ${attributes}><svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${icons[action]}</svg></button>`;
    }
    function collectionArchiveLine(card) {
      const size = formatBytes(card.archive.bytes);
      if (card.state === 'active') return t('Prepared backup {size} · World kept', { size });
      return card.archive.saved_bytes >= 0
        ? t('Verified backup {size}', { size })
        : t('Verified backup {size} · Includes linked-scene recovery copies', { size });
    }
    function collectionCardMarkup(card) {
      const id = escapeHtml(card.id);
      const name = escapeHtml(card.name);
      const edition = editionName(card.edition);
      const command = card.state === 'archived' ? 'restore' : card.state === 'active' ? 'open' : '';
      const expanded = expandedCollectionCards.has(card.id);
      const backup = card.archive ? `<p>${escapeHtml(collectionArchiveLine(card))}</p>
          <div class="collection-backup-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-collection-action="backup">${escapeHtml(t('Download backup'))}</button>
            ${card.state === 'active' ? `<button type="button" class="btn btn-ghost btn-sm" data-collection-action="discard">${escapeHtml(t('Remove prepared backup'))}</button>` : ''}
          </div>` : '';
      return `<article class="collection-card" data-edition="${escapeHtml(card.edition)}" data-collection-id="${id}" aria-label="${name}">
        <button class="collection-picture" type="button" data-collection-action="view" data-tip="${escapeHtml(t('Open a larger picture of the card for {name}.', {name: card.name}))}" aria-label="${escapeHtml(t('View card for {name}', { name: card.name }))}"><img loading="lazy" src="/api/collection/${id}/image?v=${escapeHtml(card.updated_at)}" alt="${escapeHtml(t('{edition} card for {name}', { edition, name: card.name }))}"></button>
        <div class="collection-card-actions">
          ${command ? collectionIcon(command, command === 'restore' ? t('Restore world') : t('Open world')) : ''}
          ${card.state === 'active' ? collectionIcon('archive', t('Back up and remove')) : ''}
          ${collectionIcon('favorite', card.is_favorite ? t('Unfavourite') : t('Favourite'), `aria-pressed="${Boolean(card.is_favorite)}"`)}
          ${collectionIcon('share', t('Share card'))}
          ${collectionIcon('info', t('More info'), `aria-expanded="${expanded}" aria-controls="collection-info-${id}"`)}
        </div>
        <div id="collection-info-${id}" class="collection-card-body" ${expanded ? '' : 'hidden'}>
          <h3>${name}</h3>
          <p>${escapeHtml([edition, originName(card.origin), stateName(card.state)].join(' · '))}</p>
          ${backup}
        </div>
      </article>`;
    }
    /* Cards are updated in place: one whose words have not changed keeps its
       node, so a favourite or a filter does not throw away the control the
       reader is on. A card that is redrawn or moved hands focus back to the
       same action on that card. */
    function renderCollection() {
      const grid = collectionNode('collection-grid');
      if (!grid) return;
      const query = (collectionNode('collection-search')?.value || '').trim().toLocaleLowerCase();
      const filter = collectionNode('collection-filter')?.value || 'all';
      const cards = collectionCards.filter(card => (!query || `${card.name} ${card.seed} ${card.edition} ${editionName(card.edition)}`
        .toLocaleLowerCase().includes(query))
        && (filter !== 'favorites' || card.is_favorite)
        && (!['active', 'archived'].includes(filter) || card.state === filter)
        && (filter !== 'rare' || ['rare', 'legendary', 'mythic'].includes(card.edition)))
        .sort((a, b) => Number(b.is_favorite) - Number(a.is_favorite) || b.created_at - a.created_at);
      const count = collectionNode('collection-count');
      if (count) count.textContent = `(${collectionCards.length})`;
      // The Library's head jumps here and says the same count.
      const shortcut = doc?.getElementById?.('library-collection-count');
      if (shortcut) shortcut.textContent = ` (${collectionCards.length})`;
      const focused = grid.contains(doc.activeElement) ? doc.activeElement : null;
      const focusCard = focused?.closest('[data-collection-id]')?.dataset.collectionId;
      const focusAction = focused?.dataset.collectionAction;
      const shown = new Map([...grid.children].filter(node => node.dataset?.collectionId)
        .map(node => [node.dataset.collectionId, node]));
      const nodes = cards.map(card => {
        const markup = collectionCardMarkup(card);
        const current = shown.get(card.id);
        shown.delete(card.id);
        if (current?.collectionMarkup === markup) return current;
        const template = doc.createElement('template');
        template.innerHTML = markup;
        const fresh = template.content.firstElementChild;
        fresh.collectionMarkup = markup;
        if (current) current.replaceWith(fresh);
        return fresh;
      });
      shown.forEach(node => node.remove());
      grid.querySelector(':scope > .collection-empty')?.remove();
      nodes.forEach((node, index) => {
        if (grid.children[index] !== node) grid.insertBefore(node, grid.children[index] || null);
      });
      if (focusAction && !grid.contains(doc.activeElement)) {
        nodes.find(node => node.dataset.collectionId === focusCard)
          ?.querySelector(`[data-collection-action="${focusAction}"]`)?.focus();
      }
      if (!nodes.length) {
        const empty = doc.createElement('p');
        empty.className = 'collection-empty';
        empty.textContent = t('No cards match this view. A world gets its card when it finishes building or importing; an older world gets one the first time you change it.');
        if (!collectionCards.length) empty.textContent += ' ' + t('A series connects worlds with routes. The collection keeps world cards and backups.');
        grid.append(empty);
      }
      grid.querySelectorAll('button').forEach(button => { button.disabled = collectionBusy; });
    }
    async function loadCollection() {
      if (!collectionNode('world-collection')) return;
      const version = ++collectionReadVersion;
      try {
        const response = await request('/api/collection');
        const data = await response.json();
        if (!response.ok) throw Error(data.error || t('Could not read the collection'));
        if (version !== collectionReadVersion) return;
        collectionCards = data.cards || [];
        state.collectionWorldIds = collectionCards.map(card => card.world_id);
        renderCollection();
        if (data.damaged?.length) {
          collectionStatus(t('{count} collection entries need attention. {error} Existing files were kept.',
            { count: data.damaged.length, error: data.damaged[0].error }));
        }
      } catch (error) { collectionStatus(error.message); }
    }
    async function downloadCollectionFile(card, kind, filename) {
      const response = await request(`/api/collection/${encodeURIComponent(card.id)}/${kind}`);
      if (!response.ok) {
        const error = await response.json();
        throw Error(error.error || t('Download failed'));
      }
      const blob = await response.blob();
      // The installed app saves through its own save dialog (or the folder
      // chosen in Settings), never a share sheet.
      if (kind === 'image' && !globalThis.pywebview?.api
          && typeof navigator !== 'undefined' && navigator.canShare && typeof File !== 'undefined') {
        const file = new File([blob], filename, { type: 'image/png' });
        if (navigator.canShare({ files: [file] })) {
          try { await navigator.share({ files: [file], title: card.name }); return; }
          catch (error) { if (error.name === 'AbortError') return; }
        }
      }
      const url = URL.createObjectURL(blob);
      const link = doc.createElement('a');
      link.href = url;
      link.download = filename;
      doc.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    }
    function viewCollectionCard(card) {
      selectedCard = card;
      collectionNode('collection-card-title').textContent = card.name;
      const image = collectionNode('collection-card-image');
      image.src = `/api/collection/${encodeURIComponent(card.id)}/image?v=${card.updated_at}`;
      image.alt = t('{edition} card for {name}', { edition: editionName(card.edition), name: card.name });
      collectionNode('collection-card-dialog').showModal();
    }
    // Archiving saves a verified project backup on the card and moves the
    // world to the Trash; the preview says what that backup holds first.
    async function confirmArchive(card) {
      if (await context.flushDocuments?.() === false) throw Error(t('Save the open map before backing up this world.'));
      if (await context.flushManuscript?.() === false) throw Error(t('Save the open manuscript before backing up this world.'));
      const response = await request(`/api/collection/${encodeURIComponent(card.id)}/archive`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ preview: true }),
      });
      const preview = await response.json();
      if (!response.ok) throw Error(preview.error || t('Could not verify the backup'));
      const info = preview.card.archive;
      const confirmed = await context.requestConfirmation({
        eyebrow: t('Verified world backup'),
        title: t('Back up and remove “{name}”?', { name: card.name }),
        description: [
          t('Verified backup: {size}.', { size: formatBytes(info.bytes) }),
          info.saved_bytes >= 0
            ? t('Removing it moves the world to the Trash; {size} comes back when the Trash is emptied or after 30 days.', { size: formatBytes(info.saved_bytes) })
            : t('Removing it moves the world to the Trash. The backup includes linked-scene snapshots, so it is larger than the world folder.'),
          t('Original maps, edited data and unknown project files are kept; caches the app can rebuild are left out. The backup stays on this device with the world’s card, and linked scenes stay in Scene Studio.'),
        ].join(' '),
        confirmLabel: t('Back up and remove'),
      });
      if (confirmed) return true;
      const discard = await request(`/api/collection/${encodeURIComponent(card.id)}/discard`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
      });
      if (!discard.ok) throw Error(t('World kept; the unused preview backup could not be removed.'));
      await loadCollection();
      collectionStatus(t('World kept. The unused backup preview was removed.'));
      return false;
    }
    async function collectionAction(event) {
      const button = event.target.closest?.('[data-collection-action]');
      if (!button || collectionBusy) return;
      const card = collectionCards.find(row => row.id === button.closest('[data-collection-id]')?.dataset.collectionId);
      if (!card) return;
      const action = button.dataset.collectionAction;
      if (action === 'info') {
        const expanded = !expandedCollectionCards.has(card.id);
        if (expanded) expandedCollectionCards.add(card.id);
        else expandedCollectionCards.delete(card.id);
        button.setAttribute('aria-expanded', String(expanded));
        collectionNode(button.getAttribute('aria-controls')).hidden = !expanded;
        return;
      }
      if (action === 'view') { viewCollectionCard(card); return; }
      if (action === 'open') { await context.openWorld(card.world_id); return; }
      ++collectionReadVersion;
      collectionBusy = true;
      renderCollection();
      collectionStatus(action === 'archive' ? t('Saving and verifying a project backup… Keep CartoVox open.')
        : action === 'restore' ? t('Checking the backup and restoring the saved world…') : t('Preparing…'));
      try {
        await trackWork(async () => {
          if (action === 'archive' && !await confirmArchive(card)) return;
          if (action === 'share' || action === 'backup') {
            await downloadCollectionFile(card, action === 'share' ? 'image' : 'backup',
              card.id + (action === 'share' ? '.png' : '.cartovox'));
            collectionStatus(t('Download or share prepared.'));
            return;
          }
          const response = await request(`/api/collection/${encodeURIComponent(card.id)}/${action}`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(action === 'favorite' ? { is_favorite: !card.is_favorite } : {}),
          });
          const data = await response.json();
          if (!response.ok) throw Error(data.error || t('Collection action failed'));
          if (action === 'archive' && state.activeWorldId === card.world_id) context.clearActiveWorld?.();
          await loadArchive();
          if (action === 'restore') {
            collectionStatus(t('World restored with its saved maps and edited data.'));
            await context.openWorld(data.card.world_id);
          } else if (action === 'archive') {
            collectionStatus(t('World moved to the Trash, with a verified backup kept on its card. The space comes back when the Trash is emptied, or after 30 days.'));
          } else if (action === 'discard') {
            collectionStatus(t('World kept. The unused backup preview was removed.'));
          } else {
            collectionStatus(t('Favourite saved.'));
          }
        }, {
          // Icon actions keep their icon and show a spinner beside it.
          control: button, working: button.classList.contains('icon-btn') ? '' : t('Working…'),
          notice: { title: t('Collection operation is still working'), detail: t('Keep CartoVox open while its saved files are verified.') },
        });
      } catch (error) { collectionStatus(error.message); }
      finally {
        collectionBusy = false;
        renderCollection();
        // A disabled control gives up focus; hand it back to the same action
        // on the same card, or to the card itself when that action is gone.
        if (!doc.activeElement || doc.activeElement === doc.body) {
          const node = [...(collectionNode('collection-grid')?.children || [])]
            .find(row => row.dataset?.collectionId === card.id);
          (node?.querySelector(`[data-collection-action="${action}"]`) || node?.querySelector('.collection-picture'))?.focus();
        }
      }
    }
    const collectionHandlers = {
      action: event => collectionAction(event),
      render: () => renderCollection(),
      open: () => {
        const section = collectionNode('world-collection');
        if (section) { section.open = true; section.scrollIntoView({ block: 'start' }); }
        section?.querySelector?.(':scope > summary')?.focus?.({ preventScroll: true });
      },
      close: () => collectionNode('collection-card-dialog')?.close(),
      share: () => {
        if (selectedCard) downloadCollectionFile(selectedCard, 'image', selectedCard.id + '.png').catch(error => collectionStatus(error.message));
      },
      discover: async () => {
        try {
          await context.goCreate?.();
          const box = collectionNode('collection-discover');
          if (box) box.checked = true;
        } catch (error) { collectionStatus(error.message); }
      },
      seed: () => {
        const box = collectionNode('collection-discover');
        if (box) box.checked = false;
      },
    };
    function collectionListeners(add) {
      const method = add ? 'addEventListener' : 'removeEventListener';
      for (const [id, event, handler] of [
        ['collection-grid', 'click', 'action'], ['collection-search', 'input', 'render'],
        ['collection-filter', 'change', 'render'], ['btn-open-collection', 'click', 'open'],
        ['collection-card-close', 'click', 'close'], ['collection-card-share', 'click', 'share'],
        ['collection-discover-open', 'click', 'discover'], ['header-seed-input', 'input', 'seed'],
      ]) collectionNode(id)?.[method](event, collectionHandlers[handler]);
      if (add) collectionNode('btn-open-series')?.addEventListener('click', () => {
        const w = doc?.defaultView; if (w?.AtlasSeriesHub) { w.AtlasSeriesHub.open(); return; }
        const s = doc.createElement('script'); s.src = 'series-hub.js';
        s.onload = () => w?.AtlasSeriesHub?.open?.(); doc.head.append(s);
      });
      doc?.defaultView?.[method]?.('atlas:interface-language-changed', collectionHandlers.render);
      doc?.defaultView?.[method]?.('atlas:interface-language-changed', renderUnreadable);
    }

    async function loadArchive() {
      let worlds = null;
      let unreadable = [];
      elements.archiveGrid?.setAttribute?.('aria-busy', 'true');
      // The shelf already on screen breathes while it is re-listed, so a
      // refresh after a delete or restore is not a silent pause.
      elements.archiveGrid?.classList?.add?.('busy-region');
      try {
        const response = await request('/api/worlds');
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('the server answered {status}', { status: response.status }));
        // Where the worlds are on disk: a world's folder is its id inside it.
        state.libraryFolder = data.folder
          ? { path: String(data.folder), separator: String(data.separator || '/') } : null;
        render(data.worlds || []);
        listed = true;
        worlds = data.worlds || [];
        unreadable = state.unreadableWorlds = data.unreadable || [];
        renderUnreadable();
      } catch (error) {
        context.logError?.('Failed to load archive:', error);
        renderLoadFailure(error);
      } finally {
        elements.archiveGrid?.removeAttribute?.('aria-busy');
        elements.archiveGrid?.classList?.remove?.('busy-region');
      }
      await loadCollection();
      await restoreUpdates();
      const trash = await loadTrash();
      // Undo histories kept for a world that is neither in the library nor
      // in its trash belong to nothing any more (persistent-undo.js). Only
      // when both lists were read: a failed read is not an empty library.
      if (worlds && trash) {
        globalThis.AtlasPersistentUndo?.store?.().keepWorlds([
          ...worlds.map(world => world.id),
          // Not on the shelf, but still in the folder and not deleted.
          ...unreadable,
          ...(state.collectionWorldIds || []),
          ...(trash.entries || []).map(entry => entry.world_id),
          // A world whose folder followed its name is the same world.
          ...(globalThis.AtlasWorldFolder?.formerIds?.() || []),
        ].filter(Boolean));
      }
    }

    async function trashCommand(action, body = {}, feedback = {}) {
      const el = trashElements();
      try {
        const data = await trackWork(async () => {
          const response = await request(`/api/trash/${action}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
          });
          const answer = await response.json();
          if (!response.ok) throw new Error(answer.error || t('That trash action failed'));
          return answer;
        }, {
          control: feedback.control, working: feedback.working,
          notice: feedback.notice
            || { title: t('Still working on the trash'), detail: t('Large folders take a moment.') },
        });
        renderTrash(data.trash);
        return data;
      } catch (error) {
        if (el.status) el.status.textContent = error.message;
        return null;
      }
    }

    async function emptyTrash() {
      const el = trashElements();
      const total = formatBytes(state.trashData?.total_bytes || 0);
      const count = state.trashData?.entries?.length || 0;
      if (!count) return;
      if (!await context.requestConfirmation({
        eyebrow: t('Permanent deletion'),
        title: count === 1 ? t('Permanently delete 1 project?') : t('Permanently delete {count} projects?', { count }),
        description: t('This frees {size} and cannot be undone.', { size: total }),
        confirmLabel: t('Delete permanently'),
      })) return;
      const result = await trashCommand('empty', {}, {
        control: el.empty, working: t('Emptying…'),
        notice: { title: t('Still emptying the trash'), detail: t('Large folders take a moment.') },
      });
      // The busy state hands the button back as it was; the trash it just
      // emptied is what decides whether it stays usable.
      if (el.empty) el.empty.disabled = !(state.trashData?.entries?.length);
      if (result && el.status) {
        el.status.textContent = result.removed === 1
          ? t('Removed 1 project · {size} freed', { size: formatBytes(result.freed_bytes) })
          : t('Removed {count} projects · {size} freed', { count: result.removed, size: formatBytes(result.freed_bytes) });
      }
    }

    async function handleTrashClick(event) {
      const el = trashElements();
      const restore = event.target.closest('[data-trash-restore]');
      if (restore) {
        const result = await trashCommand(
          'restore', { entry_id: restore.getAttribute('data-trash-restore') },
          { control: restore, working: t('Restoring…'),
            notice: { title: t('Still restoring the project'), detail: t('Large folders take a moment.') } });
        if (result) {
          // Both surfaces finish before the result is announced, so the
          // background trash refresh cannot erase the confirmation.
          if (el.status) el.status.textContent = t('Restored; listing the library again…');
          await loadArchive();
          if (el.status) {
            el.status.textContent = result.renamed
              ? t('Restored under a new id ({id}) because the original was taken.', { id: result.world_id })
              : t('Restored to the library.');
          }
        }
        return;
      }
      const remove = event.target.closest('[data-trash-delete]');
      if (!remove) return;
      const entryId = remove.getAttribute('data-trash-delete');
      const entry = (state.trashData?.entries || [])
        .find(row => row.entry_id === entryId);
      if (!await context.requestConfirmation({
        eyebrow: t('Permanent deletion'),
        title: t('Permanently delete “{name}”?', { name: entry?.name || entryId }),
        description: t('This frees {size} and cannot be undone.', { size: formatBytes(entry?.size_bytes) }),
        confirmLabel: t('Delete permanently'),
      })) return;
      await trashCommand('delete', { entry_id: entryId },
        { control: remove, working: t('Deleting…'),
          notice: { title: t('Still deleting the project'), detail: t('Large folders take a moment.') } });
    }

    const handlers = {
      shelf: event => {
        const key = { 'library-search': 'query', 'library-filter': 'filter', 'library-sort': 'order' }[event.target.id];
        if (!key) return;
        shelfView[key] = event.target.value;
        if (key === 'order') saveView();
        renderArchiveGrid(state.savedWorlds);
      },
      layout: event => {
        const button = event.target?.closest?.('[data-library-layout]');
        if (!button || button.dataset.libraryLayout === shelfView.layout) return;
        shelfView.layout = button.dataset.libraryLayout;
        saveView();
        syncShelfControls();
        renderArchiveGrid(state.savedWorlds);
      },
      resetShelf: () => {
        Object.assign(shelfView, { query: '', filter: 'all', order: 'recent' });
        saveView();
        for (const [id, key] of [['library-search', 'query'], ['library-filter', 'filter'], ['library-sort', 'order']]) {
          const control = doc?.getElementById?.(id);
          if (control) control.value = shelfView[key];
        }
        renderArchiveGrid(state.savedWorlds);
        doc?.getElementById?.('library-search')?.focus?.();
      },
      // The Continue band follows the open world: a card opened from the
      // shelf left the band naming the world before it (1.0 polish audit).
      worldOpened: () => {
        if (!listed) return;
        renderContinue(state.savedWorlds);
        arrangeLibrary(state.savedWorlds);
      },
      showTrash: () => {
        const section = trashElements().section;
        if (section) section.open = true;
        section?.scrollIntoView?.({ block: 'start', behavior: 'auto' });
        doc?.getElementById?.('trash-summary')?.focus?.({ preventScroll: true });
      },
      // The shelf's words were said when it was drawn: a new interface
      // language draws it again from the worlds already listed.
      language: () => {
        if (Array.isArray(state.savedWorlds) && doc?.getElementById?.('tab-archive')?.dataset?.libraryState === 'ready') {
          render(state.savedWorlds);
          const popup = libraryActions()?.querySelector?.('.library-popover:popover-open');
          if (popup) showShelfMenu(popup);
        }
      },
      refresh: () => trackWork(loadTrash, {
        control: trashElements().refresh, working: t('Refreshing…'), notice: false,
      }),
      empty: () => emptyTrash(),
      list: event => handleTrashClick(event),
      actionFocus: event => event.target.closest?.('.btn')?.scrollIntoView?.({
        block: 'nearest', inline: 'nearest', behavior: 'auto',
      }),
    };

    function init() {
      if (initialized) return controller;
      const el = trashElements();
      if (!el.list) return controller;
      el.refresh?.addEventListener('click', handlers.refresh);
      el.empty?.addEventListener('click', handlers.empty);
      el.list.addEventListener('click', handlers.list);
      libraryActions()?.addEventListener('focusin', handlers.actionFocus);
      libraryActions()?.querySelectorAll?.('.library-popover').forEach(panel => panel.addEventListener('toggle', onShelfToggle));
      doc?.getElementById?.('tab-archive')?.addEventListener?.('click', libraryClick);
      doc?.getElementById?.('tab-archive')?.addEventListener?.('keydown', onLibraryKey);
      elements.archiveGrid?.addEventListener('click', onCardMenuClick);
      elements.archiveGrid?.addEventListener('keydown', onCardMenuKey);
      doc?.addEventListener?.('click', onOutsideCardMenu);
      doc?.querySelector?.('.home-start-shapes')?.addEventListener('click', onShapesClick);
      doc?.querySelector?.('.home-start-shapes')?.addEventListener('keydown', onShapesKey);
      doc?.getElementById?.('library-shelf-tools')?.addEventListener('input', handlers.shelf);
      doc?.getElementById?.('library-shelf-tools')?.addEventListener('click', handlers.layout);
      syncShelfControls();
      doc?.getElementById?.('btn-library-reset-view')?.addEventListener('click', handlers.resetShelf);
      doc?.getElementById?.('btn-open-project-trash')?.addEventListener('click', handlers.showTrash);
      doc?.addEventListener?.('atlas:manuscript-cover-changed', loadArchive);
      doc?.defaultView?.addEventListener?.('atlas:interface-language-changed', handlers.language);
      doc?.defaultView?.addEventListener?.('cartovox:world-opened', handlers.worldOpened);
      collectionListeners(true);
      initialized = true;
      return controller;
    }

    function dispose() {
      if (!initialized) return;
      collectionListeners(false);
      const el = trashElements();
      el.refresh?.removeEventListener('click', handlers.refresh);
      el.empty?.removeEventListener('click', handlers.empty);
      el.list?.removeEventListener('click', handlers.list);
      libraryActions()?.removeEventListener('focusin', handlers.actionFocus);
      libraryActions()?.querySelectorAll?.('.library-popover').forEach(panel => panel.removeEventListener('toggle', onShelfToggle));
      doc?.getElementById?.('tab-archive')?.removeEventListener?.('click', libraryClick);
      doc?.getElementById?.('tab-archive')?.removeEventListener?.('keydown', onLibraryKey);
      elements.archiveGrid?.removeEventListener('click', onCardMenuClick);
      elements.archiveGrid?.removeEventListener('keydown', onCardMenuKey);
      doc?.removeEventListener?.('click', onOutsideCardMenu);
      doc?.querySelector?.('.home-start-shapes')?.removeEventListener('click', onShapesClick);
      doc?.querySelector?.('.home-start-shapes')?.removeEventListener('keydown', onShapesKey);
      doc?.getElementById?.('library-shelf-tools')?.removeEventListener('input', handlers.shelf);
      doc?.getElementById?.('library-shelf-tools')?.removeEventListener('click', handlers.layout);
      doc?.getElementById?.('btn-library-reset-view')?.removeEventListener('click', handlers.resetShelf);
      doc?.getElementById?.('btn-open-project-trash')?.removeEventListener('click', handlers.showTrash);
      doc?.removeEventListener?.('atlas:manuscript-cover-changed', loadArchive);
      doc?.defaultView?.removeEventListener?.('atlas:interface-language-changed', handlers.language);
      doc?.defaultView?.removeEventListener?.('cartovox:world-opened', handlers.worldOpened);
      initialized = false;
    }

    /* Show folder: the world's folder in Finder or Explorer from the
       desktop app; in a browser, which cannot open one, its full path with
       a button that copies it. */
    async function showWorldFolder(worldId) {
      const world = (state.savedWorlds || []).find(row => row.id === worldId);
      const bridge = globalThis.pywebview?.api;
      if (typeof bridge?.open_world_folder === 'function') {
        try {
          const result = await bridge.open_world_folder(worldId);
          if (result?.ok) return true;
          throw new Error(result?.error || t('The folder did not open.'));
        } catch (error) {
          context.announce('failed', t('The folder did not open'), error.message,
            t('Its path is shown instead.'));
        }
      }
      const root = state.libraryFolder;
      const path = root ? `${root.path}${root.separator}${worldId}` : worldId;
      const copy = await context.requestConfirmation({
        eyebrow: t('World folder'),
        title: world?.name ? t('{name} is saved in', { name: world.name }) : t('This world is saved in'),
        description: path,
        confirmLabel: t('Copy path'),
      });
      if (!copy) return false;
      try {
        await globalThis.navigator.clipboard.writeText(path);
        context.announce('completed', t('Folder path copied'), path);
      } catch (_error) {
        context.announce('unavailable', t('The path was not copied'),
          t('This browser would not let CartoVox use the clipboard.'), path);
      }
      return true;
    }

    async function toggleFavorite(worldId, isFavorite) {
      try {
        // Icon-only, so the spinner alone says the star is being saved and
        // the shelf re-listed.
        await trackWork(async () => {
          await request(`/api/worlds/${worldId}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ is_favorite: isFavorite }),
          });
          await loadArchive();
        }, { control: cardControl('favorite-world', worldId), notice: false });
      } catch (error) {
        context.logError?.('Failed to toggle favorite:', error);
      }
    }

    /* Rename a world from the Library or the World overview. A world's name
       is canon (lore_overrides renames.world, as the Lore editor's "Rename
       the whole world" saves it): the server reapplies it to the maps,
       dossier and lore, the Library entry takes it, and the folder follows
       when it can (world/world_move.py). The open world renames through the
       Lore editor so its own copy of the canon stays current. */
    async function renameWorld(worldId) {
      const world = (state.savedWorlds || []).find(row => row.id === worldId)
        || (state.activeWorldId === worldId ? state.activeWorldData : null);
      const current = String(world?.name || '');
      if (typeof context.requestTextInput !== 'function') return false;
      const answer = await context.requestTextInput({
        title: t('Rename this world'),
        description: t('Its maps, dossier, lore and Library card take the new name; its folder follows when it can.'),
        initial: current,
        confirmLabel: t('Rename'),
      });
      if (answer === null || answer === undefined) return false;
      const name = String(answer).split(/\s+/).filter(Boolean).join(' ').slice(0, 120);
      if (!name || name === current) return false;
      try {
        await trackWork(async () => {
          if (state.activeWorldId === worldId && typeof context.renameActiveWorld === 'function') {
            if (!await context.renameActiveWorld(name)) throw new Error(t('The new name was not saved.'));
          } else {
            await Helpers.updateLoreOverrides({ fetch: request }, worldId, overrides => ({
              ...overrides, renames: { ...(overrides.renames || {}), world: name },
            }));
          }
          await loadArchive();
        }, {
          control: cardControl('rename-world', worldId),
          working: t('Renaming…'),
          notice: { title: t('Still renaming the world'), detail: t('Its maps, dossier and lore are taking the new name.') },
        });
        return true;
      } catch (error) {
        context.logError?.('Failed to rename world:', error);
        context.announce?.('failed', t('The world was not renamed'), error.message, t('It keeps its name.'));
        return false;
      }
    }

    /* Duplicate: a full copy under "Name (copy)", a world of its own
       (world/manager.duplicate_world); Rename gives it another name. */
    async function duplicateWorld(worldId) {
      const world = (state.savedWorlds || []).find(row => row.id === worldId);
      try {
        let copy = null;
        await trackWork(async () => {
          const response = await request(`/api/worlds/${worldId}/duplicate`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: '{}',
          });
          copy = await response.json();
          if (!response.ok) throw new Error(copy.error || t('The world was not duplicated.'));
          await loadArchive();
        }, {
          control: cardControl('duplicate-world', worldId),
          working: t('Duplicating…'),
          notice: { title: t('Still duplicating the world'), detail: t('Every map, book and edit is being copied.') },
        });
        context.announce?.('completed', t('Duplicated as {name}', { name: copy?.name || '' }),
          t('The copy is a world of its own; {name} is unchanged.', { name: world?.name || t('the original') }));
        return copy;
      } catch (error) {
        context.logError?.('Failed to duplicate world:', error);
        context.announce?.('failed', t('The world was not duplicated'), error.message, t('Nothing changed.'));
        return null;
      }
    }

    /* Archive: off the main shelves, every file kept where it is; Show ›
       Archived lists it with a Restore. Not the Trash: nothing ages out. */
    async function setArchived(worldId, archived) {
      const world = (state.savedWorlds || []).find(row => row.id === worldId);
      try {
        await trackWork(async () => {
          const response = await request(`/api/worlds/${worldId}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ archived }),
          });
          if (!response.ok) {
            const result = await response.json().catch(() => ({}));
            throw new Error(result.error || t('The world was not moved.'));
          }
          await loadArchive();
        }, { control: cardControl('archive-world', worldId), notice: false });
        const name = world?.name || t('The world');
        context.announce?.('completed', archived
          ? t('{name} is archived', { name }) : t('{name} is back on the shelf', { name }),
        archived ? t('Find it under Show › Archived.') : '');
        return true;
      } catch (error) {
        context.logError?.('Failed to archive world:', error);
        context.announce?.('failed', archived ? t('The world was not archived')
          : t('The world was not restored'), error.message, t('Nothing changed.'));
        return false;
      }
    }

    async function deleteArchivedWorld(worldId) {
      const days = state.trashData?.retention?.completed_days || 30;
      // Named, so the confirmation says which world is going.
      const world = (state.savedWorlds || []).find(row => row.id === worldId);
      if (!await context.requestConfirmation({
        title: world?.name ? t('Move {name} to the Trash?', { name: world.name })
          : t('Move this project to trash?'),
        description: t('You can restore it from the Trash for {days} days.', { days }),
        confirmLabel: t('Move to trash'),
      })) return;
      try {
        await trackWork(async () => {
          const response = await request(`/api/worlds/${worldId}`, {
            method: 'DELETE',
          });
          const result = await response.json();
          if (!response.ok || !result.success) {
            throw new Error(result.error || t('The project could not be moved to trash'));
          }
          if (state.activeWorldId === worldId) context.clearActiveWorld();
          await loadArchive();
          // Show where it went: the folded Trash opens on the project that
          // was just put there.
          const section = trashElements().section;
          if (section && 'open' in section) section.open = true;
        }, {
          control: cardControl('delete-world', worldId),
          notice: { title: t('Still moving the project to Trash'), detail: t('Large folders take a moment.') },
        });
      } catch (error) {
        context.logError?.('Failed to delete world:', error);
        context.announce(
          'failed', t('Project was not moved to Trash'), error.message,
          t('It is still in the Library.'));
      }
    }

    /* Update to this version (world/version_update.py). A card offers it
       for one world; the shelf offers every world an older build made, one
       at a time. Either way the server's update job first keeps the world
       as it was, as its own Library world, then rebuilds it in place. The
       strip above the shelf says which world is updating and can stop. */
    const updates = {
      queue: [], current: null, currentName: '', running: '', total: 0,
      done: 0, stopping: false, progress: 0, step: '', note: '', recovering: false,
    };

    let restoringUpdates = false;
    let startingUpdate = null;

    async function restoreUpdates() {
      if (updates.current || restoringUpdates) return;
      restoringUpdates = true;
      try {
        const response = await request('/api/generate/active');
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('Update status unavailable'));
        if (updates.current) return; // A local update started during this read.
        const jobs = (data.running || []).filter(job => job.world_id
          && ['version_update', 'world_recovery'].includes(job.kind) && ['running', 'queued'].includes(job.status));
        jobs.sort((a, b) => Number(b.status === 'running') - Number(a.status === 'running'));
        if (!jobs.length) return;
        const worlds = jobs.map(job => ({
          id: job.world_id,
          name: (state.savedWorlds || []).find(world => world.id === job.world_id)?.name || job.world_id,
          alreadyStarted: true, progress: job.progress,
          step: (globalThis.AtlasInterfaceLanguage?.say?.(job.i18n?.current_step, job.current_step) ?? job.current_step),
          recovering: job.kind === 'world_recovery',
        }));
        // Observe the jobs the server already owns; never submit them again.
        enqueue(worlds).catch(error => context.logError?.('Update observer stopped:', error));
      } catch (error) {
        context.logError?.('Could not reconnect to updates:', error);
      } finally {
        restoringUpdates = false;
      }
    }

    const eligible = () => (state.savedWorlds || []).filter(w =>
      w.version_update?.available && !w.kept_version && !isPending(w));

    function updateStrip() {
      let strip = doc?.getElementById?.('library-version-updates');
      const grid = elements.archiveGrid;
      if (!strip && grid?.parentElement && doc?.createElement) {
        strip = doc.createElement('div');
        strip.id = 'library-version-updates';
        strip.className = 'library-version-updates';
        strip.setAttribute('aria-live', 'off');
        grid.parentElement.insertBefore(strip, grid);
      }
      return strip || null;
    }

    function announceUpdatePhase(text) {
      let live = doc?.getElementById?.('library-update-announcement');
      const grid = elements.archiveGrid;
      if (!live && text && grid?.parentElement && doc?.createElement) {
        live = doc.createElement('div');
        live.id = 'library-update-announcement';
        live.className = 'sr-only';
        live.setAttribute('role', 'status');
        live.setAttribute('aria-live', 'polite');
        live.setAttribute('aria-atomic', 'true');
        grid.parentElement.insertBefore(live, grid);
      }
      // This sibling is never rebuilt with the percentage or Stop control.
      // A repeated poll of the same phase makes no live-region mutation.
      if (live && live.textContent !== text) live.textContent = text;
    }

    function renderUpdateStrip() {
      const waiting = eligible();
      const batchButton = doc?.getElementById?.('btn-update-all-worlds');
      if (batchButton) {
        batchButton.hidden = waiting.length < 2;
        batchButton.disabled = Boolean(updates.current);
      }
      const strip = updateStrip();
      if (!strip) return;
      let html = '';
      if (updates.current) {
        const position = Math.min(updates.total, updates.done + 1);
        const percent = Math.round(Number(updates.progress) || 0);
        const values = { position, total: updates.total, name: updates.currentName };
        const heading = updates.total > 1
          ? (updates.recovering ? t('Rebuilding {position} of {total} · {name}', values) : t('Updating {position} of {total} · {name}', values))
          : (updates.recovering ? t('Rebuilding {name}', values) : t('Updating {name}', values));
        html = `<span class="library-update-state"><strong>${escapeHtml(heading)}</strong>`
          + `<span class="library-update-step">${percent}%${updates.step ? ` · ${escapeHtml(updates.step)}` : ''}</span></span>`
          + `<button type="button" class="btn btn-ghost btn-sm" data-ui-action="stop-world-updates"${updates.stopping ? ` disabled data-disabled-reason="${escapeHtml(t('Stopping.'))}"` : ''}>${escapeHtml(updates.stopping ? t('Stopping…') : t('Stop'))}</button>`;
      } else if (updates.note) {
        html = `<span class="library-update-state">${escapeHtml(updates.note)}</span>`;
      }
      strip.innerHTML = html;
      strip.hidden = !html;
      const phase = updates.current
        ? `${updates.stopping ? t('Stopping {name}', { name: updates.currentName })
          : updates.recovering ? t('Rebuilding {name}', { name: updates.currentName })
            : t('Updating {name}', { name: updates.currentName })}${updates.step ? ` · ${updates.step}` : ''}`
        : updates.note;
      announceUpdatePhase(phase);
    }

    async function previewUpdate(worldId) {
      const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/version-update`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ preview: true }),
      });
      const plan = await response.json();
      if (!response.ok) throw new Error(plan.error || t('The update could not be planned'));
      return plan;
    }

    async function startUpdate(worldId) {
      const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/version-update`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || t('The update did not start'));
      return result;
    }

    async function startRecovery(worldId) {
      const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/resimulate`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ recovery: true, overrides: {}, override_strategy: 'append' }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || t('The rebuild did not start'));
      return result;
    }

    const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

    /* Follows one update job to its end; the strip shows its progress. */
    async function waitForUpdate(worldId) {
      let misses = 0;
      let shelved = false;
      for (;;) {
        await sleep(1500);
        try {
          const response = await request(
            `/api/generate/status?world_id=${encodeURIComponent(worldId)}&since=999999999`);
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || t('status unavailable'));
          misses = 0;
          updates.progress = Number(data.progress) || updates.progress;
          const step = String(data.current_step || '');
          // The strip shows the step in the reader's language; the English
          // above still decides when the world joins the shelf.
          const said = String((globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.current_step, data.current_step) ?? data.current_step) || '');
          // Refresh the world's updating card once generation begins. Its
          // private recovery copy joins the shelf at the write boundary.
          if (!shelved && step && !step.startsWith('Keeping a copy')) {
            shelved = true;
            updates.step = said;
            await loadArchive();
          }
          updates.step = said;
          renderUpdateStrip();
          if (['completed', 'failed', 'cancelled'].includes(data.status)) return data;
        } catch (error) {
          misses += 1;
          if (misses > 40) return { status: 'failed', error: error.message };
        }
      }
    }

    async function runUpdates() {
      const updated = [];
      const rebuilt = [];
      // How the run ended, said in the reader's language; ``stopped`` is
      // whether it was asked to stop rather than failing.
      let ending = '', stopped = false;
      while (updates.queue.length && !updates.stopping) {
        const world = updates.queue.shift();
        updates.current = world.id;
        updates.currentName = world.name || world.id;
        updates.recovering = Boolean(world.recovering);
        updates.progress = Number(world.progress) || 0;
        updates.step = String(world.step || '');
        renderUpdateStrip();
        try {
          if (!world.alreadyStarted) {
            startingUpdate = world.recovering ? startRecovery(world.id) : startUpdate(world.id);
            await startingUpdate;
          }
        } catch (error) {
          ending = t('{name} did not start: {error}', { name: updates.currentName, error: error.message });
          break;
        } finally {
          startingUpdate = null;
        }
        await loadArchive();
        const result = await waitForUpdate(world.id);
        if (result.status === 'completed') {
          (world.recovering ? rebuilt : updated).push(updates.currentName);
          updates.done += 1;
        } else if (result.status === 'cancelled') {
          stopped = true;
          ending = world.recovering
            ? t('Stopped. {name} still needs rebuilding.', { name: updates.currentName })
            : t('Stopped. {name} is unchanged.', { name: updates.currentName });
          break;
        } else {
          const values = { name: updates.currentName, error: result.error || t('it failed') };
          ending = world.recovering ? t('{name} did not rebuild: {error}.', values)
            : t('{name} did not update: {error}.', values);
          break;
        }
        await loadArchive();
      }
      const kept = !updated.length ? ''
        : updated.length === 1 ? t('Updated {name}; its previous version is in the Library.', { name: updated[0] })
          : t('Updated {count} worlds; their previous versions are in the Library.', { count: updated.length });
      const failed = ending && !stopped;
      const recovered = !rebuilt.length ? ''
        : rebuilt.length === 1 ? t('Rebuilt {name}.', { name: rebuilt[0] })
          : t('Rebuilt {count} worlds.', { count: rebuilt.length });
      const wasRecovery = updates.recovering;
      updates.note = [ending || (updates.stopping ? t('Stopped.') : ''), kept, recovered].filter(Boolean).join(' ');
      Object.assign(updates, {
        queue: [], current: null, currentName: '', stopping: false,
        progress: 0, step: '', total: 0, done: 0, recovering: false,
      });
      await loadArchive();
      renderUpdateStrip();
      if (failed) {
        context.announce?.('failed', wasRecovery ? 'The rebuild stopped' : 'An update stopped', ending,
          wasRecovery ? 'The world remains in the Library for another recovery attempt.'
            : 'Each world updated so far keeps its previous version in the Library.');
      }
    }

    function enqueue(worlds, running) {
      updates.queue = worlds.slice();
      updates.total = worlds.length;
      updates.done = 0;
      updates.note = '';
      updates.running = running || updates.running;
      renderUpdateStrip();
      return runUpdates();
    }

    async function rebuildWorld(worldId) {
      if (updates.current) return;
      const world = (state.savedWorlds || []).find(w => w.id === worldId);
      if (!world?.rebuild_recovery?.available) return;
      if (!await context.requestConfirmation({
        eyebrow: t('Recover world'), title: t('Rebuild {name}?', { name: world.name || worldId }),
        description: `${t('Rebuild its maps and world details from the saved settings and applied edits. Your writing and notes are kept. This runs the current generator and replaces unfinished generated outputs.')} `
          + (world.rebuild_recovery.configuration_note || ''),
        confirmLabel: t('Rebuild'),
      })) return;
      // A different action may have started while the confirmation was open.
      if (updates.current) return;
      await enqueue([{ id: worldId, name: world.name, recovering: true }]);
    }

    async function updateWorldVersion(worldId) {
      if (updates.current) return;
      const world = (state.savedWorlds || []).find(w => w.id === worldId) || { id: worldId };
      let plan;
      try {
        plan = await trackWork(() => previewUpdate(worldId), {
          control: cardControl('update-world-version', worldId), working: t('Checking…'),
          notice: false,
        });
      } catch (error) {
        context.announce?.('failed', 'The update could not be planned', error.message, 'Nothing changed.');
        return;
      }
      if (!plan.available) {
        context.announce?.('unavailable', 'This world cannot be updated yet', plan.reason || '');
        return;
      }
      if (!await context.requestConfirmation({
        eyebrow: t('Update to this version'),
        title: t('Rebuild {name} in {version}?', { name: world.name || worldId, version: plan.running }),
        ...versionUpdateDialog(plan, null, doc),
        confirmLabel: t('Keep a copy and rebuild'),
      })) return;
      await enqueue([{ id: worldId, name: world.name }], plan.running);
    }

    async function updateAllWorlds() {
      if (updates.current) return;
      const worlds = eligible();
      if (!worlds.length) return;
      const control = doc?.querySelector?.('[data-ui-action="update-all-worlds"]') || null;
      let plans;
      try {
        plans = await trackWork(async () => {
          const rows = [];
          for (const world of worlds) rows.push(await previewUpdate(world.id));
          return rows;
        }, { control, working: t('Checking…'), notice: false });
      } catch (error) {
        context.announce?.('failed', 'The updates could not be planned', error.message, 'Nothing changed.');
        return;
      }
      const ready = worlds.filter((_world, index) => plans[index].available);
      const usable = plans.filter(plan => plan.available);
      if (!ready.length) {
        context.announce?.('unavailable', 'No world can be updated yet', plans[0]?.reason || '');
        return;
      }
      const seconds = usable.reduce((sum, plan) => sum + (Number(plan.estimate?.seconds) || 0), 0);
      // Each plan lists the changes since its own world's build, so they are
      // all tails of one list and the oldest world's holds every other's.
      // (Keeping one row per release dropped all but its first change.)
      const changes = usable.reduce((longest, plan) => (
        (plan.changes || []).length > longest.length ? plan.changes : longest), []);
      if (!await context.requestConfirmation({
        eyebrow: t('Update to this version'),
        title: ready.length === 1
          ? t('Update 1 world to {version}?', { version: usable[0].running })
          : t('Update {count} worlds to {version}?', { count: ready.length, version: usable[0].running }),
        ...versionUpdateDialog({
          estimate: { text: seconds ? t('One at a time, {duration} in all', { duration: durationText(seconds) })
            : t('One at a time') },
          changes,
          imported: usable.some(plan => plan.imported),
        }, { skipped: worlds.length - ready.length }, doc),
        confirmLabel: t('Update {count}', { count: ready.length }),
      })) return;
      await enqueue(ready.map(world => ({ id: world.id, name: world.name })), usable[0].running);
    }

    async function stopWorldUpdates() {
      if (!updates.current || updates.stopping) return;
      updates.stopping = true;
      const queued = updates.queue.filter(world => world.alreadyStarted).map(world => world.id);
      updates.queue = [];
      renderUpdateStrip();
      try {
        // Stop is available while the start request is still in flight.
        // A cancel before registration returns 404 and leaves the job running.
        if (startingUpdate) await startingUpdate;
        // Restored queued jobs already belong to the server. Removing their
        // cards alone would leave them scheduled after the current one stops.
        for (const worldId of queued) {
          const response = await request('/api/generate/cancel', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ world_id: worldId }),
          });
          if (!response.ok) context.logError?.(`Queued update could not stop: ${worldId}`);
        }
        const response = await request('/api/generate/cancel', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ world_id: updates.current }),
        });
        if (!response.ok) {
          updates.step = 'Saving this world; the rest will not start';
          renderUpdateStrip();
        }
      } catch (_error) {
        // The queue is already empty; the running world simply finishes.
      }
    }

    const controller = Object.freeze({
      init,
      render,
      dispose,
      renderQuickstartCard,
      renderArchiveGrid,
      trashElements,
      formatBytes,
      formatExpiry,
      renderTrash,
      loadTrash,
      loadArchive,
      trashCommand,
      toggleFavorite,
      deleteArchivedWorld,
      renameWorld,
      duplicateWorld,
      setArchived,
      showWorldFolder,
      updateWorldVersion,
      rebuildWorld,
      updateAllWorlds,
      stopWorldUpdates,
      renderUpdateStrip,
      continueSummary,
      showDetails,
      closeDetails,
      bookmark,
      restore,
      isUpdating: () => Boolean(updates.current),
    });
    return controller;
  }

  return { create, versionUpdateText, versionUpdateContent, versionUpdateDialog, selectWorlds, whenBand, WHEN_BANDS };
}));

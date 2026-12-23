/* CartoVox guided tutorials.

   The welcome says what CartoVox is and the first-hour guide
   (docs/reference/first-hour.md) says where things are, but Delta V16 put
   hundreds of features in front of someone who has not made a world yet,
   and reading about a control is not the same as having used it. These
   tutorials are the hands-on way in: a card names one thing to do, the real
   control it is done with is outlined, and the card moves on when the reader
   has actually done it.

   "Onboarding never traps": the card is never modal and never covers the
   page. Its close is in the corner at every step, Skip step moves on without
   doing anything, and closing keeps the place, so Help and the command
   palette offer "Resume the tutorial" until the last step is done. Show me is
   the guided path: it opens the workspace, the menu or the panel the control
   lives in, shows it for now if Tools shown is holding it back, and scrolls
   to it. When the step is over it folds back what it opened, unless the
   reader went on to use it.

   Each step says how it knows it is done by reading what the app already
   shows -- the brief's text, the open map view, the inspector, a rebuild
   finishing, a name's revision -- or a click or change on the step's own
   controls. Nothing here does the step for the reader.

   It loads on demand (index.html, data-workspace-asset="tutorial"), with
   the first Help or welcome button that asks for it; the Library never
   pays for it. */
(function attachCartoVoxTutorial(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.CartoVoxTutorial = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function guidedTutorialModule() {
    'use strict';

    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* The tutorial in progress and the step it is on ({tutorial, step}),
       removed when its last step is done. Help's "Resume the tutorial"
       (app-help.js) shows while it is there. */
    const PROGRESS_KEY = 'cartovox.tutorialProgress.v1';
    /* How often the card looks again at what the reader has done. Clicks,
       changes and typing look at once; the timer catches what they cannot,
       such as a build finishing. */
    const POLL_MS = 450;
    /* What the tabletop says on its display channel (tabletop.js
       announceDisplay) when a fight starts: initiative rolled or a turn
       begun. */
    const COMBAT_ACTIONS = Object.freeze(['initiative', 'turn']);

    function words(text) {
      return String(text || '').trim().split(/\s+/).filter(Boolean).length;
    }

    /* Two written lines and a [[link]] among them. */
    function hasTwoLinesAndLink(text) {
      const value = String(text || '');
      const lines = value.split(/\n+/).filter(line => line.trim());
      return lines.length >= 2 && /\[\[[^\]\n]+\]\]/.test(value);
    }

    function pendingEdits(win) {
      const pending = win?.mapEditor?.pendingEdits || {};
      return Object.values(pending)
        .reduce((sum, rows) => sum + (Array.isArray(rows) ? rows.length : 0), 0);
    }

    /* --- the tutorials -------------------------------------------------- */
    /* A step names what to do (`title`, `text`), where it is done (`tab`,
       a workspace or a function of the probe that names one, and
       `targets`: the first one on screen is outlined), how it knows it
       is done (`done`, given what `begin` noted when the step opened), and
       optionally what to say while the app works (`waiting`), what Show me
       opens on the way (`prepare`) and, when nothing is outlined, the corner
       that keeps the card off the controls (`corner`). */
    /* Create's own Generate page, from Region world or a world shape. */
  const GENERATE_PAGE = '.create-route-segment[data-create-segment="generate"]';
  const FIRST_WORLD = Object.freeze({
      id: 'first-world',
      name: 'Your first world in ten minutes',
      steps: Object.freeze([
        {
          id: 'describe',
          title: 'Describe a world',
          text: 'In Create, write a sentence or two about the world you want under Your world in a few sentences. Three words are enough to start.',
          tab: 'explorer',
          targets: probe => probe.createElsewhere?.() ? [GENERATE_PAGE] : probe.createAsking?.() === 'path'
            ? ['#create-start-choices [data-route-choice="generate"]'] : ['#brief-thesis', '#create-start-choices'],
          waiting: probe => probe.createElsewhere?.() ? 'Choose Generate at the top of Create.'
            : probe.createAsking?.() === 'path' ? 'Choose Generate a world.'
            : probe.createAsking?.() === 'purpose' ? 'Choose a starting setup for this world.' : '',
          begin: probe => ({ text: probe.value('#brief-thesis') }),
          done: (probe, memory) => {
            const text = probe.value('#brief-thesis');
            return words(text) >= 3 && text !== memory.text;
          },
        },
        {
          id: 'candidate',
          title: 'Pick a candidate',
          text: 'Choose Find matching worlds. Pick a map, then choose Next to review it before building.',
          tab: 'explorer',
          /* Search candidates waits on the chooser beside the brief, which
             this card used to sit over while asking for a search that could
             not start: the chooser is outlined first, and said, until it
             has its answers. */
          targets: probe => {
            if (probe.createElsewhere?.()) return [GENERATE_PAGE];
            const asking = probe.createAsking();
            if (asking === 'path') return ['#create-start-choices [data-route-choice="generate"]', '#create-start-choices'];
            if (asking === 'purpose') return ['#create-start-choices'];
            const chosen = probe.state()?.candidateSelected;
            return chosen !== null && chosen !== undefined
              ? ['#btn-create-to-choose']
              : ['.candidate-card .candidate-pick', '#btn-roll-batch', '#btn-create-to-candidates'];
          },
          done: probe => probe.createView() === 'build',
          waiting: probe => {
            if (probe.createElsewhere?.()) return 'Choose Generate at the top of Create.';
            const asking = probe.createAsking();
            if (asking === 'path') return 'Choose Generate a world.';
            if (asking === 'purpose') return 'Choose a starting setup for this world.';
            return probe.state()?.isScanning ? 'Finding candidates…' : '';
          },
        },
        {
          id: 'sketch',
          title: 'Build a Sketch world',
          text: 'Choose Sketch world, then Create Sketch world. A Sketch takes about 15 seconds.',
          tab: 'explorer',
          targets: probe => (probe.checked('#create-make-sketch')
            ? ['#btn-generate-full'] : ['#create-make-sketch', '#create-make']),
          begin: probe => ({ worlds: probe.worldIds() }),
          done: (probe, memory) => {
            const state = probe.state();
            if (state?.isGenerating) return false;
            return probe.worldIds().some(id => !memory.worlds.includes(id));
          },
          waiting: probe => (probe.state()?.isGenerating ? 'Building your world…' : ''),
        },
        {
          id: 'view',
          title: 'Switch the map view',
          text: 'In World → Map, open Map layers and choose another map: the climate, the biomes, the peoples.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#layer-bar', '.world-task-button[data-world-task="maps"]'],
          /* The map library is a drawer, opened from the rail's Maps. */
          prepare: probe => {
            if (!probe.visible('#layer-bar')) probe.click('.world-task-button[data-world-task="maps"]');
          },
          begin: probe => ({ layer: probe.state()?.activeLayer }),
          done: (probe, memory) => probe.tabActive('studio')
            && probe.state()?.activeLayer !== memory.layer,
        },
        {
          id: 'place',
          title: 'Double-click a place',
          text: 'Double-click any land on the map. The Map cell inspector says what is there and why.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#map-container'],
          prepare: probe => probe.revealPhoneMap?.(),
          begin: probe => {
            probe.revealPhoneMap?.();
            return { shown: probe.visible('#cell-inspector'), title: probe.textOf('#cell-inspector-title') };
          },
          done: (probe, memory) => probe.visible('#cell-inspector')
            && (!memory.shown || probe.textOf('#cell-inspector-title') !== memory.title),
        },
        {
          id: 'sculpt',
          title: 'Sculpt a hill and rebuild',
          text: 'Open Sculpt terrain, choose Peak and click the land to raise a hill. Then choose {review}, then Apply and re-simulate: only the area around your edit is rebuilt.',
          tab: 'studio',
          needsWorld: true,
          targets: probe => {
            if (!probe.open('#editor-toolbar')) return ['#btn-open-sculptor'];
            if (probe.pending() === 0) {
              return probe.pressed('#editor-toolbar .editor-tool-btn[data-tool="mountain"]')
                ? ['#map-container']
                : ['#editor-toolbar .editor-tool-btn[data-tool="mountain"]', '#editor-toolbar'];
            }
            return ['#btn-apply-resimulate'];
          },
          begin: () => ({ sculpted: false, rebuilding: false }),
          done: (probe, memory) => {
            if (probe.pending() > 0) memory.sculpted = true;
            if (memory.sculpted && probe.state()?.isGenerating) memory.rebuilding = true;
            return memory.rebuilding && !probe.state()?.isGenerating && probe.pending() === 0;
          },
          waiting: (probe, memory) => (memory.rebuilding && probe.state()?.isGenerating
            ? 'Rebuilding the area around your edit…' : ''),
        },
        {
          id: 'town',
          title: 'Name a town',
          text: 'Double-click a town on the map. In the inspector, choose Rename beside its name, type a new one and choose Rename everywhere.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#cell-inspector [data-cell-name-entity]', '#map-container'],
          begin: probe => ({ revision: probe.state()?.activeWorldData?.names_revision }),
          done: (probe, memory) => {
            const revision = probe.state()?.activeWorldData?.names_revision;
            return revision !== undefined && revision !== memory.revision;
          },
        },
        {
          id: 'write',
          title: 'Write two lines with a link',
          text: 'In Write → Manuscript, start a book and add a chapter if there is none, then write two lines in the chapter. Type [[ and choose a place to link it.',
          tab: 'manuscript',
          needsWorld: true,
          targets: ['#manuscript-editor-pane', '[data-manuscript-empty-action]', '#manuscript-new-book'],
          begin: probe => ({ text: probe.chapterText() }),
          done: (probe, memory) => {
            const text = probe.chapterText();
            return text !== memory.text && hasTwoLinesAndLink(text);
          },
        },
        {
          id: 'export',
          title: 'Export a PNG',
          text: 'In World → Map, open Export and choose a projection under Current map in a projection. The PNG downloads.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#export-dropdown-menu .export-chooser', '#btn-export-dropdown'],
          prepare: probe => probe.openExport(),
          done: probe => probe.clicked('#export-dropdown-menu [data-projection]'),
        },
      ]),
    });

    const GAME_MASTER = Object.freeze({
      id: 'game-master',
      name: 'For game masters',
      steps: Object.freeze([
        {
          id: 'campaign',
          title: 'Start a campaign',
          text: 'In World → Campaign, choose New campaign. It keeps what your players know apart from what you know.',
          tab: 'campaign',
          needsWorld: true,
          targets: ['#campaign-new'],
          done: probe => probe.visible('#campaign-editor'),
        },
        {
          id: 'calendar',
          title: 'Design a calendar',
          text: 'Under At the table, choose Design calendars to name the months, weekdays and festivals your table counts in.',
          tab: 'campaign',
          needsWorld: true,
          targets: ['#campaign-calendar-design', '#campaign-table-panel'],
          done: probe => probe.clicked('#campaign-calendar-design') || probe.changed('#campaign-calendar'),
        },
        {
          id: 'today',
          title: 'Read the Today card',
          text: 'Choose Next day. The Today card gives the date and the weather where the party stands.',
          tab: 'campaign',
          needsWorld: true,
          targets: ['#campaign-clock-next', '#campaign-today'],
          done: probe => probe.clicked('#campaign-clock-next, #campaign-clock-advance'),
        },
        {
          id: 'combat',
          title: 'Run a scene with a combat',
          text: 'In Scene Studio, open or draw a battle map and choose Play on tabletop. Add tokens, then choose Roll the rest or Next turn: the turn order is a combat tracker.',
          tab: probe => (probe.tabActive('tabletop') ? 'tabletop' : 'scenes'),
          needsWorld: true,
          /* The tabletop is a frame of its own; on it the card outlines
             nothing and says what it is waiting for. */
          targets: probe => (probe.tabActive('tabletop') ? [] : ['#world-scenes']),
          done: probe => probe.tableFought(),
          waiting: probe => (probe.tabActive('tabletop')
            ? 'Waiting for initiative or a turn on the tabletop…' : ''),
          // The table's own controls fill its right-hand column.
          corner: probe => (probe.tabActive('tabletop') ? 'bottom-left' : ''),
        },
        {
          id: 'sheet',
          title: 'Print the session sheet',
          text: 'Back in World → Campaign, under At the table, choose Print the session sheet: one page with the date, the weather, supplies, secrets and encounters.',
          tab: 'campaign',
          needsWorld: true,
          targets: ['#campaign-session-sheet', '#campaign-table-panel'],
          done: probe => probe.clicked('#campaign-session-sheet'),
        },
      ]),
    });

    const NOVELIST = Object.freeze({
      id: 'novelist',
      name: 'For novelists',
      steps: Object.freeze([
        {
          id: 'book',
          title: 'Start a book',
          text: 'In Write → Manuscript, choose New book (under Manage once you have a book) and give it a title.',
          tab: 'manuscript',
          needsWorld: true,
          /* With a book open, New book waits behind the column's Manage. */
          targets: ['#manuscript-new-book', '[data-manuscript-empty-action]',
                    '#write-rail-book-menu > summary'],
          done: probe => probe.clicked('#manuscript-new-book, [data-manuscript-empty-action]'),
        },
        {
          id: 'chapter',
          title: 'Add a chapter',
          text: 'Choose Add chapter. Each chapter is a page in your world’s vault.',
          tab: 'manuscript',
          needsWorld: true,
          targets: ['#manuscript-new-chapter'],
          done: probe => probe.clicked('#manuscript-new-chapter'),
        },
        {
          id: 'corkboard',
          title: 'Lay out the corkboard',
          text: 'Under Book tools, choose Outline, then Corkboard: every scene as an index card you can move.',
          tab: 'manuscript',
          needsWorld: true,
          targets: probe => (probe.visible('#manuscript-outline')
            ? ['#manuscript-outline-corkboard']
            : ['#manuscript-outline-toggle', '#write-book-menu > summary']),
          done: probe => probe.attribute('#manuscript-outline-corkboard', 'aria-pressed') === 'true',
        },
        {
          id: 'book-map',
          title: 'Make a book map',
          text: 'In the Style tab, Book map draws a black-and-white map sized to your trim. Place it in the chapter or download it.',
          tab: 'manuscript',
          needsWorld: true,
          targets: ['#manuscript-book-map', '#manuscript-side-tabs [data-side-tab="style"]'],
          prepare: probe => probe.click('#manuscript-side-tabs [data-side-tab="style"]'),
          done: probe => probe.clicked('[data-book-map]'),
        },
        {
          id: 'export',
          title: 'Export the book',
          text: 'Under Book tools, choose a format in Export book: Word, EPUB, a web page and more.',
          tab: 'manuscript',
          needsWorld: true,
          targets: ['#manuscript-export', '#write-book-menu > summary'],
          done: probe => probe.changed('#manuscript-export'),
        },
      ]),
    });

    const MAP_MAKER = Object.freeze({
      id: 'map-maker',
      name: 'For map-makers',
      steps: Object.freeze([
        {
          id: 'studio',
          title: 'Open Render Studio',
          text: 'In World → Map, open Tools and choose Render Studio. It changes how the world is drawn, never what it is.',
          tab: 'studio',
          needsWorld: true,
          /* The map dock keeps Render Studio in its Tools menu. */
          targets: ['#btn-open-render', '#map-tools-menu > summary'],
          prepare: probe => probe.unfold('#map-tools-menu'),
          done: probe => probe.open('#render-studio'),
        },
        {
          id: 'recipe',
          title: 'Choose a recipe',
          text: 'Pick a Map recipe for a whole look at once, or name your own and choose Save recipe.',
          tab: 'studio',
          needsWorld: true,
          /* Render Studio opens on its Look tab, where the recipe is. */
          targets: ['#render-recipe', '#render-task-look', '#render-studio'],
          prepare: probe => {
            probe.unfold('#render-studio');
            if (!probe.visible('#render-recipe')) probe.click('#render-task-look');
          },
          done: probe => probe.changed('#render-recipe') || probe.clicked('#btn-render-save-recipe'),
        },
        {
          id: 'furniture',
          title: 'Add map furniture',
          text: 'In Render Studio’s Layers tab, turn on the compass rose, scale bar, cartouche or legend, then drag it on the preview.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#render-layers', '#render-task-layers', '#render-studio'],
          prepare: probe => {
            probe.unfold('#render-studio');
            if (!probe.visible('#render-layers')) probe.click('#render-task-layers');
          },
          done: probe => probe.changed('#render-layers') || probe.clicked('[data-furniture-handle]'),
        },
        {
          id: 'large-map',
          title: 'Make a Large map',
          text: 'Open Export and choose Large map: the whole world at up to 16K, drawn tile by tile.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#btn-dl-large-map', '#btn-export-dropdown'],
          prepare: probe => probe.openExport(),
          done: probe => probe.clicked('#btn-dl-large-map'),
        },
        {
          id: 'cmyk',
          title: 'Bind a CMYK PDF',
          text: 'Open Export, choose Bound atlas PDF and set Colour to Print (CMYK) for a print shop.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#atlas-pdf-colour', '#btn-dl-atlas-pdf', '#btn-export-dropdown'],
          prepare: probe => { if (!probe.visible('#atlas-pdf-colour')) probe.openExport(); },
          done: probe => probe.changed('#atlas-pdf-colour') && probe.value('#atlas-pdf-colour') === 'cmyk',
        },
      ]),
    });

    /* --- the focus tours ------------------------------------------------
       A minute's walk through where one kind of work is, offered once as a
       newcomer puts a workspace focus first (first-run-tour.js) and started
       again from Help and the command palette ("Tour for my focus"). Unlike
       the tutorials above, a focus tour does nothing but show: each step
       opens the real place (`tab`, `prepare`), outlines the control and
       says what it is for in a sentence. Next goes on and Skip leaves it.
       No step is ever done by itself, and the place is not kept: started
       again, it starts from its first step. Every step works on the world
       that is open. If none is open, the tour says so. */
    const NEVER = () => false;

    const FOCUS_NOVELIST = Object.freeze({
      id: 'focus-novelist',
      focus: 'novelist',
      spotlight: true,
      name: 'A minute for novelists',
      next: 'novelist',
      steps: Object.freeze([
        {
          id: 'place-page',
          title: 'Every place has a page',
          text: 'The Compendium keeps a page for each realm, town, river and people, linked to the others. Its history, its peoples and your own notes are on it.',
          tab: 'dossier',
          needsWorld: true,
          targets: ['#dossier-content > h2', '#codex-category-list [data-view="gazetteer"]'],
          prepare: probe => {
            if (!probe.pressed('#codex-category-list [data-view="gazetteer"]')) {
              probe.click('#codex-category-list [data-view="gazetteer"]');
            }
          },
          done: NEVER,
        },
        {
          id: 'manuscript',
          title: 'Write beside the world',
          text: 'Write › Manuscript holds your books chapter by chapter, with the world’s map and facts at hand. New book starts one.',
          tab: 'manuscript',
          needsWorld: true,
          targets: ['#manuscript-editor-pane', '[data-manuscript-empty-action]', '#manuscript-new-book'],
          done: NEVER,
        },
        {
          id: 'link',
          title: 'Link a place with [[',
          text: 'In a chapter, type [[ and choose a place. Its name becomes a link to its page, and the scene knows where it happens.',
          tab: 'manuscript',
          needsWorld: true,
          targets: ['#manuscript-editor-pane', '[data-manuscript-empty-action]', '#manuscript-new-book'],
          done: NEVER,
        },
        {
          id: 'checks',
          title: 'Check the continuity',
          text: 'Insights › Run checks reads the book against the world: broken links, names spelled two ways, journeys too fast and scene days that clash.',
          tab: 'manuscript',
          needsWorld: true,
          targets: ['#manuscript-checks-run', '#manuscript-side-tabs [data-side-tab="insights"]'],
          prepare: probe => {
            if (!probe.visible('#manuscript-checks-run')) probe.click('#manuscript-side-tabs [data-side-tab="insights"]');
          },
          done: NEVER,
        },
      ]),
    });

    const FOCUS_GM = Object.freeze({
      id: 'focus-gm',
      focus: 'gm',
      spotlight: true,
      name: 'A minute for game masters',
      next: 'game-master',
      steps: Object.freeze([
        {
          id: 'starter',
          title: 'Start from a campaign starter',
          text: 'World › Campaign offers campaigns seeded from this world: a hexcrawl, an intrigue, a quest, a voyage or a one-shot. Start one, or begin with New campaign.',
          tab: 'campaign',
          needsWorld: true,
          targets: ['#campaign-starters [data-campaign-starter]', '#campaign-empty-action', '#campaign-new'],
          done: NEVER,
        },
        {
          id: 'tabletop',
          title: 'Play on the tabletop',
          text: 'Open tabletop puts the map on a table of its own. There, Invite players gives each player a link for their phone, and Ambience plays the day’s weather and the time of day.',
          tab: 'campaign',
          needsWorld: true,
          targets: ['#campaign-open-tabletop', '#campaign-desk-toggle'],
          // On a narrow window the campaign desk is a drawer, opened here.
          prepare: probe => {
            if (!probe.visible('#campaign-open-tabletop')
                && probe.attribute('#campaign-desk-toggle', 'aria-expanded') === 'false') {
              probe.click('#campaign-desk-toggle');
            }
          },
          done: NEVER,
        },
        {
          id: 'props',
          title: 'Print a broadsheet',
          text: 'Export › In-world props opens the Props Studio: a town’s broadsheet with its news, weather and prices, a royal charter or a wanted poster, on A4 or Letter.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#btn-dl-props', '#btn-export-dropdown'],
          prepare: probe => probe.openExport(),
          done: NEVER,
        },
      ]),
    });

    const FOCUS_CARTOGRAPHER = Object.freeze({
      id: 'focus-cartographer',
      focus: 'cartographer',
      spotlight: true,
      name: 'A minute for map-makers',
      next: 'map-maker',
      steps: Object.freeze([
        {
          id: 'look',
          title: 'Choose a map look',
          text: 'Map appearance › Map look draws the same world in another style: parchment, ink and wash, a night atlas and more. The world itself does not change.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#map-style-select', '#map-view-menu > summary'],
          prepare: probe => probe.unfold('#map-view-menu'),
          done: NEVER,
        },
        {
          id: 'ramps',
          title: 'Colour ramps of your own',
          text: 'On a map drawn as a gradient, such as Temperature, the map key’s Edit colour ramps makes gradients of your own. They are kept with this world.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#map-layer-legend [data-colour-ramps-open]', '#map-layer-legend'],
          // A map with a colour gradient, if the one open has none.
          prepare: probe => {
            if (!probe.visible('#map-layer-legend [data-colour-ramps-open]')) probe.selectMapView('temperature');
          },
          done: NEVER,
        },
        {
          id: 'vectors',
          title: 'Reshape the geography',
          text: 'Tools › Geography holds Edit vectors: drag the nodes of a border, a coast, a river, a road or a sea lane to reshape it on the map.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#btn-vector-editor', '#map-tools-menu > summary'],
          prepare: probe => probe.unfold('#map-tools-menu'),
          done: NEVER,
        },
        {
          id: 'export',
          title: 'Export the map',
          text: 'Export has every format: a PNG in any projection, a Large map up to 16K, a bound atlas PDF, and SVG for an illustration program.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#export-dropdown-menu .export-chooser', '#btn-export-dropdown'],
          prepare: probe => probe.openExport(),
          done: NEVER,
        },
      ]),
    });

    const FOCUS_WORLDBUILDER = Object.freeze({
      id: 'focus-worldbuilder',
      focus: 'worldbuilder',
      spotlight: true,
      name: 'A minute for worldbuilders',
      next: 'first-world',
      steps: Object.freeze([
        {
          id: 'inspect',
          title: 'Ask any place why',
          text: 'Double-click any land on the map. The inspector says what is there and why: its rainfall against its latitude, its strongest cause and where the air came from.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#cell-inspector', '#map-container'],
          done: NEVER,
        },
        {
          id: 'cataclysm',
          title: 'Play a cataclysm',
          text: 'Tools › Simulation › Cataclysm Lab plays a supervolcano, an asteroid, an earthquake or a rising sea over your world. Nothing changes until you keep it.',
          tab: 'studio',
          needsWorld: true,
          targets: ['#btn-cataclysm-lab', '#map-tools-menu > summary'],
          prepare: probe => {
            probe.unfold('#map-tools-menu');
            // Under a focus that leads with other tools, it waits behind
            // the menu's Other tools, which only shows more of the menu.
            if (!probe.visible('#btn-cataclysm-lab')) {
              probe.click('#map-tools-menu [data-focus-more][aria-expanded="false"]');
            }
          },
          done: NEVER,
        },
        {
          id: 'studios',
          title: 'The Compendium’s studios',
          text: 'Under Studios: arms and flags, tokens, dynasties, faith and language trees, and tongues with their scripts, each made from this world. Magic systems, pantheons and factions are written under Your writing.',
          tab: 'dossier',
          needsWorld: true,
          targets: ['#codex-category-list [data-codex-group="studios"]'],
          done: NEVER,
        },
        {
          id: 'search',
          title: 'Jump anywhere',
          text: 'Ctrl or ⌘ K searches everything as you type: places, characters, lore, Chronicle events and your manuscript. Enter goes there.',
          needsWorld: false,
          targets: ['#ask-bar', '#rail-search'],
          done: NEVER,
        },
      ]),
    });

    const FOCUS_TOURS = Object.freeze({
      novelist: FOCUS_NOVELIST,
      gm: FOCUS_GM,
      cartographer: FOCUS_CARTOGRAPHER,
      worldbuilder: FOCUS_WORLDBUILDER,
    });

    /* The tour for a focus; Everything puts nothing first, so has none. */
    function focusTour(focus) {
      return FOCUS_TOURS[String(focus || '').split('+')[0]]?.id || null;
    }

    function toolGuide(id, name, tab, opener, needsWorld, frame, rows) {
      return {id: 'tool-' + id, name, tab, opener, frame, spotlight: true, steps:
        rows.map(([title, selector, text], index) => ({
          id: id + '-' + (index + 1), title, text, targets: selector.split(', '), tab, needsWorld, done: NEVER,
        }))};
    }

    const TOOL_GUIDES = [
      toolGuide("cataclysm", "Cataclysm Lab", "studio", "#btn-cataclysm-lab", true, null, [
        ["Cataclysm", "#cataclysm-kinds button", "Choose the event you want to place."],
        ["Choose on the map", "#btn-cataclysm-pick", "Pick the origin on the map or enter coordinates."],
        ["Play it", "#btn-cataclysm-run", "Play the event and inspect the affected places before keeping it."],
      ]),
      toolGuide("contagion", "Contagion map", "studio", "#btn-contagion-map", true, null, [
        ["Spreading", "#travel-contagion-kind", "Choose what travels between settlements."],
        ["Starts in", "#travel-contagion-origin", "Select the starting town and adjust the season."],
        ["Let it spread", "#travel-contagion-start", "Run the map to read arrival dates along the routes."],
      ]),
      toolGuide("props", "Props Studio", "studio", "#btn-dl-props", true, null, [
        ["Props Studio", "#props-studio-kind", "Choose a handout and the place or person it comes from."],
        ["Paper", "#props-studio-paper", "Set the paper size and look for your table."],
        ["Preview", "#props-studio-show", "Check the first page before downloading the printable file."],
      ]),
      toolGuide("canvas", "Story canvas", "campaign", "#campaign-story-canvas", true, null, [
        ["New canvas", "[data-sc-first], #story-canvas-new", "Choose an existing board or create one for this story."],
        ["Sticky note", "[data-sc-add=\"note\"], #story-canvas-name, #story-canvas-new", "On a board, pin notes and link clues with labelled arrows."],
        ["Player view", "#story-canvas-player, #story-canvas-import", "Check the player view before exporting a board with hidden clues."],
      ]),
      toolGuide("sites", "Ship or dungeon", "scenes", "#scene-site-open", false, "scenes-frame", [
        ["What to build", "#scene-site-kind", "Choose a ship or a dungeon to plan its decks or floors."],
        ["Variant", "#scene-site-variant", "Change the variant for a different plan of the same kind."],
        ["Preview", "#scene-site-preview", "Review the rooms and stairs before creating the editable scenes."],
      ]),
      toolGuide("series", "Series hub", "archive", "#btn-open-series", false, null, [
        ["New series name", "#series-new-name", "Name a setting that two or more worlds share."],
        ["Create series", "#series-create-btn", "Create the series when ready, then add worlds from your Library."],
        ["Series", "#series-select, #series-new-name", "Choose a series to connect places, draw routes and align calendars."],
      ]),
      toolGuide("styles", "Style packs", "studio", "#btn-dl-style-pack", true, null, [
        ["Built-in styles", "#style-packs-presets button", "Choose a built-in style to preview its changes."],
        ["Style packs", "#style-packs-preview, #style-packs-presets", "Inspect the preview before applying it. Undo restores the previous style."],
        ["Share this world’s style", "#style-packs-name", "Give the current style a name to export it for another world."],
      ]),
      toolGuide("tiles", "Interlocking map tiles", "studio", "#btn-dl-print-tiles", true, null, [
        ["Shape", "#print-tiles-shape", "Choose square or hex tiles for the relief."],
        ["Tile size, mm", "#print-tiles-tile-mm", "Set the tile size to fit your printer bed."],
        ["Download tiles", "#print-tiles-download", "Review the tile count and fit before downloading the models and assembly sheet."],
      ]),
    ];

    const TUTORIALS = Object.freeze([FIRST_WORLD, GAME_MASTER, NOVELIST, MAP_MAKER,
      FOCUS_NOVELIST, FOCUS_GM, FOCUS_CARTOGRAPHER, FOCUS_WORLDBUILDER, ...TOOL_GUIDES]);
    /* What the last card of any tutorial offers next. */
    const NEXT_STEPS = Object.freeze(['game-master', 'novelist', 'map-maker']);

    function tutorialNamed(id) {
      return TUTORIALS.find(tutorial => tutorial.id === id) || null;
    }

    function readProgress(storage) {
      if (!storage) return null;
      try {
        const saved = JSON.parse(storage.getItem(PROGRESS_KEY) || 'null');
        const tutorial = tutorialNamed(saved?.tutorial);
        if (!tutorial || tutorial.spotlight) return null;
        const step = Math.max(0, Math.min(Number(saved.step) || 0, tutorial.steps.length - 1));
        return { tutorial: tutorial.id, step };
      } catch (_error) { return null; }
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const storage = context.storage || null;
      const appState = context.state || (() => null);
      const go = context.go || (() => {});
      const selectMapView = context.selectMapView || (() => {});
      const onProgress = context.onProgress || (() => {});
      const later = context.setTimeout || ((callback, delay) => setTimeout(callback, delay));
      const every = context.setInterval || ((callback, delay) => setInterval(callback, delay));
      const stopEvery = context.clearInterval || (handle => clearInterval(handle));

      let tutorial = null;
      let index = 0;
      let finished = false;
      let memory = {};
      let open = false;
      let timer = null;
      let outlined = null;
      let status = '';
      /* Clicks and changes on the page since this step opened, as the
         elements they landed on; `clicked`/`changed` match them against a
         step's selectors. */
      let clicks = [];
      let changes = [];
      /* What Show me unfolded for this step, so the step can fold it back
         when it is over: a closed menu or group ({ details }), a place whose
         "More" entry Tools shown was holding shut ({ scope }), a control
         Essentials hides outright ({ held }). */
      let folds = [];
      /* True while the card presses a control itself, so its own clicks
         are not taken for the reader's. */
      let acting = false;
      /* The tabletop's display channel while the combat step listens to it,
         and whether a fight has started on it since the step opened. */
      let table = null;
      let fought = false;
      let initialized = false;

      function node(id) { return doc.getElementById?.(id) || null; }
      function query(selector) {
        try {
          return doc.querySelector?.(selector)
            || (tutorial?.frame && node(tutorial.frame)?.contentDocument?.querySelector(selector)) || null;
        } catch (_error) { return null; }
      }

      function shown(element) {
        if (!element || element.hidden) return false;
        if (element.closest?.('.hidden, [hidden], [aria-hidden="true"]')) return false;
        const rects = element.getClientRects?.();
        if (rects && !rects.length) return false;
        const box = element.getBoundingClientRect?.();
        return !box || box.width > 0 || box.height > 0;
      }

      function matches(rows, selector) {
        return rows.some(element => {
          try { return Boolean(element?.closest?.(selector)); } catch (_error) { return false; }
        });
      }

      function quietly(action) {
        acting = true;
        try { return action(); } finally { acting = false; }
      }

      function openDetails(element) {
        if (!element || element.tagName !== 'DETAILS' || element.open) return;
        element.open = true;
        folds.push({ details: element });
      }

      const probe = Object.freeze({
        state: () => appState(),
        el: query,
        visible: selector => shown(query(selector)),
        value: selector => String(query(selector)?.value ?? ''),
        checked: selector => Boolean(query(selector)?.checked),
        open: selector => Boolean(query(selector)?.open),
        pressed: selector => query(selector)?.classList?.contains('active')
          || query(selector)?.getAttribute?.('aria-pressed') === 'true',
        attribute: (selector, name) => query(selector)?.getAttribute?.(name) ?? null,
        textOf: selector => String(query(selector)?.textContent || '').trim(),
        tabActive: id => Boolean(node(`tab-${id}`)?.classList?.contains('active')),
        createView: () => node('tab-explorer')?.dataset?.createView || '',
        /* What Create's chooser beside the brief still asks before Search
           candidates answers: 'path' (how to begin), 'purpose' (what the
           world is for), or '' once it has been answered. */
        createAsking: () => {
          const start = query('#tab-explorer .create-start');
          return shown(start) ? String(start.dataset?.createQuestion || '') : '';
        },
        /* Create is on a page of its own that has no brief and no candidates:
           Region world, or a disc, a ring or a flat sheet. */
        createElsewhere: () => !shown(query('#brief-thesis')) && !shown(query('#create-start-choices'))
          && shown(query('#tab-explorer .create-route-segment:is([data-create-segment="region"], '
            + '[data-create-segment="shapes"])[aria-pressed="true"]')),
        worldIds: () => (appState()?.savedWorlds || [])
          .map(world => world?.id ?? world?.world_id).filter(Boolean).map(String),
        pending: () => pendingEdits(win),
        /* The chapter as written: the rich editor when it is mounted, its
           plain textarea otherwise. */
        chapterText: () => {
          const mount = node('manuscript-editor-mount');
          if (mount && !mount.classList?.contains('hidden')) return String(mount.innerText ?? mount.textContent ?? '');
          return String(node('manuscript-editor')?.value || '');
        },
        /* Whether initiative was rolled or a turn begun on the tabletop
           since the step opened. */
        tableFought: () => {
          hearTable();
          return fought;
        },
        clicked: selector => matches(clicks, selector),
        changed: selector => matches(changes, selector),
        click: selector => quietly(() => query(selector)?.click?.()),
        revealPhoneMap: () => {
          if (win.matchMedia?.('(max-width: 620px)')?.matches && shown(node('btn-close-map-library'))) {
            quietly(() => node('btn-close-map-library').click());
          }
        },
        /* The World map's Export menu, opened by its own button so it
           closes the way it always does. */
        openExport: () => {
          if (node('export-dropdown-menu')?.classList?.contains('hidden')) {
            quietly(() => node('btn-export-dropdown')?.click?.());
          }
        },
        /* Opened here, a menu or panel is folded again with the step
           unless the reader used it. */
        unfold: selector => openDetails(query(selector)),
        selectMapView: view => quietly(() => selectMapView(view)),
      });

      function step() { return tutorial?.steps[index] || null; }
      /* A focus tour, which shows each place itself (see the focus tours). */
      function spotlight() { return Boolean(tutorial?.spotlight); }
      /* The step a focus tour last showed, so a world that opens while a
         step waits for one is shown at once. */
      let shownStep = -1;

      function hasWorld() {
        const state = appState();
        return Boolean(state?.activeWorldId && (!tutorial?.opener || state.quietWorldId !== state.activeWorldId));
      }

      let toolReady = false, toolOpened = false, cardHome = null;
      function openTool() {
        if (!open || finished || !tutorial?.opener || !toolReady || toolOpened || !probe.tabActive(tutorial.tab)) return;
        const trigger = query(tutorial.opener);
        if (!trigger || trigger.disabled) return;
        toolOpened = true;
        if (!shown(query(tutorial.steps[0].targets[0]))) quietly(() => trigger.click());
      }

      function restoreCard() {
        if (!cardHome) return;
        const {card, parent, sibling, dialog, onClose} = cardHome;
        cardHome = null;
        dialog.removeEventListener('close', onClose);
        parent.insertBefore(card, sibling?.parentNode === parent ? sibling : null);
      }

      function followDialog(element) {
        const dialog = element?.closest?.('dialog[open]');
        if (!tutorial?.opener || !dialog || dialog.ownerDocument !== doc || cardHome?.dialog === dialog) return;
        restoreCard();
        const card = node('guided-tutorial');
        const onClose = () => close();
        cardHome = {card, parent: card.parentNode, sibling: card.nextSibling, dialog, onClose};
        dialog.append(card);
        dialog.addEventListener('close', onClose);
      }

      function targetsOf(current) {
        if (!current) return [];
        if (current.needsWorld && !hasWorld()) {
          return ['#btn-dock-open', '#archive-grid [data-ui-action="open-world"]',
                  '#archive-grid [data-open-workspace="discover"]'];
        }
        const rows = typeof current.targets === 'function' ? current.targets(probe) : current.targets;
        return Array.isArray(rows) ? rows : [];
      }

      /* The first of the step's controls that is on screen. */
      function target() {
        for (const selector of targetsOf(step())) {
          const element = query(selector);
          if (shown(element)) return element;
        }
        return null;
      }

      function reducedMotion() {
        if (doc.documentElement?.getAttribute?.('data-motion') === 'reduced') return true;
        return Boolean(win.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
      }

      function outline(element) {
        if (element) followDialog(element);
        if (outlined === element) return;
        outlined?.classList?.remove('tutorial-target');
        outlined?.removeAttribute?.('data-tutorial-target');
        outlined = element || null;
        outlined?.classList?.add('tutorial-target');
        outlined?.setAttribute?.('data-tutorial-target', step()?.id || '');
      }

      function save() {
        // A focus tour is a minute long and starts again from its start;
        // the tutorial a reader closed keeps its place.
        if (!storage || spotlight()) return;
        try {
          if (tutorial && !finished) {
            storage.setItem(PROGRESS_KEY, JSON.stringify({ tutorial: tutorial.id, step: index }));
          } else {
            storage.removeItem(PROGRESS_KEY);
          }
        } catch (_error) { /* a blocked store only means it cannot resume */ }
        onProgress(readProgress(storage));
      }

      /* The tabletop runs in its own frame and tells the windows following
         it what changed on a BroadcastChannel named after the table's
         channel id, which it writes into its address once a scene is open.
         The combat step listens there for as long as it is the step. */
      function hearTable() {
        let channel = '';
        try {
          const address = node('tabletop-frame')?.contentWindow?.location?.search || '';
          channel = new URLSearchParams(address).get('channel') || '';
        } catch (_error) { channel = ''; }
        if (!/^[a-f0-9]{32}$/.test(channel) || table?.channel === channel) return;
        const Channel = context.BroadcastChannel || globalThis.BroadcastChannel;
        if (typeof Channel !== 'function') return;
        stopHearingTable();
        const bus = new Channel(`cartovox-tabletop-${channel}`);
        bus.onmessage = event => {
          if (!COMBAT_ACTIONS.includes(event?.data?.action)) return;
          fought = true;
          later(tick, 0);
        };
        table = { channel, bus };
      }

      function stopHearingTable() {
        table?.bus?.close?.();
        table = null;
        fought = false;
      }

      function depthOpen(scope) {
        return String(node('app')?.dataset?.depthOpen || '').split(/\s+/).includes(scope);
      }

      /* Put back what Show me unfolded for the step that is ending. What the
         reader clicked or changed inside since is theirs now and stays as
         they left it; so does anything they folded again themselves. */
      function foldBack() {
        const used = [...clicks, ...changes];
        const inside = element => used.some(row => Boolean(element?.contains?.(row)));
        for (const fold of folds.splice(0).reverse()) {
          if (fold.details) {
            if (fold.details.open && !inside(fold.details)) fold.details.open = false;
          } else if (fold.held) {
            if (!inside(fold.held)) fold.held.setAttribute('data-depth', 'advanced');
          } else if (fold.scope && depthOpen(fold.scope)
                     && !matches(used, `[data-depth-scope="${fold.scope}"], [data-depth-more="${fold.scope}"]`)) {
            quietly(() => query(`[data-depth-more="${fold.scope}"]`)?.click?.());
          }
        }
      }

      function begin() {
        foldBack();
        stopHearingTable();
        clicks = [];
        changes = [];
        const current = step();
        memory = current?.begin?.(probe) || {};
      }

      /* --- the card ------------------------------------------------------- */
      function place() {
        const card = node('guided-tutorial');
        if (!card || card.classList.contains('hidden')) return;
        const placement = win.AtlasGuidePlacement;
        const rect = outlined?.getBoundingClientRect?.();
        // A left corner stands beside the workspace rail, not over it.
        const inset = placement?.insetFor?.(doc);
        if (inset) card.style.setProperty('--guide-left', `${inset.left}px`);
        const box = card.getBoundingClientRect();
        const dock = query('.map-hud')?.getBoundingClientRect?.();
        // An open Tools grid or Export menu stands above the dock, outside
        // its box; the card kept clear of the dock but sat on the menu.
        const menus = [...(doc.querySelectorAll?.(
          '#map-tools-menu[open] > :not(summary), #export-dropdown-menu:not(.hidden)') || [])]
          .map(menu => menu.getBoundingClientRect());
        // A guide launched on the spread must leave both Shape and the
        // direct route to Build reachable, including the footer's Back.
        const foot = query('#tab-explorer.active .create-stage:not([hidden]) > .create-stage-foot:has(#btn-candidate-shape:not([hidden]), #btn-build-shape:not([hidden]))');
        const footer = foot?.getBoundingClientRect?.();
        if (footer?.width) menus.push(footer);
        const viewport = { width: win.innerWidth || 1280, height: win.innerHeight || 800 };
        if (!placement || !rect || (!rect.width && !rect.height)) {
          // Nothing outlined: the step's own corner, else the first corner
          // clear of the map dock, whose Tools button the bottom-right covered.
          card.dataset.corner = (!footer?.width && !finished && step()?.corner?.(probe))
            || (placement ? placement.bestCorner({ width: box.width, height: box.height }, [dock, ...menus], viewport, inset).corner
              : 'bottom-right');
          card.classList.remove('is-stood-aside');
          return;
        }
        const chosen = placement.bestCorner(
          { width: box.width, height: box.height }, [rect, dock, ...menus], viewport, inset);
        card.dataset.corner = chosen.corner;
        card.classList.toggle('is-stood-aside', !chosen.clear);
      }

      function setText(id, text) {
        const element = node(id);
        if (element) element.textContent = text;
      }

      function render() {
        const card = node('guided-tutorial');
        if (!card) return;
        card.classList.toggle('hidden', !open);
        card.setAttribute('aria-hidden', String(!open));
        if (!open || !tutorial) return;
        card.dataset.tutorial = tutorial.id;
        card.dataset.step = finished ? 'finished' : step().id;
        setText('guided-tutorial-name', t(tutorial.name));
        const paths = node('guided-tutorial-paths');
        const tour = spotlight();
        const needsWorld = !finished && step().needsWorld && !hasWorld();
        if (finished && tour) {
          setText('guided-tutorial-progress', t('Done'));
          setText('guided-tutorial-title', t(tutorial.opener ? 'Guide complete' : 'That was the minute'));
          setText('guided-tutorial-text', tutorial.opener ? t('Close the guide to keep working in this tool.') : t('Everything it showed works on any world you open, and the rest of CartoVox is one click away. For steps you do yourself, try a guided tutorial, or close this card.'));
          setText('guided-tutorial-status', '');
        } else if (finished) {
          setText('guided-tutorial-progress', t('Done'));
          setText('guided-tutorial-title', t(tutorial.id === FIRST_WORLD.id
            ? 'Your first world is made' : 'That is the path'));
          setText('guided-tutorial-text', t(tutorial.id === FIRST_WORLD.id
            ? 'That is the whole loop: describe, build, read, change, name, write and export. Choose a next step for what you make, or close this card.'
            : 'Every step of it works on any world you open. Try another path, or close this card.'));
          setText('guided-tutorial-status', '');
        } else if (tour) {
          const current = step();
          setText('guided-tutorial-progress', t('Step {number} of {count}',
            { number: index + 1, count: tutorial.steps.length }));
          setText('guided-tutorial-title', t(current.title));
          setText('guided-tutorial-text', needsWorld
            ? t('Open a world from the Library or choose one in Discover to continue.')
            : t(current.text));
          setText('guided-tutorial-status', '');
        } else {
          const current = step();
          setText('guided-tutorial-progress', t('Step {number} of {count}',
            { number: index + 1, count: tutorial.steps.length }));
          setText('guided-tutorial-title', t(current.title));
          setText('guided-tutorial-text', needsWorld
            ? t('Open a world first: choose Open the map when a build finishes, or open one from the Library.')
            : t(current.text, { review: t('Review & re-simulate') }));
          const waiting = current.waiting?.(probe, memory) || '';
          setText('guided-tutorial-status', waiting ? t(waiting) : status);
        }
        paths?.classList.toggle('hidden', !finished);
        for (const button of paths?.querySelectorAll?.('[data-tutorial-path]') || []) {
          button.hidden = button.dataset.tutorialPath === tutorial.id;
        }
        const back = node('guided-tutorial-back');
        if (back) back.disabled = finished || index === 0;
        /* A focus tour shows each place itself: Show me is there only to
           go to the Library when a step needs a world and none is open. */
        const show = node('guided-tutorial-show');
        if (show) show.textContent = tour && needsWorld ? t('Go to my worlds') : t('Show me');
        // With no worlds saved there is nothing to go to: the card offers
        // Discover instead.
        const nowhere = tour && needsWorld && !probe.worldIds().length;
        show?.classList.toggle('hidden', finished || (tour && !needsWorld) || nowhere);
        node('guided-tutorial-skip')?.classList.toggle('hidden', finished || tour);
        node('guided-tutorial-next')?.classList.toggle('hidden', finished || !tour);
        node('guided-tutorial-end')?.classList.toggle('hidden', finished || !tour);
        node('guided-tutorial-done')?.classList.toggle('hidden', !finished);
        node('guided-tutorial-example')?.classList.toggle('hidden', !(tour && needsWorld));
        setText('guided-tutorial-note', t(tour
          ? 'About a minute. Close or skip at any time; Help and the command palette start it again.'
          : 'Close at any time. Help and the command palette resume where you left off.'));
        place();
      }

      /* Look again at what the reader has done: move the outline to the
         control that is on screen now, and move on when the step is done. */
      function tick() {
        if (!open || !tutorial || finished) return;
        const current = step();
        if (current.done(probe, memory)) {
          status = t('Done: {step}', { step: t(current.title) });
          advance();
          return;
        }
        // A world opened while the step waited for one: show it there.
        if (spotlight() && shownStep !== index && !(current.needsWorld && !hasWorld())) {
          showMe();
          render();
          return;
        }
        openTool();
        const found = target();
        /* A focus tour's control that came on screen only after its menu
           drew (the Export menu's long list) is brought into view. */
        if (spotlight() && found && found !== outlined) {
          found.scrollIntoView?.({ block: 'center', behavior: reducedMotion() ? 'auto' : 'smooth' });
        }
        outline(found);
        render();
      }

      function advance() {
        if (index >= tutorial.steps.length - 1) {
          finished = true;
          foldBack();
          outline(null);
          save();
          render();
          node('guided-tutorial-title')?.focus?.();
          return;
        }
        index += 1;
        begin();
        save();
        outline(target());
        render();
        if (spotlight()) showMe();
      }

      function startTimer() {
        if (timer === null) timer = every(tick, POLL_MS);
      }

      function stopTimer() {
        if (timer !== null) stopEvery(timer);
        timer = null;
      }

      function start(id, at = 0) {
        const chosen = tutorialNamed(id) || FIRST_WORLD;
        init();
        restoreCard();
        toolReady = false;
        toolOpened = false;
        tutorial = chosen;
        index = Math.max(0, Math.min(Number(at) || 0, chosen.steps.length - 1));
        finished = false;
        status = '';
        open = true;
        shownStep = -1;
        begin();
        save();
        outline(target());
        render();
        startTimer();
        if (spotlight()) {
          node('guided-tutorial-next')?.focus?.({ preventScroll: true });
          showMe();
        } else {
          node('guided-tutorial-show')?.focus?.({ preventScroll: true });
        }
        return true;
      }

      /* Where the reader left off, or the first tutorial from its start. */
      function resume() {
        const saved = readProgress(storage);
        return saved ? start(saved.tutorial, saved.step) : start(FIRST_WORLD.id, 0);
      }

      /* Closing keeps the place: Help and the palette resume it. */
      function close() {
        const held = node('guided-tutorial')?.contains?.(doc.activeElement);
        restoreCard();
        open = false;
        stopTimer();
        foldBack();
        stopHearingTable();
        outline(null);
        render();
        if (held) doc.querySelector?.('#app [data-open-manual]')?.focus?.({ preventScroll: true });
      }

      function skip() {
        if (!tutorial || finished) return;
        status = '';
        advance();
      }

      function back() {
        if (!tutorial || finished || index === 0) return;
        index -= 1;
        status = '';
        begin();
        save();
        outline(target());
        render();
        if (spotlight()) showMe();
      }

      /* The guided path: open the workspace the step happens in, whatever
         menu or panel holds its control, and bring the control into view. */
      function showMe({ asked = false } = {}) {
        const current = step();
        if (!current || finished) return;
        const needsWorld = current.needsWorld && !hasWorld();
        const tab = typeof current.tab === 'function' ? current.tab(probe) : current.tab;
        /* A focus tour shows each step by itself, but a step waiting for a
           world goes to the Library only when the reader asks (its button
           reads Go to my worlds); the step is shown once a world opens. */
        if (spotlight() && needsWorld) {
          if (asked) go('archive');
          return;
        }
        if (tutorial.opener && !needsWorld) {
          const chosen = tutorial;
          shownStep = index;
          Promise.resolve(probe.tabActive(tab) ? undefined : go(tab)).then(() => {
            if (open && !finished && tutorial === chosen) { toolReady = true; openTool(); tick(); }
          }).catch(error => { if (tutorial === chosen && open) { status = error.message; render(); } });
          return;
        }
        if (needsWorld) go('archive');
        else if (tab && !probe.tabActive(tab)) go(tab);
        shownStep = index;
        later(() => {
          if (!needsWorld) current.prepare?.(probe);
          later(reveal, 60);
        }, 0);
      }

      /* A control Tools shown is holding back at Essentials. Where its place
         has a "More" entry, that entry is pressed, as the reader would, so
         the place shows what it holds for now; a control Essentials hides
         outright is shown on its own. Neither changes the depth
         (surface-depth.js), and the step folds both back. */
      function showHeldBack(element) {
        if (node('app')?.dataset?.surface !== 'essentials') return;
        const scope = element.closest?.('[data-depth-scope]')?.getAttribute?.('data-depth-scope');
        // The map library filters its own list and draws its own entry.
        if (scope && scope !== 'maps' && !depthOpen(scope)) {
          const more = query(`[data-depth-more="${scope}"]`);
          if (more) {
            quietly(() => more.click?.());
            folds.push({ scope });
          }
        }
        const outright = '[data-depth="advanced"]:not([data-depth-scope])';
        let held = element.closest?.(outright);
        while (held && !folds.some(fold => fold.held === held)) {
          held.removeAttribute('data-depth');
          folds.push({ held });
          held = element.closest?.(outright);
        }
      }

      function reveal() {
        let element = null;
        for (const selector of targetsOf(step())) {
          element = query(selector);
          if (element) break;
        }
        if (!element) return;
        win.AtlasCreateWorkspaceController?.revealStageOf?.(element);
        const registry = win.AtlasSurfaceRegistry;
        for (let node = element; node && node.id !== 'app'; node = node.parentElement) {
          const row = registry?.forElement(node.id);
          if (row && win.AtlasSurfaceDepth?.instance?.hidesEntry(row.id)) {
            win.AtlasSurfaceDepth.instance.revealEntry(row.id);
          }
        }
        showHeldBack(element);
        for (let parent = element.parentElement; parent; parent = parent.parentElement) {
          openDetails(parent);
          if (parent.tagName === 'MAIN' || parent.id === 'app') break;
        }
        /* Only a control that is on screen is outlined; one still behind a
           closed menu is scrolled toward, and the next look finds it. */
        const visibleTarget = target();
        (visibleTarget || element).scrollIntoView?.({ block: 'center', behavior: reducedMotion() ? 'auto' : 'smooth' });
        outline(visibleTarget);
        if (typeof visibleTarget?.focus === 'function') visibleTarget.focus({ preventScroll: true });
        render();
        later(() => {
          /* A menu that scrolls itself back as it opens (the Export menu)
             can stop a smooth scroll short: a focus tour looks again. */
          if (spotlight() && outlined && outlined === visibleTarget) {
            outlined.scrollIntoView?.({ block: 'nearest', behavior: 'auto' });
          }
          place();
          keepFocus();
        }, 520);
      }

      /* A step's control can vanish under the focus it was given: the
         Manuscript's New book is drawn, focused, then hidden once the books
         are read, and focus fell to the document. The step's control as it
         now stands takes it, or else the card's own next button. */
      function keepFocus() {
        if (!open) return;
        const held = doc.activeElement;
        if (held && held !== doc.body && held.getClientRects?.().length) return;
        const again = target();
        if (again && typeof again.focus === 'function') {
          again.focus({ preventScroll: true });
          if (doc.activeElement === again) return;
        }
        const own = ['guided-tutorial-next', 'guided-tutorial-done', 'guided-tutorial-show']
          .map(node).find(button => button && !button.classList?.contains('hidden'));
        own?.focus?.({ preventScroll: true });
      }

      function init() {
        if (initialized) return;
        initialized = true;
        const card = node('guided-tutorial');
        card?.addEventListener('click', event => {
          const path = event.target?.closest?.('[data-tutorial-path]');
          if (path) { start(path.dataset.tutorialPath, 0); return; }
          if (event.target?.closest?.('[data-panel-close]')
              || event.target?.closest?.('#guided-tutorial-done')) { close(); return; }
          if (event.target?.closest?.('#guided-tutorial-back')) { back(); return; }
          if (event.target?.closest?.('#guided-tutorial-skip')
              || event.target?.closest?.('#guided-tutorial-next')) { skip(); return; }
          // Skip, in a focus tour, leaves it.
          if (event.target?.closest?.('#guided-tutorial-end')) { close(); return; }
          if (event.target?.closest?.('#guided-tutorial-show')) showMe({ asked: true });
        });
        card?.addEventListener('keydown', event => {
          if (event.key !== 'Escape') return;
          event.stopPropagation();
          close();
        });
        /* Captured, so a control that stops its own click is still seen. */
        const record = rows => event => {
          if (!open || acting || card?.contains?.(event.target)) return;
          rows().push(event.target);
          if (rows().length > 40) rows().shift();
          later(tick, 0);
        };
        doc.addEventListener?.('click', record(() => clicks), true);
        doc.addEventListener?.('change', record(() => changes), true);
        doc.addEventListener?.('input', () => { if (open) later(tick, 0); }, true);
        win.addEventListener?.('resize', () => place());
        doc.addEventListener?.('atlas:interface-language-changed', () => render());
      }

      return {
        init, start, resume, close, skip, back, showMe, tick, render,
        isOpen: () => open,
        current: () => (tutorial ? { tutorial: tutorial.id, step: finished ? null : step().id,
                                     index, finished } : null),
        probe: () => probe,
      };
    }

    return { create, TUTORIALS, NEXT_STEPS, FOCUS_TOURS, PROGRESS_KEY, readProgress, focusTour,
             hasTwoLinesAndLink };
  }));

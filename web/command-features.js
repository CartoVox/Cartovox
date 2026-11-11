/* What the command palette answers to by name (atlas-command.js).

   "tabletop" found unrelated map layers and "settlement maker" found layer
   toggles (hands-on report, 2026-10-24): the palette knew every control's
   caption but not the names of the tools themselves. The names here come
   from the app's own registries wherever one exists -- the section tabs, the
   map tools (AtlasCommand.MAP_TOOLS), the Sculptor's tool buttons and the
   Make guides -- so a tool renamed or added there is found by its new name
   without a change in this file. The three studio pages (embedded-pages.js)
   declare no name of their own, so theirs are written here.

   What this file adds is what those registries do not say: the other words
   people use for a tool ("town generator", "VTT"), and what a studio is for.
   It loads with the palette's first opening, not with the Library. */
(function (root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCommandFeatures = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* The studio pages (embedded-pages.js PAGES), by the tab each opens in. */
  const PAGES = Object.freeze([
    Object.freeze({
      id: 'settlement', name: 'City builder', tab: 'settlement',
      where: 'World · Scene maps',
      purpose: 'Plan a village, a town or a city of up to two million people on its own ground',
      aliases: ['settlement studio', 'settlement maker', 'settlement generator', 'town generator', 'town maker',
        'town planner', 'city generator', 'village generator',
        'street plan', 'make a town'],
    }),
    Object.freeze({
      id: 'scenes', name: 'Scene Studio', tab: 'scenes',
      where: 'World · Scene maps',
      purpose: 'Draw encounter maps, rooms and interiors',
      aliases: ['scene maps', 'scene editor', 'battle map', 'battlemap', 'encounter map',
        'dungeon map', 'interior map', 'floor plan', 'furnish a room', 'draw an encounter',
        'room key', 'animated battle map', 'foundry regions'],
    }),
    Object.freeze({
      id: 'tabletop', name: 'Tabletop', tab: 'tabletop',
      where: 'World · Tabletop',
      purpose: 'Run a scene at the table: tokens, dice, initiative and fog',
      aliases: ['vtt', 'virtual tabletop', 'game table', 'play a scene', 'run a session',
        'run tonight’s session', 'initiative tracker', 'dice roller', 'fog of war', 'gm screen'],
    }),
  ]);

  /* Other names for tools the registries already name, by registry key:
     `tab:` a section tab's data-tab, `tool:` a MAP_TOOLS button id,
     `sculpt:` a Sculptor button's data-tool, `guide:` a Make guide id. */
  const ALIASES = Object.freeze({
    'tab:manuscript': ['book', 'novel', 'writing desk', 'chapters',
      // Tools inside the Manuscript: the Outline's Threads view and the Draft tab's shelf.
      'threads', 'setup and payoff', 'research shelf'],
    'tab:campaign': ['campaign planner', 'adventure', 'sessions', 'quests', 'party',
      'campaign starting points', 'start a campaign from the world'],
    'tab:chronicle': ['history', 'timeline', 'events', 'lifelines', 'character ages'],
    'tab:travel': ['journey', 'route planner', 'travel time', 'stops on the way', 'itinerary',
      'roll the road', 'road encounters'],
    'tab:history': ['plate tectonics', 'geology'],
    'tab:make': ['making guides', 'guides'],
    'tab:dossier': ['lore', 'encyclopedia', 'wiki', 'start from a template', 'add several',
      'faith question', 'say it in a tongue'],
    'tool:btn-coast-lab': ['coastline lab', 'coastal erosion'],
    'tool:btn-day-night': ['day & night', 'daylight', 'sunrise and sunset'],
    'tool:btn-open-render': ['map art', 'artwork', 'map styles', 'decorate the seas', 'sea ornaments',
      'coast style', 'symbol packs'],
    'tool:btn-lore-overlay': ['wrecks', 'hoards', 'shipwrecks', 'buried treasure'],
    'tool:btn-weather-year': ['weather', 'storms', 'seasons'],
    'tool:btn-place-finder': ['place finder', 'find a place', 'search places'],
    'sculpt:weather': ['weathering', 'age the ground'],
    'sculpt:built-island': ['artificial island', 'reclaimed land', 'man-made island'],
    'sculpt:move-island': ['relocate island', 'move continent', 'drag island'],
    'sculpt:wall': ['city wall', 'sea wall', 'rampart'],
    'sculpt:pin': ['landmark', 'point of interest'],
    'sculpt:settlement': ['place a town', 'move a town'],
    'guide:region': ['play map', 'hex map', 'hexcrawl'],
    'guide:chapter': ['map in a book', 'chapter map'],
    'guide:artwork': ['finished map', 'poster map'],
  });

  function aliases(key) {
    return ALIASES[key] || [];
  }

  /* The palette's commands for the studios, the Sculptor's tools and the
     Make guides. `context` is the palette's own way of acting (atlas-command.js):
     its document and window, tab switch, delayed step, click by id, words in
     the reader's language, a control's caption and a control's tooltip. */
  function commands({ doc, win, go, after, click, uiText, plainCaption, purposeOf, keywords = {} }) {
    // The studio's tab shows it where it was left, or at the open world.
    const pages = PAGES.map(page => ({
      id: `page:${page.id}`, group: 'Studio', label: uiText(page.name),
      hint: uiText(page.where), purpose: uiText(page.purpose),
      keywords: keywords[page.tab] || '',
      aliases: [page.name, ...page.aliases], feature: true,
      run: () => go(page.tab),
    }));
    const sculpt = [...doc.querySelectorAll('#editor-toolbar .editor-tool-btn[data-tool]')].map(button => {
      const tool = button.dataset.tool;
      return {
        id: `sculpt:${tool}`, group: 'Sculpt tool', label: plainCaption(button.querySelector('span') || button),
        hint: uiText('World · Map · Sculpt'), purpose: purposeOf(button),
        aliases: aliases(`sculpt:${tool}`), feature: true, needsWorld: true,
        run: () => {
          go('studio');
          after(() => {
            if (!doc.getElementById('editor-toolbar')?.open) click('btn-open-sculptor');
            after(() => doc.querySelector(`#editor-toolbar .editor-tool-btn[data-tool="${tool}"]`)?.click(), 120);
          }, 80);
        },
      };
    }).filter(cmd => cmd.label);
    const guides = (win.AtlasMakeGuides?.GUIDES || []).map(guide => ({
      id: `guide:${guide.id}`, group: 'Make guide', label: uiText(guide.title),
      hint: [uiText('Make'), uiText(guide.subtitle)].join(' · '), purpose: uiText(guide.note),
      aliases: [guide.title, guide.subtitle, ...aliases(`guide:${guide.id}`)], feature: true,
      run: () => {
        go('make');
        after(() => doc.querySelector(`[data-make-guide="${guide.id}"]`)?.click(), 80);
      },
    }));
    // The desktop app's View commands (web/desktop-shell.js): page zoom.
    const desktop = win.CartoVoxDesktopShell?.commands?.() || [];
    return [...pages, ...sculpt, ...guides, ...desktop];
  }

  return { PAGES, ALIASES, aliases, commands };
}));

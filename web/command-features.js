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
      where: 'World · Scene Studio',
      purpose: 'Plan a village, a town or a city of up to two million people on its own ground',
      aliases: ['settlement studio', 'settlement maker', 'settlement generator', 'town generator', 'town maker',
        'town planner', 'city generator', 'village generator',
        'street plan', 'make a town'],
    }),
    Object.freeze({
      id: 'scenes', name: 'Scene Studio', tab: 'scenes',
      where: 'World · Scene Studio',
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
    'tab:manuscript': ['new chapter', 'start a chapter', 'write a chapter', 'write a story', 'write a scene', 'book', 'novel', 'writing desk', 'chapters',
      // Tools inside the Manuscript: the Outline's Threads view and the Draft tab's shelf.
      'threads', 'setup and payoff', 'research shelf'],
    'tab:campaign': ['campaign planner', 'adventure', 'sessions', 'quests', 'party',
      'campaign starting points', 'start a campaign from the world'],
    'tab:chronicle': ['history', 'timeline', 'events', 'lifelines', 'character ages'],
    'tab:travel': ['journey', 'route planner', 'travel time', 'stops on the way', 'itinerary',
      'roll the road', 'road encounters'],
    'tab:history': ['plate tectonics', 'geology'],
    'tab:make': ['making guides', 'guides'],
    'tab:dossier': ['notes', 'add a note', 'write a note', 'add a character', 'characters', 'lore', 'encyclopedia', 'wiki', 'start from a template', 'add several',
      'faith question', 'say it in a tongue'],
    'tool:btn-coast-lab': ['coastline lab', 'coastal erosion'],
    'tool:btn-cataclysm-lab': ['disaster', 'tsunami', 'asteroid impact', 'supervolcano'],
    'tool:btn-ruin-home': ['ruins', 'wasteland', 'ash'],
    'tool:btn-day-night': ['day & night', 'daylight', 'sunrise and sunset', 'Maps of moons and planets', 'Moon maps', 'Planet maps'],
    'tool:btn-open-render': ['map art', 'artwork', 'map styles', 'decorate the seas', 'sea ornaments',
      'coast style', 'symbol packs'],
    'tool:btn-region-lens': ['Area preview', 'Zoom to a spot', 'Close-up'],
    'tool:btn-lore-overlay': ['wrecks', 'hoards', 'shipwrecks', 'buried treasure'],
    'tool:btn-weather-year': ['weather', 'storms', 'seasons'],
    'tool:btn-place-finder': ['place finder', 'find a place', 'search places'],
    'sculpt:weather': ['weathering', 'age the ground'],
    'sculpt:built-island': ['artificial island', 'reclaimed land', 'man-made island', 'Straight edges', 'Straight-edged island'],
    'sculpt:stamp': ['Cenote', 'Landforms'],
    'sculpt:region': ['White sand', 'White gypsum sand', 'Black volcanic sand'],
    'sculpt:move-island': ['relocate island', 'move continent', 'drag island'],
    'sculpt:wall': ['city wall', 'sea wall', 'rampart'],
    'sculpt:pin': ['add a pin', 'place a pin', 'map pin', 'map marker', 'landmark', 'point of interest'],
    'sculpt:settlement': ['add a town', 'add a city', 'new town', 'place a town', 'move a town'],
    'guide:region': ['play map', 'hex map', 'hexcrawl'],
    'guide:chapter': ['map in a book', 'chapter map'],
    'guide:artwork': ['finished map', 'poster map'],
    'sculpt:mountains': ['raise mountains', 'add mountains'],
    'sculpt:raise': ['raise land'],
    'tool:btn-nations': ['rename a kingdom', 'change borders'],
    'tool:btn-regions': ['rename a place', 'name a region'],
    'export:btn-dl-sea-chart': ['sea chart', 'nautical chart', 'butterfly poster'],
  });

  function aliases(key) {
    const words = ALIASES[key] || [];
    const t = globalThis.AtlasInterfaceLanguage?.t;
    return t ? [...new Set(words.flatMap(word => [word, t(word)]))] : words;
  }

  /* Whether a query asks for a thing or for a deed (1.0 polish item 18).
     "rain" or a town's name is a thing to look at: maps, places and worlds
     come before the controls that merely mention it ("rain" put the brief's
     Rainfall slider above the Annual rainfall map). "export pdf", "rename"
     or "draw" is a deed: actions, exports and tools come first. A query is
     a deed when its first word is one of these verbs, in the reader's
     language or in English. */
  const VERBS = Object.freeze([
    'add', 'build', 'change', 'clear', 'compare', 'copy', 'create', 'define', 'delete',
    'describe', 'download', 'draw', 'duplicate', 'edit', 'erase', 'export', 'generate',
    'hide', 'import', 'make', 'measure', 'merge', 'open', 'paint', 'plan', 'print',
    'recolour', 'recolor', 'remove', 'rename', 'reset', 'resume', 'roll', 'save',
    'sculpt', 'set', 'share', 'show', 'simulate', 'split', 'switch', 'take', 'toggle',
    'turn', 'write',
    // de, fr, es, pt, pl: the same deeds as an author types them.
    'exportieren', 'umbenennen', 'zeichnen', 'öffnen', 'drucken', 'speichern', 'erstellen',
    'exporter', 'renommer', 'dessiner', 'ouvrir', 'imprimer', 'enregistrer', 'créer',
    'exportar', 'renombrar', 'dibujar', 'abrir', 'imprimir', 'guardar', 'crear',
    'renomear', 'desenhar', 'salvar', 'criar',
    'eksportuj', 'zmień', 'rysuj', 'otwórz', 'drukuj', 'zapisz', 'utwórz',
  ]);
  const NOUN_WEIGHT = Object.freeze({
    'Map view': 1.25, Place: 1.25, 'Open world': 1.25, Control: 0.7, Manual: 0.9,
  });
  const VERB_WEIGHT = Object.freeze({
    Action: 1.25, Export: 1.25, 'Map tool': 1.25, Studio: 1.25, 'Sculpt tool': 1.25,
    'Make guide': 1.25, 'Not tried yet': 1.1, 'Map view': 0.7, Place: 0.6, 'Open world': 0.6,
    Control: 0.8, Manual: 0.9,
  });
  function intent(query) {
    const first = String(query || '').trim().toLowerCase().split(/\s+/)[0] || '';
    return first && VERBS.includes(first) ? 'verb' : 'noun';
  }
  function weigh(query, group, value) {
    if (!value) return value;
    const table = intent(query) === 'verb' ? VERB_WEIGHT : NOUN_WEIGHT;
    return value * (table[group] ?? 1);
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

  return { PAGES, ALIASES, VERBS, aliases, commands, intent, weigh };
}));

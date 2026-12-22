/* Every surface of CartoVox an author could show, hide, pin or reach: the
   one list behind Tools shown (surface-depth.js) and, from 1.1.4, the
   Customise page and profiles.

   One entry per thing an author would name: a workspace, a view in it, a
   mode of the World map, a panel, a map-dock tool, an export, a Compendium
   section, a page of Settings, a step or tab of Create. Not one entry per
   button -- the 900-odd controls of the World map each live in one of these
   places, and tests/contracts/world_controls.json says which. The test
   tests/test_surface_registry.py reads those generated manifests, the
   markup and the map catalogue, and fails when anything there has no entry
   here, or when an entry here no longer names anything.

   Each entry:
     id          `${kind}:${key}`, unique and stable (profiles will store it)
     kind        workspace | view | mode | panel | tool | export | maps |
                 codex | setting | create
     parent      the id of the entry it sits in (none for a workspace)
     label       short English words; translated where the page shows them
     element     the DOM id that is the surface, when it has one
     toggle      the control that opens or shows it, hidden with it
     essentials  false when Tools shown: Essentials holds it back
     needs       what must be true for it to mean anything ('world',
                 'planet', 'ringworld', 'desktop')

   The same rule as Essentials governs everything built on this: it is a
   view of the app, never a kind of world. Nothing under world/ or the
   server reads it, a saved world is byte-identical whatever it says, and
   anything hidden stays reachable from search, the map library and the
   tour. */
(function attachAtlasSurfaceRegistry(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSurfaceRegistry = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function surfaceRegistryModule() {
    'use strict';

    const KINDS = Object.freeze(['workspace', 'view', 'mode', 'panel', 'tool', 'export',
      'maps', 'codex', 'setting', 'create']);
    const entries = [];

    function add(kind, key, parent, label, extra = {}) {
      entries.push(Object.freeze({
        id: `${kind}:${key}`, kind, key, parent: parent || null, label,
        element: extra.element === undefined ? null : extra.element,
        toggle: extra.toggle || null,
        essentials: extra.essentials !== false,
        needs: Object.freeze([...(extra.needs || [])]),
      }));
    }
    const W = 'workspace:';

    // Workspaces and their views (the tab strip and its child views).
    add('workspace', 'home', null, 'Library');
    add('workspace', 'discover', null, 'Curated worlds');
    add('workspace', 'make', null, 'Making guides');
    add('workspace', 'create', null, 'Create');
    add('workspace', 'world', null, 'World', { needs: ['world'] });
    add('workspace', 'write', null, 'Write', { needs: ['world'] });
    const views = [
      ['archive', 'home', 'Library'], ['gallery', 'home', 'Gallery'],
      ['discover', 'discover', 'Curated worlds'], ['make', 'make', 'Making guides'],
      ['explorer', 'create', 'Brief'], ['history', 'create', 'Deep Time geology'],
      ['studio', 'world', 'Map'], ['region-project', 'world', 'Regional projects'],
      ['atlas', 'world', 'Atlas'], ['travel', 'world', 'Travel'],
      ['campaign', 'world', 'Campaign'], ['scenes', 'world', 'Scene Studio'],
      ['tabletop', 'world', 'GM table'], ['settlement', 'world', 'Settlement Studio'],
      ['empire', 'world', 'Empire Builder'],
      ['chronicle', 'write', 'Chronicle'], ['dossier', 'write', 'Compendium'],
      ['manuscript', 'write', 'Manuscript'],
    ];
    for (const [key, workspace, label] of views) {
      add('view', key, W + workspace, label, { element: `tab-${key}` });
    }

    // The World map's modes (the dock's mode buttons) and what is always there.
    const MAP = 'view:studio';
    add('panel', 'city-look-picker', 'view:settlement', 'City look', { element: null });
    add('panel', 'city-quick', 'view:settlement', 'Make a town', { element: null });
    for (const [key, label] of [['library', 'Map library'], ['view', 'View'],
      ['tools', 'Tools'], ['sculpt', 'Sculpt'], ['render', 'Render Studio'],
      ['export', 'Export']]) {
      add('mode', key, MAP, label);
    }
    add('panel', 'import-export-page', 'mode:export', 'Import and export', { element: 'import-export-page' });
    add('panel', 'map-dock', MAP, 'Map dock', { element: null });
    add('panel', 'map-viewport', MAP, 'World map', { element: 'map-viewport' });
    // Built by world-workspace.js at boot, so it has no markup.
    add('panel', 'world-task-rail', MAP, 'Task rail', { element: 'world-task-rail' });
    add('panel', 'sky-neighbourhood', MAP, 'Stellar neighbourhood', { essentials: false, needs: ['planet'] });
    add('panel', 'sky-system-editor', MAP, 'Edit star system', { essentials: false, needs: ['planet'] });
    add('panel', 'world-planet', MAP, 'Planet card',
        { element: 'world-planet', toggle: 'btn-toggle-planet', essentials: false, needs: ['planet'] });
    add('panel', 'ring-system-view', MAP, 'Ring system view',
        { element: 'ring-system-view', toggle: 'btn-ring-system-view', needs: ['ringworld'] });
    add('panel', 'rebuild-drafts-panel', 'mode:sculpt', 'Rebuild drafts', { element: 'rebuild-drafts-panel' });
    add('panel', 'world-rebuild-settings', 'mode:sculpt', 'Rebuild settings', { element: 'world-rebuild-settings' });
    add('panel', 'sculpt-quick-look', 'mode:sculpt', 'Quick look', { element: 'sculpt-quick-look' });
    add('panel', 'detail-sections', 'mode:sculpt', 'Detail sections', { element: 'detail-sections-panel' });
    add('panel', 'btn-open-sculptor', 'mode:sculpt', 'Sculptor', { element: 'btn-open-sculptor' });
    add('panel', 'btn-map-lettering', 'mode:view', 'Text and symbols', { element: 'btn-map-lettering' });
    add('panel', 'btn-deposits', 'mode:view', 'Deposits', { element: 'btn-deposits' });
    for (const [key, label] of [['render-kit-panel', 'Artwork kits'],
      ['render-reference-controls', 'Reference map image'],
      ['render-object-style-controls', 'Copy artwork style'],
      ['render-group-controls', 'Nested groups'],
      ['render-group-move-controls', 'Move selected group'],
      ['btn-render-preview-large', 'Large preview']]) {
      add('panel', key, 'mode:render', label, { element: key });
    }

    // Map-dock tools, in the order the Tools menu lists them.
    const tools = [
      ['btn-map-measure', 'Measure'], ['btn-lore-overlay', 'Lore overlay'],
      ['btn-region-lens', 'Area preview'], ['btn-turn-world', 'Turn the world'],
      ['btn-report-map', 'Report something wrong'], ['btn-world-facts', 'World facts'],
      ['btn-regions', 'Region'], ['btn-continents', 'Continents and regions'],
      ['btn-nations', 'Nations'], ['btn-political-hierarchy', 'States and counties'],
      ['btn-name-forge', 'Name forge'], ['btn-trade-flows', 'Trade flows'],
      ['btn-contagion-map', 'Spread map'], ['btn-add-hotspot', 'Hotspot'],
      ['btn-atlas-rectangle', 'Atlas plate frame'], ['btn-vector-editor', 'Vector editor'],
      ['world-sketch-toggle', 'Sketch'], ['btn-map-grid', 'Grid'],
      ['btn-map-rivers', 'Rivers'], ['btn-map-minimap', 'Minimap'],
      ['btn-map-split', 'Split view'], ['btn-map-timeline', 'Time strip'],
      ['map-turn-reset', 'Reset meridian'], ['btn-map-true-size', 'True size'], ['btn-map-hd', 'Detail preview'],
      ['btn-flat-explore3d', 'Fly over in 3D'], ['btn-day-night', 'Day and night'],
      ['btn-ringworld-arch', 'Look up at the Arch', { needs: ['ringworld'] }],
      // The laboratories that interrogate the planet behind the map.
      ['btn-climate-explain', 'Climate explainer', { essentials: false }],
      ['btn-climate-lab', 'Climate'],
      ['btn-weather-year', 'Weather year', { essentials: false }],
      ['btn-director-audit', 'Plates and boundaries', { essentials: false }],
      ['btn-erosion-lab', 'Erosion lab', { essentials: false }],
      ['btn-coast-lab', 'Coast lab', { essentials: false }],
      ['btn-slope-detail', 'Slope detail', { essentials: false }],
      ['btn-planet-advisor', 'Planet Advisor', { essentials: false }],
      ['btn-cataclysm-lab', 'Cataclysm lab', { essentials: false }],
      ['btn-ruin-home', 'Ruined home', { essentials: false }],
    ];
    for (const [key, label, extra = {}] of tools) {
      add('tool', key, 'mode:tools', label, { element: key, ...extra });
    }

    // Exports, grouped as the Export mode groups them.
    const exports = [
      ['pictures', [['btn-download-current-map', 'Download this map'],
        ['btn-open-current-map', 'Open this map'], ['map-download-key', 'Key on the image'],
        ['btn-dl-large-map', 'Large map'], ['btn-dl-greyscale', 'Greyscale'],
        ['btn-dl-planet-picture', 'Planet picture'], ['btn-dl-planet-turntable', 'Spinning globe'],
        ['btn-dl-seasonal-plates', 'Seasonal plates'],
        ['btn-dl-map-pack', 'Map pack'], ['export-all-formats', 'All formats']]],
      ['projections', [['btn-dl-stretched', 'Stretched'], ['btn-dl-mercator', 'Web Mercator'],
        ['btn-dl-mercator-shown', 'Mercator as shown'], ['btn-dl-equal-earth', 'Equal Earth'],
        ['btn-dl-mollweide', 'Mollweide'], ['btn-dl-robinson', 'Robinson'],
        ['btn-dl-orthographic', 'Orthographic'], ['btn-dl-winkel-tripel', 'Winkel tripel'],
        ['btn-dl-sinusoidal', 'Sinusoidal'], ['btn-dl-goode-homolosine', 'Interrupted Goode homolosine'],
        ['btn-dl-gott', 'Gott double disk'], ['btn-dl-cahill', 'Cahill butterfly'],
        ['btn-dl-waterman', 'Waterman butterfly'], ['btn-dl-icosahedron', 'Icosahedron'],
        ['btn-dl-polyhedral-map', 'Polyhedral world map'], ['btn-dl-globe-gores', 'Paper globe gores']]],
      ['vector', [['btn-dl-vector-map', 'Vector map'], ['btn-dl-sea-chart', 'Sea chart poster'],
        ['btn-dl-svg', 'Vector map, quick'], ['btn-dl-ring-system-sheet', 'Ring system sheet'],
        ['btn-dl-view-svg', 'This map as vectors'], ['btn-dl-vector-zip', 'Vector bundle'],
        ['btn-dl-schematic-map', 'Schematic network map'], ['btn-dl-style-pack', 'Style pack']]],
      ['books', [['btn-dl-atlas-pdf', 'Bound atlas'], ['btn-dl-atlas-pdf-quick', 'Bound atlas, quick'],
        ['btn-dl-world-bible', 'World Bible'], ['btn-dl-world-website', 'World website'],
        ['btn-dl-interactive', 'Interactive map'], ['btn-dl-offline-web-map', 'Web map'],
        ['btn-dl-player-web-map', 'Web map for players'], ['btn-dl-props', 'Props'],
        ['btn-dl-treasure-map', 'Treasure map'], ['btn-dl-standees', 'Standees'],
        ['btn-dl-gm-screen', 'GM screen']]],
      ['tabletop', [['btn-dl-hexcrawl', 'Hexcrawl'], ['btn-dl-foundry-module', 'Foundry module'],
        ['btn-dl-fgu-module', 'Fantasy Grounds module'], ['btn-dl-owlbear-pack', 'Owlbear Rodeo pack'],
        ['btn-dl-roll20-pack', 'Roll20 pack'], ['btn-dl-print-tiles', 'Interlocking map tiles']]],
      ['terrain', [['btn-dl-heightmap-16', 'Heightmap, 16-bit'], ['btn-dl-heightmap-8', 'Heightmap, 8-bit'],
        ['btn-dl-heightmap-bed', 'Heightmap under the ice'], ['btn-dl-terrain-kit', 'Terrain kit'],
        ['btn-dl-layer-zip', 'Layer ZIP'],
        ['btn-dl-engine-pack', 'Game engine pack'], ['btn-dl-glb', 'Terrain, glTF'],
        ['btn-dl-obj', 'Terrain, OBJ'], ['btn-dl-stl', 'Terrain, STL'],
        ['btn-dl-print-stl', 'Printable terrain or globe']]],
      ['gis', [['btn-dl-geojson', 'GeoJSON'], ['btn-dl-geojson-outline', 'GeoJSON outline'],
        ['btn-dl-geojson-rivers', 'GeoJSON rivers'], ['btn-dl-gpkg', 'GeoPackage'],
        ['btn-dl-kml', 'KML'], ['btn-dl-mbtiles', 'MBTiles'], ['btn-dl-xyz-tiles', 'XYZ tiles'],
        ['btn-dl-scientific-zip', 'Scientific rasters']]],
      ['records', [['btn-dl-project-backup', 'Project backup'], ['btn-dl-rebuild-map', 'Rebuild map'],
        ['btn-dl-health', 'Simulation health'], ['btn-dl-orbit', 'Orbit and tides'],
        ['btn-dl-tectonics', 'Tectonic provenance']]],
    ];
    const EXPORT_GROUPS = Object.freeze(exports.map(([group]) => group));
    const exportGroup = {};
    for (const [group, rows] of exports) {
      for (const [key, label] of rows) {
        add('export', key, 'mode:export', label, { element: key });
        exportGroup[`export:${key}`] = group;
      }
    }

    /* The maps themselves are the map catalogue's (world/map_catalog.py),
       which already names, groups and describes all of them; repeating it
       here would be a second list to fall out of step. This is the subset
       Essentials keeps: what the land looks like, what grows on it, who
       lives there and how you get about. */
    const ESSENTIAL_MAPS = Object.freeze([
      'relief', 'natural_colour', 'globes', 'biomes', 'biome_key', 'realms', 'civilization',
      'landmarks_routes', 'drainage', 'temperature', 'precipitation',
    ]);
    add('maps', 'catalogue', 'mode:library', 'Maps');

    // Compendium sections, in the order of its contents list.
    /* UF20 merged World charts, World facts and the Physical dossier into
       one World reference page; its reference work is not held back. */
    const codex = [
      ['overview', 'Overview'], ['questions', 'Questions this world raises', false],
      ['story_hooks', 'Story hooks'], ['lands', 'Lands'], ['gazetteer', 'Gazetteer'],
      ['maps', 'Maps'],
      ['cultures', 'Cultures'], ['world', 'World'],
      ['timeline', 'History'],
      ['trade', 'Trade & economy', false], ['places_of_power', 'Places of power'],
      ['relations', 'Web of relations'],
      ['lore', 'Your lore'], ['tags', 'Tags'], ['species', 'Species & creatures'],
      ['religions', 'Religions'], ['companion', 'Reader’s companion'],
      ['impact', 'Old names in your books'], ['notes', 'Your canon', false], ['your_pages', 'Your pages'],
      ['names', 'Naming studio', false], ['lexicon', 'Lexicon'],
      ['renames', 'Names and descriptions'],
      ['lore_import', 'Import lore', false],
    ];
    for (const [key, label, essentials] of codex) {
      add('codex', key, 'view:dossier', label, { essentials });
    }

    // The lore editor mounts this panel and its two image downloads together.
    add('panel', 'arms-workshop', 'codex:lore', 'Arms of the chosen realm');

    // Character dossier dialogs are composed when opened.
    add('panel', 'family-chart', 'codex:gazetteer', 'Family tree');
    add('panel', 'family-editor', 'panel:family-chart', 'Edit relationship');

    add('panel', 'close-saves', W + 'home', 'Save before closing?');

    // App settings pages (web/app-settings.html).
    for (const [key, label, extra = {}] of [['appearance', 'Appearance'],
      ['workspace', 'Workspace & layout'], ['customise', 'Customise'], ['accessibility', 'Accessibility'], ['creation', 'Creation defaults'],
      ['performance', 'Performance'], ['editing', 'Editing & recovery'], ['data', 'Data & privacy'],
      ['updates', 'Updates & support'], ['releases', 'Release notes'],
      ['desktop-support', 'Desktop support', { element: 'desktop-support', needs: ['desktop'] }]]) {
      add('setting', key, null, label, { element: `settings-panel-${key}`, ...extra });
    }

    // Create: the Brief's steps and tabs, its nested panels, and Deep Time.
    const BRIEF = 'view:explorer';
    for (const [key, label] of [['start', 'Start'], ['brief', 'Describe'],
      ['candidates', 'Candidates'], ['choices', 'Choose'], ['build', 'Build'],
      ['own', 'Your own map'], ['region', 'Region world']]) {
      add('create', key, BRIEF, label);
    }
    for (const [key, label] of [['land', 'Land'], ['planet', 'Planet'], ['peoples', 'Peoples'],
      ['tongues', 'Tongues'], ['story', 'Story'], ['tectonics', 'Tectonics'],
      ['limits', 'Limits'], ['advanced', 'Advanced']]) {
      add('create', `brief-tab-${key}`, 'create:brief', label, { element: `brief-tab-${key}` });
    }
    for (const [key, label] of [['land', 'Land'], ['climate', 'Climate'],
      ['peoples', 'Peoples'], ['languages', 'Languages']]) {
      add('create', `brief-group-${key}`, 'create:brief', label, { element: `brief-group-${key}` });
    }
    for (const [key, parent, label] of [
      ['planet-sheet', 'create:brief-tab-planet', 'All planets'],
      ['create-document-menu', 'create:brief', 'Brief actions'],
      ['compare-spread', 'create:candidates', 'Compare maps'],
      ['celestial-designer', 'create:brief-tab-planet', 'Sky designer'],
      ['composer-options', 'create:brief', 'Composer options'],
      ['director-panel', 'create:brief-tab-tectonics', 'Plate director'],
      ['nation-brief-panel', 'create:brief-tab-peoples', 'Nations'],
      ['btn-variation-controls', 'create:candidates', 'Variations'],
      ['btn-candidate-shape', 'create:candidates', 'Shape'],
      ['candidate-shape', 'create:candidates', 'Shape the starting world'],
      ['btn-build-shape', 'create:build', 'Shape'],
      ['btn-open-compare', 'create:candidates', 'Compare'],
      ['btn-fold-candidate-results', 'create:candidates', 'Fold candidates'],
      ['btn-inspect-candidate-strait', 'create:candidates', 'Inspect a strait'],
      ['btn-import-choices-compare', 'create:choices', 'Compare readings']]) {
      add('create', key, parent, label, { element: key });
    }
    for (const [key, label] of [['mask', 'Land mask'], ['playback', 'Playback']]) {
      add('create', `deep-time-${key}`, 'view:history', label);
    }

    const ENTRIES = Object.freeze(entries);
    const BY_ID = new Map(ENTRIES.map(entry => [entry.id, entry]));

    function get(id) {
      return BY_ID.get(String(id)) || null;
    }

    function ofKind(kind) {
      return ENTRIES.filter(entry => entry.kind === kind);
    }

    function children(id) {
      return ENTRIES.filter(entry => entry.parent === id);
    }

    /** The entry a DOM id belongs to, as the surface or as its toggle. */
    function forElement(elementId) {
      const key = String(elementId);
      return ENTRIES.find(entry => entry.element === key)
        || ENTRIES.find(entry => entry.toggle === key) || null;
    }

    /** What Tools shown: Essentials holds back, of one kind. */
    function heldBack(kind) {
      return ofKind(kind).filter(entry => !entry.essentials);
    }

    function groupOf(id) {
      return exportGroup[String(id)] || null;
    }

    return {
      KINDS, ENTRIES, ESSENTIAL_MAPS, EXPORT_GROUPS,
      get, ofKind, children, forElement, heldBack, groupOf,
    };
  }));

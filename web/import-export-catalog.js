/* What the Import/Export page can include, and the export/import map behind it.
   Download names are the ones tests/test_download_names.py already pins.
   A kind with why has no faithful round trip; a kind with import uses a
   control that already exists. This list does not start a download. */
(function attachAtlasImportExportCatalog(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasImportExportCatalog = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function importExportCatalogModule() {
  'use strict';

  const PRESETS = Object.freeze({
    blender: Object.freeze(['heightmap', 'land', 'sea', 'water', 'biome', 'night-lights', 'hillshade']),
    unreal: Object.freeze(['heightmap', 'land', 'sea', 'water', 'biome', 'rainfall', 'temperature']),
    tabletop: Object.freeze(['land', 'water', 'biome', 'rivers', 'contours', 'hillshade']),
  });

  function row(id, route, file, extra) {
    return Object.freeze({ id, route, file, page: false, why: '', import: '', quotes: false, fileIn: '', ...extra });
  }

  const KINDS = Object.freeze([
    row('layers', 'GET /api/worlds/{id}/export/layers', '_layers.zip', { why: 'layers' }),
    row('project', 'GET /api/worlds/{id}/export/project_backup', '_project.cartovox', { page: true, import: 'btn-import-project' }),
    row('obsidian', 'GET /api/worlds/{id}/codex/zip', '_obsidian_vault.zip', { page: true, import: 'btn-vault-sync-zip' }),
    row('scrivener', 'GET /api/worlds/{id}/export/scrivener', '_transfer.zip', { page: true, import: 'btn-import-writing' }),
    row('ellipsus', 'GET /api/worlds/{id}/export/ellipsus', '_transfer.zip', { page: true, import: 'btn-import-writing' }),
    row('lexicon', 'GET /api/worlds/{id}/export/lexicon', '_{what}.{extension}', { page: true, import: 'lexicon' }),
    row('recipe', 'GET /api/worlds/{id}/recipe', '.atlas-recipe.json', { page: true, import: 'btn-settings-import-recipe' }),
    row('manuscript', 'GET /api/worlds/{id}/manuscript/export', '_scrivener.zip', { page: true, import: 'manuscript-import-book', why: 'book' }),
    row('arms', 'arms picture', 'Arms of {name}', { page: true, import: 'btn-open-arms', why: 'blazon', fileIn: 'web/arms-editor.js' }),
    row('flags', 'flag picture', '-flag.', { page: true, import: 'btn-open-flags', why: 'blazon' }),
    row('style', 'GET /api/worlds/{id}/style-pack/file', '.cvxstyle', { page: true, import: 'btn-dl-style-pack' }),
    row('seasonal', 'GET /api/worlds/{id}/seasonal-plates/download', '_seasonal_plates.zip', { page: true, why: 'seasonal', quotes: true }),
    row('vector', 'GET /api/worlds/{id}/export/vector-map/svg', '_vector_map', { page: true, why: 'vector' }),
    row('svg', 'GET /api/worlds/{id}/export/svg', 'ashen_world_map.svg', { page: true, why: 'vector' }),
    row('ring-system-sheet', 'GET /api/worlds/{id}/export/ring-system-sheet', '_ring_system_sheet.', { page: true, why: 'vector' }),
    row('atlas', 'GET /api/worlds/{id}/export/atlas_pdf', '_atlas_', { page: true, why: 'atlas', quotes: true }),
    row('large', 'GET /api/worlds/{id}/large-map/download', 'large_maps.py", "_download', { page: true, why: 'other', quotes: true }),
    row('heightmap', 'GET /api/worlds/{id}/export/heightmap', '_heightmap_', { page: true, why: 'height' }),
    row('heightmap-bed', 'GET /api/worlds/{id}/export/heightmap?ground=bed', '_heightmap_', { why: 'height' }),
    row('rebuild', 'GET /api/worlds/{id}/export/heightmap (npz)', '_rebuild-map.npz', { page: true, why: 'rebuild' }),
    row('scientific', 'GET /api/worlds/{id}/export/scientific_zip', '_scientific_data.zip', { page: true, why: 'other' }),
    row('sea', 'GET /api/worlds/{id}/export/vector-map/pdf (sea chart)', '_vector_map', { page: true, why: 'vector' }),
    row('website', 'GET /api/worlds/{id}/export/world-website', 'world-website.zip', { page: true, why: 'other', fileIn: 'studio_routes/world_exports.py' }),
    row('bible', 'GET /api/worlds/{id}/export/world-bible', 'world-bible.', { page: true, why: 'other' }),
    row('turntable', 'spinning globe chooser', 'spinning-globe', { page: true, why: 'other' }),
    row('hexcrawl', 'GET /api/worlds/{id}/export/hexcrawl', '_hexcrawl_', { page: true, why: 'other' }),
    row('foundry', 'GET /api/worlds/{id}/export/foundry-module', '_foundry_module.zip', { page: true, why: 'other' }),
    row('fgu', 'GET /api/worlds/{id}/export/fgu-module', '_fgu.mod', { page: true, why: 'other' }),
    row('owlbear', 'GET /api/worlds/{id}/export/owlbear-pack', '_owlbear.zip', { page: true, why: 'other' }),
    row('roll20', 'GET /api/worlds/{id}/export/roll20-pack', '_roll20.zip', { page: true, why: 'other' }),
    row('gpkg', 'GET /api/worlds/{id}/export/gpkg', '_features.gpkg', { page: true, why: 'other' }),
    row('geojson', 'GET /api/worlds/{id}/export/geojson', '.geojson', { page: true, why: 'other' }),
    row('geojson-rivers', 'GET /api/worlds/{id}/export/geojson (rivers)', '.geojson', { why: 'other' }),
    row('geojson-outline', 'GET /api/worlds/{id}/export/geojson (outline)', '.geojson', { why: 'other' }),
    row('kml', 'GET /api/worlds/{id}/export/kml', '_places.kml', { page: true, why: 'other' }),
    row('mbtiles', 'GET /api/worlds/{id}/export/mbtiles', '.mbtiles', { page: true, why: 'other' }),
    row('xyz', 'GET /api/worlds/{id}/export/xyz-tiles', '_tiles.zip', { page: true, why: 'other' }),
    row('mappack', 'GET /api/worlds/{id}/export/map-pack', '_map_pack.zip', { page: true, why: 'other' }),
    row('terrain', 'GET /api/worlds/{id}/export/terrain-kit', '_terrain_kit.zip', { page: true, why: 'other' }),
    row('engine', 'GET /api/worlds/{id}/export/engine-pack', '<world>_<engine>_terrain_<size>.zip', { page: true, why: 'other' }),
    row('glb', 'GET /api/worlds/{id}/export/glb', '_{name}.{kind}', { page: true, why: 'other' }),
    row('obj', 'GET /api/worlds/{id}/export/obj', '_{name}.{kind}', { page: true, why: 'other' }),
    row('stl', 'GET /api/worlds/{id}/export/stl', '_{name}.{kind}', { page: true, why: 'other' }),
    row('printstl', 'printable terrain or globe', '_{name}.{kind}', { page: true, why: 'other' }),
    row('printtiles', 'GET /api/worlds/{id}/export/print-tiles', 'print_tiles_response', { page: true, why: 'other' }),
    row('vectorzip', 'GET /api/worlds/{id}/export/vector_zip', 'download_name', { page: true, why: 'vector' }),
    row('polyhedral', 'GET /api/worlds/{id}/export/polyhedral', '_polyhedral_map', { page: true, why: 'vector' }),
    row('gores', 'GET /api/worlds/{id}/export/globe-gores', '_globe_gores', { page: true, why: 'vector' }),
    row('schematic', 'GET /api/worlds/{id}/export/schematic-map', '_schematic_map', { page: true, why: 'vector' }),
    row('interactive', 'GET /api/worlds/{id}/export/interactive', '_interactive_map.html', { page: true, why: 'other' }),
    row('offline', 'GET /api/worlds/{id}/export/offline-web-map', 'web-map.zip', { page: true, why: 'other', fileIn: 'studio_routes/world_exports.py' }),
    row('playerweb', 'player web map', 'web-map.zip', { page: true, why: 'other', fileIn: 'studio_routes/world_exports.py' }),
    row('props', 'props studio', 'fileName(params)', { page: true, why: 'other' }),
    row('treasure', 'treasure map', 'treasure-map', { page: true, why: 'other' }),
    row('gmscreen', 'GM screen', 'fileName(params)', { page: true, why: 'other' }),
    row('standees', 'standees', 'fileName(params)', { page: true, why: 'other' }),
    row('projections', 'GET /api/worlds/{id}/export/projection', '_{output_name}', { why: 'vector' }),
    row('gedcom', 'GET /api/worlds/{id}/family-tree/gedcom', ' families', { import: 'relations-gedcom-file', fileIn: 'web/relations-graph.js' }),
    row('colour-ramps', 'colour ramp studio', '<world>-colour-ramps.json', { import: 'colour-ramp-import' }),
    row('story-canvas', 'GET /api/worlds/{id}/export/story-canvas', 'story-canvas', { import: 'story-canvas' }),
    row('handbooks', 'GET /api/worlds/{id}/handbooks/zip', 'download_name', { why: 'other' }),
  ]);

  return { PRESETS, KINDS };
}));

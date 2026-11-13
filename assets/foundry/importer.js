/* Offline CartoVox content importer. Foundry document API, versions 13–14. */
const MODULE = '__CARTOVOX_MODULE_ID__';
// What the menu imports, filled in per module (world/foundry_module.py
// importer_script): a world or map module says "Import CartoVox world", a
// one-scene module "Import CartoVox scene".
const IMPORT_TITLE = '__CARTOVOX_IMPORT_TITLE__';
const IMPORT_ACTION = '__CARTOVOX_IMPORT_ACTION__';
let importing = null;

function gm() {
  if (!game.user?.isGM) throw Error('Only a GM can import CartoVox content.');
  if (game.users.activeGM?.id !== game.user.id) throw Error('The active GM must run this import.');
}

function source(document) { return document.getFlag(MODULE, 'source'); }
function flags(key) { return { [MODULE]: { source: key } }; }
function existing(collection, key) {
  const matches = collection.contents.filter(document => source(document) === key);
  if (matches.length > 1) throw Error(`Duplicate CartoVox source ${key}; resolve the duplicate before retrying.`);
  return matches[0];
}

async function content() {
  const response = await fetch(`modules/${MODULE}/content.json`);
  if (!response.ok) throw Error('Could not read the installed CartoVox content.');
  const data = await response.json();
  if (data.schema !== 1 || data.module !== MODULE || !Array.isArray(data.journals)
      || !Array.isArray(data.scenes)) throw Error('Unsupported CartoVox module content.');
  const keys = new Set();
  for (const row of data.journals) {
    if (!row.key || keys.has(row.key) || !Array.isArray(row.pages)) throw Error('Invalid journal identity.');
    keys.add(row.key);
  }
  const tables = new Set();
  for (const row of data.rollTables || []) {
    const doc = row.document;
    if (!row.key || tables.has(row.key) || !doc || !Array.isArray(doc.results) || !doc.results.length) {
      throw Error('Invalid roll table identity or results.');
    }
    tables.add(row.key);
    let next = 1;
    for (const result of doc.results) {
      if (result.type !== 'text' || typeof result.text !== 'string' || !Number.isInteger(result.weight)
          || result.weight < 1 || result.range?.[0] !== next || result.range?.[1] !== next + result.weight - 1) {
        throw Error('Invalid roll table weights or ranges.');
      }
      next += result.weight;
    }
    if (doc.formula !== `1d${next - 1}`) throw Error('Roll table formula does not match its results.');
  }
  const scenes = new Set();
  for (const row of data.scenes) {
    const doc = row.document;
    if (!row.key || scenes.has(row.key) || !doc || !/^[a-zA-Z0-9]{16}$/.test(doc._id) || !Array.isArray(doc.notes)
        || !(doc.width > 0 && doc.height > 0)) throw Error('Invalid scene identity or dimensions.');
    scenes.add(row.key);
    const pins = new Set();
    for (const pin of doc.notes) {
      if (!keys.has(pin.journal) || !pin.key || pins.has(pin.key)
          || !Number.isFinite(pin.x) || !Number.isFinite(pin.y)
          || pin.x < 0 || pin.y < 0 || pin.x >= doc.width || pin.y >= doc.height) {
        throw Error('Invalid or unavailable journal pin.');
      }
      pins.add(pin.key);
    }
  }
  for (const row of data.journals) {
    if (row.sceneLinks && (!Array.isArray(row.sceneLinks) || row.sceneLinks.some(key => !scenes.has(key)))) {
      throw Error('A journal refers to an unavailable scene.');
    }
  }
  return data;
}

async function folder(type, name) {
  const key = `folder:${type}`;
  let value = existing(game.folders, key);
  if (!value) value = await foundry.documents.Folder.create({ name, type, flags: flags(key) });
  if (value.type !== type) throw Error('The imported folder changed document type.');
  return value.id;
}

async function perform(data) {
  gm();
  const sceneIds = new Map();
  for (const row of data.scenes) {
    const saved = existing(game.scenes, row.key);
    const collision = game.scenes.contents.find(document => document.id === row.document._id);
    if (collision && source(collision) !== row.key) throw Error('A Foundry scene ID is already in use by other content.');
    sceneIds.set(row.key, saved?.id || row.document._id);
  }
  const sceneNames = new Map(data.scenes.map(row => [row.key, row.document.name]));
  function journalPages(row) {
    // A page keeps its journal's level, except a page marked GM only (a
    // shared lore page's secrets), which players never see. No page is
    // ever given more than its journal.
    const pages = structuredClone(row.pages).map(({ ownership, ...page }) =>
      ownership?.default === 0 ? { ...page, ownership: { default: 0 } } : page);
    if (pages[0]?.type === 'text' && row.sceneLinks?.length) {
      const escape = value => String(value).replace(/[&<>"'{}\[\]]/g,
        char => `&#${char.charCodeAt(0)};`);
      pages[0].text.content += '<h2>Maps</h2><p>' + row.sceneLinks.map(key =>
        `@UUID[Scene.${sceneIds.get(key)}]{${escape(sceneNames.get(key))}}`).join(' · ') + '</p>';
    }
    return pages;
  }
  const journalFolder = await folder('JournalEntry', data.name);
  const sceneFolder = await folder('Scene', data.name);
  const journals = new Map();
  const missing = [];
  let created = 0, kept = 0, pins = 0;
  for (const row of data.journals) {
    gm();
    let value = existing(game.journal, row.key);
    if (!value) missing.push(row);
    else { kept++; journals.set(row.key, value); }
  }
  // Small document batches avoid one database/UI round trip per place while
  // keeping interruption recovery bounded. Never update existing journals.
  for (let offset = 0; offset < missing.length; offset += 25) {
    gm();
    const batch = missing.slice(offset, offset + 25);
    // A journal the author shared with the players (a lore page, a shown
    // tabletop note) arrives open to them as observers; everything else is
    // GM only. No other level is ever granted.
    const added = await foundry.documents.JournalEntry.createDocuments(batch.map(row => ({
      name: row.name, pages: journalPages(row), ownership: { default: row.ownership?.default === 2 ? 2 : 0 },
      folder: journalFolder, flags: flags(row.key),
    })));
    for (const entry of added) journals.set(source(entry), entry);
    created += added.length;
    if (added.length !== batch.length) throw Error('Some journals were not created; retry to finish.');
  }
  for (const row of data.scenes) {
    gm();
    let scene = existing(game.scenes, row.key);
    if (!scene) {
      const { notes, ...document } = row.document;
      // A Region behaviour this Foundry does not know (V12 has no movement
      // cost) is left out, so the area itself still arrives.
      const known = globalThis.CONFIG?.RegionBehavior?.dataModels || {};
      if (Array.isArray(document.regions)) {
        document.regions = document.regions.map(region => ({ ...region,
          behaviors: (region.behaviors || []).filter(behavior => behavior.type in known) }));
      }
      [scene] = await foundry.documents.Scene.createDocuments([{
        ...document, ownership: { default: 0 }, active: false, navigation: false,
        journal: journals.get(row.journal || row.key)?.id || null,
        folder: sceneFolder, flags: flags(row.key),
      }], { keepId: true });
      created++;
    } else kept++;
    // Notes have their own durable source keys. A failure after creating the
    // scene can be retried without overwriting the GM's scene or journal edits.
    const additions = [];
    for (const pin of row.document.notes) {
      if (existing(scene.notes, pin.key)) continue;
      const { key, journal, ...note } = pin;
      const entry = journals.get(journal);
      additions.push({ ...note, entryId: entry.id,
        pageId: entry.pages.contents[0]?.id || null, flags: flags(key) });
    }
    if (additions.length) {
      await scene.createEmbeddedDocuments('Note', additions);
      pins += additions.length;
    }
  }
  if (data.rollTables?.length) {
    gm();
    const tableFolder = await folder('RollTable', data.name);
    for (const row of data.rollTables) {
      gm();
      if (existing(game.tables, row.key)) { kept++; continue; }
      const added = await foundry.documents.RollTable.createDocuments([{
        ...row.document, ownership: { default: 0 }, displayRoll: false,
        folder: tableFolder, flags: flags(row.key),
      }]);
      if (added.length !== 1) throw Error('A roll table was not created; retry to finish.');
      created++;
    }
  }
  return { created, kept, pins };
}

async function importWorld() {
  gm();
  if (importing) return importing;
  importing = (async () => perform(await content()))();
  try { return await importing; } finally { importing = null; }
}

/* A token's CartoVox aura (flags.cartovox.aura, world/tabletop.py
   foundry_pieces): a faint ring of colour round the token, out to the aura's
   radius beyond its edge as on the CartoVox table, drawn with the token and
   moving with it. Foundry has no aura of its own, and a token light would
   light the ground round the token in a dark scene; this lights nothing.
   Every CartoVox module carries this script, so the hook goes on once. */
function drawAura(token) {
  const aura = token.document?.flags?.cartovox?.aura;
  let ring = token.cartovoxAura;
  if (!(aura?.distance > 0)) {
    if (ring && !ring.destroyed) ring.visible = false;
    return;
  }
  if (!ring || ring.destroyed) ring = token.cartovoxAura = token.addChildAt(new PIXI.Graphics(), 0);
  const colour = /^#[0-9a-f]{6}$/i.test(aura.color || '') ? Number.parseInt(aura.color.slice(1), 16) : 0xffffff;
  const radius = aura.distance * canvas.dimensions.distancePixels + Math.max(token.w, token.h) / 2;
  ring.clear();
  ring.lineStyle(3, colour, 0.7);
  ring.beginFill(colour, 0.12);
  ring.drawCircle(token.w / 2, token.h / 2, radius);
  ring.endFill();
  ring.visible = true;
}
if (!globalThis.cartovoxAuraHook) {
  globalThis.cartovoxAuraHook = true;
  Hooks.on('refreshToken', drawAura);
}

Hooks.once('init', () => {
  class ImportMenu extends foundry.applications.api.DialogV2 {
    constructor() {
      super({ window: { title: IMPORT_TITLE },
        content: '<p>__CARTOVOX_COUNTS__.</p><p>Import saved maps, gazetteer journals, roll tables and map pins for the GM. '
          + 'This may include story material and hotspot notes. Pages you shared with your players arrive '
          + 'open to them, without their secrets. Existing Foundry edits are preserved '
          + 'on retry. Other player access stays under your control. Keep this module installed for its map images.</p>'
          + '<p>World and town reference maps are gridless; hexcrawl map bundles retain their native hex grid. Hotspot destinations refer back to CartoVox. '
          + 'Manuscripts and imported attachments are excluded. Native Foundry qualification is pending.</p>',
        buttons: [{ action: 'import', label: IMPORT_ACTION, callback: async () => {
          try {
            const result = await importWorld();
            ui.notifications.info(`CartoVox: ${result.created} documents created, ${result.kept} preserved, ${result.pins} pins added.`);
            return result;
          } catch (error) {
            ui.notifications.error(`CartoVox: ${error.message} Retry to finish a partial import.`);
            throw error;
          }
        } }, { action: 'cancel', label: 'Cancel', default: true }],
      });
    }
  }
  game.settings.registerMenu(MODULE, 'import', {
    name: IMPORT_TITLE, label: 'Review / import',
    hint: 'Maps, gazetteer journals and pins. GM only, except pages shared with players; preserves existing edits.',
    icon: 'fas fa-atlas', type: ImportMenu, restricted: true,
  });
  game.modules.get(MODULE).api = Object.freeze({ importWorld });
});

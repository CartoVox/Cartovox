/* Every description in the world, on one sheet, editable in place.

   The sheet beside this one renames things. This one answers the other half
   of what an author asked for -- "rename/redescribe" -- and it turns out to
   be the larger half, because the generator deliberately leaves prose blank
   rather than inventing it: a culture's diet, its burials, its taboos, a
   realm's motto, a ruler's secret, every field of a faith question. Those
   holes are an invitation, and until now the only way to fill one was the
   Lore editor's realm motto and ruler name -- two fields out of twenty-six.

   What it writes is the per-entity override bucket the canon engine has
   always merged (`{realms: {id: {field: value}}}`), so a description typed
   here survives regeneration exactly as a rename does. Measured fields are
   not offered: a place of power's `kind` is read off the terrain, and a
   realm's territory share is counted, so neither is the author's to assert
   here.

   Like the rename sheet it renders itself rather than going through the
   Compendium's markdown, because that pipeline sanitises inputs and buttons away
   -- which is right for untrusted lore and fatal for a form. */
(function attachAtlasCodexBulkDescribe(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCodexBulkDescribe = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function codexBulkDescribeModule() {
    'use strict';
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* Cards carry a paragraph each, so far fewer fit before the browser
       spends longer laying the page out than the author spends reading it. */
    const CARD_LIMIT = 40;
    /* How long words may sit unsaved in a box the author is still in.
       Leaving the box saves at once. Not shorter: every canon save records a
       revision holding the world summary and lore (megabytes on a Full
       world), so a save at every pause in a sentence would fill the disk
       with near-identical revisions. */
    const AUTOSAVE_MS = 20000;
    /* The largest body a browser lets a request carry past its page. */
    const KEEPALIVE_LIMIT = 60000;
    /* Separates bucket, entity and field in one DOM-safe key. Lore ids are
       `realm_1`-shaped and names are words, so neither contains it. */
    const KEY_SEP = '|';

    /* The prose an author owns, per kind, in the order they would write it.
       Everything absent from this table is absent on purpose: names belong
       to the rename sheet, and measured fields (a realm's territory share, a
       place of power's coordinates and terrain `kind`) are findings, not
       descriptions -- offering a box over one would invite an author to
       contradict their own map and call it canon. */
    const FIELDS = Object.freeze({
      /* `extra` marks prose the world never writes at all -- a realm's or
         a people's history is the author's story, not a blank the generator
         left -- so it is offered but not counted among the open questions. */
      realms: Object.freeze([
        { key: 'history', label: 'History', lines: 5, extra: true },
        { key: 'government_desc', label: 'How it governs', lines: 3 },
        { key: 'motto', label: 'Motto', lines: 2 },
        { key: 'strategic_strength', label: 'Strength', lines: 3 },
        { key: 'strategic_vulnerability', label: 'Weakness', lines: 3 },
        { key: 'ruler.name', label: 'Ruler', lines: 1 },
        { key: 'ruler.title', label: 'Ruler’s title', lines: 1 },
        { key: 'ruler.personality', label: 'Ruler’s character', lines: 2 },
        { key: 'ruler.secret_motive', label: 'Ruler’s secret', lines: 2 },
      ]),
      cultures: Object.freeze([
        { key: 'demonym', label: 'What one of them is called', lines: 1 },
        { key: 'archetype', label: 'In a phrase', lines: 1 },
        { key: 'philosophy', label: 'What they believe', lines: 4 },
        { key: 'history', label: 'Their history', lines: 5, extra: true },
        { key: 'architecture', label: 'What they build', lines: 3 },
        { key: 'attire', label: 'What they wear', lines: 3 },
        { key: 'diet', label: 'What they eat', lines: 3 },
        { key: 'military', label: 'How they fight', lines: 3 },
        { key: 'burial', label: 'How they bury their dead', lines: 3 },
        { key: 'taboos', label: 'What they will not do', lines: 3 },
      ]),
      /* A faith is the one kind the world leaves unnamed: it asks whether a
         realm keeps one ("Faith question for …"), so writing one starts with
         naming it. The name is saved as a rename (`renames.religions`), the
         way the lineage editor names one, so the question's wording is
         replaced wherever the world used it. */
      religions: Object.freeze([
        { key: 'name', label: 'Name', lines: 1, rename: true,
          placeholder: 'Name this faith' },
        { key: 'primary_doctrine', label: 'Doctrine', lines: 4 },
        { key: 'commandment', label: 'Its commandment', lines: 2 },
        { key: 'domain', label: 'Domain', lines: 1 },
        { key: 'clergy_title', label: 'What its clergy are called', lines: 1 },
        { key: 'holy_symbol', label: 'Holy symbol', lines: 2 },
        { key: 'sacred_site', label: 'Sacred site', lines: 1 },
        { key: 'history', label: 'Its history', lines: 4, extra: true },
      ]),
      places_of_power: Object.freeze([
        { key: 'name', label: 'Name', lines: 1, rename: true },
        { key: 'origin_legend', label: 'How it came to be', lines: 4 },
        { key: 'supernatural_phenomenon', label: 'What happens there', lines: 4 },
        { key: 'rumored_relic', label: 'What is said to lie there', lines: 3 },
      ]),
      /* Settlements are the one kind the forge writes no prose for at all.
         It measures them exhaustively and leaves the page blank on purpose,
         so every one of these starts empty and all of it is the author's.
         The labels match `lore_override.SETTLEMENT_PROSE_LABELS`, which is
         what the dossier and the vault page render from. */
      /* An era of the History page: its summary is generated, and the
         author's own words replace it (`timeline.eras` in the overrides). */
      eras: Object.freeze([
        { key: 'summary', label: 'What this era was', lines: 3 },
      ]),
      /* Trade has one field the world leaves open on purpose: what money is. */
      trade: Object.freeze([
        { key: 'currency_system', label: 'Currency', lines: 2 },
      ]),
      /* A constellation's lore (world/sky_constellations.py clean_lore),
         kept with the author's sky rather than the lore overrides. Each
         culture's name for it is a box of its own, added per figure
         (skyRows). `choices` names the list a box picks from. */
      constellations: Object.freeze([
        { key: 'story', label: 'Its story', lines: 6, extra: true },
        { key: 'culture', label: 'Who tells it', lines: 1, choices: 'cultures', extra: true },
        { key: 'season', label: 'Rides highest in', lines: 1, choices: 'seasons', extra: true },
        { key: 'faiths', label: 'Faiths it belongs to', lines: 1, choices: 'faiths', multiple: true, extra: true },
        { key: 'events', label: 'Its part in the Chronicle', lines: 1, choices: 'events', multiple: true, extra: true },
      ]),
      settlements: Object.freeze([
        { key: 'summary', label: 'In a phrase', lines: 2 },
        { key: 'known_for', label: 'Known for', lines: 3 },
        { key: 'who_runs_it', label: 'Who runs it', lines: 2 },
        { key: 'faith', label: 'Faith', lines: 1,
          placeholder: 'Leave blank to use the realm’s faith.' },
        { key: 'history', label: 'History', lines: 4 },
        { key: 'trouble', label: 'Trouble', lines: 3 },
        { key: 'sights', label: 'Worth seeing', lines: 3 },
        { key: 'notes', label: 'Notes', lines: 3 },
      ]),
    });

    /* Kind order and wording. Realms first because that is where an author
       with their own Compendium starts; settlements last because there are
       hundreds of them and they would otherwise push everything else off
       the first screen. */
    const KINDS = Object.freeze(['realms', 'cultures', 'religions',
                                 'places_of_power', 'eras', 'trade',
                                 'constellations', 'settlements']);

    /* The kinds the world writes prose for. A settlement's every field is
       blank by design rather than by omission, so counting those among the
       blanks would bury the hundred real open questions under three
       thousand empty boxes nobody asked for. */
    const GENERATED_KINDS = Object.freeze(['realms', 'cultures', 'religions',
                                           'places_of_power', 'eras', 'trade']);

    const KIND_LABELS = Object.freeze({
      realms: 'Realms', cultures: 'Cultures', religions: 'Faiths',
      places_of_power: 'Places of power', eras: 'Eras of history',
      trade: 'Trade', constellations: 'Constellations', settlements: 'Cities & towns',
    });
    /* The seasons a constellation may ride highest in. */
    const SEASON_LABELS = Object.freeze({ spring: 'spring', summer: 'summer', autumn: 'autumn', winter: 'winter' });

    /* Capitals, then secondary centres, then towns, each in its own order --
       ids are `C1`, `s3`, `t42`, and plain string order would put `t10`
       before `t9` and every town above every capital. */
    const SETTLEMENT_RANK = Object.freeze({ C: 0, s: 1, t: 2 });

    /* What the world says about a field it wrote itself, in the author's
       words rather than the schema's. `unset` is the interesting one: it is
       not missing data, it is a question left open. */
    /* Where a field's words came from is said in the shared provenance
       vocabulary (shared-helpers.js), the words every Compendium page and
       the Manuscript's world reference use. */
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    /* The rename sheet's pure decisions (which rows, how a batch is cut).
       Its own panel stays for its tests; this sheet is what the page draws. */
    const Rename = typeof module !== 'undefined' && module.exports
      ? require('./codex-bulk-rename.js') : globalThis.AtlasCodexBulkRename;
    const Words = Helpers.PROVENANCE;
    /* Counted and composed lines in the interface language, English when
       it is not loaded (the module's own tests). */
    function say(key, values = {}) {
      const language = globalThis.AtlasInterfaceLanguage;
      if (language?.t) return language.t(key, values);
      return key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    }
    const STATUS_LABELS = Object.freeze({
      unset: 'blank', generated: Words.suggested,
      generated_suggestion: Words.suggested, measured: Words.measured,
      author: Words.canon, author_intent: Words.canon,
    });

    function kindLabel(kind) {
      return KIND_LABELS[kind] || String(kind || 'Other');
    }

    /* The decisions this sheet makes, as plain functions of their inputs, so
       they can be checked without standing a DOM up around them. */

    /** Read a possibly nested field (`ruler.name`) as the text in its box. */
    function valueAt(entity, key) {
      let at = entity;
      for (const step of String(key || '').split('.')) {
        if (at === null || typeof at !== 'object') return '';
        at = at[step];
      }
      return at === null || at === undefined ? '' : String(at);
    }

    /** The text a field's box starts with. A name the world only suggested
        (an unnamed faith's question) is not a name, so its box starts empty. */
    function boxValue(entity, field) {
      if (field?.rename && statusAt(entity, field.key) === 'generated_suggestion') return '';
      return valueAt(entity, field?.key);
    }

    /** What the world says about where a field's text came from. */
    function statusAt(entity, key) {
      const path = String(key || '').split('.');
      const leaf = path.pop();
      let at = entity;
      for (const step of path) {
        if (at === null || typeof at !== 'object') return 'unset';
        at = at[step];
      }
      const status = at && at.field_status && at.field_status[leaf];
      return String(status || 'unset');
    }

    /** The key a lore entry is overridden by: its id, or failing that its
        name. Ids are stable across renames, which matters when an author
        renames something and describes it in the same sitting. */
    function entityKey(entry) {
      return String(entry?.id || entry?.name || '');
    }

    function fieldKey(bucket, id, key) {
      return [bucket, id, key].join(KEY_SEP);
    }

    function parseKey(value) {
      const parts = String(value || '').split(KEY_SEP);
      if (parts.length !== 3) return null;
      const [bucket, id, key] = parts;
      if (!bucket || !id || !key) return null;
      return { bucket, id, key };
    }

    function settlementOrder(id) {
      const match = /^([A-Za-z]+)(\d+)$/.exec(String(id || ''));
      if (!match) return [9, 0];
      return [SETTLEMENT_RANK[match[1]] ?? 8, Number(match[2])];
    }

    /** Every settlement in the world as a describable entry.

        Unlike the other kinds there is nothing in the lore to list, so this
        composes one: the name registry says which settlements exist and what
        they are called, the gazetteer index says what each one is in a line,
        and the applied lore carries back whatever the author has already
        written. Described ones sort first, so the sheet opens on the work
        rather than on four hundred blank towns. */
    function settlementRows(records, lore, subtitles) {
      const written = new Map();
      for (const entry of (lore?.settlements || [])) {
        if (entry && entry.id) written.set(String(entry.id), entry);
      }
      const context = subtitles instanceof Map
        ? subtitles : new Map(Object.entries(subtitles || {}));
      const rows = [];
      for (const record of records || []) {
        if (record?.type !== 'cities') continue;
        const id = String(record.feature_id || '');
        if (!id) continue;
        rows.push({
          ...(written.get(id) || {}),
          id,
          name: String(record.canonical || record.generated || id),
          subtitle: String(context.get(id) || context.get(`cities:${id}`) || ''),
          described: written.has(id),
        });
      }
      rows.sort((a, b) => {
        if (a.described !== b.described) return a.described ? -1 : 1;
        const [ra, na] = settlementOrder(a.id);
        const [rb, nb] = settlementOrder(b.id);
        return ra - rb || na - nb;
      });
      return rows;
    }

    /** The entries of one kind as the sheet lists them. Eras are the History
        page's, keyed by their name (the overrides match an era by it); trade
        is one entry, the world's economy. */
    function rowsFor(lore, bucket, settlements = [], sky = []) {
      if (bucket === 'settlements') return settlements || [];
      if (bucket === 'constellations') return sky || [];
      if (bucket === 'eras') {
        return (Array.isArray(lore?.timeline) ? lore.timeline : [])
          .filter(era => era && era.era)
          .map(era => ({ ...era, id: String(era.era), name: String(era.era) }));
      }
      if (bucket === 'trade') {
        return lore?.trade && typeof lore.trade === 'object'
          ? [{ ...lore.trade, id: 'trade', name: 'Trade and economy' }] : [];
      }
      return Array.isArray(lore?.[bucket]) ? lore[bucket] : [];
    }

    /** The cards a filter, a search and the blanks toggle leave, in lore
        order, each carrying the fields it is allowed to offer. `only` keeps
        one entry, for an Edit button beside that entry in the Compendium. */
    function entities(lore, { kind = 'all', query = '', blanksOnly = false,
                              settlements = [], sky = [], only = '' } = {}) {
      const needle = String(query || '').trim().toLowerCase();
      const out = [];
      for (const bucket of KINDS) {
        if (kind !== 'all' && kind !== bucket) continue;
        const rows = rowsFor(lore, bucket, settlements, sky);
        for (const entry of rows) {
          const id = entityKey(entry);
          if (!id) continue;
          if (only && id !== only) continue;
          const name = String(entry.name || id);
          const subtitle = String(entry.subtitle || '');
          if (needle && !`${name} ${kindLabel(bucket)} ${id} ${subtitle} `
            .toLowerCase().includes(needle)) continue;
          // A constellation adds a box for each culture's name for it.
          const fields = (entry.fieldsList || FIELDS[bucket])
            .map(field => ({
              ...field,
              id: fieldKey(bucket, id, field.key),
              value: boxValue(entry, field),
              status: statusAt(entry, field.key),
              choices: field.choices ? (entry.choices?.[field.choices] || []) : null,
            }))
            // A list with nothing to pick from (a world with no Chronicle) is left out.
            .filter(field => !field.choices || field.choices.length)
            .filter(field => !blanksOnly || (!field.value && !field.extra));
          if (!fields.length) continue;
          out.push({ bucket, id, name, fields, subtitle,
                     /* The generator asks faith questions in prose; they are
                        the best prompt an author could be given, so the card
                        carries the question it is the answer to. */
                     question: String(entry.author_question || '') });
        }
      }
      return out;
    }

    /** How many describable entries each kind has. */
    function tally(lore, settlements = [], sky = []) {
      const counts = new Map();
      for (const bucket of KINDS) {
        const rows = rowsFor(lore, bucket, settlements, sky);
        const n = rows.filter(entry => entityKey(entry)).length;
        if (n) counts.set(bucket, n);
      }
      return counts;
    }

    /** How many fields the world left blank -- the size of the invitation.

        Settlements are not counted. Every one of their fields is blank on a
        world nobody has written in yet, and folding four hundred towns into
        this number would turn a hundred real open questions into three
        thousand and say nothing at all. */
    function blanks(lore) {
      let total = 0;
      for (const bucket of GENERATED_KINDS) {
        total += entities(lore, { kind: bucket, blanksOnly: true })
          .reduce((sum, entry) => sum + entry.fields.length, 0);
      }
      return total;
    }

    /** How many settlements the author has written something about. */
    function describedCount(rows) {
      return (rows || []).filter(row => row && row.described).length;
    }

    /* A registry record and the lore entry that is the same thing.

       The name registry keys a realm's hearth (`realms:C1`) and a place of
       power's map id (`powers:P1`). The lore keys the same realm `realm_1`
       and the same place `poi_1`. Cities share one id. Faiths, eras, trade
       and constellations are lore only, so they have a description and no
       registry row. */
    function recordKey(record) {
      return String(record?.id || `${record?.type}:${record?.feature_id}`);
    }

    function loreKeyFor(record) {
      const feature = String(record?.feature_id || '');
      const type = String(record?.type || '');
      const hearth = /^C(\d+)$/.exec(feature);
      const power = /^P(\d+)$/.exec(feature);
      if (type === 'cities') return { bucket: 'settlements', id: feature };
      if (type === 'powers') return { bucket: 'places_of_power', id: power ? `poi_${power[1]}` : feature };
      /* C1 is the first realm in the lore, whether that entry is id realm_1
         (a generated world) or realm_0 (a saved world that counted from
         zero). The canon engine resolves a hearth the same way. */
      if (type === 'realms' || type === 'cultures') {
        return { bucket: type, id: feature, index: hearth ? Number(hearth[1]) - 1 : null };
      }
      return null;
    }

    function matchRecord(records, entry, index) {
      for (const record of records || []) {
        const link = loreKeyFor(record);
        if (!link || link.bucket !== entry.bucket) continue;
        if (link.id === entry.id || String(record.feature_id || '') === entry.id) return record;
        if (link.index != null && link.index === index) return record;
      }
      return null;
    }

    /** Registry rows with the description of the same thing beside them.

        Describable kinds come first, so a faith is not pushed off the first
        screen by every river. Registry names with no prose (rivers, peaks)
        follow. A filter, a search, the blanks toggle and one-entry focus
        narrow the same list. */
    function joinRows(lore, records, { kind = 'all', query = '', blanksOnly = false,
                                       settlements = [], sky = [], only = '' } = {}) {
      const described = entities(lore, { kind: 'all', query: '', blanksOnly,
                                        settlements, sky, only: '' });
      const used = new Set();
      const rows = [];
      const seen = new Map();
      for (const entry of described) {
        const index = seen.get(entry.bucket) || 0;
        seen.set(entry.bucket, index + 1);
        const record = matchRecord(records, entry, index);
        if (record) used.add(recordKey(record));
        rows.push({ record, entry });
      }
      if (!blanksOnly) {
        for (const record of records || []) {
          if (!record || used.has(recordKey(record))) continue;
          rows.push({ record, entry: null });
        }
      }
      const filter = kind === 'cities' ? 'settlements'
        : kind === 'powers' ? 'places_of_power' : kind;
      const needle = String(query || '').trim().toLowerCase();
      return rows.filter(row => {
        const rowKind = row.entry ? row.entry.bucket : row.record.type;
        if (filter !== 'all' && rowKind !== filter && row.record?.type !== filter) return false;
        if (only) {
          const ids = [row.entry?.id, row.record?.id, row.record?.feature_id].map(value => String(value || ''));
          if (!ids.includes(String(only))) return false;
        }
        if (!needle) return true;
        const name = row.record ? Rename.nameOf(row.record) : row.entry?.name;
        return `${name || ''} ${row.record?.type || ''} ${row.record?.feature_id || ''} ${row.record?.id || ''} ${
          row.entry?.name || ''} ${row.entry?.id || ''} ${row.entry?.subtitle || ''} ${kindLabel(rowKind)}`
          .toLowerCase().includes(needle);
      });
    }

    /** Whether typing `value` over a field is a change worth sending.

        Unlike a name, a description may legitimately be cleared: an author
        who disagrees with a generated motto should be able to delete it
        rather than being made to replace it with something. So emptying a
        filled field counts, and typing nothing into an empty one does not. */
    function isEdit(current, value) {
      return String(value ?? '') !== String(current ?? '');
    }

    function renameField(bucket, key) {
      return Boolean((FIELDS[bucket] || []).find(field => field.key === key)?.rename);
    }

    /** Edits as the nested patch the canon engine merges, nesting dotted
        fields (`ruler.name`) the way the engine reads them. */
    function plan(edits) {
      const patch = {};
      for (const [key, value] of edits || []) {
        const parsed = parseKey(key);
        if (!parsed) continue;
        // A constellation's lore is kept with the sky (skyPlan), not here.
        if (parsed.bucket === 'constellations') continue;
        // An era's words live in `timeline.eras`, keyed by the era's name,
        // and trade's in the flat `trade` bucket: the two shapes the canon
        // engine reads that are not a list of entries by id.
        if (parsed.bucket === 'eras') {
          const timeline = patch.timeline || (patch.timeline = { eras: {} });
          const era = timeline.eras[parsed.id] || (timeline.eras[parsed.id] = {});
          era[parsed.key] = String(value ?? '');
          continue;
        }
        if (parsed.bucket === 'trade') {
          (patch.trade || (patch.trade = {}))[parsed.key] = String(value ?? '');
          continue;
        }
        // A name is a rename, and a name cannot be cleared: an emptied box
        // leaves the name as it was.
        if (renameField(parsed.bucket, parsed.key)) {
          const name = String(value ?? '').trim();
          if (!name) continue;
          const renames = patch.renames || (patch.renames = {});
          const bucket = parsed.bucket === 'places_of_power' ? 'powers' : parsed.bucket;
          (renames[bucket] || (renames[bucket] = {}))[parsed.id] = name;
          continue;
        }
        const bucket = patch[parsed.bucket] || (patch[parsed.bucket] = {});
        const entry = bucket[parsed.id] || (bucket[parsed.id] = {});
        const path = parsed.key.split('.');
        const leaf = path.pop();
        let at = entry;
        for (const step of path) {
          if (!at[step] || typeof at[step] !== 'object') at[step] = {};
          at = at[step];
        }
        at[leaf] = String(value ?? '');
      }
      return patch;
    }

    /** Constellation edits as the sky's lore route takes them:
        `{figures: {id: {field: value}}}`, a culture's name as `names.C3`. */
    function skyPlan(edits) {
      const figures = {};
      for (const [key, value] of edits || []) {
        const parsed = parseKey(key);
        if (!parsed || parsed.bucket !== 'constellations') continue;
        (figures[parsed.id] || (figures[parsed.id] = {}))[parsed.key] = String(value ?? '');
      }
      return Object.keys(figures).length ? { figures } : null;
    }

    /** A figure of the sky's lore read (GET observatory/constellations/lore)
        as a card's entry: its lore in the boxes, a box for each culture's
        name with the name the culture's tongue made for it shown faintly. */
    function skyRows(body) {
      const options = body?.options || {};
      const cultures = Array.isArray(options.cultures) ? options.cultures : [];
      const choices = {
        cultures: [{ value: '', label: 'Nobody in particular', said: true },
          ...cultures.map(row => ({ value: String(row.id), label: String(row.name) }))],
        seasons: [{ value: '', label: 'As the sky has it', said: true },
          ...(options.seasons || Object.keys(SEASON_LABELS))
            .map(key => ({ value: key, label: SEASON_LABELS[key] || key, said: true }))],
        faiths: (options.faiths || []).map(row => ({ value: String(row.id), label: String(row.name) })),
        events: (options.events || []).map(row => ({ value: String(row.id), label: String(row.title) })),
      };
      return (body?.figures || []).map(figure => {
        const lore = figure.lore || {};
        const made = options.figures?.[String(figure.id)] || {};
        const names = {};
        const status = {};
        const nameFields = cultures.map(culture => {
          names[culture.id] = lore.names?.[culture.id] || '';
          return { key: `names.${culture.id}`, label: 'Name among {people}', labelValues: { people: culture.name },
                   lines: 1, placeholder: made.names?.[culture.id] || '', extra: true, madeName: true };
        });
        for (const field of FIELDS.constellations) {
          const value = lore[field.key];
          status[field.key] = (Array.isArray(value) ? value.length : value) ? 'author' : 'unset';
        }
        return {
          id: String(figure.id), name: String(figure.name || figure.id),
          subtitle: figure.season ? say('Constellation; rides highest in {season}', { season: say(SEASON_LABELS[figure.season] || figure.season) })
            : say('Constellation'),
          story: lore.story || '', culture: lore.culture || '', season: lore.season || '',
          faiths: (lore.faiths || []).join(','), events: (lore.events || []).join(','),
          names: { ...names, field_status: Object.fromEntries(Object.entries(names)
            .map(([key, value]) => [key, value ? 'author' : 'generated'])) },
          field_status: status,
          fieldsList: [...FIELDS.constellations, ...nameFields],
          choices,
        };
      });
    }

    /** The patch folded into the overrides document already on the server,
        so saving a description never erases a rename, a note or another
        entity's prose that this sheet was not even showing. */
    function merge(current, patch) {
      const out = { ...(current || {}) };
      for (const [bucket, entries] of Object.entries(patch || {})) {
        const kept = { ...(out[bucket] || {}) };
        for (const [id, fields] of Object.entries(entries)) {
          // A flat bucket (trade) holds its values directly.
          if (!fields || typeof fields !== 'object' || Array.isArray(fields)) {
            kept[id] = fields;
            continue;
          }
          const before = kept[id];
          const after = { ...(before && typeof before === 'object' ? before : {}) };
          for (const [field, value] of Object.entries(fields)) {
            after[field] = value && typeof value === 'object' && !Array.isArray(value)
              ? { ...(after[field] && typeof after[field] === 'object'
                      ? after[field] : {}), ...value }
              : value;
          }
          kept[id] = after;
        }
        out[bucket] = kept;
      }
      return out;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const request = context.fetch || ((...args) => fetch(...args));
      const announce = context.announceInteraction || (() => {});
      const listeners = [];
      /* Only what the author actually changed, keyed by bucket|id|field. */
      const edits = new Map();
      let filterKind = 'all';
      let query = '';
      let blanksOnly = false;
      /* One entry, opened from its Edit button in the Compendium or a dossier,
         and where the author came from so they can go straight back. */
      let only = '';
      let back = null;
      let focusField = '';
      let renderedWorld = null;
      let busy = false;
      /* The world the pending edits were typed into: they are saved there
         even if the author has opened another world since. */
      let editsWorld = null;
      let failure = '';
      let savedOnce = false;
      let autosaveTimer = null;
      /* The entry whose earlier versions are open, and what was read. */
      let history = { key: '', versions: [] };
      const setTimer = context.setTimeout || ((callback, delay) => globalThis.setTimeout(callback, delay));
      const clearTimer = context.clearTimeout || (handle => { if (handle) globalThis.clearTimeout(handle); });
      let initialized = false;
      let subtitles = new Map();
      let subtitlesWorld = null;
      /* The constellations' lore, read with the sky (world/sky_lore.py). */
      let sky = [];
      let skyWorld = null;
      /* Name drafts, the same map Rename everything kept, so a redraw
         while a meaning is half typed still has it. Separate from the
         description edits: a 409 on names must not block a description save. */
      const drafts = state.nameBulkDrafts ||= new Map();
      let nameEdits = new Map();
      let meanings = new Map();
      let suggestedMeanings = new Map();
      let nameDraft = null;
      let nameBusy = false;

      function selectDraft() {
        const world = state.activeWorldId;
        if (!drafts.has(world)) drafts.set(world, { world, edits: new Map(),
          meanings: new Map(), suggestions: new Map(), revision: state.activeWorldData?.names_revision });
        nameDraft = drafts.get(world);
        nameEdits = nameDraft.edits;
        meanings = nameDraft.meanings;
        suggestedMeanings = nameDraft.suggestions;
        if (!nameEdits.size && !meanings.size) nameDraft.revision = state.activeWorldData?.names_revision;
        return nameDraft;
      }

      function nameChangedCount() {
        return new Set([...nameEdits.keys(), ...meanings.keys()]).size;
      }

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push({ target, type, handler });
      }

      function host() {
        return context.host?.() || doc.getElementById?.('dossier-content') || null;
      }

      function lore() {
        return state.activeWorldData?.lore || null;
      }

      function registry() {
        const held = state.activeWorldData?.summary?.name_registry
          || state.activeWorldData?.name_registry || {};
        return Array.isArray(held.records) ? held.records : [];
      }

      function settlements() {
        return settlementRows(registry(), lore(), subtitles);
      }

      /* The constellations and their lore, fetched once per world like the
         subtitles: a sky that cannot be read leaves the rest of the sheet. */
      async function loadSky({ force = false } = {}) {
        const worldId = state.activeWorldId;
        if (!worldId || (!force && skyWorld === worldId)) return;
        skyWorld = worldId;
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/observatory/constellations/lore`);
          const body = await response.json();
          if (!response.ok || state.activeWorldId !== worldId) return;
          sky = skyRows(body);
          if (showing()) Helpers.keepFocus(doc, render);
        } catch (error) {
          skyWorld = null;
        }
      }

      /* Constellation edits go to the sky; the rest to the lore overrides. */
      function splitSky(sent) {
        const lore = new Map();
        const stars = new Map();
        for (const [key, value] of sent) (parseKey(key)?.bucket === 'constellations' ? stars : lore).set(key, value);
        return [lore, skyPlan(stars)];
      }

      async function saveSky(worldId, changes, options = {}) {
        if (!changes) return;
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/observatory/constellations/lore`, {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(changes), ...options });
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(globalThis.AtlasInterfaceLanguage?.say?.(body.i18n?.error, body.error)
            || body.error || say('The constellations’ lore was not saved'));
        }
      }

      /* One line of measured context per settlement -- "Capital · Miyakoku ·
         monsoon delta" -- so an author about to write about a Duinirhos can
         see which Duinirhos it is. Fetched once per world and never blocking:
         without it the sheet is still perfectly usable, just quieter. */
      async function loadSubtitles() {
        const worldId = state.activeWorldId;
        if (!worldId || subtitlesWorld === worldId) return;
        subtitlesWorld = worldId;
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/gazetteer`);
          const body = await response.json();
          if (!response.ok || state.activeWorldId !== worldId) return;
          const next = new Map();
          for (const entry of (body.entries || [])) {
            if (entry?.kind === 'cities' && entry.id) {
              next.set(String(entry.id).replace(/^cities:/, ''),
                       String(entry.subtitle || ''));
            }
          }
          subtitles = next;
          render();
        } catch (error) {
          /* A missing gazetteer costs a subtitle, not the sheet. */
          subtitlesWorld = null;
        }
      }

      function fieldHtml(entry, field) {
        const pending = edits.has(field.id) ? edits.get(field.id) : field.value;
        const changed = isEdit(field.value, pending);
        const status = say(STATUS_LABELS[field.status] || field.status);
        const single = field.lines <= 1;
        const label = say(field.label, field.labelValues || {});
        const chosen = new Set(String(pending || '').split(',').filter(Boolean));
        const control = field.choices
          ? `<select data-describe-field="${escapeHtml(field.id)}"${field.multiple ? ' multiple size="4"' : ''}
                     aria-label="${escapeHtml(say('{field} for {name}', { field: label, name: entry.name }))}">${
              field.choices.map(option => `<option value="${escapeHtml(option.value)}"${
                (field.multiple ? chosen.has(option.value) : String(pending || '') === option.value) ? ' selected' : ''}>${
                escapeHtml(option.said ? say(option.label) : option.label)}</option>`).join('')}</select>`
          : field.madeName
            ? `<input type="text" value="${escapeHtml(pending)}" data-describe-field="${escapeHtml(field.id)}"
                      placeholder="${escapeHtml(field.placeholder || '')}"
                      aria-label="${escapeHtml(say('{field} for {name}', { field: label, name: entry.name }))}">`
          : single
          ? `<input type="text" value="${escapeHtml(pending)}"
                    data-describe-field="${escapeHtml(field.id)}"${field.placeholder
                      ? ` placeholder="${escapeHtml(field.placeholder)}" data-i18n-attrs="placeholder"` : ''}
                    aria-label="${escapeHtml(say('{field} for {name}', { field: label, name: entry.name }))}">`
          : `<textarea rows="${field.lines}"
                       data-describe-field="${escapeHtml(field.id)}"
                       aria-label="${escapeHtml(say('{field} for {name}', { field: label, name: entry.name }))}"
                       >${escapeHtml(pending)}</textarea>`;
        return `<div class="bulk-describe-field${changed ? ' is-changed' : ''}${
          field.value ? '' : ' is-blank'}" data-describe-row="${escapeHtml(field.id)}">
          <label>
            <span class="bulk-describe-label">${escapeHtml(label)}</span>
            <span class="bulk-describe-status" data-status="${escapeHtml(field.status)}"
              >${escapeHtml(status)}</span>
            ${control}
          </label>
          ${field.rename || field.choices || field.madeName ? '' : `<button type="button" class="btn btn-ghost btn-sm" data-describe-insert-name
            aria-label="${escapeHtml(say('Insert a name into {field} for {name}', { field: field.label, name: entry.name }))}" data-i18n="Insert a name">Insert a name</button>`}
        </div>`;
      }

      function recordById(id) {
        return registry().find(row => recordKey(row) === id) || null;
      }

      function pendingName(record) {
        return nameEdits.has(recordKey(record)) ? nameEdits.get(recordKey(record)) : Rename.nameOf(record);
      }

      function meaningBaseline(record) {
        return nameEdits.has(recordKey(record)) ? '' : Rename.meaningOf(record);
      }

      function meaningShown(record) {
        return meanings.has(recordKey(record)) ? meanings.get(recordKey(record)) : meaningBaseline(record);
      }

      function meaningPlaceholder(record) {
        if (nameEdits.has(recordKey(record))) return t('A new name — say what it means');
        return record.meaning_source === 'unrecorded'
          ? t('Not recorded — say what it means') : t('What it means');
      }

      /* A faith's name is a description-side rename (no registry row). A
         place of power keeps that box too, because it writes
         renames.powers[poi_1] while the registry box writes powers[P1]. */
      function movedName(row) {
        if (row.record) return null;
        return (row.entry?.fields || []).find(field => field.rename) || null;
      }

      function proseFields(row) {
        const moved = movedName(row);
        return (row.entry?.fields || []).filter(field => field !== moved);
      }

      function dossierEditId(row) {
        if (row.record && /^(cities|realms|tongues):/.test(recordKey(row.record))) return recordKey(row.record);
        if (row.entry?.bucket === 'settlements') return `cities:${row.entry.id}`;
        if (row.entry?.bucket === 'realms') return row.entry.id;
        return '';
      }

      function rowTitle(row) {
        if (row.record) return Rename.nameOf(row.record);
        return String(row.entry?.name || row.entry?.id || '');
      }

      function rowKind(row) {
        if (row.entry) return kindLabel(row.entry.bucket);
        return Rename.label(row.record.type);
      }

      function rowHtml(row) {
        const entry = row.entry;
        const record = row.record;
        const title = rowTitle(row);
        const editId = dossierEditId(row);
        const moved = movedName(row);
        const prose = proseFields(row);
        const nameChanged = record ? (pendingName(record) !== Rename.nameOf(record) || meanings.has(recordKey(record))) : false;
        const described = entry ? entry.fields.some(field => edits.has(field.id)) : false;
        const entityKey = entry ? entry.bucket + KEY_SEP + entry.id : '';
        const nameCell = record
          ? `<input type="text" value="${escapeHtml(pendingName(record))}"
                   data-rename-entity="${escapeHtml(recordKey(record))}"
                   aria-label="${escapeHtml(t('Name for {name}', { name: Rename.nameOf(record) }))}"
                   spellcheck="false">
            ${context.suggestNames ? `<button type="button" class="btn btn-ghost btn-sm" data-rename-suggest="${escapeHtml(recordKey(record))}" data-tip="Suggest a name and meaning for this entry to review before saving." aria-label="${escapeHtml(t('Suggest names for {name}', { name: Rename.nameOf(record) }))}" data-i18n="Suggest names">Suggest names</button>` : ''}`
          : moved
            ? fieldHtml(entry, moved)
            : `<span class="bulk-canon-title">${escapeHtml(title)}</span>`;
        const meaningCell = record
          ? `<input type="text" value="${escapeHtml(meaningShown(record))}"
                   data-rename-meaning="${escapeHtml(recordKey(record))}"
                   aria-label="${escapeHtml(t('What {name} means', { name: Rename.nameOf(record) }))}"
                   placeholder="${escapeHtml(meaningPlaceholder(record))}"
                   maxlength="200" spellcheck="true">`
          : '';
        return `<tr class="bulk-canon-row${nameChanged || described ? ' is-changed' : ''}"${
          entityKey ? ` data-describe-entity="${escapeHtml(entityKey)}"` : ''}${
          record ? ` data-rename-row="${escapeHtml(recordKey(record))}"` : ''}>
          <td class="bulk-rename-kind">${escapeHtml(entry?.subtitle || say(rowKind(row)))}</td>
          <td class="bulk-rename-input">
            ${nameCell}
            ${editId ? `<button type="button" class="btn btn-ghost btn-sm" data-dossier-edit="${escapeHtml(editId)}">${escapeHtml(t('Edit all fields'))}</button>` : ''}
          </td>
          <td class="bulk-rename-was">${nameChanged
            ? escapeHtml(t('was {name}', { name: Rename.nameOf(record) })) : ''}</td>
          <td class="bulk-rename-gloss">${meaningCell}</td>
          <td class="bulk-canon-prose">
            ${entry && entry.bucket !== 'constellations' ? `<button type="button" class="btn btn-ghost btn-sm bulk-describe-history-toggle"
                    data-describe-history="${escapeHtml(entityKey)}"
                    aria-expanded="${history.key === entityKey}"
                    aria-label="${escapeHtml(say('Earlier versions of {name}', { name: entry.name }))}"
                    data-i18n="Earlier versions">Earlier versions</button>` : ''}
            ${history.key === entityKey && entry ? historyHtml(entry) : ''}
            ${entry?.question ? `<p class="bulk-describe-question">${escapeHtml(entry.question)}</p>` : ''}
            <div class="bulk-describe-fields">${prose.map(field => fieldHtml(entry, field)).join('')}</div>
          </td>
        </tr>`;
      }

      /* Earlier versions of one entry, as the world's revisions kept them
         (world/lore_entry_history.py): each one the author can put back. */
      function stamp(seconds) {
        if (!Number.isFinite(seconds)) return '';
        try {
          return new Date(seconds * 1000).toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.(),
            { dateStyle: 'medium', timeStyle: 'short' });
        } catch (_error) {
          return new Date(seconds * 1000).toISOString();
        }
      }

      function versionHtml(entry, version, index) {
        const rows = (FIELDS[entry.bucket] || [])
          .map(field => ({ label: field.label, value: valueAt(version.value || {}, field.key) }))
          .filter(row => row.value);
        const body = rows.length
          ? `<dl>${rows.map(row => `<dt>${escapeHtml(row.label)}</dt><dd>${escapeHtml(row.value)}</dd>`).join('')}</dl>`
          : `<p class="side-note" data-i18n="None of your words: the world’s own.">None of your words: the world’s own.</p>`;
        return `<li class="bulk-describe-version${version.current ? ' is-current' : ''}">
          <header>
            <span>${escapeHtml(stamp(version.saved_at))}</span>
            ${version.current
              ? `<span class="bulk-describe-status" data-i18n="Current">Current</span>`
              : `<button type="button" class="btn btn-ghost btn-sm" data-describe-restore="${index}"
                   ${busy ? 'disabled' : ''} data-i18n="Restore this version">Restore this version</button>`}
          </header>
          ${body}
        </li>`;
      }

      function historyHtml(entry) {
        let body;
        if (history.loading) body = `<p class="side-note" data-i18n="Reading earlier versions…">Reading earlier versions…</p>`;
        else if (history.error) body = `<p class="side-note">${escapeHtml(history.error)}</p>`;
        else if (history.versions.length < 2 && !history.versions.some(row => !row.current)) {
          body = `<p class="side-note" data-i18n="No earlier versions yet. Each save keeps one.">No earlier versions yet. Each save keeps one.</p>`;
        } else {
          body = `<ol class="bulk-describe-versions">${
            history.versions.map((version, index) => versionHtml(entry, version, index)).join('')}</ol>`;
        }
        return `<div class="bulk-describe-history" role="region"
                     aria-label="${escapeHtml(say('Earlier versions of {name}', { name: entry.name }))}">${body}</div>`;
      }

      async function toggleHistory(key) {
        if (history.key === key) {
          history = { key: '', versions: [] };
          render();
          return;
        }
        const parsed = parseKey(`${key}${KEY_SEP}x`);
        const worldId = state.activeWorldId;
        if (!parsed || !worldId) return;
        history = { key, loading: true, versions: [] };
        render();
        try {
          const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/lore_entry_history?bucket=${
            encodeURIComponent(parsed.bucket)}&id=${encodeURIComponent(parsed.id)}`);
          const body = await response.json();
          if (!response.ok) throw new Error(body.error || t('The earlier versions could not be read'));
          if (history.key !== key || state.activeWorldId !== worldId) return;
          history = { key, versions: Array.isArray(body.versions) ? body.versions : [] };
        } catch (error) {
          if (history.key === key) history = { key, versions: [], error: error.message };
        }
        render();
      }

      /* Restoring is one canon save of the entry as it was, so Undo takes it
         back. Pending edits to that entry give way to the version chosen. */
      async function restoreVersion(index) {
        const version = history.versions[index];
        const parsed = parseKey(`${history.key}${KEY_SEP}x`);
        const worldId = state.activeWorldId;
        if (!version || !parsed || !worldId || busy) return;
        const prefix = history.key + KEY_SEP;
        for (const key of [...edits.keys()]) if (key.startsWith(prefix)) edits.delete(key);
        const path = parsed.bucket === 'eras' ? ['timeline', 'eras', parsed.id]
          : parsed.bucket === 'trade' ? ['trade'] : [parsed.bucket, parsed.id];
        const name = entryName(parsed);
        busy = true;
        syncBar();
        try {
          await Helpers.updateLoreOverrides({ fetch: request, label: t('restoring an earlier {name}', { name }) }, worldId,
            held => {
              let at = held;
              for (const step of path.slice(0, -1)) {
                if (!at[step] || typeof at[step] !== 'object') at[step] = {};
                at = at[step];
              }
              const leaf = path.at(-1);
              if (version.value && typeof version.value === 'object') at[leaf] = Helpers.cloneJson(version.value);
              else delete at[leaf];
              return held;
            });
          savedOnce = true;
          history = { key: '', versions: [] };
          await context.refreshWorldData?.();
          announce('completed', say('Earlier version restored'), say('Undo canon edit takes it back.'));
        } catch (error) {
          announce('failed', say('That version was not restored'), error.message, '');
        } finally {
          busy = false;
          if (showing()) render();
        }
      }

      function render() {
        const target = host();
        if (!target) return;
        flushOtherWorld();
        // Cheap after the first world: it returns at once once this world's
        // subtitles are in hand, and re-fetches when the author opens another.
        loadSubtitles();
        loadSky();
        selectDraft();
        const world = lore();
        const places = settlements();
        const named = registry();
        const byKind = tally(world, places, sky);
        if (!byKind.size && !named.length) {
          renderedWorld = state.activeWorldId;
          target.innerHTML = '<div class="empty-state"><p data-i18n="This world has no lore to describe.">This world has no lore to describe.</p></div>';
          return;
        }
        const shown = joinRows(world, named, { kind: filterKind, query, blanksOnly,
          settlements: places, sky, only });
        const open = blanks(world);
        const written = describedCount(places);
        const changed = edits.size;
        const namesChanged = nameChangedCount();
        const undoable = (changed || namesChanged) && !busy && !nameBusy;
        const linked = new Set(['realms', 'cultures', 'cities', 'powers']);
        const options = ['all', ...byKind.keys(),
          ...[...Rename.tally(named).keys()].filter(type => !linked.has(type) && !byKind.has(type))];
        if (filterKind !== 'all' && !options.includes(filterKind)) options.push(filterKind);
        const focused = only ? shown[0] : null;
        const focusedName = focused ? rowTitle(focused) : '';
        /* Autosave can repaint after focus leaves a field. Keep the selection
           for Insert a name, even when the author has moved to another box.
           One query of the boxes: a second would restore a selection twice. */
        const sameWorld = renderedWorld === state.activeWorldId;
        renderedWorld = state.activeWorldId;
        const typing = doc.activeElement?.closest?.('[data-describe-field]');
        const typingKey = sameWorld && typing && target.contains?.(typing) ? typing.dataset.describeField : '';
        const typingName = doc.activeElement?.closest?.('[data-rename-entity], [data-rename-meaning]');
        const nameFocus = sameWorld && typingName && target.contains?.(typingName)
          ? (typingName.dataset.renameEntity
            ? `entity:${typingName.dataset.renameEntity}`
            : `meaning:${typingName.dataset.renameMeaning}`)
          : '';
        const selections = new Map();
        if (sameWorld) {
          for (const box of target.querySelectorAll?.('[data-describe-field], [data-rename-entity], [data-rename-meaning]') || []) {
            if (!Number.isInteger(box.selectionStart)) continue;
            const key = box.dataset.describeField
              || (box.dataset.renameEntity ? `entity:${box.dataset.renameEntity}` : '')
              || (box.dataset.renameMeaning ? `meaning:${box.dataset.renameMeaning}` : '');
            if (!key) continue;
            selections.set(key, {
              value: box.value, start: box.selectionStart, end: box.selectionEnd, direction: box.selectionDirection,
            });
          }
        }
        const limit = Rename.VISIBLE_LIMIT;
        target.innerHTML = `
          <div class="bulk-describe bulk-rename" data-bulk-describe data-bulk-rename>
            ${focused || back ? `<div class="bulk-describe-focus" role="group" aria-label="Where you came from" data-i18n-attrs="aria-label">
              ${back ? `<button type="button" class="btn btn-ghost btn-sm" data-describe-back>${escapeHtml(say('Back to {place}', { place: back.label }))}</button>` : ''}
              ${focused ? `<span>${escapeHtml(say('Editing {name} only.', { name: focusedName }))}</span>
              <button type="button" class="btn btn-ghost btn-sm" data-describe-all data-i18n="Show everything">Show everything</button>` : ''}
            </div>` : ''}
            <h1>${escapeHtml(focused ? say('Edit {name}', { name: focusedName }) : say('Names and descriptions'))}</h1>
            ${focused ? '' : `<p class="bulk-describe-intro"><span data-i18n="Applied names are kept against their feature and survive regeneration.">Applied names are kept against their feature and survive regeneration.</span>
              ${escapeHtml(open
              ? say(open === 1 ? '1 field is still blank.' : '{count} fields are still blank.', { count: open }) : say('Nothing is left blank.'))}
              ${places.length ? ` ${escapeHtml(say('{written} of {count} settlements described.', { written, count: places.length }))}` : ''}</p>`}
            <div class="bulk-describe-bar bulk-rename-bar">
              <label class="bulk-describe-filter bulk-rename-filter">
                <span data-i18n="Show">Show</span>
                <select data-describe-filter data-rename-filter>${options.map(kind => `
                  <option value="${escapeHtml(kind)}"${kind === filterKind ? ' selected' : ''}>${
                    kind === 'all'
                      ? escapeHtml(say('Everything'))
                      : `${escapeHtml(say(byKind.has(kind) || KINDS.includes(kind) ? kindLabel(kind) : Rename.label(kind)))} (${
                        byKind.has(kind) ? byKind.get(kind) : (Rename.tally(named).get(kind) || 0)})`}</option>`).join('')}
                </select>
              </label>
              <label class="bulk-describe-search bulk-rename-search">
                <span data-i18n="Find">Find</span>
                <input type="search" data-describe-search data-rename-search value="${escapeHtml(query)}"
                       placeholder="a name, or part of one" spellcheck="false" data-i18n-attrs="placeholder">
              </label>
              <label class="bulk-describe-blanks">
                <input type="checkbox" data-describe-blanks${blanksOnly ? ' checked' : ''}>
                <span data-i18n="Only what is blank">Only what is blank</span>
              </label>
              <span class="bulk-rename-count" role="status" aria-live="polite">${escapeHtml(nameCountText(namesChanged))}</span>
              <span class="bulk-describe-count" role="status" aria-live="polite"
                    data-save-state="${escapeHtml(saveState())}">${escapeHtml(saveLine())}</span>
              <button type="button" class="btn btn-ghost btn-sm" data-describe-revert data-rename-revert
                      ${undoable ? '' : 'disabled'} data-i18n="Undo all">Undo all</button>
              <button type="button" class="btn btn-primary btn-sm" data-rename-apply
                      ${namesChanged && !nameBusy ? '' : 'disabled'}>${escapeHtml(nameApplyText(namesChanged))}</button>
              <button type="button" class="btn btn-primary btn-sm" data-describe-apply
                      ${changed && !busy ? '' : 'disabled'}>${escapeHtml(saveButton())}</button>
            </div>
            <table class="bulk-rename-table bulk-canon-table">
              <thead><tr>
                <th data-i18n="Kind">Kind</th>
                <th data-i18n="Name">Name</th>
                <th></th>
                <th data-i18n="Meaning">Meaning</th>
                <th data-i18n="Description">Description</th>
              </tr></thead>
              <tbody>${shown.slice(0, limit).map(rowHtml).join('')}</tbody>
            </table>
            ${shown.length > limit ? `<p class="bulk-describe-overflow bulk-rename-overflow">${escapeHtml(say('Showing {shown} of {count}.', { shown: limit, count: shown.length }))}</p>` : ''}
            ${shown.length ? '' : `<p class="bulk-describe-overflow">${escapeHtml(blanksOnly
              ? say('Nothing matches that — try turning off “Only what is blank”.') : say('Nothing matches that.'))}</p>`}
          </div>`;
        if (typingKey || nameFocus || selections.size) {
          for (const box of target.querySelectorAll?.('[data-describe-field], [data-rename-entity], [data-rename-meaning]') || []) {
            const key = box.dataset.describeField
              || (box.dataset.renameEntity ? `entity:${box.dataset.renameEntity}` : '')
              || (box.dataset.renameMeaning ? `meaning:${box.dataset.renameMeaning}` : '');
            if (key === typingKey || key === nameFocus) box.focus?.({ preventScroll: true });
            const selection = selections.get(key);
            if (selection && selection.value === box.value) {
              box.setSelectionRange?.(selection.start, selection.end, selection.direction);
            }
          }
        }
      }

      function nameCountText(changed) {
        if (!changed) return t('No changes yet');
        return changed === 1 ? t('1 name changed') : t('{count} names changed', { count: changed });
      }

      function nameApplyText(changed) {
        if (nameBusy) return t('Applying…');
        if (!changed) return t('Apply changes');
        return changed === 1 ? t('Apply 1 change') : t('Apply {count} changes', { count: changed });
      }

      /* Only the bar, so a repaint never takes the cursor out of the
         paragraph the author is in the middle of writing. */
      function syncBar() {
        const target = host();
        const count = target?.querySelector?.('.bulk-describe-count');
        const apply = target?.querySelector?.('[data-describe-apply]');
        const names = target?.querySelector?.('.bulk-rename-count');
        const nameApply = target?.querySelector?.('[data-rename-apply]');
        const revert = target?.querySelector?.('[data-describe-revert]');
        const changed = edits.size;
        const nameCount = nameChangedCount();
        if (count) {
          count.textContent = saveLine();
          count.dataset.saveState = saveState();
        }
        if (apply) {
          apply.disabled = !changed || busy;
          apply.textContent = saveButton();
        }
        if (names) names.textContent = nameCountText(nameCount);
        if (nameApply) {
          nameApply.disabled = !nameCount || nameBusy;
          nameApply.textContent = nameApplyText(nameCount);
        }
        if (revert) revert.disabled = !(changed || nameCount) || busy || nameBusy;
      }

      function markNameRow(id, record) {
        const row = host()?.querySelector?.(`[data-rename-row="${id}"]`);
        const described = [...(row?.querySelectorAll?.('[data-describe-field]') || [])]
          .some(box => edits.has(box.dataset.describeField));
        row?.classList?.toggle('is-changed', nameEdits.has(id) || meanings.has(id) || described);
        const was = row?.querySelector?.('.bulk-rename-was');
        if (was) was.textContent = nameEdits.has(id) ? t('was {name}', { name: Rename.nameOf(record) }) : '';
        const meaning = row?.querySelector?.('[data-rename-meaning]');
        if (meaning && !meanings.has(id)) {
          meaning.value = meaningBaseline(record);
          meaning.placeholder = meaningPlaceholder(record);
        }
      }

      /* Where the author's words are: being saved, saved, waiting a moment
         to be saved, or refused (and still in the boxes). */
      function saveState() {
        if (busy) return 'saving';
        if (failure) return 'failed';
        if (edits.size) return 'pending';
        return savedOnce ? 'saved' : 'idle';
      }

      function saveLine() {
        const count = edits.size;
        const state = saveState();
        if (state === 'saving') return say('Saving…');
        if (state === 'failed') return say('Not saved: {message}', { message: failure });
        if (state === 'pending') {
          return say(count === 1 ? '{count} change not saved yet' : '{count} changes not saved yet', { count });
        }
        return say(state === 'saved' ? 'All changes saved' : 'Changes save when you leave a box');
      }

      function saveButton() {
        const count = edits.size;
        if (busy) return say('Saving…');
        if (!count) return say('Saved');
        return say(count === 1 ? 'Save {count} change now' : 'Save {count} changes now', { count });
      }

      /* Words are saved when the author leaves the box, or after a while in
         it, so nothing is lost to a closed window or a forgotten button. */
      function scheduleSave() {
        clearTimer(autosaveTimer);
        autosaveTimer = edits.size ? setTimer(() => { autosaveTimer = null; apply({ quiet: true }); },
                                              AUTOSAVE_MS) : null;
      }

      /* The value the card was rendered from, found again without a repaint. */
      function currentValue(id) {
        const parsed = parseKey(id);
        if (!parsed) return '';
        const rows = rowsFor(lore(), parsed.bucket, settlements(), sky);
        const entry = Array.isArray(rows)
          ? rows.find(row => entityKey(row) === parsed.id) : null;
        const field = (entry?.fieldsList || FIELDS[parsed.bucket] || []).find(row => row.key === parsed.key);
        return entry ? boxValue(entry, field || { key: parsed.key }) : '';
      }

      function onInput(event) {
        const meaningInput = event.target?.closest?.('[data-rename-meaning]');
        if (meaningInput) {
          selectDraft();
          const id = meaningInput.dataset.renameMeaning;
          const record = recordById(id);
          if (!record) return;
          const value = String(meaningInput.value || '');
          if (value.trim() !== meaningBaseline(record).trim()) meanings.set(id, value);
          else meanings.delete(id);
          markNameRow(id, record);
          syncBar();
          return;
        }
        const nameInput = event.target?.closest?.('[data-rename-entity]');
        if (nameInput) {
          selectDraft();
          const id = nameInput.dataset.renameEntity;
          const record = recordById(id);
          if (!record) return;
          const value = String(nameInput.value || '');
          const suggested = suggestedMeanings.get(id);
          if (suggested && value !== suggested.name) {
            if (meanings.get(id) === suggested.meaning) meanings.delete(id);
            suggestedMeanings.delete(id);
          }
          if (Rename.isEdit(record, value)) nameEdits.set(id, value);
          else nameEdits.delete(id);
          markNameRow(id, record);
          syncBar();
          return;
        }
        const box = event.target?.closest?.('[data-describe-field]');
        if (box) {
          const id = box.dataset.describeField;
          // A list a box picks several from saves them as one line.
          const value = box.multiple
            ? [...(box.selectedOptions || [])].map(option => option.value).filter(Boolean).join(',')
            : String(box.value ?? '');
          flushOtherWorld();
          if (!edits.size) editsWorld = state.activeWorldId;
          if (isEdit(currentValue(id), value)) edits.set(id, value);
          else edits.delete(id);
          failure = '';
          const row = box.closest('[data-describe-row]');
          row?.classList?.toggle('is-changed', edits.has(id));
          syncBar();
          scheduleSave();
          return;
        }
        const search = event.target?.closest?.('[data-describe-search]');
        if (search) { query = String(search.value || ''); render(); focusSearch(); }
      }

      function focusSearch() {
        const search = host()?.querySelector?.('[data-describe-search]');
        if (!search) return;
        search.focus();
        const end = search.value.length;
        search.setSelectionRange?.(end, end);
      }

      function onChange(event) {
        const filter = event.target?.closest?.('[data-describe-filter]');
        if (filter) { filterKind = String(filter.value || 'all'); render(); return; }
        const only = event.target?.closest?.('[data-describe-blanks]');
        if (only) { blanksOnly = Boolean(only.checked); render(); }
      }

      /* One save, folded into what the server already holds. The route takes
         the whole overrides document, so sending only what this sheet knows
         about would erase every rename and note beside it -- read first,
         merge, then write; and merge again onto what another window saved,
         if it saved first. */
      /* What is saved is what the boxes held when the save began. Words
         typed while it is on its way stay pending and are saved next, rather
         than being cleared with the edits the save carried. `quiet` is the
         autosave: it says so in the bar, not in a notice. */
      function saveLabel(sent) {
        const count = sent.size;
        const names = [...new Set([...sent.keys()].map(key => entryName(parseKey(key))))];
        return count === 1 ? `the description of ${names[0]}`
          : `${count} descriptions${names.length === 1 ? ` of ${names[0]}` : ''}`;
      }

      /* Edits typed into a world the author has since left are saved into
         that world, and never shown in or merged with the one now open. */
      function flushOtherWorld() {
        if (!edits.size || !editsWorld || editsWorld === state.activeWorldId) return;
        const world = editsWorld;
        const sent = new Map(edits);
        clearTimer(autosaveTimer);
        autosaveTimer = null;
        edits.clear();
        editsWorld = null;
        const [loreEdits, skyChanges] = splitSky(sent);
        const saves = [saveSky(world, skyChanges)];
        if (loreEdits.size) {
          saves.push(Helpers.updateLoreOverrides({ fetch: request, label: saveLabel(loreEdits) }, world,
            held => merge(held, plan(loreEdits))));
        }
        Promise.all(saves).catch(error => {
          announce('failed', say('Descriptions in the world you left were not saved'), error.message, '');
        });
      }

      async function apply({ quiet = false } = {}) {
        flushOtherWorld();
        const worldId = state.activeWorldId;
        if (busy || !edits.size || !worldId) return false;
        clearTimer(autosaveTimer);
        autosaveTimer = null;
        const sent = new Map(edits);
        const count = sent.size;
        const [loreEdits, skyChanges] = splitSky(sent);
        const changes = plan(loreEdits);
        const label = saveLabel(loreEdits);
        busy = true;
        failure = '';
        syncBar();
        try {
          await saveSky(worldId, skyChanges);
          if (loreEdits.size) {
            await Helpers.updateLoreOverrides({ fetch: request, label }, worldId,
              held => merge(held, changes));
          }
          if (skyChanges) await loadSky({ force: true });
          for (const [key, value] of sent) {
            if (edits.get(key) === value) edits.delete(key);
          }
          if (!edits.size) editsWorld = null;
          savedOnce = true;
          if (state.activeWorldId === worldId) await context.refreshWorldData?.();
          if (!quiet) {
            announce('completed',
                     say(count === 1 ? '{count} description saved' : '{count} descriptions saved', { count }),
                     say('They survive regeneration.'));
          }
        } catch (error) {
          failure = error.message || 'the save was refused';
          announce('failed', say('Those descriptions were not saved'), error.message,
                   say('Nothing was changed; what you wrote is still in the boxes.'));
        } finally {
          busy = false;
          // The author may have gone on to another page; this one only
          // redraws itself where it is still the page shown.
          if (showing()) Helpers.keepFocus(doc, render);
          if (edits.size && !failure) scheduleSave();
        }
        return true;
      }

      function showing() {
        return Boolean(host()?.querySelector?.('[data-bulk-describe]'));
      }

      /* An entry's name for the Undo label, from the key it was typed under. */
      function entryName(parsed) {
        if (!parsed) return 'an entry';
        const rows = rowsFor(lore(), parsed.bucket, parsed.bucket === 'settlements' ? settlements() : [], sky);
        const entry = rows.find(row => entityKey(row) === parsed.id);
        return String(entry?.name || parsed.id);
      }

      function revert() {
        selectDraft();
        if (busy || nameBusy) return;
        if (!edits.size && !nameChangedCount()) return;
        clearTimer(autosaveTimer);
        autosaveTimer = null;
        edits.clear();
        editsWorld = null;
        failure = '';
        nameEdits.clear();
        meanings.clear();
        suggestedMeanings.clear();
        render();
      }

      async function applyNames() {
        const source = selectDraft();
        if (nameBusy || !nameChangedCount() || !state.activeWorldId) return false;
        const byId = new Map(registry().map(record => [record.id, record]));
        const selections = Array.from(new Set([...nameEdits.keys(), ...meanings.keys()]), entity_id => {
          const record = byId.get(entity_id);
          const row = { entity_id,
            selected: String(nameEdits.has(entity_id) ? nameEdits.get(entity_id) : Rename.nameOf(record)).trim() };
          if (meanings.has(entity_id)) row.meaning = String(meanings.get(entity_id)).trim();
          return row;
        }).filter(row => row.selected);
        nameBusy = true;
        syncBar();
        let done = 0;
        try {
          for (const slice of Rename.batches(selections)) {
            if (state.activeWorldId !== source.world) throw new Error(t('The active world changed. The remaining drafts are kept with their world.'));
            const response = await request(
              `/api/worlds/${encodeURIComponent(source.world)}/names/batch`, {
                method: 'PATCH', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ selections: slice, revision: source.revision }),
              });
            const result = await response.json();
            if (!response.ok) {
              if (response.status === 409 && state.activeWorldId === source.world) {
                await context.refreshWorldData?.({ redrawLabels: false });
                source.revision = state.activeWorldData?.names_revision;
              }
              throw new Error(result.error || t('names were not saved'));
            }
            source.revision = result.revision;
            done += (result.applied || slice).length;
            for (const row of slice) {
              source.edits.delete(row.entity_id);
              source.meanings.delete(row.entity_id);
              source.suggestions.delete(row.entity_id);
            }
          }
          if (state.activeWorldId === source.world) await context.refreshWorldData?.();
          announce('completed', done === 1 ? t('1 name applied') : t('{count} names applied', { count: done }),
                   t('They survive regeneration.'));
        } catch (error) {
          announce('failed', t('Those names were not all saved'), error.message,
                   t('{done} of {count} were applied; the rest are still in the boxes.', { done, count: selections.length }));
        } finally {
          nameBusy = false;
          if (showing()) render();
        }
        return true;
      }

      function onClick(event) {
        const suggest = event.target?.closest?.('[data-rename-suggest]');
        if (suggest && !nameBusy) {
          selectDraft();
          const id = suggest.dataset.renameSuggest;
          const world = state.activeWorldId;
          context.suggestNames?.(id, candidate => {
            if (state.activeWorldId !== world || nameBusy) return;
            selectDraft();
            nameEdits.set(id, candidate.name);
            meanings.set(id, candidate.meaning || '');
            suggestedMeanings.set(id, { name: candidate.name, meaning: candidate.meaning || '' });
            render();
            [...(host()?.querySelectorAll?.('[data-rename-entity]') || [])]
              .find(input => input.dataset.renameEntity === id)?.focus?.();
          });
          return;
        }
        if (event.target?.closest?.('[data-rename-apply]')) { applyNames(); return; }
        const toggle = event.target?.closest?.('[data-describe-history]');
        if (toggle) { toggleHistory(toggle.dataset.describeHistory); return; }
        const restore = event.target?.closest?.('[data-describe-restore]');
        if (restore) { restoreVersion(Number(restore.dataset.describeRestore)); return; }
        const insert = event.target?.closest?.('[data-describe-insert-name]');
        // Not held back by a save: the press itself left a box, and its
        // save starts before the click lands. The name is typed into the box
        // as the author would type it, which a save in flight keeps.
        if (insert) {
          const input = insert.closest('[data-describe-row]')?.querySelector('[data-describe-field]');
          context.insertName?.(input, 'this description');
          return;
        }
        if (event.target?.closest?.('[data-describe-apply]')) { apply(); return; }
        if (event.target?.closest?.('[data-describe-revert], [data-rename-revert]')) { revert(); return; }
        if (event.target?.closest?.('[data-describe-all]')) {
          only = ''; filterKind = 'all'; render(); return;
        }
        if (event.target?.closest?.('[data-describe-back]') && back) {
          const target = back;
          back = null; only = '';
          context.openView?.(target.view);
        }
      }

      /* Open the sheet on one entry: the Edit button beside a realm in the
         Compendium, or on its dossier, lands here with that realm's boxes and
         nothing else, the first box (or the one asked for) ready to type in. */
      function focus({ bucket = 'all', id = '', field = '', from = null } = {}) {
        filterKind = KINDS.includes(bucket) ? bucket : 'all';
        only = String(id || '');
        query = '';
        blanksOnly = false;
        back = from && from.view ? { view: String(from.view), label: String(from.label || 'the page') } : null;
        focusField = String(field || '');
        render();
        const target = host();
        const box = (focusField
          && target?.querySelector?.(`[data-describe-field="${fieldKey(bucket, only, focusField)
            .replace(/["\\]/g, '\\$&')}"]`))
          || target?.querySelector?.('[data-describe-field]');
        box?.focus?.({ preventScroll: true });
        // The way back and the entry's name sit above its boxes; show them.
        target?.querySelector?.('.bulk-describe')?.scrollIntoView?.({ block: 'start' });
        return Boolean(shownCount());
      }

      function shownCount() {
        return joinRows(lore(), registry(), { kind: filterKind, query, blanksOnly,
          settlements: settlements(), sky, only }).length;
      }

      /* Leaving the sheet by its own navigation forgets the one-entry view,
         so opening "Describe everything" from the list shows everything. */
      function reset() {
        only = ''; back = null; focusField = '';
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        const target = host();
        listen(target, 'input', onInput);
        listen(target, 'change', onChange);
        listen(target, 'click', onClick);
        // Leaving a box saves what it holds without waiting for the pause.
        listen(target, 'focusout', event => {
          if (event.target?.closest?.('[data-describe-field]') && edits.size) apply({ quiet: true });
        });
        // A page put away saves as a pause does; a page going away cannot
        // wait for that read-merge-write, so it sends its words in one.
        listen(doc, 'visibilitychange', () => {
          if (doc.visibilityState === 'hidden' && edits.size) apply({ quiet: true });
        });
        listen(doc.defaultView, 'pagehide', () => { flush(); });
        return controller;
      }

      /* Save what is waiting now: the window is closing or the page is going
         away. One request carries only the edits and the server merges them
         into the overrides it holds (PATCH lore_overrides/merge), so there
         is no read first, and `keepalive` lets it outlive the page. The
         desktop close waits for the answer (desktop/launcher.py). True when
         nothing is left unsaved. */
      globalThis.CartoVoxClose?.watch('descriptions', () => edits.size && 'Descriptions in Compendium',
        async () => { if (await globalThis.CartoVoxClose.idle(() => busy)) await flush(); });
      globalThis.CartoVoxClose?.watch('names', () =>
        [...drafts.values()].some(draft => draft.edits.size || draft.meanings.size) && 'Names in Compendium',
        async manual => {
          if (nameBusy) await globalThis.CartoVoxClose.idle(() => nameBusy);
          else if (manual) await applyNames();
        });

      async function flush() {
        if (!edits.size) return true;
        const worldId = editsWorld || state.activeWorldId;
        if (!worldId) return true;
        clearTimer(autosaveTimer);
        autosaveTimer = null;
        const sent = new Map(edits);
        const [loreEdits, skyChanges] = splitSky(sent);
        const body = JSON.stringify({ patch: plan(loreEdits) });
        try {
          await saveSky(worldId, skyChanges, { keepalive: true });
          const response = loreEdits.size ? await request(
            `/api/worlds/${encodeURIComponent(worldId)}/lore_overrides/merge`, {
              method: 'PATCH',
              // A browser refuses a keepalive body over 64 KB; a larger one
              // still goes, and the desktop close waits for it.
              keepalive: body.length < KEEPALIVE_LIMIT,
              headers: { 'Content-Type': 'application/json' },
              body,
            }) : { ok: true };
          if (!response.ok) return false;
        } catch (error) {
          return false;
        }
        for (const [key, value] of sent) {
          if (edits.get(key) === value) edits.delete(key);
        }
        if (!edits.size) editsWorld = null;
        return !edits.size;
      }

      function dispose() {
        for (const entry of listeners.splice(0)) {
          entry.target.removeEventListener?.(entry.type, entry.handler);
        }
        clearTimer(autosaveTimer);
        autosaveTimer = null;
        edits.clear();
        initialized = false;
      }

      const controller = Object.freeze({
        init, dispose, render, apply, flush, revert, focus, reset,
        pendingCount: () => edits.size,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, entities, rowsFor, tally, blanks, plan, skyPlan, skyRows, merge, isEdit, valueAt,
             statusAt, entityKey, fieldKey, parseKey, kindLabel, joinRows, loreKeyFor,
             settlementRows, settlementOrder, describedCount,
             CARD_LIMIT, AUTOSAVE_MS, FIELDS, KINDS, GENERATED_KINDS, KIND_LABELS,
             SETTLEMENT_RANK, STATUS_LABELS };
  }));

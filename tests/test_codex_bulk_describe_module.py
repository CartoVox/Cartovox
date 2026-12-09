"""The prose of a world on one sheet, and the payload it sends.

The same author who asked for an easier way to "rename/redescribe" got the
rename half first. This is the other half, and it is the larger one: the
generator leaves a culture's diet, burials, taboos and a realm's motto blank
on purpose, and before this sheet the only prose an author could reach
through the UI was a realm's motto and its ruler's name.

These tests hold the two things that can quietly go wrong: offering a box
over a field the map measured (which would invite an author to contradict
their own world and call it canon), and sending a whole-document save that
erases the renames sitting beside it.
"""
from __future__ import annotations

from app_composition_probe import run_app_sections


import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")

# Shaped like a real world_lore.json, down to the nested ruler, the nulls the
# generator leaves behind, and the field_status beside every field.
LORE = {
    "realms": [{
        "id": "realm_1", "name": "Miyakoku", "capital": "Morimiya",
        "government_type": "Estuary Throne",
        "government_desc": "A court at the river mouth taxes both.",
        "motto": None,
        "territory_share_pct": 12.5,
        "strategic_strength": "Holds Morimiya and the delta people around it.",
        "strategic_vulnerability": "Its open frontier has no natural line.",
        "ruler": {"name": "Tide Sovereign Kawadera", "title": "Tide Sovereign",
                  "personality": None, "secret_motive": None,
                  "field_status": {"name": "generated",
                                   "title": "generated_suggestion",
                                   "personality": "unset",
                                   "secret_motive": "unset"}},
        "allies": [], "rivals": [],
        "field_status": {"name": "generated", "motto": "unset",
                         "government_desc": "generated_suggestion",
                         "territory_share_pct": "measured",
                         "strategic_strength": "generated_suggestion",
                         "strategic_vulnerability": "generated_suggestion"},
    }],
    "cultures": [{
        "id": "culture_1", "name": "The Morimi", "demonym": "Morimi",
        "environment": "monsoon delta", "archetype": "delta people",
        "philosophy": "Centred on Morimiya.", "architecture": None,
        "attire": None, "diet": None, "taboos": None, "military": None,
        "burial": None, "primary_hearth": "Morimiya",
        "field_status": {"name": "generated", "environment": "measured",
                         "philosophy": "generated_suggestion",
                         "architecture": "unset", "attire": "unset",
                         "diet": "unset", "taboos": "unset",
                         "military": "unset", "burial": "unset",
                         "demonym": "generated", "archetype": "generated_suggestion"},
    }],
    "religions": [{
        "id": "religion_1", "name": "Faith question for Miyakoku",
        "domain": None, "holy_symbol": None, "clergy_title": None,
        "primary_doctrine": None, "commandment": None,
        "sacred_site": "The Bay of Caeluil",
        "author_question": "Does Miyakoku recognise any public faith?",
        "field_status": {"name": "generated_suggestion", "domain": "unset",
                         "primary_doctrine": "unset",
                         "sacred_site": "generated"},
    }],
    "places_of_power": [{
        "id": "poi_1", "name": "Parthelas' Chase", "kind": "feywood",
        "lat": 23.9, "lon": 122.6, "location": "23.9°N, 122.6°E",
        "extent_km2": 4100,
        "origin_legend": "deep old forest, remote from any hearth",
        "supernatural_phenomenon": "deep old forest", "rumored_relic": None,
        "field_status": {"kind": "measured", "lat": "measured",
                         "location": "measured", "extent_km2": "measured",
                         "origin_legend": "generated_suggestion",
                         "rumored_relic": "unset"},
    }],
}


# What the name registry holds for settlements: an id whose letter says what
# tier it is, and whatever the place is currently called.
RECORDS = [
    {"type": "cities", "feature_id": "t10", "canonical": "Tenth"},
    {"type": "cities", "feature_id": "t9", "canonical": "Nushitor"},
    {"type": "cities", "feature_id": "C1", "canonical": "Morimiya"},
    {"type": "cities", "feature_id": "s3", "canonical": "Ormebrenn"},
    {"type": "realms", "feature_id": "C1", "canonical": "Miyakoku"},
    {"type": "rivers", "feature_id": "R1", "canonical": "Umibashi"},
]


def _run(script):
    source = textwrap.dedent(f"""
        const sheet = require({json.dumps((WEB / 'codex-bulk-describe.js').as_posix())});
        const lore = {json.dumps(LORE)};
        const records = {json.dumps(RECORDS)};
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True,
                             text=True, timeout=60)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


def test_what_the_map_measured_is_never_offered_as_a_description():
    """A place of power's `kind` is read off the terrain and a realm's
    territory share is counted. A box over either invites an author to
    contradict their own map and call the contradiction canon."""
    offered = _run("""
      return sheet.entities(lore).flatMap(entry =>
        entry.fields.map(field => `${entry.bucket}.${field.key}`));
    """)
    for measured in ("places_of_power.kind", "places_of_power.lat",
                     "places_of_power.location", "places_of_power.extent_km2",
                     "realms.territory_share_pct", "cultures.environment"):
        assert measured not in offered, f"{measured} is measured, not authored"
    # Faiths and places of power can be named in their entry editor. A power
    # rename still writes to the name registry used by the map.
    assert not any(name.endswith(".name") and name not in {
        "realms.ruler.name", "religions.name", "places_of_power.name"}
                   for name in offered)
    assert offered.index("religions.name") == min(
        i for i, name in enumerate(offered) if name.startswith("religions."))
    # And every status the sheet does show is one it has a word for.
    statuses = _run("""
      return [...new Set(sheet.entities(lore)
        .flatMap(e => e.fields.map(f => f.status)))];
    """)
    known = _run("return Object.keys(sheet.STATUS_LABELS);")
    assert set(statuses) <= set(known)


def test_editing_a_power_name_uses_the_power_rename_bucket():
    assert _run("""return sheet.plan([['places_of_power|poi_1|name', 'Bell of Glass']]);""") == {
        "renames": {"powers": {"poi_1": "Bell of Glass"}},
    }


def test_the_blanks_the_generator_left_are_findable_and_counted():
    """The world leaves prose unset rather than inventing it. That is the
    author's invitation, so the sheet has to be able to show only those."""
    result = _run("""
      const only = sheet.entities(lore, {blanksOnly: true});
      return {
        blanks: sheet.blanks(lore),
        // A card with nothing blank drops out of the blanks-only view
        // entirely rather than showing as an empty card.
        cards: only.map(entry => entry.id),
        culture: only.find(e => e.id === 'culture_1').fields.map(f => f.key),
        // Nested blanks count too: a ruler's character and secret are the
        // two most obviously authorial fields in the whole schema.
        realm: only.find(e => e.id === 'realm_1').fields.map(f => f.key),
      };
    """)
    assert result["blanks"] == 16
    assert set(result["culture"]) == {"architecture", "attire", "diet",
                                      "military", "burial", "taboos"}
    assert result["realm"] == ["motto", "ruler.personality", "ruler.secret_motive"]
    assert set(result["cards"]) == {"realm_1", "culture_1", "religion_1", "poi_1"}


def test_a_nested_field_is_read_and_planned_the_way_the_engine_reads_it():
    """`ruler` is a dict, and the canon engine merges into it field by field.
    A flat {"ruler.name": ...} would be written as a literal key and silently
    describe nobody."""
    result = _run("""
      return {
        value: sheet.valueAt(lore.realms[0], 'ruler.title'),
        status: sheet.statusAt(lore.realms[0], 'ruler.personality'),
        missing: sheet.valueAt(lore.realms[0], 'ruler.nothing.here'),
        patch: sheet.plan(new Map([
          [sheet.fieldKey('realms', 'realm_1', 'ruler.name'), 'Kawadera II'],
          [sheet.fieldKey('realms', 'realm_1', 'motto'), 'The tide returns'],
        ])),
      };
    """)
    assert result["value"] == "Tide Sovereign"
    assert result["status"] == "unset"
    assert result["missing"] == ""
    assert result["patch"] == {"realms": {"realm_1": {
        "ruler": {"name": "Kawadera II"}, "motto": "The tide returns"}}}


def test_clearing_a_generated_line_is_an_edit_but_an_untouched_blank_is_not():
    """A name cannot be empty; a description can. An author who disagrees
    with a generated motto should be able to delete it rather than being
    made to replace it with something they do not mean."""
    result = _run("""
      return {
        cleared: sheet.isEdit('A court at the river mouth.', ''),
        untouched: sheet.isEdit('', ''),
        // A null field reads as empty, so opening the sheet and closing it
        // again proposes nothing.
        fromNull: sheet.isEdit(sheet.valueAt(lore.realms[0], 'motto'), ''),
        written: sheet.isEdit('', 'The tide returns'),
        // Whitespace is a change the author can see, so it is one we keep.
        padded: sheet.isEdit('Morimi', 'Morimi '),
      };
    """)
    assert result["cleared"] is True and result["written"] is True
    assert result["untouched"] is False and result["fromNull"] is False
    assert result["padded"] is True


def test_a_save_folds_into_the_document_rather_than_replacing_it():
    """The route takes the whole overrides document. Sending only what this
    sheet knows would erase every rename, note and timeline entry beside it
    -- and the other entity's prose the filter happened to be hiding."""
    result = _run("""
      const held = {
        renames: {realms: {realm_1: 'Miyakoku Reborn'}},
        notes: {'the-delta': 'ask about the tide'},
        realms: {realm_2: {motto: 'Untouched by this sheet'},
                 realm_1: {strategic_strength: 'kept', ruler: {title: 'kept'}}},
        timeline: {append: [{year: 12}]},
      };
      return sheet.merge(held, sheet.plan(new Map([
        [sheet.fieldKey('realms', 'realm_1', 'motto'), 'The tide returns'],
        [sheet.fieldKey('realms', 'realm_1', 'ruler.name'), 'Kawadera II'],
        [sheet.fieldKey('cultures', 'culture_1', 'diet'), 'River fish, rice.'],
      ])));
    """)
    assert result["renames"] == {"realms": {"realm_1": "Miyakoku Reborn"}}
    assert result["notes"] == {"the-delta": "ask about the tide"}
    assert result["timeline"] == {"append": [{"year": 12}]}
    assert result["realms"]["realm_2"] == {"motto": "Untouched by this sheet"}
    # The realm this sheet did touch keeps the fields it did not touch, and
    # the nested ruler is merged rather than overwritten wholesale.
    assert result["realms"]["realm_1"] == {
        "strategic_strength": "kept", "motto": "The tide returns",
        "ruler": {"title": "kept", "name": "Kawadera II"}}
    assert result["cultures"] == {"culture_1": {"diet": "River fish, rice."}}


def test_the_filter_and_the_search_narrow_the_same_sheet():
    result = _run("""
      return {
        kinds: [...sheet.tally(lore)],
        faiths: sheet.entities(lore, {kind: 'religions'}).length,
        named: sheet.entities(lore, {query: 'morimi'}).map(e => e.id),
        // A faith generated as a question about a realm carries that realm's
        // name, so searching the realm finds the question waiting on it.
        realm: sheet.entities(lore, {query: 'miyakoku'}).map(e => e.id),
        // The search reads the kind too, so "faith" reaches a religion whose
        // generated name is a question rather than a name.
        byKind: sheet.entities(lore, {query: 'faith'}).map(e => e.id),
        miss: sheet.entities(lore, {query: 'nothing here'}).length,
        // The question the generator asked is carried onto the card: it is
        // the best prompt an author could be handed.
        question: sheet.entities(lore, {kind: 'religions'})[0].question,
      };
    """)
    assert result["kinds"] == [["realms", 1], ["cultures", 1],
                               ["religions", 1], ["places_of_power", 1]]
    assert result["faiths"] == 1
    # The realm is Miyakoku; only its culture is Morimi. The search reads the
    # entry's own name, not the names of things it points at.
    assert result["named"] == ["culture_1"]
    assert result["realm"] == ["realm_1", "religion_1"]
    assert result["byKind"] == ["religion_1"]
    assert result["miss"] == 0
    assert result["question"] == "Does Miyakoku recognise any public faith?"


def test_an_entry_is_keyed_by_the_id_that_survives_its_own_rename():
    """An author renaming a realm and describing it in the same sitting must
    not have the description land on the old name and disappear."""
    result = _run("""
      return {
        byId: sheet.entityKey({id: 'realm_1', name: 'Miyakoku'}),
        byName: sheet.entityKey({name: 'Miyakoku'}),
        none: sheet.entityKey({}),
        round: sheet.parseKey(sheet.fieldKey('realms', 'realm_1', 'ruler.name')),
        junk: sheet.parseKey('realms|realm_1'),
      };
    """)
    assert result["byId"] == "realm_1"
    assert result["byName"] == "Miyakoku"
    assert result["none"] == ""
    assert result["round"] == {"bucket": "realms", "id": "realm_1",
                               "key": "ruler.name"}
    assert result["junk"] is None


def test_what_the_sheet_plans_is_what_the_canon_engine_applies():
    """The one seam worth crossing in a single test. The sheet writes a
    payload shape; the engine reads one. Everything else here checks the
    browser's half in the browser, which cannot notice the day the two stop
    agreeing -- a description that saves, reloads as it was, and says nothing
    about why is the worst outcome this feature has."""
    from world.lore_override import apply_lore_overrides

    patch = _run("""
      return sheet.plan(new Map([
        [sheet.fieldKey('realms', 'realm_1', 'motto'), 'The tide returns'],
        [sheet.fieldKey('realms', 'realm_1', 'ruler.personality'), 'Patient.'],
        [sheet.fieldKey('cultures', 'culture_1', 'diet'), 'River fish, rice.'],
        [sheet.fieldKey('religions', 'religion_1', 'primary_doctrine'), 'The tide is owed.'],
        [sheet.fieldKey('places_of_power', 'poi_1', 'rumored_relic'), 'A drowned crown.'],
        // Clearing a generated line has to reach the lore as a clearing, not
        // be quietly dropped somewhere between here and disk.
        [sheet.fieldKey('realms', 'realm_1', 'strategic_strength'), ''],
      ]));
    """)

    applied = apply_lore_overrides(json.loads(json.dumps(LORE)), patch)

    realm = applied["realms"][0]
    assert realm["motto"] == "The tide returns"
    assert realm["ruler"]["personality"] == "Patient."
    assert realm["strategic_strength"] == ""
    # The ruler's generated name is not collateral damage of writing beside it.
    assert realm["ruler"]["name"] == "Tide Sovereign Kawadera"
    assert applied["cultures"][0]["diet"] == "River fish, rice."
    assert applied["religions"][0]["primary_doctrine"] == "The tide is owed."
    assert applied["places_of_power"][0]["rumored_relic"] == "A drowned crown."
    # And the world now says these lines are the author's, which is what
    # stops a later pass treating them as suggestions to be rewritten.
    assert realm["field_status"]["motto"] == "author"
    assert realm["ruler"]["field_status"]["personality"] == "author"
    assert applied["cultures"][0]["field_status"]["diet"] == "author"
    # Measured findings the sheet refuses to offer are untouched by a save.
    assert applied["places_of_power"][0]["kind"] == "feywood"
    assert realm["territory_share_pct"] == 12.5


# --------------------------------------------------------------------------
# Cities and towns, which have no lore entry to list
# --------------------------------------------------------------------------

def test_settlements_are_composed_from_the_registry_not_read_from_the_lore():
    """There is nothing in the lore to list until the author writes it, so
    the sheet builds the list: the registry says which places exist, the
    gazetteer says what each one is in a line, and the lore carries back
    whatever has already been written."""
    result = _run("""
      const written = {settlements: [
        {id: 't9', name: 'Nushitor', summary: 'A mill town.',
         field_status: {summary: 'author'}}]};
      const rows = sheet.settlementRows(records, written,
        {C1: 'Capital · Miyakoku · monsoon delta'});
      return {
        // Only settlements, never the realm that shares the id C1.
        ids: rows.map(row => row.id),
        names: rows.map(row => row.name),
        described: rows.filter(row => row.described).map(row => row.id),
        subtitle: rows.find(row => row.id === 'C1').subtitle,
        // The card shows what was written, and says it is the author's.
        card: sheet.entities(written, {kind: 'settlements', settlements: rows})[0],
      };
    """)
    # Described first -- the sheet opens on the work, not on four hundred
    # blank towns -- then capitals, secondary centres and towns, nine before ten.
    assert result["ids"] == ["t9", "C1", "s3", "t10"]
    assert result["names"] == ["Nushitor", "Morimiya", "Ormebrenn", "Tenth"]
    assert result["described"] == ["t9"]
    assert result["subtitle"] == "Capital · Miyakoku · monsoon delta"
    assert result["card"]["fields"][0]["value"] == "A mill town."
    assert result["card"]["fields"][0]["status"] == "author"


def test_four_hundred_blank_towns_do_not_become_the_open_questions():
    """A settlement's every field is blank by design, not by omission. Adding
    them to the count would turn a hundred real open questions into thousands
    and say nothing at all."""
    result = _run("""
      const rows = sheet.settlementRows(records, lore, {});
      return {
        blanks: sheet.blanks(lore),
        // Still counted as entries, so the filter can say how many there are.
        tally: [...sheet.tally(lore, rows)],
        // And they come last, so they cannot push the written kinds off the
        // first screen of "Everything".
        order: sheet.KINDS.indexOf('settlements') === sheet.KINDS.length - 1,
      };
    """)
    assert result["blanks"] == 16, "settlements must not be in this number"
    assert result["tally"][-1] == ["settlements", 4]
    assert result["order"] is True


def test_a_settlement_is_filed_under_the_id_the_map_and_the_vault_use():
    """`C1`, not `cities:C1`: the id the city plan, the codex page and the
    override bucket all agree on."""
    result = _run("""
      const rows = sheet.settlementRows(records, lore, {});
      return {
        patch: sheet.plan(new Map([
          [sheet.fieldKey('settlements', 't42', 'trouble'), 'The weir is failing.'],
        ])),
        // A settlement search reaches the measured line too, so an author who
        // knows only that it is a capital in Miyakoku can find it.
        found: sheet.entities(lore, {
          query: 'miyakoku · monsoon',
          settlements: sheet.settlementRows(records, lore,
            {C1: 'Capital · Miyakoku · monsoon delta'}),
        }).map(entry => entry.id),
      };
    """)
    assert result["patch"] == {"settlements": {"t42": {
        "trouble": "The weir is failing."}}}
    assert result["found"] == ["C1"]


def test_the_sheet_offers_exactly_the_fields_the_engine_will_keep():
    """The browser proposes and the engine disposes: a field the engine does
    not know is dropped on save, and the author watches their words vanish
    with nothing said. Held across the language boundary on purpose."""
    from world.lore_override import SETTLEMENT_FIELDS, SETTLEMENT_PROSE_LABELS

    offered = _run("return sheet.FIELDS.settlements.map(field => field.key);")
    assert offered == list(SETTLEMENT_FIELDS)
    # And says them the same way the dossier and the vault page do.
    labels = _run("return sheet.FIELDS.settlements.map(field => field.label);")
    assert labels == [label for _, label in SETTLEMENT_PROSE_LABELS]


def test_the_panel_is_wired_where_the_markdown_pipeline_cannot_reach():
    browser = (WEB / 'codex-browser.js').read_text(encoding='utf-8')
    allowed = browser[browser.index('MARKDOWN_ALLOWED_TAGS'):].split(']', 1)[0]
    assert "'TEXTAREA'" not in allowed and "'INPUT'" not in allowed
    markup = (WEB / 'index.html').read_text(encoding='utf-8')
    assert 'data-view="descriptions"' not in markup
    assert 'data-view="renames"' in markup and 'codex-bulk-describe.js' in markup
    assert "if (view === 'descriptions') view = 'renames'" in browser
    calls = run_app_sections({'editing': 'compendium-editing', 'content': 'compendium-content'}, """
      window.AtlasWorldCharts=webModule('world-charts.js');
      let config;const calls=[];services.codexContentDomain={};
      window.AtlasCodexBulkDescribe={create:options=>({
        init:()=>calls.push('mount'),render:()=>calls.push('render'),reset:()=>calls.push('reset')})};
      services.codexBulkDescribeDomain=editing.composeCodexBulkDescribeDomain();
      window.AtlasCodexBrowser={create:options=>{config=options;return {};}};
      content.composeCodexBrowserDomain();config.renderBulkDescribe();
      config.navigated('descriptions');config.navigated('realms');return calls;
    """)
    assert calls == ['mount', 'render', 'reset']


def _run_async(script):
    """Drive the sheet's controller with a stub page, timers and server."""
    source = textwrap.dedent(f"""
        const sheet = require({json.dumps((WEB / 'codex-bulk-describe.js').as_posix())});
        const lore = {json.dumps(LORE)};
        const timers = [];
        const sent = [];
        let release = null;
        const fetch = async (url, options = {{}}) => {{
          if (options.method === 'PATCH') {{
            const body = JSON.parse(options.body);
            sent.push({{ url, overrides: body.overrides, patch: body.patch, keepalive: Boolean(options.keepalive) }});
            if (release === null) await new Promise(done => {{ release = done; }});
            return {{ ok: true, status: 200, json: async () => ({{ overrides: body.overrides, revision: 'r2' }}) }};
          }}
          if (url.includes('lore_overrides')) {{
            return {{ ok: true, status: 200, json: async () => ({{ overrides: {{}}, revision: 'r1' }}) }};
          }}
          return {{ ok: true, status: 200, json: async () => ({{ entries: [] }}) }};
        }};
        const handlers = {{}};
        const host = {{ innerHTML: '', addEventListener: (type, fn) => {{ handlers[type] = fn; }},
                       querySelector: () => null, querySelectorAll: () => [], contains: () => false }};
        const state = {{ activeWorldId: 'w1', activeWorldData: {{ lore }} }};
        const page = {{ addEventListener: (type, fn) => {{ handlers["page:" + type] = fn; }} }};
        const controller = sheet.create({{ document: {{ activeElement: null, defaultView: page }}, state, fetch,
          host: () => host, setTimeout: fn => {{ timers.push(fn); return timers.length; }},
          clearTimeout: () => {{}}, refreshWorldData: async () => {{}} }});
        controller.init();
        const type = (key, value) => handlers.input({{ target: {{ closest: selector =>
          selector === '[data-describe-field]' ? {{ dataset: {{ describeField: key }}, value,
            closest: () => null }} : null }} }});
        const settle = () => new Promise(done => setImmediate(done));
        (async () => {{ {script} }})().then(out => process.stdout.write(JSON.stringify(out)),
          error => {{ console.error(error); process.exit(1); }});
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True,
                             text=True, timeout=60)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


def test_words_typed_while_a_save_is_on_its_way_are_kept_and_saved_next():
    out = _run_async("""
        type('realms|realm_1|motto', 'Salt');
        const scheduled = timers.length;
        timers.at(-1)();
        await settle();
        // The save is waiting on the server; the author goes on typing.
        type('realms|realm_1|motto', 'Salt and iron');
        release();
        for (let i = 0; i < 5; i += 1) await settle();
        return { scheduled, first: sent[0].overrides.realms.realm_1.motto,
                 pending: controller.pendingCount(), again: timers.length > scheduled };
    """)
    assert out["scheduled"] == 1
    assert out["first"] == "Salt"
    assert out["pending"] == 1
    assert out["again"] is True


def test_edits_left_in_another_world_are_saved_into_that_world():
    out = _run_async("""
        release = () => {};
        type('realms|realm_1|motto', 'Salt');
        state.activeWorldId = 'w2';
        controller.render();
        for (let i = 0; i < 5; i += 1) await settle();
        return { urls: sent.map(row => row.url), pending: controller.pendingCount() };
    """)
    assert out["urls"] == ["/api/worlds/w1/lore_overrides"]
    assert out["pending"] == 0


def test_words_still_waiting_when_the_page_goes_away_are_sent_in_one_request():
    """Before the 20-second pause, closing the tab or the window lost them.
    A page going away cannot read, merge and write; it sends its edits for
    the server to merge, kept alive past the page, and the desktop close
    awaits the same flush."""
    out = _run_async("""
        release = () => {};
        type('realms|realm_1|motto', 'Salt');
        handlers['page:pagehide']();
        for (let i = 0; i < 3; i += 1) await settle();
        const left = controller.pendingCount();
        type('religions|religion_1|name', 'The Ebb');
        const closed = await controller.flush();
        const empty = await controller.flush();
        return { sent, left, closed, empty, pending: controller.pendingCount() };
    """)
    assert [row["url"] for row in out["sent"]] == ["/api/worlds/w1/lore_overrides/merge"] * 2
    assert all(row["keepalive"] for row in out["sent"])
    assert out["sent"][0]["patch"] == {"realms": {"realm_1": {"motto": "Salt"}}}
    assert out["sent"][1]["patch"] == {"renames": {"religions": {"religion_1": "The Ebb"}}}
    assert out["left"] == 0 and out["pending"] == 0
    assert out["closed"] is True and out["empty"] is True


def test_a_faith_starts_with_a_name_box_saved_as_a_rename():
    """The world asks "Faith question for Miyakoku" rather than naming a
    faith; that question is not a name, so the box starts empty, a typed
    name is a rename the engine applies everywhere, and an emptied box
    leaves the name alone rather than clearing it."""
    from world.lore_override import apply_lore_overrides

    result = _run("""
      const faith = sheet.entities(lore, {kind: 'religions'})[0];
      const key = sheet.fieldKey('religions', 'religion_1', 'name');
      return {
        first: faith.fields[0].key, value: faith.fields[0].value,
        patch: sheet.plan(new Map([[key, '  The Ebb  ']])),
        emptied: sheet.plan(new Map([[key, '']])),
        merged: sheet.merge({renames: {world: 'Kept', religions: {religion_2: 'Other'}}},
                            sheet.plan(new Map([[key, 'The Ebb']]))),
      };
    """)
    assert result["first"] == "name" and result["value"] == ""
    assert result["patch"] == {"renames": {"religions": {"religion_1": "The Ebb"}}}
    assert result["emptied"] == {}
    assert result["merged"]["renames"] == {
        "world": "Kept", "religions": {"religion_2": "Other", "religion_1": "The Ebb"}}

    applied = apply_lore_overrides(json.loads(json.dumps(LORE)), result["patch"])
    faith = applied["religions"][0]
    assert faith["name"] == "The Ebb"
    assert faith["field_status"]["name"] == "author"
    named = _run(f"""
      const named = {json.dumps(applied)};
      return sheet.entities(named, {{kind: 'religions'}})[0].fields[0].value;
    """)
    assert named == "The Ebb"



def test_description_redraw_preserves_unfocused_name_selection():
    assert _run("""
      const selection = [];
      let fields = [];
      const document = {activeElement: null};
      const value = 'The keeper UNKNOWN returns.';
      const makeField = (start, end, text = value) => ({
        dataset: {describeField: 'realms|realm_1|history'},
        value: text, selectionStart: start, selectionEnd: end, selectionDirection: 'backward',
        setSelectionRange: (...range) => selection.push(range),
      });
      const host = {
        set innerHTML(_) { fields = [makeField(0, 0)]; },
        querySelectorAll: () => fields,
      };
      const state = {activeWorldId: 'w1', activeWorldData: {lore}};
      const controller = sheet.create({document, state, host: () => host});
      controller.render();
      fields = [makeField(11, 18)];
      controller.render();
      fields = [makeField(11, 18, 'A newer paragraph')];
      controller.render();
      fields = [makeField(11, 18)];
      state.activeWorldId = 'w2';
      controller.render();
      return selection;
    """) == [[11, 18, "backward"]]


def test_a_name_and_its_description_share_a_row():
    """Realms join hearth key to lore id, powers join P1 to poi_1, a river
    stays a name with no prose, and a faith stays prose with no registry row."""
    joined = _run("""
      const named = records.concat([
        {id: 'powers:P1', type: 'powers', feature_id: 'P1', canonical: 'The Chase'}]);
      const settlements = sheet.settlementRows(named, lore, new Map());
      const rows = sheet.joinRows(lore, named, {settlements});
      const rivers = sheet.joinRows(lore, named, {settlements, kind: 'rivers'});
      const realms = sheet.joinRows(lore, named, {settlements, kind: 'realms'});
      const faiths = sheet.joinRows(lore, named, {settlements, kind: 'religions'});
      return {
        realm: rows.find(row => row.entry?.id === 'realm_1').record.feature_id,
        power: rows.find(row => row.entry?.id === 'poi_1').record.feature_id,
        faith: rows.find(row => row.entry?.bucket === 'religions').record,
        river: rivers.map(row => row.record.feature_id),
        riverProse: rivers[0].entry,
        realmCount: realms.length,
        faithName: faiths[0].entry.fields.some(field => field.key === 'name'),
      };
    """)
    assert joined["realm"] == "C1"
    assert joined["power"] == "P1"
    # A saved world may number its first realm realm_0. C1 is still that
    # first realm, and C2 the next, the way a rename resolves a hearth.
    numbered = _run("""
      const lore0 = { realms: [
        { id: 'realm_0', name: 'Westreach' },
        { id: 'realm_1', name: 'Eastmark' }] };
      const named = [
        { id: 'realms:C1', type: 'realms', feature_id: 'C1', canonical: 'Westreach' },
        { id: 'realms:C2', type: 'realms', feature_id: 'C2', canonical: 'Eastmark' }];
      const rows = sheet.joinRows(lore0, named, {});
      return rows.filter(row => row.entry).map(row => [row.entry.id, row.record.feature_id]);
    """)
    assert numbered == [["realm_0", "C1"], ["realm_1", "C2"]]
    assert joined["faith"] is None
    assert joined["river"] == ["R1"] and joined["riverProse"] is None
    assert joined["realmCount"] == 1 and joined["faithName"] is True


def test_a_refused_name_batch_keeps_the_draft_and_reads_the_newer_revision():
    """The merged sheet sends the same names batch Rename everything did.
    A 409 refreshes without redrawing labels and leaves the unsent draft."""
    source = textwrap.dedent(f"""
      const sheet = require({json.dumps((WEB / 'codex-bulk-describe.js').as_posix())});
      (async () => {{
        const records = [{{ id: 'cities:C1', type: 'cities', feature_id: 'C1', canonical: 'Westhaven' }}];
        const state = {{ activeWorldId: 'w', nameBulkDrafts: new Map(),
          activeWorldData: {{ names_revision: 'r1', name_registry: {{ records }}, lore: {{}} }} }};
        const handlers = {{}};
        const sent = [];
        const refreshes = [];
        const notes = [];
        let conflict = true;
        const host = {{ innerHTML: '', addEventListener: (type, fn) => {{ handlers[type] = fn; }},
          querySelector: () => null, querySelectorAll: () => [] }};
        const controller = sheet.create({{
          host: () => host, state,
          announceInteraction: (tone, title) => notes.push([tone, title]),
          refreshWorldData: async options => {{
            refreshes.push(options ?? null);
            state.activeWorldData.names_revision = 'r2';
          }},
          fetch: async (url, options = {{}}) => {{
            if (options.method === 'PATCH' && String(url).endsWith('/names/batch')) {{
              const body = JSON.parse(options.body);
              sent.push(body);
              if (conflict) return {{ ok: false, status: 409, json: async () => ({{ error: 'Names changed' }}) }};
              return {{ ok: true, status: 200, json: async () => ({{ revision: 'r3', applied: body.selections }}) }};
            }}
            return {{ ok: true, status: 200, json: async () => ({{ entries: [] }}) }};
          }},
        }}).init();
        const box = {{ value: 'Saltmere', dataset: {{ renameEntity: 'cities:C1' }},
          closest: selector => selector === '[data-rename-entity]' ? box : null }};
        handlers.input({{ target: box }});
        const apply = {{ closest: selector => selector === '[data-rename-apply]' ? apply : null }};
        const settle = () => new Promise(done => setImmediate(done));
        const waitFor = async (ready) => {{
          for (let i = 0; i < 30 && !ready(); i += 1) await settle();
        }};
        handlers.click({{ target: apply }});
        await waitFor(() => notes.length > 0);
        const afterRefusal = sent.map(body => body.revision);
        conflict = false;
        handlers.click({{ target: apply }});
        await waitFor(() => sent.length > 1 && refreshes.length > 1);
        process.stdout.write(JSON.stringify({{
          afterRefusal, sent, refreshes, notes, pending: controller.pendingCount(),
        }}));
      }})();
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert process.returncode == 0, process.stderr
    result = json.loads(process.stdout)
    assert result["afterRefusal"] == ["r1"]
    assert [body["revision"] for body in result["sent"]] == ["r1", "r2"]
    assert result["sent"][0]["selections"] == [{"entity_id": "cities:C1", "selected": "Saltmere"}]
    assert result["sent"][1]["selections"] == result["sent"][0]["selections"]
    assert result["refreshes"] == [{"redrawLabels": False}, None]
    assert result["notes"][0][0] == "failed"
    assert result["pending"] == 0

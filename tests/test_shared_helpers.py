"""One copy of the small helpers every browser module wants (web/shared-helpers.js).

The work tracker, the confirm-then-act wrapper, the app-state reader, the
blob download and a few pure functions used to be pasted into each module
that needed them, in several subtly different spellings. These tests hold
the single behaviour, and hold every page to loading it before its users.
"""

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
PAGES = ("index.html", "scene-studio.html")


def _run(script):
    source = textwrap.dedent(f"""
        const helpers = require({json.dumps((WEB / "shared-helpers.js").as_posix())});
        (async () => {{ {script} }})().then(
          value => process.stdout.write(JSON.stringify(value)),
          error => {{ console.error(error); process.exit(1); }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_track_work_runs_the_task_without_a_tracker_and_hands_to_one_when_present():
    result = _run("""
      const plain = await helpers.trackWork(() => 'ran', {control: 'x'});
      const promised = await helpers.trackWork(Promise.resolve('already under way'));
      const calls = [];
      globalThis.document = {name: 'page'};
      globalThis.window = {AtlasInteractionState: {track(doc, task, options) {
        calls.push([doc && doc.name, options && options.control]);
        return task();
      }}};
      const tracked = await helpers.trackWork(() => 'tracked', {control: 'a'});
      await helpers.trackWork(() => null, {control: 'b'}, {name: 'given'});
      await helpers.trackWork(() => null, {control: 'c'}, undefined);
      return {plain, promised, tracked, calls};
    """)
    assert result == {
        "plain": "ran",
        "promised": "already under way",
        "tracked": "tracked",
        # The page document unless a module passes its own -- and a passed
        # value is used as passed, even when it is undefined.
        "calls": [["page", "a"], ["given", "b"], [None, "c"]],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_confirm_then_acts_only_on_a_yes_and_falls_back_to_the_page_dialog():
    result = _run("""
      const acted = [];
      const settle = () => new Promise(resolve => setTimeout(resolve, 0));
      helpers.confirmThen(async () => true, {title: 'yes'}, () => acted.push('yes'));
      helpers.confirmThen(async () => false, {title: 'no'}, () => acted.push('no'));
      helpers.confirmThen(null, {title: 'unasked'}, () => acted.push('unasked'));
      globalThis.requestConfirmation = options => options.title === 'global';
      helpers.confirmThen(undefined, {title: 'global'}, () => acted.push('global'));
      helpers.confirmThen(undefined, {title: 'refused'}, () => acted.push('refused'));
      await settle();
      return acted;
    """)
    # With no dialog at all (a headless test) the action runs unasked, and at
    # once; an answered question acts only on a yes.
    assert result == ["unasked", "yes", "global"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_pure_helpers_and_the_blob_download():
    result = _run("""
      const events = [];
      const doc = {
        body: {append: node => events.push(['append', node.download])},
        createElement: tag => ({tag, click() { events.push(['click', this.href]); },
                                remove() { events.push(['remove']); }}),
      };
      const URL = {createObjectURL: () => 'blob:1',
                   revokeObjectURL: url => events.push(['revoke', url])};
      helpers.saveBlob('data', 'a.json', {document: doc, URL, revokeAfterMs: 0});
      helpers.saveBlob('data', 'b.json', {document: doc, URL, attach: false, revokeAfterMs: 0});
      await new Promise(resolve => setTimeout(resolve, 5));
      const source = {a: [1, {b: 2}]};
      const copy = helpers.cloneJson(source);
      return {
        events,
        clamp: [helpers.clamp(5, 0, 1), helpers.clamp(-5, 0, 1), helpers.clamp(0.5, 0, 1)],
        copy, separate: copy.a !== source.a,
        filename: helpers.safeFilename(' The: Known/Coast? '),
        state: helpers.appState(),
        frozen: Object.isFrozen(helpers),
      };
    """)
    assert result["events"] == [
        ["append", "a.json"], ["click", "blob:1"], ["remove"],
        ["click", "blob:1"],
        ["revoke", "blob:1"], ["revoke", "blob:1"],
    ]
    assert result["clamp"] == [1, 0, 0.5]
    assert result["copy"] == {"a": [1, {"b": 2}]} and result["separate"]
    assert result["filename"] == "The  Known Coast"
    assert result["state"] == {}
    assert result["frozen"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_one_date_is_told_to_every_surface_and_a_stepped_one_takes_the_nearest():
    """The Weather year, the Sky window and the Satellite look share one date
    of the world's year; a surface with whole steps takes the nearest one,
    round the year's end as well."""
    result = _run("""
      const told = [];
      globalThis.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init.detail; } };
      const doc = { dispatchEvent: event => told.push([event.type, event.detail]) };
      helpers.shareWorldDate(doc, 'w1', 120.5, 'sky');
      return { told, here: helpers.sharedWorldDate('w1'), elsewhere: helpers.sharedWorldDate('w2'),
        nearest: helpers.nearestDay([0, 91, 182, 273], 120.5, 365),
        roundTheEnd: helpers.nearestDay([10, 100, 300], 360, 365),
        none: helpers.nearestDay([], 4, 365) };
    """)
    assert result["told"] == [["cartovox:world-date", {"worldId": "w1", "day": 120.5, "source": "sky"}]]
    assert result["here"] == 120.5 and result["elsewhere"] is None
    assert result["nearest"] == 1 and result["roundTheEnd"] == 0 and result["none"] == -1


def _scripts(page):
    return re.findall(r'<script[^>]*\bsrc="/?([^"]+\.js)"', (WEB / page).read_text(encoding="utf-8"))


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_lore_edits_merge_on_what_another_window_saved_and_conflict_only_on_the_same_entry():
    result = _run("""
      const base = {markets: {currency: {name: 'salt'}, town_specialties: {t1: {name: 'Rope'}}},
                    realms: {realm_1: {motto: 'Old'}}, timeline: {append: [{event: 'a'}]},
                    notes: {gone: 'x', kept: 'y'}};
      const mine = JSON.parse(JSON.stringify(base));
      mine.realms.realm_1.motto = 'Mine';
      mine.timeline.append.push({event: 'mine'});
      delete mine.notes.gone;
      const theirs = JSON.parse(JSON.stringify(base));
      theirs.markets.currency = {name: 'crown'};
      theirs.markets.town_specialties.t2 = {name: 'Salt fish'};
      theirs.timeline.append.push({event: 'theirs'});
      const clean = [];
      const merged = helpers.mergeEdits(base, mine, theirs, clean);
      const sameField = JSON.parse(JSON.stringify(theirs));
      sameField.realms.realm_1.motto = 'Theirs';
      const clash = [];
      const kept = helpers.mergeEdits(base, mine, sameField, clash);
      const same = helpers.sameJson({a: 1, b: [1, {c: 2}]}, {b: [1, {c: 2}], a: 1});
      return {merged, clean, clash, kept: kept.realms.realm_1.motto, same,
              message: new helpers.LoreConflict(clash, sameField).message};
    """)
    merged = result["merged"]
    # Their currency and new town specialty, my motto, both appended events,
    # and the note I deleted is gone.
    assert merged["markets"]["currency"] == {"name": "crown"}
    assert merged["markets"]["town_specialties"] == {"t1": {"name": "Rope"}, "t2": {"name": "Salt fish"}}
    assert merged["realms"]["realm_1"]["motto"] == "Mine"
    assert [row["event"] for row in merged["timeline"]["append"]] == ["a", "theirs", "mine"]
    assert merged["notes"] == {"kept": "y"}
    assert result["clean"] == []
    assert result["clash"] == [["realms", "realm_1", "motto"]]
    assert result["kept"] == "Theirs"
    assert result["same"] is True
    assert result["message"].startswith(
        "Not saved: another window or editor has changed the same realms since this one")
    assert "Your edit is kept here" in result["message"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_stale_lore_save_is_rebuilt_on_the_saved_document_and_sent_again():
    result = _run("""
      const disk = {revision: 'r2', overrides: {notes: {}, markets: {currency: {name: 'crown'}}}};
      const sent = [];
      const fetch = async (url, options = {}) => {
        if (!options.method) return {ok: true, status: 200, json: async () => disk};
        const body = JSON.parse(options.body);
        sent.push(body);
        if (body.revision !== disk.revision) return {ok: false, status: 409, json: async () => ({
          error: 'changed', conflict: {overrides: disk.overrides, revision: disk.revision}})};
        disk.overrides = body.overrides; disk.revision = 'r3';
        return {ok: true, status: 200, json: async () => ({overrides: disk.overrides, revision: 'r3'})};
      };
      const base = {notes: {}, markets: {currency: {name: 'salt'}}};
      const mine = {notes: {plan: 'Dusk'}, markets: {currency: {name: 'salt'}}};
      const saved = await helpers.saveLoreOverrides({fetch}, 'w1', 'r1', mine,
        helpers.rebaseLore(base, mine), base);
      // The same entry changed on both sides: nothing is sent again.
      disk.revision = 'r4';
      disk.overrides = {notes: {plan: 'Dawn'}, markets: {currency: {name: 'crown'}}};
      const before = sent.length;
      const noon = {...saved.overrides, notes: {plan: 'Noon'}};
      let conflict = null;
      try {
        await helpers.saveLoreOverrides({fetch}, 'w1', 'r3', noon,
          helpers.rebaseLore(saved.overrides, noon), saved.overrides);
      } catch (error) { conflict = {name: error.name, message: error.message}; }
      const afterConflict = sent.length - before;
      // A change made as a function of the document is simply made again.
      const reader = async (url, options = {}) => options.method ? fetch(url, options)
        : {ok: true, json: async () => ({revision: 'r3', overrides: disk.overrides})};
      const updated = await helpers.updateLoreOverrides({fetch: reader}, 'w1',
        doc => { doc.notes = {...doc.notes, extra: 'x'}; return doc; });
      let refused = null;
      try {
        await helpers.saveLoreOverrides({fetch: async () => ({ok: false, status: 409,
          json: async () => ({error: 'The lore file could not be read', reason: 'unreadable_file'})})},
          'w1', 'r1', {}, () => ({}));
      } catch (error) { refused = error.message; }
      return {saved, sentFirst: sent.slice(0, before), afterConflict, conflict, updated, refused};
    """)
    first, second = result["sentFirst"]
    assert first["revision"] == "r1" and second["revision"] == "r2"
    # My note on top of their currency.
    assert second["overrides"] == {"notes": {"plan": "Dusk"}, "markets": {"currency": {"name": "crown"}}}
    assert result["saved"]["merged"] is True and result["saved"]["revision"] == "r3"
    # What the save replaced is theirs, which is what its Undo puts back.
    assert result["saved"]["replaced"] == {"notes": {}, "markets": {"currency": {"name": "crown"}}}
    assert result["afterConflict"] == 1
    assert result["conflict"]["name"] == "LoreConflict"
    assert "has changed the same notes" in result["conflict"]["message"]
    assert result["updated"]["overrides"]["notes"] == {"plan": "Dawn", "extra": "x"}
    assert result["refused"] == "The lore file could not be read"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_lore_answer_is_adopted_when_its_save_moved_the_worlds_folder():
    """Renaming the world from the Lore editor moves its folder while the save
    is in flight; the answer is still that world's, so its revision is held
    under the new id and the next save names it."""
    result = _run("""
      const answer = {overrides: {renames: {world: 'Ashen Reach'}}, revision: 'r2'};
      const plain = {activeWorldId: 'world_old'};
      const unmoved = helpers.adoptLoreOverrides(plain, 'world_old', answer);
      globalThis.AtlasWorldFolder = {current: id => (id === 'world_old' ? 'ashen-reach-1a2b3c4d' : id)};
      const moved = {activeWorldId: 'ashen-reach-1a2b3c4d'};
      const adopted = helpers.adoptLoreOverrides(moved, 'world_old', answer);
      const other = {activeWorldId: 'another-world-0000aaaa'};
      const refused = helpers.adoptLoreOverrides(other, 'world_old', answer);
      return {unmoved, plainWorld: plain.loreSaved.world, adopted,
              movedWorld: moved.loreSaved.world, revision: moved.loreSaved.revision, refused};
    """)
    assert result == {"unmoved": True, "plainWorld": "world_old", "adopted": True,
                      "movedWorld": "ashen-reach-1a2b3c4d", "revision": "r2", "refused": False}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_lore_the_record_left_out_is_read_once_and_joined_in():
    """The world record leaves the markets and trade out (lore_deferred);
    every page that needs them waits on one request, and a record that left
    nothing out, or a save that sent the sections it left out, asks for none."""
    result = _run("""
      const asked = [];
      const transport = {fetch: async url => {
        asked.push(url);
        return {ok: true, json: async () => ({lore: {markets: [{id: 'm1'}], trade: {routes: []}}})};
      }};
      const state = {activeWorldData: {id: 'w 1', lore: {realms: [1]}, lore_deferred: ['markets', 'trade']}};
      const [first, second] = await Promise.all([helpers.loreDetail(state, transport),
                                                 helpers.loreDetail(state, transport)]);
      const joined = {same: first === second, markets: first.markets.length,
                      realms: first.realms.length, left: state.activeWorldData.lore_deferred ?? null};
      await helpers.loreDetail(state, transport);
      const whole = {id: 'w2', lore: {realms: []}, lore_deferred: ['markets']};
      helpers.adoptWorldLore(whole, {lore_changes: {set: {realms: [], markets: []}, removed: []}});
      await helpers.loreDetail({activeWorldData: whole}, transport);
      return {asked, joined, wholeLeft: whole.lore_deferred ?? null};
    """)
    assert result == {"asked": ["/api/worlds/w%201/lore-detail"],
                      "joined": {"same": True, "markets": 1, "realms": 1, "left": None},
                      "wholeLeft": None}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_name_registry_the_record_left_out_is_read_once_and_joined_in():
    """The record leaves the registry's records out (name_registry_deferred);
    the rename and meaning flows wait on one GET names, and a record that
    sent them asks for none."""
    result = _run("""
      const asked = [];
      const transport = {fetch: async url => {
        asked.push(url);
        return {ok: true, json: async () => ({registry: {audit: {}, records: [{id: 'cities:C1'}]}})};
      }};
      const state = {activeWorldData: {id: 'w 1', summary: {name_registry: {audit: {}}},
                                       name_registry_deferred: true}};
      const [first, second] = await Promise.all([helpers.nameRegistry(state, transport),
                                                 helpers.nameRegistry(state, transport)]);
      const held = await helpers.nameRegistry(
        {activeWorldData: {summary: {name_registry: {records: [1]}}}}, transport);
      return {asked, same: first === second, records: first.records.length,
              joined: state.activeWorldData.summary.name_registry.records.length,
              left: state.activeWorldData.name_registry_deferred ?? null, held: held.records.length};
    """)
    assert result == {"asked": ["/api/worlds/w%201/names"], "same": True, "records": 1,
                      "joined": 1, "left": None, "held": 1}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_binary_export_does_not_download_a_json_refusal_even_when_it_says_ok():
    assert _run("""
      const reasons = [];
      for (const ok of [true, false]) {
        const res = {ok, headers:{get:() => 'application/json; charset=utf-8'},
          json:async () => ({available:false, reason:'Not on this map'}),
          blob:async () => { throw new Error('refusal read as a file'); }};
        try { await helpers.binaryExport(res, 'failed'); }
        catch (error) { reasons.push(error.message); }
      }
      const bytes = await helpers.binaryExport({ok:true, headers:{get:() => 'application/zip'},
        blob:async () => 'archive'}, 'failed');
      return [reasons, bytes];
    """) == [["Not on this map", "Not on this map"], "archive"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_missing_script_font_is_told_before_an_export():
    assert _run("""
      const notices = [];
      globalThis.AtlasInteractionState = { notify(_doc, input) { notices.push(input); } };
      const told = helpers.tellUndrawableScripts({
        script_warning: 'Japanese cannot be drawn on this computer. Installing a font for it helps.',
      });
      const fetched = [];
      const warned = await helpers.warnUndrawableScripts('world-a', { title: '東京' }, async url => {
        fetched.push(url);
        return { json: async () => ({ warning: 'Japanese cannot be drawn on this computer. Installing a font for it helps.',
          scripts: ['Japanese'] }) };
      });
      return { told, warned, fetched, notices: notices.map(row => row.title) };
    """) == {
        "told": "Japanese cannot be drawn on this computer. Installing a font for it helps.",
        "warned": "Japanese cannot be drawn on this computer. Installing a font for it helps.",
        "fetched": ["/api/worlds/world-a/export/script-fonts?title=%E6%9D%B1%E4%BA%AC"],
        "notices": [
            "Japanese cannot be drawn on this computer. Installing a font for it helps.",
            "Japanese cannot be drawn on this computer. Installing a font for it helps.",
        ],
    }

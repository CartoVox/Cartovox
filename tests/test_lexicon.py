"""The Lexicon: a world's roots, their meanings, and the names built on them.

A tester: "A lexicon in the Writing section would be a great addition, so we
can see what roots mean what and change them there." world/lexicon.py keeps
the author's changes per world (lexicon.json), installs them with the
world's tongues so every build speaks them, and respells names through the
same locked name choice Rename everything uses.
"""

from __future__ import annotations

import csv
import dataclasses
import io
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from world import lexicon
from world.config import CONFIG


# ---------------------------------------------------------------------------
# The dictionary itself, without a world
# ---------------------------------------------------------------------------

def test_respelling_finds_a_root_the_glue_wore_down():
    roots = [{"form": "Kohu"}, {"form": "One"}]
    # kohu + one glued as Kohone: the u went where two vowels met.
    assert lexicon.respelled_stem("Kohone", roots, 0, "kaha") == "Kahone"
    assert lexicon.respelled_stem("Kohone", roots, 1, "ona") == "Kohona"
    assert lexicon.respelled_stem("Manupara", [{"form": "Manu"}, {"form": "Para"}], 1, "pari") == "Manupari"
    # A linking vowel between two roots is stepped over.
    assert lexicon.respelled_stem("Steinafjall", [{"form": "stein"}, {"form": "fjall"}], 1, "fell") == "Steinafell"
    assert lexicon.respelled_stem("Skogvik", [{"form": "tor"}, {"form": "vik"}], 0, "tur") is None


def test_the_overlay_respells_reglosses_locks_and_adds():
    spec = {"prefixes": [{"form": "manu", "meaning": "bird", "tags": ("sky",)}],
            "stems": [{"form": "para", "meaning": "dry flat", "tags": ("dry",)}],
            "suffixes": [{"form": "roa", "meaning": "long reach", "tags": ("land",)}]}
    out = lexicon.overlay_spec(spec, {
        "manu": {"form": "mana"}, "para": {"meaning": "the salt flat", "locked": True},
        "vara": {"added": True, "form": "vara", "meaning": "river crossing", "role": "suffix",
                 "tags": ["water"]}})
    assert out["prefixes"][0]["form"] == "mana" and out["prefixes"][0]["meaning"] == "bird"
    assert out["stems"][0] == {"form": "para", "meaning": "the salt flat", "tags": ("dry",), "locked": True}
    assert [row["form"] for row in out["suffixes"]] == ["roa", "vara"]
    assert out["suffixes"][1]["added"] and out["suffixes"][1]["tags"] == ("water",)
    # The generator's own table is untouched.
    assert spec["prefixes"][0]["form"] == "manu"


def test_an_added_root_leaves_a_dialect_as_it_was_and_a_locked_one_is_always_in_it():
    from world.names import FAMILIES, Language, installed_tongues
    from world.tongues import WorldTongues
    plain = Language("motu", 5)
    added = WorldTongues()
    added.lexicon = {"motu": {"vara": {"added": True, "form": "vara", "meaning": "crossing",
                                       "role": "stem", "tags": ["water"]}}}
    with installed_tongues(added):
        grown = Language("motu", 5)
    assert [r["form"] for r in grown.stems[:-1]] == [r["form"] for r in plain.stems]
    assert grown.stems[-1]["form"] == "vara"
    kept = {r["form"] for r in plain.stems}
    missing = next(r["form"] for r in FAMILIES["motu"]["stems"] if r["form"] not in kept)
    locked = WorldTongues()
    locked.lexicon = {"motu": {missing: {"locked": True}}}
    with installed_tongues(locked):
        assert missing in {r["form"] for r in Language("motu", 5).stems}


# ---------------------------------------------------------------------------
# A real world
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("lexicon")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        built = root / "built"
        build_world(dataclasses.replace(
            CONFIG, seed=19, width=96, height=48, out_dir=str(built), moisture_iterations=20,
            current_iterations=40, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40,
            name_allowed_families=("motu",)), atlas_enabled=False)
        yield SimpleNamespace(root=root, built=built)
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def _copy(world, name):
    target = world.root / name
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(world.built, target)
    return target


def _root(view, family, key):
    tongue = next(row for row in view["families"] if row["id"] == family)
    return next(row for row in tongue["roots"] if row["key"] == key)


def _busiest(view):
    tongue = view["families"][0]
    return tongue["id"], tongue["roots"][0]


def test_the_view_lists_each_tongue_its_roots_and_every_name_on_them(world):
    view = lexicon.lexicon_view(str(world.built))
    assert [row["id"] for row in view["families"]] == ["motu"]
    tongue = view["families"][0]
    records = lexicon.name_records(str(world.built))
    assert tongue["counts"]["names"] == len(records) > 100
    used = sum(len(row["uses"]) for row in tongue["roots"])
    assert used >= len(records)          # every name uses at least one root
    root = tongue["roots"][0]
    assert root["uses"] and all(use["id"].split(":")[0] in (
        "cities", "realms", "rivers", "lakes", "ranges", "deserts", "waters", "oceans",
        "continents", "powers", "lands", "peaks", "world") for use in root["uses"])
    assert view["rules"]["allowed"] == ["motu"]


def test_meaning_lock_add_and_remove(world):
    path = str(_copy(world, "edits"))
    family, root = _busiest(lexicon.lexicon_view(path))
    lexicon.edit(path, {"action": "meaning", "family": family, "root": root["key"], "meaning": "grey sand"})
    view = lexicon.lexicon_view(path)
    assert _root(view, family, root["key"])["meaning"] == "grey sand"
    assert _root(view, family, root["key"])["reglossed"]
    # The tongue says it from now on: a name asked for by meaning reads it.
    from world.names import family_specs, installed_tongues
    from world.tongues import specs_from_world_dir
    with installed_tongues(specs_from_world_dir(path)):
        forms = {row["form"]: row["meaning"] for bank in ("prefixes", "stems", "suffixes")
                 for row in family_specs()[family][bank]}
    assert forms[root["key"]] == "grey sand"
    lexicon.edit(path, {"action": "lock", "family": family, "root": root["key"]})
    with pytest.raises(ValueError, match="locked"):
        lexicon.edit(path, {"action": "meaning", "family": family, "root": root["key"], "meaning": "x"})
    with pytest.raises(ValueError, match="locked"):
        lexicon.respell_plan(path, family, root["key"], "zzq")
    lexicon.edit(path, {"action": "unlock", "family": family, "root": root["key"]})
    lexicon.edit(path, {"action": "restore", "family": family, "root": root["key"]})
    assert not _root(lexicon.lexicon_view(path), family, root["key"])["reglossed"]
    lexicon.edit(path, {"action": "add", "family": family, "form": "Vara", "meaning": "river crossing",
                        "role": "suffix"})
    added = _root(lexicon.lexicon_view(path), family, "vara")
    assert added["added"] and added["roles"] == ["suffix"] and "water" in added["tags"]
    with pytest.raises(ValueError, match="already"):
        lexicon.edit(path, {"action": "add", "family": family, "form": "vara", "meaning": "again"})
    with pytest.raises(ValueError, match="Only a root you added"):
        lexicon.edit(path, {"action": "remove", "family": family, "root": root["key"]})
    lexicon.edit(path, {"action": "remove", "family": family, "root": "vara"})
    assert "vara" not in {row["key"] for row in lexicon.lexicon_view(path)["families"][0]["roots"]}
    with pytest.raises(ValueError):
        lexicon.edit(path, {"action": "add", "family": family, "form": "a1", "meaning": "x"})
    with pytest.raises(KeyError):
        lexicon.edit(path, {"action": "lock", "family": "klingon", "root": "x"})


def _respell_through_the_route(path, family, key, form):
    from studio_routes.world_mutations import dispatch_world_mutation_route
    world_id = os.path.basename(path)
    call = lambda body: dispatch_world_mutation_route(  # noqa: E731
        "PATCH", f"/api/worlds/{world_id}/lexicon", body=body,
        worlds_root=os.path.dirname(path))
    preview = call({"action": "respell", "preview": True, "family": family, "root": key, "form": form})
    assert preview.status == 200, preview.body
    applied = call({"action": "respell", "family": family, "root": key, "form": form})
    assert applied.status == 200, applied.body
    return preview.body["plan"], applied.body


def test_respelling_previews_then_renames_every_name_on_the_root(world):
    path = str(_copy(world, "respell"))
    family, root = _busiest(lexicon.lexicon_view(path))
    new_form = root["key"][:-1] + ("a" if not root["key"].endswith("a") else "o")
    registry_before = {row["id"]: row for row in
                       json.loads((Path(path) / "name_registry.json").read_text())["records"]}
    plan, applied = _respell_through_the_route(path, family, root["key"], new_form)
    ok = [row for row in plan["renames"] if row["status"] == "ok"]
    assert ok and applied["renamed"] == len(ok)
    # The preview wrote nothing and the apply wrote what it showed.
    registry = {row["id"]: row for row in
                json.loads((Path(path) / "name_registry.json").read_text())["records"]}
    checked = 0
    for row in ok:
        if row["bucket"] == "physiography":
            continue
        assert registry[row["id"]]["canonical"] == row["to"]
        assert registry_before[row["id"]]["canonical"] == row["name"]
        # The name keeps what it meant.
        assert registry[row["id"]]["gloss"] == row["gloss"]
        checked += 1
    assert checked
    regions = [row for row in ok if row["bucket"] == "physiography"]
    if regions:
        report = json.loads((Path(path) / "physiography.json").read_text())
        names = {row["id"]: row["name"] for row in report["regions"]}
        assert all(names[row["key"]] == row["to"] for row in regions)
    view = lexicon.lexicon_view(path)
    after = _root(view, family, root["key"])
    assert after["form"] == new_form and after["respelled"]
    assert len(after["uses"]) == len(root["uses"])
    # A second respelling of the same root finds the names the first wrote:
    # none of them reads as a name the author chose.
    again = lexicon.respell_plan(path, family, root["key"], root["key"])
    back = {row["id"]: row for row in again["renames"]}
    assert all(back[row["id"]]["status"] in ("ok", "same") for row in ok)
    restored = sum(1 for row in ok if back[row["id"]]["to"] == row["name"])
    assert restored >= len(ok) * 0.8, (restored, len(ok))


def _rename_through_the_route(path, family, *, token=None):
    from studio_routes.world_actions import dispatch_world_action_route
    world_id = os.path.basename(path)
    root = os.path.dirname(path)
    preview = dispatch_world_action_route(
        f"/api/worlds/{world_id}/lexicon/rename/preview",
        body={"family": family}, worlds_root=root)
    if token is None:
        return preview
    return dispatch_world_action_route(
        f"/api/worlds/{world_id}/lexicon/rename/apply",
        body={"family": family, "plan_token": token}, worlds_root=root)


def test_bulk_rename_preview_lists_generated_names_and_skips_authored_and_locked(world):
    from studio_routes.world_mutations import lock_names
    from world.naming import choose_name

    path = str(_copy(world, "rename_preview"))
    family = lexicon.lexicon_view(path)["families"][0]["id"]
    lexicon.edit(path, {"action": "add", "family": family, "form": "vora",
                        "meaning": "bright river", "role": "stem"})
    records = [row for row in lexicon.name_records(path) if row["lang"] == family]
    author_city = next(row for row in records if row["bucket"] == "cities")
    locked_realm = next(row for row in records
                        if row["bucket"] == "realms" and row["id"] != author_city["id"])
    lock_names(path, [{"entity_id": author_city["id"], "selected": "Authorsholm"}])
    choose_name(path, locked_realm["id"], locked_realm["name"], locked=True)
    watched = ("lexicon.json", "world_summary.json", "lore_overrides.json",
               "name_choices.json", "physiography.json")
    before = {name: (Path(path) / name).read_bytes() for name in watched}

    response = _rename_through_the_route(path, family)
    assert response.status == 200, response.body
    plan = response.body["plan"]
    assert response.body["plan_token"] == plan["plan_token"]
    rows = {row["id"]: row for row in plan["rows"]}
    assert rows[author_city["id"]]["status"] == "skipped:author-chosen"
    assert rows[author_city["id"]]["to"] is None
    assert rows[locked_realm["id"]]["status"] == "skipped:locked"
    assert rows[locked_realm["id"]]["to"] is None
    assert {"cities", "physiography", "rivers", "peaks", "realms"} <= {
        row["bucket"] for row in plan["rows"]}
    ok = [row for row in plan["rows"] if row["status"] == "ok"]
    assert len(ok) == plan["counts"]["ok"] > 100
    assert all(row["name"] != row["to"] and row["kind"] and row["id"] for row in ok)
    assert {name: (Path(path) / name).read_bytes() for name in watched} == before


def test_bulk_rename_apply_renames_the_previewed_set_as_one_change(world):
    path = str(_copy(world, "rename_apply"))
    family = lexicon.lexicon_view(path)["families"][0]["id"]
    lexicon.edit(path, {"action": "add", "family": family, "form": "vora",
                        "meaning": "bright river", "role": "stem"})
    before_lore = (Path(path) / "world_lore.json").read_text()
    revisions_dir = Path(path) / "revisions"
    revisions_before = len(list(revisions_dir.iterdir())) if revisions_dir.exists() else 0
    preview = _rename_through_the_route(path, family).body["plan"]
    ok = [row for row in preview["rows"] if row["status"] == "ok"]
    assert ok
    response = _rename_through_the_route(path, family, token=preview["plan_token"])
    assert response.status == 200, response.body
    assert response.body["renamed"] == len(ok)
    assert response.body["incomplete"] == []
    revisions_after = len(list(revisions_dir.iterdir())) if revisions_dir.exists() else 0
    assert revisions_after == revisions_before + 1
    after_records = {row["id"]: row for row in lexicon.name_records(path)}
    for row in preview["rows"]:
        want = row["to"] if row["status"] == "ok" else row["name"]
        assert after_records[row["id"]]["name"] == want
        if row["status"] == "ok":
            assert after_records[row["id"]]["generated"] == row["to"]
    regions = {row["id"]: row["name"] for row in json.loads(
        (Path(path) / "physiography.json").read_text())["regions"]}
    for row in ok:
        if row["bucket"] == "physiography":
            assert regions[row["key"]] == row["to"]
    after_lore = (Path(path) / "world_lore.json").read_text()
    linked = [row for row in ok if row["bucket"] in ("cities", "realms", "continents")
              and row["name"] in before_lore]
    assert linked
    assert any(row["to"] in after_lore for row in linked)

    again = _rename_through_the_route(path, family).body["plan"]
    assert again["counts"]["ok"] == 0 and again["counts"]["collision"] == 0
    assert again["counts"]["unchanged"] == len(ok)
    again_rows = {row["id"]: row for row in again["rows"]}
    assert all(again_rows[row["id"]]["status"] == "unchanged" for row in ok)
    stale = _rename_through_the_route(path, family, token=preview["plan_token"])
    assert stale.status == 409


def test_bulk_rename_apply_refuses_missing_and_stale_previews(world):
    path = str(_copy(world, "rename_stale"))
    family = lexicon.lexicon_view(path)["families"][0]["id"]
    preview = lexicon.rename_plan(path, family)
    missing = _rename_through_the_route(path, family, token="")
    assert missing.status == 409
    lexicon.edit(path, {"action": "add", "family": family, "form": "vora",
                        "meaning": "bright river", "role": "stem"})
    stale = _rename_through_the_route(path, family, token=preview["plan_token"])
    assert stale.status == 409
    assert "changed" in stale.body["error"] or "Preview" in stale.body["error"]


def test_a_ten_thousand_root_tongue_previews_bulk_renames_quickly(world):
    import time
    path = str(_copy(world, "rename_10k"))
    family = lexicon.lexicon_view(path)["families"][0]["id"]
    letters = "bdfgklmnprstvz"
    vowels = "aeiou"
    words = [a + b + c + d + e for a in letters for b in vowels
             for c in letters for d in vowels for e in "nlr"][:lexicon.MAX_IMPORT_ROWS]
    lexicon.apply_import(path, family, "\n".join(f"{word} = meaning of {word}" for word in words))
    started = time.perf_counter()
    plan = lexicon.rename_plan(path, family)
    elapsed = time.perf_counter() - started
    assert len(plan["rows"]) > 100 and plan["counts"]["ok"] > 100
    assert elapsed < 2.0, elapsed


def test_a_name_the_author_chose_is_left_as_it_is(world):
    path = str(_copy(world, "yours"))
    family, root = _busiest(lexicon.lexicon_view(path))
    target = next(use for use in root["uses"] if use["bucket"] == "cities")
    from studio_routes.world_mutations import lock_names
    lock_names(path, [{"entity_id": target["id"], "selected": "Authorsholm"}])
    plan = lexicon.respell_plan(path, family, root["key"], root["key"] + "e")
    row = next(item for item in plan["renames"] if item["id"] == target["id"])
    assert row["status"] == "yours"


def test_the_lexicon_survives_a_names_rebuild_which_speaks_the_new_spelling(world):
    from world.override import resimulate_with_overrides
    live = world.root / "live"
    shutil.rmtree(live, ignore_errors=True)
    shutil.copytree(world.built, live)
    seed = json.loads((live / "world_config.json").read_text())["seed"]
    rebuild = lambda keep_names: resimulate_with_overrides(  # noqa: E731
        "probe", int(seed), "balanced", {}, output_dir=str(live), register=False,
        name_continuity=keep_names, log_callback=log.append)
    log: list = []
    rebuild(True)                      # the checkpoint for this folder
    family, root = _busiest(lexicon.lexicon_view(str(live)))
    new_form = root["key"] + "h"
    plan, _applied = _respell_through_the_route(str(live), family, root["key"], new_form)
    stored = (live / lexicon.LEXICON_FILE).read_text()
    log.clear()
    rebuild(True)
    assert "starts at the names" in "\n".join(log)
    assert (live / lexicon.LEXICON_FILE).read_text() == stored
    registry = {row["id"]: row for row in
                json.loads((live / "name_registry.json").read_text())["records"]}
    for row in plan["renames"]:
        if row["status"] == "ok" and row["bucket"] not in ("physiography", "world"):
            assert registry[row["id"]]["canonical"] == row["to"], row
    # Drawn afresh, every name is built from the author's spelling.
    log.clear()
    rebuild(False)
    generated = json.loads((live / "world_names.generated.json").read_text())
    forms = [part["form"].lower() for records in generated["etymology"].values()
             if isinstance(records, dict) for record in records.values() if isinstance(record, dict)
             for part in record.get("roots") or []]
    assert new_form in forms and root["key"] not in forms


def test_the_lexicon_exports_as_csv_and_markdown(world):
    path = str(_copy(world, "export"))
    family, root = _busiest(lexicon.lexicon_view(path))
    lexicon.edit(path, {"action": "lock", "family": family, "root": root["key"]})
    text, extension = lexicon.export(path, "csv")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert extension == "csv" and rows
    row = next(item for item in rows if item["root"] == root["form"])
    assert row["locked"] == "yes" and int(row["names"]) == len(root["uses"])
    markdown, extension = lexicon.export(path, "md")
    assert extension == "md" and markdown.startswith("# Lexicon")
    assert f"| {root['form'].title()} |" in markdown and "locked" in markdown
    from studio_routes.world_exports import get_lexicon_export
    response = get_lexicon_export("export", path, {"format": ["md"]}, {})
    assert getattr(response, "download_name", "").endswith("_lexicon.md")
    # Every root is said and given a part of speech, in the sheet and the table.
    assert row["said"] and row["ipa"].startswith("/") and row["part_of_speech"] in ("noun", "adjective", "ending")
    assert "| Root | Said | Part |" in markdown


def test_the_dictionary_lists_every_root_alphabetically_with_an_index(world):
    path = str(_copy(world, "dictionary"))
    view = lexicon.lexicon_view(path)
    text, extension = lexicon.export(path, "dictionary")
    assert extension == "md" and text.startswith("# Dictionary")
    family = view["families"][0]
    entries = [line for line in text.split(f"## {family['label']}\n", 1)[1].split("\n## ")[0].splitlines()
               if line.startswith("- **")]
    forms = [line.split("**")[1] for line in entries]
    head = forms[:len(family["roots"])]
    assert head == sorted(head, key=str.lower) and len(head) == len(family["roots"])
    assert f"### {family['label']} by meaning" in text
    assert f"### Phrases in {family['label']}" in text
    from studio_routes.world_exports import get_lexicon_export
    response = get_lexicon_export("dictionary", path, {"format": ["dictionary"]}, {})
    assert getattr(response, "download_name", "").endswith("_dictionary.md")


def test_a_roots_part_of_speech_is_read_off_its_gloss_and_place():
    assert lexicon.part_of_speech("high", ["prefix"]) == "adjective"
    assert lexicon.part_of_speech("northern", ["prefix"]) == "adjective"
    assert lexicon.part_of_speech("the old one", ["stem"]) == "adjective"
    assert lexicon.part_of_speech("water", ["prefix"]) == "noun"
    assert lexicon.part_of_speech("river crossing", ["stem"]) == "noun"
    assert lexicon.part_of_speech("place", ["suffix"]) == "ending"


# ---------------------------------------------------------------------------
# Dictionary import & export round-trip (UF36)
# ---------------------------------------------------------------------------

def test_parse_word_list_reads_csv_tsv_and_json_shapes():
    fmt, csv_rows = lexicon.parse_word_list(
        "\ufeffheadword,meaning,part_of_speech,notes\n"
        "vara,river crossing,n.,used near fords\n"
        "kela,to shine,verb,poetic\n",
        filename="words.csv",
    )
    assert fmt == "csv" and len(csv_rows) == 2
    assert csv_rows[0]["headword"] == "vara" and csv_rows[0]["notes"] == "used near fords"

    fmt_tsv, tsv_rows = lexicon.parse_word_list("vara\triver crossing\tnoun\tcoastal\n")
    assert fmt_tsv == "tsv" and len(tsv_rows) == 1
    assert tsv_rows[0]["headword"] == "vara" and tsv_rows[0]["part"] == "noun"
    assert tsv_rows[0]["notes"] == "coastal"

    fmt_json, json_rows = lexicon.parse_word_list(json.dumps({
        "vara": {"meaning": "river crossing", "pos": "noun", "note": "ford"},
        "kela": "silver mist",
    }))
    assert fmt_json == "json" and len(json_rows) == 2
    assert json_rows[0]["notes"] == "ford" and json_rows[1]["meaning"] == "silver mist"

    with pytest.raises(ValueError, match="no entries|Choose a file"):
        lexicon.parse_word_list("   ")
    with pytest.raises(ValueError, match="not valid JSON"):
        lexicon.parse_word_list("{bad json", fmt="json")


def test_import_preview_handles_duplicates_locks_and_invalid_rows_without_writing(world):
    path = str(_copy(world, "import_preview"))
    view = lexicon.lexicon_view(path)
    family, root = _busiest(view)
    other = view["families"][0]["roots"][1]
    lexicon.edit(path, {"action": "lock", "family": family, "root": other["key"]})
    before_bytes = (Path(path) / lexicon.LEXICON_FILE).read_bytes()

    sample = (
        "headword,meaning,part_of_speech,notes\n"
        f"{root['form']},deep lagoon,noun,coastal usage\n"
        f"{other['form']},cannot change,noun,locked root\n"
        "vara,river crossing,noun,first row\n"
        "vara,broad ford,verb,later row\n"
        "123,bad headword,noun,\n"
        "sola,,noun,missing gloss\n"
    )
    plan_update = lexicon.import_plan(path, family, sample, on_duplicate="update")
    assert (Path(path) / lexicon.LEXICON_FILE).read_bytes() == before_bytes
    by_row = {row["row_number"]: row for row in plan_update["rows"]}
    assert by_row[2]["action"] == "update"
    assert by_row[2]["changes"]["meaning"]["to"] == "deep lagoon"
    assert by_row[2]["changes"]["notes"]["to"] == "coastal usage"
    assert by_row[3]["action"] == "skip" and by_row[3]["reason"] == "locked"
    assert by_row[4]["action"] == "skip" and by_row[4]["reason"] == "superseded_in_file"
    assert by_row[5]["action"] == "add" and by_row[5]["part"] == "verb"
    assert by_row[6]["action"] == "skip" and by_row[6]["reason"] == "invalid_headword"
    assert by_row[7]["action"] == "skip" and by_row[7]["reason"] == "missing_meaning"
    assert plan_update["counts"] == {"total": 6, "add": 1, "update": 1, "skip": 4, "duplicates": 3}

    plan_skip = lexicon.import_plan(path, family, sample, on_duplicate="skip")
    by_row_skip = {row["row_number"]: row for row in plan_skip["rows"]}
    assert by_row_skip[2]["action"] == "skip" and by_row_skip[2]["reason"] == "duplicate"
    assert by_row_skip[4]["action"] == "add" and by_row_skip[4]["meaning"] == "river crossing"
    assert by_row_skip[5]["action"] == "skip" and by_row_skip[5]["reason"] == "duplicate_in_file"
    assert plan_skip["counts"] == {"total": 6, "add": 1, "update": 0, "skip": 5, "duplicates": 3}


def test_import_applies_and_round_trips_csv_tsv_and_json_exports(world):
    from studio_routes.world_exports import get_lexicon_export
    from studio_routes.world_mutations import dispatch_world_mutation_route

    path_a = str(_copy(world, "roundtrip_a"))
    path_b = str(_copy(world, "roundtrip_b"))
    family, root = _busiest(lexicon.lexicon_view(path_a))

    # Untouched world has no lexicon.json; importing an identical export writes nothing.
    fresh_csv, ext = lexicon.export(path_b, "csv")
    assert ext == "csv"
    noop = lexicon.apply_import(path_b, family, fresh_csv, fmt="csv", on_duplicate="update")
    assert noop["applied"]["add"] == 0 and noop["applied"]["update"] == 0
    assert not (Path(path_b) / lexicon.LEXICON_FILE).exists()

    # Import via the HTTP mutation route (preview then apply).
    world_id = os.path.basename(path_a)
    call = lambda body: dispatch_world_mutation_route(  # noqa: E731
        "PATCH", f"/api/worlds/{world_id}/lexicon", body=body,
        worlds_root=os.path.dirname(path_a))
    payload = json.dumps([
        {"headword": "vara", "meaning": "river crossing", "part_of_speech": "noun", "notes": "old ford"},
        {"headword": "kelu", "meaning": "to wander", "part_of_speech": "v.", "notes": "nomad root"},
        {"headword": root["form"], "meaning": "silver shore", "notes": "harbour dialect"},
    ])
    preview = call({"action": "import", "preview": True, "family": family, "text": payload, "format": "auto"})
    assert preview.status == 200 and preview.body["plan"]["counts"]["add"] == 2
    assert preview.body["plan"]["counts"]["update"] == 1
    assert not (Path(path_a) / lexicon.LEXICON_FILE).exists()

    applied = call({"action": "import", "family": family, "text": payload, "format": "auto"})
    assert applied.status == 200 and applied.body["imported"]["applied"]["add"] == 2
    assert applied.body["imported"]["applied"]["update"] == 1

    view_a = lexicon.lexicon_view(path_a)
    vara_a = _root(view_a, family, "vara")
    kelu_a = _root(view_a, family, "kelu")
    root_a = _root(view_a, family, root["key"])
    assert vara_a["added"] and vara_a["notes"] == "old ford"
    assert kelu_a["part"] == "verb" and kelu_a["notes"] == "nomad root"
    assert root_a["meaning"] == "silver shore" and root_a["notes"] == "harbour dialect"

    # Export in all three dictionary formats and verify exact round-trip both
    # into the same world (0 changes) and into a fresh world (exact copy).
    for fmt, expected_ext, expected_ct in (
        ("csv", "csv", "text/csv"),
        ("tsv", "tsv", "text/tab-separated-values"),
        ("json", "json", "application/json"),
    ):
        text, extension = lexicon.export(path_a, fmt)
        assert extension == expected_ext
        resp = get_lexicon_export(world_id, path_a, {"format": [fmt]}, {})
        assert getattr(resp, "download_name", "").endswith(f"_lexicon.{expected_ext}")
        assert getattr(resp, "content_type", "") == expected_ct

        same = lexicon.import_plan(path_a, family, text, filename=f"export.{expected_ext}")
        assert same["format"] == fmt
        assert same["counts"]["add"] == 0 and same["counts"]["update"] == 0

        fresh = str(_copy(world, f"roundtrip_{fmt}"))
        copied = lexicon.apply_import(fresh, family, text, filename=f"export.{expected_ext}")
        assert copied["applied"]["add"] == 2 and copied["applied"]["update"] == 1
        view_f = lexicon.lexicon_view(fresh)
        assert _root(view_f, family, "vara")["notes"] == "old ford"
        assert _root(view_f, family, "kelu")["part"] == "verb"
        assert _root(view_f, family, root["key"])["meaning"] == "silver shore"
        assert _root(view_f, family, root["key"])["notes"] == "harbour dialect"


def test_import_filters_other_tongues_from_multi_tongue_export(world):
    path = str(_copy(world, "multi_tongue"))
    family, _root = _busiest(lexicon.lexicon_view(path))
    csv_text = (
        "tongue,root,meaning,part_of_speech,notes\n"
        "Motu,vara,river crossing,noun,keep me\n"
        "Vahlen,skal,cold stone,noun,other tongue\n"
    )
    plan = lexicon.import_plan(path, family, csv_text, fmt="csv")
    assert plan["ignored_other_tongues"] == 1
    assert plan["counts"]["add"] == 1
    assert [r["form"] for r in plan["rows"]] == ["vara"]


def test_a_respelled_generated_name_keeps_following_its_roots(world):
    path = str(_copy(world, "respelled-meaning"))
    family, root = _busiest(lexicon.lexicon_view(path))
    target = next(use for use in root["uses"] if use["bucket"] == "cities")
    new_form = root["key"][:-1] + ("a" if not root["key"].endswith("a") else "o")
    plan, _applied = _respell_through_the_route(path, family, root["key"], new_form)
    row = next(item for item in plan["renames"] if item["id"] == target["id"])
    assert row["status"] == "ok"
    before = next(record for record in json.loads(
        (Path(path) / "name_registry.json").read_text())["records"] if record["id"] == target["id"])
    assert before["gloss"] == row["gloss"]

    lexicon.edit(path, {"action": "meaning", "family": family, "root": root["key"],
                        "meaning": "silver shore"})
    from world.lore_override import reapply_to_world
    reapply_to_world(path)
    after = next(record for record in json.loads(
        (Path(path) / "name_registry.json").read_text())["records"] if record["id"] == target["id"])
    assert after["gloss"] != before["gloss"]
    assert "silver shore" in after["gloss"]
    assert after["meaning_source"] == "generated"


def test_a_respelled_name_keeps_a_meaning_the_author_typed(world):
    from world.lore_override import reapply_to_world
    from world.naming import choose_name

    path = str(_copy(world, "respelled-authored-meaning"))
    family, root = _busiest(lexicon.lexicon_view(path))
    target = next(use for use in root["uses"] if use["bucket"] == "cities")
    choose_name(path, target["id"], target["name"], meaning="the author's water")
    new_form = root["key"][:-1] + ("a" if not root["key"].endswith("a") else "o")
    _respell_through_the_route(path, family, root["key"], new_form)
    lexicon.edit(path, {"action": "meaning", "family": family, "root": root["key"],
                        "meaning": "silver shore"})
    reapply_to_world(path)
    after = next(record for record in json.loads(
        (Path(path) / "name_registry.json").read_text())["records"] if record["id"] == target["id"])
    assert after["gloss"] == "the author's water"
    assert after["meaning_source"] == "author"


# ---------------------------------------------------------------------------
# Real word lists: phrases, single letters, word = meaning files, merging
# (from gibbothicus's fork, fix/lexicon-dictionary-import)
# ---------------------------------------------------------------------------

def test_a_root_may_be_one_letter_or_a_phrase_but_names_glue_only_words():
    assert lexicon.clean_form("A") == "a"
    assert lexicon.clean_form("  Big   River ") == "big river"
    assert lexicon.clean_form("o’er") == "o'er"
    for bad in ("", "12", "river 2", "x" * (lexicon.MAX_FORM_CHARS + 1)):
        with pytest.raises(ValueError, match="A root is 1 to"):
            lexicon.clean_form(bad)
    spec = {"prefixes": [], "suffixes": [],
            "stems": [{"form": "vara", "meaning": "ford", "tags": ("water",)}]}
    entries = {"big river": {"added": True, "form": "big river", "meaning": "great water", "role": "stem"},
               "a": {"added": True, "form": "a", "meaning": "and", "role": "stem"},
               "kel": {"added": True, "form": "kel", "meaning": "shine", "role": "stem"},
               # A respelling no name can glue leaves names their generated form.
               "vara": {"form": "the ford"}}
    stems = {row["form"] for row in lexicon.overlay_spec(spec, entries)["stems"]}
    assert stems == {"vara", "kel"}
    assert lexicon.part_of_speech("great water", ["stem"], "big river") == "phrase"
    say, ipa = lexicon._say("big river", {"stress": "penultimate"})
    assert " " in say and ipa.startswith("/") and ipa.endswith("/") and " " in ipa


def test_word_equals_meaning_files_are_detected_and_read():
    text = ("# my conlang\n"
            "vara / varra = river crossing\n"
            "big river = the great water\n"
            "kel = to shine\n"
            "lonely\n")
    fmt, rows = lexicon.parse_word_list(text)
    assert fmt == "kv"
    assert [row["headword"] for row in rows] == ["vara", "big river", "kel", "lonely"]
    assert rows[0]["notes"] == "Variants: varra" and rows[1]["meaning"] == "the great water"
    assert rows[3]["meaning"] == ""
    # A CSV whose meanings hold an "=" stays a CSV.
    fmt_csv, _rows = lexicon.parse_word_list("vara,a = b\nkel,c = d\n")
    assert fmt_csv == "csv"
    assert lexicon.parse_word_list("vara = ford", fmt="kv")[0] == "kv"
    with pytest.raises(ValueError, match="format must be"):
        lexicon.parse_word_list("vara = ford", fmt="xml")


def test_variants_columns_and_headword_notes_fold_into_notes():
    _fmt, rows = lexicon.parse_word_list(
        "headword,meaning,variants,notes\nvara,ford,varra; Vara,old\n", fmt="csv")
    assert rows[0]["notes"] == "old; Variants: varra"
    assert lexicon._split_imported_headword("vara (archaic)") == ("vara", "archaic")
    assert lexicon._split_imported_headword("ice - wind") == ("ice-wind", "")
    # Merging keeps a sense that only looks like part of another word.
    assert lexicon._merge_text_semi("seal", "sea", lexicon.clean_meaning) == "seal; sea"
    assert lexicon._merge_text_semi("seal; sea", "Sea", lexicon.clean_meaning) == "seal; sea"


def test_merge_meanings_joins_rows_in_the_file_and_the_root_already_there(world):
    path = str(_copy(world, "import_merge"))
    view = lexicon.lexicon_view(path)
    family, root = _busiest(view)
    text = (f"{root['form']} = second sense\n"
            "vara = river crossing\n"
            "vara (archaic) = ford\n"
            "big river = the great water\n"
            "q = a single letter\n")
    plan = lexicon.import_plan(path, family, text, on_duplicate="merge")
    assert plan["format"] == "kv"
    by_row = {row["row_number"]: row for row in plan["rows"]}
    assert by_row[1]["action"] == "update"
    assert by_row[1]["changes"]["meaning"]["to"] == f"{root['meaning']}; second sense"
    assert by_row[2]["action"] == "skip" and by_row[2]["reason"] == "merged_in_file"
    assert by_row[2]["superseded_by"] == 3
    assert by_row[3]["action"] == "add" and by_row[3]["meaning"] == "river crossing; ford"
    assert by_row[3]["notes"] == "archaic"
    assert by_row[4]["action"] == "add" and by_row[4]["part"] == "phrase"
    assert by_row[5]["action"] == "add" and by_row[5]["form"] == "q"
    lexicon.apply_import(path, family, text, on_duplicate="merge")
    after = lexicon.lexicon_view(path)
    assert _root(after, family, "big river")["part"] == "phrase"
    assert _root(after, family, "vara")["notes"] == "archaic"


def test_a_root_names_are_built_on_cannot_be_respelled_as_a_phrase(world):
    path = str(_copy(world, "respell_phrase"))
    family, root = _busiest(lexicon.lexicon_view(path))
    with pytest.raises(ValueError, match="Names are built on this root"):
        lexicon.respell_plan(path, family, root["key"], "two words")
    with pytest.raises(ValueError, match="Names are built on this root"):
        lexicon.respell_plan(path, family, root["key"], "q")
    # An added phrase may be corrected to another phrase: nothing is named on it.
    lexicon.edit(path, {"action": "add", "family": family, "form": "big river", "meaning": "great water"})
    plan = lexicon.respell_plan(path, family, "big river", "great river")
    assert plan["renames"] == []


def test_a_ten_thousand_root_dictionary_imports_saves_and_reads_quickly(world):
    import time
    path = str(_copy(world, "import_10k"))
    family = lexicon.lexicon_view(path)["families"][0]["id"]
    letters = "bdfgklmnprstvz"
    vowels = "aeiou"
    words = []
    for a in letters:
        for b in vowels:
            for c in letters:
                for d in vowels:
                    for e in "nlr":
                        words.append(a + b + c + d + e)
    words = words[:lexicon.MAX_IMPORT_ROWS]
    assert len(words) == lexicon.MAX_IMPORT_ROWS
    text = "\n".join(f"{word} = meaning of {word}" for word in words)
    started = time.perf_counter()
    result = lexicon.apply_import(path, family, text)
    view = lexicon.lexicon_view(path)
    elapsed = time.perf_counter() - started
    assert result["applied"]["add"] + result["applied"]["update"] == len(words)
    assert view["families"][0]["counts"]["roots"] >= len(words)
    assert elapsed < 10, elapsed
    with pytest.raises(ValueError, match="Import at most"):
        lexicon.parse_word_list(text + "\nextra = one too many")
    # Names are still drawn quickly from a bank this long (names.Language._take_large).
    import numpy as np
    from world import names
    from world.tongues import specs_from_world_dir
    with names.installed_tongues(specs_from_world_dir(path)):
        lang = names.Language(family, 7)
        assert len(lang.stems) > names._LARGE_BANK
        rng = np.random.default_rng(3)
        started = time.perf_counter()
        drawn = [lang.place(rng, kind) for kind in ("city", "river", "range", "lake") * 50]
        assert time.perf_counter() - started < 10
    assert all(drawn)


def test_the_bisected_pick_from_a_long_bank_is_the_pick_the_scan_makes():
    import random
    import numpy as np
    from world import names
    tags = ["water", "land", "sky", "fire", "stone", "wood", "sea", "hill"]
    for trial in range(120):
        r = random.Random(trial)
        pool = [{"form": "".join(r.choice("aeiokmt") for _ in range(r.randint(2, 4))),
                 "meaning": "x", "tags": r.sample(tags, r.randint(0, 3)), "added": True}
                for _ in range(r.randint(names._LARGE_BANK + 1, 900))]
        lang = names.Language.__new__(names.Language)
        lang.prefixes = lang.suffixes = lang.stems = pool
        lang._prepared_banks, lang._large_tiers = {}, {}
        forms = sorted({row["form"] for row in pool})
        used = set(forms) if trial % 17 == 0 else set(r.sample(forms, min(len(forms), r.randint(0, 6))))
        kind, narrow, seed = r.choice(["river", "city", "range", "lake"]), r.random() < 0.6, r.randint(0, 10 ** 6)
        fast = lang._take(np.random.default_rng(seed), "stem", kind, set(used), narrow)
        lang._prepared_banks = {}
        held = names._LARGE_BANK
        try:
            names._LARGE_BANK = 10 ** 9
            scanned = lang._take(np.random.default_rng(seed), "stem", kind, set(used), narrow)
        finally:
            names._LARGE_BANK = held
        assert fast is scanned


def test_a_tongue_of_the_authors_own_joins_a_built_world(world):
    """Only the brief of a new world could take one: an author whose world
    was built had no way to give it a language."""
    from studio_routes.world_mutations import patch_lexicon

    path = _copy(world, "own-tongue")
    send = lambda body: patch_lexicon("w", str(path), {"action": "define", **body}, {})
    described = {"name": "Ashkarin", "notes": "Arabic with a little Welsh", "samples": "kesh, varrun"}
    shown = send({"preview": True, "tongue": described})
    assert shown.status == 200 and len(shown.body["names"]) >= 6
    assert all(row["id"] != "tongue:ashkarin" for row in lexicon.lexicon_view(str(path))["families"])

    added = send({"tongue": described})
    assert added.status == 200 and added.body["defined"] == {"family": "tongue:ashkarin", "label": "Ashkarin"}
    row = next(row for row in added.body["lexicon"]["families"] if row["id"] == "tongue:ashkarin")
    assert {"kesh", "varrun"} <= {root["key"] for root in row["roots"]}
    assert "tongue:ashkarin" in {entry["id"] for entry in added.body["lexicon"]["rules"]["catalog"]}
    # Words can be added to it at once.
    word = patch_lexicon("w", str(path), {"action": "add", "family": "tongue:ashkarin",
                                          "form": "morra", "meaning": "river crossing", "role": "stem"}, {})
    assert word.status == 200, word.body

    for refused in (described, {"name": "", "notes": "Welsh"}, {"name": "Vesh", "notes": "a harsh tongue"}):
        assert send({"tongue": refused}).status == 400, refused


def test_a_name_built_in_another_tongue_is_kept_in_it(world):
    """A continent named anew in a second tongue went on being said as its
    old name, in its old tongue, and stood in the dictionary under roots it
    does not hold."""
    from world.lore_override import reapply_to_world
    from world.manifest import read_json
    from world.naming import choose_name

    path = _copy(world, "second-tongue")
    lexicon.define_tongue(str(path), {"name": "Ashkarin", "notes": "Arabic"})
    row = next(row for row in lexicon.name_records(str(path)) if row["bucket"] == "continents")

    def now(name, **said):
        choose_name(str(path), row["id"], name, **said)
        from world.lore_override import get_lore_overrides, save_lore_overrides
        overrides = get_lore_overrides(str(path))
        overrides.setdefault("renames", {}).setdefault("continents", {})[row["key"]] = name
        save_lore_overrides(str(path), overrides)
        reapply_to_world(str(path))
        registry = read_json(str(path / "name_registry.json"), {})
        return next(entry for entry in registry["records"] if entry["id"] == row["id"])

    record = now("Bahrabad", meaning="sea + settlement", language="tongue:ashkarin")
    assert (record["language"], record["pronunciation"]) == ("tongue:ashkarin", None)
    view = lexicon.lexicon_view(str(path))
    assert not [root["key"] for family in view["families"] for root in family["roots"]
                if any(use["id"] == row["id"] for use in root["uses"])]
    # Typed by hand afterwards, it is the place's own tongue again.
    assert now("Saltmere")["language"] == row["lang"]
    # So it is under its generated name, which is said again.
    assert now(row["generated"])["pronunciation"]

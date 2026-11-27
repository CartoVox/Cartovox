"""The Create checklist and the build estimates speak the interface language.

Create's guide steps, its run review, the preflight's time, storage and
memory facts, its warnings, the Build step's per-choice costs and a
rebuild's estimate are written in Python (world/creation_checklist.py,
world/generation_preflight.py, world/build_estimate.py). Each sentence is a
``Text``: the English as before, with its message beside it in the
sidecar the route attaches, so the client says it in the reader's language.
A message the catalogue lacks would stay English, so every key the server
can send must be a catalogue message.
"""
import ast
import csv
import json
import shutil
import subprocess
from collections import namedtuple
from dataclasses import replace
from pathlib import Path

import pytest

from world import build_estimate, creation_checklist, generation_preflight
from world.config import CONFIG
from world.ui_text import english, keys, say, sidecars

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("world/creation_checklist.py", "world/generation_preflight.py", "world/build_estimate.py")
GIB = 1024 ** 3


def catalog():
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        return {row[0] for row in csv.reader(source, delimiter="\t") if row}


def _literal_keys(path):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return {node.args[0].value for node in ast.walk(tree)
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Text"
            and node.args and isinstance(node.args[0], ast.Constant)}


@pytest.mark.parametrize("path", MODULES)
def test_every_message_the_module_writes_is_in_the_catalogue(path):
    found = _literal_keys(path)
    assert found, path
    assert sorted(found - catalog()) == []


def test_the_begin_and_goal_summaries_name_catalogue_paths_and_purposes():
    # The two Text(row["name"]) the AST check cannot read.
    from world.workflows import PATH_INDEX, PURPOSE_INDEX
    names = {row["name"] for row in (*PATH_INDEX.values(), *PURPOSE_INDEX.values())}
    assert sorted(names - catalog()) == []


def _said(value, found=None):
    """Every (english, field) pair the sidecars of a JSON tree speak for."""
    found = [] if found is None else found
    if isinstance(value, dict):
        for field, message in (value.get("i18n") or {}).items():
            if isinstance(message, list):
                for index, part in enumerate(message):
                    if part is not None:
                        found.append((english(part), value[field][index], field))
            else:
                found.append((english(message), value[field], field))
        for name, item in value.items():
            if name != "i18n":
                _said(item, found)
    elif isinstance(value, list):
        for item in value:
            _said(item, found)
    return found


Usage = namedtuple("Usage", "total used free")


@pytest.fixture
def tight_machine(monkeypatch):
    """A machine short of memory and disk, so every warning is written."""
    import world.plate_memory as plate_memory
    monkeypatch.setattr(plate_memory, "machine_memory", lambda: (1 * GIB, 8 * GIB))
    monkeypatch.setattr(generation_preflight.shutil, "disk_usage",
                        lambda _path: Usage(500 * GIB, 499 * GIB, 400 * 1024 ** 2))


def _history(report, n):
    shape = report["shape"]
    return [{"seconds": 300.0 + 40 * index, "tier": shape["tier"], "atlas": shape["atlas"],
             "width": shape["grid"]["width"], "height": shape["grid"]["height"],
             "samples_per_year": shape["samples_per_year"], "climate_workers": shape["climate_workers"],
             "city_maps": shape["city_maps"], "output_bytes": 200 * 1024 ** 2 * (index + 1),
             "atlas_source": shape["atlas_source"], "render_bundles": list(shape["bundle_ids"]),
             "workload": dict(shape["workload"])} for index in range(n)]


def _plans(tmp_path):
    common = {"storage_path": tmp_path, "width": 1440, "height": 720}
    yield creation_checklist.plan(**common)
    yield creation_checklist.plan(path_id="import", purpose_id="atlas", tier="full", atlas=True,
                                  atlas_options={"edition": "a3", "label_output": "both"},
                                  visited=["peoples", "review"],
                                  values={"n_plates": 9, "glaciation_enabled": False, "n_hotspots": 3,
                                          "fantasy_enabled": False, "climate_samples_per_year": 8},
                                  **common)
    yield creation_checklist.plan(path_id="deep_time", tier="quick", memory_profile="low_memory",
                                  storage_path=tmp_path,
                                  generation_inputs={"brief": "A cold sea of fjords", "planet_profile": None,
                                                     "overrides": {"gravity": 12.0}, "preset": None},
                                  source_kind="authored")
    for n in (1, 3):
        report = generation_preflight.preflight(cfg=CONFIG, tier="sketch", storage_path=tmp_path)
        yield creation_checklist.plan(path_id="generate", tier="sketch", history=_history(report, n),
                                      storage_path=tmp_path)


def test_the_checklist_plan_says_every_sentence_from_its_sidecars(tmp_path, tight_machine):
    known = catalog()
    seen = set()
    for plan in _plans(tmp_path):
        sent = json.loads(json.dumps(sidecars(plan)))
        pairs = _said(sent)
        for said, field_value, field in pairs:
            assert said == field_value, field
        assert sorted(keys(sent) - known) == []
        seen |= {field for _said_value, _field_value, field in pairs}
        # What the guide and the Build step show is said, not left English.
        assert all("i18n" in step for step in sent["steps"])
        assert all({"name", "detail"} <= set(row["i18n"]) for row in sent["outputs"])
        preflight = sent["preflight"]
        assert {"range_text", "text", "note"} <= set(preflight["time"]["i18n"])
        assert {"range_text", "text"} <= set(preflight["storage"]["i18n"])
        assert {"estimate_text", "available_text"} <= set(preflight["memory"]["i18n"])
        assert {"text"} <= set(preflight["shape"]["plate_count"]["i18n"])
        for warning in preflight["warnings"]:
            assert {"title", "text"} <= set(warning["i18n"]), warning["id"]
        for choice in sent["choices"].values():
            assert {"time", "time_note", "memory", "output"} <= set(choice["i18n"])
    assert {"summary", "why_not", "question", "time_text", "morphology"} <= seen


def test_every_preflight_warning_is_said_in_german(tmp_path, tight_machine):
    report = generation_preflight.preflight(cfg=CONFIG, tier="full", atlas=True, storage_path=tmp_path)
    assert {row["id"] for row in report["warnings"]} == {"long-publication", "large-output",
                                                         "low-memory", "low-disk"}
    for row in report["warnings"]:
        for field in ("title", "text"):
            german = say(row[field], "de")
            assert german != row[field] and "{" not in german, (row["id"], field)
    assert say(report["time"]["range_text"], "de") == "Nicht gemessen"
    assert say(generation_preflight._duration(45), "de") == "45 Sek."
    # A German reader writes the decimal comma.
    assert say(generation_preflight._duration(5670), "de") == "1,6 Std."
    assert str(generation_preflight._duration(5670)) == "1.6 hr"


def test_the_estimate_and_its_spread_are_messages():
    rows = [{"seconds": 100.0 + 30 * index, "tier": "full", "atlas": False, "width": 1440, "height": 720,
             "samples_per_year": 4} for index in range(3)]
    for record in (creation_checklist.estimate([]),
                   creation_checklist.estimate(rows, width=720, height=360),
                   creation_checklist.estimate(rows[:1], width=1440, height=720),
                   creation_checklist.estimate(rows, width=1440, height=720, samples_per_year=8)):
        sent = json.loads(json.dumps(sidecars(record)))
        assert english(sent["i18n"]["text"]) == sent["text"]
        assert [english(part) for part in sent["i18n"]["shape"]] == sent["shape"]
        assert sorted(keys(sent) - catalog()) == []


@pytest.mark.parametrize("history", ["none", "own"])
def test_a_rebuild_estimate_is_a_message(history):
    rows = []
    if history == "own":
        cfg = replace(CONFIG, width=720, height=360)
        from world.build_history import workload
        rows = [{"seconds": 90.0, "width": 720, "height": 360,
                 "workload": {**workload(cfg, build_kind="rebuild")},
                 "phases": [{"key": "climate", "seconds": 30.0}, {"key": "names", "seconds": 20.0}]}]
    quote = build_estimate.quote("rebuild", width=720, height=360, history=rows)
    sent = json.loads(json.dumps(sidecars(quote)))
    assert {"text", "range_text"} <= set(sent["i18n"])
    assert english(sent["i18n"]["text"]) == sent["text"]
    assert sorted(keys(sent) - catalog()) == []
    assert say(quote["text"], "fr").startswith("Environ ")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_client_says_the_plan_in_the_reader_language(tmp_path, tight_machine):
    plan = sidecars(creation_checklist.plan(path_id="generate", tier="full", atlas=True,
                                            storage_path=tmp_path, width=1440, height=720))
    script = f"""
      const fs=require('fs'),ui=require('./web/interface-language.js');
      const plan={json.dumps(plan)};
      const de=JSON.parse(fs.readFileSync('./web/locales/de.json','utf8')).messages;
      globalThis.__atlasInterfaceLanguage={{t:(key,values)=>ui.message(de,key,values)}};
      const said=ui.sayAll(plan);
      process.stdout.write(JSON.stringify({{
        step:said.steps[0].name, summary:said.steps[0].summary, output:said.outputs[0].name,
        warnings:said.preflight.warnings.map(row=>row.title), time:said.preflight.time.range_text,
        memory:said.preflight.memory.estimate_text}}));
    """
    result = json.loads(subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True,
                                       check=True).stdout)
    assert result["step"] == "Wähle, wie du beginnst"
    assert result["summary"] == "Eine Welt erzeugen"
    assert result["output"] == "Datenkarten"
    assert "Knapper Arbeitsspeicher" in result["warnings"]
    assert result["time"] == "Nicht gemessen" and result["memory"].startswith("etwa ")

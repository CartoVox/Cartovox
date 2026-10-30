"""The cell inspector speaks the interface language (world/ui_text.py).

The inspector's names and details (world/cell_inspector.py), its Why here?
evidence (world/why_here.py) and the climate explanation
(world/climate_explain.py) are ``Text``: the English every script, the
gazetteer and the tests read, with the message each came from. The cell and
climate-why routes attach the sidecars the inspector and the Sculptor say
them from, so every message they can send must be a catalogue message, and
each sidecar must say exactly the English beside it.
"""
import ast
import csv
import json
from pathlib import Path

import pytest

from world.ui_text import Text, english, keys

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("world/why_here.py", "world/cell_inspector.py", "world/climate_explain.py")


def catalog():
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        return {row[0] for row in csv.reader(source, delimiter="\t") if row}


def _literal_keys(path):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return {node.args[0].value for node in ast.walk(tree)
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Text"
            and node.args and isinstance(node.args[0], ast.Constant)}


def _vocabulary():
    """The fixed tables whose names the inspector sends as messages."""
    from world import koppen, marine, sea_ice
    from world.biomes import BIOME_NAMES
    from world.hydrology import CHANNEL_MORPHOLOGY_IDS, CHANNEL_REGIME_NAMES, LAKE_REGIME_NAMES
    from world.resources import RESOURCE_NAMES
    from world.route_kinds import RAIL_KIND_LABELS, ROAD_KIND_LABELS, ROUTE_NOUNS, WALL_KIND_LABELS
    from world.surface import BEDROCK_NAMES, SOIL_NAMES
    from world.tectonics import BOUNDARY_NAMES
    # A drawn road's noun is its kind's label unless it is a plain rank.
    road_nouns = {label.lower() for kind, label in ROAD_KIND_LABELS.items()
                  if kind not in ("trunk", "spur", "track")}
    return (set(BIOME_NAMES) | set(BEDROCK_NAMES) | set(SOIL_NAMES) | set(RESOURCE_NAMES)
            | set(BOUNDARY_NAMES.values()) | {row[1] for row in koppen.KOPPEN_CLASSES}
            | {row[1] for row in marine.MARINE_BY_VALUE.values()}
            | {row[1] for row in sea_ice.SEA_ICE_BY_VALUE.values()}
            | set(CHANNEL_REGIME_NAMES.values()) | set(LAKE_REGIME_NAMES.values())
            | set(CHANNEL_MORPHOLOGY_IDS) | {nouns[0] for nouns in ROUTE_NOUNS.values()} | road_nouns
            | {label.lower() for label in list(RAIL_KIND_LABELS.values()) + list(WALL_KIND_LABELS.values())})


def test_every_inspector_message_is_a_catalog_message():
    known = catalog()
    literal = set().union(*(_literal_keys(path) for path in MODULES))
    assert len(literal) > 200
    assert sorted(literal - known) == []
    assert sorted(_vocabulary() - known) == []


def _said(tree, found):
    """Check each sidecar says its field's English; gather the keys."""
    if isinstance(tree, dict):
        for name, message in (tree.get("i18n") or {}).items():
            if isinstance(message, list):
                for part, item in zip(message, tree[name]):
                    if part is not None:
                        assert english(part) == item
            else:
                assert english(message) == tree[name], name
            found |= keys(message)
        for item in tree.values():
            _said(item, found)
    elif isinstance(tree, list):
        for item in tree:
            _said(item, found)
    return found


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    from tests.professionalization_world import build_professionalization_world
    return build_professionalization_world(tmp_path_factory.mktemp("inspector"))


def test_the_cell_route_sends_sidecars_that_say_its_english(world):
    from studio_routes.world_reference_reads import get_cell
    known, found, features = catalog(), set(), 0
    for lat in (-89.0, -60.0, -20.0, 0.0, 25.0, 55.0, 89.0):
        for lon in (-160.0, -90.0, -20.0, 40.0, 120.0):
            for pick in ("", "600"):
                response = get_cell(world.name, str(world), {"lat": [str(lat)], "lon": [str(lon)],
                                                             "pick_km": [pick]}, {})
                assert response.status == 200
                body = json.loads(json.dumps(response.body))
                _said(body, found)
                features += len(body["editable_features"])
                # The Why here? evidence speaks too: its subject, summary and notes.
                for target in body["why_here"]["targets"]:
                    assert {"label", "summary", "classification", "limitation"} <= set(target["i18n"])
                    for factor in target["evidence"]:
                        assert {"label", "note", "source_map_label", "inspector_label"} <= set(factor["i18n"])
    assert features > 100 and len(found) > 60
    assert sorted(found - known) == []


def test_the_climate_why_route_sends_sidecars_that_say_its_english(world):
    from studio_routes.world_climate_reads import get_climate_why
    known, found = catalog(), set()
    for lat, lon in ((10.0, 20.0), (-35.0, -60.0), (50.0, 100.0)):
        response = get_climate_why(world.name, str(world), {"lat": [str(lat)], "lon": [str(lon)]}, {})
        assert response.status == 200
        body = json.loads(json.dumps(response.body))
        _said(body, found)
        assert body["i18n"]["method"]["key"].startswith("Each figure is a departure")
    assert {"Annual mean temperature", "Annual rainfall"} <= found
    assert sorted(found - known) == []


def test_the_inspector_english_reads_as_it_always_did():
    from world.cell_inspector import _detail, _drawn_route, _surface_detail, channel_form_note
    assert _drawn_route("road", None) == "A road you drew"
    assert _drawn_route("old road", "your drawing") == "An old road from your drawing"
    assert _drawn_route("sea lane", "your imported GeoJSON").key == "A {noun} from your imported GeoJSON"
    assert _detail(_drawn_route("earthwork", None), Text("author canon")) == "An earthwork you drew · author canon"
    assert _surface_detail(-12.0, True) == "12 m below sea level"
    assert _surface_detail(1234.0, True) == "1,234 m elevation"
    note = channel_form_note("braided", 0.4, {"spring": 3.0}, "sand")
    assert note == "A braided river: its channels shift between sand bars each spring melt."
    assert isinstance(note, Text) and channel_form_note("meandering") is None
    from world.why_here import _percent
    assert _percent(None) == "not recorded" and _percent(0.5) == "50%"

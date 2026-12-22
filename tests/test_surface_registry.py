"""The registry of every surface (web/surface-registry.js) against the app.

The registry is what Tools shown, the Customise page and profiles stand on,
so a surface missing from it is one an author can never hide, pin or find
again once hidden. These tests read what the app actually has -- the
generated control manifests in tests/contracts/, the markup and the map
catalogue -- and fail by name when something there has no entry, or an
entry names something that is gone.

When one fails because you added a tool, export, panel, Compendium section,
settings page or Create step: add its entry to web/surface-registry.js (the
comment at the top says what each field means). When it fails because you
removed one: remove its entry.
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
CONTRACTS = ROOT / "tests" / "contracts"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def _registry() -> dict:
    script = (
        "const r = require(%s);"
        "process.stdout.write(JSON.stringify({entries: r.ENTRIES, essentialMaps: r.ESSENTIAL_MAPS,"
        " kinds: r.KINDS}));" % json.dumps(str(WEB / "surface-registry.js"))
    )
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


REGISTRY = _registry() if shutil.which("node") else {"entries": [], "essentialMaps": [], "kinds": []}
ENTRIES = REGISTRY["entries"]
BY_ID = {entry["id"]: entry for entry in ENTRIES}
ELEMENTS = {entry["element"]: entry for entry in ENTRIES if entry["element"]}
TOGGLES = {entry["toggle"]: entry for entry in ENTRIES if entry["toggle"]}
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
SETTINGS = (WEB / "app-settings.html").read_text(encoding="utf-8")


def _ids(kind: str) -> set[str]:
    return {entry["key"] for entry in ENTRIES if entry["kind"] == kind}


def test_entries_are_well_formed():
    assert len(BY_ID) == len(ENTRIES), "registry ids must be unique"
    for entry in ENTRIES:
        assert entry["kind"] in REGISTRY["kinds"], entry
        assert entry["id"] == f"{entry['kind']}:{entry['key']}", entry
        assert entry["label"] and entry["label"].strip() == entry["label"], entry
        assert not entry["label"].endswith(("…", "...")), entry
        if entry["kind"] in ("workspace", "setting"):
            continue
        assert entry["parent"] in BY_ID, f"{entry['id']} sits in {entry['parent']}, which is not registered"
    elements = [entry["element"] for entry in ENTRIES if entry["element"]]
    assert len(elements) == len(set(elements)), "two entries claim one element"


def test_every_entry_names_something_that_exists():
    markup = INDEX + SETTINGS
    for entry in ENTRIES:
        for element in (entry["element"], entry["toggle"]):
            if element:
                assert f'id="{element}"' in markup or element in _composed_ids(), (
                    f"{entry['id']} names #{element}, which the app no longer has")


def _composed_ids() -> set[str]:
    """Controls and panels composed at boot (not in the markup): the
    manifest's controls and the roots its decisions let panels hang from."""
    world = json.loads((CONTRACTS / "world_controls.json").read_text(encoding="utf-8"))["controls"]
    return set(world) | set(_decisions().WORLD["nested_roots"])


def _decisions():
    import importlib.util
    spec = importlib.util.spec_from_file_location("contract_decisions", CONTRACTS / "decisions.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _resolve(home_key: str, panels: dict) -> bool:
    """A NESTED home names a control or panel by id, or a root name that a
    declared container carries (#world-planet is NESTED:globe-panel)."""
    if home_key in ELEMENTS:
        return True
    return any(selector.startswith("#") and selector[1:] in ELEMENTS
               for selector, home in panels.items() if home == f"NESTED:{home_key}")


def test_every_world_map_control_lives_in_a_registered_surface():
    """All 900-odd controls of the World map, from the generated manifest."""
    world = json.loads((CONTRACTS / "world_controls.json").read_text(encoding="utf-8"))["controls"]
    panels = _decisions().WORLD["panels"]
    missing = {}
    for control, home in world.items():
        if home == "PERSISTENT":
            continue  # the map dock itself, panel:map-dock
        kind, _, key = home.partition(":")
        if kind == "MODE":
            found = f"mode:{key}" in BY_ID
        else:
            found = _resolve(key, panels)
        if not found:
            missing.setdefault(home, []).append(control)
    assert not missing, f"homes with no registry entry: {missing}"
    assert "panel:map-dock" in BY_ID


#: The Export menu's own search box and way back: parts of the menu, not exports.
MENU_PARTS = {"export-search", "export-sheet-back"}


def _tool_aids():
    """Tools tile -> the map aid it presses (web/world-workspace.js TOOL_AIDS)."""
    source = (WEB / "world-workspace.js").read_text(encoding="utf-8")
    table = re.search(r"TOOL_AIDS = Object\.freeze\(\{(.*?)\}\)", source, re.S).group(1)
    aids = dict(re.findall(r"'([\w-]+)': '([\w-]+)'", table))
    assert aids, "found no stand-in tiles in world-workspace.js"
    return aids


def test_every_tool_and_every_export_has_its_own_entry():
    """Tools and exports are what an author shows or hides one at a time."""
    world = json.loads((CONTRACTS / "world_controls.json").read_text(encoding="utf-8"))["controls"]
    for mode, kind in (("MODE:tools", "tool"), ("MODE:export", "export")):
        controls = {control for control, home in world.items() if home == mode} - MENU_PARTS
        registered = {entry["element"] for entry in ENTRIES if entry["kind"] == kind}
        # A Tools tile that stands for a map aid is that aid's own entry.
        for tile, aid in _tool_aids().items():
            if tile in controls:
                assert aid in registered, f"{tile} stands for {aid}, which has no entry"
                controls.discard(tile)
        assert controls - registered == set(), f"{kind}s missing from the registry"
        assert registered - controls == set(), f"{kind} entries the {mode} no longer has"


def test_every_create_surface_is_registered():
    tabs = json.loads((CONTRACTS / "create_controls.json").read_text(encoding="utf-8"))["tabs"]
    steps = {"brief": "create:", "deep-time": "create:deep-time-"}
    for tab, controls in tabs.items():
        for home in set(controls.values()):
            if home == "PERSISTENT":
                continue
            kind, _, key = home.partition(":")
            if kind == "MODE":
                assert steps[tab] + key in BY_ID, f"Create {tab} step {key} is not registered"
            else:
                assert key in ELEMENTS, f"Create panel #{key} is not registered"


def test_every_workspace_and_view_is_registered():
    tabs = set(re.findall(r'<section id="tab-([a-z-]+)" class="tab-view', INDEX))
    assert tabs, "found no workspace views in index.html"
    assert tabs == _ids("view"), "views in the markup and the registry differ"
    workspaces = set(re.findall(r'data-workspace="([a-z]+)"', INDEX))
    assert workspaces <= _ids("workspace"), workspaces - _ids("workspace")
    for button in re.finditer(r'data-workspace="([a-z]+)" data-tab="([a-z-]+)"', INDEX):
        workspace, view = button.groups()
        assert BY_ID[f"view:{view}"]["parent"] == f"workspace:{workspace}", view


def test_every_compendium_section_is_registered():
    sections = set(re.findall(r'codex-nav-link[^>]*data-view="([a-z_]+)"', INDEX))
    assert sections and sections == _ids("codex"), (
        sections ^ _ids("codex"))


def test_every_settings_page_is_registered():
    pages = set(re.findall(r'<section id="settings-panel-([a-z-]+)"', SETTINGS))
    assert pages and pages <= _ids("setting"), pages - _ids("setting")
    assert _ids("setting") - pages == {"desktop-support"}


def test_the_essential_maps_are_maps_the_catalogue_has():
    catalogue = json.loads((CONTRACTS / "map_catalog.json").read_text(encoding="utf-8"))["static_views"]
    dynamic = {"globes", "biome_key"}  # drawn by the app, not catalogue rasters
    assert set(REGISTRY["essentialMaps"]) - set(catalogue) - dynamic == set()


def test_only_what_tools_shown_can_hide_is_held_back():
    held = {entry["kind"] for entry in ENTRIES if not entry["essentials"]}
    assert held <= {"tool", "panel", "codex"}


def test_surface_depth_reads_its_lists_from_the_registry():
    script = (
        "const r = require(%s); const d = require(%s);"
        "process.stdout.write(JSON.stringify({tools: d.ADVANCED_TOOLS, codex: d.ADVANCED_CODEX_VIEWS,"
        " panels: d.ADVANCED_PANELS, maps: d.CORE_MAP_VIEWS, same: d.CORE_MAP_VIEWS === r.ESSENTIAL_MAPS}));"
        % (json.dumps(str(WEB / "surface-registry.js")), json.dumps(str(WEB / "surface-depth.js")))
    )
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True,
                                    check=True).stdout)
    assert out["same"] is True
    assert set(out["tools"]) == {e["element"] for e in ENTRIES if e["kind"] == "tool" and not e["essentials"]}
    assert set(out["codex"]) == {e["key"] for e in ENTRIES if e["kind"] == "codex" and not e["essentials"]}
    assert set(out["panels"]) == {"world-planet", "btn-toggle-planet"}


def test_the_registry_loads_before_surface_depth():
    assert INDEX.index('src="surface-registry.js"') < INDEX.index('src="surface-depth.js"')


def test_no_world_or_server_code_reads_the_registry():
    """A view of the app, never a kind of world: a saved world is the same
    whatever the registry or a profile says."""
    for folder in ("world", "desktop"):
        for path in (ROOT / folder).rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            assert "surface-registry" not in text and "AtlasSurfaceRegistry" not in text, path
    for path in [ROOT / "studio.py", *(ROOT / "studio_routes").glob("*.py")]:
        if path.exists():
            assert "surface-registry" not in path.read_text(encoding="utf-8", errors="ignore"), path


def test_every_registry_label_is_translated_in_all_interface_languages():
    path = ROOT / "tools" / "localisation" / "messages.tsv"
    with path.open(encoding="utf-8", newline="") as file:
        rows = {row["English"]: row for row in csv.DictReader(file, delimiter="\t")}
    missing = {(entry["label"], language) for entry in ENTRIES
               for language in ("de", "fr", "es", "pt", "pl")
               if not rows.get(entry["label"], {}).get(language)}
    assert not missing, sorted(missing)

"""Phase 6.3 — storage breakdown, evictable derived cache, and retention."""

from __future__ import annotations

from app_composition_probe import run_app_section


import json
import os
import shutil
import subprocess
import textwrap
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from studio_routes.registry import dispatch_exact_route, route_inventory
from world import storage
from world.manifest import ensure_manifest, update_manifest
from world.project_backup import export_project_backup


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _world(root: Path, world_id: str = "world_store") -> Path:
    world = root / world_id
    world.mkdir(parents=True)
    ensure_manifest(str(world), world_id=world_id, seed=1,
                    project_status="completed")
    update_manifest(str(world), {"active_revision": "r0001",
                                 "name": "Storeholm"})
    (world / "world_data.npz").write_bytes(b"n" * 4000)
    (world / "world_summary.json").write_text("{}", encoding="utf-8")
    (world / "world_config.json").write_text('{"seed": 1}', encoding="utf-8")
    (world / "01_relief.png").write_bytes(b"p" * 300)
    (world / "world_lore.json").write_text("{}", encoding="utf-8")
    (world / "campaigns.json").write_text("[]", encoding="utf-8")
    (world / "plates").mkdir()
    (world / "plates" / "00-world.png").write_bytes(b"a" * 900)
    (world / "projection_sources").mkdir()
    (world / "projection_sources" / "01_relief.png").write_bytes(b"s" * 200)
    (world / "projection_sources" / "01_relief@2x.png").write_bytes(b"c" * 1200)
    (world / "projection_sources" / "01_relief@2x.png.cache.json").write_text(
        '{"fingerprint": "abc"}', encoding="utf-8")
    (world / "styles").mkdir()
    (world / "styles" / "style_ink.png").write_bytes(b"i" * 700)
    (world / "codex" / "_generated").mkdir(parents=True)
    (world / "codex" / "_generated" / "lands.md").write_text("x" * 50)
    (world / "codex" / "notes.md").write_text("mine", encoding="utf-8")
    (world / "renders").mkdir()
    (world / "renders" / "_preview.png").write_bytes(b"v" * 100)
    (world / "renders" / "full-4096").mkdir()
    (world / "renders" / "full-4096" / "sheet.png").write_bytes(b"r" * 2500)
    (world / "revisions" / "r0001").mkdir(parents=True)
    (world / "revisions" / "r0001" / "world.json").write_text("{}")
    (world / "codex_vault.zip").write_bytes(b"z" * 400)
    cached = world / "projections" / "equal-earth" / "presentation-v6" / "projection_sources"
    cached.mkdir(parents=True)
    (cached / "01_relief.png").write_bytes(b"q" * 300)
    (world / "exports").mkdir()
    (world / "exports" / "hexcrawl-100km.zip").write_bytes(b"h" * 70)
    (world / "project_backup.cartovox").write_bytes(b"b" * 600)
    (world / ".atlas-jobs").mkdir()
    (world / ".atlas-jobs" / "checkpoint.json").write_text("{}")
    (world / "unknown_future_sidecar.json").write_text("{}")
    return world


def test_classification_never_treats_project_or_authored_files_as_cache():
    assert storage.classify_path("world_data.npz") == "canonical"
    assert storage.classify_path("01_relief.png") == "canonical"
    assert storage.classify_path("unknown_future_sidecar.json") == "canonical"
    assert storage.classify_path("projection_sources/01_relief.png") == "canonical"
    assert storage.classify_path("world_lore.json") == "authored"
    assert storage.classify_path("codex/notes.md") == "authored"
    assert storage.classify_path("tester_reports/r1/report.md") == "authored"
    assert storage.classify_path("plates/00-world.png") == "atlas_plates"
    assert storage.classify_path("projection_sources/01_relief@2x.png") == "derived_cache"
    assert storage.classify_path("styles/style_ink.png") == "derived_cache"
    assert storage.classify_path("codex/_generated/lands.md") == "derived_cache"
    assert storage.classify_path(".atlas-jobs/checkpoint.json") == "derived_cache"
    assert storage.classify_path("renders/_preview.png") == "derived_cache"
    assert storage.classify_path("renders/full-4096/sheet.png") == "exports"
    assert storage.classify_path("exports/hexcrawl-100km.zip") == "exports"
    # The vault is packed from codex/ on request; a stored copy is leftover.
    assert storage.classify_path("codex_vault.zip") == "derived_cache"
    assert storage.classify_path(".export-cache/obsidian_vault.zip") == "derived_cache"
    # Sheets warped for the viewer are cache; an exported projection is not.
    assert storage.classify_path(
        "projections/mercator/presentation-v6/01_relief.png") == "derived_cache"
    assert storage.classify_path(
        "projections/equal-earth/presentation/projection_sources/01_relief.png"
    ) == "derived_cache"
    assert storage.classify_path("projections/mercator/01_relief_mercator.png") == "canonical"
    assert storage.classify_path("revisions/r0001/world.json") == "revisions"
    assert storage.classify_path(".migration-backup/x/world.json") == "revisions"
    assert storage.classify_path("project_backup.cartovox") == "backups"


def test_report_breaks_down_worlds_categories_and_owned_folders(tmp_path):
    worlds = tmp_path / "worlds"
    _world(worlds)
    (worlds / ".trash" / "old").mkdir(parents=True)
    (worlds / ".trash" / "old" / "world_data.npz").write_bytes(b"t" * 50)
    report = storage.storage_report(str(worlds), str(tmp_path))
    assert [row["world_id"] for row in report["worlds"]] == ["world_store"]
    world = report["worlds"][0]
    assert world["name"] == "Storeholm"
    categories = world["categories"]
    assert categories["canonical"]["bytes"] == 4000 + 300 + 200 + 2 + 11 + 2 + \
        len((worlds / "world_store" / "world.json").read_bytes())
    assert categories["authored"]["bytes"] == 2 + 2 + 4
    assert categories["atlas_plates"]["bytes"] == 900
    assert categories["derived_cache"]["bytes"] == 1200 + len(
        '{"fingerprint": "abc"}') + 700 + 50 + 100 + 2 + 400 + 300
    assert categories["exports"]["bytes"] == 2500 + 70
    assert categories["backups"]["bytes"] == 600
    assert world["evictable_bytes"] == categories["derived_cache"]["bytes"]
    assert report["owned"]["trash"]["bytes"] == 50
    assert report["owned"]["logs"]["path_exists"] is False
    assert report["cache"]["bytes"] == categories["derived_cache"]["bytes"]
    assert report["policy"]["cache_max_bytes"] == storage.DEFAULT_CACHE_MAX_BYTES
    assert report["disk"]["available"] is True


def test_preview_lists_only_rebuildable_files_and_apply_refuses_stale_plans(
        tmp_path):
    worlds = tmp_path / "worlds"
    world = _world(worlds)
    with pytest.raises(ValueError):
        storage.plan_cleanup(str(worlds), categories=("canonical",))
    with pytest.raises(ValueError):
        storage.plan_cleanup(str(worlds), categories=("authored",))
    plan = storage.plan_cleanup(str(worlds))
    paths = {row["path"] for row in plan["entries"]}
    assert paths == {
        "projection_sources/01_relief@2x.png",
        "projection_sources/01_relief@2x.png.cache.json",
        "styles/style_ink.png", "codex/_generated/lands.md",
        "renders/_preview.png", ".atlas-jobs/checkpoint.json",
        "codex_vault.zip",
        "projections/equal-earth/presentation-v6/projection_sources/01_relief.png",
    }
    assert all(row["rebuildable"] for row in plan["entries"])
    assert all(row["content_key"] for row in plan["entries"])
    assert "rebuilt automatically" in plan["recoverability"]["derived_cache"]
    assert plan["never_removed"] == ["canonical", "authored"]

    # The world changed after the preview: refuse rather than delete unseen.
    (world / "styles" / "style_political.png").write_bytes(b"n" * 10)
    with pytest.raises(ValueError):
        storage.apply_cleanup(plan, str(worlds))
    fresh = storage.plan_cleanup(str(worlds))
    result = storage.apply_cleanup(fresh, str(worlds))
    assert result["removed_files"] == 9
    assert result["failed_files"] == 0
    assert not (world / "styles").exists()
    assert not (world / "projection_sources" / "01_relief@2x.png").exists()
    # Everything that is not cache survives untouched.
    assert (world / "projection_sources" / "01_relief.png").is_file()
    assert (world / "world_data.npz").is_file()
    assert (world / "codex" / "notes.md").is_file()
    assert (world / "renders" / "full-4096" / "sheet.png").is_file()
    assert (world / "plates" / "00-world.png").is_file()
    assert (world / "project_backup.cartovox").is_file()


def test_retention_policy_is_clamped_persisted_and_enforced(tmp_path):
    worlds = tmp_path / "worlds"
    world = _world(worlds)
    policy = storage.write_policy(
        {"cache_max_bytes": 1, "cache_max_age_days": 99999,
         "auto_evict": True}, str(tmp_path))
    assert policy["cache_max_bytes"] == storage.MIN_CACHE_MAX_BYTES
    assert policy["cache_max_age_days"] == storage.MAX_CACHE_MAX_AGE_DAYS
    assert storage.read_policy(str(tmp_path)) == policy
    assert json.loads((tmp_path / "storage-policy.json").read_text())[
        "cache_max_bytes"] == storage.MIN_CACHE_MAX_BYTES

    old = world / "styles" / "style_ink.png"
    stale = time.time() - 400 * storage.DAY_SECONDS
    os.utime(old, (stale, stale))
    storage.write_policy({"cache_max_age_days": 30}, str(tmp_path))
    result = storage.enforce_retention(str(worlds), str(tmp_path))
    assert result["applied"] is True
    assert result["removed_files"] == 1
    assert not old.exists()
    assert (world / "projection_sources" / "01_relief@2x.png").exists()

    storage.write_policy({"auto_evict": False}, str(tmp_path))
    assert storage.enforce_retention(str(worlds), str(tmp_path))["applied"] is False

    # Size budget: everything over the floor goes, least recent first, and
    # canonical files are never candidates no matter how small the budget.
    storage.write_policy({"auto_evict": True, "cache_max_bytes": 64 * 1024 ** 2},
                         str(tmp_path))
    big = world / "projection_sources" / "02_biomes@2x.png"
    big.write_bytes(b"x" * (65 * 1024 ** 2))
    result = storage.enforce_retention(str(worlds), str(tmp_path))
    assert result["removed_files"] >= 1
    assert result["remaining_cache_bytes"] <= 64 * 1024 ** 2
    assert (world / "world_data.npz").is_file()


def test_project_backup_omits_display_cache_unless_asked(tmp_path):
    worlds = tmp_path / "worlds"
    world = _world(worlds)
    archive = export_project_backup(str(world))
    with zipfile.ZipFile(archive) as bundle:
        names = set(bundle.namelist())
        metadata = json.loads(bundle.read("atlas-project.json"))
    assert "project/world_data.npz" in names
    assert "project/codex/notes.md" in names
    assert "project/plates/00-world.png" in names
    assert "project/projection_sources/01_relief.png" in names
    assert "project/projection_sources/01_relief@2x.png" not in names
    assert "project/styles/style_ink.png" not in names
    assert "project/codex/_generated/lands.md" not in names
    assert "project/.atlas-jobs/checkpoint.json" not in names
    assert "project/renders/full-4096/sheet.png" not in names
    assert metadata["includes_display_cache"] is False

    archive = export_project_backup(str(world), include_cache=True)
    with zipfile.ZipFile(archive) as bundle:
        names = set(bundle.namelist())
        metadata = json.loads(bundle.read("atlas-project.json"))
    assert "project/styles/style_ink.png" in names
    assert metadata["includes_display_cache"] is True


def test_a_region_worlds_drawn_map_is_the_authors_and_goes_in_the_project_backup(tmp_path):
    """The coast an author drew or imported for a region is kept nowhere else:
    a backup without it, or a cleaning that takes it, loses their map."""
    world = _world(tmp_path / "worlds")
    region = world / "regions" / "r0123456789"
    (region / "standard" / "step-0").mkdir(parents=True)
    (world / "regions" / ".drawings").mkdir()
    for name in ("region.json", "drawing.npz", "drawing.json", "standard/step-0/0-0.npz",
                 "standard/build.json", "../.drawings/d1.npz"):
        (region / name).write_bytes(b"{}")
    with zipfile.ZipFile(export_project_backup(str(world))) as bundle:
        names = {name for name in bundle.namelist() if "/regions/" in name}
    assert names == {f"project/regions/r0123456789/{name}"
                     for name in ("region.json", "drawing.npz", "drawing.json")}
    assert storage.classify_path("regions/r0123456789/drawing.npz") == "authored"
    assert storage.classify_path("regions/.trash/r0123456789-1/drawing.npz") == "derived_cache"


def test_storage_routes_are_governed_and_preview_gates_cleanup(tmp_path):
    worlds = tmp_path / "worlds"
    _world(worlds)
    patterns = {row["identity"] for row in route_inventory()}
    assert {"GET /api/storage", "GET /api/storage/policy",
            "POST /api/storage/policy", "POST /api/storage/cleanup/preview",
            "POST /api/storage/cleanup"} <= patterns
    with patch("world.paths.worlds_root", lambda: worlds), \
            patch("world.paths.data_root", lambda: tmp_path):
        report = dispatch_exact_route("GET", "/api/storage", query={})
        assert report.body["worlds"][0]["world_id"] == "world_store"
        refused = dispatch_exact_route("POST", "/api/storage/cleanup", body={})
        assert refused.status == 400
        bad = dispatch_exact_route(
            "POST", "/api/storage/cleanup/preview",
            body={"categories": ["canonical"]})
        assert bad.status == 400 and "never" in bad.body["error"]
        preview = dispatch_exact_route(
            "POST", "/api/storage/cleanup/preview", body={})
        assert preview.body["entry_count"] == 8
        stale = dispatch_exact_route(
            "POST", "/api/storage/cleanup",
            body={"plan_token": "nope", "categories": ["derived_cache"]})
        assert stale.status == 409
        done = dispatch_exact_route(
            "POST", "/api/storage/cleanup",
            body={"plan_token": preview.body["plan_token"],
                  "categories": ["derived_cache"]})
        assert done.body["removed_files"] == 8
        saved = dispatch_exact_route(
            "POST", "/api/storage/policy",
            body={"cache_max_bytes": 256 * 1024 ** 2, "auto_evict": False})
        assert saved.body["policy"]["cache_max_bytes"] == 256 * 1024 ** 2
        assert saved.body["policy"]["auto_evict"] is False
        invalid = dispatch_exact_route(
            "POST", "/api/storage/policy", body={"cache_max_bytes": "lots"})
        assert invalid.status == 400
        policy = dispatch_exact_route("GET", "/api/storage/policy")
        assert policy.body["policy"]["auto_evict"] is False


def test_settings_panel_and_module_are_wired():
    index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    # App settings mounts its markup on first open (49e3d7bc).
    settings = (ROOT / "web" / "app-settings.html").read_text(encoding="utf-8")
    architecture = (ROOT / "web" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    panel = settings[settings.index('data-settings-panel="data"'):]
    panel = panel[:panel.index("</section>")]
    for marker in ('id="storage-disclosure"', 'id="btn-storage-preview"',
                   'id="btn-storage-cleanup"', 'id="storage-cache-max-mb"',
                   'id="storage-backups-include-cache"',
                   "Only the rebuildable display cache can be removed"):
        assert marker in panel, marker
    assert index.index('src="formatting.js"') < index.index('src="storage-manager.js"') < index.index('src="app.js"')
    assert 'storage-manager.js' in architecture
    result = run_app_section('library', """
      const calls=[];let config;window.AtlasStorageManager={create:options=>{config=options;return {};}};
      actions.requestConfirmation=options=>{calls.push(['confirm',options]);return false;};
      global.fetch=(...args)=>{calls.push(['request',...args]);return 'response';};
      section.composeStorageManagerDomain();const response=config.request('/api/storage',{method:'GET'});
      const confirmed=await config.requestConfirmation({title:'Remove display cache?'});
      return {calls,response,confirmed,formatting:config.formatting===environment.Formatting,document:config.document===document};
    """)
    assert result == {'calls': [['request', '/api/storage', {'method': 'GET'}],
                              ['confirm', {'title': 'Remove display cache?'}]],
                      'response': 'response', 'confirmed': False, 'formatting': True, 'document': True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_storage_module_previews_before_removing_and_never_sends_project_categories():
    module = (ROOT / "web" / "storage-manager.js").as_posix()
    source = textwrap.dedent(f"""
        const storage = require({json.dumps(module)});
        const calls = [];
        const nodes = new Map();
        function node(id) {{
          if (!nodes.has(id)) {{
            const children = [];
            const element = {{
              id, textContent: '', value: '', checked: false, disabled: false,
              open: true, dataset: {{}}, classList: {{ toggle() {{}} }},
              listeners: {{}},
              addEventListener(event, handler) {{ this.listeners[event] = handler; }},
              removeEventListener() {{}},
              replaceChildren() {{ children.length = 0; }},
              appendChild(child) {{ children.push(child); return child; }},
              append(...items) {{ children.push(...items); }},
              children,
            }};
            nodes.set(id, element);
          }}
          return nodes.get(id);
        }}
        const doc = {{
          getElementById: id => node(id),
          createElement: tag => ({{ tag, textContent: '', className: '', dataset: {{}},
            children: [], appendChild(c) {{ this.children.push(c); }},
            append(...items) {{ this.children.push(...items); }} }}),
        }};
        const responses = {{
          '/api/storage': {{ totals: {{ canonical: {{ bytes: 10, files: 1 }},
              derived_cache: {{ bytes: 5, files: 2 }} }},
            category_order: ['canonical', 'derived_cache'],
            category_labels: {{ canonical: 'Sim', derived_cache: 'Cache' }},
            evictable_categories: ['derived_cache'], owned: {{}}, disk: {{}},
            cache: {{ bytes: 5, over_budget_bytes: 0 }}, policy: {{}},
            library_bytes: 15 }},
          '/api/storage/cleanup/preview': {{ entry_count: 2, total_bytes: 5,
            world_ids: ['w'], categories: ['derived_cache'],
            entries: [{{ world_id: 'w', path: 'styles/style_ink.png', bytes: 5 }}],
            recoverability: {{ derived_cache: 'rebuilt' }}, plan_token: 'tok' }},
          '/api/storage/cleanup': {{ removed_files: 2, removed_bytes: 5 }},
        }};
        const request = async (url, options) => {{
          calls.push([url, options ? JSON.parse(options.body) : null]);
          return {{ ok: true, json: async () => responses[url] }};
        }};
        const answers = [false, true];
        const asked = [];
        const manager = storage.create({{ document: doc, request,
          requestConfirmation: async question => {{ asked.push(question); return answers.shift(); }} }});
        manager.init();
        (async () => {{
          const blocked = await manager.cleanup();
          const report = await manager.load();
          const preview = await manager.preview();
          const declined = await manager.cleanup();
          const declinedStatus = node('storage-status').textContent;
          const result = await manager.cleanup();
          process.stdout.write(JSON.stringify({{
            blocked, declined, declinedStatus, asked, calls,
            rows: storage.summaryRows(report).map(r => r.key),
            token: manager.currentPlan() === null, result,
            status: node('storage-status').textContent,
          }}));
        }})();
    """)
    completed = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["blocked"] is None  # cleanup without a preview is refused
    # Deleting cache files asks first; "no" removes nothing and keeps the plan.
    assert payload["declined"] is None and payload["declinedStatus"] == "Nothing removed."
    assert len(payload["asked"]) == 2
    assert payload["asked"][0]["title"] == "Remove 2 cached display files?"
    assert payload["asked"][0]["confirmLabel"] == "Remove display cache"
    assert payload["rows"] == ["canonical", "derived_cache"]
    urls = [call[0] for call in payload["calls"]]
    assert urls == ["/api/storage", "/api/storage/cleanup/preview",
                    "/api/storage/cleanup", "/api/storage"]
    assert payload["calls"][1][1] == {"categories": ["derived_cache"]}
    assert payload["calls"][2][1]["plan_token"] == "tok"
    assert payload["calls"][2][1]["categories"] == ["derived_cache"]
    assert payload["result"]["removed_files"] == 2
    assert "rebuild" in payload["status"]


def test_the_librarys_retention_runs_beside_its_listing_once_an_hour(monkeypatch):
    """The session's first Library listing waited for retention to classify
    every file of every world before the Library could paint; it now runs
    on its own thread once the server is quiet, at most once an hour."""
    import threading
    ran = threading.Event()
    calls = []

    def enforce(worlds_root, data_root, now=None):
        calls.append((worlds_root, data_root))
        ran.set()

    monkeypatch.setattr(storage, "_LAST_RETENTION_RUN", 0)
    monkeypatch.setattr(storage, "RETENTION_QUIET_SECONDS", 0.0)
    monkeypatch.setattr(storage, "enforce_retention", enforce)
    assert storage.maybe_enforce_retention("worlds", "data", background=True) is None
    assert ran.wait(5)
    assert calls == [("worlds", "data")]
    assert storage.maybe_enforce_retention("worlds", "data", background=True) is None
    assert calls == [("worlds", "data")]


def test_a_world_with_map_folders_is_walked_whole_only_when_they_change(tmp_path):
    """Every world keeps its continents' outlines in continents/, so the
    Library walked each whole world on each listing to total it beside its
    maps. The map folders are still totalled each time; the whole world
    only when they or the folder's fingerprint changed."""
    world = _world(tmp_path)
    (world / "continents" / "1").mkdir(parents=True)
    (world / "continents" / "1" / "continent.json").write_text("{}" * 50)
    walked = sum(path.stat().st_size for path in world.rglob("*") if path.is_file())
    maps, use = storage.library_disk_use(str(world))
    assert maps == {"continents": 100, "regions": 0, "world": walked}
    assert use["bytes"] == walked
    assert storage.library_disk_use(str(world), maps, use) == (maps, use)
    whole = []
    real = storage._directory_size

    def counting(path):
        whole.append(path == str(world))
        return real(path)

    with patch.object(storage, "_directory_size", side_effect=counting):
        storage.library_disk_use(str(world), maps, use)
    assert whole == [False]
    # A deeper change inside a map folder is seen at once, with the world's total.
    (world / "continents" / "1" / "tiles").mkdir()
    (world / "continents" / "1" / "tiles" / "0.png").write_bytes(b"x" * 700)
    again, use_again = storage.library_disk_use(str(world), maps, use)
    assert again["continents"] == 800 and again["world"] == walked + 700 == use_again["bytes"]


def test_a_worlds_size_on_disk_is_cached_by_the_library_until_it_changes(tmp_path):
    """The Library's size sort: the total is walked once, kept in the Library's
    index with a fingerprint of the folder, and walked again only when a file
    in its top two levels changes. The world's own files are never written:
    a listing that rewrote world.json broke every "the source is untouched"
    check (tests/test_rebuild_canon.py)."""
    world = _world(tmp_path)
    manifest_bytes = (world / "world.json").read_bytes()
    walked = sum(path.stat().st_size for path in world.rglob("*") if path.is_file())
    first = storage.world_disk_use(str(world))
    assert first["bytes"] >= walked
    assert (world / "world.json").read_bytes() == manifest_bytes
    with patch.object(storage, "_directory_size", side_effect=AssertionError("walked")):
        assert storage.world_disk_use(str(world), first) == first
    (world / "plates").mkdir(exist_ok=True)
    (world / "plates" / "new.png").write_bytes(b"x" * 5000)
    assert storage.world_disk_use(str(world), first)["bytes"] >= first["bytes"] + 5000

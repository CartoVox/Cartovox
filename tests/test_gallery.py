"""The map gallery lists every drawn sheet across the library, read-only.

A worldbuilder with twenty worlds has twenty Atlas tabs' worth of drawings
and no wall to hang them on. These tests pin what the wall may show: sheets
of committed, openable worlds only; the same records the Atlas tab uses;
newest first; and an honest note when the world was edited or renamed
after a sheet was drawn.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from studio_routes.library import dispatch_library_route
from studio_routes.world_read import dispatch_world_read_route
from world.gallery import build_gallery, stale_since, world_gallery_items
from world.manifest import atomic_write_json, ensure_manifest


ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")


def _png(path: Path, *, size=(64, 32), mtime: float | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (200, 180, 140)).save(path, "PNG")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def _world(root: Path, world_id: str, *, name: str, seed: int,
           revisions: list[dict], ready: bool = True) -> Path:
    world = root / world_id
    world.mkdir()
    atomic_write_json(str(world / "world_config.json"),
                      {"seed": seed, "width": 720, "height": 360})
    ensure_manifest(str(world), world_id=world_id, seed=seed, name=name,
                    project_status="completed" if ready else "generating")
    manifest = json.loads((world / "world.json").read_text(encoding="utf-8"))
    manifest["revisions"] = revisions
    manifest["active_revision"] = revisions[-1]["id"] if (ready and revisions) else None
    if not ready:
        manifest["project_status"] = "generating"
    atomic_write_json(str(world / "world.json"), manifest)
    return world


def _library(root: Path) -> tuple[Path, Path, Path]:
    now = time.time()
    drawn = now - 3600
    # Hanahara: drawn an hour ago, then sculpted twenty minutes ago.
    hanahara = _world(root, "world_aaa", name="Hanahara", seed=11, revisions=[
        {"id": "r0001", "kind": "generation", "label": "Initial generation",
         "created_at": int(drawn + 5)},
        {"id": "r0002", "kind": "sculpt", "label": "Terrain sculpt",
         "created_at": int(now - 1200)},
    ])
    _png(hanahara / "plates" / "00-world.png", mtime=drawn)
    _png(hanahara / "plates" / "00-world-unlabelled.png", mtime=drawn)
    _png(hanahara / "plates" / "01-karesato.png", mtime=drawn)
    _png(hanahara / "styles" / "style_tolkien.png", mtime=drawn)
    _png(hanahara / "city_plans" / "01-tonoshima.png", mtime=now - 60)
    atomic_write_json(str(hanahara / "world_summary.json"), {
        "city_plans": [{"file": "01-tonoshima.png", "name": "Tonoshima",
                        "role": "capital", "realm": "Satokoku"}],
    })
    # Vesper: drawn just now, never edited.
    vesper = _world(root, "world_bbb", name="Vesper", seed=22, revisions=[
        {"id": "r0001", "kind": "generation", "label": "Initial generation",
         "created_at": int(now + 3)},
    ])
    _png(vesper / "plates" / "00-world.png", mtime=now)
    _png(vesper / "styles" / "style_ink.png", mtime=now)
    # Still generating: never shown, whatever is on disk.
    building = _world(root, "world_ccc", name="Unfinished", seed=33,
                      revisions=[], ready=False)
    _png(building / "plates" / "00-world.png", mtime=now)
    return hanahara, vesper, building


def _gallery(root: Path) -> dict:
    with patch("world.paths.worlds_root", lambda: root):
        response = dispatch_library_route(
            "GET", "/api/gallery", query={}, worlds_root=str(root), context={})
    assert response is not None and response.status == 200
    return response.body


def test_the_gallery_lists_every_sheet_of_every_openable_world(tmp_path):
    _library(tmp_path)
    body = _gallery(tmp_path)
    assert body["schema_version"] == 1
    # The rows keep the library's order (last updated first), and both worlds
    # here are written within a second or two of each other, so only which
    # worlds are listed is pinned.
    assert sorted(row["id"] for row in body["worlds"]) == ["world_aaa", "world_bbb"]
    assert body["counts"] == {
        "worlds": 2, "items": 7,
        "by_kind": {"world": 3, "continent": 1, "city": 1, "style": 2}}
    by_world = {row["id"]: row for row in body["worlds"]}
    assert by_world["world_aaa"]["item_count"] == 5
    assert by_world["world_aaa"]["name"] == "Hanahara"
    assert all(row["world_id"] != "world_ccc" for row in body["items"])


def test_items_carry_the_atlas_tab_records_and_a_preview_for_each_kind(tmp_path):
    _library(tmp_path)
    items = {(row["world_id"], row["file"]): row for row in _gallery(tmp_path)["items"]}
    world = items[("world_aaa", "00-world.png")]
    assert world["kind"] == "world" and world["variant"] == "named"
    assert world["title"] == "Illustrated world"
    assert world["url"].startswith("/api/worlds/world_aaa/file/plates/00-world.png?rev=")
    assert world["preview_url"].startswith("/api/worlds/world_aaa/plate-preview/plates/00-world.png?rev=")
    unlabelled = items[("world_aaa", "00-world-unlabelled.png")]
    assert unlabelled["variant"] == "unlabelled"
    assert unlabelled["sheet"] == world["sheet"], "variants share one sheet"
    continent = items[("world_aaa", "01-karesato.png")]
    assert continent["kind"] == "continent" and continent["title"] == "Karesato"
    city = items[("world_aaa", "01-tonoshima.png")]
    assert city["kind"] == "city" and city["title"] == "Tonoshima — city plan"
    assert city["preview_url"].endswith("/plate-preview/city_plans/01-tonoshima.png")
    style = items[("world_aaa", "style_tolkien.png")]
    assert style["kind"] == "style" and style["title"] == "Tolkien sepia", "the display name, not the file key"
    assert style["url"] == "/api/worlds/world_aaa/styles/tolkien"
    assert style["preview_url"] == "/api/worlds/world_aaa/plate-preview/styles/style_tolkien.png"
    for row in items.values():
        assert row["world_name"] in {"Hanahara", "Vesper"}
        assert row["seed"] in {11, 22} and row["revision"]
        assert row["drawn_at"] > 0


def test_sheets_drawn_before_an_edit_say_so_and_newer_ones_do_not(tmp_path):
    _library(tmp_path)
    items = {(row["world_id"], row["file"]): row for row in _gallery(tmp_path)["items"]}
    stale = items[("world_aaa", "00-world.png")]["stale"]
    assert stale["revision"] == "r0002" and stale["kind"] == "sculpt"
    assert stale["reason"] == "the terrain was edited"
    # Drawn after the sculpt: current.
    assert items[("world_aaa", "01-tonoshima.png")]["stale"] is None
    # A generation revision is the sheet's own birth, never staleness.
    assert items[("world_bbb", "00-world.png")]["stale"] is None


def test_the_gallery_is_newest_first(tmp_path):
    _library(tmp_path)
    rows = _gallery(tmp_path)["items"]
    stamps = [row["drawn_at"] for row in rows]
    assert stamps == sorted(stamps, reverse=True)
    assert rows[0]["world_id"] == "world_bbb" or rows[0]["file"] == "01-tonoshima.png"


def test_stale_since_ignores_notes_favourites_and_earlier_revisions():
    drawn = 1_000_000
    assert stale_since(drawn, []) is None
    assert stale_since(drawn, [
        {"id": "r0001", "kind": "generation", "created_at": drawn + 4}]) is None
    assert stale_since(drawn, [
        {"id": "r0002", "kind": "sculpt", "created_at": drawn - 100}]) is None
    later = stale_since(drawn, [
        {"id": "r0002", "kind": "name_choice", "label": "Locked Ys",
         "created_at": drawn + 50},
        {"id": "r0003", "kind": "canon_edit", "created_at": drawn + 900},
        "not a revision",
    ])
    assert later["revision"] == "r0003" and later["reason"] == "the canon was edited"


def test_a_world_without_sheets_is_left_out_and_nothing_is_drawn(tmp_path):
    empty = _world(tmp_path, "world_ddd", name="Bare", seed=44, revisions=[
        {"id": "r0001", "kind": "generation", "created_at": 1}])
    body = build_gallery(
        [{"id": "world_ddd", "name": "Bare", "ready": True}], str(tmp_path),
        lambda _id, _dir: {"plates": [], "styles": []})
    assert body["worlds"] == [] and body["items"] == []
    assert not any(name.endswith(".png") for name in os.listdir(empty))


def test_the_style_preview_is_built_once_under_the_rebuildable_cache(tmp_path):
    hanahara, _vesper, _building = _library(tmp_path)
    with patch("world.paths.worlds_root", lambda: tmp_path):
        response = dispatch_world_read_route(
            "/api/worlds/world_aaa/plate-preview/styles/style_tolkien.png",
            query={}, worlds_root=str(tmp_path))
    assert response is not None
    preview = hanahara / "previews" / "styles" / "style_tolkien.jpg"
    assert preview.is_file()
    from world.storage import classify_path
    assert classify_path("previews/styles/style_tolkien.jpg") == "derived_cache"
    with patch("world.paths.worlds_root", lambda: tmp_path):
        refused = dispatch_world_read_route(
            "/api/worlds/world_aaa/plate-preview/codex/anything.png",
            query={}, worlds_root=str(tmp_path))
    assert refused.status == 400


def test_a_sheet_still_being_written_is_neither_listed_nor_previewed(tmp_path):
    """A city plan is drawn to a ".plan-*.png" beside it and renamed into
    place when whole. The listing showed that half-written file, and its
    preview answered 500."""
    from studio_routes.world_map_reads import world_plate_records
    hanahara, _vesper, _building = _library(tmp_path)
    for folder, name in (("city_plans", ".plan-k2j3.png"), ("plates", ".tmp-k2j3.png"),
                         ("styles", ".tmp-k2j3.png")):
        (hanahara / folder / name).write_bytes(b"\x89PNG\r\n\x1a\n")  # cut short
    records = world_plate_records("world_aaa", str(hanahara))
    files = [row["file"] for row in records["plates"] + records["styles"]]
    assert "01-tonoshima.png" in files and "style_tolkien.png" in files
    assert not [name for name in files if name.startswith(".")]
    with patch("world.paths.worlds_root", lambda: tmp_path):
        response = dispatch_world_read_route(
            "/api/worlds/world_aaa/plate-preview/city_plans/.plan-k2j3.png",
            query={}, worlds_root=str(tmp_path))
    assert response.status == 404


def test_one_sheets_preview_asked_for_twice_at_once_is_built_for_both(tmp_path, monkeypatch):
    """Both builders saved to one fixed "<preview>.tmp"; the second rename
    found it already moved and the preview answered 500."""
    import threading
    hanahara, _vesper, _building = _library(tmp_path)
    barrier = threading.Barrier(2, timeout=10)
    original = Image.Image.save

    def both_saved(self, fp, format=None, **params):
        original(self, fp, format, **params)
        if format == "JPEG":
            try:
                barrier.wait()  # each preview is on disk before either is renamed
            except threading.BrokenBarrierError:
                pass

    monkeypatch.setattr(Image.Image, "save", both_saved)
    responses = []

    def preview():
        responses.append(dispatch_world_read_route(
            "/api/worlds/world_aaa/plate-preview/city_plans/01-tonoshima.png",
            query={}, worlds_root=str(tmp_path)))

    with patch("world.paths.worlds_root", lambda: tmp_path):
        threads = [threading.Thread(target=preview) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert [response.status for response in responses] == [200, 200]
    folder = hanahara / "previews" / "city_plans"
    assert sorted(os.listdir(folder)) == ["01-tonoshima.jpg"]


def test_the_gallery_route_is_governed_and_owned():
    from world.endpoint_contract import endpoint_contracts

    rows = {row["id"]: row for row in endpoint_contracts()}
    assert rows["GET /api/gallery"]["owner"]["service"] == "world.gallery"
    assert rows["GET /api/gallery"]["side_effect"] != "local-project-mutation"


def test_the_dashboard_reaches_the_gallery_from_the_library():
    assert '<section id="tab-gallery" class="tab-view">' in INDEX
    assert 'id="btn-open-gallery"' in INDEX
    assert 'id="btn-gallery-back"' in INDEX
    assert 'id="gallery-grid"' in INDEX
    assert '<dialog id="gallery-lightbox"' in INDEX
    assert '<script src="gallery.js" defer></script>' in INDEX
    assert INDEX.index('<script src="gallery.js"') < INDEX.index('<script src="app.js"')
    assert '<link rel="stylesheet" href="gallery.css">' in INDEX
    shell = (ROOT / "web" / "dashboard-shell.js").read_text(encoding="utf-8")
    assert "tabId === 'gallery' ? 'home'" in shell
    navigation = (ROOT / "web" / "workspace-navigation.js").read_text(encoding="utf-8")
    assert "if (tabId === 'gallery')" in navigation


def test_gallery_items_carry_world_shape_for_disc_flat_region_and_globe(tmp_path):
    records = {"plates": [{"kind": "world", "file": "00-world.png", "title": "World"}]}
    cases = [
        ("w_globe", {}, "globe"),
        ("w_disc", {"region_world": {"shape": "disc", "disc": {"diameter_km": 2000}}}, "disc"),
        ("w_region", {"region_world": {"region": "r1"}}, "region"),
        ("w_flat", {"flat_world": {"sheet_km": [6000, 4000]}}, "flat"),
    ]
    for world_id, extra, expected in cases:
        wdir = _world(tmp_path, world_id, name=world_id, seed=7, revisions=[])
        _png(wdir / "plates" / "00-world.png", size=(64, 64))
        items = world_gallery_items({"id": world_id, "name": world_id, "seed": 7, **extra}, str(wdir), records)
        assert items and items[0]["world_shape"] == expected, (world_id, items)


def test_a_disc_region_or_flat_world_shows_its_own_whole_map_first(tmp_path):
    """Audit (2026-11-25): a disc world's shelf listed only its city plans.
    A disc, region or flat world's own map is its first sheet, shown whole;
    a region world whose region has no picture yet, and a globe, add none."""
    from world.region_worlds import card_paths
    city = {"plates": [{"kind": "city", "file": "harbour.png", "title": "Harbour"}]}
    disc_dir = _world(tmp_path, "w_disc", name="Disc", seed=7, revisions=[])
    _png(disc_dir / "city_plans" / "harbour.png")
    _png(Path(card_paths(str(disc_dir), "r0123456789")[0]), size=(64, 64))
    disc = world_gallery_items({"id": "w_disc", "name": "Disc", "region_world": {
        "shape": "disc", "disc": {"diameter_km": 2000}, "region": "r0123456789",
        "picture": "/api/worlds/w_disc/region-world/picture"}}, str(disc_dir), city)
    own = disc[0]
    assert own["own_map"] and own["kind"] == "world" and own["world_shape"] == "disc"
    assert own["preview_url"] == "/api/worlds/w_disc/region-world/picture"
    assert own["url"] == "/api/worlds/w_disc/title-picture?size=1600"
    assert own["drawn_at"] > 0 and own["stale"] is None
    assert own["title"] == "Whole map" and own["i18n"]["title"]
    assert [row["kind"] for row in disc] == ["world", "city"]

    region_dir = _world(tmp_path, "w_region", name="Region", seed=8, revisions=[])
    unbuilt = world_gallery_items({"id": "w_region", "name": "Region",
                                   "region_world": {"region": "r0123456780"}}, str(region_dir), city)
    assert not any(row.get("own_map") for row in unbuilt)

    flat_dir = _world(tmp_path, "w_flat", name="Flat", seed=9, revisions=[])
    _png(flat_dir / "maps" / "relief.png", size=(96, 64))
    flat = world_gallery_items({"id": "w_flat", "name": "Flat", "flat_world": {"sheet_km": [6000, 4000]}},
                               str(flat_dir), {"plates": []})
    assert len(flat) == 1 and flat[0]["own_map"] and flat[0]["world_shape"] == "flat"
    assert flat[0]["preview_url"] == "/api/worlds/w_flat/file/maps/relief.png"

    globe_dir = _world(tmp_path, "w_globe", name="Globe", seed=10, revisions=[])
    assert world_gallery_items({"id": "w_globe", "name": "Globe"}, str(globe_dir), city)[0]["kind"] == "city"
    # The whole map leads its world's shelf over any plate.
    body = build_gallery([{"id": "w_disc", "name": "Disc", "ready": True, "region_world": {
        "shape": "disc", "region": "r0123456789", "picture": "/api/worlds/w_disc/region-world/picture"}}],
        str(tmp_path), lambda _id, _dir: city)
    assert body["counts"]["by_kind"] == {"world": 1, "city": 1}

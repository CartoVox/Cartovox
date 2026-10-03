"""What a world keeps on disk: no second vault, and caches counted as caches."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

from PIL import Image

from world import storage
from world.codex import build_codex_vault, pack_codex_vault
from world.map_catalog import build_map_catalog
from world.presentation import projected_cache_path


def _png(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (4, 2), "tan").save(path)


def _lore() -> dict:
    return {"world_name": "Footprint", "realms": [], "cultures": [],
            "places_of_power": [], "cities": []}


def test_a_build_keeps_the_vault_folder_and_retires_the_stored_zip(tmp_path):
    (tmp_path / "codex_vault.zip").write_bytes(b"left by an older build")
    vault = build_codex_vault(str(tmp_path), _lore(), {})
    assert vault == str(tmp_path / "codex")
    assert (tmp_path / "codex" / "_generated").is_dir()
    assert not (tmp_path / "codex_vault.zip").exists()


def test_a_pack_redraws_generated_pages_the_cleaner_removed(tmp_path):
    build_codex_vault(str(tmp_path), _lore(), {})
    (tmp_path / "world_summary.json").write_text("{}", encoding="utf-8")
    generated = sorted(p.relative_to(tmp_path).as_posix()
                       for p in (tmp_path / "codex" / "_generated").rglob("*.md"))
    assert generated
    assert all(entry.rebuildable for entry in storage.scan_world(str(tmp_path))
               if entry.relative.startswith("codex/_generated/"))
    shutil.rmtree(tmp_path / "codex" / "_generated")
    with zipfile.ZipFile(pack_codex_vault(str(tmp_path))) as archive:
        names = set(archive.namelist())
    assert {"Compendium/" + name[len("codex/"):] for name in generated} <= names


def test_two_packs_of_one_folder_list_the_same_pages_in_the_same_order(tmp_path):
    build_codex_vault(str(tmp_path), _lore(), {})
    (tmp_path / "codex" / "b.md").write_text("b", encoding="utf-8")
    (tmp_path / "codex" / "a.md").write_text("a", encoding="utf-8")
    first = pack_codex_vault(str(tmp_path), str(tmp_path / "one.zip"))
    second = pack_codex_vault(str(tmp_path), str(tmp_path / "two.zip"))
    with zipfile.ZipFile(first) as one, zipfile.ZipFile(second) as two:
        assert one.namelist() == two.namelist()
        names = one.namelist()
        assert names.index("Compendium/a.md") < names.index("Compendium/b.md")


def test_projection_cache_is_rebuildable_and_stays_out_of_backups(tmp_path):
    cached = Path(projected_cache_path(str(tmp_path), "01_relief.png", "equal-earth"))
    _png(cached)
    relative = cached.relative_to(tmp_path).as_posix()
    assert relative.startswith("projections/equal-earth/presentation-v")
    assert storage.classify_path(relative) == "derived_cache"
    assert storage.backup_excludes(relative)
    exported = "projections/mercator/01_relief_mercator.png"
    assert not storage.backup_excludes(exported)


def test_the_maps_list_shows_exported_projections_but_not_the_viewers_cache(tmp_path):
    _png(tmp_path / "projections" / "mercator" / "01_relief_mercator.png")
    _png(Path(projected_cache_path(str(tmp_path), "projection_sources/01_relief.png",
                                   "equal-earth")))
    _png(tmp_path / "projections" / "robinson" / "presentation" / "01_relief.png")
    catalog = build_map_catalog("footprint", str(tmp_path))
    # A saved file's address carries its revision (`?rev=`); the path is the point.
    shown = [view["url"].split("?")[0] for view in catalog["views"]
             if view.get("group") == "projections"]
    assert shown == ["/api/worlds/footprint/file/projections/mercator/01_relief_mercator.png"]
    json.dumps(catalog)

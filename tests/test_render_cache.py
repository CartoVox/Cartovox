"""A second look at a map view must not draw it again.

Tester report (Delta V4+): "it says that it should not take long when you
switch map views after the first time, but it doesn't actually save it ...
it seems to be a long load every time". Measured on a 1440x720 world: every
visit re-requested and re-decoded the picture, a projected data map was
warped again on every request (1-2.5 s each), and a change of look or
projection threw away every kept drawing because the keys were the save
time of presentation.json.
"""
from __future__ import annotations

import os
import json
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.test_dynamic_maps import _saved_world
from world import render_cache
from world.presentation import (appearance_revision, parse_look_token,
                                save_presentation)


@pytest.fixture
def world(tmp_path):
    folder = tmp_path / "world_cache"
    folder.mkdir()
    _saved_world(str(folder))
    render_cache.MEMORY.clear()
    yield folder
    render_cache.MEMORY.clear()


def _catalog_query(world_dir, view_id):
    from world.map_catalog import build_map_catalog
    catalog = build_map_catalog("world_cache", str(world_dir))
    view = next(row for row in catalog["views"] if row["id"] == view_id)
    url = view["url"]  # what the viewer asks for: endpoint plus the look
    return urlsplit(url), parse_qs(urlsplit(url).query)


# -- the store ---------------------------------------------------------------

def test_memory_is_bounded_by_bytes_and_forgets_the_oldest():
    lru = render_cache.ByteLRU(100)
    lru.put(("w", "a"), b"x" * 20)
    lru.put(("w", "b"), b"x" * 20)
    assert lru.get(("w", "a"))          # a is now the most recent
    lru.put(("w", "c"), b"x" * 20)
    lru.put(("w", "d"), b"x" * 20)
    lru.put(("w", "e"), b"x" * 20)
    lru.put(("w", "f"), b"x" * 20)
    assert lru.total_bytes <= 100
    assert lru.get(("w", "b")) is None and lru.get(("w", "a")) is not None
    # One picture larger than a quarter of the budget never empties it.
    assert lru.put(("w", "huge"), b"x" * 30) is False
    assert lru.get(("w", "huge")) is None


def test_kept_pictures_survive_a_restart_on_disk_and_prune_oldest_first(world):
    key = render_cache.key("probe", 1)
    render_cache.store(str(world), key, b"picture")
    render_cache.MEMORY.clear()                      # a new process
    assert render_cache.lookup(str(world), key) == b"picture"
    for index in range(4):
        render_cache.store(str(world), render_cache.key("probe", 2, index), b"y" * 100)
    render_cache.prune(str(world), max_bytes=250)
    assert render_cache.disk_bytes(str(world)) <= 250
    assert render_cache.clear(str(world))["removed_files"] >= 1
    assert render_cache.disk_bytes(str(world)) == 0


def test_the_kept_pictures_are_display_cache_not_project_state():
    from world.storage import backup_excludes, classify_path
    assert classify_path(".render-cache/abc.png") == "derived_cache"
    assert backup_excludes(".render-cache/abc.png")


# -- what invalidates a drawing ----------------------------------------------

def test_a_dynamic_map_is_drawn_once_per_look_whatever_the_projection(world):
    from world import dynamic_maps
    calls = []
    real = dynamic_maps._render

    def counting(*args, **kwargs):
        calls.append(kwargs["map_style"])
        return real(*args, **kwargs)

    with patch.object(dynamic_maps, "_render", counting):
        first = dynamic_maps.render_dynamic_map(str(world), "biomes")
        save_presentation(str(world), {"projection": "robinson"})
        assert dynamic_maps.render_dynamic_map(str(world), "biomes") == first
        assert len(calls) == 1          # a projection is not a new drawing
        save_presentation(str(world), {"map_style": "tropical"})
        tropical = dynamic_maps.render_dynamic_map(str(world), "biomes")
        save_presentation(str(world), {"map_style": "natural"})
        assert dynamic_maps.render_dynamic_map(str(world), "biomes") == first
        assert calls == ["natural", "tropical"]
        assert tropical != first
        render_cache.MEMORY.clear()     # the disk copy outlives the process
        assert dynamic_maps.render_dynamic_map(str(world), "biomes") == first
        assert len(calls) == 2


def test_a_changed_world_is_drawn_again(world):
    from world import dynamic_maps
    before = dynamic_maps.render_dynamic_map(str(world), "biomes")
    revision = render_cache.view_revision(str(world), "biomes")
    summary = world / "world_summary.json"
    changed = json.loads(summary.read_text())
    changed['names'] = {'world': 'Changed canonical world name'}
    summary.write_text(json.dumps(changed))
    os.utime(summary, ns=(1, 1))
    assert render_cache.view_revision(str(world), "biomes") != revision
    with patch.object(dynamic_maps, "_render", return_value=b"redrawn") as render:
        assert dynamic_maps.render_dynamic_map(str(world), "biomes") == b"redrawn"
    render.assert_called_once()
    assert before != b"redrawn"


def test_a_return_to_a_look_restores_the_relief_instead_of_painting_it(world):
    from world import upsample
    save_presentation(str(world), {"map_style": "natural"})
    natural = Path(upsample.render_scaled_source(str(world), "relief", 1)).read_bytes()
    natural_key = upsample.scaled_source_cache_key(str(world), "relief", 1)
    save_presentation(str(world), {"map_style": "tropical"})
    upsample.render_scaled_source(str(world), "relief", 1)
    save_presentation(str(world), {"projection": "robinson", "map_style": "natural"})
    # Same look, new projection: the same key as before.
    assert upsample.scaled_source_cache_key(str(world), "relief", 1) == natural_key
    with patch("world.render.render_relief", side_effect=AssertionError("painted again")):
        restored = upsample.render_scaled_source(str(world), "relief", 1)
    assert Path(restored).read_bytes() == natural


# -- addresses and headers ---------------------------------------------------

def test_the_look_token_names_the_look_and_reads_back(world):
    save_presentation(str(world), {"map_style": "tints_fine", "shallows": "flat"})
    assert parse_look_token(appearance_revision(str(world))) == ("tints_fine", "flat", True)
    assert parse_look_token("3-natural-glow") == ("natural", "glow", True)
    save_presentation(str(world), {"rivers": False})
    assert appearance_revision(str(world)) == "3-tints_fine-flat-norivers"
    assert parse_look_token(appearance_revision(str(world))) == ("tints_fine", "flat", False)
    for stale in ("2-natural-glow", "3-nonsense-glow", "3-1790484141045406122", "", None):
        assert parse_look_token(stale) is None


def test_a_current_address_may_be_kept_by_the_browser_for_good(world):
    from studio_routes.world_map_reads import get_dynamic_map
    _parts, query = _catalog_query(world, "biomes")
    assert query["rev"] and query["appearance_revision"] == ["3-natural-glow"]
    response = get_dynamic_map("world_cache", str(world), query, {})
    assert response.status == 200
    assert response.cache_control == render_cache.IMMUTABLE
    assert response.etag.startswith('"cv-')
    # An address from before the world changed is asked about every time.
    stale = {**query, "rev": ["0000000000000000"]}
    assert get_dynamic_map("world_cache", str(world), stale, {}).cache_control \
        == render_cache.REVALIDATE
    # As is one with no look in it.
    bare = {key: value for key, value in query.items() if key != "appearance_revision"}
    assert get_dynamic_map("world_cache", str(world), bare, {}).cache_control \
        == render_cache.REVALIDATE


def test_a_view_an_author_edits_in_place_gets_no_permanent_address(world):
    assert render_cache.is_volatile("faiths")
    assert render_cache.is_volatile("tropical_cyclones")
    assert not render_cache.is_volatile("biomes")
    from world.map_catalog import _with_picture_revision
    url = "/api/worlds/w/dynamic-map?view=faiths&appearance_revision=2-natural-glow"
    assert "rev=" not in _with_picture_revision(url, str(world), {})


def test_a_projected_map_is_warped_once(world):
    from studio_routes import world_map_reads as world_read
    from world import presentation
    save_presentation(str(world), {"projection": "robinson"})
    _parts, query = _catalog_query(world, "biomes")
    assert query["projection"] == ["robinson"]
    real = presentation.project_png_bytes
    with patch.object(presentation, "project_png_bytes", side_effect=real) as warp:
        first = world_read.get_dynamic_map("world_cache", str(world), query, {})
        second = world_read.get_dynamic_map("world_cache", str(world), query, {})
        render_cache.MEMORY.clear()
        third = world_read.get_dynamic_map("world_cache", str(world), query, {})
    assert warp.call_count == 1
    assert first.body == second.body == third.body
    assert first.etag == second.etag
    assert second.cache_control == render_cache.IMMUTABLE


def test_an_address_for_a_look_since_left_is_still_answered_with_that_look(world):
    from studio_routes import world_map_reads as world_read
    save_presentation(str(world), {"projection": "robinson", "map_style": "natural"})
    _parts, natural_query = _catalog_query(world, "biomes")
    natural = world_read.get_dynamic_map("world_cache", str(world), natural_query, {}).body
    save_presentation(str(world), {"map_style": "tropical"})
    again = world_read.get_dynamic_map("world_cache", str(world), natural_query, {})
    assert again.body == natural


def test_a_saved_file_with_its_revision_is_permanent_until_it_changes(world):
    from studio_routes.world_map_reads import get_world_file
    from PIL import Image
    Image.new("RGB", (24, 12), "red").save(world / "04_tectonics.png")
    revision = render_cache.file_revision(str(world / "04_tectonics.png"))
    current = get_world_file("w", str(world), {"rev": [revision]}, {"path": "04_tectonics.png"})
    assert current.cache_control == render_cache.IMMUTABLE
    Image.new("RGB", (24, 12), "blue").save(world / "04_tectonics.png")
    os.utime(world / "04_tectonics.png", ns=(5, 5))
    changed = get_world_file("w", str(world), {"rev": [revision]}, {"path": "04_tectonics.png"})
    assert changed.cache_control == render_cache.REVALIDATE


def test_app_version_change_cannot_reuse_disk_pictures(world, monkeypatch):
    import world as package
    render_cache.app_revision.cache_clear()
    first = render_cache.key('version-probe')
    render_cache.store(str(world), first, b'old picture')
    render_cache.MEMORY.clear()
    monkeypatch.setattr(package, '__version__', 'next-release')
    render_cache.app_revision.cache_clear()
    try:
        second = render_cache.key('version-probe')
        assert second != first
        assert render_cache.lookup(str(world), second) is None
    finally:
        render_cache.app_revision.cache_clear()


def test_pending_lock_reference_is_retained_until_every_user_releases(world):
    first = render_cache._lock_for(str(world), 'pending')
    waiter = render_cache._lock_for(str(world), 'pending')
    assert waiter is first
    # The waiter already has its reference but has not yet entered the lock.
    render_cache._release_lock(str(world), 'pending')
    third = render_cache._lock_for(str(world), 'pending')
    try:
        assert third is waiter
    finally:
        render_cache._release_lock(str(world), 'pending')
        render_cache._release_lock(str(world), 'pending')
    assert (os.path.realpath(world), 'pending') not in render_cache._LOCKS


def test_source_renderer_change_invalidates_keys_without_version_bump(tmp_path, monkeypatch):
    fake = tmp_path / 'world'
    fake.mkdir()
    module = fake / 'render_cache.py'
    module.write_text('first rendering rule')
    monkeypatch.setattr(render_cache, '__file__', str(module))
    for cache in (render_cache.app_revision, render_cache.renderer_source_hash):
        cache.cache_clear()
    try:
        first = render_cache.key('source-probe')
        module.write_text('a corrected rendering rule')
        # Restart the app: loaded code and its source identity are captured anew.
        for cache in (render_cache.app_revision, render_cache.renderer_source_hash):
            cache.cache_clear()
        assert render_cache.key('source-probe') != first
    finally:
        for cache in (render_cache.app_revision, render_cache.renderer_source_hash):
            cache.cache_clear()


def test_cartography_revision_invalidates_frozen_pictures_at_the_same_app_version(monkeypatch):
    from world import cartography
    monkeypatch.setattr(render_cache.sys, 'frozen', True, raising=False)
    for cache in (render_cache.app_revision, render_cache.renderer_source_hash):
        cache.cache_clear()
    try:
        before = render_cache.key('painted-ruin-picture')
        monkeypatch.setattr(cartography, 'CARTOGRAPHY_RENDER_VERSION', cartography.CARTOGRAPHY_RENDER_VERSION + 1)
        render_cache.app_revision.cache_clear()
        assert render_cache.key('painted-ruin-picture') != before
    finally:
        for cache in (render_cache.app_revision, render_cache.renderer_source_hash):
            cache.cache_clear()


@pytest.mark.parametrize('view,file', [
    ('landmark_sites','lexicon.json'), ('coastal_landforms','world_brief.json'),
    ('marine_zones','world_features.geojson'), ('languages','lexicon.json'),
    ('maritime_accessibility','world_features.geojson'), ('bronze_age','lexicon.json'),
])
def test_newly_declared_sources_invalidate_their_views(world, view, file):
    before = render_cache.view_revision(str(world), view)
    (world / file).write_text('{"changed":true}')
    assert render_cache.view_revision(str(world), view) != before


@pytest.mark.parametrize('view,file', [
    ('states', 'provinces.json'), ('states', 'provinces.npz'),
    ('counties', 'provinces.json'), ('counties', 'provinces.npz'),
    ('counties', 'divisions.json'), ('counties', 'divisions.npz'),
    ('states', 'lore_overrides.json'), ('counties', 'lore_overrides.json'),
])
def test_political_saved_sources_invalidate_images(world, view, file):
    before = render_cache.view_revision(str(world), view)
    (world / file).write_bytes(b'changed source')
    assert render_cache.view_revision(str(world), view) != before


@pytest.mark.parametrize('view', ['states', 'counties'])
def test_publication_bookkeeping_does_not_invalidate_political_images(world, view):
    before = render_cache.view_revision(str(world), view)
    for phase in ('preparing', 'writing', 'complete'):
        (world / 'publication_state.json').write_text(json.dumps({
            'phase': phase, 'build_id': phase, 'started_at': 42,
        }))
        assert render_cache.view_revision(str(world), view) == before
    assert 'publication_state.json' in render_cache.view_preparation_files(view)
    assert 'publication_state.json' not in render_cache.view_files(view)


def test_county_metadata_does_not_invalidate_state_images(world):
    before = render_cache.view_revision(str(world), 'states')
    (world / 'divisions.json').write_text('{"levels": []}')
    assert render_cache.view_revision(str(world), 'states') == before
    assert 'divisions.json' in render_cache.view_preparation_files('states')
    assert 'divisions.json' not in render_cache.view_files('states')

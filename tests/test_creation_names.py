"""New worlds have recipe-aware names and preserve author-provided names."""
from dataclasses import replace

from world.config import PlanetConfig
from world.creation_names import recipe_key, reserve_generated_name
from world.manifest import ensure_manifest, load_manifest


def test_recipe_names_distinguish_settings_and_source_but_not_output_location():
    cfg = PlanetConfig(seed=42)
    key = recipe_key(cfg)
    assert key == recipe_key(replace(cfg, out_dir='/another/location', palette='parchment'))
    assert key != recipe_key(replace(cfg, target_land_fraction=0.6))
    assert key != recipe_key(replace(cfg, axial_tilt_deg=50))
    assert key != recipe_key(replace(cfg, use_domestication_hearths=True))
    assert key != recipe_key(cfg, brief={'story': {'thesis': 'A drowned world'}})
    assert recipe_key(cfg, terrain_bytes=b'first map') != recipe_key(cfg, terrain_bytes=b'second map')


def test_automatic_duplicate_names_are_reserved_without_renaming_existing_worlds(tmp_path):
    for folder, name in [('first', 'Aeth'), ('second', 'aeth 2'), ('new', 'World 42')]:
        ensure_manifest(str(tmp_path / folder), world_id=folder, seed=42, name=name)
    chosen = reserve_generated_name(str(tmp_path / 'new'), 'Aeth')
    assert chosen == 'Aeth 3'
    assert load_manifest(str(tmp_path / 'new'))['name'] == chosen
    assert load_manifest(str(tmp_path / 'first'))['name'] == 'Aeth'
    assert load_manifest(str(tmp_path / 'second'))['name'] == 'aeth 2'
    assert reserve_generated_name(str(tmp_path / 'new'), 'Aeth') == chosen


def test_the_recipe_key_is_kept_in_the_manifest_for_naming_to_read(tmp_path):
    # update_manifest drops keys it does not know; this one was dropped, so
    # every new world was named as if it had no recipe.
    from world.manifest import update_manifest
    ensure_manifest(str(tmp_path), world_id='w', seed=42, name='World 42')
    key = recipe_key(PlanetConfig(seed=42))
    update_manifest(str(tmp_path), {'creation_name_key': key})
    assert load_manifest(str(tmp_path))['creation_name_key'] == key

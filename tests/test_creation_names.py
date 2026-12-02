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


def test_a_new_setting_left_at_its_default_does_not_rename_every_world():
    # The key of an untouched world, as it was when Discover's worlds were
    # named (Motuira, Ranguiratai). Rings and a second star renamed 22 of
    # 23 of them by joining the key at their defaults; a new PlanetConfig
    # field that changes this belongs in creation_names.LATER_DEFAULTS.
    assert recipe_key(PlanetConfig(seed=42)) == '7b22e706f390d5d90bdfd85f'


def test_rings_and_a_second_star_still_name_their_world_apart():
    cfg = PlanetConfig(seed=42)
    key = recipe_key(cfg)
    assert key != recipe_key(replace(cfg, rings_enabled=True))
    assert key != recipe_key(replace(cfg, star_system='circumbinary'))
    assert key != recipe_key(replace(cfg, ring_colour='#ffffff'))


def test_nondefault_ringworld_and_language_choices_still_distinguish_recipes():
    ring = PlanetConfig(seed=42, world_shape="flat", flat_edge="ring")
    assert recipe_key(ring) != recipe_key(replace(ring, ring_landform="archipelago"))
    assert recipe_key(ring) != recipe_key(replace(ring, generated_languages=False))

"""A setup edit changes only settings its Create choices own."""
import dataclasses

import pytest

from studio_routes.world_setup import _plan, _terrain, apply_setup
from world import disc_worlds, region_worlds, ringworld
from world.brief import normalize_brief
from world.config import PlanetConfig, write_world_config
from world.manifest import ensure_manifest


def test_ring_review_compares_authored_settings_and_resets_omitted_neutral_choices():
    before = {'ring_air_holder': 'terraces', 'ring_wall_wear': 'ancient',
              'ring_edge_treatment': 'shelves', 'ring_keel_thickness_km': 1.75}
    cfg = PlanetConfig(**ringworld.settings(before))
    after = {'ring_air_holder': 'field'}
    changes, _ = _plan({'kind': 'ringworld'}, {'settings': after, 'initial_settings': before},
                       dataclasses.asdict(cfg))
    assert changes == {'ring_air_holder': 'field', 'ring_wall_wear': 'none',
                       'ring_edge_treatment': 'natural', 'ring_keel_thickness_km': 0.0}
    assert _terrain('', 'ringworld', changes) == 'rim'
    assert _terrain('', 'ringworld', {**changes, 'ring_landform': 'engineered'}) == 'regenerate'
    assert _terrain('', 'ringworld', {'ring_light_source': 'orbital'}) == 'keep'


def test_editing_a_planet_preserves_existing_edits_and_advanced_choices():
    source = {'kind': 'planet', 'brief': normalize_brief({'thesis': 'Two seas'}),
              'planet_profile': None, 'overrides': {'global_mean_precip_mm': 701}}
    new = normalize_brief({**source['brief'], 'climate': {'wetness': 'lush'}})
    saved = dataclasses.asdict(PlanetConfig(seed=18, width=180, height=90, max_orogeny_m=7421))
    changes, metadata = _plan(source, {'brief': new}, saved)
    assert {'seed', 'width', 'height', 'max_orogeny_m', 'global_mean_precip_mm'}.isdisjoint(changes)
    assert metadata['brief']['climate']['wetness'] == 'lush'
    assert metadata['brief']['thesis'] == 'Two seas'


def test_disc_removing_a_back_face_releases_its_physics():
    disc = disc_worlds.clean_disc({'faces': 'two', 'light': 'edge', 'unaware': True})
    record = region_worlds.host_record(disc_worlds.region_size(disc), 'standard', '', None, disc=disc)
    cfg = PlanetConfig(**disc_worlds.host_overrides(disc))
    changes, setup = _plan({'kind': 'disc', 'record': record}, {'disc': {'faces': 'one'}},
                           dataclasses.asdict(cfg))
    assert changes['disc_faces'] == 1
    assert changes['continent_contact'] != 'out_of_contact'
    assert setup['region']['disc'].get('faces', 'one') == 'one'


def test_stale_or_wrong_shape_edits_do_not_launch(tmp_path):
    ensure_manifest(str(tmp_path), seed=3)
    write_world_config(str(tmp_path), PlanetConfig(seed=3))
    for revision, kind in [('wrong', 'planet'), ('legacy', 'ringworld')]:
        answer = apply_setup('test', str(tmp_path), {'revision': revision, 'kind': kind}, {})
        assert answer.status == 409


def test_advanced_setup_can_change_a_public_setting_but_keeps_the_grid_and_paths():
    from studio_routes.world_setup import _advanced_edits
    cfg = PlanetConfig(seed=77, width=180, height=90, day_length_hours=21)
    assert _advanced_edits(cfg, {"day_length_hours": "25"}) == {"day_length_hours": 25}
    assert not _advanced_edits(cfg, {"day_length_hours": "21"})
    for field in ("width", "seed", "out_dir", "terrain_heightmap_path"):
        with pytest.raises(ValueError):
            _advanced_edits(cfg, {field: 9})


def test_marks_follow_their_town_across_the_correct_sheet_seam():
    from world.planar_grid import Sheet
    from world.rebuild_follow import Anchors
    def anchors(sheet):
        return Anchors({"cities": {"t2": "t1"}}, {"cities": {"t1": [87, 178]}},
                       {"cities": {"t2": [-88, -177]}}, cell_km=100, radius_km=6371, sheet=sheet)
    assert anchors(Sheet(3600, 1800, True)).follow(-89, -179) == ("move", (-84, -174), ("cities", "t1"))
    assert anchors(Sheet(3600, 1800, False)).follow(-89, -179)[0] == "stay"


def test_saved_mask_and_sampled_coasts_can_keep_their_land():
    cfg = PlanetConfig(flat_outline="mask", flat_mask_path="saved.png")
    changes, _ = _plan({"kind": "flat"},
                       {"settings": {"flat_outline": "mask", "flat_sun": "twin"},
                        "initial_settings": {"flat_outline": "mask", "flat_sun": "circling"}},
                       dataclasses.asdict(cfg))
    assert changes == {"flat_sun": "twin"}
    assert _terrain("", "ringworld", {"ring_globe_land_mode": "adjusted_biomes"},
                    {"ring_globe_land_mode": "adjusted"}) == "keep"


def test_moving_or_resetting_belt_points_rebuilds_the_ground():
    plain = {'ring_globe': 'source', 'flat_height_km': 600}
    bent = {**plain, 'ring_path_offsets': [18.25, 0, 0, 0, 0, 0]}
    for before, after in ((plain, bent), (bent, plain)):
        cfg = PlanetConfig(**ringworld.settings(before))
        changes, _ = _plan({'kind': 'ringworld'}, {'settings': after, 'initial_settings': before},
                           dataclasses.asdict(cfg))
        assert changes == {'ring_path_offsets': after.get('ring_path_offsets', [])}
        assert _terrain('', 'ringworld', changes) == 'regenerate'

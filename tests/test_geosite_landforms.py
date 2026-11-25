"""The landforms read from saved rock, water, climate and ice (world/geosite_landforms.py).

Each test lays out a small synthetic world with one setting -- a hot, wet
limestone upland, a tropical shield block, a dry crystalline plain, a plateau
cut by a river, an ice sheet's bed -- and checks the landform is found there
and named, drawn and listed like every other site.
"""
from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw

from world import geosite_caves, geosite_landforms as forms, geosite_maps, geosite_naming, geosite_specs
from world.geosite_ground import _Ground
from world.surface import BEDROCK_INDEX
from world.tectonics import SUBDUCT

ROWS, COLS = 180, 360
RADIUS = 6100.0


def _world(**fields):
    """A sea world at -3,000 m; ``fields`` fill in the rest."""
    base = {"elevation": np.full((ROWS, COLS), -3000.0),
            "bedrock_id": np.zeros((ROWS, COLS), dtype=np.int16),
            "temp_annual": np.full((ROWS, COLS), 15.0),
            "precip_annual": np.full((ROWS, COLS), 800.0)}
    base.update(fields)
    base["land"] = base["elevation"] > 0.0
    return base


def _box(r0, r1, c0, c1):
    mask = np.zeros((ROWS, COLS), dtype=bool)
    mask[r0:r1, c0:c1] = True
    return mask


def _kinds(rows):
    return [row["kind"] for row in rows]


def _ground(fields):
    return _Ground(fields, radius_km=RADIUS)


# ------------------------------------------------------------------ the karst

def _limestone(temp, precip, water_depth):
    box = _box(100, 118, 110, 135)
    elevation = np.where(box, 20.0, -3000.0)
    bedrock = np.where(box, BEDROCK_INDEX["carbonate_platform"], 0).astype(np.int16)
    return _world(elevation=elevation, bedrock_id=bedrock,
                  temp_annual=np.full((ROWS, COLS), float(temp)),
                  precip_annual=np.full((ROWS, COLS), float(precip)),
                  depth_to_water_m=np.full((ROWS, COLS), float(water_depth)))


def test_warm_wet_limestone_with_water_close_below_holds_cenotes_not_dry_sinkholes():
    rows = geosite_caves.caves(_ground(_limestone(25.0, 1600.0, 4.0)), 7, [])
    assert "cenote" in _kinds(rows)
    assert "sinkholes" not in _kinds(rows)
    cenote = next(row for row in rows if row["kind"] == "cenote")
    assert cenote["depth_to_water_m"] < 10.0 and 100 <= cenote["row"] < 118


def test_cool_limestone_keeps_its_sinkholes_dry():
    rows = geosite_caves.caves(_ground(_limestone(12.0, 1000.0, 20.0)), 7, [])
    assert "sinkholes" in _kinds(rows)
    assert "cenote" not in _kinds(rows)


def test_hot_very_wet_limestone_uplands_stand_in_towers():
    box = _box(60, 80, 100, 130)
    rows_, cols_ = np.mgrid[:ROWS, :COLS]
    elevation = np.where(box, 300.0 + 600.0 * ((rows_ + cols_) % 3 == 0), -3000.0)
    bedrock = np.where(box, BEDROCK_INDEX["carbonate_platform"], 0).astype(np.int16)
    g = _ground(_world(elevation=elevation, bedrock_id=bedrock,
                       temp_annual=np.full((ROWS, COLS), 26.0),
                       precip_annual=np.full((ROWS, COLS), 2600.0)))
    rows = forms.karst_landforms(g, 7, [])
    assert rows and set(_kinds(rows)) == {"karst_towers"}
    assert all(60 <= row["row"] < 80 for row in rows)
    # The same rock in a cool, dry upland stands no towers.
    g = _ground(_world(elevation=elevation, bedrock_id=bedrock,
                       temp_annual=np.full((ROWS, COLS), 8.0),
                       precip_annual=np.full((ROWS, COLS), 500.0)))
    assert forms.karst_landforms(g, 7, []) == []


def test_blue_holes_are_drowned_on_warm_shallow_carbonate_banks():
    box = _box(80, 90, 100, 110)
    shelf = _box(76, 94, 96, 114)
    elevation = np.where(box, 10.0, np.where(shelf, -20.0, -3000.0))
    bedrock = np.where(box, BEDROCK_INDEX["carbonate_platform"], 0).astype(np.int16)
    warm = _world(elevation=elevation, bedrock_id=bedrock, temp_annual=np.full((ROWS, COLS), 26.0))
    rows = forms.blue_holes(_ground(warm), 7, [])
    assert rows and all(row["kind"] == "blue_hole" and row["elevation_m"] < 0 for row in rows)
    cold = _world(elevation=elevation, bedrock_id=bedrock, temp_annual=np.full((ROWS, COLS), 8.0))
    assert forms.blue_holes(_ground(cold), 7, []) == []


# ------------------------------------------------------------ the drylands

def test_a_tropical_shield_block_with_sheer_walls_is_a_tepui():
    box = _box(80, 100, 100, 140)
    elevation = np.where(box, 300.0, -3000.0)
    elevation[88:91, 118:121] = 1400.0
    bedrock = np.where(box, BEDROCK_INDEX["ancient_shield"], 0).astype(np.int16)
    fields = _world(elevation=elevation, bedrock_id=bedrock,
                    temp_annual=np.full((ROWS, COLS), 25.0),
                    precip_annual=np.full((ROWS, COLS), 2600.0))
    rows = [row for row in forms.dryland_landforms(_ground(fields), 7, []) if row["kind"] == "tepui"]
    assert rows and all(88 <= row["row"] < 91 and 118 <= row["col"] < 121 for row in rows)
    assert rows[0]["relief_m"] >= 1000
    # The same block under a dry sky is no tepui.
    fields["precip_annual"] = np.full((ROWS, COLS), 600.0)
    assert "tepui" not in _kinds(forms.dryland_landforms(_ground(fields), 7, []))


def test_a_lone_dome_on_a_dry_crystalline_plain_is_an_inselberg():
    box = _box(60, 80, 200, 240)
    elevation = np.where(box, 400.0, -3000.0)
    elevation[70, 220] = 700.0
    bedrock = np.where(box, BEDROCK_INDEX["ancient_shield"], 0).astype(np.int16)
    fields = _world(elevation=elevation, bedrock_id=bedrock,
                    temp_annual=np.full((ROWS, COLS), 22.0),
                    precip_annual=np.full((ROWS, COLS), 500.0))
    rows = [row for row in forms.dryland_landforms(_ground(fields), 7, []) if row["kind"] == "inselberg"]
    assert [(row["row"], row["col"]) for row in rows] == [(70, 220)]
    assert rows[0]["relief_m"] == 300


def _plateau(precip, aridity, *, river=True):
    box = _box(60, 90, 40, 100)
    rows_, cols_ = np.mgrid[:ROWS, :COLS]
    elevation = np.where(box, 1000.0 + 300.0 * ((rows_ + cols_) % 2 == 0), -3000.0)
    bedrock = np.where(box, BEDROCK_INDEX["sedimentary_basin"], 0).astype(np.int16)
    is_river = np.zeros((ROWS, COLS), dtype=bool)
    if river:
        is_river[75, 50:90] = True
    return _world(elevation=elevation, bedrock_id=bedrock,
                  precip_annual=np.full((ROWS, COLS), float(precip)),
                  aridity=np.full((ROWS, COLS), float(aridity)), is_river=is_river,
                  discharge_mean_m3s=np.where(is_river, 5.0, 0.0))


def test_a_dry_layered_plateau_cut_by_rivers_is_mesa_country():
    rows = forms.dryland_landforms(_ground(_plateau(100.0, 0.2)), 7, [])
    mesas = [row for row in rows if row["kind"] == "mesa_country"]
    assert mesas and all(abs(row["row"] - 75) <= 2 for row in mesas)
    assert "mesa_country" not in _kinds(forms.dryland_landforms(_ground(_plateau(100.0, 0.2, river=False)), 7, []))
    assert "mesa_country" not in _kinds(forms.dryland_landforms(_ground(_plateau(900.0, 1.5)), 7, []))


def test_soft_rock_under_a_semi_arid_sky_is_gullied_into_badlands():
    rows = forms.dryland_landforms(_ground(_plateau(400.0, 0.4, river=False)), 7, [])
    assert "badlands" in _kinds(rows)
    assert "badlands" not in _kinds(forms.dryland_landforms(_ground(_plateau(1400.0, 2.0, river=False)), 7, []))


def test_a_river_sunk_deep_below_its_plateau_is_a_canyon_named_for_its_river():
    box = _box(60, 90, 40, 100)
    elevation = np.where(box, 1500.0, -3000.0)
    is_river = np.zeros((ROWS, COLS), dtype=bool)
    is_river[75, 50:90] = True
    elevation[is_river] = 600.0
    bedrock = np.where(box, BEDROCK_INDEX["sedimentary_basin"], 0).astype(np.int16)
    fields = _world(elevation=elevation, bedrock_id=bedrock, is_river=is_river,
                    discharge_mean_m3s=np.where(is_river, 200.0, 0.0))
    river_cells = {int(75 * COLS + c): "R3" for c in range(50, 90)}
    rows = [row for row in forms.dryland_landforms(_ground(fields), 7, [], river_cells)
            if row["kind"] == "canyon"]
    assert len(rows) == 1
    assert rows[0]["row"] == 75 and rows[0]["depth_m"] == 900 and rows[0]["river_id"] == "R3"
    # A mountain belt's valley is a valley between peaks, not a canyon.
    fields["bedrock_id"] = np.where(box, BEDROCK_INDEX["young_orogen"], 0).astype(np.int16)
    assert "canyon" not in _kinds(forms.dryland_landforms(_ground(fields), 7, [], river_cells))


def test_a_desert_basin_s_salt_pan_is_a_salt_flat_and_a_cold_one_is_not():
    box = _box(60, 80, 200, 240)
    elevation = np.where(box, 300.0, -3000.0)
    pan = _box(68, 72, 215, 222)
    fields = _world(elevation=elevation, salt_pan=pan, aridity=np.full((ROWS, COLS), 0.2),
                    temp_annual=np.full((ROWS, COLS), 22.0))
    rows = [row for row in forms.dryland_landforms(_ground(fields), 7, []) if row["kind"] == "salt_flat"]
    assert len(rows) == 1 and pan[rows[0]["row"], rows[0]["col"]]
    assert rows[0]["extent_km2"] > 50000
    fields["temp_annual"] = np.full((ROWS, COLS), -12.0)
    assert "salt_flat" not in _kinds(forms.dryland_landforms(_ground(fields), 7, []))


# ---------------------------------------------------------------- the coasts

def test_cliffs_over_a_deep_wave_cut_platform_have_sea_stacks_and_a_limestone_cape_an_arch():
    box = _box(60, 90, 40, 100)
    elevation = np.where(box, 200.0, -3000.0)
    # A one-cell cape running east into the sea.
    elevation[75, 100:106] = 120.0
    land = elevation > 0
    wear = np.zeros((ROWS, COLS))
    from world.coast_metrics import shore_cells
    shore = shore_cells(land)
    wear[shore] = 30.0
    beside = np.zeros((ROWS, COLS), dtype=bool)
    beside[1:] |= shore[:-1]
    beside[:-1] |= shore[1:]
    beside |= np.roll(shore, 1, axis=1) | np.roll(shore, -1, axis=1)
    wear[beside & ~land] = -250.0
    bedrock = np.where(land, BEDROCK_INDEX["carbonate_platform"], 0).astype(np.int16)
    fields = _world(elevation=elevation, bedrock_id=bedrock, coastal_wear_m=wear)
    rows = forms.coast_landforms(_ground(fields), 7, [])
    assert "sea_stacks" in _kinds(rows)
    arches = [row for row in rows if row["kind"] == "natural_arch"]
    assert arches and all(row["row"] == 75 and row["col"] >= 100 for row in arches)
    # Granite does not bore through into arches.
    fields["bedrock_id"] = np.where(land, BEDROCK_INDEX["ancient_shield"], 0).astype(np.int16)
    assert "natural_arch" not in _kinds(forms.coast_landforms(_ground(fields), 7, []))


def test_a_small_island_just_off_a_building_coast_is_tied_by_a_tombolo():
    box = _box(60, 90, 40, 100)
    elevation = np.where(box, 50.0, -3000.0)
    elevation[89:94, 40:100] = np.where(elevation[89:94, 40:100] > 0, elevation[89:94, 40:100], -10.0)
    elevation[91, 70] = 30.0
    spit = np.zeros((ROWS, COLS))
    spit[90, 65:75] = 0.6
    fields = _world(elevation=elevation, spit_density=spit)
    rows = forms.tombolos(_ground(fields), 7, [])
    assert [(row["kind"], row["row"], row["col"]) for row in rows] == [("tombolo", 91, 70)]


# ------------------------------------------------------------------- the ice

def _ice_age():
    box = _box(20, 45, 100, 170)
    rows_, _cols = np.mgrid[:ROWS, :COLS]
    elevation = np.where(box, 200.0, -3000.0)
    # The ice age's sheet: strong in the north, gone by row 38.
    glacial = np.where(box, np.clip((38 - rows_) / 15.0, 0.0, 0.95), 0.0)
    till = np.where(box & (glacial > 0.45), 3.0, np.where(box & (glacial > 0.0), 12.0, 0.0))
    flux = np.where(glacial > 0.45, 0.7, 0.0)
    # A glaciated range in its east.
    peaks = _box(26, 32, 150, 160)
    elevation = np.where(peaks, 2200.0 + 1400.0 * ((rows_ % 2) == 0), elevation)
    erosion = np.where(peaks, 80.0, 5.0)
    bedrock = np.where(box, BEDROCK_INDEX["ancient_shield"], 0).astype(np.int16)
    return _world(elevation=elevation, bedrock_id=bedrock, glacial_intensity=glacial,
                  glacial_deposition_m=till, glacial_ice_flux=flux, glacial_erosion_m=erosion,
                  temp_annual=np.full((ROWS, COLS), 2.0))


def test_the_ice_age_leaves_moraines_drumlins_eskers_and_cirques_where_its_ice_was():
    rows = forms.glacial_landforms(_ground(_ice_age()), 7, [])
    kinds = set(_kinds(rows))
    assert {"moraine", "drumlins", "esker", "cirque"} <= kinds
    for row in rows:
        assert row["family"] == "glacial"
        if row["kind"] == "moraine":
            assert row["row"] >= 31       # at the sheet's outer margin
        elif row["kind"] in ("drumlins", "esker"):
            assert row["row"] < 32        # on its bed
        elif row["kind"] == "cirque":
            assert 26 <= row["row"] < 32 and 149 <= row["col"] <= 160


def test_ground_still_under_ice_or_never_glaciated_has_no_ice_carved_landforms():
    fields = _ice_age()
    fields["ice_fraction"] = np.ones((ROWS, COLS))
    assert not [row for row in forms.glacial_landforms(_ground(fields), 7, []) if row["kind"] != "cirque"]
    fields = _ice_age()
    fields["glacial_intensity"] = np.zeros((ROWS, COLS))
    assert forms.glacial_landforms(_ground(fields), 7, []) == []


# -------------------------------------------------------------- the volcanoes

def test_calderas_in_wet_climates_hold_crater_lakes_and_cinder_fields_on_wet_ground_maars():
    box = _box(60, 90, 40, 100)
    elevation = np.where(box, 800.0, -3000.0)
    fields = _world(elevation=elevation, precip_annual=np.full((ROWS, COLS), 1500.0),
                    aridity=np.full((ROWS, COLS), 2.0), depth_to_water_m=np.full((ROWS, COLS), 5.0))
    g = _ground(fields)
    volcanoes = [{"kind": "caldera", "row": 70, "col": 60, "elevation_m": 1500, "status": "dormant",
                  "id": "V1"}]
    volcanoes += [{"kind": "cinder", "row": 64 + 3 * k, "col": 80, "elevation_m": 900, "status": "active",
                   "id": f"V{k + 2}"} for k in range(8)]
    rows = forms.volcanic_landforms(g, 7, volcanoes, [])
    lakes = [row for row in rows if row["kind"] == "crater_lake"]
    assert [(row["row"], row["col"], row["host"]) for row in lakes] == [(70, 60, "V1")]
    maars = [row for row in rows if row["kind"] == "maar"]
    assert maars and all(abs(row["col"] - 80) <= 1 and row["host"] != "V1" for row in maars)
    # A dry caldera stays dry.
    fields["aridity"] = np.full((ROWS, COLS), 0.2)
    assert "crater_lake" not in _kinds(forms.volcanic_landforms(_ground(fields), 7, volcanoes, []))


def test_mud_volcanoes_rise_where_converging_plates_squeeze_gassy_sediment():
    box = _box(60, 90, 40, 100)
    elevation = np.where(box, 200.0, -3000.0)
    boundary = np.zeros((ROWS, COLS), dtype=np.int8)
    boundary[60:90, 38] = SUBDUCT
    bedrock = np.where(box, BEDROCK_INDEX["sedimentary_basin"], 0).astype(np.int16)
    gas = np.where(box, 0.3, 0.0)
    fields = _world(elevation=elevation, bedrock_id=bedrock, boundary_type=boundary,
                    resource_hydrocarbons=gas)
    rows = [row for row in forms.volcanic_landforms(_ground(fields), 7, [], []) if row["kind"] == "mud_volcano"]
    assert rows and all(row["col"] <= 45 for row in rows)
    fields["resource_hydrocarbons"] = np.zeros((ROWS, COLS))
    assert "mud_volcano" not in _kinds(forms.volcanic_landforms(_ground(fields), 7, [], []))


# ----------------------------------------------------------- the author's own

def test_a_sculptor_stamp_of_a_geosite_kind_is_the_author_s_site_there():
    overrides = {"elevation_nudges": [
        {"id": "edit_cenote0001", "tool": "stamp", "stamp_shape": "cenote", "radius_km": 25.0,
         "path": [{"lat": 12.5, "lon": 40.0}]},
        {"id": "edit_volcano001", "tool": "stamp", "stamp_shape": "volcano",
         "path": [{"lat": 0.0, "lon": 0.0}]},
        {"id": "edit_tepui00001", "tool": "stamp", "stamp_shape": "tepui", "enabled": False,
         "path": [{"lat": 5.0, "lon": 5.0}]},
        {"id": "edit_raise00001", "tool": "raise", "path": [{"lat": 5.0, "lon": 5.0}]},
    ]}
    stamps = forms.stamps_from_overrides(overrides)
    assert [stamp["kind"] for stamp in stamps] == ["cenote"]
    # A shape named otherwise than its kind.
    butte = {"elevation_nudges": [{"id": "edit_butte00001", "tool": "stamp", "stamp_shape": "butte",
                                   "path": [{"lat": 1.0, "lon": 2.0}]}]}
    assert [stamp["kind"] for stamp in forms.stamps_from_overrides(butte)] == ["mesa_country"]
    from world import geosites
    box = _box(60, 90, 40, 100)
    fields = _world(elevation=np.where(box, 200.0, -3000.0))
    records, _g = geosites.place(fields, seed=7, radius_km=RADIUS, stamps=stamps)
    mine = [row for row in records if row.get("authored")]
    assert len(mine) == 1
    assert mine[0]["kind"] == "cenote" and mine[0]["family"] == "cave"
    assert (mine[0]["lat"], mine[0]["lon"]) == (12.5, 40.0)
    assert mine[0]["edit_id"] == "edit_cenote0001" and mine[0]["id"].startswith("K")


def test_the_older_kinds_keep_their_ids_with_the_landforms_added():
    from test_geosites import _fields, _plumes
    from world import geosites
    records, _g = geosites.place(_fields(), seed=7, radius_km=RADIUS, plumes=_plumes())
    new = set(geosite_specs.LANDFORM_KINDS)
    for family, prefix in (("volcano", "V"), ("cave", "K"), ("coast", "F"), ("landmark", "L")):
        rows = [row for row in records if row["family"] == family]
        numbers = [int(row["id"][len(prefix):]) for row in rows]
        assert numbers == list(range(1, len(rows) + 1))
        # Every newer kind is numbered after every older one.
        old = [n for n, row in zip(numbers, rows) if row["kind"] not in new]
        late = [n for n, row in zip(numbers, rows) if row["kind"] in new]
        assert not late or not old or min(late) > max(old)


# ------------------------------------------------- names, legends and listings

def test_every_landform_has_names_a_symbol_and_a_place_in_a_view():
    image = Image.new("RGB", (40, 40))
    draw = ImageDraw.Draw(image)
    every_view = set()
    for kinds in geosite_maps.VIEW_KINDS.values():
        every_view |= set(kinds)
    for kind in geosite_specs.LANDFORM_KINDS:
        assert kind in geosite_naming._GENERICS
        assert kind in geosite_maps._LANDFORM_SYMBOLS
        assert kind in every_view, kind
        geosite_maps._symbol(draw, kind, None, 20.0, 20.0, 8.0, 1)
    assert set(geosite_specs.GLACIAL_KINDS) == {"moraine", "drumlins", "esker", "cirque"}
    assert set(geosite_naming._COMPOSE_KIND) == set(geosite_specs.FAMILY_LABELS)
    keys = [row["key"] for row in geosite_maps.categories("", "landmark_sites")]
    assert keys[-4:] == list(geosite_specs.GLACIAL_KINDS)


def test_every_family_opens_in_the_world_panel_and_finds_its_place():
    from world.gazetteer import GEOSITE_KINDS, KIND_LABELS
    from world.place_finder import KINDS
    assert set(GEOSITE_KINDS.values()) == set(geosite_specs.FAMILY_LABELS)
    assert set(geosite_specs.GAZETTEER_KIND) == set(geosite_specs.FAMILY_LABELS)
    for kind in geosite_specs.GAZETTEER_KIND.values():
        assert kind in KIND_LABELS and kind in KINDS
    assert set(geosite_specs._GEOJSON_TYPES) == set(geosite_specs.FAMILY_LABELS)


@pytest.mark.parametrize("kind, cell", [("tepui", (18, 8)), ("canyon", (19, 11)), ("salt_flat", (19, 11))])
def test_a_continent_map_puts_the_landforms_on_its_own_finer_ground(kind, cell):
    from world.continent_catalog import place_sites
    from world.frames import LAEAFrame
    frame = LAEAFrame(0.0, 0.0, 10.0, 40, 40, 6371.0, x_min_km=-200.0, y_max_km=200.0)
    land = np.zeros((40, 40), dtype=bool)
    land[:, :20] = True
    elevation = np.where(land, 300.0, -50.0)
    elevation[18, 8] = 900.0
    river = np.zeros_like(land)
    river[19, 8:12] = True
    elevation[19, 8:12] = [260.0, 250.0, 240.0, 220.0]

    class Fields(dict):
        @property
        def files(self):
            return list(self)

    data = Fields({"land": land, "elevation": elevation, "lake": np.zeros_like(land),
                   "is_river": river, "coast_kind": np.zeros((40, 40), dtype=np.int8)})
    lat, lon = frame.lonlat_at(np.array([9.5 / 40]), np.array([18.5 / 40]))
    placed = place_sites([{"id": "L1", "kind": kind, "lat": float(lat[0]), "lon": float(lon[0])}],
                         frame, data, (400, 800))
    fx, fy = frame.fractions(placed[0]["lat"], placed[0]["lon"])
    assert (int(fy * 40), int(fx * 40)) == cell


def test_every_sculptor_stamp_landform_names_a_geosite_kind_or_is_plain_relief():
    from world.sculpt_stamp import SHAPES
    plain = {"volcano", "crater", "rift", "meteor_scar", "ridge_spur", "dune_field"}
    for shape in SHAPES:
        kind = forms.STAMP_KINDS.get(shape, shape)
        assert kind in geosite_specs.KIND_IDS or shape in plain, shape

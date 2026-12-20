"""Dune fields: types from wind regimes, orientation, where none form, and
the readers that show them (world/dune_fields.py)."""
import json
import os

import numpy as np
import pytest

from world import dune_fields as df
from world.sphere import Grid

SHAPE = (90, 180)   # 222 km cells


def _steady(east, north, seasons=4):
    """The same wind in every season."""
    return [(np.full(SHAPE, east, float), np.full(SHAPE, north, float))] * seasons


def _regime(winds):
    return df.drift_regime([(np.full(SHAPE, u, float), np.full(SHAPE, v, float))
                            for u, v in winds])


def _cell(result):
    return {key: float(np.asarray(value)[45, 90]) for key, value in result.items()}


# ---------------------------------------------------------------------------
# Wind regimes
# ---------------------------------------------------------------------------

def test_drift_potential_is_fryberger_on_the_expected_scale():
    # Calm air still gusts past the threshold now and then; a strong steady
    # wind moves far more sand, and more than in proportion to its speed.
    calm, moderate, strong = df.drift_potential([0.0, 4.0, 8.0])
    assert 0 < calm < moderate < strong
    assert strong / moderate > 4.0
    # Fryberger's low/intermediate/high energy classes span 200 and 400 VU;
    # a 4 m/s mean wind sits in that range.
    assert 200.0 < moderate < 800.0
    assert 0.0 < float(df.windy_share(4.0)) < 1.0


def test_one_steady_wind_is_unidirectional_and_drifts_downwind():
    regime = _cell(df.drift_regime(_steady(7.0, 0.0)))
    assert regime["ratio"] >= 0.8   # Fryberger's narrow unimodal regime
    assert regime["bearing_deg"] == pytest.approx(90.0, abs=0.5)   # a west wind drives sand east


def test_two_winds_at_an_angle_are_bidirectional():
    # A north-east and a south-east wind of equal strength, two seasons each.
    regime = _cell(_regime([(5.0, 5.0), (5.0, 5.0), (5.0, -5.0), (5.0, -5.0)]))
    assert df.MULTIDIRECTIONAL <= regime["ratio"] < 0.8
    assert regime["bearing_deg"] == pytest.approx(90.0, abs=0.5)


def test_winds_from_every_quarter_cancel():
    regime = _cell(_regime([(6.0, 0.0), (0.0, 6.0), (-6.0, 0.0), (0.0, -6.5)]))
    assert regime["ratio"] < df.MULTIDIRECTIONAL


def test_frozen_seasons_move_no_sand():
    winds = [(np.full(SHAPE, 7.0), np.zeros(SHAPE)), (np.full(SHAPE, -7.0), np.zeros(SHAPE))]
    thawed = _cell(df.drift_regime(winds))
    # The westward winter wind blows over frozen ground: only summer counts.
    summer_only = _cell(df.drift_regime(winds, season_temperatures=[np.full(SHAPE, 20.0),
                                                                    np.full(SHAPE, -20.0)]))
    assert thawed["ratio"] < 0.05
    assert summer_only["ratio"] >= 0.8
    assert summer_only["dp"] == pytest.approx(thawed["dp"] / 2.0, rel=1e-6)


# ---------------------------------------------------------------------------
# Dune types
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("modes, angle, ratio, supply, vegetated, expected", [
    (1, 0.0, 0.95, 0.45, False, "barchan"),
    (1, 0.0, 0.95, 0.90, False, "transverse"),
    (2, 45.0, 0.85, 0.90, False, "transverse"),     # acute bimodal: crescentic
    (2, 112.5, 0.55, 0.45, False, "linear"),        # wide-angle bimodal
    (2, 135.0, 0.45, 0.90, False, "linear"),
    (3, 120.0, 0.35, 0.90, False, "star"),          # multimodal on deep sand
    (3, 120.0, 0.35, 0.45, False, "linear"),        # ... and where sand is short
    (2, 180.0, 0.15, 0.90, False, "star"),          # opposed winds that cancel
    (1, 0.0, 0.95, 0.90, True, "parabolic"),
])
def test_each_dune_type_follows_its_wind_regime_and_sand(modes, angle, ratio, supply, vegetated, expected):
    got = df.classify(np.array([modes]), np.array([angle]), np.array([ratio]),
                      np.array([supply]), np.array([vegetated]))
    assert df.DUNE_TYPES[int(got[0])][0] == expected


def _rose_of(winds):
    """The sand rose of one cell from its seasons' (east, north) winds."""
    return sum(df.season_rose(np.array([u]), np.array([v])) for u, v in winds)


def test_the_sand_rose_points_where_the_sand_goes():
    rose = _rose_of([(7.0, 0.0)])[0]      # a west wind drives sand east
    assert int(np.argmax(rose)) == 4      # sector 4 is 90°
    assert rose.sum() == pytest.approx(float(df.drift_potential(7.0)), rel=1e-6)
    assert rose[4] > 10 * rose[12]


def test_the_rose_counts_one_two_or_many_modes():
    count, angle = df.rose_modes(np.vstack([
        _rose_of([(7.0, 0.0)] * 4),
        _rose_of([(6.0, 6.0)] * 2 + [(6.0, -6.0)] * 2),          # NE and SE: 90° apart
        _rose_of([(0.0, 8.0), (6.9, -4.0), (-6.9, -4.0)]),      # three, 120° apart
        _rose_of([(7.0, 0.0)] * 3 + [(3.0, 0.5)]),             # one strong, one weak, same way
    ]))
    assert count.tolist() == [1, 2, 3, 1]
    assert angle[0] == 0.0 and angle[1] == pytest.approx(90.0)
    assert angle[2] == pytest.approx(112.5, abs=11.25)


def test_a_lobe_too_weak_to_matter_is_not_a_mode():
    strong = _rose_of([(9.0, 0.0)] * 4)
    faint = _rose_of([(-4.0, 0.0)])
    count, _ = df.rose_modes(strong + 0.01 * faint)
    assert count.tolist() == [1]


def test_the_wandering_weather_brings_the_neighbours_winds():
    grid = Grid(SHAPE[1], SHAPE[0], 6371.0)
    land = np.ones(SHAPE, bool)
    # Sand-moving winds blow north over the west of a cell, south over its east.
    east = np.zeros(SHAPE)
    north = np.where(np.arange(SHAPE[1])[None, :] < 90, 7.0, -7.0) * np.ones(SHAPE)
    winds = [(east, north)] * 4
    cells = np.array([45 * SHAPE[1] + 88, 45 * SHAPE[1] + 30])
    wandered = df.wandered_regime(grid, winds, land, cells, rose=True)
    count, angle = df.rose_modes(wandered["rose"])
    assert count.tolist() == [2, 1]                 # the boundary feels both, far from it one
    assert angle[0] == pytest.approx(180.0)
    assert wandered["ratio"][0] < 0.5 < wandered["ratio"][1]
    # Uniform winds wander into the same winds: the regime is the place's own.
    same = df.wandered_regime(grid, _steady(7.0, 0.0), land, cells)
    local = df.drift_regime(_steady(7.0, 0.0))
    assert same["dp"] == pytest.approx(local["dp"].ravel()[cells], rel=1e-9)
    assert same["bearing_deg"] == pytest.approx([90.0, 90.0], abs=1e-6)


def test_wandering_counts_the_winds_over_land_only():
    grid = Grid(SHAPE[1], SHAPE[0], 6371.0)
    land = np.zeros(SHAPE, bool)
    land[42:49, 40:140] = True
    # A west wind over a long east-west island, a south wind over the sea.
    east = np.where(land, 7.0, 0.0)
    north = np.where(land, 0.0, 7.0)
    cell = np.array([45 * SHAPE[1] + 90])
    island = df.wandered_regime(grid, [(east, north)] * 4, land, cell)
    everywhere = df.wandered_regime(grid, [(east, north)] * 4, np.ones(SHAPE, bool), cell)
    assert abs(island["bearing_deg"][0] - 90.0) < 15.0
    assert abs(everywhere["bearing_deg"][0] - 90.0) > 25.0


def _desert(winds, *, aridity=0.2, canopy=0.0, temperatures=None):
    """A flat desert continent, a playa in its middle, and the given winds."""
    grid = Grid(SHAPE[1], SHAPE[0], 6371.0)
    land = np.zeros(SHAPE, bool)
    land[20:70, 20:160] = True
    salt_pan = np.zeros(SHAPE, bool)
    salt_pan[44:47, 80:83] = True
    fields = dict(land=land, elevation=np.where(land, 300.0, -3000.0),
                  aridity=np.full(SHAPE, aridity), canopy=np.full(SHAPE, canopy),
                  biome_id=np.zeros(SHAPE, np.int16), salt_pan=salt_pan,
                  lake=np.zeros(SHAPE, bool), temp_warmest=np.full(SHAPE, 30.0))
    return grid, df.build_dune_fields(grid, season_winds=winds,
                                      season_temperatures=temperatures, **fields)


def test_a_sand_sea_forms_downwind_of_its_source_and_not_upwind():
    _, out = _desert(_steady(7.0, 0.0))
    types = out["dune_type_id"]
    row = types[45]
    assert (row[83:85] > 0).all(), "sand carried east of the playa"
    assert not (row[60:79] > 0).any(), "nothing upwind of the source"
    assert not (row[89:150] > 0).any(), "the sand runs out downwind"
    assert not (out["dune_type_id"][44:47, 80:83] > 0).any(), "the pan itself is not dune"
    kinds = {df.DUNE_TYPES[k][0] for k in np.unique(types[types > 0])}
    assert kinds <= {"barchan", "transverse"}
    assert set(np.unique(out["dune_drift_deg"][types > 0]).round(1)) == {90.0}
    assert (out["dune_drift_deg"][types == 0] == df.NO_DRIFT).all()


def test_no_dunes_where_it_is_vegetated_or_wet():
    _, wet = _desert(_steady(7.0, 0.0), aridity=1.4)
    _, wooded = _desert(_steady(7.0, 0.0), canopy=0.5)
    assert not wet["dune_type_id"].any()
    assert not wooded["dune_type_id"].any()


def test_partly_vegetated_steppe_holds_its_dunes_into_parabolic_forms():
    _, steppe = _desert(_steady(7.0, 0.0), aridity=0.6)
    kinds = np.unique(steppe["dune_type_id"][steppe["dune_type_id"] > 0])
    assert kinds.tolist() == [df.DUNE_INDEX["parabolic"]]


def test_no_dunes_where_the_sand_lies_frozen_all_year():
    _, frozen = _desert(_steady(7.0, 0.0), temperatures=[np.full(SHAPE, -15.0)] * 4)
    assert not frozen["dune_type_id"].any()


def test_two_seasonal_winds_raise_linear_dunes_along_the_resultant():
    winds = [(np.full(SHAPE, 5.0), np.full(SHAPE, 5.0))] * 2 + [(np.full(SHAPE, 5.0), np.full(SHAPE, -5.0))] * 2
    _, out = _desert(winds)
    types = out["dune_type_id"]
    assert (types == df.DUNE_INDEX["linear"]).sum() > 0.8 * (types > 0).sum()
    reading = df.describe(df.DUNE_INDEX["linear"], float(out["dune_drift_deg"][45, 84]))
    assert reading["crest_axis"] == "E–W"


# ---------------------------------------------------------------------------
# Sand thickness and dune height
# ---------------------------------------------------------------------------

def test_sand_thickens_with_supply_and_dunes_stand_by_their_form():
    thin, mid, deep = df.sand_thickness([df.ERG_SUPPLY, 0.7, 1.0])
    assert thin == pytest.approx(df.THIN_SAND_M) and deep == pytest.approx(df.DEEP_SAND_M)
    assert thin < mid < deep
    types = np.array([df.DUNE_INDEX[key] for key in ("barchan", "transverse", "linear", "star", "parabolic")])
    height = df.dune_height(types, np.full(types.shape, 2.0))
    assert height.tolist() == [2.0 * df.HEIGHT_PER_SAND_M[key]
                               for key in ("barchan", "transverse", "linear", "star", "parabolic")]
    assert df.dune_height(np.array([0]), np.array([5.0])).tolist() == [0.0]


def test_sand_piles_up_where_the_drift_slackens():
    grid = Grid(SHAPE[1], SHAPE[0], 6371.0)
    # The drift runs east and weakens from west to east, then stays even.
    strength = np.clip(400.0 - 2.0 * np.arange(SHAPE[1]), 100.0, None)[None, :] * np.ones(SHAPE)
    factor = df.slackening(grid, strength, np.zeros(SHAPE))
    assert factor[45, 60] > 1.0                      # inflow stronger than outflow
    assert factor[45, 170] == pytest.approx(1.0)     # steady drift
    low, high = df.SLACKENING_RANGE
    assert ((factor >= low) & (factor <= high)).all()


def test_a_sand_sea_has_its_sand_and_its_dune_heights():
    _, out = _desert(_steady(7.0, 0.0))
    field = out["dune_type_id"] > 0
    assert (out["dune_sand_thickness_m"][field] > 0).all() and (out["dune_height_m"][field] > 0).all()
    assert not out["dune_sand_thickness_m"][~field].any() and not out["dune_height_m"][~field].any()
    assert out["dune_height_m"].dtype == np.float32 and out["dune_sand_thickness_m"].dtype == np.float32
    assert out["report"]["median_dune_height_m"]


# ---------------------------------------------------------------------------
# Coastal dune belts
# ---------------------------------------------------------------------------

def _coast(winds, *, elevation_m=20.0, shelf_m=-40.0, temperature=15.0):
    """A wet continent on the west half, a shallow shelf, then deep sea."""
    grid = Grid(SHAPE[1], SHAPE[0], 6371.0)
    land = np.zeros(SHAPE, bool)
    land[20:70, 20:90] = True
    elevation = np.where(land, elevation_m, np.where(np.arange(SHAPE[1])[None, :] < 95, shelf_m, -3000.0))
    fields = dict(land=land, elevation=elevation, aridity=np.full(SHAPE, 2.5),
                  canopy=np.full(SHAPE, 0.6), biome_id=np.zeros(SHAPE, np.int16),
                  salt_pan=np.zeros(SHAPE, bool), lake=np.zeros(SHAPE, bool),
                  temp_warmest=np.full(SHAPE, temperature))
    return land, df.build_dune_fields(grid, season_winds=winds,
                                      season_temperatures=[np.full(SHAPE, temperature)] * 4, **fields)


def test_onshore_winds_on_a_low_sandy_shore_raise_a_coastal_dune_belt():
    land, out = _coast(_steady(-7.0, 0.0))           # an east wind onto the east coast
    belt = out["dune_type_id"] == df.COASTAL
    assert belt[30:60, 89].all(), "the east coast, fed by its shelf, has its belt"
    assert not belt[30:60, 20].any(), "the lee shore has none"
    assert not belt[:, 30:85].any(), "a belt is a shore feature, never inland"
    assert not df.in_sand_sea(out["dune_type_id"]).any(), "humid ground holds no sand sea"
    # The sand drifts inland, westward, and the belt has its dunes' height.
    assert out["dune_drift_deg"][45, 89] == pytest.approx(270.0, abs=0.5)
    assert 1.0 < out["dune_height_m"][45, 89] < 60.0
    assert 0.0 < out["report"]["coastal_dune_share_of_shore"] < 1.0
    assert out["report"]["erg_km2"] == 0.0


def test_no_coastal_dunes_on_a_high_frozen_or_starved_shore():
    _, offshore = _coast(_steady(7.0, 0.0))
    assert not (offshore["dune_type_id"][:, 89] == df.COASTAL).any(), "winds blowing out to sea"
    _, cliffed = _coast(_steady(-7.0, 0.0), elevation_m=600.0)
    assert not (cliffed["dune_type_id"] == df.COASTAL).any()
    _, frozen = _coast(_steady(-7.0, 0.0), temperature=-10.0)
    assert not (frozen["dune_type_id"] == df.COASTAL).any()
    _, deep = _coast(_steady(-7.0, 0.0), shelf_m=-2000.0)
    assert not (deep["dune_type_id"] == df.COASTAL).any(), "no shelf, no river, no sandy ground"


def test_a_coastal_belt_leaves_the_cells_cover_and_its_sand_sea_alone():
    from world.lithology import COVERS
    types = np.array([[df.COASTAL, 2, 0]])
    assert df.cover_sand(np.array([[1, 0, 4]]), types).tolist() == [[1, COVERS.index("Sand deposits"), 4]]
    summary = df.field_summary(np.array([[df.COASTAL, df.COASTAL, 0, 0]]), np.array([[90.0, 90.0, -1.0, -1.0]]),
                               np.ones((1, 4), bool), np.ones((1, 4)))
    assert summary is None
    reading = df.describe(df.COASTAL, 270.0, 12.0)
    assert reading["text"].startswith("A belt of coastal dunes along the shore")
    assert "toward the west" in reading["text"] and "about 12 m high" in reading["text"]


# ---------------------------------------------------------------------------
# Orientation and words
# ---------------------------------------------------------------------------

def test_crests_stand_across_the_drift_or_along_it():
    assert df.crest_bearing("transverse", 90.0) == 0.0
    assert df.crest_bearing("barchan", 45.0) == 135.0
    assert df.crest_bearing("linear", 202.5) == 22.5
    assert df.crest_bearing("star", 10.0) is None
    assert df.axis_words(22.5) == "NNE–SSW"
    assert df.axis_words(112.5) == "WNW–ESE"


def test_a_cell_reads_as_a_field_of_dunes_running_a_compass_line():
    linear = df.describe(df.DUNE_INDEX["linear"], 22.5)
    assert linear["text"].startswith("A field of linear dunes running NNE–SSW")
    assert df.describe(df.DUNE_INDEX["transverse"], 270.0)["crest_axis"] == "N–S"
    assert "star dunes" in df.describe(df.DUNE_INDEX["star"], 0.0)["text"]
    assert df.describe(0, 10.0) is None
    assert df.describe(df.DUNE_INDEX["linear"], df.NO_DRIFT) is None


def test_a_region_summary_averages_the_drift_round_the_compass():
    types = np.array([[3, 3, 0, 0]])
    drift = np.array([[350.0, 10.0, -1.0, -1.0]])
    summary = df.field_summary(types, drift, np.ones((1, 4), bool), np.ones((1, 4)))
    assert summary["share"] == 0.5 and summary["dominant"] == "linear"
    assert summary["drift_deg"] in (0.0, 360.0) or summary["drift_deg"] == pytest.approx(0.0, abs=0.01)
    assert summary["crest_axis"] == "N–S"
    assert df.field_summary(np.zeros((1, 4)), drift, np.ones((1, 4), bool), np.ones((1, 4))) is None


def test_sand_seas_lay_sand_deposits_on_the_geology():
    from world.lithology import COVERS
    cover = np.array([[0, 1, 4]])
    assert df.cover_sand(cover, np.array([[2, 0, 0]])).tolist() == [[COVERS.index("Sand deposits"), 1, 4]]


# ---------------------------------------------------------------------------
# Storage contracts and validation
# ---------------------------------------------------------------------------

def test_storage_contracts_and_category_bounds():
    from world.field_schema import OPTIONAL_FIELDS, category_bounds, storage_contract
    assert {"dune_type_id", "dune_drift_deg", "dune_sand_thickness_m", "dune_height_m"} <= OPTIONAL_FIELDS
    assert storage_contract("dune_type_id", SHAPE)["kind"] == "integer"
    for name in ("dune_drift_deg", "dune_sand_thickness_m", "dune_height_m"):
        assert storage_contract(name, SHAPE)["kind"] == "real"
    assert category_bounds()["dune_type_id"] == (0, len(df.DUNE_TYPES) - 1)


def test_validation_checks_sand_and_heights_and_belts_on_the_shore():
    from world.scientific_validation import (dune_field_consistency, dune_size_consistency,
                                             validate_archive_fields)
    types = np.array([[1, 0], [0, 4]])
    good = dune_size_consistency(types, np.array([[0.5, 0.0], [0.0, 20.0]]), np.array([[7.5, 0.0], [0.0, 160.0]]))
    assert good.status == "pass"
    bad = dune_size_consistency(types, np.array([[0.0, 1.0], [0.0, 20.0]]), np.array([[7.5, 0.0], [0.0, 160.0]]))
    assert bad.status == "error" and bad.evidence["violation_count"] == 2
    land = np.zeros((3, 4), bool)
    land[:, :3] = True
    belts = np.zeros((3, 4), np.int8)
    belts[1, 2] = df.COASTAL
    drift = np.where(belts > 0, 270.0, -1.0)
    assert dune_field_consistency(belts, drift, land).status == "pass"
    inland = np.zeros((3, 4), np.int8)
    inland[1, 1] = df.COASTAL                        # land on every side
    check = dune_field_consistency(inland, np.where(inland > 0, 270.0, -1.0), land)
    assert check.status == "error" and check.evidence["inland_coastal_belts"] == 1
    archive = {"elevation": np.ones((2, 2), np.float32), "land": np.ones((2, 2), bool),
               "dune_type_id": types.astype(np.int8),
               "dune_drift_deg": np.array([[90.0, -1.0], [-1.0, 10.0]], np.float32),
               "dune_height_m": np.array([[7.5, 0.0], [0.0, 160.0]], np.float32)}
    missing = next(row for row in validate_archive_fields(archive)["checks"]
                   if row["id"] == "archive.required_fields")
    assert "dune_sand_thickness_m" in missing["evidence"]["missing"]
    archive["dune_sand_thickness_m"] = np.array([[0.5, 0.0], [0.0, 20.0]], np.float32)
    checks = {row["id"]: row["status"] for row in validate_archive_fields(archive)["checks"]}
    assert checks["dunes.sand_height"] == "pass"


def test_validation_checks_dune_fields_on_land_with_a_drift():
    from world.scientific_validation import dune_field_consistency, validate_archive_fields
    land = np.ones((2, 2), bool)
    good = dune_field_consistency(np.array([[1, 0], [0, 3]]), np.array([[90.0, -1.0], [-1.0, 0.0]]), land)
    assert good.status == "pass"
    bad = dune_field_consistency(np.array([[1, 0], [0, 0]]), np.array([[-1.0, 5.0], [-1.0, -1.0]]), land)
    assert bad.status == "error" and bad.evidence["violation_count"] == 2
    archive = {"elevation": np.ones((2, 2), np.float32), "land": land,
               "dune_type_id": np.array([[1, 0], [0, 9]], np.int8),
               "dune_drift_deg": np.array([[90.0, -1.0], [-1.0, 10.0]], np.float32)}
    report = validate_archive_fields(archive)
    assert not report["passed"]
    failed = [row for row in report["checks"] if row["status"] == "error"]
    assert any("dune_type_id" in json.dumps(row) for row in failed)
    archive["dune_type_id"] = np.array([[1, 0], [0, 2]], np.int8)
    checks = {row["id"]: row["status"] for row in validate_archive_fields(archive)["checks"]}
    assert checks["dunes.field_drift"] == "pass"
    assert not any("dune" in key and status == "error" for key, status in checks.items())
    archive.pop("dune_drift_deg")
    report = validate_archive_fields(archive)
    missing = next(row for row in report["checks"] if row["id"] == "archive.required_fields")
    assert "dune_drift_deg" in missing["evidence"]["missing"]


# ---------------------------------------------------------------------------
# Readers: natural regions, inspector, gazetteer, map, painted sheet
# ---------------------------------------------------------------------------

def test_a_region_mostly_under_sand_is_named_and_read_as_sandy():
    from world.physiography import ERG_REGION_SHARE, build_physiography
    grid, out = _desert(_steady(7.0, 0.0))
    land = np.zeros(SHAPE, bool)
    land[20:70, 20:160] = True
    common = dict(moisture=np.full(SHAPE, 0.2), minimum_km2=1.0)
    elevation = np.where(land, 300.0, -3000.0)
    base = build_physiography(grid, elevation, land, **common)
    sandy = build_physiography(grid, elevation, land, dune_type=out["dune_type_id"],
                               dune_drift=out["dune_drift_deg"], **common)
    with_erg = [row for row in sandy["regions"] if "erg" in row]
    assert with_erg
    for row in sandy["regions"]:
        if row.get("erg", {}).get("share", 0.0) >= ERG_REGION_SHARE:
            assert row.get("sand_sea") and row["label"].startswith("sandy")
        else:
            assert not row.get("sand_sea")
    # The naming vocabulary is the region's own, so the forge draws the same.
    assert [row["naming_kind"] for row in sandy["regions"]] == [row["naming_kind"] for row in base["regions"]]
    # Without dune fields the regions are exactly what they were.
    again = build_physiography(grid, elevation, land, dune_type=np.zeros(SHAPE, np.int8),
                               dune_drift=np.full(SHAPE, -1.0), **common)
    plain = {k: v for k, v in base.items() if k != "region_map"}
    assert json.dumps({k: v for k, v in again.items() if k != "region_map"}, sort_keys=True) == \
        json.dumps(plain, sort_keys=True)
    assert (again["region_map"] == base["region_map"]).all()


class _Forge:
    """Names every region from one stem and records it, as NameForge does."""

    def __init__(self):
        self.etymology = {}
        self.drawn = []

    def name(self, kind, key, row=None, col=None, lang=None, bucket=None, draw=None):
        self.drawn.append((kind, key, draw))
        self.etymology.setdefault(bucket, {})[key] = {"name": "Nurak Wastes", "stem": "Nurak", "kind": kind}
        return "Nurak Wastes"


def test_a_sand_sea_is_named_from_its_regions_own_stem():
    from world.physiography import SAND_SEA_FORMS, name_regions
    regions = [{"id": "phys_0001", "naming_kind": "desert", "sand_sea": True},
               {"id": "phys_0002", "naming_kind": "desert"}]
    forge = _Forge()
    name_regions(forge, regions, {"phys_0001": (35, 95), "phys_0002": (32, 95)})
    assert regions[0]["name"] in {form.format(stem="Nurak") for form in SAND_SEA_FORMS}
    assert regions[1]["name"] == "Nurak Wastes"
    # The forge was asked for exactly what it always was: nothing drawn after
    # it can change.
    assert forge.drawn == [("desert", "phys_0001", ("region", 35, 95)),
                           ("desert", "phys_0002", ("region", 32, 95))]
    assert forge.etymology["physiography"]["phys_0001"]["name"] == regions[0]["name"]
    assert forge.etymology["physiography"]["phys_0001"]["kind"] == "desert"


class _Saved:
    def __init__(self, **arrays):
        self.arrays = arrays
        self.files = list(arrays)

    def __getitem__(self, name):
        return self.arrays[name]


def test_the_cell_inspector_reads_the_dune_field():
    from world.cell_inspector import _dune_reading
    data = _Saved(dune_type_id=np.array([[3, 0]], np.int8),
                  dune_drift_deg=np.array([[22.5, -1.0]], np.float32))
    reading = _dune_reading(data, 0, 0, (1, 2))
    assert reading["type"] == "linear"
    assert "running NNE–SSW" in reading["text"]
    assert "high" not in reading["text"]
    assert _dune_reading(data, 0, 1, (1, 2)) is None
    tall = _Saved(dune_type_id=np.array([[3, 0]], np.int8),
                  dune_drift_deg=np.array([[22.5, -1.0]], np.float32),
                  dune_height_m=np.array([[84.0, 0.0]], np.float32))
    reading = _dune_reading(tall, 0, 0, (1, 2))
    assert reading["text"].endswith("Its dunes stand about 80 m high.") and reading["height_m"] == 84.0
    assert _dune_reading(_Saved(), 0, 0, (1, 2)) is None
    script = open(os.path.join(os.path.dirname(__file__), "..", "web", "cell-inspector.js"),
                  encoding="utf-8").read()
    assert "data-cell-dunes" in script


def test_the_gazetteer_states_a_deserts_sand_seas():
    from world.gazetteer import _sand_sea_fact
    fact = _sand_sea_fact({"share": 0.34, "text": "A field of linear dunes running NNE–SSW, along the drift."})
    assert fact["label"] == "Sand seas"
    assert fact["value"].startswith("34% of it under sand: a field of linear dunes running NNE–SSW")
    assert _sand_sea_fact(None) is None


def test_the_sand_seas_map_colours_dune_types_and_strokes_their_crests():
    from world import environment_maps as em
    assert [row["key"] for row in em.categories("dune_fields")] == [row[0] for row in df.DUNE_TYPES[1:]]
    types = np.zeros((12, 24), np.int8)
    types[4:8, 4:12] = df.DUNE_INDEX["transverse"]
    types[4:8, 14:20] = df.DUNE_INDEX["star"]
    drift = np.where(types > 0, 90.0, -1.0)
    land = np.ones(types.shape, bool)
    out = em.calculate("dune_fields", {"elevation": np.ones(types.shape), "land": land,
                                       "dune_type_id": types, "dune_drift_deg": drift})
    assert (out["dune_fields_class"] == types).all()
    crests = out["dune_crests"]
    transverse = crests[crests[:, 4] == df.DUNE_INDEX["transverse"]]
    assert len(transverse) and np.allclose(transverse[:, 0], transverse[:, 2])   # N–S crests
    star = crests[crests[:, 4] == df.DUNE_INDEX["star"]]
    assert len(star) % 3 == 0 and len(star)
    from PIL import Image
    image = Image.new("RGB", (48, 24), "white")
    em.draw_dune_crests(image, crests, 2, selected={"star"})
    assert np.asarray(image)[8:16, 8:24].min() == 255     # transverse hidden
    assert np.asarray(image).min() < 255


def test_the_sand_seas_map_draws_coastal_belts_along_the_shore():
    from world import environment_maps as em
    land = np.zeros((12, 24), bool)
    land[:, :10] = True
    types = np.zeros(land.shape, np.int8)
    types[3:6, 9] = df.COASTAL                        # the east shore of the land
    drift = np.where(types > 0, 270.0, -1.0)
    out = em.calculate("dune_fields", {"elevation": np.ones(land.shape), "land": land,
                                       "dune_type_id": types, "dune_drift_deg": drift})
    assert not out["dune_fields_class"].any(), "a belt is not a cell of sand"
    assert not len(out["dune_crests"])
    coasts = out["dune_coasts"]
    assert len(coasts) == 3 and np.allclose(coasts[:, 0], 10.0) and np.allclose(coasts[:, 2], 10.0)
    from PIL import Image
    image = Image.new("RGB", (48, 24), "white")
    em.draw_dune_coasts(image, coasts, 2, selected={"star"})
    assert np.asarray(image).min() == 255                 # hidden with its category
    em.draw_dune_coasts(image, coasts, 2)
    assert tuple(np.asarray(image)[8, 20]) == df.DUNE_TYPES[df.COASTAL][2]


def test_painted_dunes_face_downwind_and_line_up_on_their_crests(tmp_path):
    from types import SimpleNamespace
    from world import map_illustration as ill
    source = SimpleNamespace(dune_type=np.array([[df.DUNE_INDEX["transverse"], df.DUNE_INDEX["star"]]]),
                             dune_drift=np.array([[270.0, 270.0]]))
    placed = {"x": np.array([103.0, 140.0]), "y": np.array([50.0, 50.0]),
              "width": np.array([20, 20]), "mirror": np.array([False, False])}
    ill._orient_dunes(source, placed, np.array([True, True]), np.array([0, 0]), np.array([0, 1]))
    # Sand drifting west: the slip face is drawn on the west, mirrored.
    assert placed["mirror"].tolist() == [True, False]
    # N–S crests: the transverse dune moved east-west onto a crest row.
    spacing = 20 * ill.DUNE_ROW_SPACING
    assert placed["y"][0] == pytest.approx(50.0)
    assert (placed["x"][0] / spacing) == pytest.approx(round(placed["x"][0] / spacing), abs=1e-9)
    assert placed["x"][1] == 140.0


def test_painted_ridges_follow_the_crests_and_fade_out_of_the_field():
    from world import map_illustration as ill
    fx = (np.arange(64) + 0.5) / 64
    fy = (np.arange(32) + 0.5) / 32
    mottle = np.zeros((32, 64))
    default = np.full((32, 64), 0.25)
    north_south = ill._crest_ridges(np.zeros((32, 64)), np.ones((32, 64)), fx, fy, 64, 32, mottle, default)
    # Crests running north-south: the pattern changes across, not along them.
    assert np.allclose(north_south, north_south[:1])
    assert north_south.std() > 0.1
    outside = ill._crest_ridges(np.zeros((32, 64)), np.zeros((32, 64)), fx, fy, 64, 32, mottle, default)
    assert np.allclose(outside, default)


def test_dunes_run_on_downwind_by_their_age_and_stop_at_water():
    """c = q / H over the Holocene: a low barchan field under a strong drift
    runs on downwind, a tall dune under the same drift barely moves, and the
    run stops where the ground can no longer hold dunes (packet
    docs/scientific-evidence/terrain-limits-2026-11-10)."""
    assert df.migration_km(400.0, 5.0) == pytest.approx(0.07 * 400 / 5 * 10.0)
    assert df.migration_km(400.0, 100.0) < 3.0
    grid = Grid(SHAPE[1], SHAPE[0], 6371.0)
    types = np.zeros(SHAPE, np.int8)
    types[45, 60] = df.DUNE_INDEX["barchan"]
    drift = np.where(types > 0, 90.0, df.NO_DRIFT)
    thickness = np.where(types > 0, 0.4, 0.0)
    east, north = np.full(SHAPE, 4000.0), np.zeros(SHAPE)
    hold = np.ones(SHAPE, bool)
    hold[:, 62] = False
    moved, moved_drift, moved_sand = df.migrate(grid, types, drift, thickness, east, north, hold)
    assert moved[45, 60] and moved[45, 61], "the field runs on and its source still feeds it"
    assert not moved[45, 62:].any(), "water stops it"
    assert moved_drift[45, 61] == 90.0 and moved_sand[45, 61] == pytest.approx(0.4)
    # Plants pin parabolic dunes.
    pinned = np.where(types > 0, df.DUNE_INDEX["parabolic"], 0).astype(np.int8)
    assert (df.migrate(grid, pinned, drift, thickness, east, north, hold)[0] == pinned).all()


def test_the_drift_table_worked_out_ahead_is_the_table(monkeypatch):
    # A build starts it beside its first climate solve (world/override.py).
    monkeypatch.setattr(df, "_TABLE", None)
    direct = df._drift_table()
    monkeypatch.setattr(df, "_TABLE", None)
    df.work_out_ahead()
    ahead = df._drift_table()
    assert ahead is df._TABLE
    for first, second in zip(direct, ahead):
        assert first.dtype == second.dtype and np.array_equal(first, second)


def test_terrain_checkpoint_reuses_only_unmoved_wind_bands(monkeypatch):
    from world.read_cache import ReadCache
    grid = Grid(360, 180, 6371.0)
    shape = (180, 360)
    land = np.ones(shape, dtype=bool)
    winds = [(np.full(shape, 8.), np.zeros(shape))]
    heat = [np.full(shape, 20.)]
    cells = np.array([0, 359, 90 * 360, 179 * 360])
    monkeypatch.setattr(df, "_WANDER_READINGS", ReadCache(1 << 20))
    keep = {}
    cold = df.wandered_regime(grid, winds, land, cells, season_temperatures=heat,
                               rose=True, readings=df._WANDER_READINGS, keep=keep)
    assert all(not arr.flags.writeable for block in keep.values() for arr in block.values())
    df._WANDER_READINGS.clear()
    df.remember_winds({"_wander": keep})
    calls = []
    original = df._wandered_block

    def count(*args):
        calls.extend(args[3])
        return original(*args)

    monkeypatch.setattr(df, "_wandered_block", count)
    def read():
        return df.wandered_regime(grid, winds, land, cells, season_temperatures=heat,
                                  rose=True, readings=df._WANDER_READINGS)

    same = read()
    assert not calls
    for key in cold:
        np.testing.assert_array_equal(cold[key], same[key])
    for field, x, value in ((winds[0][0], -1, -16.), (land, -1, False), (heat[0], 0, -30.)):
        calls.clear()
        field[90, x] = value
        result = read()
        assert calls == [90 * 360]
        expected = df.wandered_regime(grid, winds, land, cells, season_temperatures=heat, rose=True)
        for key in expected:
            np.testing.assert_array_equal(result[key], expected[key])

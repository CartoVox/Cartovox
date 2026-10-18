"""Coastal erosion: waves wear the shores they reach (0.6 by default), 0 is no
step at all, and imported and drawn coasts are held."""

from __future__ import annotations

import dataclasses
import math
from types import SimpleNamespace

import numpy as np
import pytest

from world import coastal_erosion as ce
from world.config import CONFIG, CONFIG_SCHEMA_VERSION, LIMITS
from world.sphere import Grid

W, H = 720, 360


def _grid():
    return Grid(W, H, CONFIG.radius_km)


def _cfg(value: float, **extra):
    return dataclasses.replace(CONFIG, seed=4242, width=W, height=H,
                               coastal_erosion=value, **extra)


def _tec(elev):
    return SimpleNamespace(elevation=elev, land=elev > 0.0,
                           btype=np.zeros(elev.shape, dtype=np.int8),
                           b_intensity=np.zeros(elev.shape),
                           active_margin_km=np.full(elev.shape, 5000.0),
                           igneous_province_intensity=np.zeros(elev.shape))


def _strip_continent(grid):
    """A low continent between 34 and 58 degrees N, both shores ragged.

    In the westerlies, so its west coast faces the swell and its east coast
    is in the lee. Low ground (a coastal plain) is soft rock. The east shore
    is the west shore mirrored, so the two differ only in which way they face.
    """
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    wobble = 4.0 * np.sin(np.deg2rad(lat) * 23.0) + 3.0 * np.sin(np.deg2rad(lat) * 41.0)
    land = (lat > 34) & (lat < 58) & (np.abs(lon) < 40 + wobble)
    elev = np.where(land, 30.0, -3000.0)
    return elev


@pytest.fixture(scope="module")
def world():
    grid = _grid()
    elev = _strip_continent(grid)
    return grid, elev


def test_the_setting_is_wired_and_wears_coasts_by_default():
    assert CONFIG.coastal_erosion == 0.6
    assert LIMITS["coastal_erosion"] == (0.0, 2.0)
    assert CONFIG_SCHEMA_VERSION >= 27


def test_zero_is_no_step_at_all(world):
    grid, elev = world
    tec = _tec(elev)
    before = elev.copy()
    out, report = ce.apply_coastal_erosion(_cfg(0.0), grid, elev, tec)
    assert report is None
    assert out is elev                      # the same object, untouched
    assert np.array_equal(elev, before)
    assert tec.elevation is elev


def test_exposed_shores_retreat_and_sheltered_ones_hold(world):
    grid, elev = world
    tec = _tec(elev.copy())
    out, report = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), tec)
    land0, land1 = elev > 0, out > 0
    cut = land0 & ~land1
    assert report["cells_eroded"] == int(cut.sum()) > 0
    assert report["km2_lost"] > 0
    assert np.array_equal(tec.land, land1)
    assert np.array_equal(tec.elevation, out)
    lon = grid.lon2d_deg
    # The westerlies drive the swell east onto the west coast; the east coast
    # faces downwind and keeps its ground.
    lat = grid.lat2d_deg
    middle = (lat > 40) & (lat < 52)
    # Along the west and east shores (the north and south ones face the
    # same seas from both halves), the west one takes the waves.
    assert (cut & (lon < -30)).sum() > 2 * (cut & (lon > 30)).sum()
    assert (cut & middle & (lon < 0)).sum() > 0
    # At most a stray protruding cell in the lee, reached by the swell's edge.
    assert (cut & middle & (lon > 0)).sum() <= 2
    # Cut ground is a shallow wave-cut platform, not deep sea.
    assert (out[cut] < 0).all() and (out[cut] >= -ce.PLATFORM_M[1] - 1e-6).all()
    # Nothing is ever made land.
    assert not (land1 & ~land0).any()


def test_retreat_is_bounded(world):
    grid, elev = world
    out, report = ce.apply_coastal_erosion(_cfg(2.0), grid, elev.copy(), _tec(elev.copy()))
    cut = (elev > 0) & ~(out > 0)
    cell_km = math.pi * grid.radius_km / grid.h
    most = ce.RETREAT_KM * 2.0 * ce.MAX_DRIVE
    # No cut cell lies further inland than the largest retreat allows.
    from world.terrain_import import coast_distance_cells
    inland = coast_distance_cells(elev > 0, 64)
    assert inland[cut].max() <= math.ceil(most / cell_km - 0.5)
    assert report["land_share_lost"] < 0.2


def test_stronger_setting_wears_more_and_is_deterministic(world):
    grid, elev = world
    one, r1 = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    again, _ = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    two, r2 = ce.apply_coastal_erosion(_cfg(2.0), grid, elev.copy(), _tec(elev.copy()))
    assert np.array_equal(one, again)
    assert r2["cells_eroded"] > r1["cells_eroded"]


def test_a_retrograde_spin_mirrors_which_coast_is_hit(world):
    grid, elev = world
    out, _ = ce.apply_coastal_erosion(
        _cfg(1.0, rotation_direction="retrograde"), grid, elev.copy(), _tec(elev.copy()))
    cut = (elev > 0) & ~(out > 0)
    lon, lat = grid.lon2d_deg, grid.lat2d_deg
    middle = (lat > 40) & (lat < 52)
    assert (cut & (lon > 30)).sum() > 2 * (cut & (lon < -30)).sum()
    assert (cut & middle & (lon > 0)).sum() > 0
    assert (cut & middle & (lon < 0)).sum() <= 2


def test_kept_ground_is_neither_cut_nor_raised(world):
    grid, elev = world
    keep = grid.lon2d_deg < 0
    out, report = ce.apply_coastal_erosion(
        _cfg(2.0), grid, elev.copy(), _tec(elev.copy()), terrain_protection=keep)
    assert np.array_equal(out[keep], elev[keep])
    assert report["held_cells"] == int(keep.sum())
    held = SimpleNamespace(mask=keep)
    out2, _ = ce.apply_coastal_erosion(
        _cfg(2.0), grid, elev.copy(), _tec(elev.copy()), terrain_protection=held)
    assert np.array_equal(out, out2)


def test_hard_exposed_rock_stands_as_a_cliff_and_never_dams_the_land():
    grid = _grid()
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    land = (lat > 35) & (lat < 55) & (lon > -40) & (lon < 40)
    # A gentle ramp up from the west shore to an 800 m upland: hard ground.
    rise = np.clip((lon + 40.0) / 8.0, 0.0, 1.0)
    elev = np.where(land, 20.0 + 780.0 * rise, -3000.0)
    tec = _tec(elev.copy())
    tec.active_margin_km = np.full(elev.shape, 50.0)        # a trench offshore
    out, report = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), tec)
    assert report["cliff_cells"] > 0
    raised = out > elev + 5.0
    assert raised.any()
    # Raised no higher than the cliff a setting of 1 allows.
    assert (out - elev).max() <= ce.CLIFF_M + 1e-6
    # No new hollow: every raised cell has a neighbour at or below it that
    # is sea or lower ground, so water still runs to the sea.
    land1 = out > 0
    for r, c in zip(*np.nonzero(raised)):
        nbrs = [(r, (c - 1) % W), (r, (c + 1) % W)]
        nbrs += [(r - 1, c)] if r > 0 else []
        nbrs += [(r + 1, c)] if r < H - 1 else []
        assert min(out[n] for n in nbrs) <= out[r, c]
        assert land1[r, c]


def test_the_setting_is_described_beside_the_coasts():
    from world import setting_help
    from world.config import config_schema
    help_ = setting_help.help_for("coastal_erosion")
    assert help_["definition_source"] == "authored"
    assert "tectonics" in [s["id"] for s in help_["affects"]]
    assert setting_help.FIELD_INTRODUCED_VERSION["coastal_erosion"] == 27
    assert setting_help.option_label(
        "coastal_erosion", setting_help.unit_for("coastal_erosion", 0.0)) == "Coastal erosion"
    schema = config_schema()
    groups = schema["groups"] if isinstance(schema, dict) else schema
    for group in groups:
        names = [f["name"] for f in group["fields"]]
        if "coastal_erosion" in names:
            assert "coast_raggedness" in names
            break
    else:
        raise AssertionError("coastal_erosion is not in the settings sheet")


# ---------------------------------------------------------------------------
# Imported and drawn coasts are held
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ground", ["reconstruct", "as_supplied"])
def test_an_imported_map_over_the_whole_world_is_left_alone(world, ground):
    """However the author asked for the ground, a map keeps its coast; with
    the whole world held there is nothing for the step to do."""
    grid, elev = world
    cfg = _cfg(ce.MAX_SETTING, terrain_ground=ground)
    sheet = SimpleNamespace(coverage=None, authored_land=elev > 0)
    held = ce.held_ground(cfg, elev, sheet, None)
    assert held is not None and held.all()
    tec = _tec(elev.copy())
    out, report = ce.apply_coastal_erosion(cfg, grid, elev, tec, terrain_protection=held)
    assert report is None and out is elev
    assert not hasattr(tec, "coastal_wear_m")


@pytest.mark.parametrize("ground", ["reconstruct", "as_supplied"])
def test_a_drawn_sheet_keeps_its_coast_and_the_ground_around_it_wears(world, ground):
    """A drawing (or an import) covering part of the world: its own sheet,
    and the land it confirmed, are never cut or raised; the generated ground
    beyond it wears as any other."""
    grid, elev = world
    cfg = _cfg(2.0, terrain_ground=ground)
    coverage = grid.lon2d_deg < -20.0
    authored = (elev > 0) & coverage
    held = ce.held_ground(cfg, elev, SimpleNamespace(coverage=coverage,
                                                     authored_land=authored), None)
    assert np.array_equal(held, coverage)
    out, report = ce.apply_coastal_erosion(cfg, grid, elev.copy(), _tec(elev.copy()),
                                           terrain_protection=held)
    assert np.array_equal(out[coverage], elev[coverage])
    assert report["cells_eroded"] > 0
    # A kept area beside the sheet is held too.
    kept = (grid.lon2d_deg > 30.0)
    both = ce.held_ground(cfg, elev, SimpleNamespace(coverage=coverage, authored_land=None),
                          SimpleNamespace(mask=kept))
    assert np.array_equal(both, coverage | kept)


def test_held_ground_is_nothing_at_zero(world):
    grid, elev = world
    assert ce.held_ground(_cfg(0.0), elev, SimpleNamespace(coverage=None), None) is None


# ---------------------------------------------------------------------------
# Necks: held unless the swell breaches them from both flanks
# ---------------------------------------------------------------------------

def _eastward_swell(grid, spin="prograde"):
    """Waves running due east at full strength in every row."""
    return np.ones(grid.h), np.zeros(grid.h), np.ones(grid.h)


NECK_ROW = int((90 - 47.6) / 0.5)
NECK_COL = W // 2


def _dumbbell(axis: str, length: int = 10):
    """Two low blocks (about 60,000 km² each) joined by a neck one cell wide,
    running east-west (along the swell) or north-south (across it)."""
    elev = np.full((H, W), -3000.0)
    r0, c0, half = NECK_ROW, NECK_COL, length // 2
    if axis == "ew":
        elev[r0, c0 - half:c0 + half] = 20.0
        elev[r0 - 2:r0 + 2, c0 - half - 8:c0 - half] = 20.0
        elev[r0 - 2:r0 + 2, c0 + half:c0 + half + 8] = 20.0
    else:
        elev[r0 - half:r0 + half, c0] = 20.0
        elev[r0 - half - 6:r0 - half, c0 - 4:c0 + 4] = 20.0
        elev[r0 + half:r0 + half + 6, c0 - 4:c0 + 4] = 20.0
    return elev


def _bodies(elev):
    return int(ce._components(elev > 0).max()) + 1


def _rock(neck: float):
    """Hard blocks (the sea does not cut them) and a neck of the given rock."""
    def resistance(cfg, grid, elev, tec):
        rock = np.full(elev.shape, 0.9)
        rock[NECK_ROW - 5:NECK_ROW + 5, NECK_COL - 5:NECK_COL + 5] = neck
        return rock
    return resistance


@pytest.fixture
def eastward(monkeypatch):
    """The swell due east, and rock as :func:`_rock` sets it (a neck is not
    made harder for standing out into the sea, so the guard alone decides)."""
    monkeypatch.setattr(ce, "wave_climate", _eastward_swell)
    monkeypatch.setattr(ce, "resistance", _rock(0.1))
    monkeypatch.setattr(ce, "CAPE_ROCK", 0.0)


def test_a_soft_neck_the_swell_reaches_from_both_flanks_is_breached(eastward):
    grid = _grid()
    elev = _dumbbell("ew", length=4)
    out, report = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    assert _bodies(elev) == 1
    assert report["breaches"] == len(report["breached_necks"]) >= 1
    assert _bodies(out) > 1
    # The strait is cut where the neck was.
    opened = (elev > 0) & ~(out > 0)
    assert opened[NECK_ROW].any()
    # Bounded: no breaches at all when the world is allowed none.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ce, "BREACHES_PER_UNIT", 0)
        kept, none = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    assert none["breaches"] == 0 and _bodies(kept) == 1
    # A neck longer than a breach reaches is held whole.
    long = _dumbbell("ew", length=10)
    held, report = ce.apply_coastal_erosion(_cfg(1.0), grid, long.copy(), _tec(long.copy()))
    assert report["breaches"] == 0 and _bodies(held) == 1


def test_a_neck_attacked_from_one_side_only_holds(eastward, monkeypatch):
    """Across the swell, the lee flank is never reached: the neck is held,
    though the waves would otherwise have cut it through."""
    grid = _grid()
    elev = _dumbbell("ns")
    out, report = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    assert report["breaches"] == 0
    assert report["isthmus_cells_held"] > 0
    assert _bodies(out) == 1
    monkeypatch.setattr(ce, "ISTHMUS_SIDE_KM2", math.inf)
    cut, _ = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    assert _bodies(cut) > 1


def test_a_resistant_isthmus_is_never_severed(eastward):
    """Rock too hard to breach (but soft enough to wear) keeps its isthmus,
    even facing the swell on both flanks at the strongest setting."""
    grid = _grid()
    elev = _dumbbell("ew")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ce, "resistance", _rock(0.4))
        # An open shore worn as hard as one between headlands, so the waves
        # do reach the neck.
        patch.setattr(ce, "BAY_BASE", 1.0)
        out, report = ce.apply_coastal_erosion(_cfg(ce.MAX_SETTING), grid, elev.copy(),
                                               _tec(elev.copy()))
    # The waves would have cut it (the neck is soft enough to wear) ...
    assert report["isthmus_cells_held"] > 0
    # ... but not through rock too hard to breach.
    assert report["breaches"] == 0
    assert _bodies(out) == 1


# ---------------------------------------------------------------------------
# What the step did is saved
# ---------------------------------------------------------------------------

def test_the_wear_is_kept_for_the_archive(world):
    grid, elev = world
    tec = _tec(elev.copy())
    out, report = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), tec)
    wear = tec.coastal_wear_m
    assert wear.dtype == np.float32 and wear.shape == elev.shape
    np.testing.assert_allclose(wear, (out - elev).astype(np.float32))
    cut = (elev > 0) & ~(out > 0)
    assert (wear[cut] < 0).all()
    assert int((wear < 0).sum()) == report["cells_eroded"]
    # Raised only by a cliff, never by a cut.
    assert wear.max() <= ce.CLIFF_M * 1.0 + 1e-3


def test_a_cut_never_raises_a_hollow_behind_the_shore(world):
    """A basin below the platform depth, which the sea reaches once the shore
    in front of it is cut, keeps its own floor."""
    grid, elev = world
    hollow = elev.copy()
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    # A deep enclosed hollow just inside the exposed west coast.
    row = int(np.argmin(np.abs(lat[:, 0] - 45.0)))
    edge = max(int(np.argmax((elev[r] > 0) & (lon[r] > -90))) for r in (row - 1, row, row + 1))
    pit = np.zeros(elev.shape, dtype=bool)
    pit[row, edge + 2:edge + 4] = True          # ringed by land, two cells in
    hollow[pit] = -300.0
    out, _ = ce.apply_coastal_erosion(_cfg(2.0), grid, hollow.copy(), _tec(hollow.copy()))
    assert (out[pit] <= hollow[pit]).all()
    from world.field_schema import FIELD_METADATA, OPTIONAL_FIELDS
    from world.stage_checkpoint import READ, TERRAIN_READ
    assert "coastal_wear_m" in OPTIONAL_FIELDS
    assert FIELD_METADATA["coastal_wear_m"]["units"] == "metres"
    # A rebuild that starts after the ground still has it to save.
    assert "coastal_wear_m" in READ["Tectonics"]
    assert "coastal_wear_m" in TERRAIN_READ["Tectonics"]


# ---------------------------------------------------------------------------
# Differential erosion: bays between headlands, islets and stacks that stand
# ---------------------------------------------------------------------------

def _rock_where(field):
    """A resistance that is ``field`` everywhere, whatever the ground."""
    def resistance(cfg, grid, elev, tec):
        return np.asarray(field, dtype=np.float64)
    return resistance


def _depth_cut(elev, out):
    from world.terrain_import import coast_distance_cells
    inland = coast_distance_cells(elev > 0, 64)
    cut = (elev > 0) & ~(out > 0)
    return inland, cut


def _edges(land):
    return int((land != np.roll(land, 1, axis=1)).sum() + (land[1:] != land[:-1]).sum())


def _straight_coast(grid):
    """Low land east of 40 degrees W between 30 and 60 degrees N: a straight
    west coast in the westerlies."""
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    return np.where((lat > 30) & (lat < 60) & (lon > -40) & (lon < 40), 30.0, -3000.0)


def test_soft_ground_between_hard_headlands_is_cut_into_bays(monkeypatch):
    """Along a straight exposed coast, bands of hard rock stand and the soft
    ground between them is hollowed out; the same coast all of soft rock,
    with nothing hard on it, retreats much less. The coast grows more
    intricate, not smoother."""
    grid = _grid()
    elev = _straight_coast(grid)
    monkeypatch.setattr(ce, "CAPE_ROCK", 0.0)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    hard = np.mod(lat, 3.0) < 1.5           # 1.5 degrees hard, 1.5 soft (~170 km)
    monkeypatch.setattr(ce, "resistance", _rock_where(np.where(hard, 0.9, 0.0)))
    out, _ = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    inland, cut = _depth_cut(elev, out)
    west = (lon < 0) & (lat > 36) & (lat < 54)
    assert not (cut & hard).any()
    bays = inland[cut & west & ~hard]
    assert bays.max() >= 3
    assert _edges(out > 0) > _edges(elev > 0) + 20

    monkeypatch.setattr(ce, "resistance", _rock_where(np.zeros(elev.shape)))
    open_out, _ = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    _, open_cut = _depth_cut(elev, open_out)
    assert int(inland[open_cut & west].max(initial=0)) < bays.max()
    assert (open_cut & west).sum() < (cut & west).sum()


def test_islets_of_hard_or_high_rock_stand_and_low_soft_ones_wear_away(world, monkeypatch):
    grid, elev = world
    monkeypatch.setattr(ce, "CAPE_ROCK", 0.0)
    elev = elev.copy()
    row = int(np.argmin(np.abs(grid.lat_deg - 46.0)))
    cols = {name: int(np.argmin(np.abs(grid.lon_deg - lon)))
            for name, lon in (("low_soft", -100.0), ("high_soft", -110.0),
                              ("low_hard", -120.0))}
    rock = np.zeros(elev.shape)
    for name, col in cols.items():
        elev[row, col] = 200.0 if name == "high_soft" else 5.0
    rock[row, cols["low_hard"]] = 0.5
    monkeypatch.setattr(ce, "resistance", _rock_where(rock))
    out, _ = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    assert out[row, cols["low_soft"]] < 0
    assert out[row, cols["high_soft"]] == elev[row, cols["high_soft"]]
    # Hard rock in the open swell stands, as a cliff.
    assert out[row, cols["low_hard"]] >= elev[row, cols["low_hard"]]


def test_a_hard_headland_cut_off_by_the_sea_stands_as_a_stack(world, monkeypatch):
    """The soft neck of a cape facing the swell goes; its hard tip stays,
    an island off the new shore."""
    grid, elev = world
    monkeypatch.setattr(ce, "CAPE_ROCK", 0.0)
    elev = elev.copy()
    row = int(np.argmin(np.abs(grid.lat_deg - 46.0)))
    coast = int(np.argmax(elev[row] > 0))
    base, tip = coast - 1, coast - 2
    elev[row, base] = elev[row, tip] = 30.0
    rock = np.zeros(elev.shape)
    rock[row, tip] = 0.6
    monkeypatch.setattr(ce, "resistance", _rock_where(rock))
    out, _ = ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    assert out[row, base] < 0
    assert out[row, tip] >= elev[row, tip]


def test_a_cape_is_harder_than_the_shore_around_it(world, monkeypatch):
    """A cape stands out because its rock outlasted the shore: the same soft
    rock is cut on the straight shore and kept at the tip of a cape."""
    grid, elev = world
    captured = {}
    real = ce.retreat_km

    def spy(strength, exposed, soft, headland, confined=None):
        captured.setdefault("soft", soft)
        captured.setdefault("headland", headland)
        return real(strength, exposed, soft, headland, confined)
    monkeypatch.setattr(ce, "resistance", _rock_where(np.zeros(elev.shape)))
    monkeypatch.setattr(ce, "retreat_km", spy)
    ce.apply_coastal_erosion(_cfg(1.0), grid, elev.copy(), _tec(elev.copy()))
    rock = 1.0 - captured["soft"]
    np.testing.assert_allclose(rock, np.clip(ce.CAPE_ROCK * captured["headland"], 0, 1))


def test_the_rock_along_a_coast_alternates_hard_and_soft_at_bay_scale():
    """The seeded lithology swings between rock the sea cannot cut and rock
    it hollows freely, in stretches of a few hundred km, alike on the Quick
    and the Full grid."""
    runs = []
    for w, h in ((720, 360), (1440, 720)):
        grid = Grid(w, h, CONFIG.radius_km)
        flat = np.full((h, w), 20.0)
        cfg = dataclasses.replace(CONFIG, seed=4242, width=w, height=h)
        rock = ce.resistance(cfg, grid, flat, _tec(flat))
        row = rock[h // 4]
        hard = row >= ce.HARD_ROCK
        assert 0.15 < hard.mean() < 0.6
        assert (row <= 0.1).mean() > 0.2
        changes = np.count_nonzero(hard != np.roll(hard, 1))
        cell_km = (2 * math.pi * CONFIG.radius_km / w
                   * math.cos(math.radians(grid.lat_deg[h // 4])))
        runs.append(w / max(changes, 1) * cell_km)
    assert all(100.0 < km < 600.0 for km in runs)
    assert 0.7 < runs[0] / runs[1] < 1.4

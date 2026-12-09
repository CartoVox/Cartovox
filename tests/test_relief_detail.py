"""Relief finer than a cell (world/relief_detail.py) and the categorical
palette family (world/map_appearance.categorical_colors): drawing only,
bounded by the saved heights, laid on the world so tiles and the
antimeridian meet."""
import numpy as np

from world import map_appearance, relief_detail


def _field(seed=3, shape=(24, 48)):
    rng = np.random.default_rng(seed)
    return (rng.normal(0, 900, shape)).astype(np.float32)


def test_no_detail_at_the_whole_worlds_fit():
    gx, gy = np.meshgrid(np.linspace(0, 40, 64), np.linspace(0, 20, 32))
    assert relief_detail.detail(gx, gy, 720, 1.5) is None
    assert relief_detail.detail(gx, gy, 720, 12.0) is not None


def test_detail_is_laid_on_the_world_and_wraps():
    gy = np.linspace(3, 9, 50)
    gx = np.full_like(gy, 2.25)
    here = relief_detail.detail(gx, gy, 720, 20.0)
    round_the_world = relief_detail.detail(gx + 720, gy, 720, 20.0)
    np.testing.assert_allclose(here, round_the_world, atol=1e-5)
    # A tile and its neighbour read the same point alike.
    whole = relief_detail.detail(np.array([[10.3, 11.7]]), np.array([[4.2, 4.2]]), 720, 20.0)
    part = relief_detail.detail(np.array([[11.7]]), np.array([[4.2]]), 720, 20.0)
    assert abs(float(whole[0, 1]) - float(part[0, 0])) < 1e-6


def test_detailed_heights_stay_within_the_saved_heights_round_them():
    field = _field()
    low, high = relief_detail.envelope(field)
    rows, columns = field.shape
    gx, gy = np.meshgrid(np.linspace(0, columns - 1, 400), np.linspace(0, rows - 1, 200))
    noise = relief_detail.detail(gx, gy, columns, 40.0)
    ix = np.clip(np.round(gx).astype(int), 0, columns - 1)
    iy = np.clip(np.round(gy).astype(int), 0, rows - 1)
    base = field[iy, ix]
    out = relief_detail.add(base, noise, low[iy, ix], high[iy, ix], 0.9)
    assert np.all(out <= np.maximum(high[iy, ix], base) + 1e-3)
    assert np.all(out >= np.minimum(low[iy, ix], base) - 1e-3)
    assert float(np.abs(out - base).max()) > 1.0
    # A plain (no relief about it) gains nothing.
    flat = relief_detail.add(np.full(10, 50.0), np.ones(10, dtype=np.float32),
                             np.full(10, 50.0), np.full(10, 50.0), 0.9)
    np.testing.assert_allclose(flat, 50.0)


def test_envelope_bounds_each_cells_neighbours_and_wraps():
    field = _field(seed=5)
    low, high = relief_detail.envelope(field)
    assert np.all(low <= field) and np.all(high >= field)
    assert high[4, 0] >= field[4, -1] and low[4, -1] <= field[4, 0]


def test_class_colours_keep_their_hue_in_one_balanced_family():
    colours = np.array([[255, 0, 0], [0, 74, 255], [255, 235, 59], [40, 40, 40],
                        [245, 245, 245]], dtype=float)
    for style in ("natural", "parchment", "night", "graphical"):
        out = map_appearance.categorical_colors(colours, style)
        assert out.shape == colours.shape
        family = map_appearance.palette_family(style)
        if style in ("natural",):
            lab = map_appearance._to_oklab(out)
            lightness = lab[:, 0]
            low, high = family["lightness"]
            assert np.all(lightness >= low - 0.02) and np.all(lightness <= high + 0.02)
            chroma = np.hypot(lab[:, 1], lab[:, 2])
            assert np.all(chroma <= family["chroma"] + 0.02)
            source = map_appearance._to_oklab(colours)
            for i in range(3):
                hue_in = np.arctan2(source[i, 2], source[i, 1])
                hue_out = np.arctan2(lab[i, 2], lab[i, 1])
                assert abs(np.angle(np.exp(1j * (hue_in - hue_out)))) < 0.2
            # Their order of lightness is kept.
            assert np.argsort(lightness).tolist() == np.argsort(source[:, 0]).tolist()
    assert map_appearance.categorical_hex("#ff0000", "natural").startswith("#")


def test_ridged_detail_does_not_pin_every_crest_to_saved_grid_intersections():
    y, x = np.mgrid[:32, :64]
    at_centres = relief_detail.detail(x, y, 64, 24)
    between = relief_detail.detail(x + .43, y + .29, 64, 24)
    assert at_centres.std() > .8 * between.std()
    assert abs(at_centres.mean() - between.mean()) < .02


def test_dense_and_scattered_relief_match_around_both_torus_seams():
    x, y = np.meshgrid(np.linspace(-1, 1, 32), np.linspace(14, 16, 24))
    dense = relief_detail.detail(x, y, 37, 24, wrap_rows=15)
    row, col = np.mgrid[:24:7, :32:9]
    # Read the same vertices singly across both joins. The odd row count
    # must have the same octave phase on both sides of the tube.
    for r, c in zip(row.flat, col.flat):
        sample = relief_detail.detail(x[r:r+1, c:c+1] + 37, y[r:r+1, c:c+1] - 15,
                                      37, 24, wrap_rows=15)
        np.testing.assert_allclose(sample[0, 0], dense[r, c], atol=1e-6)

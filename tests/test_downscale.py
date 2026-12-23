"""Regional re-simulation: more simulation inside a window, not more pixels.

Everything else that sharpens a zoomed view sharpens the drawing. This gives
the model something new to say inside one 26 km cell, by generating sub-grid
relief and then *solving* climate and hydrology on it.

The line between the two halves is what these tests defend:

* the generated half is **conservative** — the fine field averages back to
  the coarse field exactly, so the global simulation is never contradicted;
* it is **locally scaled** — a plain stays a plain, a range gets mountains;
* it is **deterministic** — the same window redrawn twice is the same ground;
* the solved half is real — the lapse rate is the configured one, rainfall is
  redistributed rather than manufactured, and water runs downhill.
"""

import math
import unittest

import numpy as np

from world import downscale as ds


def ramp_world(height=60, width=120):
    """A coarse world: ocean, a coastal plain, and a rough upland."""
    elevation = np.full((height, width), -2000.0)
    elevation[20:45, 20:100] = 120.0
    rng = np.random.default_rng(5)
    elevation[24:40, 45:80] = 2200.0 + rng.normal(0.0, 700.0, (16, 35))
    return elevation


def fields_for(elevation):
    height, width = elevation.shape
    latitude = np.linspace(90, -90, height)[:, None]
    return {
        "elevation": elevation,
        "temp_annual": 28.0 - 0.55 * np.abs(latitude) + np.zeros((1, width)),
        "precip_annual": np.full(elevation.shape, 900.0),
        "wind_u": np.full(elevation.shape, 8.0),
        "wind_v": np.full(elevation.shape, 0.0),
    }


class HelperTests(unittest.TestCase):
    def test_block_mean_and_expand_are_inverse_in_the_mean(self):
        field = np.arange(24, dtype=float).reshape(4, 6)
        expanded = ds._expand(field, 3)
        self.assertEqual(expanded.shape, (12, 18))
        self.assertTrue(np.allclose(ds._block_mean(expanded, 3), field))

    def test_bilinear_preserves_a_constant_field(self):
        field = np.full((5, 7), 42.0)
        self.assertTrue(np.allclose(ds._bilinear(field, 4), 42.0))

    def test_fbm_is_mean_zero_and_deterministic(self):
        noise = ds._fbm(np.random.default_rng(1), (32, 48))
        self.assertAlmostEqual(float(noise.mean()), 0.0, places=9)
        again = ds._fbm(np.random.default_rng(1), (32, 48))
        self.assertTrue(np.array_equal(noise, again))

    def test_a_higher_start_frequency_puts_energy_at_finer_scales(self):
        # An fBm started at two features across is nearly all low frequency,
        # and low frequency is exactly what the mean-preserving correction
        # takes away again.
        def sub_block_std(field, scale):
            h, w = field.shape
            return float(field.reshape(h // scale, scale, w // scale,
                                       scale).std(axis=(1, 3)).mean())
        coarse_start = ds._fbm(np.random.default_rng(2), (64, 64), start=2)
        fine_start = ds._fbm(np.random.default_rng(2), (64, 64), start=16)
        self.assertGreater(sub_block_std(fine_start, 4),
                           sub_block_std(coarse_start, 4) * 2.0)

    def test_steepest_descent_is_zero_on_a_plane_and_positive_on_a_slope(self):
        flat = np.full((6, 6), 100.0)
        self.assertTrue(np.allclose(ds._steepest_descent(flat, 1.0), 0.0))
        slope = np.tile(np.arange(6, dtype=float) * 100.0, (6, 1))
        self.assertGreater(float(ds._steepest_descent(slope, 1.0).max()), 0.0)


class ConservationTests(unittest.TestCase):
    """The global simulation is elaborated, never contradicted."""

    def test_the_fine_field_averages_back_to_the_coarse_field_exactly(self):
        coarse = ramp_world()
        for scale in ds.ALLOWED_SCALES:
            refined = ds.refine_elevation(
                coarse, scale, np.random.default_rng(3))["elevation"]
            error = np.max(np.abs(ds._block_mean(refined, scale) - coarse))
            self.assertLess(float(error), 1e-6, f"scale {scale}")

    def test_conservation_survives_the_whole_pipeline_including_erosion(self):
        # Erosion moves a great deal of rock; the coarse means still hold.
        result = ds.downscale_window(
            fields_for(ramp_world()), bounds=(30.0, 10.0, -40.0, -10.0),
            scale=4, seed=11)
        self.assertEqual(result["conservation"]["max_block_mean_error_m"], 0.0)

    def test_refinement_is_scaled_by_the_relief_already_present(self):
        # A plain must stay a plain.
        flat = np.full((40, 40), 200.0)
        refined = ds.refine_elevation(
            flat, 4, np.random.default_rng(4))["elevation"]
        self.assertLess(float(refined.std()), 1.0)

        rough = ramp_world()
        detail = ds.refine_elevation(
            rough, 4, np.random.default_rng(4))["detail"]
        self.assertGreater(float(detail.std()), 10.0)


class RefinementTests(unittest.TestCase):
    def test_refining_adds_relief_the_coarse_grid_could_not_resolve(self):
        def sub_block_std(field, scale):
            h, w = field.shape
            return float(field.reshape(h // scale, scale, w // scale,
                                       scale).std(axis=(1, 3)).mean())
        coarse = ramp_world()
        scale = 4
        refined = ds.refine_elevation(
            coarse, scale, np.random.default_rng(6))
        plain = sub_block_std(refined["base"], scale)
        detailed = sub_block_std(refined["elevation"], scale)
        self.assertGreater(detailed, plain * 1.5)

    def test_detail_strength_does_not_step_at_a_saved_cell_edge(self):
        # CZ1: the amplitude was expanded per block, so a cell beside a peak
        # drew rough ground and the next one smooth, with a straight seam
        # between them; zoomed in, the World map showed the saved cells as
        # rectangles. The roughness either side of the edge of a peak's
        # reach now differs by a little, not by tens of times.
        scale = 8
        coarse = np.zeros((17, 25))
        coarse[8, 12] = 2000.0
        east = 14 * scale  # the east edge of the peak's 3 x 3 reach
        for seed in range(5):
            refined = ds.refine_elevation(coarse, scale, np.random.default_rng(seed))
            band = (refined["elevation"] - refined["base"])[7 * scale:10 * scale]
            rough = np.sqrt(np.mean(np.diff(band, 2, axis=0) ** 2, axis=0))
            self.assertLess(float(rough[east - 1] / rough[east]), 3.0, f"seed {seed}")

    def test_a_window_rim_does_not_read_the_opposite_edge_as_relief(self):
        # Wrapped round the window, the flat east rim took the west rim's
        # mountains as its own relief and was roughened by hundreds of metres.
        scale = 4
        coarse = np.full((12, 16), 50.0)
        coarse[:, 0] = 3000.0
        refined = ds.refine_elevation(coarse, scale, np.random.default_rng(9))
        rim = refined["detail"][:, -scale:]
        self.assertLess(float(np.abs(rim).max()), 1.0)

    def test_the_same_window_regenerates_the_same_ground(self):
        fields = fields_for(ramp_world())
        bounds = (30.0, 10.0, -40.0, -10.0)
        first = ds.downscale_window(fields, bounds=bounds, scale=4, seed=11)
        again = ds.downscale_window(fields, bounds=bounds, scale=4, seed=11)
        self.assertTrue(np.array_equal(first["elevation"],
                                       again["elevation"]))

    def test_a_different_world_gets_different_ground(self):
        fields = fields_for(ramp_world())
        bounds = (30.0, 10.0, -40.0, -10.0)
        first = ds.downscale_window(fields, bounds=bounds, scale=4, seed=11)
        other = ds.downscale_window(fields, bounds=bounds, scale=4, seed=12)
        self.assertFalse(np.array_equal(first["elevation"],
                                        other["elevation"]))


class ClimateTests(unittest.TestCase):
    """The solved half, on the generated terrain."""

    def test_temperature_follows_the_configured_lapse_rate(self):
        coarse_temp = np.full((10, 10), 10.0)
        coarse_elevation = np.zeros((10, 10))
        fine_elevation = np.full((20, 20), 1000.0)
        fine = ds.downscale_temperature(coarse_temp, fine_elevation,
                                        coarse_elevation, 2, 6.2)
        self.assertAlmostEqual(float(fine.mean()), 10.0 - 6.2, places=6)

    def test_a_valley_is_warmer_than_the_ridge_above_it(self):
        result = ds.downscale_window(
            fields_for(ramp_world()), bounds=(30.0, 10.0, -40.0, -10.0),
            scale=4, seed=11)
        elevation, temperature = result["elevation"], result["temperature_c"]
        # On the ground: over the sea the air stands at the surface, so the
        # sea's floor says nothing about how warm it is.
        land = result["land"]
        high = land & (elevation > np.percentile(elevation[land], 90))
        # At or below: the valley floors cut down to the sea stand level,
        # and strictly below their level only stray rim cells were left.
        low = land & (elevation <= np.percentile(elevation[land], 10))
        self.assertGreater(float(temperature[low].mean()),
                           float(temperature[high].mean()))

    def test_rainfall_is_redistributed_and_never_manufactured(self):
        # A ridge, not a uniform ramp: a constant slope enhances everywhere
        # equally, which after conservation is correctly a no-op.
        coarse = np.full((20, 20), 800.0)
        profile = np.concatenate([np.arange(40, dtype=float),
                                  np.arange(40, dtype=float)[::-1]]) * 80.0
        elevation = np.tile(profile, (80, 1))
        plain = ds.downscale_precipitation(coarse, elevation, 4)
        blown = ds.downscale_precipitation(
            coarse, elevation, 4, np.full((20, 20), 10.0),
            np.zeros((20, 20)), 6.0)
        # The water is put back over a couple of saved cells, not over the
        # window: on one ridge filling the window it is within a tenth.
        self.assertAlmostEqual(float(blown.sum()), float(plain.sum()),
                               delta=float(plain.sum()) * 0.1)
        self.assertGreater(float(blown.std()), float(plain.std()))

    def test_two_overlapping_windows_rain_alike_where_they_overlap(self):
        # Ridges every few cells under a steady wind; a second window starts
        # eight saved cells in. Away from both windows' edges they rain the
        # same: the budget was the window's total, and it differed.
        rng = np.random.default_rng(3)
        coarse = 600.0 + 400.0 * rng.random((24, 40))
        y, x = np.indices((96, 160))
        elevation = 900.0 * np.sin(x / 5.0) ** 2 + 300.0 * np.cos(y / 7.0) + 40.0 * x
        wind = np.full((24, 40), 10.0), np.zeros((24, 40))
        whole = ds.downscale_precipitation(coarse, elevation, 4, *wind, 6.0)
        part = ds.downscale_precipitation(coarse[:, 8:], elevation[:, 32:], 4,
                                          wind[0][:, 8:], wind[1][:, 8:], 6.0)
        inner = (slice(24, -24), slice(24, -24))
        self.assertTrue(np.allclose(whole[:, 32:][inner], part[inner], rtol=1e-3))

    def test_without_a_wind_field_no_direction_is_asserted(self):
        coarse = np.full((10, 10), 500.0)
        elevation = np.tile(np.arange(40, dtype=float) * 50.0, (40, 1))
        plain = ds.downscale_precipitation(coarse, elevation, 4)
        self.assertTrue(np.allclose(plain, ds._bilinear(coarse, 4)))


class HydrologyTests(unittest.TestCase):
    def test_filling_removes_a_pit_but_keeps_a_slope(self):
        elevation = np.tile(np.arange(10, dtype=float) * 100.0, (10, 1))
        elevation[5, 5] = -500.0
        drains = np.zeros(elevation.shape, dtype=bool)
        drains[:, 0] = True
        filled = ds.fill_depressions(elevation, drains)
        self.assertGreater(float(filled[5, 5]), -500.0)
        self.assertTrue(np.all(filled >= elevation - 1e-9))

    def test_water_never_runs_uphill_after_filling(self):
        rng = np.random.default_rng(8)
        elevation = rng.normal(500.0, 200.0, (30, 30))
        drains = np.zeros(elevation.shape, dtype=bool)
        drains[0, :] = drains[-1, :] = True
        drains[:, 0] = drains[:, -1] = True
        filled = ds.fill_depressions(elevation, drains)
        flow = ds.accumulate_flow(filled, np.ones(elevation.shape, bool),
                                  np.ones(elevation.shape))
        receiver = flow["receiver"]
        flat = filled.reshape(-1)
        moved = receiver.reshape(-1)
        has_target = moved >= 0
        self.assertTrue(np.all(
            flat[moved[has_target]] <= flat[has_target] + 1e-9))

    def test_accumulation_grows_downstream_and_conserves_the_total(self):
        # Height falls with row index, so water runs toward the last row.
        elevation = np.repeat(
            (np.arange(12, dtype=float)[::-1] * 100.0)[:, None], 12, axis=1)
        drains = np.zeros(elevation.shape, dtype=bool)
        drains[-1, :] = True
        filled = ds.fill_depressions(elevation, drains)
        flow = ds.accumulate_flow(filled, np.ones(elevation.shape, bool),
                                  np.ones(elevation.shape))
        accumulation = flow["accumulation"]
        self.assertGreater(float(accumulation[-1].sum()),
                           float(accumulation[0].sum()))
        self.assertGreaterEqual(float(accumulation.max()), 12.0)

    def test_the_window_grows_a_dendritic_network_not_noise(self):
        result = ds.downscale_window(
            fields_for(ramp_world()), bounds=(30.0, 10.0, -40.0, -10.0),
            scale=8, seed=11)
        rivers = result["is_river"]
        self.assertGreater(int(rivers.sum()), 50)
        neighbours = sum(np.roll(np.roll(rivers, dy, 0), dx, 1).astype(int)
                         for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                         if (dy, dx) != (0, 0))
        degree = neighbours[rivers]
        # Channels are threads: most cells continue a few ways, not eight,
        # which is what a saturated blob would look like.
        self.assertGreater(float(np.mean(degree <= 5)), 0.60)
        self.assertLess(float(rivers.mean()), 0.35,
                        "the whole window should not be channel")

    def test_catchments_span_a_real_hierarchy(self):
        result = ds.downscale_window(
            fields_for(ramp_world()), bounds=(30.0, 10.0, -40.0, -10.0),
            scale=8, seed=11)
        accumulation = result["flow_accumulation_km2"][result["is_river"]]
        if accumulation.size:
            self.assertGreater(float(accumulation.max()),
                               float(accumulation.min()) * 20.0)


class ErosionTests(unittest.TestCase):
    def test_erosion_lowers_ground_and_never_raises_it(self):
        elevation = ramp_world()[20:44, 40:88].astype(float)
        land = np.ones(elevation.shape, dtype=bool)
        drains = np.zeros(elevation.shape, dtype=bool)
        drains[0, :] = drains[-1, :] = True
        drains[:, 0] = drains[:, -1] = True
        area = np.full(elevation.shape, 40.0)
        carved = ds.erode(elevation, land, drains, area, 6.6)["elevation"]
        self.assertTrue(np.all(carved <= elevation + 1e-9))
        self.assertLess(float(carved.mean()), float(elevation.mean()))

    def test_a_carved_channel_is_one_groove_at_any_heading(self):
        # A V-shaped valley falling along a heading; its channel carved, then
        # the lowest ground within a cell and a half of the valley's axis
        # read along it, eight samples a cell, as the shaded relief draws it
        # (bilinear between cells). A channel stepping diagonally was a
        # string of pits touching at their corners, and every channel's
        # floor rose and fell from cell to cell: 104 rises and falls along
        # the 45 degree channel, 42 along the 0 degree one.
        import cv2

        size = 97
        centre = (size - 1) / 2

        def bottom(heading):
            a = math.radians(heading)
            ys, xs = np.indices((size, size)).astype(float)
            along = (xs - centre) * math.cos(a) + (ys - centre) * math.sin(a)
            across = -(xs - centre) * math.sin(a) + (ys - centre) * math.cos(a)
            ground = (2000.0 - 3.0 * along + 10.0 * np.abs(across)
                      + np.random.default_rng(3).normal(0.0, 0.3, (size, size)))
            drains = np.zeros(ground.shape, dtype=bool)
            drains[0, :] = drains[-1, :] = drains[:, 0] = drains[:, -1] = True
            carved = ds.erode(ground, np.ones(ground.shape, dtype=bool), drains,
                              np.ones(ground.shape), 1.0,
                              relief=np.full(ground.shape, 800.0))["elevation"]
            steps = np.arange(-0.38 * size, 0.38 * size, 0.125)
            low = None
            for offset in np.linspace(-1.5, 1.5, 25):
                x = centre + steps * math.cos(a) - offset * math.sin(a)
                y = centre + steps * math.sin(a) + offset * math.cos(a)
                line = cv2.remap(carved.astype(np.float32), x.astype(np.float32)[None],
                                 y.astype(np.float32)[None], cv2.INTER_LINEAR)[0]
                low = line if low is None else np.minimum(low, line)
            return low

        def turns(profile, tolerance=1.0):
            count, ref, direction = 0, profile[0], 0
            for value in profile[1:]:
                if direction >= 0 and value < ref - tolerance:
                    count += direction > 0
                    direction, ref = -1, value
                elif direction <= 0 and value > ref + tolerance:
                    count += direction < 0
                    direction, ref = 1, value
                elif (direction > 0 and value > ref) or (direction < 0 and value < ref):
                    ref = value
            return count

        straight = bottom(0.0)
        for heading in (0.0, 45.0, 30.0):
            profile = bottom(heading)
            self.assertLessEqual(turns(profile), turns(straight) + 2, heading)
            self.assertLess(float(np.clip(np.diff(profile), 0.0, None).sum()), 25.0, heading)

    def test_erosion_on_a_world_with_no_land_is_a_no_op(self):
        elevation = np.full((10, 10), -500.0)
        land = np.zeros(elevation.shape, dtype=bool)
        carved = ds.erode(elevation, land, np.ones(elevation.shape, bool),
                          np.ones(elevation.shape), 5.0)
        self.assertTrue(np.array_equal(carved["elevation"], elevation))

    def test_zero_passes_leaves_the_terrain_alone(self):
        elevation = ramp_world()[20:40, 40:80].astype(float)
        land = np.ones(elevation.shape, dtype=bool)
        carved = ds.erode(elevation, land, np.zeros(elevation.shape, bool),
                          np.ones(elevation.shape), 5.0, passes=0)
        self.assertTrue(np.array_equal(carved["elevation"], elevation))


class ContractTests(unittest.TestCase):
    def test_only_the_declared_scales_are_accepted(self):
        fields = fields_for(ramp_world())
        for bad in (0, 1, 3, 5, 64, -2):
            with self.assertRaises(ValueError, msg=str(bad)):
                ds.downscale_window(fields, bounds=(30.0, 10.0, -40.0, -10.0),
                                    scale=bad, seed=1)

    def test_a_window_is_clamped_to_the_sphere(self):
        north, south, west, east = ds.window_bounds(89.0, 179.0, 40.0)
        self.assertLessEqual(north, 90.0)
        self.assertGreaterEqual(south, -90.0)
        self.assertAlmostEqual(north - south, 40.0, places=6)

    def test_an_absurd_span_is_clamped_rather_than_refused(self):
        north, south, _w, _e = ds.window_bounds(0.0, 0.0, 999.0)
        self.assertAlmostEqual(north - south, ds.MAX_SPAN_DEG, places=6)
        north, south, _w, _e = ds.window_bounds(0.0, 0.0, 0.01)
        self.assertAlmostEqual(north - south, ds.MIN_SPAN_DEG, places=6)

    def test_the_result_says_what_was_generated_and_what_was_solved(self):
        result = ds.downscale_window(
            fields_for(ramp_world()), bounds=(30.0, 10.0, -40.0, -10.0),
            scale=4, seed=11)
        provenance = result["provenance"]
        self.assertEqual(provenance["generated"], ["elevation detail"])
        self.assertEqual(provenance["solved_on_generated_terrain"],
                         ["drainage", "precipitation", "temperature"])
        self.assertIn("mean-preserving", provenance["note"])

    def test_the_summary_states_its_own_limits(self):
        result = ds.downscale_window(
            fields_for(ramp_world()), bounds=(30.0, 10.0, -40.0, -10.0),
            scale=4, seed=11)
        summary = ds.summarise(result)
        self.assertTrue(any("upstream area" in line
                            for line in summary["limits"]))
        for value in summary.values():
            self.assertNotIsInstance(value, np.ndarray)

    def test_a_window_with_no_climate_still_re_simulates_terrain(self):
        result = ds.downscale_window(
            {"elevation": ramp_world()}, bounds=(30.0, 10.0, -40.0, -10.0),
            scale=4, seed=11)
        self.assertIsNone(result["temperature_c"])
        self.assertIsNone(result["precip_mm"])
        self.assertGreater(result["elevation"].size, 0)
        self.assertEqual(result["provenance"]["solved_on_generated_terrain"],
                         ["drainage"])


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# Rectangles: the map's HD region asks for a box, not a centre and a span
# ---------------------------------------------------------------------------

def test_clamp_bounds_keeps_the_centre_and_the_span_limits():
    north, south, west, east = ds.clamp_bounds(12.0, 2.0, 30.0, 50.0)
    assert (north, south, west, east) == (12.0, 2.0, 30.0, 50.0)
    # Too small a side grows around its centre; too large a side shrinks.
    north, south, west, east = ds.clamp_bounds(1.0, 0.0, 0.0, 0.5)
    assert north - south == ds.MIN_SPAN_DEG and east - west == ds.MIN_SPAN_DEG
    assert (north + south) / 2 == 0.5 and (west + east) / 2 == 0.25
    north, south, west, east = ds.clamp_bounds(60.0, -60.0, -100.0, 100.0)
    assert north - south == ds.MAX_SPAN_DEG and east - west == ds.MAX_SPAN_DEG
    # A box against the pole slides inward rather than off the sphere.
    north, south, _west, _east = ds.clamp_bounds(95.0, 80.0, 0.0, 10.0)
    assert north == 90.0 and south == 75.0
    # Swapped corners are accepted; the antimeridian is crossed eastward.
    assert ds.clamp_bounds(0.0, 10.0, 5.0, 0.0)[:2] == (10.0, 0.0)
    _north, _south, west, east = ds.clamp_bounds(10.0, -10.0, 170.0, -170.0)
    assert east - west == 20.0 and west < -180.0 < east or (west == 170.0)


def test_fit_scale_serves_a_large_window_coarser_within_the_cell_budget():
    # A 1440 x 720 grid: a 10-degree box is small enough for 8x ...
    assert ds.fit_scale((5.0, -5.0, 0.0, 10.0), 8, 720, 1440) == 8
    # ... a 60-degree box is not, and drops to what the budget allows.
    served = ds.fit_scale((30.0, -30.0, 0.0, 60.0), 8, 720, 1440)
    assert served in ds.ALLOWED_SCALES and served < 8
    rows = 60.0 / 0.25 + 2 * ds.MARGIN_CELLS
    assert rows * rows * served * served <= ds.MAX_FINE_CELLS
    with unittest.TestCase().assertRaises(ValueError):
        ds.fit_scale((5.0, -5.0, 0.0, 10.0), 3, 720, 1440)


def test_a_bounded_window_is_served_once_and_drawn_in_every_style(tmp_path):
    from PIL import Image

    from tests.professionalization_world import build_professionalization_world

    world = build_professionalization_world(tmp_path)
    ds._RECENT.clear()
    first = ds.resimulate_bounds(str(world), 20.0, 0.0, -30.0, 0.0, 2)
    assert first["scale"] == 2 and first["requested_scale"] == 2
    assert tuple(first["bounds"]) == ds.clamp_bounds(20.0, 0.0, -30.0, 0.0)
    assert ds.resimulate_bounds(str(world), 20.0, 0.0, -30.0, 0.0, 2) is first, \
        "the JSON summary and the image drawn from one request share one simulation"
    assert ds.resimulate_bounds(str(world), 20.0, 0.0, -30.0, 0.0, 4) is not first
    summary = ds.summarise(first)
    assert summary["bounds"] == first["bounds"] and "elevation" not in summary
    sizes = set()
    for style in ds.WINDOW_STYLES:
        path = ds.render_window(first, str(tmp_path / f"hd-{style}.png"),
                                max_width=400, style=style)
        with Image.open(path) as image:
            sizes.add(image.size)
            assert image.mode == "RGB"
    assert len(sizes) == 1, "every style draws the same window at the same size"
    with unittest.TestCase().assertRaises(ValueError):
        ds.render_window(first, str(tmp_path / "bad.png"), style="sepia")


def test_the_maps_real_detail_offer_knows_the_widest_window():
    """The offer hides its button past the widest window the HD region
    re-simulates whole; it must agree with the server about that width."""
    import re
    from pathlib import Path
    source = (Path(__file__).parents[1] / "web" / "map-extras.js").read_text(encoding="utf-8")
    shown = re.search(r"REAL_DETAIL_MAX_SPAN_DEG = (\d+(?:\.\d+)?);", source)
    assert shown and float(shown.group(1)) == ds.MAX_SPAN_DEG


def wobbly_coast_fields():
    """A coarse continent with a crinkled coast and a steep shelf."""
    rows, cols = np.indices((90, 180))
    reach = (22 + 2.5 * np.sin(cols / 2.0) + 1.5 * np.cos(rows / 1.7)
             - np.hypot(rows - 45, (cols - 90) / 1.6))
    elevation = np.where(reach > 0, 60 + 30 * np.minimum(reach, 8),
                         np.maximum(-3000.0, -40.0 + 400.0 * reach))
    return {"elevation": elevation, "land": (elevation > 0).astype(float)}


def _alone(mask):
    """Cells of `mask` with none of their eight neighbours in it."""
    return mask & (ds._neighbours(mask) == 0)


def test_a_refined_coast_draws_a_clean_shelf_not_speckle(tmp_path):
    """The pale fringe: the generated floor flickers by tens of metres from
    one fine cell to the next, and the sea colour, steepest near 0 m, drew it
    as salt and pepper along every coast. The plate's shallows are shapes."""
    import cv2
    from PIL import Image

    fields = wobbly_coast_fields()
    for scale in (4, 8):
        result = ds.downscale_window(fields, bounds=(10.0, -10.0, -86.0, -50.0),
                                     scale=scale, seed=11)
        land, elevation = result["land"], result["elevation"]
        sea = ~land
        distance = cv2.distanceTransform(sea.astype(np.uint8), cv2.DIST_L2, 3)
        fringe = sea & (distance > 1) & (distance <= 2 * scale)
        fringe[:2] = fringe[-2:] = False
        fringe[:, :2] = fringe[:, -2:] = False
        assert fringe.sum() > 200

        def lone_in_fringe(depth):
            # The shallows classes the plate draws: the palest water, the
            # shelf's tint, the slope and the deep.
            bands = np.digitize(np.minimum(depth, 0.0), [-600.0, -260.0, -60.0])
            return sum(int((_alone(sea & (bands == band)) & fringe).sum()) for band in range(4))

        assert lone_in_fringe(elevation) > 0, "the generated floor itself is rough"
        drawn = ds.drawn_seabed(elevation, land, scale)
        assert lone_in_fringe(drawn) == 0
        assert np.array_equal(drawn[land], elevation[land]), "the land is drawn as it is"
        assert drawn[sea].max() < 0.0
        # And on the plate itself: no sea pixel stands out from its 3 x 3.
        path = ds.render_window(result, str(tmp_path / f"coast-{scale}.png"), max_width=10_000)
        with Image.open(path) as image:
            pixels = np.asarray(image.convert("RGB"))
        median = cv2.medianBlur(pixels, 3).astype(float)
        speckle = np.abs(pixels.astype(float) - median).sum(axis=-1)
        assert speckle[fringe].mean() < 3.0
        assert result["conservation"]["max_block_mean_error_m"] == 0.0


def test_a_lone_islet_in_the_sea_is_sunk_and_its_cell_keeps_its_mean():
    from types import SimpleNamespace

    from world.regional_coasts import KINDS

    scale = 4
    coarse_land = np.array([[False, False], [False, True]])
    z = np.full((8, 8), -40.0)
    z[4:, 4:] = 30.0
    z[1, 1] = 12.0      # alone in a parent sea cell: sunk
    z[1, 6] = 9.0       # a cay the coast forms raised: kept
    # Alone too, but its parent cell's sea has no depth to spare: kept.
    z[4:8, 0:4] = -0.5
    z[6, 1] = 5.0
    kind = np.zeros(z.shape, dtype=np.int8)
    kind[1, 6] = KINDS["cay"]
    shaped = SimpleNamespace(kind=kind, hold=None, water=np.zeros(z.shape, dtype=bool))
    out, sunk = ds.sink_islets(z, scale, sea_level=0.0, coarse_land=coarse_land,
                               held=np.zeros(z.shape, dtype=bool), shaped=shaped)
    assert sunk == 1
    assert out[1, 1] == -1.0 and out[1, 6] == 9.0 and out[6, 1] == 5.0
    np.testing.assert_allclose(ds._block_mean(out, scale), ds._block_mean(z, scale), atol=1e-9)
    assert not ((out > 0.0) & (z <= 0.0)).any(), "no new land rises"
    assert np.array_equal(out[4:, 4:], z[4:, 4:]), "the parent's land is left alone"


def test_reefs_are_drawn_as_shapes_not_single_cells():
    mask = np.zeros((9, 9))
    mask[1, 1] = 1.0                    # a stray cell
    mask[4, :] = 1.0                    # a rim one cell wide
    mask[6:9, 5:8] = 1.0
    mask[7, 6] = 0.0                    # a hole in a patch
    drawn = ds.as_shapes(mask) > 0.5
    assert not drawn[1, 1]
    assert drawn[4, :].all()
    assert drawn[6:9, 5:8].all()


def _drawn_window():
    """A small re-simulated window by hand: an island with one river from
    its middle to the sea, cell by cell."""
    height, width = 24, 32
    yy, xx = np.mgrid[:height, :width]
    land = (xx - 16) ** 2 + ((yy - 12) * 1.3) ** 2 < 90
    elevation = np.where(land, 200.0 - 10 * np.hypot(xx - 16, yy - 12), -800.0)
    rivers = np.zeros_like(land)
    receiver = np.full(land.shape, -1, dtype=np.int64)
    for column in range(16, 25):
        rivers[12, column] = land[12, column]
        receiver[12, column] = 12 * width + column + 1
    flow = np.where(rivers, 50.0 + 20 * (xx - 16), 0.0)
    return {"land": land, "elevation": elevation, "is_river": rivers, "receiver": receiver,
            "flow_accumulation_km2": flow, "filled_elevation": elevation,
            "channel_threshold_km2": 40.0, "scale": 4, "km_per_cell": 3.0}


def test_a_carved_valley_is_drawn_without_flat_octagons_on_the_relief_plate():
    # An island with a channel cut down a diagonal, its corner cells level
    # with the step above them as erosion's last pass leaves them, and a
    # run of cells standing level. Held within the four cells round each
    # pixel, the plate's surface was cut flat wherever it dipped past a
    # cell, in the valley and over every level cell, and the light drew
    # each flat as a small octagon. Now no pixel above the sea is drawn
    # dead flat, and none dips below the datum.
    window = _drawn_window()
    elevation = window["elevation"].copy()
    land = window["land"]
    for step in range(7):
        row, column = 6 + step, 11 + step
        elevation[row, column] -= 40.0 - 3.0 * step
    for step in range(6):
        row, column = 6 + step, 11 + step
        level = max(elevation[row, column], elevation[row + 1, column + 1])
        elevation[row, column + 1] = min(elevation[row, column + 1], level)
        elevation[row + 1, column] = min(elevation[row + 1, column], level)
    elevation[16, 12:16] = elevation[16, 12]
    window = dict(window, elevation=elevation)
    drawn = ds._drawn(window, 8, relief_plate=True)
    z, inside = drawn["elevation"], drawn["land"]
    flat = np.zeros(z.shape, dtype=bool)
    flat[1:-1, 1:-1] = ((z[1:-1, 1:-1] == z[:-2, 1:-1]) & (z[1:-1, 1:-1] == z[2:, 1:-1])
                        & (z[1:-1, 1:-1] == z[1:-1, :-2]) & (z[1:-1, 1:-1] == z[1:-1, 2:]))
    assert int((flat & inside).sum()) == 0
    assert float(z[inside].min()) >= 0.0


def test_a_window_is_drawn_for_the_screen_with_its_rivers_and_coast_as_lines(tmp_path):
    from PIL import Image
    result = _drawn_window()
    assert ds.drawing_factor(result, None) == 1
    assert ds.drawing_factor(result, 200) == 7
    assert ds.drawing_factor(result, 10 ** 6) == ds.MAX_DRAWN_FACTOR
    out = tmp_path / "plate.png"
    ds.render_window(result, str(out), pixels=200)
    with Image.open(out) as image:
        assert image.width == 32 * 7
        pixels = np.asarray(image.convert("RGB")).reshape(-1, 3)
    # No river pixel is painted: the rivers are lines.
    assert not np.any(np.all(pixels == (64, 118, 176), axis=1))
    # At this scale on the screen its river is drawn from where it has
    # gathered enough water (world/river_display.py), and ends at the coast.
    from unittest.mock import patch
    thinned = [path for path in ds.window_geography(result, 200)["paths"]
               if path["kind"] == "rivers"]
    assert len(thinned) == 1
    start = float(thinned[0]["d"].split()[0][1:].split(",")[0]) / 7
    assert start > 17.5
    with patch("world.river_display.WINDOW_SPACING_PX", 0.0):
        geography = ds.window_geography(result, 200)
    assert geography["width"] == 32 * 7 and geography["factor"] == 7
    rivers = [path for path in geography["paths"] if path["kind"] == "rivers"]
    coast = [path for path in geography["paths"] if path["kind"] == "coastline"]
    assert len(rivers) == 1 and coast
    # The river runs along its row of cells, drawn as the World map draws a
    # course (swung gently within its cells, its ends on their centres),
    # out to the sea.
    points = np.array([[float(v) for v in token[1:].split(",")]
                       for token in rivers[0]["d"].split()]) / 7
    # (The summit cell itself is flat, too flat to draw a river on.)
    assert np.all(np.abs(points[:, 1] - 12.5) < 0.5) and abs(points[0, 1] - 12.5) < 1e-6
    assert points[0, 0] <= 17.5 and points[-1, 0] >= 25
    assert rivers[0]["width"] > 0.55


def test_a_windows_lakes_are_the_worlds_with_their_own_shores_and_no_rivers_in_them():
    # A 4 x 4 world window at 4x with a lake in its middle two cells: the
    # window's fill stands water in the bowl there, its shore following the
    # bowl, and a plain round it outside the world's lake stays dry.
    scale = 4
    yy, xx = np.mgrid[:16, :16]
    bowl = 100.0 + 2.0 * ((yy - 7.5) ** 2 + (xx - 7.5) ** 2)
    filled = np.maximum(bowl, 140.0)
    coarse_lake = np.zeros((4, 4))
    coarse_lake[1:3, 1:3] = 1.0
    land = np.ones(bowl.shape, dtype=bool)
    lake = ds.standing_lakes(coarse_lake, bowl, filled, land, scale)
    assert lake.any() and np.all(filled[lake] - bowl[lake] > ds.LAKE_MIN_DEPTH_M)
    # Round, not the world's square of cells.
    assert not lake[4, 4] and lake[7, 7] and lake[7, 4]
    # A world without lakes has none in its windows.
    assert not ds.standing_lakes(None, bowl, filled, land, scale).any()
    assert not ds.standing_lakes(np.zeros((4, 4)), bowl, filled, land, scale).any()
    # A river stops at the shore.
    result = {"is_river": np.ones(bowl.shape, dtype=bool), "lake": lake}
    assert not ds.drawn_rivers(result)[lake].any()


def test_a_river_drawn_above_a_flat_runs_on_across_it_and_sheets_stay_hidden():
    # West of column 5 the ground falls, lies level on rows 5-6 and falls
    # again to the sea on row 11; east of it, it lies level from row 4 to
    # the sea. A river down column 2 crosses the flat; one down column 3
    # starts on it; a sheet channel down column 7 never leaves it.
    shape = (12, 12)
    row = np.arange(12)[:, None].astype(float)
    falling = np.where(row < 4, 100.0 - 10.0 * row,
                       np.where(row < 8, 60.0, 60.0 - 10.0 * (row - 7)))
    level = np.where(row < 4, 100.0 - 10.0 * row, 60.0)
    filled = np.where(np.arange(12)[None, :] < 5, falling, level)
    land = np.ones(shape, dtype=bool)
    land[11, :] = False
    rivers = np.zeros(shape, dtype=bool)
    receiver = np.full(shape, -1, dtype=np.int64)
    for col, top in ((2, 0), (3, 5), (7, 5)):
        for r in range(top, 11):
            rivers[r, col] = True
            receiver[r, col] = (r + 1) * 12 + col
    result = {"is_river": rivers, "lake": np.zeros(shape, dtype=bool), "land": land,
              "filled_elevation": filled, "flow_accumulation_km2": np.where(rivers, 1.0, 0.0),
              "channel_threshold_km2": 1.0, "receiver": receiver}
    drawn = ds.drawn_rivers(result)
    # The river is whole from its source to the sea, and the one below the
    # flat comes down its channel across it.
    assert drawn[:11, 2].all() and drawn[5:11, 3].all()
    # A sheet channel on the flat stays hidden.
    assert not drawn[:, 7].any()


def _basin_window(seed=23):
    """A plain round a wide shallow basin, re-simulated at 8x: the fill
    floods the basin's floor into one level hollow."""
    elevation = np.full((60, 120), -2000.0)
    elevation[20:45, 20:100] = 160.0
    elevation[26:38, 40:70] = 60.0
    return ds.downscale_window(fields_for(elevation), bounds=(30.0, -30.0, -40.0, 40.0),
                               scale=8, seed=seed)


def _longest_hollow_run(result):
    rivers = np.asarray(result["is_river"], dtype=bool) & ~np.asarray(result["lake"], dtype=bool)
    hollow = (np.asarray(result["filled_elevation"]) - np.asarray(result["elevation"])) > 0.0
    receiver = np.asarray(result["receiver"]).ravel()
    longest = 0
    for start in np.flatnonzero((rivers & hollow).ravel()):
        cell, run, last = int(start), 0, None
        while receiver[cell] >= 0 and hollow.ravel()[cell]:
            step = int(receiver[cell]) - cell
            run = run + 1 if step == last else 1
            longest = max(longest, run)
            last, cell = step, int(receiver[cell])
    return longest, int((rivers & hollow).sum())


def test_rivers_across_a_filled_basin_wander_and_its_water_leaves_where_it_did(monkeypatch):
    from world import channel_wander
    # The flats' routing alone: tributaries joined beside their rivers
    # (``joined_channels``) would join otherwise below a floor routed
    # otherwise.
    monkeypatch.setattr(ds, "JOIN_ROUNDS", 0)
    # Over a few worlds: one floor's longest run is as much its own
    # generated ground's as the wander's.
    seeds = (23, 5, 29)
    windows = {seed: _basin_window(seed) for seed in seeds}
    wandering = windows[23]
    runs = {seed: _longest_hollow_run(result) for seed, result in windows.items()}
    assert all(cells > 100 for _longest, cells in runs.values())
    # The ruled lines across the filled floor ran for dozens of cells.
    monkeypatch.setattr(channel_wander, "flat_courses",
                        lambda down, *args, **kwargs: np.asarray(down).copy())
    ruled_windows = {seed: _basin_window(seed) for seed in seeds}
    ruled = ruled_windows[23]
    shares = []
    for seed in seeds:
        ruled_longest, _cells = _longest_hollow_run(ruled_windows[seed])
        assert ruled_longest >= 40
        shares.append(runs[seed][0] / ruled_longest)
    # The settled fill (fill_depressions ``settled``) already rules seed
    # 23's floor in shorter lines (44 cells where the bounded passes left
    # 59), so its share is the wander's longest run against less; the
    # wander's own runs stay near 40 cells on every floor. Since the
    # generated detail fades across a cell rather than stopping at its edge
    # (CZ1), the floors' edges are rougher and rule shorter lines (seeds 5
    # and 29: 63 and 44 cells where they ruled 89 and 68), so the shares are
    # against less again; over ten floors the wander still takes the median
    # longest run to half the ruled one.
    assert float(np.median(shares)) <= 0.66, shares
    assert max(longest for longest, _cells in runs.values()) <= 42, runs
    # Only the routing moved: the ground, and every drop of water off the
    # hollows, are the same.
    for name in ("elevation", "filled_elevation", "land", "lake", "precip_mm"):
        assert np.array_equal(wandering[name], ruled[name])
    hollow = (wandering["filled_elevation"] - wandering["elevation"]) > 0.0
    # A flat along the shore leaves by its own outlets on it
    # (channel_wander.flat_courses ``waters``): the shore cells it reaches
    # the sea by may change, the water reaching the sea may not.
    land = np.asarray(wandering["land"], dtype=bool)
    receiver = np.asarray(wandering["receiver"]).ravel()
    into_sea = (receiver >= 0) & ~land.ravel()[np.maximum(receiver, 0)]
    shore = into_sea.reshape(land.shape) & land
    off = land & ~hollow & ~shore
    assert np.allclose(wandering["flow_accumulation_km2"][off],
                       ruled["flow_accumulation_km2"][off], rtol=1e-9)
    ruled_receiver = np.asarray(ruled["receiver"]).ravel()
    ruled_shore = (((ruled_receiver >= 0) & ~land.ravel()[np.maximum(ruled_receiver, 0)])
                   .reshape(land.shape) & land)
    assert np.isclose(wandering["flow_accumulation_km2"][shore].sum(),
                      ruled["flow_accumulation_km2"][ruled_shore].sum(), rtol=1e-9)


def test_a_river_from_beyond_the_window_enters_it_with_the_land_it_drains():
    # A valley falling east to the sea at column 100, and a great river the
    # world routes along its floor, row 32.
    height, width = 60, 120
    elevation = np.full((height, width), -2000.0)
    elevation[20:45, 20:100] = (600.0 - 5.0 * np.arange(20, 100))[None, :] \
        + 150.0 * np.abs(np.arange(20, 45) - 32)[:, None]
    fields = fields_for(elevation)
    receiver = np.full((height, width), -1, dtype=np.int64)
    drainage = np.zeros((height, width))
    for column in range(25, 100):
        receiver[32, column] = 32 * width + column + 1
        drainage[32, column] = 200_000.0 * (column - 24)
    bounds = (-6.0, -12.0, 0.0, 21.0)
    alone = ds.downscale_window(fields, bounds=bounds, scale=2, seed=7, biomes=False)
    routed = ds.downscale_window(
        {**fields, "channel_receiver": receiver, "drainage_km2": drainage},
        bounds=bounds, scale=2, seed=7, biomes=False)
    # The trunk carries what the world says it drains where it enters.
    entering = drainage[32, 53]
    gained = routed["flow_accumulation_km2"].max() - alone["flow_accumulation_km2"].max()
    assert gained > 0.8 * entering
    # And no more: nothing it brings is counted twice.
    total = routed["flow_accumulation_km2"].max()
    assert total < drainage[32, 99] + alone["flow_accumulation_km2"].max()


def test_a_river_from_beyond_is_let_in_past_a_lake_one_cell_short_of_the_window():
    # The world's river runs east along row 10 into a padded window with a
    # margin of four cells, through a lake in the margin at column 11. Let in
    # at the padded edge or above the lake, a trunk could take the fine
    # ground's way out of the window; it is let in past the lake, one cell
    # short of the reported window.
    height, width, scale, margin = 20, 40, 2, 4
    rows, columns = np.arange(6, 16), np.arange(10, 22)
    receiver = np.full((height, width), -1, dtype=np.int64)
    drainage = np.zeros((height, width))
    lake = np.zeros((height, width))
    lake_id = np.full((height, width), -1)
    for column in range(10, 22):
        receiver[10, column] = 10 * width + column + 1
        drainage[10, column] = 1e8 + 1e6 * (column - 10)
    lake[10, 11] = 1.0
    lake_id[10, 11] = 0
    fields = {"channel_receiver": receiver, "drainage_km2": drainage, "lake": lake,
              "lake_id": lake_id}
    shape = (len(rows) * scale, len(columns) * scale)
    rim = np.zeros(shape, dtype=bool)
    rim[0, :] = rim[-1, :] = rim[:, 0] = rim[:, -1] = True
    inflow = ds._world_inflow(fields, rows, columns, height, width, scale, 6100.0,
                              np.zeros(shape), np.ones(shape, dtype=bool), rim, margin)
    where = np.argwhere(inflow > 0)
    assert len(where) == 1
    row, column = where[0] // scale
    assert (row, column) == (10 - rows[0], margin - 1)
    assert inflow.sum() > 0.9e8


def test_neighbouring_windows_cut_route_and_flood_the_ground_they_share_alike():
    # Two windows of a rough world side by side, each reaching two saved
    # cells under the other as the World map's tiles do. Every statistic a
    # window used to read off itself (its relief and most active channel
    # for the cut, its mean rain for the runoff, its rain's total, its
    # median cell for the river threshold) is now read off the world round
    # each cell, so where they overlap their ground and rivers agree. (What
    # is left is the fill and the catchments, which are a window's own:
    # before, the heights parted by 1.6 m at the median and 12 m at the
    # 95th percentile, the rain by 17 mm, and a river cell in a hundred.)
    elevation = ramp_world()
    fields = fields_for(elevation)
    fields["precip_annual"] = 500.0 + 30.0 * np.indices(elevation.shape)[1]
    west = ds.downscale_window(fields, bounds=(31.0, 16.0, -32.0, -21.0), scale=4, seed=11)
    east = ds.downscale_window(fields, bounds=(31.0, 16.0, -27.0, -16.0), scale=4, seed=11)
    step = 3.0 / 4
    a = int(round((-27.0 - west["extent"][2]) / step))
    b = int(round((-27.0 - east["extent"][2]) / step))
    width = int(round(6.0 / step))
    for name, median, high in (("elevation", 0.1, 3.0), ("precip_mm", 1.0, 20.0)):
        gap = np.abs(np.asarray(west[name])[:, a:a + width] - np.asarray(east[name])[:, b:b + width])
        assert np.median(gap) < median and np.percentile(gap, 95) < high, name
    assert np.array_equal(np.asarray(west["is_river"])[:, a:a + width],
                          np.asarray(east["is_river"])[:, b:b + width])


def test_a_hollow_a_windows_edge_cuts_fills_to_the_worlds_level_in_every_window():
    # A wide basin on a plateau, its outlet a channel running east to the
    # sea. One window holds the whole basin and its outlet; the other's
    # edge runs across the basin's floor. A window's edge drains, so the
    # second drained the basin there and filled none of it, while the first
    # filled it to its outlet: their filled surfaces parted by the basin's
    # depth. The world solved the basin whole (its filled surface), and
    # both windows now hold its water at the world's level.
    # 1.5-degree cells: the basin runs from 30 W to 6 E, the cut window's
    # edge (with its margin of six cells) still on its floor.
    elevation = np.full((120, 240), -2000.0)
    elevation[40:90, 40:200] = 600.0
    elevation[56:72, 100:124] = 200.0
    elevation[64, 124:200] = np.linspace(450.0, 60.0, 76)
    fields = fields_for(elevation)
    fields["hydrology_filled_elevation_m"] = ds.fill_depressions(
        elevation, elevation <= 0.0, epsilon=0.0, settled=True)
    assert fields["hydrology_filled_elevation_m"][64, 110] > 440.0
    bounds = {"cut": (15.0, -27.0, -12.0, 30.0), "whole": (15.0, -27.0, -36.0, 30.0)}

    def overlap(with_world):
        given = fields if with_world else {name: value for name, value in fields.items()
                                           if name != "hydrology_filled_elevation_m"}
        out = {key: ds.downscale_window(given, bounds=box, scale=4, seed=5, biomes=False)
               for key, box in bounds.items()}
        step = 1.5 / 4
        a = int(round((-12.0 - out["cut"]["extent"][2]) / step))
        b = int(round((-12.0 - out["whole"]["extent"][2]) / step))
        width = int(round(12.0 / step))
        filled = [np.asarray(out[key]["filled_elevation"])[:, start:start + width]
                  for key, start in (("cut", a), ("whole", b))]
        return np.abs(filled[0] - filled[1])

    before, after = overlap(False), overlap(True)
    assert np.percentile(before, 95) > 100.0
    assert np.percentile(after, 95) < 10.0 and np.median(after) < 1.0


def test_a_hollows_held_water_fades_to_the_ground_instead_of_a_cliff_on_a_cell_edge():
    # QA116S: the world's level was held over a hollow's cells and the whole
    # ring of cells round them, then dropped to the ground at the ring's
    # outer edge: where the fine ground beyond stood lower, the routed
    # surface fell 200 m in one step along a saved cell's edge, and the
    # window's erosion cut a dead-straight dotted trench at its foot. The
    # water still stands at the level over the hollow's cells; round them it
    # fades back to the ground with no step near the hollow's depth.
    scale = 4
    coarse = np.full((6, 6), 300.0)
    surface = coarse.copy()
    surface[2:4, 2:4] = 500.0
    floor = ds.world_pool_floor(surface, coarse, np.ones((6, 6), dtype=bool), scale)
    ground = np.full((24, 24), 300.0)
    routed = np.maximum(ground, floor(ground))
    assert np.all(routed[8:16, 8:16] == 500.0)
    steps = np.maximum(np.abs(np.diff(routed, axis=0)).max(), np.abs(np.diff(routed, axis=1)).max())
    assert steps < 0.45 * 200.0, steps
    # Nothing is raised past the ring round the hollow's cells.
    assert np.all(routed[:4] == 300.0) and np.all(routed[:, 20:] == 300.0)


def test_the_relief_and_runoff_a_window_reads_are_the_worlds_round_each_cell():
    rng = np.random.default_rng(8)
    elevation = rng.normal(500.0, 400.0, (40, 80))
    land = elevation > 0.0
    precip = 300.0 + 1000.0 * rng.random((40, 80))
    whole = ds.local_relief(elevation, land, (4, 30), (-6, 40), 4)
    part = ds.local_relief(elevation, land, (10, 30), (10, 40), 4)
    assert np.allclose(whole[24:, 64:], part)
    # Past the grid's east edge the columns wrap.
    wrapped = ds.local_relief(elevation, land, (10, 30), (74, 90), 8)
    assert np.allclose(wrapped[:, 48:], ds.local_relief(elevation, land, (10, 30), (80, 90), 8))
    assert whole.min() >= 0.0
    rows, columns = np.arange(5, 30), np.arange(-6, 40) % 80
    reference = ds.runoff_reference(precip, rows, columns, 4)
    inner = ds.runoff_reference(precip, rows[3:], columns[10:], 4)
    assert np.allclose(reference[16:, 44:], inner[4:, 4:])
    assert 300.0 < reference.min() and reference.max() < 1300.0


def test_a_windows_lake_stands_to_the_worlds_surface_however_the_window_falls():
    # A bowl under a world's lake whose surface is 140 m: the lake is the
    # bowl below it, joined to the lake's own cells, whatever the window's
    # fill says (here a fill spilled out at the window's edge, standing no
    # water at all).
    scale = 4
    yy, xx = np.mgrid[:16, :16]
    bowl = 100.0 + 2.0 * ((yy - 7.5) ** 2 + (xx - 7.5) ** 2)
    coarse_lake = np.zeros((4, 4))
    coarse_lake[1:3, 1:3] = 1.0
    surface = np.full((4, 4), 140.0)
    land = np.ones(bowl.shape, dtype=bool)
    lake = ds.standing_lakes(coarse_lake, bowl, bowl, land, scale, surface=surface)
    assert lake.any() and np.all(bowl[lake] < 140.0 - ds.LAKE_MIN_DEPTH_M)
    assert lake[7, 7] and not lake[0, 0]
    # A hollow below the surface but cut off from the lake stays dry.
    bowl[0, 0] = 50.0
    assert not ds.standing_lakes(coarse_lake, bowl, bowl, land, scale, surface=surface)[0, 0]


def test_a_window_holds_the_world_maps_course_down_and_never_up_it():
    # A course runs east along row 10 of a padded window over ground that
    # rises and falls by tens of metres along it (fine relief over a world
    # cell). Held, the routing surface never rises down the course, stays
    # above the sea, and the draining rim keeps its ground; off the corridor
    # nothing is held.
    height, width, scale = 20, 40, 4
    rows, columns = np.arange(4, 17), np.arange(8, 26)
    cols = np.linspace(8.0, 25.5, 71)
    courses = {"rows": (10.0 + 0.3 * np.sin(cols)).tolist(), "cols": cols.tolist(),
               "drainage_km2": np.linspace(1e5, 2e5, cols.size).tolist(), "starts": [0],
               "covered": [], "height": height, "width": width}
    shape = (rows.size * scale, columns.size * scale)
    hold = ds._course_hold(courses, rows, columns, width, scale, shape, 0.0)
    assert hold is not None
    y, x = np.indices(shape)
    ground = 40.0 - 0.2 * x + 30.0 * np.sin(x / 3.0) ** 2 + 5.0 * np.cos(y / 2.0)
    land = np.ones(shape, dtype=bool)
    lowered = hold(ground, land)
    held = ground - lowered
    assert lowered.min() >= 0.0 and held.min() > 0.0
    rim = np.zeros(shape, dtype=bool)
    rim[0, :] = rim[-1, :] = rim[:, 0] = rim[:, -1] = True
    assert np.all(lowered[rim & (x < shape[1] - 1)] == 0.0)
    # Along the course, fine column by column, the lowest held cell falls.
    row = (10.0 + 0.5 - rows[0]) * scale
    band = np.abs(y + 0.5 - row) <= 1.5 * scale
    along = np.where(band, held, np.inf).min(axis=0)[1:-1]
    assert np.all(np.diff(along) <= 1e-9)
    assert np.all(lowered[np.abs(y + 0.5 - row) > 3 * scale] == 0.0)
    assert ds._course_hold(None, rows, columns, width, scale, shape, 0.0) is None


def test_a_windows_small_stream_is_drawn_as_a_course_not_a_stair_of_cells():
    # A stream routed across the cells at a shallow angle steps east four
    # times, then north-east... Corner-cut, it was drawn as runs square and diagonal to
    # the grid, joined by small wiggles; drawn by the World map's course
    # model it bends gently, its ends on their cells' centres.
    height, width = 40, 60
    rows = np.round(30 - 0.2 * np.arange(4, 56)).astype(int)
    cols = np.arange(4, 56)
    cells = rows * width + cols
    receiver = np.full(height * width, -1, dtype=np.int64)
    receiver[cells[:-1]] = cells[1:]
    rivers = np.zeros((height, width), dtype=bool)
    rivers[rows, cols] = True
    flow = np.zeros((height, width))
    flow[rows, cols] = np.linspace(500.0, 2000.0, cols.size)
    elevation = 400.0 - 4.0 * np.indices((height, width))[1] + 0.0
    result = {"is_river": rivers, "receiver": receiver.reshape(height, width),
              "flow_accumulation_km2": flow, "land": np.ones((height, width), dtype=bool),
              "elevation": elevation, "km_per_cell": 7.0, "extent": [10.0, 5.0, 20.0, 27.5]}
    lines = ds.river_lines(result)
    assert len(lines) == 1
    points = lines[0]["points"]
    assert np.allclose(points[0], (cols[0] + 0.5, rows[0] + 0.5))
    assert np.allclose(points[-1], (cols[-1] + 0.5, rows[-1] + 0.5))
    along = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(points, axis=0).T))))
    at = np.arange(0.0, along[-1], 0.5)
    sampled = np.column_stack((np.interp(at, along, points[:, 0]),
                               np.interp(at, along, points[:, 1])))
    heading = np.degrees(np.arctan2(*np.diff(sampled, axis=0).T[::-1]))
    square = np.abs(((heading + 22.5) % 45.0) - 22.5) < 3.0
    assert square.mean() < 0.3, square.mean()      # corner-cut: 0.61
    # Never more than a cell off the stream's own cells.
    off = np.hypot(sampled[:, None, 0] - (cols + 0.5)[None, :],
                   sampled[:, None, 1] - (rows + 0.5)[None, :]).min(axis=1)
    assert off.max() < 1.0


def test_a_windows_river_leaving_a_lake_starts_on_the_lake():
    # It started on the dry cell below the lake's outlet, off its shore.
    height, width = 12, 20
    receiver = np.full(height * width, -1, dtype=np.int64)
    lake = np.zeros((height, width), dtype=bool)
    lake[5:7, 2:5] = True
    rivers = np.zeros((height, width), dtype=bool)
    rivers[6, 5:18] = True
    cells = 6 * width + np.arange(4, 19)
    receiver[cells[:-1]] = cells[1:]
    flow = np.where(rivers, 900.0, 0.0)
    land = np.ones((height, width), dtype=bool)
    land[:, 18:] = False
    result = {"is_river": rivers, "receiver": receiver.reshape(height, width), "lake": lake,
              "flow_accumulation_km2": flow, "land": land,
              "elevation": 100.0 - np.indices((height, width))[1] * 4.0,
              "km_per_cell": 2.0, "extent": [10.0, 5.0, 20.0, 27.5]}
    lines = ds.river_lines(result)
    assert len(lines) == 1
    assert np.allclose(lines[0]["points"][0], (4.5, 6.5))


def test_a_windows_lake_draining_into_a_junction_has_a_line_to_it():
    height, width = 12, 20
    receiver = np.full(height * width, -1, dtype=np.int64)
    lake = np.zeros((height, width), dtype=bool)
    lake[5:7, 2:5] = True
    rivers = np.zeros((height, width), dtype=bool)
    rivers[6, 5:18] = True
    rivers[7:11, 5] = True                          # tributaries from the south
    rivers[1:6, 5] = True                           # and from the north
    cells = 6 * width + np.arange(4, 19)
    receiver[cells[:-1]] = cells[1:]
    receiver[(np.arange(7, 11)) * width + 5] = (np.arange(6, 10)) * width + 5
    receiver[(np.arange(1, 6)) * width + 5] = (np.arange(2, 7)) * width + 5
    flow = np.where(rivers, 900.0, 0.0)
    flow[lake] = 300.0
    land = np.ones((height, width), dtype=bool)
    land[:, 18:] = False
    result = {"is_river": rivers, "receiver": receiver.reshape(height, width), "lake": lake,
              "flow_accumulation_km2": flow, "land": land,
              "elevation": 100.0 - np.indices((height, width))[1] * 4.0,
              "km_per_cell": 2.0, "extent": [10.0, 5.0, 20.0, 27.5]}
    closed = dict(result, receiver=np.where(lake.reshape(-1), -1, receiver).reshape(height, width))
    before = ds.river_lines(closed)
    lines = ds.river_lines(result)
    assert len(lines) == len(before) + 1
    kept = [line for line in lines if len(line["points"]) != 2]
    for line, old in zip(kept, before):
        assert np.array_equal(line["points"], old["points"])
    joined = [line for line in lines if len(line["points"]) == 2]
    assert len(joined) == 1
    assert np.allclose(joined[0]["points"][0], (4.5, 6.5))
    assert joined[0]["flow_km2"] == 300.0
    trunk = next(line for line in lines if line["points"][-1][0] > 15)
    assert np.allclose(joined[0]["points"][1], trunk["points"][0])


def test_a_windows_lake_draining_into_a_river_part_way_along_has_a_line_to_it():
    # A lake on rows 4-5 beside a river along row 6, its water running from
    # (5, 9) into the river's cell (6, 9), part-way along its one run.
    height, width = 12, 20
    receiver = np.full(height * width, -1, dtype=np.int64)
    lake = np.zeros((height, width), dtype=bool)
    lake[4:6, 8:10] = True
    rivers = np.zeros((height, width), dtype=bool)
    rivers[6, 2:18] = True
    cells = 6 * width + np.arange(2, 19)
    receiver[cells[:-1]] = cells[1:]
    flow = np.where(rivers, 900.0, 0.0)
    flow[lake] = 300.0
    land = np.ones((height, width), dtype=bool)
    land[:, 18:] = False
    result = {"is_river": rivers, "receiver": receiver.reshape(height, width), "lake": lake,
              "flow_accumulation_km2": flow, "land": land,
              "elevation": 100.0 - np.indices((height, width))[1] * 4.0,
              "km_per_cell": 2.0, "extent": [10.0, 5.0, 20.0, 27.5]}
    before = ds.river_lines(result)
    receiver[5 * width + 9] = 6 * width + 9
    lines = ds.river_lines(dict(result, receiver=receiver.reshape(height, width)))
    assert len(lines) == len(before) + 1
    for line, old in zip(lines, before):
        assert np.array_equal(line["points"], old["points"])
    joined = lines[-1]
    assert np.allclose(joined["points"][0], (9.5, 5.5))
    assert joined["flow_km2"] == 300.0
    # On to the river's own point at (6, 9).
    river = lines[0]["points"]
    assert any(np.array_equal(joined["points"][1], point) for point in river[1:-1])
    assert np.hypot(*(joined["points"][1] - (9.5, 6.5))) < 0.5


def test_a_held_course_lends_its_channel_to_the_cells_it_crosses():
    # One course east along world row 2 of a window starting at row 0,
    # column 0, drawn at four fine cells a world cell.
    cols = list(np.linspace(0.0, 6.0, 25))
    courses = {"rows": [2.0] * len(cols), "cols": cols, "drainage_km2": [1e5] * len(cols),
               "starts": [0], "forms": [[1.6, 400.0]], "height": 20, "width": 40}
    sinuosity, width = ds.held_channels(courses, np.arange(8), np.arange(10), 40, 4, (32, 40))
    on = width > 0
    assert on[10].sum() >= 20 and not on[:10].any() and not on[11:].any()
    assert np.all(width[on] == 400.0) and np.all(sinuosity[on] == np.float32(1.6))
    # Courses without their channels hold none.
    assert ds.held_channels({**courses, "forms": None}, np.arange(8), np.arange(10), 40, 4,
                            (32, 40)) is None


def test_a_trunk_along_a_straight_held_course_is_drawn_meandering():
    height, width = 24, 80
    land = np.ones((height, width), dtype=bool)
    elevation = np.tile(np.linspace(60.0, 1.0, width), (height, 1))
    chain = [12 * width + c for c in range(4, 76)]
    flow = np.zeros(height * width)
    flow[chain] = np.linspace(5e4, 6e4, len(chain))
    result = {"km_per_cell": 12.0, "extent": [10.0, 0.0, 0.0, 40.0], "land": land,
              "elevation": elevation, "lake": None}

    def drawn(extra):
        course = ds._window_courses({**result, **extra}, [chain], flow, width, height)[0]
        return float(np.abs(course[:, 1] - 12.5).max())

    plain = drawn({})
    held = np.zeros((height, width), dtype=np.float32)
    held[12, :] = 1.0
    meandering = drawn({"held_sinuosity": held * 1.6, "held_width_m": held * 400.0})
    assert meandering > plain + 0.2


def test_a_window_beside_a_pole_reaches_the_pole():
    # The window keeps six saved cells of margin round what it reports;
    # beside a pole there is none to keep, and the rows up to the pole are
    # reported rather than left unsharpened.
    elevation = np.full((90, 180), -1500.0)
    elevation[:12, 40:140] = 300.0
    elevation[-12:, 40:140] = 300.0
    for bounds, north, south in (((90.0, 70.0, 0.0, 20.0), 90.0, 70.0),
                                 ((-74.0, -90.0, 0.0, 20.0), -74.0, -90.0)):
        result = ds.downscale_window({"elevation": elevation}, bounds=bounds, scale=2, seed=3)
        assert result["extent"][:2] == [north, south]
        rows = round((north - south) / 2.0) * 2
        assert result["elevation"].shape[0] == rows
        assert result["receiver"].shape == result["elevation"].shape
        # Every downstream cell named is a cell of the reported window.
        assert result["receiver"].max() < result["receiver"].size


def test_a_tributary_beside_its_river_joins_it_and_a_star_is_staggered():
    # A trunk along row 5 flowing east, and a tributary along row 4 beside
    # it to a junction at column 16: it joins where it first gathers
    # enough to be a channel, beside the trunk, not ten cells on.
    height, width = 10, 20
    index = np.arange(height * width).reshape(height, width)
    down = np.full(height * width, -1, dtype=np.int64)
    weight = np.zeros((height, width))
    for c in range(width - 1):
        down[index[5, c]] = index[5, c + 1]
    weight[5, :] = 10.0
    for c in range(5, 15):
        down[index[4, c]] = index[4, c + 1]
    down[index[4, 15]] = index[5, 16]
    weight[4, 5:16] = 1.0
    cols = np.arange(width)[None, :].repeat(height, axis=0)
    routing = 100.0 - cols + (np.arange(height)[:, None] == 4) * 1.0
    ground = np.ones((height, width), dtype=bool)
    need = np.full((height, width), 2.0)
    joined = ds.joined_channels(down.reshape(height, width), weight, routing, ground, need)
    receiver = joined["receiver"].ravel()
    total = joined["accumulation"]
    channel = ground & (total >= need)
    for c in range(5, 16):
        if channel[4, c]:
            assert receiver[index[4, c]] // width == 5
    assert channel[4].sum() <= 2
    assert np.isclose(total[5, -1], weight.sum())
    # Four channels ending in one cell: the smallest beside the cell the
    # river runs on to joins it there.
    down = np.full(height * width, -1, dtype=np.int64)
    weight = np.zeros((height, width))
    for c in range(width - 1):
        down[index[5, c]] = index[5, c + 1]
    weight[5, 0] = 100.0
    for (r, c), w in (((4, 9), 50.0), ((6, 9), 20.0), ((6, 10), 10.0)):
        down[index[r, c]] = index[5, 10]
        weight[r, c] = w
    routing = 100.0 - cols + 0.0
    joined = ds.joined_channels(down.reshape(height, width), weight, routing, ground, need)
    receiver = joined["receiver"].ravel()
    assert receiver[index[6, 10]] == index[5, 11]
    assert receiver[index[4, 9]] == index[5, 10] and receiver[index[6, 9]] == index[5, 10]


def test_a_cell_the_water_crosses_uphill_is_not_cut_into_a_pit():
    """Beads beside a drawn river at Sharpen zoom (QA116S turn 2): the World
    map's course, held over a window's fine ridges, routed water uphill on
    the ground; each such cell was still cut, sinking 1-1.5 km below the
    uncut knob it drained to, a diagonal ladder of pits and knobs. A cell
    below its receiver is now left as it stood; the knob is still cut, but
    not below it."""
    from world.downscale import _no_overshoot
    # A course of five cells left to right: 400 m drains up to a 1900 m
    # knob, which drains to 500 m, then 1800 m, then the outlet at 100 m.
    before = np.array([[400.0, 1900.0, 500.0, 1800.0, 100.0]])
    receiver = np.array([[1, 2, 3, 4, -1]])
    land = np.ones_like(before, dtype=bool)
    cut = before - np.array([[600.0, 600.0, 600.0, 600.0, 0.0]])
    out = _no_overshoot(before, cut, receiver, land)
    # The cells below their receivers keep their ground; the knobs are cut,
    # never below the cell they drain to.
    assert out[0, 0] == 400.0 and out[0, 2] == 500.0
    assert out[0, 1] == 1300.0 and out[0, 3] == 1200.0
    # Never raised.
    assert np.all(out <= before)


def test_a_window_draws_the_worlds_ice_sheet_as_ice_with_no_river_on_it(tmp_path):
    """Sharpened, Antarctica was bare rock threaded with rivers: the window
    never read the world's ice (QA116S turn 3). It carries the saved
    ``ice_thickness_m``, draws it washed to ice as the World map's relief
    does, and lays no river on thick ice."""
    from PIL import Image
    fields = fields_for(ramp_world())
    ice = np.zeros_like(fields["elevation"])
    ice[20:45, 20:100] = 1500.0
    plain = ds.downscale_window(fields, bounds=(30.0, 10.0, -40.0, -10.0), scale=4, seed=11)
    iced = ds.downscale_window({**fields, "ice_thickness_m": ice},
                               bounds=(30.0, 10.0, -40.0, -10.0), scale=4, seed=11)
    assert plain["is_river"].any()
    thick = iced["ice_thickness_m"] > ds.ICE_RIVER_MAX_M
    assert thick.sum() > 0.5 * iced["land"].sum()
    assert not (iced["is_river"] & thick).any()
    # The ground under the ice is the same ground: the ice is drawn, not built.
    assert np.array_equal(plain["elevation"], iced["elevation"])
    for name, result in (("plain", plain), ("iced", iced)):
        ds.render_window(result, str(tmp_path / f"{name}.png"), pixels=256)
    before = np.asarray(Image.open(tmp_path / "plain.png").convert("RGB"), dtype=float)
    after = np.asarray(Image.open(tmp_path / "iced.png").convert("RGB"), dtype=float)
    from world.ice_sheets import ICE_SHEET_WHITE
    white = np.asarray(ICE_SHEET_WHITE, dtype=float)
    # Over the ice the plate is near the ice's white; without it, rock.
    over = after.shape[0] // 2, after.shape[1] // 2
    assert np.abs(after[over] - white).sum() < np.abs(before[over] - white).sum()


def test_concurrent_parts_of_one_sharpened_plate_share_the_simulation(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from tests.professionalization_world import build_professionalization_world

    world = build_professionalization_world(tmp_path)
    start = Barrier(4)

    def part():
        start.wait(timeout=10)
        return ds.resimulate_bounds(str(world), 20, 0, -30, 0, 2, biomes=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        parts = [pool.submit(part) for _ in range(4)]
        windows = [part.result() for part in parts]
    assert all(window is windows[0] for window in windows)


def test_a_river_at_a_windows_edge_is_not_drawn_across_it(monkeypatch):
    """The course model's columns go round the globe; a window's do not. A
    river swinging past the window's first column came back at its last, and
    was drawn as a straight line across the picture."""
    from world.downscale import river_lines
    height, width = 30, 40
    river = np.zeros((height, width), dtype=bool)
    river[:-1, 0] = True
    receiver = np.full((height, width), -1)
    receiver[:-1, 0] = np.arange(1, height) * width
    result = {"is_river": river, "receiver": receiver, "land": np.ones_like(river), "lake": None,
              "flow_accumulation_km2": np.where(river, 5e4, 1.0), "km_per_cell": 10.0,
              "elevation": np.linspace(60, 1, height)[:, None] * np.ones((1, width)),
              "extent": (40.0, 37.0, 0.0, 4.0)}

    def swung(reaches, columns, *_args, **_kwargs):
        for reach in reaches:
            rows = np.asarray(reach["path"]) // columns
            reach["geometry_xy"] = np.column_stack([(0.2 + 0.6 * np.sin(rows)) % columns, rows + 0.5])

    monkeypatch.setattr("world.river_course.courses_for_reaches", swung)
    (line,) = river_lines(result)
    across = np.asarray(line["points"])[:, 0]
    assert np.abs(np.diff(across)).max() < 2.0 and np.abs(across).max() < 2.0

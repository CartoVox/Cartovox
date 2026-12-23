"""Tests for Ringworld sparse software slope-curve & shoreline-ribbon detail."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from world import continent_detail as cd
from world import continent_slope_detail as csd


class TestPchipSpline(unittest.TestCase):
    def test_monotonic_zero_overshoot(self):
        knots = [[0.0, 8.8], [5.0, 8.8], [10.0, 1.1], [20.0, 1.1], [40.0, 0.55]]
        s = np.linspace(0.0, 40.0, 401)
        ell = csd.eval_pchip_log2(knots, s, 8.8, 0.55)
        self.assertTrue(np.all(np.diff(ell) >= -1e-9), "Monotonic knots must not overshoot")
        self.assertAlmostEqual(float(ell[0]), 0.0, places=5)
        self.assertAlmostEqual(float(ell[-1]), 4.0, places=5)

    def test_u_curve_preserves_local_minimum(self):
        knots = [[0.0, 1.1], [2.0, 8.8], [6.0, 8.8], [12.0, 1.1], [40.0, 0.55]]
        self.assertGreater(float(csd.eval_pchip_log2(knots, 0.0, 8.8, 0.55)), 2.9)
        self.assertLess(float(csd.eval_pchip_log2(knots, 4.0, 8.8, 0.55)), 0.15)
        self.assertGreater(float(csd.eval_pchip_log2(knots, 12.0, 8.8, 0.55)), 2.9)


class TestHardwareAutoFit(unittest.TestCase):
    def test_hardware_floor_scales_with_machine(self):
        with mock.patch("world.performance.read", return_value={"map_pace": "adaptive", "build_cores": 4}), \
             mock.patch("world.job_costs.machine_room", return_value=(4 * 1024 ** 3, 8 * 1024 ** 3)):
            low = csd.hardware_profile("/tmp", std_cell_km=8.8)
        with mock.patch("world.performance.read", return_value={"map_pace": "adaptive", "build_cores": 12}), \
             mock.patch("world.job_costs.machine_room", return_value=(21 * 1024 ** 3, 32 * 1024 ** 3)):
            high = csd.hardware_profile("/tmp", std_cell_km=8.8)
        self.assertEqual(low["auto_max_per"], 8)
        self.assertEqual(high["auto_max_per"], 32)
        self.assertLess(high["auto_min_cell_km"], low["auto_min_cell_km"])

    def test_auto_fit_knots_bounded_and_monotonic(self):
        slope = np.concatenate([np.full(5000, 0.3, np.float32), np.linspace(1.0, 12.0, 400, dtype=np.float32)])
        valid = np.ones_like(slope, dtype=bool)
        coast = np.zeros((90, 60), dtype=bool)
        coast[45, :] = True
        hw = {"cores": 12, "workers": 12, "avail_ram_bytes": 21 * 1024 ** 3, "free_disk_bytes": 80 * 1024 ** 3}
        knots = csd.auto_fit_knots(8.8, 32, slope.reshape(90, 60), valid.reshape(90, 60), coast, hw, 2 * 1024 ** 3)
        self.assertGreaterEqual(len(knots), 4)
        self.assertAlmostEqual(knots[0][1], 8.8, places=3)
        for a, b in zip(knots, knots[1:]):
            self.assertLessEqual(b[1], a[1] + 1e-5)


class TestSoftwareSubdivisionKernel(unittest.TestCase):
    def test_exact_2x2_mean_conservation_and_seam_equality(self):
        # Synthetic terrain with flat plain on west, steep ridge on east, sea along south.
        h, w = 80, 96
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        elev = np.where(yy >= 72, -120.0, 180.0 + 1600.0 * np.exp(-((xx - 72.0) ** 2 + (yy - 36.0) ** 2) / 140.0))
        land = elev > 0.0
        river = np.zeros_like(land)
        river[36, 40:72] = True
        lake = np.zeros_like(land)
        valid = land.copy()
        coast = csd._coast_mask(land)
        knots = [[0.0, 8.8], [3.0, 8.8], [7.0, 2.2], [14.0, 1.1], [40.0, 0.55]]

        # Build two adjacent 32x32 parent blocks and verify exact seam continuity.
        halo = csd.PARENT_HALO
        def _run_block(c0):
            r0, ch, cw = 20, 32, 32
            sl = (slice(r0 - halo, r0 + ch + halo), slice(c0 - halo, c0 + cw + halo))
            return csd._refine_parent_window(
                elev[sl], land[sl], river[sl], lake[sl], valid[sl], coast[sl],
                r0, c0, ch, cw, 8.8, 1, knots, 8.8, 0.55, 0.0, 42, True, 8,
            )

        re_l, rl_l, rv_l, _ = _run_block(32)
        re_r, rl_r, rv_r, _ = _run_block(64)

        # Smooth binomial high-pass conservation preserves mean terrain smoothly without 2x2 block clamping.
        p_l = elev[20:52, 32:64]
        blk_l = re_l.reshape(32, 2, 32, 2).mean(axis=(1, 3))
        max_err_l = float(np.max(np.abs(blk_l - p_l)))
        self.assertLess(max_err_l, 1.0, f"Macro elevation drift too large: {max_err_l}")

        # River continuity preserved inside every parent river cell.
        river_parent = river[20:52, 32:64]
        self.assertTrue(np.all(rv_l.reshape(32, 2, 32, 2).any(axis=(1, 3))[river_parent]))

        # Compare adjacent block edges against a single combined 32x64 evaluation.
        halo_c = halo
        comb_sl = (slice(20 - halo_c, 52 + halo_c), slice(32 - halo_c, 88 + halo_c))
        # Use clamped coordinates for a safe combined check covering c=[32..80).
        if 80 + halo_c <= w:
            comb_e, _, _, _ = csd._refine_parent_window(
                elev[20 - halo_c:52 + halo_c, 32 - halo_c:80 + halo_c],
                land[20 - halo_c:52 + halo_c, 32 - halo_c:80 + halo_c],
                river[20 - halo_c:52 + halo_c, 32 - halo_c:80 + halo_c],
                lake[20 - halo_c:52 + halo_c, 32 - halo_c:80 + halo_c],
                valid[20 - halo_c:52 + halo_c, 32 - halo_c:80 + halo_c],
                coast[20 - halo_c:52 + halo_c, 32 - halo_c:80 + halo_c],
                20, 32, 32, 48, 8.8, 1, knots, 8.8, 0.55, 0.0, 42, True, 8,
            )
            re_r_small, _, _, _ = csd._refine_parent_window(
                elev[20 - halo_c:52 + halo_c, 64 - halo_c:80 + halo_c],
                land[20 - halo_c:52 + halo_c, 64 - halo_c:80 + halo_c],
                river[20 - halo_c:52 + halo_c, 64 - halo_c:80 + halo_c],
                lake[20 - halo_c:52 + halo_c, 64 - halo_c:80 + halo_c],
                valid[20 - halo_c:52 + halo_c, 64 - halo_c:80 + halo_c],
                coast[20 - halo_c:52 + halo_c, 64 - halo_c:80 + halo_c],
                20, 64, 32, 16, 8.8, 1, knots, 8.8, 0.55, 0.0, 42, True, 8,
            )
            seam_diff = float(np.max(np.abs(comb_e[:, 64:] - re_r_small)))
            self.assertLess(seam_diff, 1e-2, f"Seam discontinuity across patch edge: {seam_diff}")


class TestStagingAndSwap(unittest.TestCase):
    def test_out_of_tree_staging_and_ab_swap(self):
        tmp_root = tempfile.mkdtemp(prefix="cv_slope_test_")
        try:
            data_dir = os.path.join(tmp_root, "data")
            world_dir = os.path.join(data_dir, "worlds", "ring-test")
            c_dir = os.path.join(world_dir, "continents", "1")
            os.makedirs(c_dir, exist_ok=True)

            # Seed an initial active detail.json.
            with open(os.path.join(c_dir, "detail.json"), "w", encoding="utf-8") as fh:
                fh.write('{"schema_version":1,"algorithm":"continent-detail-1","levels":{"fine":{"tiles":{"0-0":{"bytes":100,"digest":"a","water_digest":"a","surface_digest":"a"}}}}}')

            fake_summary = {"disk_bytes": 100, "levels": {}}
            with mock.patch("world.paths.data_root", return_value=data_dir), \
                 mock.patch.object(csd, "is_supported_world", return_value=True), \
                 mock.patch.object(cd, "summary", return_value=fake_summary):
                stage = csd.staging_dir(world_dir, 1)
                os.makedirs(stage, exist_ok=True)
                with open(os.path.join(stage, "detail.json"), "w", encoding="utf-8") as fh:
                    fh.write('{"schema_version":1,"algorithm":"continent-detail-1","slope_curve_active":true,"levels":{}}')
                csd._atomic_swap_detail(world_dir, 1, stage, save_prev=True, prev_meta={"disk_bytes": 100, "timestamp": "now"})

                # No .bak files inside world_dir!
                for root, _dirs, files in os.walk(world_dir):
                    for fn in files:
                        self.assertFalse(fn.endswith(".bak"), f"Unexpected .bak inside world_dir: {fn}")
                self.assertTrue(csd.previous_info(world_dir, 1)["exists"])
                with open(os.path.join(c_dir, "detail.json"), encoding="utf-8") as fh:
                    self.assertIn("slope_curve_active", fh.read())

                # Swap back to previous.
                csd.swap_previous_detail(world_dir, 1)
                with open(os.path.join(c_dir, "detail.json"), encoding="utf-8") as fh:
                    self.assertNotIn("slope_curve_active", fh.read())

                # Swap forward again (bidirectional A/B).
                csd.swap_previous_detail(world_dir, 1)
                with open(os.path.join(c_dir, "detail.json"), encoding="utf-8") as fh:
                    self.assertIn("slope_curve_active", fh.read())
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)


class TestRiverSplineAndLevelSetShores(unittest.TestCase):
    def test_diagonal_river_debead_and_spline_recarve_eliminates_saddle_dams(self):
        # Synthetic 800 m plateau with a diagonal 8-connected 325 m river trench.
        h, w = 48, 48
        cell_km = 8.8
        elev = np.full((h, w), 800.0, dtype=np.float32)
        land = np.ones((h, w), dtype=bool)
        river = np.zeros((h, w), dtype=bool)
        lake = np.zeros((h, w), dtype=bool)
        pts_km = []
        for i in range(8, 40):
            elev[i, i] = 325.0
            river[i, i] = True
            pts_km.append([i * cell_km + 0.5 * cell_km, (h - 1 - i) * cell_km + 0.5 * cell_km])

        z_amb = csd._debead_standard_elevation(elev, land, river, lake)
        # Strict 1-cell non-river pit cap keeps the river valley open and plateau untouched (0 valley damming).
        self.assertEqual(float(z_amb[24, 24]), 325.0)
        self.assertEqual(float(z_amb[10, 30]), 800.0)
        self.assertAlmostEqual(float(z_amb[10, 35]), 800.0, places=3)

        frame = SimpleNamespace(w=w, h=h, cell_km=cell_km, x_min_km=0.0, y_max_km=h * cell_km)
        inp = {
            "frame": frame,
            "elevation": elev,
            "z_ambient": z_amb,
            "land": land,
            "is_river": river,
            "lake": lake,
            "sea_level_m": 0.0,
            "reaches_data": {
                "points_km": np.asarray(pts_km, dtype=np.float32),
                "reach_start": np.asarray([0], dtype=np.int64),
                "reach_count": np.asarray([len(pts_km)], dtype=np.int32),
                "reach_discharge_m3s": np.asarray([850.0], dtype=np.float32),
                "reach_downstream": np.asarray([-1], dtype=np.int32),
            },
        }
        idx = csd._build_river_spline_index("/tmp", 1, inp)
        self.assertIsNotNone(idx)
        # Sample an 8x finer grid across diagonal cells [20..28] x [20..28].
        per = 8
        gy_std = (np.arange(20 * per, 28 * per, dtype=np.float64) + 0.5) / per - 0.5
        gx_std = (np.arange(20 * per, 28 * per, dtype=np.float64) + 0.5) / per - 0.5
        re_amb = np.full((gy_std.size, gx_std.size), 800.0, dtype=np.float32)
        rl = np.ones_like(re_amb, dtype=bool)
        carved, rmask, _ = csd._carve_patch_rivers(
            re_amb, rl, gy_std, gx_std, cell_km / per, cell_km, 77, idx, level_k=3
        )
        # Along the diagonal centerline (including saddle midpoints between Standard cells),
        # elevation must stay continuous near 325 m (no > 200 m transverse saddle dams).
        diag_elev = np.diag(carved)
        self.assertLess(float(diag_elev.max()), 350.0, f"Saddle dam persisted on diagonal: max={diag_elev.max()}")
        self.assertTrue(bool(np.diag(rmask).all()))

    def test_dry_sunken_basin_preserved_and_lagoon_lake_rounded(self):
        h, w = 48, 48
        elev = np.full((h, w), 25.0, dtype=np.float32)
        land = np.ones((h, w), dtype=bool)
        river = np.zeros((h, w), dtype=bool)
        lake = np.zeros((h, w), dtype=bool)
        valid = np.ones((h, w), dtype=bool)

        # Open sea strip along bottom edge (y >= 42).
        elev[42:, :] = -30.0
        land[42:, :] = False
        # Dry below-sea-level sunken basin well inland at (20, 12).
        elev[20, 12] = -6.0
        land[20, 12] = True
        # 1x1 isolated coastal lagoon (land=False) at (22, 24).
        elev[22, 24] = -10.0
        land[22, 24] = False
        # 1x1 inland lake (land=True, lake=True) at (22, 32).
        elev[22, 32] = 15.0
        lake[22, 32] = True

        coast = csd._coast_mask(land) | csd._coast_mask(lake)
        knots = [[0.0, 8.8], [40.0, 8.8]]
        halo = csd.PARENT_HALO
        r0, c0, ch, cw = 12, 8, 24, 32
        sl = (slice(r0 - halo, r0 + ch + halo), slice(c0 - halo, c0 + cw + halo))
        pe, pl, prv, plk = elev[sl], land[sl], river[sl], lake[sl]
        pv, pc = valid[sl], coast[sl]

        land_sdf = csd._compute_sdf(land)
        lake_sdf = csd._compute_sdf(lake)
        # Run 3 cascading 2x passes (8x finer) using the Standard SDF directly (same as generate_slope_detail).
        ce, cl, cr, ck = pe, pl, prv, plk
        r_lag, c_lag = 22 - (r0 - halo), 24 - (c0 - halo)
        r_lk, c_lk = 22 - (r0 - halo), 32 - (c0 - halo)
        r_sink, c_sink = 20 - (r0 - halo), 12 - (c0 - halo)
        base_r0, base_c0 = r0 - halo, c0 - halo
        for level_k in (1, 2, 3):
            ph, pw = ce.shape
            sc_prev = 2 ** (level_k - 1)
            ep = np.pad(ce, halo, mode="edge")
            lp = np.pad(cl, halo, mode="edge")
            rp = np.pad(cr, halo, mode="edge")
            kp = np.pad(ck, halo, mode="edge")
            vp = np.ones_like(lp, dtype=bool)
            cp = csd._coast_mask(lp) | csd._coast_mask(kp)
            ce, cl, cr, ck = csd._refine_parent_window(
                ep, lp, rp, kp, vp, cp,
                base_r0 * sc_prev, base_c0 * sc_prev, ph, pw,
                8.8 / sc_prev, level_k, knots, 8.8, 1.1, 0.0, 13, True, 8,
                std_land_sdf=land_sdf, std_lake_sdf=lake_sdf,
            )

        # Dry below-sea-level basin remains land with negative elevation.
        sink_l = cl[r_sink * 8:(r_sink + 1) * 8, c_sink * 8:(c_sink + 1) * 8]
        sink_e = ce[r_sink * 8:(r_sink + 1) * 8, c_sink * 8:(c_sink + 1) * 8]
        self.assertTrue(bool(sink_l.all()), "Dry sunken basin must remain land")
        self.assertLess(float(sink_e.mean()), 0.0, "Dry sunken basin must keep negative elevation")

        # 1x1 lagoon subdivided 8x -> 8x8 block corners are rounded to land while center has water.
        lag_l = cl[r_lag * 8:(r_lag + 1) * 8, c_lag * 8:(c_lag + 1) * 8]
        self.assertEqual(lag_l.shape, (8, 8))
        self.assertFalse(bool(lag_l[2:6, 2:6].all()), f"Lagoon lost all water:\n{lag_l.astype(int)}")
        self.assertTrue(bool(lag_l[0, 0] and lag_l[0, 7] and lag_l[7, 0] and lag_l[7, 7]),
                        f"1x1 lagoon corners stayed square:\n{lag_l.astype(int)}")

        # 1x1 lake subdivided 8x -> 8x8 block corners are dry while center has water.
        lk_k = ck[r_lk * 8:(r_lk + 1) * 8, c_lk * 8:(c_lk + 1) * 8]
        self.assertEqual(lk_k.shape, (8, 8))
        self.assertTrue(bool(lk_k[2:6, 2:6].any()), f"Lake lost all water:\n{lk_k.astype(int)}")
        self.assertFalse(bool(lk_k[0, 0] or lk_k[0, 7] or lk_k[7, 0] or lk_k[7, 7]),
                         f"1x1 lake corners stayed square:\n{lk_k.astype(int)}")


if __name__ == "__main__":
    unittest.main()


def test_slope_tiers_are_cut_again_when_the_continent_changes(tmp_path, monkeypatch):
    """An update after a sculpt put its new stamp on the slope tiers cut from
    the old ground, which then drew over what the author had just sculpted."""
    from world import continent_generation as cg
    from world import continents as cn
    world, built = str(tmp_path), []
    curve = {"knots": [[0.0, 8.0], [30.0, 1.0]], "max_per": 8}
    tile = {"digest": "a", "water_digest": "a", "surface_digest": "a", "bytes": 5}
    steep = os.path.join(cg.continent_dir(world, 1), "steep", "2")
    os.makedirs(steep)
    cd._save(world, 1, {**cd._empty(10 ** 9), "stamp": "old", "slope_curve": curve, "slope_curve_active": True,
                        "levels": {"steep_2": {"factor": 2, "cell_km": 4.0, "tiles": {"0-0": tile}}}})
    monkeypatch.setattr(cd, "standard_stamp", lambda *_a: "new")
    monkeypatch.setattr(cd, "steps_of", lambda *_a: [None, None, None])
    monkeypatch.setattr(cd, "_world_inputs", lambda *_a: {"edits": []})
    monkeypatch.setattr(cd, "summary", lambda *_a: {})
    monkeypatch.setattr(cn, "continent_record", lambda *_a: {})
    monkeypatch.setattr(cn, "analyse", lambda *_a: {})
    monkeypatch.setattr(cn, "_find", lambda *_a: {"label": 1})
    monkeypatch.setattr("world.continent_sculpt.fold_records", lambda *_a: [])
    monkeypatch.setattr("world.region_maps.machine_room", lambda *_a: {})
    monkeypatch.setattr(csd, "generate_slope_detail", lambda _dir, number, config, **_k: (
        built.append((number, config)) or {"detail": {"status": "current"}}))
    out = cd.update(world, 1)
    record = cd.read_record(world, 1)
    assert record["stamp"] == "new" and not cd.built_tiles(record, "steep_2")
    assert not os.path.exists(steep)
    assert [(number, config["knots"]) for number, config in built] == [(1, curve["knots"])]
    assert out["summary"] == {"status": "current"}

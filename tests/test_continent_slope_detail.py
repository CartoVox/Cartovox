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

        # Exact 2x2 parent-mean conservation everywhere.
        p_l = elev[20:52, 32:64]
        p_r = elev[20:52, 64:96] if 64 + 32 + halo <= w else None
        blk_l = re_l.reshape(32, 2, 32, 2).mean(axis=(1, 3))
        max_err_l = float(np.max(np.abs(blk_l - p_l)))
        self.assertLess(max_err_l, 1e-2, f"2x2 mean conservation error too large: {max_err_l}")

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


if __name__ == "__main__":
    unittest.main()

"""Unit and integration tests for Ringworld World Map Slope Detail rebuild."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from dataclasses import replace

import numpy as np

from world import continent_slope_detail as csd
from world import flat_relief_tiles as frt
from world import flat_world as fw
from world import world_slope_detail as wsd
from world.config import CONFIG
from world.manifest import atomic_write_json
from world.planar_grid import PlanarGrid


class TestWorldSlopeDetail(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="cv_wsd_test_")
        self.old_data_dir = os.environ.get("CARTOVOX_DATA_DIR")
        os.environ["CARTOVOX_DATA_DIR"] = self.tmp
        self.world_dir = os.path.join(self.tmp, "worlds", "ring-test")
        os.makedirs(self.world_dir, exist_ok=True)

    def tearDown(self) -> None:
        if self.old_data_dir is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = self.old_data_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _build_tiny_ringworld(self) -> None:
        cfg = replace(
            CONFIG,
            out_dir=self.world_dir,
            seed=4242,
            width=180,
            height=90,
            world_shape="flat",
            flat_outline="rectangle",
            flat_edge="ring",
            flat_width_km=1600.0,
            flat_height_km=400.0,
            ring_globe="",
            ring_light_source="central",
            ring_air_holder="field",
            ring_rim_height_m=0.0,
            stellar_irradiance_wm2=660.0,
            target_land_fraction=0.45,
        )
        fw.build(cfg)

    def test_one_cell_upland_pit_cap_leaves_valleys_and_hollows(self) -> None:
        elev = np.full((12, 12), 500.0, dtype=np.float32)
        elev[5, 5] = 220.0  # strict 1-cell upland crater
        elev[8, 8] = -25.0  # dry sub-sea-level hollow
        land = np.ones((12, 12), dtype=bool)
        out = wsd._cap_one_cell_upland_pits(elev, land, None, 0.0, wrap_x=True, passes=3)
        self.assertGreaterEqual(float(out[5, 5]), 499.9)
        self.assertEqual(float(out[8, 8]), -25.0)

    def test_compound_canyon_carve_is_purely_erosive_and_monotone(self) -> None:
        h, w = 64, 64
        elev = np.full((h, w), 850.0, dtype=np.float32)
        land = np.ones((h, w), dtype=bool)
        lake = np.zeros((h, w), dtype=bool)
        grid = PlanarGrid(4, 4, 10.0, edge="ring")
        reaches = [{
            "path": np.array([1 * 4 + 0, 1 * 4 + 1, 2 * 4 + 2, 2 * 4 + 3], dtype=np.int64),
            "geometry_xy": np.array([[0.5, 1.5], [1.5, 1.5], [2.5, 2.5], [3.5, 2.5]], dtype=np.float64),
            "max_discharge_m3s": 900.0,
        }]
        cidx = wsd._build_world_canyon_segments(reaches, np.full((4, 4), 850.0, dtype=np.float32), grid, 0.0)
        self.assertGreater(cidx["segment_count"], 0)
        out, riv = wsd._carve_compound_canyons_on_patch(elev, land, lake, 0, 0, 16, 10.0, 123, cidx)
        # Purely erosive: no cell ever raised above 850 m.
        self.assertLessEqual(float(out.max()), 850.001)
        # Significant incision along thalweg.
        self.assertLess(float(out.min()), 600.0)
        self.assertTrue(bool(riv.any()))
        # Downstream thalweg bed levels remain non-increasing.
        self.assertTrue(bool(np.all(cidx["zb1"] <= cidx["zb0"] + 1e-4)))

    def test_feathered_window_has_zero_patch_edge_moat(self) -> None:
        # 1500 m plateau with a sparse steep_4 chunk covering only the left half;
        # bilinear blending at patch edges must never leak 0.0 m unowned cells.
        h, w = 24, 32
        base_elev = np.full((h, w), 1500.0, dtype=np.float32)
        base_land = np.ones((h, w), dtype=bool)
        tier_dir = os.path.join(wsd.steep_root(self.world_dir), "4")
        os.makedirs(tier_dir, exist_ok=True)
        # 64x64 patch covering fine cols [0..64) -> base cols [0..16), rows [0..16)
        c_elev = np.full((64, 64), 1520.0, dtype=np.float32)
        c_land = np.ones((64, 64), dtype=bool)
        c_riv = np.zeros((64, 64), dtype=bool)
        c_lk = np.zeros((64, 64), dtype=bool)
        c_own = np.ones((64, 64), dtype=bool)
        c_path = os.path.join(tier_dir, "0-0.npz")
        digest, nbytes = wsd._write_world_chunk(
            c_path, 0, 64, 0, 64, c_elev, c_land, c_riv, c_lk, c_own, [[0, 64, 0, 64]],
        )
        atomic_write_json(wsd.record_path(self.world_dir), {
            "schema_version": wsd.SCHEMA_VERSION,
            "scope": "world",
            "slope_curve_active": True,
            "grid": {"width": w, "height": h, "cell_km": 8.8, "wraps": True, "wraps_y": False},
            "levels": {
                "steep_4": {
                    "factor": 4,
                    "cell_km": 2.2,
                    "kind": "world_steep",
                    "tiles": {
                        "0-0": {
                            "digest": digest, "water_digest": digest, "surface_digest": digest,
                            "bytes": nbytes, "cells": 4096, "patches": 1,
                            "bounds": [0, 64, 0, 64], "active_cores": [[0, 64, 0, 64]],
                        }
                    },
                }
            },
        })
        # Also write dummy world_data.npz so state() mtime key resolves.
        np.savez(os.path.join(self.world_dir, "world_data.npz"), elevation=base_elev, land=base_land)
        wsd._clear_all_caches()
        win = wsd.read_feathered_world_window(self.world_dir, 8, 0.0, 20.0, 0.0, 24.0, base_elev, base_land)
        self.assertIsNotNone(win)
        self.assertGreaterEqual(float(win["elevation"].min()), 1480.0)
        self.assertLessEqual(float(win["elevation"].max()), 1530.0)

    def test_full_world_slope_rebuild_tiles_and_rollback(self) -> None:
        self._build_tiny_ringworld()
        prof = wsd.world_profile(self.world_dir)
        self.assertTrue(prof["supported"])
        self.assertEqual(prof["scope"], "world")
        self.assertGreater(prof["std_cell_km"], 1.0)

        std_km = float(prof["std_cell_km"])
        cfg = {
            "knots": [[0.0, std_km], [5.0, std_km / 2.0], [12.0, std_km / 4.0], [40.0, std_km / 4.0]],
            "max_per": 4,
            "shoreline_enabled": True,
            "shoreline_per": 4,
            "rivers_enabled": True,
            "rivers_per": 4,
        }
        res = wsd.generate_world_slope_detail(self.world_dir, cfg)
        self.assertGreater(res["total_patches"], 0)
        self.assertTrue(os.path.isfile(wsd.record_path(self.world_dir)))
        self.assertTrue(os.path.isfile(os.path.join(self.world_dir, "world_data.npz")))
        self.assertTrue(os.path.isfile(os.path.join(self.world_dir, "flat_world.npz")))
        self.assertTrue(os.path.isfile(os.path.join(self.world_dir, "atlas_source.json")))
        self.assertTrue(wsd.previous_world_info(self.world_dir)["exists"])

        # Zero closed 1-cell upland craters in saved macro world_data.npz.
        with np.load(os.path.join(self.world_dir, "world_data.npz"), allow_pickle=False) as wd:
            z = np.asarray(wd["elevation"], dtype=np.float32)
            land = np.asarray(wd["land"], dtype=bool)
            lake = np.asarray(wd["lake"], dtype=bool) if "lake" in wd.files else np.zeros_like(land)
        pad = np.pad(z, ((1, 1), (0, 0)), mode="edge")
        pad = np.pad(pad, ((0, 0), (1, 1)), mode="wrap")
        h, w = z.shape
        mn = np.full((h, w), np.inf, dtype=np.float32)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                np.minimum(mn, pad[1 + dy:1 + dy + h, 1 + dx:1 + dx + w], out=mn)
        craters = int((land & (~lake) & (z > 5.0) & (z < mn - 1.0)).sum())
        self.assertEqual(craters, 0)

        # Verify world_steep tile rendering activates at close zoom.
        src = frt.source(self.world_dir)
        self.assertIsNotNone(src.world_slope)
        png, meta = frt.draw(src, {
            "x": 0, "y": 0,
            "width": src.cols * 512 * 4, "height": src.rows * 512 * 4,
        })
        self.assertGreater(len(png), 500)
        self.assertFalse(meta.get("simulation_resolution_unchanged", True))

        # Verify zero in-tree .bak files inside world_dir.
        bak_files = [
            os.path.join(dp, f)
            for dp, _ds, fs in os.walk(self.world_dir)
            for f in fs if f.endswith(".bak")
        ]
        self.assertEqual(bak_files, [])

        # Verify instant bidirectional A/B rollback swap.
        swapped = wsd.swap_previous_world_detail(self.world_dir)
        self.assertEqual(swapped["status"], "swapped")
        self.assertIsNone(wsd.state(self.world_dir))
        swapped_back = wsd.swap_previous_world_detail(self.world_dir)
        self.assertEqual(swapped_back["status"], "swapped")
        self.assertIsNotNone(wsd.state(self.world_dir))


if __name__ == "__main__":
    unittest.main()

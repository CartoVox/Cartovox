"""Unit and integration tests for Ringworld World Map Slope Detail rebuild."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch
from dataclasses import replace

import numpy as np

from world import continent_slope_detail as csd
from world import flat_relief_tiles as frt
from world import flat_world as fw
from world import world_slope_detail as wsd
from world.config import CONFIG
from world.manifest import atomic_write_json, read_json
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
        # The saved world the grain belongs to: state() only lays a grain over
        # the world_data.npz it was built on.
        np.savez(os.path.join(self.world_dir, "world_data.npz"), elevation=base_elev, land=base_land)
        record = read_json(wsd.record_path(self.world_dir), {})
        record["base"] = wsd.base_signature(self.world_dir)
        atomic_write_json(wsd.record_path(self.world_dir), record)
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
        # The route answers this as JSON: no numpy scalars anywhere in it.
        json.dumps(prof)
        json.dumps(wsd.estimate_world_curve(self.world_dir, {**prof["curve"], "action": "auto_fit"}))

        std_km = float(prof["std_cell_km"])
        cfg = {
            "knots": [[0.0, std_km], [5.0, std_km / 2.0], [12.0, std_km / 4.0], [40.0, std_km / 4.0]],
            "max_per": 4,
            "shoreline_enabled": True,
            "shoreline_per": 4,
            "rivers_enabled": True,
            "rivers_per": 4,
        }
        # Capture the spline controls at carve time and after reopening
        # the published world, before draw-time unwrapping for the seam.
        paths = []
        route = frt.routed_reaches

        def capture(*args, **kwargs):
            reaches = route(*args, **kwargs)
            paths.append([np.array(r["geometry_xy"]) for r in reaches])
            return reaches

        with patch.object(frt, "routed_reaches", capture):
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
        with patch.object(frt, "routed_reaches", capture):
            src = frt.source(self.world_dir)
        self.assertEqual(len(paths[0]), len(paths[-1]))
        for built, drawn in zip(paths[0], paths[-1]):
            np.testing.assert_array_equal(built, drawn)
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

    def _write(self, relative, text) -> None:
        path = os.path.join(self.world_dir, *relative.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def _read(self, relative):
        path = os.path.join(self.world_dir, *relative.split("/"))
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def _exchanged(self, during=lambda: None, *, build=()) -> None:
        """A rebuild of a small folder that stands for a world: ``during`` is
        what the author does meanwhile, ``build`` other files it writes."""
        self._write("world_data.npz", "old ground")
        self._write("codex/_generated/Realm.md", "old realm")
        self._write("codex/novels/book/one.md", "First draft.")
        self._write("codex/novels/book/two.md", "Second chapter.")
        self._write("campaigns.json", "{}")
        stage = wsd.world_staging_dir(self.world_dir)
        before = wsd._prepare_stage(self.world_dir, stage)
        for relative, text in {"world_data.npz": "new ground", "codex/_generated/Realm.md": "new realm",
                               **dict(build)}.items():
            with open(os.path.join(stage, *relative.split("/")), "w", encoding="utf-8") as handle:
                handle.write(text)
        during()
        wsd._commit_stage(self.world_dir, stage, before, {})

    def test_chapters_written_while_the_world_is_rebuilt_are_kept(self) -> None:
        def during():
            self._write("codex/novels/book/one.md", "Ten thousand more words.")
            self._write("codex/novels/book/three.md", "A new chapter.")
            os.remove(os.path.join(self.world_dir, "codex", "novels", "book", "two.md"))
        self._exchanged(during)
        self.assertEqual(self._read("codex/_generated/Realm.md"), "new realm")
        self.assertEqual(self._read("codex/novels/book/one.md"), "Ten thousand more words.")
        self.assertEqual(self._read("codex/novels/book/three.md"), "A new chapter.")
        self.assertIsNone(self._read("codex/novels/book/two.md"))

    def test_chapters_written_since_a_rebuild_stay_when_it_is_swapped_back(self) -> None:
        self._exchanged()
        with patch.object(wsd, "require_supported_world"), patch.object(wsd, "_record_history"):
            for words, realm in (("Written after.", "old realm"), ("And again.", "new realm")):
                self._write("codex/novels/book/one.md", words)
                wsd.swap_previous_world_detail(self.world_dir)
                self.assertEqual(self._read("codex/novels/book/one.md"), words)
                self.assertEqual(self._read("codex/_generated/Realm.md"), realm)

    def test_a_copy_put_aside_by_an_older_version_can_still_be_swapped_back(self) -> None:
        """1.3 kept no record of the author's files beside the previous version."""
        self._exchanged(build={"campaigns.json": '{"moved": true}'})
        record = os.path.join(wsd.world_previous_dir(self.world_dir), wsd.PREV_META_NAME)
        meta = read_json(record, {})
        del meta["author"]
        atomic_write_json(record, meta)
        self._write("codex/novels/book/one.md", "Written after.")
        with patch.object(wsd, "require_supported_world"), patch.object(wsd, "_record_history"):
            wsd.swap_previous_world_detail(self.world_dir)
        self.assertEqual(self._read("codex/novels/book/one.md"), "Written after.")
        self.assertEqual(self._read("world_data.npz"), "old ground")
        self.assertEqual(self._read("campaigns.json"), "{}")

    def test_an_edit_to_a_file_the_rebuild_also_wrote_refuses_the_exchange(self) -> None:
        with self.assertRaisesRegex(ValueError, "Your edits are kept"):
            self._exchanged(lambda: self._write("campaigns.json", '{"campaigns": ["mine"]}'),
                            build={"campaigns.json": '{"moved": true}'})
        self.assertEqual(self._read("campaigns.json"), '{"campaigns": ["mine"]}')
        self.assertEqual(self._read("world_data.npz"), "old ground")

    def test_lore_written_since_is_applied_to_the_version_swapped_in(self) -> None:
        from world import lore_override
        self._exchanged()
        self._write("lore_overrides.json", '{"notes": {"a": "b"}}')
        with patch.object(wsd, "require_supported_world"), patch.object(wsd, "_record_history"), \
                patch.object(lore_override, "reapply_to_world") as applied:
            wsd.swap_previous_world_detail(self.world_dir)
            applied.assert_called_once_with(self.world_dir)
            wsd.swap_previous_world_detail(self.world_dir)
            applied.assert_called_once()

    def test_a_stopped_rebuild_leaves_the_world_as_it_was(self) -> None:
        """Cancel mid-build: the live world is untouched, the staging copy
        is removed and no grain is recorded."""
        import hashlib
        self._build_tiny_ringworld()
        data = os.path.join(self.world_dir, "world_data.npz")
        with open(data, "rb") as handle:
            before = hashlib.sha256(handle.read()).hexdigest()
        std_km = float(wsd.world_profile(self.world_dir)["std_cell_km"])
        cfg = {"knots": [[0.0, std_km], [8.0, std_km / 2.0], [40.0, std_km / 4.0]], "max_per": 4,
               "shoreline_enabled": False, "shoreline_per": 4, "rivers_enabled": False, "rivers_per": 4}
        calls = []

        def stop() -> bool:
            calls.append(1)
            return len(calls) > 2

        with self.assertRaises(RuntimeError):
            wsd.generate_world_slope_detail(self.world_dir, cfg, stop=stop)
        with open(data, "rb") as handle:
            self.assertEqual(hashlib.sha256(handle.read()).hexdigest(), before)
        self.assertFalse(os.path.exists(wsd.world_staging_dir(self.world_dir)))
        self.assertIsNone(wsd.state(self.world_dir))
        self.assertFalse(wsd.previous_world_info(self.world_dir).get("exists"))

    def test_a_coarse_world_keeps_its_own_grid(self) -> None:
        """Plates are seeded per grid: a finer macro grid drew other
        continents (a 19 km ring went to 8.8 km cells and new coasts). The
        rebuild keeps the saved grid, however coarse."""
        from world.planar_grid import planar_grid_for
        cfg = replace(CONFIG, width=360, height=180, world_shape="flat", flat_outline="rectangle",
                      flat_edge="ring", flat_width_km=12000.0, flat_height_km=2000.0)
        saved = planar_grid_for(cfg)
        self.assertGreater(saved.cell_km, 9.5)
        kept_cfg, grid = wsd._macro_target_config(cfg, {}, {"tier": "high"})
        self.assertIs(kept_cfg, cfg)
        self.assertEqual((grid.w, grid.h), (saved.w, saved.h))

    def test_rebuild_keeps_author_data_and_an_ordinary_build_drops_the_grain(self) -> None:
        """Stage 3 is the flat world's own build on a staged copy: the world's
        name, its realms' names and files the build never writes survive; the
        A/B copy sits in the derived ``.slope-detail`` cache; any later
        ordinary rebuild drops the grain of the old ground."""
        from world import storage
        self._build_tiny_ringworld()
        before = read_json(os.path.join(self.world_dir, "world_lore.json"), {})
        with np.load(os.path.join(self.world_dir, "world_data.npz")) as data:
            land_before = np.asarray(data["land"], dtype=bool)
        author_note = os.path.join(self.world_dir, "author_note.json")
        atomic_write_json(author_note, {"kept": True})
        note_mtime = os.stat(author_note).st_mtime_ns
        std_km = float(wsd.world_profile(self.world_dir)["std_cell_km"])
        cfg = {"knots": [[0.0, std_km], [8.0, std_km / 2.0], [40.0, std_km / 4.0]], "max_per": 4,
               "shoreline_enabled": True, "shoreline_per": 4, "rivers_enabled": False, "rivers_per": 4}
        wsd.generate_world_slope_detail(self.world_dir, cfg)

        after = read_json(os.path.join(self.world_dir, "world_lore.json"), {})
        self.assertEqual(after.get("world_name"), before.get("world_name"))
        # The same continents: the saved grid, and land where land was.
        with np.load(os.path.join(self.world_dir, "world_data.npz")) as data:
            land_after = np.asarray(data["land"], dtype=bool)
        self.assertEqual(land_after.shape, land_before.shape)
        self.assertGreater(float((land_after == land_before).mean()), 0.95)
        kept = {r["name"] for r in before.get("realms", [])} & {r["name"] for r in after.get("realms", [])}
        self.assertGreaterEqual(len(kept), max(1, len(before.get("realms", [])) // 2))
        self.assertEqual(os.stat(author_note).st_mtime_ns, note_mtime)
        self.assertFalse(os.path.exists(wsd.world_staging_dir(self.world_dir)))
        prev = wsd.world_previous_dir(self.world_dir)
        entries = read_json(os.path.join(prev, wsd.PREV_META_NAME), {})["entries"]
        self.assertIn("world_data.npz", entries)
        self.assertNotIn("author_note.json", entries)
        self.assertEqual(storage.classify_path(".slope-detail/previous/world_data.npz"), "derived_cache")
        self.assertTrue(storage.backup_excludes(".slope-detail/previous/world_data.npz"))
        self.assertIsNotNone(wsd.state(self.world_dir))

        # An ordinary rebuild (an edit) lays down new ground.
        from world.config import load_saved_config
        saved, _ = load_saved_config(read_json(os.path.join(self.world_dir, "world_config.json"), {}))
        fw.build(replace(saved, out_dir=self.world_dir))
        self.assertIsNone(wsd.state(self.world_dir))
        self.assertFalse(os.path.exists(wsd.steep_root(self.world_dir)))
        self.assertFalse(os.path.exists(wsd.work_dir(self.world_dir)))
        record = wsd.read_record(self.world_dir)
        self.assertFalse(record["slope_curve_active"])
        self.assertEqual(record["slope_curve"]["max_per"], 4)
        self.assertFalse(wsd.previous_world_info(self.world_dir)["exists"])
        self.assertEqual(wsd.world_profile(self.world_dir)["detail"]["status"], "stale")

    def test_grain_is_ignored_over_a_different_saved_world(self) -> None:
        os.makedirs(self.world_dir, exist_ok=True)
        np.savez(os.path.join(self.world_dir, "world_data.npz"), elevation=np.zeros((4, 4), np.float32))
        base = wsd.base_signature(self.world_dir)
        self.assertTrue(wsd._base_matches(self.world_dir, base))
        os.utime(os.path.join(self.world_dir, "world_data.npz"), ns=(1, 1))
        self.assertTrue(wsd._base_matches(self.world_dir, base))  # a copy: same bytes
        np.savez(os.path.join(self.world_dir, "world_data.npz"), elevation=np.ones((4, 4), np.float32))
        self.assertFalse(wsd._base_matches(self.world_dir, base))
        self.assertFalse(wsd._base_matches(self.world_dir, None))


def test_canyon_follows_svg_quadratic_without_extending_to_the_next_receiver():
    grid = PlanarGrid(8, 8, 10.0, edge="ring")
    points = np.array([[1.5, 1.5], [5.5, 1.5], [5.5, 5.5]])
    reach = dict(path=[9, 13, 45], geometry_xy=points, mean_discharge_m3s=400)
    z = np.full((8, 8), 1400, dtype='f')
    index = wsd._build_world_canyon_segments([reach], z, grid, 0)
    # The SVG goes Q5.5,1.5 5.5,3.5. At t=.5 it crosses (4.5,2).
    x, y = index['c0'] + .5, index['r0'] + .5
    assert np.hypot(x - 4.5, y - 2).min() < .06
    assert np.hypot(x - 5.5, y - 1.5).min() > .5
    assert index['d0'][0] == 0
    assert index['d1'][-1] > 200
    # Neither a dry plain nor a lake gets a gouge.
    plain = wsd._build_world_canyon_segments([reach], z * .04, grid, 0)
    assert not plain['d1'].any()
    bed = np.repeat(np.repeat(z, 16, 0), 16, 1)
    lake = np.zeros_like(bed, bool)
    lake[31:33, 71:73] = True
    out, _ = wsd._carve_compound_canyons_on_patch(bed, np.ones_like(lake), lake, 0, 0, 16, 10, 42, index)
    assert np.all(out[lake] == bed[lake])
    assert out[33, 72] < 1250


def test_cross_seam_channel_incises_both_edges_and_scales_with_flow():
    grid = PlanarGrid(8, 8, 10.0, edge="ring")
    reach = dict(path=[30, 31, 24, 25], upstream_reaches=[1])
    z = np.full((8, 8), 1100, dtype='f')
    bed = np.full((128, 128), 1100, dtype='f')
    land = np.ones_like(bed, bool)
    results = []
    for flow in (2, 1200):
        idx = wsd._build_world_canyon_segments([reach], z, grid, 0, np.full_like(z, flow))
        out, river = wsd._carve_compound_canyons_on_patch(bed, land, ~land, 0, 0, 16, 10, 2, idx)
        assert river[:, 0].any() and river[:, -1].any()
        assert not river[:, 64].any()
        assert abs(out[56, 0] - out[56, -1]) < 30
        results.append((idx['wv1'].mean(), bed.min() - out.min()))
    assert np.all(np.array(results[1]) > results[0])


def test_short_final_patch_wraps_at_the_sheet_width():
    # A 130-column parent has two full patches and two columns at the end.
    z = np.tile(np.arange(130, dtype='f'), (32, 1))
    patches = {}
    for j, x in enumerate(range(0, 130, 64)):
        part = z[:, x:x+64]
        patches[(0, j)] = part, part > 0, part == 0
    base = np.full((16, 65), -1, dtype='f')
    for left in (-4, 126):
        got, land, lake = wsd._fetch_patch_parent_box(
            2, 0, 8, left, left + 8, patches, base, base > 0, base > 0, 32, 130, True, False)
        np.testing.assert_array_equal(got, z[:8, np.arange(-4, 4)])
        np.testing.assert_array_equal(land, got > 0)
        np.testing.assert_array_equal(lake, got == 0)


def test_cached_patch_operators_match_the_cubic_surface_and_derivatives():
    from world import shaded_atlas as sa
    from world.continent_views import _cubic_read

    p = np.random.default_rng(5).normal(size=(44, 44))
    coeff = sa.bspline_coefficients(p)
    positions = 6 + np.arange(64) / 2 - .25
    taps = [fn(positions, 44) for fn in (sa.bspline_taps, sa.bspline_taps_d1, sa.bspline_taps_d2)]
    operators = wsd._subdivision_axis(44, 6)
    for i, j in [(0, 0), (1, 0), (2, 0), (1, 1)]:
        np.testing.assert_allclose(operators[i] @ p @ operators[j].T,
                                   _cubic_read(coeff, taps[i], taps[j]), atol=1e-12)


def test_world_estimate_prices_the_serial_tiers_and_only_reserves_extra_memory():
    # Measured fresh processes on the 12,000 x 2,000 km and 1,600 x 400 km
    # rings. A standing Studio also carries maps and other loaded surfaces.
    for cells, counts, seconds, rss in (
        (624 * 104, [64, 198, 647, 1236, 3591], 22.76, 556_000_000),
        (624 * 104, [63, 193, 631, 631, 1541], 18.87, 664_000_000),
        (255 * 64, [16, 58, 182, 547], 7.54, 313_000_000),
    ):
        tiers = [dict(per=p, patches=n) for p, n in zip(wsd.STEEP_PERS, counts)]
        duration, peak, extra = wsd._world_cost(cells, tiers, 50_000_000)
        assert .75 < duration / seconds < 1.25
        assert .75 < peak / rss < 1.25
        assert extra == peak - 50_000_000
        warm, studio, reserve = wsd._world_cost(cells, tiers, 550_000_000)
        assert warm == duration
        assert studio > peak
        assert reserve == studio - 550_000_000


def test_cost_uses_the_last_moisture_solve_without_charging_for_the_old_curve():
    tiers = [dict(per=16, patches=600)]
    ordinary = dict(total=10.8, climate=7.3, climate_parts={"moisture": 6.8})
    rebuilt = dict(total=40.8, climate=37.3, climate_parts={})
    quote = wsd._world_cost(16200, tiers, 0, ordinary)
    assert abs(quote[0] - 11.73) < 2
    assert wsd._world_cost(16200, tiers, 0, rebuilt, 7.3) == quote
    assert wsd._world_cost(16200, tiers, 0, rebuilt) == wsd._world_cost(16200, tiers, 0)


if __name__ == "__main__":
    unittest.main()

"""T3 — a publication plate must not be able to take the whole run with it.

A tester's Windows run finished a complete 1440x720 simulation, spent
forty-three minutes on the atlas, and died on the second continent plate with

    Unable to allocate 1.89 GiB for an array with shape (13422, 12600, 3)
    and data type float32

losing everything. Three things were wrong: the guard only warned, it could
not read memory on Windows at all, and one plate's failure was the whole
generation's failure.

Covered here: the reading, the preflight that sizes a plate to fit, the bound
on extreme crops, the promise that an ample machine still renders exactly what
it used to, and the per-plate deferral that keeps the finished world.
"""

import dataclasses
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from world import atlas
from world.config import CONFIG
from world.deferred_atlas import render_deferred_atlas, write_atlas_source
from world.plate_memory import (
    BYTES_PER_SUPERSAMPLED_PX_RGB, FLOOR_PLATE_WIDTH, MIN_PLATE_WIDTH,
    deferred_plate, estimate_peak_bytes, machine_memory, memory_budget_bytes,
    out_of_memory_note, plan_plate, plate_height,
)
from world.sphere import Grid


GIB = 1024 ** 3

# The plate that failed, reconstructed from the traceback: a 12,600 x 13,422
# supersampled surface is a 4,200 px delivered width at a factor of 3 over a
# crop very slightly taller than it is wide.
TESTER_WIDTH = 4200
TESTER_SUPERSAMPLE = 3
TESTER_ROWS, TESTER_COLS = 340, 320


class AllocationFailureContractTests(unittest.TestCase):
    """The assumption the `except MemoryError` clauses rest on."""

    def test_numpy_allocation_failure_is_a_memory_error(self):
        if sys.platform.startswith("linux"):
            # Fail a modest real allocation in a disposable process. Asking for
            # a petabyte can terminate a translated Linux process inside malloc.
            subprocess.run([sys.executable, "-c", """
import resource
import numpy as np
with open("/proc/self/statm", encoding="ascii") as handle:
    virtual = int(handle.read().split()[0]) * resource.getpagesize()
_, hard = resource.getrlimit(resource.RLIMIT_AS)
resource.setrlimit(resource.RLIMIT_AS, (virtual + 8 * 1024**2, hard))
try:
    np.empty(128 * 1024**2, dtype=np.uint8)
except MemoryError:
    pass
else:
    raise AssertionError("NumPy allocated beyond the address-space limit")
"""], check=True)
            return
        with self.assertRaises(MemoryError):
            np.empty((10 ** 7, 10 ** 7, 3), dtype=np.float32)


class MemoryReadingTests(unittest.TestCase):
    def test_this_machine_reports_a_plausible_amount(self):
        available, total = machine_memory()
        self.assertGreaterEqual(available, 0)
        self.assertGreater(total, 0, "no platform reader matched this host")
        self.assertLessEqual(available, total)

    def test_a_budget_leaves_headroom_and_never_exceeds_what_is_free(self):
        available, _total = machine_memory()
        budget = memory_budget_bytes(0.70)
        self.assertGreater(budget, 0)
        self.assertLess(budget, available)

    @unittest.skipUnless(sys.platform == "darwin", "macOS reader")
    def test_the_macos_kernel_reading_matches_vm_stat(self):
        """host_statistics64 replaced a vm_stat fork per call (1.3.1); it
        must count the same pages, in the same bytes."""
        from world import plate_memory
        direct = plate_memory._mach_vm_reader()()
        parsed = plate_memory._macos_available_from_vm_stat()
        self.assertIsNotNone(direct)
        self.assertIsNotNone(parsed)
        # The two reads are milliseconds apart; free memory moves a little.
        self.assertLess(abs(direct - parsed), max(256 * 1024 ** 2, parsed // 20))

    def test_an_unreadable_platform_reports_nothing_rather_than_guessing(self):
        with patch("world.plate_memory._linux_memory", side_effect=OSError("no")):
            with patch("sys.platform", "linux"):
                self.assertEqual(machine_memory(), (0, 0))
        with patch("world.plate_memory.machine_memory", return_value=(0, 0)):
            self.assertEqual(memory_budget_bytes(), 0)

    def test_the_windows_reader_is_wired_to_globalmemorystatusex(self):
        """The platform the failure was reported on, and the one the old
        sysctl/sysconf probes could not read at all."""
        import ctypes

        class _FakeKernel32:
            @staticmethod
            def GlobalMemoryStatusEx(reference):
                status = reference._obj
                # The real call fills the structure in place; so does this.
                status.ullTotalPhys = 16 * GIB
                status.ullAvailPhys = 3 * GIB
                return 1

        fake_windll = SimpleNamespace(kernel32=_FakeKernel32)
        with patch.object(ctypes, "windll", fake_windll, create=True):
            with patch("sys.platform", "win32"):
                available, total = machine_memory()
        self.assertEqual((available, total), (3 * GIB, 16 * GIB))

    def test_the_linux_reader_prefers_memavailable_over_memfree(self):
        meminfo = ("MemTotal:       16384000 kB\n"
                   "MemFree:          512000 kB\n"
                   "MemAvailable:    8192000 kB\n")
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "meminfo")
            Path(path).write_text(meminfo, encoding="ascii")
            real_open = open

            def fake_open(name, *args, **kwargs):
                if name == "/proc/meminfo":
                    return real_open(path, *args, **kwargs)
                return real_open(name, *args, **kwargs)

            # The run itself may stand under a memory cap (world/machine.py).
            with patch("builtins.open", fake_open), \
                    patch("world.machine.group_memory", return_value=None):
                from world.plate_memory import _linux_memory
                available, total = _linux_memory()
        self.assertEqual(total, 16384000 * 1024)
        # MemFree would have read 0.5 GB and reduced every plate for nothing.
        self.assertEqual(available, 8192000 * 1024)


class PlatePlanTests(unittest.TestCase):
    def test_the_estimate_reproduces_the_reported_allocation(self):
        """One float RGB plane of the failed shape is the 1.89 GiB reported."""
        rgb_plane = 13422 * 12600 * 3 * 4
        self.assertAlmostEqual(rgb_plane / GIB, 1.89, places=2)
        self.assertEqual(
            13422 * 12600 * BYTES_PER_SUPERSAMPLED_PX_RGB, rgb_plane)

        peak = estimate_peak_bytes(TESTER_WIDTH, TESTER_ROWS, TESTER_COLS,
                                   TESTER_SUPERSAMPLE)
        # The renderer's real peak is several times the single allocation
        # that happened to fail, which is why warning about the allocation
        # was never going to be enough.
        self.assertGreater(peak, 15e9)
        self.assertGreater(peak, rgb_plane * 8)

    def test_an_ample_machine_renders_exactly_what_it_used_to(self):
        """Neutrality: the guard must be invisible when it is not needed."""
        plan = plan_plate(TESTER_WIDTH, TESTER_ROWS, TESTER_COLS,
                          TESTER_SUPERSAMPLE, budget_bytes=int(200e9))
        self.assertEqual(plan.width_px, TESTER_WIDTH)
        self.assertEqual(plan.supersample, TESTER_SUPERSAMPLE)
        self.assertFalse(plan.reduced)
        self.assertEqual(plan.reasons, ())

    def test_an_unreadable_machine_does_not_reduce_anything(self):
        plan = plan_plate(TESTER_WIDTH, TESTER_ROWS, TESTER_COLS,
                          TESTER_SUPERSAMPLE, budget_bytes=0)
        self.assertEqual(plan.width_px, TESTER_WIDTH)
        self.assertEqual(plan.supersample, TESTER_SUPERSAMPLE)

    def test_a_tall_continent_at_publication_width_fits_a_constrained_budget(self):
        """The regression fixture the register asks for.

        A tall, narrow continent plate at publication width and 3x
        supersampling, against a machine with 6 GB to spare.
        """
        budget = 6 * GIB
        rows, cols = 900, 300          # three times as tall as it is wide
        plan = plan_plate(TESTER_WIDTH, rows, cols, TESTER_SUPERSAMPLE,
                          budget_bytes=budget)

        self.assertLessEqual(plan.peak_bytes, budget)
        self.assertTrue(plan.reduced)
        self.assertTrue(plan.reasons, "a reduction has to be explained")
        # Nothing is clipped and nothing is stretched: the delivered sheet
        # keeps the crop's own proportions.
        self.assertAlmostEqual(plan.height_px / plan.width_px, rows / cols,
                               delta=0.01)
        self.assertGreaterEqual(plan.width_px, FLOOR_PLATE_WIDTH)
        self.assertLessEqual(plan.supersample, TESTER_SUPERSAMPLE)

    def test_supersampling_is_given_up_before_the_sheet_is_made_smaller(self):
        plan = plan_plate(TESTER_WIDTH, TESTER_ROWS, TESTER_COLS,
                          TESTER_SUPERSAMPLE, budget_bytes=8 * GIB)
        self.assertEqual(plan.width_px, TESTER_WIDTH)
        self.assertLess(plan.supersample, TESTER_SUPERSAMPLE)
        self.assertLessEqual(plan.peak_bytes, 8 * GIB)

    def test_an_extreme_crop_is_bounded_on_its_long_edge(self):
        rows, cols = 600, 40           # fifteen times as tall as it is wide
        plan = plan_plate(TESTER_WIDTH, rows, cols, TESTER_SUPERSAMPLE,
                          budget_bytes=0, max_dimension=12000)
        self.assertLessEqual(max(plan.width_px, plan.height_px), 12000)
        self.assertLess(plan.width_px, TESTER_WIDTH)
        self.assertTrue(any("long edge" in reason for reason in plan.reasons))
        self.assertAlmostEqual(plan.height_px / plan.width_px, rows / cols,
                               delta=0.05)

    def test_a_crop_too_extreme_to_bound_says_so(self):
        plan = plan_plate(TESTER_WIDTH, 600, 4, TESTER_SUPERSAMPLE,
                          budget_bytes=0, max_dimension=12000)
        self.assertTrue(any("150:1" in reason for reason in plan.reasons))

    def test_a_budget_nothing_can_meet_is_reported_rather_than_hidden(self):
        plan = plan_plate(TESTER_WIDTH, TESTER_ROWS, TESTER_COLS,
                          TESTER_SUPERSAMPLE, budget_bytes=int(1e8))
        self.assertEqual(plan.width_px, MIN_PLATE_WIDTH)
        self.assertEqual(plan.supersample, 1)
        self.assertTrue(any("still needs" in reason for reason in plan.reasons))

    def test_the_plan_is_deterministic(self):
        args = (TESTER_WIDTH, TESTER_ROWS, TESTER_COLS, TESTER_SUPERSAMPLE)
        first = plan_plate(*args, budget_bytes=9 * GIB)
        second = plan_plate(*args, budget_bytes=9 * GIB)
        self.assertEqual(dataclasses.astuple(first),
                         dataclasses.astuple(second))

    def test_the_plan_serialises_for_the_dashboard(self):
        plan = plan_plate(TESTER_WIDTH, TESTER_ROWS, TESTER_COLS,
                          TESTER_SUPERSAMPLE, budget_bytes=8 * GIB)
        record = plan.as_dict()
        json.dumps(record)             # must not raise
        self.assertEqual(record["width_px"], plan.width_px)
        self.assertTrue(record["reduced"])
        self.assertIn("GB", plan.describe())


def _tiny_world(height=48, width=96):
    grid = Grid(width, height, 6371.0)
    rng = np.random.default_rng(3)
    elevation = (rng.random((height, width)) * 3000 - 1200).astype(float)
    land = elevation > 0
    hydrology = SimpleNamespace(
        is_river=np.zeros((height, width), bool),
        drainage_km2=np.zeros((height, width)),
        lake=np.zeros((height, width), bool),
        salt_pan=np.zeros((height, width), bool),
        river_reaches=[], deltas=[])
    return grid, elevation, land, hydrology


class PreflightIsAppliedTests(unittest.TestCase):
    """The plan has to be what actually gets drawn, not advice next to it."""

    def _render(self, cfg, width_px, folder, name):
        grid, elevation, land, hydrology = _tiny_world()
        path = os.path.join(folder, name)
        atlas.render_atlas(
            grid, cfg, elevation, land, hydrology,
            np.zeros(land.shape, np.int16), np.zeros(land.shape),
            path, width_px=width_px, seed=1)
        with Image.open(path) as image:
            return image.size

    def test_a_constrained_machine_delivers_the_planned_width(self):
        cfg = dataclasses.replace(CONFIG, atlas_supersample=3)
        with tempfile.TemporaryDirectory() as folder:
            full = self._render(cfg, 800, folder, "full.png")
            # 6 MB is far below what an 800 px plate at a factor of 3 needs,
            # so the preflight has to bring the sheet down.
            with patch("world.plate_memory.memory_budget_bytes",
                       return_value=6_000_000):
                reduced = self._render(cfg, 800, folder, "reduced.png")
        self.assertEqual(full[0], 800)
        self.assertLess(reduced[0], full[0])

    def test_an_ample_machine_delivers_the_requested_width(self):
        cfg = dataclasses.replace(CONFIG, atlas_supersample=3)
        with tempfile.TemporaryDirectory() as folder:
            with patch("world.plate_memory.memory_budget_bytes",
                       return_value=int(500e9)):
                size = self._render(cfg, 800, folder, "ample.png")
        self.assertEqual(size[0], 800)

    def test_the_guard_can_be_turned_off(self):
        cfg = dataclasses.replace(CONFIG, atlas_supersample=3,
                                  atlas_memory_guard=False)
        with tempfile.TemporaryDirectory() as folder:
            with patch("world.plate_memory.memory_budget_bytes",
                       return_value=6_000_000) as budget:
                size = self._render(cfg, 800, folder, "unguarded.png")
        self.assertEqual(size[0], 800)
        budget.assert_not_called()


class AtlasMemoryReportTests(unittest.TestCase):
    def test_the_report_names_the_largest_plate_and_the_machine(self):
        grid, _elevation, _land, _hydrology = _tiny_world()
        cfg = dataclasses.replace(CONFIG, atlas_supersample=3)
        plates = [
            {"file": "00-world", "kind": "world", "region": None,
             "width_px": 4800},
            {"file": "01-tall", "kind": "continent", "width_px": 4200,
             "region": (-60.0, 60.0, -10.0, 10.0)},
        ]
        report = atlas.atlas_memory_report(grid, cfg, plates)
        json.dumps(report)             # reaches world_summary.json
        self.assertEqual(len(report["plates"]), 2)
        self.assertGreater(report["peak_bytes"], 0)
        self.assertTrue(report["lines"])
        self.assertIn("atlas memory", report["lines"][0])

    def test_an_empty_atlas_reports_nothing_rather_than_dividing_by_zero(self):
        grid, _e, _l, _h = _tiny_world()
        report = atlas.atlas_memory_report(grid, CONFIG, [])
        self.assertEqual(report["plates"], [])
        self.assertEqual(report["peak_bytes"], 0)

    def test_a_fixed_resource_report_does_not_capture_live_machine_memory(self):
        grid, _elevation, _land, _hydrology = _tiny_world()
        cfg = dataclasses.replace(CONFIG, atlas_memory_guard=False)
        plates = [{"file": "00-world", "kind": "world", "region": None,
                   "width_px": 800}]

        with patch("world.plate_memory.machine_memory",
                   side_effect=AssertionError("must not read host state")):
            report = atlas.atlas_memory_report(grid, cfg, plates)

        self.assertEqual(report["available_bytes"], 0)
        self.assertEqual(report["total_bytes"], 0)
        self.assertEqual(report["plates"][0]["budget_bytes"], 0)
        self.assertIn("adaptive memory guard is disabled", report["lines"][0])


def _write_deferred_world(world_dir: Path, deferred):
    shape = (8, 16)
    land = np.zeros(shape, dtype=bool)
    land[2:6, 3:9] = True
    realm = np.full(shape, -1, dtype=np.int16)
    realm[land] = 0
    np.savez_compressed(
        world_dir / "world_data.npz",
        land=land,
        elevation=np.where(land, 280.0, -1800.0).astype(np.float32),
        biome_id=np.where(land, 4, 0).astype(np.int16),
        canopy=np.where(land, 0.45, 0.0).astype(np.float32),
        is_river=np.zeros(shape, dtype=bool),
        drainage_km2=np.full(shape, 10.0, dtype=np.float32),
        lake=np.zeros(shape, dtype=bool),
        salt_pan=np.zeros(shape, dtype=bool),
        realm=realm,
        fantasy_id=np.zeros(shape, dtype=np.int16),
        fantasy_intensity=np.zeros(shape, dtype=np.float32),
        boundary_type=np.zeros(shape, dtype=np.int8),
    )
    (world_dir / "world_config.json").write_text(json.dumps({
        "seed": 7, "width": shape[1], "height": shape[0],
        "radius_km": 6371.0, "atlas_supersample": 1,
        "plate_width_continent": 4200,
    }), encoding="utf-8")
    (world_dir / "world_summary.json").write_text(json.dumps({
        "names": {"world": "Fixture"},
        "atlas_plates": [],
        "atlas_render": {"quality": "publication", "completed_count": 0,
                         "requested": False, "available_later": True,
                         "deferred": deferred, "complete": False},
    }), encoding="utf-8")
    empty = SimpleNamespace(
        river_reaches=[], deltas=[], cradles=[], secondary=[], towns=[],
        roads=[], road_class=[], sea_lanes=[], sea_lane_ends=[], forts=[],
        regions=[], leylines=[])
    write_atlas_source(str(world_dir), empty, empty, empty, empty)


class PerPlateDeferralTests(unittest.TestCase):
    """One plate running out of memory must not cost the other plates."""

    DEFERRED = [
        {"kind": "world", "file": "00-world", "title": "Fixture",
         "mode": "world", "region": None, "width_px": 600},
        {"kind": "continent", "file": "01-tall", "title": "Tall",
         "mode": "continent", "region": [-60.0, 60.0, -10.0, 10.0],
         "width_px": 4200},
        {"kind": "region", "file": "11-vale", "title": "Vale",
         "mode": "region", "region": [-10.0, 10.0, -10.0, 10.0],
         "width_px": 600},
    ]

    def test_open_one_plate_leaves_all_other_frames_untouched(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            _write_deferred_world(root, self.DEFERRED)
            drawn = []

            def draw(*args, **kwargs):
                drawn.append(Path(args[7]).name)
                Image.new("RGB", (60, 30)).save(args[7])

            with patch("world.deferred_atlas.atlas.render_atlas", draw):
                result = render_deferred_atlas(folder, only_plate="11-vale", label_output="named")
                self.assertEqual(len(drawn), 1)
                self.assertEqual([row["file"] for row in result["completed"]], ["11-vale"])
                self.assertEqual([row["file"] for row in result["deferred"]], ["00-world", "01-tall"])
                with self.assertRaises(ValueError):
                    render_deferred_atlas(folder, only_plate="../missing")
                self.assertEqual(len(drawn), 1)

    def test_the_failing_plate_alone_stays_deferred(self):
        with tempfile.TemporaryDirectory() as folder:
            world_dir = Path(folder)
            _write_deferred_world(world_dir, self.DEFERRED)

            def fake_render(*_args, **kwargs):
                if "01-tall" in str(_args[7]):
                    raise MemoryError(
                        "Unable to allocate 1.89 GiB for an array with shape "
                        "(13422, 12600, 3) and data type float32")
                width = int(kwargs["width_px"])
                Image.new("RGB", (width, max(1, width // 2)),
                          (30, 60, 90)).save(_args[7])
                if kwargs.get("companion_path"):
                    Image.new("RGB", (width, max(1, width // 2)),
                              (30, 60, 90)).save(kwargs["companion_path"])

            logged = []
            with patch("world.deferred_atlas.atlas.render_atlas", fake_render):
                result = render_deferred_atlas(
                    str(world_dir), log_callback=logged.append)

            completed = [row["file"] for row in result["completed"]]
            self.assertEqual(completed, ["00-world", "00-world-unlabelled", "11-vale"])

            still = result["deferred"]
            self.assertEqual([row["file"] for row in still], ["01-tall"])
            self.assertIn("not enough memory", still[0]["deferred_reason"])
            # The record has to be complete enough to render the plate later.
            self.assertEqual(still[0]["width_px"], 4200)
            self.assertEqual(still[0]["region"], [-60.0, 60.0, -10.0, 10.0])

            saved = json.loads(
                (world_dir / "world_summary.json").read_text(encoding="utf-8"))
            self.assertFalse(saved["atlas_render"]["complete"])
            self.assertTrue(saved["atlas_render"]["requested"])
            self.assertFalse(saved["atlas_render"]["available_later"])
            self.assertEqual(len(saved["atlas_render"]["deferred"]), 1)
            self.assertTrue(any("deferred again" in line for line in logged))

    def test_a_draft_retry_asks_for_a_smaller_sheet(self):
        with tempfile.TemporaryDirectory() as folder:
            world_dir = Path(folder)
            _write_deferred_world(world_dir, self.DEFERRED)
            widths = {}

            def fake_render(*_args, **kwargs):
                widths[Path(_args[7]).stem] = int(kwargs["width_px"])
                Image.new("RGB", (8, 4), (0, 0, 0)).save(_args[7])
                if kwargs.get("companion_path"):
                    Image.new("RGB", (8, 4), (0, 0, 0)).save(kwargs["companion_path"])

            with patch("world.deferred_atlas.atlas.render_atlas", fake_render):
                render_deferred_atlas(str(world_dir), quality="draft")

        # The plate that failed at 4200 px is retried at the draft cap, not at
        # the size that already could not be allocated.
        self.assertEqual(widths["01-tall"], 2100)
        self.assertEqual(widths["00-world"], 600)

    def test_a_failed_world_retry_preserves_the_previous_unlabelled_companion(self):
        with tempfile.TemporaryDirectory() as folder:
            world_dir = Path(folder)
            world_plate = [self.DEFERRED[0]]
            _write_deferred_world(world_dir, world_plate)
            plates = world_dir / "plates"
            plates.mkdir()
            stale = plates / "00-world-unlabelled.png"
            Image.new("RGB", (8, 4), (255, 0, 0)).save(stale)
            previous = stale.read_bytes()

            with patch("world.deferred_atlas.atlas.render_atlas",
                       side_effect=MemoryError("retry failed")):
                result = render_deferred_atlas(str(world_dir))

            self.assertEqual(stale.read_bytes(), previous)
            self.assertEqual([row["file"] for row in result["deferred"]],
                             ["00-world"])


class DeferralRecordTests(unittest.TestCase):
    def test_a_record_keeps_only_what_rebuilds_the_plate(self):
        record = deferred_plate(
            {"kind": "continent", "file": "01-tall", "title": "Tall",
             "mode": "continent", "region": (1, 2, 3, 4), "width_px": 4200,
             "why": "landmass L1", "area_km2": 5.0, "path": "plates/x.png"},
            "ran out")
        self.assertEqual(set(record), {
            "kind", "file", "title", "mode", "region", "width_px", "why",
            "deferred_reason"})
        self.assertEqual(record["deferred_reason"], "ran out")

    def test_a_pause_records_no_reason(self):
        record = deferred_plate({"kind": "world", "file": "00-world"})
        self.assertNotIn("deferred_reason", record)

    def test_the_note_carries_the_numpy_shape_when_there_is_one(self):
        detail = "Unable to allocate 1.89 GiB for an array with shape (13422, 12600, 3)"
        note = out_of_memory_note(MemoryError(detail))
        self.assertIn(detail, note)
        self.assertIn("Draft", note)
        self.assertIn("not enough memory", out_of_memory_note(MemoryError()))


class PlateHeightTests(unittest.TestCase):
    def test_height_follows_the_crop(self):
        self.assertEqual(plate_height(4200, 340, 320), 4462)
        self.assertEqual(plate_height(1000, 1, 1), 1000)
        self.assertGreaterEqual(plate_height(10, 0, 0), 1)


if __name__ == "__main__":
    unittest.main()


class InPlateProgressTests(unittest.TestCase):
    """A plate that takes a minute, or an hour, must keep the bar moving."""

    def test_every_stage_is_announced_in_order_with_a_rising_fraction(self):
        from world.atlas_stages import PLATE_STAGES, stage_summary

        grid, elevation, land, hydrology = _tiny_world()
        seen = []
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "plate.png")
            companion = os.path.join(folder, "plate-unlabelled.png")
            atlas.render_atlas(
                grid, CONFIG, elevation, land, hydrology,
                np.zeros(land.shape, np.int16), np.zeros(land.shape),
                path, width_px=400, seed=1, companion_path=companion,
                progress=lambda fraction, label: seen.append((fraction, label)))
            audit = atlas.PLATE_AUDITS[path]
        labels = [label for _fraction, label in seen]
        # A plate with no subject region has nothing to outline.
        expected = [label for key, label, _weight in PLATE_STAGES
                    if key != "subject"]
        self.assertEqual(labels[:len(expected)], expected)
        self.assertEqual(labels[-1], "finishing the no-label companion sheet")
        fractions = [fraction for fraction, _label in seen]
        self.assertEqual(fractions, sorted(fractions))
        self.assertGreaterEqual(fractions[0], 0.0)
        self.assertLess(fractions[-1], 1.0)
        # The log line an author reads when a plate is slow: total, then the
        # stages that took the time.
        summary = stage_summary(audit)
        self.assertRegex(summary, r"^\d+s")
        self.assertEqual(stage_summary({}), "")

    def test_a_failing_progress_callback_cannot_fail_the_render(self):
        grid, elevation, land, hydrology = _tiny_world()

        def explode(_fraction, _label):
            raise RuntimeError("display is broken")

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "plate.png")
            atlas.render_atlas(
                grid, CONFIG, elevation, land, hydrology,
                np.zeros(land.shape, np.int16), np.zeros(land.shape),
                path, width_px=300, seed=1, progress=explode)
            self.assertTrue(os.path.isfile(path))


class PlateCacheReleaseTests(unittest.TestCase):
    """Stamps and glyphs sized for one plate go with it.

    Kept across a Full plate set, the resized stamps grew to 2 GiB of Pillow
    memory by the twelfth plate (docs/scientific-evidence/atlas-memory-2026-10-16).
    """

    def _held(self):
        from world.labels import LabelPlacer
        stamps = sum(len(library._cache) for library in atlas._LIB_CACHE.values())
        return stamps, len(LabelPlacer._GLYPH_CACHE)

    def _fill(self):
        from world.labels import LabelPlacer
        atlas._library(7, 2).get("hill", size=40)
        LabelPlacer._GLYPH_CACHE[("probe",)] = Image.new("RGBA", (4, 4))
        self.assertGreater(self._held()[0], 0)

    def test_a_released_stamp_is_redrawn_identically(self):
        library = atlas._library(7, 2)
        first = library.get("mountain", False, False, size=52, variant=1).tobytes()
        library.release_sizes()
        self.assertEqual(library._cache, {})
        self.assertTrue(library._sprites)
        again = library.get("mountain", False, False, size=52, variant=1)
        self.assertEqual(again.tobytes(), first)

    def test_a_plate_leaves_no_sized_images_behind(self):
        grid, elevation, land, hydrology = _tiny_world()
        self._fill()
        with tempfile.TemporaryDirectory() as folder:
            atlas.render_atlas(
                grid, CONFIG, elevation, land, hydrology,
                np.zeros(land.shape, np.int16), np.zeros(land.shape),
                os.path.join(folder, "plate.png"), width_px=300, seed=1)
        self.assertEqual(self._held(), (0, 0))

    def test_a_cancelled_plate_lets_them_go_too(self):
        from world.jobs import GenerationCancelled
        grid, elevation, land, hydrology = _tiny_world()
        self._fill()

        def cancel(_fraction, label):
            if label.startswith("lettering"):
                raise GenerationCancelled("cancelled")

        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(GenerationCancelled):
                atlas.render_atlas(
                    grid, CONFIG, elevation, land, hydrology,
                    np.zeros(land.shape, np.int16), np.zeros(land.shape),
                    os.path.join(folder, "plate.png"), width_px=300, seed=1,
                    progress=cancel)
        self.assertEqual(self._held(), (0, 0))


def test_plate_stage_progress_preserves_cooperative_cancellation():
    from world.atlas_stages import StageTimer
    from world.jobs import GenerationCancelled
    import pytest
    def cancel(*args):
        raise GenerationCancelled("cancelled")
    timer = StageTimer(progress=cancel)
    with pytest.raises(GenerationCancelled):
        with timer.stage("paper"):
            pytest.fail("cancelled stages must not execute")


def test_a_plan_reads_the_machine_once_for_all_its_plates():
    """A dozen plates planned together read the free memory once: each
    reading starts vm_stat, and a dozen cost a local rebuild a second."""
    grid, _elevation, _land, _hydrology = _tiny_world()
    cfg = dataclasses.replace(CONFIG, atlas_supersample=3)
    plates = [{"file": f"{index:02d}", "kind": "continent", "width_px": 1600,
               "region": (-30.0, 30.0, -40.0 + index, 40.0 + index)} for index in range(12)]
    with patch("world.plate_memory.machine_memory",
               return_value=(8 * GIB, 16 * GIB)) as reading:
        planned = atlas.plan_plates(grid, cfg, plates)
    assert reading.call_count == 1
    assert {plan.budget_bytes for _plate, plan in planned} == {int(8 * GIB * 0.70)}

"""Author-supplied tectonic inputs: pin the intention, solve the consequences.

CartoVox could already score a seed until it happened to comply, nudge finished
terrain after the fact, or replace terrain wholesale. It could not say "there
is a shield here, these two plates converge along this margin" and let the
solver work out the rest.

The properties that matter, and that these tests hold:

* a world with no intent is bit-for-bit the world it always was;
* a pinned craton puts continental crust where the author asked;
* opposing drift bearings produce a convergent margin and matching bearings
  a divergent one, from the same seed;
* pinning coordinates holds the map's longitude frame, because recentering
  the seam would slide every pinned feature out from under the author.
"""

import dataclasses
import json
import os
import tempfile
import unittest

import numpy as np

from world import tectonic_intent as intent_mod
from world.config import CONFIG
from world.sphere import Grid
from world.tectonics import (ARC, COLLIDE, NONE, RIDGE, RIFT, SUBDUCT,
                             Tectonics)

CONVERGENT = (COLLIDE, SUBDUCT, ARC)
DIVERGENT = (RIFT, RIDGE)


def build(intent=None, *, seed=60613, width=180, height=90):
    """A tectonics-only run, optionally driven by an author intent."""
    path = ""
    tmp = None
    if intent is not None:
        tmp = tempfile.TemporaryDirectory()
        path = os.path.join(tmp.name, "intent.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(intent, handle)
    cfg = dataclasses.replace(CONFIG, seed=seed, width=width, height=height,
                              tectonic_intent_path=path)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    tectonics.run()
    if tmp is not None:
        tmp.cleanup()
    return grid, tectonics


def cap(grid, lat, lon, radius_km=900.0):
    """Boolean mask of cells within `radius_km` of a coordinate."""
    centre = intent_mod.seed_xyz(lat, lon)
    distance = np.arccos(np.clip(
        np.einsum("ijk,k->ij", grid.xyz, centre), -1, 1)) * grid.radius_km
    return distance < radius_km


class GeometryTests(unittest.TestCase):
    def test_seed_xyz_matches_the_grids_own_convention(self):
        for lat, lon in ((0, 0), (45, 30), (-20, 175), (90, 0)):
            vector = intent_mod.seed_xyz(lat, lon)
            self.assertAlmostEqual(float(np.linalg.norm(vector)), 1.0, places=9)
        self.assertTrue(np.allclose(intent_mod.seed_xyz(0, 0), [1, 0, 0]))
        self.assertTrue(np.allclose(intent_mod.seed_xyz(90, 0), [0, 0, 1],
                                    atol=1e-9))
        self.assertTrue(np.allclose(intent_mod.seed_xyz(0, 90), [0, 1, 0],
                                    atol=1e-9))

    def test_a_bearing_is_a_unit_tangent_at_its_own_position(self):
        for lat, lon, bearing in ((0, 0, 0), (30, -40, 90), (-15, 120, 215)):
            position = intent_mod.seed_xyz(lat, lon)
            tangent = intent_mod.bearing_vector(lat, lon, bearing)
            self.assertAlmostEqual(float(np.linalg.norm(tangent)), 1.0, places=9)
            self.assertAlmostEqual(float(np.dot(tangent, position)), 0.0,
                                   places=9)

    def test_zero_is_north_and_ninety_is_east(self):
        north = intent_mod.bearing_vector(0, 0, 0)
        east = intent_mod.bearing_vector(0, 0, 90)
        self.assertTrue(np.allclose(north, [0, 0, 1], atol=1e-9))
        self.assertTrue(np.allclose(east, [0, 1, 0], atol=1e-9))

    def test_a_bearing_at_the_pole_still_returns_a_usable_tangent(self):
        tangent = intent_mod.bearing_vector(90, 0, 45)
        self.assertAlmostEqual(float(np.linalg.norm(tangent)), 1.0, places=9)


class NormalisationTests(unittest.TestCase):
    def test_coordinates_are_clamped_and_wrapped(self):
        result = intent_mod.normalise({"cratons": [
            {"name": "N", "lat": 95, "lon": 540, "radius_km": 1000}]})
        craton = result["cratons"][0]
        self.assertEqual((craton["lat"], craton["lon"]), (90.0, -180.0))

    def test_a_radius_outside_the_usable_range_is_clamped(self):
        result = intent_mod.normalise({"cratons": [
            {"lat": 0, "lon": 0, "radius_km": 1},
            {"lat": 0, "lon": 0, "radius_km": 10_000_000}]})
        self.assertEqual(result["cratons"][0]["radius_km"],
                         intent_mod.MIN_CRATON_RADIUS_KM)
        self.assertEqual(result["cratons"][1]["radius_km"],
                         intent_mod.MAX_CRATON_RADIUS_KM)

    def test_a_bearing_is_wrapped_into_a_compass_circle(self):
        result = intent_mod.normalise({"plates": [
            {"lat": 0, "lon": 0, "drift_bearing_deg": 450},
            {"lat": 0, "lon": 0, "drift_bearing_deg": -90}]})
        self.assertEqual(result["plates"][0]["drift_bearing_deg"], 90.0)
        self.assertEqual(result["plates"][1]["drift_bearing_deg"], 270.0)

    def test_optional_fields_stay_unset_rather_than_guessed(self):
        plate = intent_mod.normalise(
            {"plates": [{"lat": 0, "lon": 0}]})["plates"][0]
        self.assertIsNone(plate["drift_bearing_deg"])
        self.assertIsNone(plate["continental"])
        self.assertEqual(plate["speed_scale"], 1.0)

    def test_one_unreadable_record_does_not_lose_the_others(self):
        result = intent_mod.normalise({"plates": [
            {"name": "good", "lat": 10, "lon": 10},
            {"name": "bad", "lat": "north", "lon": 0},
            {"name": "also good", "lat": -10, "lon": -10}]})
        self.assertEqual([row["name"] for row in result["plates"]],
                         ["good", "also good"])
        self.assertEqual(result["skipped_records"], 1)

    def test_a_document_that_is_not_a_mapping_yields_an_empty_intent(self):
        for bad in (None, [], "text", 7):
            self.assertTrue(intent_mod.is_empty(intent_mod.normalise(bad)))

    def test_the_author_frame_is_held_unless_explicitly_released(self):
        self.assertFalse(intent_mod.normalise({})["recenter_seam"])
        self.assertTrue(intent_mod.normalise(
            {"recenter_seam": True})["recenter_seam"])


class LoadIntentTests(unittest.TestCase):
    def test_a_missing_or_unreadable_file_means_generate_normally(self):
        # A broken intent must never be able to fail a run.
        with tempfile.TemporaryDirectory() as tmp:
            broken = os.path.join(tmp, "broken.json")
            with open(broken, "w", encoding="utf-8") as handle:
                handle.write("{not json")
            empty = os.path.join(tmp, "empty.json")
            with open(empty, "w", encoding="utf-8") as handle:
                json.dump({"plates": [], "cratons": []}, handle)
            for path in ("", "   ", os.path.join(tmp, "absent.json"),
                         broken, empty):
                self.assertIsNone(intent_mod.load_intent(path), path)

    def test_a_relative_path_resolves_against_the_world_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "i.json"), "w", encoding="utf-8") as f:
                json.dump({"cratons": [{"lat": 0, "lon": 0}]}, f)
            self.assertIsNotNone(intent_mod.load_intent("i.json", base_dir=tmp))

    def test_describe_names_what_was_pinned(self):
        intent = intent_mod.normalise({
            "name": "The Closing Sea",
            "plates": [{"lat": 0, "lon": -20, "drift_bearing_deg": 90},
                       {"lat": 0, "lon": 20}],
            "cratons": [{"lat": 0, "lon": 0}]})
        note = intent_mod.describe(intent)
        self.assertIn("The Closing Sea", note)
        self.assertIn("2 plate seeds", note)
        self.assertIn("1 with a set drift", note)
        self.assertIn("1 craton nucleus", note)
        self.assertEqual(intent_mod.describe(None), "")


class NeutralityTests(unittest.TestCase):
    """A world nobody constrained must be the world it always was."""

    def test_an_unconstrained_world_matches_its_recorded_geography(self):
        # Any drift here means the intent feature moved a world that never
        # asked for it. The final land mask thresholds floating-point relief,
        # so x64 and arm64 BLAS/libm builds may place a boundary cell on
        # opposite sides of sea level. Bound the portable golden to two cells
        # rather than pretending that boundary classification is bit-identical
        # across CPU architectures.
        #
        # Re-measured when mountain belts gained their comb of ranges and
        # their dissection, and when coastal raggedness started following the
        # margin type: those changes were to terrain everywhere and on
        # purpose, so the golden moves with them. What the test still asserts
        # is what it always asserted -- that *intent* is what leaves this
        # number alone. Re-measured again (2026-09-28, A-29) when continent
        # cores stopped being squeezed towards the equator: moving land
        # poleward changes this share because it counts cells, not area.
        # And again (Delta V5) when interior basins were laid out in ground
        # distances instead of longitude offsets: 3,971 -> 3,974 land cells
        # of 16,200. And again (Delta V9, epochs 16 and 18) when interior
        # basins became points on the sphere, the same at every grid, and the
        # nearest-seed distances became exact: 3,974 -> 4,039. And again
        # (epoch 19) when water the sea cannot reach became land holding a
        # lake (world/sea_basins.py): 4,039 -> 4,053; and (A-29) when an
        # orogen's mean height was held near Tibet's: 4,053 -> 4,050; and
        # (upland band) when the dissection pass stopped adding net uplift
        # and collision plateaus became lower, wider hinterlands: 4,050 ->
        # 4,038 (the interior swells added then lift land only, after the
        # sea has its level, so they move no shore); and (Delta V12) when
        # one plate went down along a stretch of trench and trenches
        # narrowed: 4,038 -> 4,043; and (Delta V13, epoch 101) when shallow
        # inland seas stopped clearing the swells around them and rode up
        # with the land instead (swell-taper-2026-10-30): 4,043 -> 4,055.
        _grid, tectonics = build(None, seed=60613)
        # RD47's despiking and shield shapes moved two shore cells:
        # 4,055 -> 4,053 of 16,200.
        self.assertAlmostEqual(float(tectonics.land.mean()),
                               4053 / 16200, delta=2.0 / (180 * 90))
        self.assertIsNone(tectonics.intent)
        self.assertIsNone(tectonics.intent_report)

    def test_a_second_unconstrained_seed_also_holds(self):
        _grid, tectonics = build(None, seed=991)
        # Epoch 19: enclosed ponds are land holding lakes (was 0.291358024691).
        # Upland band (neutral dissection, wider collision plateaus): 4,738
        # -> 4,766 cells of 16,200. Sea level holds the land *area*; this
        # counts cells, so land moving poleward moves it (was
        # 0.292469135802). Andean belts on continental crust only, an island
        # arc where the overriding plate is ocean: 4,766 -> 4,761 (was
        # 0.294197530864). One plate goes down along a stretch of trench,
        # and trenches narrowed to a 120 km reach: 4,761 -> 4,766 (was
        # 0.293888888889). Shallow inland seas ride the swells up with the
        # land (epoch 101): 4,766 -> 4,779 (was 0.294197530864).
        # RD47's despiking and irregular shields leave this at the historical
        # 4,778: one shore cell the despike raised is carried back by the
        # reshaped edifice over it. (With despiking alone it was 4,779.)
        # At 82b8847c7 and before the same shore cell was just land on macOS
        # arm64 and exactly sea level on Linux x86-64. Every other cell
        # agrees. Exclude only this cell when comparing the historical count.
        # Owner 9 Dec: a few shore cells may differ between platforms (macOS
        # arm64 gives 4,776 after RD47, Linux 4,778); nobody sees that.
        self.assertAlmostEqual(int(tectonics.land.sum()) - int(tectonics.land[41, 87]), 4778, delta=6)

    def test_an_empty_intent_file_is_treated_as_no_intent_at_all(self):
        _grid, plain = build(None, seed=60613)
        _grid, tectonics = build({"plates": [], "cratons": []}, seed=60613)
        self.assertIsNone(tectonics.intent)
        self.assertTrue(np.array_equal(tectonics.land, plain.land))
        self.assertTrue(np.array_equal(tectonics.elevation, plain.elevation))


class PinnedCratonTests(unittest.TestCase):
    def test_a_pinned_craton_puts_continental_crust_where_it_was_asked(self):
        # The chosen point is open ocean in the unconstrained world.
        grid, plain = build(None, seed=60613)
        self.assertLess(float(plain.land[cap(grid, -10, 140)].mean()), 0.10)

        grid, pinned = build({"cratons": [
            {"name": "Aurun Shield", "lat": -10, "lon": 140,
             "radius_km": 2000}]}, seed=60613)
        mask = cap(grid, -10, 140)
        self.assertGreater(float(pinned.continental_mask[mask].mean()), 0.95)
        self.assertGreater(float(pinned.land[mask].mean()), 0.80)

    def test_pinning_moves_land_without_breaking_the_land_budget(self):
        # Sea level still solves to the configured target, so an author moves
        # *where* the land is, not how much of it there is.
        _grid, plain = build(None, seed=60613)
        _grid, pinned = build({"cratons": [
            {"lat": -10, "lon": 140, "radius_km": 2000},
            {"lat": 40, "lon": -150, "radius_km": 1800}]}, seed=60613)
        self.assertAlmostEqual(float(pinned.land.mean()),
                               float(plain.land.mean()), delta=0.03)

    def test_a_pinned_cratons_name_survives_into_the_inventory(self):
        _grid, pinned = build({"cratons": [
            {"name": "Aurun Shield", "lat": 0, "lon": 0}]}, seed=60613)
        named = [row.get("intent_name") for row in pinned.cratons
                 if row.get("intent_name")]
        self.assertEqual(named, ["Aurun Shield"])

    def test_the_report_says_what_a_pinned_radius_became(self):
        # Radius is a relative intention: the whole inventory is rescaled to
        # hit the configured crust fraction.
        _grid, pinned = build({"cratons": [
            {"lat": 0, "lon": 0, "radius_km": 2000}]}, seed=60613)
        self.assertIn("applied_scale", pinned.intent_report)
        self.assertGreater(pinned.intent_report["applied_scale"], 0.0)


class PinnedPlateTests(unittest.TestCase):
    """The one place "these two converge here" becomes expressible."""

    LAT, WEST, EAST = 5.0, -18.0, 18.0

    def _margin(self, grid, tectonics):
        mask = cap(grid, self.LAT, 0.0, 1400.0) & (tectonics.btype != NONE)
        if not mask.any():
            return {}
        values, counts = np.unique(tectonics.btype[mask], return_counts=True)
        return dict(zip(values.tolist(), counts.tolist()))

    def _share(self, margin, kinds):
        total = sum(margin.values()) or 1
        return sum(count for kind, count in margin.items()
                   if kind in kinds) / total

    def test_opposing_bearings_make_the_shared_margin_convergent(self):
        grid, tectonics = build({"plates": [
            {"name": "West", "lat": self.LAT, "lon": self.WEST,
             "drift_bearing_deg": 90},
            {"name": "East", "lat": self.LAT, "lon": self.EAST,
             "drift_bearing_deg": 270}]}, seed=60613)
        margin = self._margin(grid, tectonics)
        self.assertTrue(margin, "no boundary formed at the shared margin")
        self.assertGreater(self._share(margin, CONVERGENT), 0.80)

    def test_the_same_seeds_driven_apart_make_it_divergent(self):
        grid, tectonics = build({"plates": [
            {"name": "West", "lat": self.LAT, "lon": self.WEST,
             "drift_bearing_deg": 270},
            {"name": "East", "lat": self.LAT, "lon": self.EAST,
             "drift_bearing_deg": 90}]}, seed=60613)
        margin = self._margin(grid, tectonics)
        self.assertTrue(margin, "no boundary formed at the shared margin")
        self.assertGreater(self._share(margin, DIVERGENT), 0.80)

    def test_a_speed_scale_changes_how_fast_a_pinned_plate_moves(self):
        _grid, slow = build({"plates": [
            {"lat": 0, "lon": 0, "speed_scale": 0.25}]}, seed=60613)
        _grid, fast = build({"plates": [
            {"lat": 0, "lon": 0, "speed_scale": 4.0}]}, seed=60613)
        self.assertLess(slow.plates[0].omega, fast.plates[0].omega)

    def test_more_pins_than_slots_is_reported_not_silently_truncated(self):
        many = [{"lat": float(index), "lon": float(index * 7)}
                for index in range(80)]
        _grid, tectonics = build({"plates": many, "cratons": many},
                                 seed=60613)
        report = tectonics.intent_report
        self.assertGreater(report["plates_dropped"], 0)
        self.assertGreater(report["cratons_dropped"], 0)
        self.assertEqual(report["plates_pinned"], CONFIG.n_plates)


class ProvenanceTests(unittest.TestCase):
    def test_an_unconstrained_world_records_no_author_intent(self):
        from world.tectonic_provenance import build_tectonic_provenance
        grid, tectonics = build(None, seed=60613)
        report = build_tectonic_provenance(grid, tectonics, tectonics.elevation)
        self.assertIsNone(report["author_intent"])

    def test_a_constrained_world_records_what_a_person_decided(self):
        from world.tectonic_provenance import build_tectonic_provenance
        grid, tectonics = build({
            "name": "The Closing Sea",
            "plates": [{"name": "Aurun Plate", "lat": 5, "lon": -22,
                        "drift_bearing_deg": 90}],
            "cratons": [{"name": "Aurun Shield", "lat": 8, "lon": -34,
                         "radius_km": 2100}]}, seed=60613)
        recorded = build_tectonic_provenance(
            grid, tectonics, tectonics.elevation)["author_intent"]
        self.assertEqual(recorded["name"], "The Closing Sea")
        self.assertEqual(recorded["plates_pinned"], 1)
        self.assertEqual(recorded["cratons_pinned"], 1)
        self.assertEqual(recorded["plates"][0]["name"], "Aurun Plate")
        self.assertEqual(recorded["plates"][0]["drift_bearing_deg"], 90.0)
        self.assertEqual(recorded["cratons"][0]["requested_radius_km"], 2100.0)


class FrameTests(unittest.TestCase):
    """Pinned coordinates have to survive to the finished map."""

    def test_generate_holds_the_frame_when_an_intent_is_present(self):
        # Recentering rotates every longitude; a shield pinned at 34W came
        # out at 20E, which defeats the point of placing it by hand.
        from pathlib import Path
        # A new world is built by the rebuild's pipeline (world.override).
        source = (Path(__file__).resolve().parent.parent
                  / "world" / "override.py").read_text(encoding="utf-8")
        self.assertIn("resolve_seam_shift(", source)
        self.assertIn("pinned longitudes still hold", source)
        # The decision lives in one place so re-simulation cannot disagree
        # with generation about where the author's longitudes are.
        frame = (Path(__file__).resolve().parent.parent
                 / "world" / "frame.py").read_text(encoding="utf-8")
        self.assertIn("def frame_is_held", frame)
        self.assertIn("def resolve_seam_shift", frame)

    def test_the_config_carries_an_intent_path_and_hides_it_from_sliders(self):
        from world.config import _HIDDEN_IN_STUDIO
        self.assertEqual(CONFIG.tectonic_intent_path, "")
        self.assertIn("tectonic_intent_path", _HIDDEN_IN_STUDIO)


if __name__ == "__main__":
    unittest.main()

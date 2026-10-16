"""Moisture provenance closes without changing the rainfall product contract."""

import json
import os
import tempfile
import unittest
from dataclasses import replace

import numpy as np

from world.climate import Climate
from world.config import CONFIG
from world.health import build_simulation_health
from world.moisture import (PROVENANCE_FILENAME, moisture_export_fields,
                            write_moisture_provenance)
from world.sphere import Grid


class MoistureSolverTests(unittest.TestCase):
    def setUp(self):
        self.grid = Grid(32, 16, CONFIG.radius_km)
        xx = np.indices((self.grid.h, self.grid.w))[1]
        self.land = (xx >= 10) & (xx < 27)
        self.elevation = np.where(self.land, 300.0, -3200.0)
        self.elevation[:, 18:21] = np.where(
            self.land[:, 18:21], 1800.0, self.elevation[:, 18:21])
        self.cfg = replace(
            CONFIG, width=self.grid.w, height=self.grid.h,
            moisture_iterations=5, current_iterations=3,
            climate_samples_per_year=4, storm_wander_ms=0.0,
            heat_transport_passes=2)

    def test_source_tracers_close_cell_for_cell_on_a_transect(self):
        climate = Climate(
            self.grid, self.cfg, self.elevation, self.land)
        shape = self.elevation.shape
        rain = climate.precipitation(
            np.full(shape, 8.0), np.zeros(shape), np.full(shape, 20.0),
            np.where(self.land, 0.0, 20.0))
        diagnostic = climate._last_moisture_diagnostic
        sources = diagnostic["source_precip_raw"]

        np.testing.assert_allclose(
            sources["ocean"] + sources["recycled"] + sources["unresolved"],
            rain, rtol=1e-10, atol=1e-12)
        self.assertGreater(float(sources["ocean"].sum()), 0.0)
        self.assertGreater(float(sources["recycled"].sum()), 0.0)
        budget = diagnostic["budget"]
        scale = max(
            abs(budget["ocean_evaporation"])
            + abs(budget["recycled_evapotranspiration"])
            + abs(budget["numerical_transport_adjustment"]), 1e-12)
        self.assertLessEqual(abs(budget["closure_residual"]) / scale, 1e-10)

    def test_annual_run_exports_versioned_sources_and_budget(self):
        climate = Climate(
            self.grid, self.cfg, self.elevation, self.land).run()
        fields = moisture_export_fields(climate)

        self.assertEqual(int(fields["moisture_provenance_schema"][0]), 2)
        np.testing.assert_allclose(
            fields["precip_ocean_source_mm"]
            + fields["precip_recycled_source_mm"]
            + fields["precip_unresolved_source_mm"],
            climate.precip_annual, rtol=2e-6, atol=2e-4)
        self.assertLessEqual(
            climate.moisture_provenance["closure_relative"], 1e-8)
        self.assertIn("numerical_transport_adjustment",
                      climate.moisture_provenance["budget"])
        np.testing.assert_allclose(fields["evaporation_annual_mm"],
                                   fields["ocean_evaporation_mm"] + fields["land_evapotranspiration_mm"],
                                   rtol=2e-6)
        self.assertTrue((fields["ocean_evaporation_mm"][self.land] == 0).all())
        self.assertTrue((fields["land_evapotranspiration_mm"][~self.land] == 0).all())
        self.assertGreater(float(fields["ocean_evaporation_mm"].sum()), 0)
        self.assertGreater(float(fields["land_evapotranspiration_mm"].sum()), 0)

    def test_saved_rainfall_matches_calibration_and_independent_budget(self):
        climate = Climate(
            self.grid, self.cfg, self.elevation, self.land).run()
        area = self.grid.cell_area_km2
        mean = lambda field: float(np.sum(field*area)/np.sum(area))
        self.assertAlmostEqual(mean(climate.precip_annual),
                               self.cfg.global_mean_precip_mm, places=9)
        budget = climate.moisture_provenance["budget"]
        self.assertAlmostEqual(mean(climate.precip_annual),
                               budget["precipitation"], places=7)
        self.assertAlmostEqual(mean(climate.ocean_evaporation_mm),
                               budget["ocean_evaporation"], places=7)
        self.assertAlmostEqual(mean(climate.land_evapotranspiration_mm),
                               budget["recycled_evapotranspiration"], places=7)
        self.assertEqual(float(climate.precip_unresolved_source_mm.max()), 0)
        self.assertLess(climate.moisture_provenance[
            "transport_gross_absolute_to_physical_source"], 1e-12)

    def test_rain_is_counted_once_the_air_is_filled(self):
        from unittest import mock
        from world import climate as climate_module
        cfg = replace(self.cfg, moisture_iterations=8)
        shape = self.elevation.shape
        args = (np.full(shape, 8.0), np.zeros(shape), np.full(shape, 20.0),
                np.where(self.land, 0.0, 20.0))
        counted = Climate(self.grid, cfg, self.elevation, self.land)
        counted.precipitation(*args)
        with mock.patch.object(climate_module, "MOISTURE_SPIN_UP_SHARE", 0.0):
            whole = Climate(self.grid, cfg, self.elevation, self.land)
            whole.precipitation(*args)
        filled = counted._last_moisture_diagnostic["budget"]
        dry = whole._last_moisture_diagnostic["budget"]
        # Two of eight steps fill the air; the ledger opens on what they left.
        self.assertEqual(dry["initial_storage"], 0.0)
        self.assertGreater(filled["initial_storage"], 0.0)
        self.assertLess(filled["precipitation"], dry["precipitation"])
        self.assertAlmostEqual(filled["final_storage"], dry["final_storage"], places=9)
        scale = filled["ocean_evaporation"] + filled["recycled_evapotranspiration"]
        self.assertLessEqual(abs(filled["closure_residual"]) / scale, 1e-10)

    def test_sidecar_and_health_report_publish_the_declared_tolerance(self):
        climate = Climate(
            self.grid, self.cfg, self.elevation, self.land).run()
        with tempfile.TemporaryDirectory() as root:
            report = write_moisture_provenance(root, climate)
            with open(os.path.join(root, PROVENANCE_FILENAME),
                      encoding="utf-8") as handle:
                saved = json.load(handle)
        self.assertEqual(saved, report)
        self.assertEqual(report["closure_tolerance_relative"], 1e-8)

        health = build_simulation_health(
            self.grid, self.cfg, elevation=self.elevation, land=self.land,
            climate=climate)
        by_id = {check["id"]: check for check in health["checks"]}
        self.assertEqual(
            by_id["climate.moisture_budget_closure"]["status"], "pass")
        self.assertEqual(
            by_id["climate.moisture_source_closure"]["status"], "pass")


    def test_drift_provenance_and_separate_health_review(self):
        climate = Climate(self.grid, self.cfg, self.elevation, self.land).run()
        provenance = climate.moisture_provenance
        terms = provenance["transport_drift"]
        self.assertEqual(set(terms), {"advection", "eddy_mix", "grid_smooth"})
        for term in terms.values():
            self.assertGreaterEqual(term["gross_absolute_to_physical_source"] + 1e-12,
                                    abs(term["signed_to_physical_source"]))
        self.assertAlmostEqual(sum(t["signed_mm_year_equivalent"] for t in terms.values()),
                               provenance["budget"]["numerical_transport_adjustment"], places=7)
        provenance["transport_gross_absolute_to_physical_source"] = 0.2
        health = build_simulation_health(self.grid, self.cfg,
            elevation=self.elevation, land=self.land, climate=climate)
        checks = {c["id"]: c for c in health["checks"]}
        self.assertEqual(checks["climate.moisture_budget_closure"]["status"], "pass")
        self.assertEqual(checks["climate.moisture_transport_drift"]["status"], "warning")
        del provenance["transport_gross_absolute_to_physical_source"]
        legacy = build_simulation_health(self.grid, self.cfg,
            elevation=self.elevation, land=self.land, climate=climate)
        self.assertNotIn("climate.moisture_transport_drift", {c["id"] for c in legacy["checks"]})

    def test_eddy_default_offsets_and_local_long_wave_derivation(self):
        from types import SimpleNamespace
        for height, expected in ((720, [16, 8, 4, 2]), (360, [8, 4, 2, 1])):
            offsets = []
            grid = SimpleNamespace(h=height, radius_km=CONFIG.radius_km,
                roll_x=lambda field, offset: offsets.append(offset) or field,
                roll_y=lambda field, offset: field)
            climate = Climate.__new__(Climate)
            climate.g = grid
            climate._eddy_mix(np.ones((1, 1), dtype=np.float32),
                              CONFIG.eddy_mixing, CONFIG.eddy_length_km)
            self.assertEqual(offsets[::2], expected)
            dx = np.pi * CONFIG.radius_km * 1000 / height
            strength = 1 - (1 - CONFIG.eddy_mixing) ** .25
            kappa = strength * dx ** 2 * sum(o ** 2 for o in expected) / (4 * 30000)
            self.assertAlmostEqual(kappa, 278650, delta=20)
            offsets.clear()
            # Python ties-to-even rounding is part of the existing stencil.
            climate._eddy_mix(np.ones((1, 1), dtype=np.float32), .45, 2.5 * dx / 1000)
            self.assertEqual(offsets[::2], [2, 1, 1, 1])

    def test_real_eddy_operator_damps_a_long_wave_at_both_build_resolutions(self):
        measured = []
        for height in (720, 360):
            grid = Grid(2 * height, height, CONFIG.radius_km)
            wave = np.cos(2 * np.pi * np.arange(grid.w) / grid.w)
            field = np.broadcast_to(1 + .1 * wave, (grid.h, grid.w)).copy()
            climate = Climate.__new__(Climate)
            climate.g = grid
            result = climate._eddy_mix(field, CONFIG.eddy_mixing, CONFIG.eddy_length_km)
            # Equatorial samples stay away from the polar boundary; extract
            # Fourier amplitude from the actual operator, not its formula.
            amplitude = np.dot(result[height // 2] - 1, wave) / np.dot(wave, wave)
            kappa = -np.log(amplitude / .1) * (CONFIG.radius_km * 1000) ** 2 / 30000
            self.assertAlmostEqual(kappa, 278650, delta=200)
            measured.append(kappa)
        self.assertAlmostEqual(measured[0], measured[1], delta=.1)


if __name__ == "__main__":
    unittest.main()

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


if __name__ == "__main__":
    unittest.main()

"""Köppen's dry-climate threshold: R = 20T + offset.

The offset depends on *when* the rain falls, measured over half the year:

    280 mm  if >= 70% of the year's rain falls in the warm half-year
      0 mm  if >= 70% falls in the cold half-year
    140 mm  otherwise

The original implementation asked about seasonality instead of timing, and
wired the answer to the wrong constant — `p_dry > 0.85 * p_wet` tests for an
*even* distribution but was given the cold-season value of 0. On a measured
world it put 97.4% of land on the warm-season constant, systematically
over-classifying dryness.
"""

import ast
import dataclasses
import types
import unittest

import numpy as np

from world.biomes import koppen_offset
from world.climate import Climate
from world.config import CONFIG, LIMITS, config_schema
from world.sphere import Grid


def fake_climate(warm_share, *, annual=800.0, shape=(2, 2)):
    """A climate carrying only what the offset rule reads."""
    share = np.full(shape, float(warm_share))
    return types.SimpleNamespace(
        precip_annual=np.full(shape, annual),
        precip_warm_half_share=share,
        precip_warm_half=share * annual,
        precip_cold_half=(1.0 - share) * annual,
        precip_wettest=np.full(shape, annual),
        precip_driest=np.full(shape, annual),
    )


class OffsetRuleTests(unittest.TestCase):
    def test_the_three_constants_follow_the_seventy_percent_rule(self):
        cases = [
            (1.00, CONFIG.koppen_offset_summer_mm),   # all rain in the warm half
            (0.75, CONFIG.koppen_offset_summer_mm),
            (0.70, CONFIG.koppen_offset_summer_mm),   # boundary is inclusive
            (0.69, CONFIG.koppen_offset_even_mm),
            (0.50, CONFIG.koppen_offset_even_mm),     # perfectly even
            (0.31, CONFIG.koppen_offset_even_mm),
            (0.30, CONFIG.koppen_offset_winter_mm),   # cold half holds 70%
            (0.00, CONFIG.koppen_offset_winter_mm),
        ]
        for share, expected in cases:
            offset = koppen_offset(CONFIG, fake_climate(share))
            self.assertTrue(
                np.all(offset == expected),
                f"warm-half share {share} should give offset {expected}, "
                f"got {np.unique(offset)}",
            )

    def test_evenly_watered_ground_no_longer_gets_the_cold_season_constant(self):
        # This is the defect itself: an even split was handed offset 0.
        offset = koppen_offset(CONFIG, fake_climate(0.5))
        self.assertTrue(np.all(offset == CONFIG.koppen_offset_even_mm))
        self.assertNotEqual(CONFIG.koppen_offset_even_mm,
                            CONFIG.koppen_offset_winter_mm)

    def test_a_higher_offset_means_a_drier_classification(self):
        # Direction check, so a future edit cannot invert the rule silently.
        warm = koppen_offset(CONFIG, fake_climate(0.95))
        cold = koppen_offset(CONFIG, fake_climate(0.05))
        t_ann, p_ann = 15.0, 700.0
        aridity_warm = p_ann / max(20.0 * t_ann + float(warm.flat[0]), 60.0)
        aridity_cold = p_ann / max(20.0 * t_ann + float(cold.flat[0]), 60.0)
        self.assertLess(aridity_warm, aridity_cold)


class ModelVersionTests(unittest.TestCase):
    def test_the_corrected_model_is_the_only_model(self):
        # The original rule measured on a world at ~5% of land reclassified,
        # less arid, rainforest and monsoon forest untouched (0.8.x evidence).
        # Before 1.0 it is not kept: a world saved under it loads on the
        # current version, 3 since the wetlands split into four kinds.
        from world.config import load_saved_config
        self.assertEqual(CONFIG.biome_model_version, 4)
        self.assertEqual(LIMITS["biome_model_version"], (4, 4))
        for old in (1, 2):
            saved, report = load_saved_config({"biome_model_version": old, "seed": 1})
            self.assertEqual(saved.biome_model_version, 4)
            self.assertIn("biome_model_version", report["clamped"])
        source = open("world/biomes.py", encoding="utf-8").read()
        self.assertNotIn("biome_model_version", source)

    def test_the_version_is_provenance_not_a_studio_slider(self):
        exposed = {field["name"] for group in config_schema()
                   for field in group["fields"]}
        self.assertNotIn("biome_model_version", exposed)

    def test_the_version_is_written_into_a_saved_world_config(self):
        # generate.py saves every dataclass field beside the world, so the
        # classifier that produced a world is recorded with it.
        saved = {field.name: getattr(CONFIG, field.name)
                 for field in dataclasses.fields(CONFIG)}
        self.assertEqual(saved["biome_model_version"], 4)

    def test_a_climate_without_the_half_year_split_falls_back_to_even(self):
        # A saved or hand-built climate from before this change must not crash
        # and must not guess: "evenly distributed" is the neutral constant.
        old = types.SimpleNamespace(precip_annual=np.zeros((2, 3)))
        offset = koppen_offset(CONFIG, old)
        self.assertEqual(offset.shape, (2, 3))
        self.assertTrue(np.all(offset == CONFIG.koppen_offset_even_mm))


class HalfYearSplitTests(unittest.TestCase):
    """The split is per cell, by that cell's own temperature."""

    def setUp(self):
        self.grid = Grid(8, 4, 6100.0)
        elevation = np.zeros((4, 8))
        land = np.ones((4, 8), dtype=bool)
        self.climate = Climate(self.grid, CONFIG, elevation, land)

    def _seasons(self, temps, precip, weights):
        names = ("midwinter", "spring", "midsummer", "autumn")
        self.climate.seasons = {
            name: {"temperature": np.asarray(temps[i], dtype=float),
                   "precip_mm": np.asarray(precip[i], dtype=float),
                   "wind_u": np.zeros((4, 8)), "wind_v": np.zeros((4, 8))}
            for i, name in enumerate(names)
        }
        self.climate.season_weights = np.asarray(weights, dtype=float)

    def _compute(self):
        # Exercise the same arithmetic the run() tail performs.
        precs = np.stack([s["precip_mm"] for s in self.climate.seasons.values()])
        season_temps = np.stack(
            [s["temperature"] for s in self.climate.seasons.values()])
        jj, ii = np.indices(season_temps.shape[1:])
        weighted = precs * self.climate.season_weights[:, None, None]
        order = np.argsort(season_temps, axis=0)
        cold = weighted[order[0], jj, ii] + weighted[order[1], jj, ii]
        warm = weighted[order[2], jj, ii] + weighted[order[3], jj, ii]
        return warm, cold, warm / np.maximum(warm + cold, 1e-9)

    def test_opposite_hemispheres_pick_opposite_seasons(self):
        base = np.ones((4, 8))
        north = np.zeros((4, 8), dtype=bool)
        north[:2] = True
        # Season 2 is warm in the north and cold in the south, and vice versa.
        temps = [np.where(north, -10.0, 10.0) * base,
                 base * 0.0,
                 np.where(north, 10.0, -10.0) * base,
                 base * 0.0]
        # All the rain falls in season 2.
        precip = [base * 0.0, base * 0.0, base * 400.0, base * 0.0]
        self._seasons(temps, precip, [0.25, 0.25, 0.25, 0.25])
        _warm, _cold, share = self._compute()
        # The north's warm half holds the rain; the south's cold half does.
        self.assertTrue(np.allclose(share[north], 1.0))
        self.assertTrue(np.allclose(share[~north], 0.0))

    def test_season_length_is_weighted_not_assumed_equal(self):
        base = np.ones((4, 8))
        temps = [base * -5, base * 0, base * 20, base * 0]
        # Equal rates in the warmest and coldest seasons.
        precip = [base * 100.0, base * 0.0, base * 100.0, base * 0.0]
        # On an eccentric orbit the warm season lasts three times as long.
        self._seasons(temps, precip, [0.15, 0.2, 0.45, 0.2])
        warm, cold, share = self._compute()
        self.assertGreater(float(share.flat[0]), 0.5)
        self.assertAlmostEqual(float(warm.flat[0]), 45.0, places=6)
        self.assertAlmostEqual(float(cold.flat[0]), 15.0, places=6)

    def test_the_share_is_a_fraction_of_the_whole_year(self):
        base = np.ones((4, 8))
        temps = [base * -5, base * 0, base * 20, base * 5]
        precip = [base * 40.0, base * 60.0, base * 80.0, base * 20.0]
        weights = [0.25, 0.25, 0.25, 0.25]
        self._seasons(temps, precip, weights)
        warm, cold, share = self._compute()
        year = float((np.stack(precip) * np.asarray(weights)[:, None, None])
                     .sum(axis=0).flat[0])
        self.assertAlmostEqual(float(warm.flat[0] + cold.flat[0]), year, places=6)
        self.assertTrue(np.all((share >= 0.0) & (share <= 1.0)))


def _biome_classification_calls(source):
    """Resolve the biome classifier rather than unrelated `classify` names."""
    tree = ast.parse(source)
    imports = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.setdefault(alias.asname or alias.name.split('.')[0], set()).add(
                    alias.name if alias.asname else alias.name.split('.')[0])
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ''
            if node.level:
                module = 'world' + ('.' + module if module else '')
            for alias in node.names:
                if alias.name == '*':
                    if module == 'world.biomes':
                        imports.setdefault('classify', set()).add('world.biomes.classify')
                else:
                    imports.setdefault(alias.asname or alias.name, set()).add(
                        module + '.' + alias.name)

    calls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        target = node.func
        parts = []
        while isinstance(target, ast.Attribute):
            parts.insert(0, target.attr)
            target = target.value
        if isinstance(target, ast.Name):
            # Keep every possible import target: a function-local rock import
            # must not hide a biome call elsewhere in the same source file.
            if any('.'.join((name, *parts)) == 'world.biomes.classify'
                   for name in imports.get(target.id, {target.id})):
                calls.append(node.lineno)
    return calls


class SavedWorldIsolationTests(unittest.TestCase):
    """A world already on disk keeps the biomes it was generated with."""

    def test_classification_only_runs_inside_a_generating_pipeline(self):
        # Existing worlds are untouched because nothing reclassifies them on
        # read — the biome map is served from world_data.npz. If a future
        # change adds a recompute-on-read path, this fails and the decision
        # becomes explicit rather than silent.
        from pathlib import Path

        repo = Path(__file__).resolve().parents[1]
        # The sculpt quick look classifies a coarse, throwaway copy of the
        # world with pending edits applied; it never serves or replaces the
        # saved biome map, which is what this guards. A continent or region
        # map's surface step (C5) classifies its own fine tiles while it is
        # being generated and saves them beside the world, never over it.
        allowed = {"generate.py", "devplate.py", "world/override.py",
                   "world/biomes.py", "world/quick_look.py",
                   "world/continent_surface.py"}
        callers = set()
        for path in list(repo.glob("*.py")) + list((repo / "world").glob("*.py")):
            relative = path.relative_to(repo).as_posix()
            text = path.read_text(encoding="utf-8")
            if _biome_classification_calls(text):
                callers.add(relative)
        self.assertEqual(
            callers - allowed, set(),
            "biome classification must not run on a read path",
        )

    def test_the_guard_finds_biome_aliases_without_confusing_rock_classification(self):
        for source in (
            'from world.biomes import classify\nclassify(grid)',
            'from .biomes import classify as choose\nchoose(grid)',
            'import world.biomes\nworld.biomes.classify(grid)',
            'import world.biomes as bio\nbio.classify(grid)',
            'from world import biomes as bio\nbio.classify(grid)',
            'from . import biomes\nbiomes.classify(grid)',
            'from .biomes import *\nclassify(grid)',
            'def read():\n    from .biomes import classify\n    return classify(grid)',
            ('from .biomes import classify\ndef read():\n    return classify(grid)\n'
             'def rocks():\n    from .lithology import classify\n    return classify(fields)'),
        ):
            with self.subTest(source=source):
                self.assertTrue(_biome_classification_calls(source))
        for source in (
            'from .lithology import classify\nclassify(fields)',
            'from world import lithology\nlithology.classify(fields)',
            'from .biomes import BIOME_INDEX\ndef classify(fields):\n    return fields',
            'text = "classify(grid)"\n# world.biomes.classify(grid)',
        ):
            with self.subTest(source=source):
                self.assertEqual(_biome_classification_calls(source), [])

    def test_read_paths_use_the_stored_biome_map(self):
        from pathlib import Path

        repo = Path(__file__).resolve().parents[1]
        for name in ("world/regions.py", "world/travel.py", "world/cell_inspector.py"):
            text = (repo / name).read_text(encoding="utf-8")
            self.assertIn("biome_id", text, name)
            self.assertNotIn("from .biomes import classify", text)

        import tempfile
        from unittest.mock import patch
        from tests.test_dynamic_maps import _saved_world
        from world.dynamic_map_fields import _resampled_fields
        with tempfile.TemporaryDirectory() as folder:
            _saved_world(folder)
            with np.load(str(Path(folder) / "world_data.npz")) as data:
                expected = data["biome_id"]
                with patch("world.biomes.classify", side_effect=AssertionError(
                        "A read-only map reclassified the saved world")):
                    for scale in (1, 2):
                        got = _resampled_fields(data, "biomes", scale, folder)["biome_id"]
                        enlarged = np.repeat(np.repeat(expected, scale, axis=0), scale, axis=1)
                        np.testing.assert_array_equal(got, enlarged)



class ClassificationImpactTests(unittest.TestCase):
    """End to end on a real simulated climate, at diagnostic resolution."""

    @classmethod
    def setUpClass(cls):
        from world.glaciation import Glaciation
        from world.hydrology import Hydrology
        from world.tectonics import Tectonics
        from world.tides import Tides

        cls.cfg = dataclasses.replace(
            CONFIG, seed=60613, width=180, height=90,
            moisture_iterations=40, current_iterations=120)
        grid = Grid(cls.cfg.width, cls.cfg.height, cls.cfg.radius_km)
        tectonics = Tectonics(grid, cls.cfg, np.random.default_rng(cls.cfg.seed))
        elevation = tectonics.run()
        land = tectonics.land
        climate = Climate(grid, cls.cfg, elevation, land).run()
        glacial = Glaciation(grid, cls.cfg, elevation, land, climate,
                             tectonics=tectonics).run()
        # The troughs the outlet glaciers cut below the sea are sea, as
        # world/override.py hands them to the hydrology.
        land = land & ~glacial.fjord_sea
        hydrology = Hydrology(
            grid, cls.cfg, glacial.elevation, land, climate.precip_annual,
            climate.temp_annual, climate=climate, glaciation=glacial,
            tectonics=tectonics)
        hydrology.land = land
        hydrology.run()
        hydrology.tides = Tides(grid, cls.cfg, hydrology.elev, land,
                                orbital_state=climate.orbital_state).run()
        cls.grid, cls.land, cls.climate, cls.hydrology = (
            grid, land, climate, hydrology)


    def test_a_real_climate_produces_all_three_offset_classes(self):
        share = self.climate.precip_warm_half_share
        self.assertTrue(np.any(share >= 0.70))
        self.assertTrue(np.any(share <= 0.30))
        self.assertTrue(np.any((share > 0.30) & (share < 0.70)))


if __name__ == "__main__":
    unittest.main()

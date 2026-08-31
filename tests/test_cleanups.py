"""The tail of the post-v0.2 audit: small defects and the player-mode fix."""

import dataclasses
import re
import tempfile
import types
import unittest
from pathlib import Path

import numpy as np

from world.analysis import label_components, latitude_band_summary
from world.config import CONFIG, config_schema
from world.sphere import Grid


REPO = Path(__file__).resolve().parents[1]


class ClimateCleanupTests(unittest.TestCase):
    """B10 — a dead assignment that read like an unfinished edit."""

    def test_sea_surface_temperature_is_assigned_once(self):
        source = (REPO / "world" / "climate.py").read_text(encoding="utf-8")
        assignments = re.findall(r"^\s*sst = np\.where", source, re.MULTILINE)
        self.assertEqual(len(assignments), 1)
        self.assertNotIn("sst = np.where(self.ocean, t, np.nan)", source)


class ConfigNoteTests(unittest.TestCase):
    """B11 — an orphaned comment reached the Advanced Settings help text."""

    def test_each_setting_note_belongs_to_its_own_field(self):
        notes = {field["name"]: field["note"]
                 for group in config_schema() for field in group["fields"]}
        self.assertEqual(notes["land_break_polar_cap"],
                         "extra detail where the map stretches")
        # No note may carry a second comment marker glued onto the end.
        for name, note in notes.items():
            self.assertNotIn("#", note, f"{name} has a run-on note: {note!r}")

    def test_the_stranded_comment_found_its_field(self):
        source = (REPO / "world" / "config.py").read_text(encoding="utf-8")
        line = next(row for row in source.splitlines()
                    if row.strip().startswith("rift_sill_floor:"))
        self.assertIn("how deep the trough is", line)


class PlateAnchorTests(unittest.TestCase):
    """B12 — an empty candidate list reached np.argmin([])."""

    def test_a_single_plate_world_does_not_raise(self):
        from world.tectonics import Tectonics

        cfg = dataclasses.replace(CONFIG, seed=3, width=60, height=30)
        grid = Grid(cfg.width, cfg.height, cfg.radius_km)
        tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
        # Stand in for the degenerate mosaic: no contact between plates.
        tectonics.plate_id = np.zeros((grid.h, grid.w), dtype=np.int32)
        tectonics.continental_mask = np.zeros((grid.h, grid.w), dtype=bool)
        tectonics.plates = [types.SimpleNamespace(
            id=0, seed_xyz=np.array([1.0, 0.0, 0.0]),
            euler=np.array([0.0, 0.0, 1.0]), omega=1.0,
            velocity=lambda xyz: np.zeros_like(xyz))]
        self.assertEqual(tectonics._plate_boundary_candidates(), [])
        tectonics._assign_correlated_plate_motions()
        self.assertEqual(tectonics.primary_ridge_anchors, [])
        self.assertEqual(tectonics.motion_model, "uncorrelated_snapshot")


class LatitudeBandTests(unittest.TestCase):
    """B14 — an empty band emitted a different row shape into the summary."""

    def setUp(self):
        self.grid = Grid(72, 36, 6371.0)
        shape = (36, 72)
        self.climate = types.SimpleNamespace(
            temp_annual=np.full(shape, 12.0),
            temp_warmest=np.full(shape, 20.0),
            temp_coldest=np.full(shape, 4.0),
            precip_annual=np.full(shape, 800.0),
        )

    def test_every_row_has_the_same_keys_and_label_format(self):
        land = np.zeros((36, 72), dtype=bool)
        land[18:20, 10:20] = True          # equatorial land only
        rows = latitude_band_summary(self.grid, land, self.climate, None)
        expected = {"band", "land_km2", "land_share", "temp_c",
                    "temp_range_c", "precip_mm"}
        populated = [row for row in rows if row["land_km2"] > 0]
        self.assertTrue(populated, "the fixture should populate one band")
        self.assertLess(len(populated), len(rows), "and leave others empty")
        for row in rows:
            self.assertEqual(set(row), expected, row["band"])
            self.assertRegex(row["band"], r"^[+-]\d+° to [+-]\d+°$")

    def test_an_empty_band_reports_zero_land_and_no_measurements(self):
        land = np.zeros((36, 72), dtype=bool)
        land[18:20, 10:20] = True
        rows = latitude_band_summary(self.grid, land, self.climate, None)
        empty = next(row for row in rows if row["land_km2"] == 0.0)
        self.assertEqual(empty["land_share"], 0.0)
        self.assertIsNone(empty["temp_c"])
        self.assertIsNone(empty["precip_mm"])

    def test_a_world_with_no_land_still_produces_well_formed_rows(self):
        rows = latitude_band_summary(
            self.grid, np.zeros((36, 72), dtype=bool), self.climate, None)
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(row["land_km2"] == 0.0 for row in rows))


class ComponentDocstringTests(unittest.TestCase):
    """B15 — the docstring claimed polar connectivity that does not exist."""

    def test_the_docstring_describes_the_actual_connectivity(self):
        doc = label_components.__doc__
        self.assertIn("four-connected", doc)
        self.assertIn("Longitude wraps", doc)
        self.assertIn("Latitude does *not*", doc)
        # The limit is stated rather than implied, and the old claim is only
        # present as history, marked as something that was never true.
        self.assertIn("two components", doc)
        self.assertIn("which they never did", doc)

    def test_longitude_still_wraps(self):
        grid = Grid(16, 8, 6371.0)
        mask = np.zeros((8, 16), dtype=bool)
        mask[4, 0] = mask[4, 15] = True     # either side of the seam
        _labels, components = label_components(grid, mask)
        self.assertEqual(len(components), 1)


class SeedscanTests(unittest.TestCase):
    """B20 — an ocean world crashed, and shapes were measured on the sheet."""

    def test_an_empty_component_list_is_handled_not_indexed(self):
        source = (REPO / "seedscan.py").read_text(encoding="utf-8")
        block = source.split("for seed in seeds:")[1].split("\n    print(")[0]
        self.assertIn("no landmass above", block)
        # The guard has to come before the row that indexes sizes[0].
        self.assertLess(block.index("if not sizes.size"),
                        block.index("sizes[0]"))

    def test_shape_is_measured_on_the_sphere_not_in_index_space(self):
        source = (REPO / "seedscan.py").read_text(encoding="utf-8")
        block = source.split("def silhouette")[1]
        self.assertIn("grid.xyz[cells[:, 0], cells[:, 1]]", block)
        self.assertNotIn("cells.astype(np.float64) - cells.mean(axis=0)", block)

    def test_a_polar_disc_is_not_reported_as_elongated(self):
        # The old covariance ran on raw (row, column) indices, where a cell at
        # 70 degrees is a third the width of one at the equator — so a round
        # polar landmass measured as three times longer than it is wide.
        from seedscan import silhouette

        grid = Grid(360, 180, 6371.0)
        mask = np.zeros((180, 360), dtype=bool)
        lat = grid.lat2d_deg
        lon = grid.lon2d_deg
        centre_lat, centre_lon = 70.0, 0.0
        north = np.deg2rad(lat - centre_lat) * grid.radius_km
        east = (np.deg2rad(lon - centre_lon)
                * grid.radius_km * np.cos(np.deg2rad(lat)))
        mask[np.hypot(north, east) < 1200.0] = True

        _labels, components = label_components(grid, mask, min_area_km2=1.0e5)
        self.assertTrue(components)
        self.assertNotIn("long", silhouette(grid, mask, components))


class DataRootResolutionTests(unittest.TestCase):
    """One seam decides where worlds live, resolved per call."""

    def test_no_module_freezes_the_library_path_at_import(self):
        for name in ("world/manager.py", "world/trash.py", "studio.py"):
            source = (REPO / name).read_text(encoding="utf-8")
            frozen = [line.strip() for line in source.splitlines()
                      if re.match(r"^(WORLDS_DIR|TRASH_DIR|INDEX_PATH|"
                                  r"HISTORIES_DIR)\s*=", line)]
            self.assertEqual(frozen, [], f"{name} captures a path at import")

    def test_manager_and_trash_agree_after_the_root_moves(self):
        from unittest import mock

        import world.manager as manager
        import world.trash as trash

        first = Path(tempfile.gettempdir()) / "atlas-seam-one"
        with mock.patch("world.paths.worlds_root", lambda: first):
            self.assertEqual(manager.worlds_dir(), str(first))
            self.assertEqual(manager.trash_dir(), str(first / ".trash"))
            self.assertEqual(trash.trash_root(), str(first / ".trash"))
        # And again, to a different root: the answer has to follow.
        second = Path(tempfile.gettempdir()) / "atlas-seam-two"
        with mock.patch("world.paths.worlds_root", lambda: second):
            self.assertEqual(manager.worlds_dir(), str(second))
            self.assertEqual(trash.trash_root(), str(second / ".trash"))

    def test_the_http_layer_follows_the_same_seam(self):
        from unittest import mock

        import studio

        root = Path(tempfile.gettempdir()) / "atlas-seam-http"
        with mock.patch("world.paths.worlds_root", lambda: root):
            self.assertEqual(studio.worlds_dir(), str(root))
            self.assertEqual(studio._histories_dir(),
                             str(root / ".geologic-history"))


class PlayerModePersistenceTests(unittest.TestCase):
    """B19 — the presentation must survive a reload, and fail safe."""

    def setUp(self):
        self.app = (REPO / "web" / "app.js").read_text(encoding="utf-8")
        self.campaign = (REPO / "web" / "campaign.js").read_text(
            encoding="utf-8")
        self.index = (REPO / "web" / "index.html").read_text(encoding="utf-8")

    def test_the_presentation_is_persisted_with_its_campaign_and_layer(self):
        block = self.campaign.split("function savePlayerMode")[1].split(
            "\nfunction ")[0]
        for key in ("worldId", "campaignId", "view"):
            self.assertIn(key, block)
        self.assertIn("PLAYER_MODE_KEY", block)

    def test_only_an_explicit_exit_clears_the_saved_state(self):
        # Switching worlds and opening a region both leave the presentation,
        # but neither is the author saying "stop presenting".
        client = self.app + self.campaign
        for marker in ("setCampaignPlayerMode(false, { persist: false })",):
            self.assertIn(marker, client)
        exits = re.findall(
            r"setCampaignPlayerMode\(false\)(?!\s*,)", client)
        # Exit button, the unavailable-screen button, Escape, and the author
        # opening a saved region — which is only reachable outside player mode,
        # so it is a no-op there.
        self.assertEqual(len(exits), 4, exits)

    def test_leaving_one_world_does_not_erase_another_worlds_presentation(self):
        block = self.campaign.split("function savePlayerMode")[1].split(
            "\nfunction ")[0]
        self.assertIn("saved.worldId === state.activeWorldId", block)

    def test_restore_never_falls_back_to_the_author_dashboard(self):
        block = self.campaign.split("function restorePlayerMode")[1].split(
            "\nfunction ")[0]
        # Every failure path enters player mode first, then explains itself.
        self.assertEqual(block.count("setCampaignPlayerMode(true"), 3)
        self.assertEqual(block.count("setCampaignPlayerUnavailable("), 2)
        self.assertIn("saved.worldId !== state.activeWorldId", block)

    def test_a_failed_campaign_load_holds_the_neutral_screen(self):
        block = self.campaign.split("async function loadCampaigns")[1].split(
            "\nfunction ")[0]
        self.assertIn("restorePlayerMode()", block)
        self.assertIn("setCampaignPlayerUnavailable(", block)

    def test_the_neutral_screen_exists_and_hides_the_author_surface(self):
        self.assertIn('id="campaign-player-unavailable"', self.index)
        self.assertIn('id="campaign-unavailable-exit"', self.index)
        styles = (REPO / "web" / "styles.css").read_text(encoding="utf-8")
        self.assertIn("body.campaign-player-blocked .campaign-stage", styles)
        self.assertIn(".campaign-author-tools { display: none !important; }",
                      styles)

    def test_a_region_link_cannot_leave_the_presentation(self):
        # In player mode the region rows are shown to the table; opening one
        # used to switch to the author World workspace.
        block = self.campaign.split("data-campaign-open-region")[-1]
        block = block.split("const remove =")[0] if "const remove =" in block else block
        self.assertIn("if (state.campaignPlayerMode) return;", self.campaign)


if __name__ == "__main__":
    unittest.main()

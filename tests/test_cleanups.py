"""The tail of the post-v0.2 audit: small defects and the player-mode fix."""

from app_composition_probe import run_world_open_probe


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


class ComponentConnectivityTests(unittest.TestCase):
    """Four-connected components wrap longitude but not the polar edges."""

    def test_polar_lobes_and_diagonal_cells_remain_separate(self):
        grid = Grid(16, 8, 6371.0)
        mask = np.zeros((8, 16), dtype=bool)
        mask[0, 2] = mask[0, 8] = mask[7, 2] = mask[1, 3] = True
        _labels, components = label_components(grid, mask)
        self.assertEqual(len(components), 4)

    def test_longitude_still_wraps(self):
        grid = Grid(16, 8, 6371.0)
        mask = np.zeros((8, 16), dtype=bool)
        mask[4, 0] = mask[4, 15] = True     # either side of the seam
        _labels, components = label_components(grid, mask)
        self.assertEqual(len(components), 1)


class SeedscanTests(unittest.TestCase):
    """B20 — an ocean world crashed, and shapes were measured on the sheet."""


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
        from studio_routes.geologic_history import history_dir

        root = Path(tempfile.gettempdir()) / "atlas-seam-http"
        with mock.patch("world.paths.worlds_root", lambda: root):
            self.assertEqual(studio.worlds_dir(), str(root))
            self.assertEqual(history_dir(studio.worlds_dir(), "history_abc123"),
                             str(root / ".geologic-history" / "history_abc123"))


class PlayerModePersistenceTests(unittest.TestCase):
    """B19 — the presentation must survive a reload, and fail safe."""

    def setUp(self):
        self.app = (REPO / "web" / "app.js").read_text(encoding="utf-8")
        self.campaign = (REPO / "web" / "campaign.js").read_text(
            encoding="utf-8")
        self.index = (REPO / "web" / "index.html").read_text(encoding="utf-8")


    def test_only_an_explicit_exit_clears_the_saved_state(self):
        result = run_world_open_probe("""
          await openWorld();const exits=calls.filter(call=>call[0]==='setCampaignPlayerMode');
          const nodes=new Map(),node=()=>({innerHTML:'',textContent:'',dataset:{},value:'',options:[],
            classList:{toggle(){},add(){},remove(){},contains:()=>false},setAttribute(){},removeAttribute(){},querySelectorAll:()=>[]});
          const doc={body:node(),dispatchEvent(){},querySelectorAll:()=>[],getElementById:id=>{
            if(!nodes.has(id))nodes.set(id,node());return nodes.get(id);}};
          global.CustomEvent=class{constructor(type){this.type=type;}};
          const memory=new Map([['cartovox.playerMode',JSON.stringify({worldId:'saved',campaignId:'c1',view:'relief'})]]);
          const storage={getItem:key=>memory.get(key),setItem:(key,value)=>memory.set(key,value),removeItem:key=>memory.delete(key)};
          const campaign=webModule('campaign.js').create({document:doc,storage,state});
          state.campaignData=null;campaign.setPlayerMode(false,{persist:false});
          const kept=JSON.parse(memory.get('cartovox.playerMode'));
          campaign.setPlayerMode(false);return {exits,kept,removed:!memory.has('cartovox.playerMode')};
        """)
        self.assertEqual(result, {'exits': [['setCampaignPlayerMode', False, {'persist': False}]],
            'kept': {'worldId': 'saved', 'campaignId': 'c1', 'view': 'relief'}, 'removed': True})


if __name__ == "__main__":
    unittest.main()

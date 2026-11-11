import json
import dataclasses
import os
import re
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from world.biomes import BIOME_INDEX, smooth_biome_boundaries
from world.cartographer_packs import build_cartographer_packs
from world.campaign import load_campaigns, update_campaigns
from world.civilization import Civilization
from world.lore_map import build_lore_overlay
from world.lore_override import (reapply_to_world, save_generated_lore,
                                 save_lore_overrides, apply_lore_overrides)
from world.deferred_atlas import (render_deferred_atlas,
                                  write_atlas_source)
from world.health import _Report
from world.metrics import story_affordances
from world.render import _visible_river_reaches
from world.progress import FULL_PIPELINE, Progress
from world.regions import (region_catalog, lens_summary,
                           render_regional_image)
from world.regional_projects import (load_regional_projects,
                                     update_regional_projects)
from world.historical_maps import (load_historical_map,
                                   update_historical_map)
from world.sphere import Grid
from world.config import CONFIG
from world.tectonics import Tectonics
from world.travel import solve_travel_route
from world.travel_inputs import travel_places


class FeedbackImprovementTests(unittest.TestCase):
    def test_campaign_profiles_preserve_spoiler_controls_and_authored_links(self):
        with tempfile.TemporaryDirectory() as world_dir:
            created = update_campaigns(world_dir, {
                "action": "create", "name": "Salt Road",
            })
            campaign_id = created["active_id"]
            updated = update_campaigns(world_dir, {
                "action": "update", "campaign_id": campaign_id,
                "updates": {
                    "player_title": "The chart you inherited",
                    "visible_map_views": [],
                    "visible_lore_categories": ["capitals"],
                    "revealed_feature_ids": ["wonder_1"],
                },
            })
            campaign = updated["campaigns"][0]
            self.assertEqual(campaign["visible_map_views"], [])
            self.assertEqual(campaign["visible_lore_categories"], ["capitals"])
            self.assertEqual(campaign["revealed_feature_ids"], ["wonder_1"])

            updated = update_campaigns(world_dir, {
                "action": "save_track", "campaign_id": campaign_id,
                "track": {
                    "id": "track_1", "title": "Pilgrim road",
                    "coordinates": [[179.5, 10], [-179.5, 12], [-170, 15]],
                    "player_visible": False,
                },
            })
            updated = update_campaigns(world_dir, {
                "action": "save_region", "campaign_id": campaign_id,
                "region": {
                    "id": "region_1", "title": "The Narrows",
                    "lat": 11, "lon": 181, "radius_km": 1200,
                    "view": "biomes",
                },
            })
            restored = load_campaigns(world_dir)
            campaign = restored["campaigns"][0]
            self.assertEqual(campaign["tracks"][0]["coordinates"][1], [-179.5, 12.0])
            self.assertFalse(campaign["tracks"][0]["player_visible"])
            self.assertEqual(campaign["regions"][0]["lon"], -179.0)
            self.assertEqual(campaign["regions"][0]["view"], "biomes")

    def test_campaign_ui_exposes_player_mode_and_journey_links(self):
        with open("web/index.html", "r", encoding="utf-8") as handle:
            markup = handle.read()
        with open("web/map-interactions.js", "r", encoding="utf-8") as handle:
            script = handle.read()
        with open("web/campaign.js", "r", encoding="utf-8") as handle:
            script += handle.read()
        self.assertIn('data-tab="campaign"', markup)
        self.assertIn('id="campaign-present"', markup)
        self.assertIn('id="travel-save-campaign"', markup)
        self.assertIn('id="btn-save-region-campaign"', markup)
        self.assertIn("campaignFeatureIsVisible", script)
        self.assertIn("data-campaign-track", script)

    def test_regional_lens_scroll_is_not_intercepted_by_map_zoom(self):
        with open("web/map-interactions.js", "r", encoding="utf-8") as handle:
            script = handle.read()
        with open("web/styles.css", "r", encoding="utf-8") as handle:
            styles = handle.read()

        selector = script.split("const MAP_INTERFACE_SELECTOR", 1)[1]
        selector = selector.split("].join(', ');", 1)[0]
        wheel_handler = script.split("function handleWheel", 1)[1]
        wheel_handler = wheel_handler.split("function zoomIn", 1)[0]
        self.assertIn(".region-explorer", selector)
        self.assertIn("mapEventTargetsInterface(event)", wheel_handler)
        self.assertLess(wheel_handler.index("mapEventTargetsInterface(event)"),
                        wheel_handler.index("event.preventDefault()"))
        region_rule = re.search(
            r"\.region-explorer\s*\{\s*z-index:\s*9;(?P<body>.*?)\}",
            styles,
            re.DOTALL,
        )
        self.assertIsNotNone(region_rule)
        region_styles = region_rule.group("body")
        self.assertIn("overflow-y: auto", region_styles)
        self.assertIn("overscroll-behavior: contain", region_styles)
        self.assertIn("scrollbar-gutter: stable", region_styles)
        self.assertIn(".region-explorer .explorer-panel-head", styles)

    def test_floating_map_windows_own_mouse_and_wheel_interactions(self):
        with open("web/map-interactions.js", "r", encoding="utf-8") as handle:
            script = handle.read()

        selector = script.split("const MAP_INTERFACE_SELECTOR", 1)[1]
        selector = selector.split("].join(', ');", 1)[0]
        for panel in (
            ".cell-inspector",
            ".lore-overlay-panel",
            ".lore-feature-card",
            ".region-explorer",
            ".climate-lab-panel",
            ".weather-year-panel",
            ".director-audit-panel",
            ".erosion-lab-panel",
            ".map-hud",
        ):
            self.assertIn(panel, selector)

        mousedown_handler = script.split("function handleMouseDown", 1)[1]
        mousedown_handler = mousedown_handler.split("function handleMouseUp", 1)[0]
        self.assertIn("mapEventTargetsInterface(event)", mousedown_handler)
        self.assertLess(mousedown_handler.index("mapEventTargetsInterface(event)"),
                        mousedown_handler.index("event.preventDefault()"))

        wheel_handler = script.split("function handleWheel", 1)[1]
        wheel_handler = wheel_handler.split("function zoomIn", 1)[0]
        self.assertIn("if (mapEventTargetsInterface(event)) return;", wheel_handler)
        self.assertLess(wheel_handler.index("mapEventTargetsInterface(event)"),
                        wheel_handler.index("event.preventDefault()"))

    def test_embedded_browser_inputs_use_application_modal(self):
        with open("web/app.js", "r", encoding="utf-8") as handle:
            script = handle.read()
        with open("web/index.html", "r", encoding="utf-8") as handle:
            markup = handle.read()
        with open("web/editor.js", "r", encoding="utf-8") as handle:
            editor = handle.read()
        self.assertNotIn("prompt(", script)
        self.assertNotIn("prompt(", editor)
        self.assertIn('id="text-input-modal"', markup)
        self.assertIn("requestTextInput", script)

    def test_atlas_controls_expose_label_profiles_and_deferred_rendering(self):
        with open("web/index.html", "r", encoding="utf-8") as handle:
            markup = handle.read()
        with open("web/app.js", "r", encoding="utf-8") as handle:
            script = handle.read()
        with open("web/create-generation-controls.js", "r",
                  encoding="utf-8") as handle:
            script += handle.read()
        with open("web/atlas-browser.js", "r", encoding="utf-8") as handle:
            script += handle.read()
        with open("world/config.py", "r", encoding="utf-8") as handle:
            config = handle.read()
        self.assertIn('id="header-atlas-label-profile"', markup)
        self.assertIn('id="header-atlas-label-output"', markup)
        self.assertIn('value="unlabelled"', markup)
        self.assertIn('value="both" selected', markup)
        self.assertIn("atlasLabelProfile", script)
        self.assertIn("atlasLabelOutput", script)
        self.assertIn("label_output", script)
        self.assertIn("label_profile", script)
        self.assertNotIn('id="header-atlas-village-density"', markup)
        self.assertIn("atlas_village_label_density", config)
        self.assertIn("Render remaining plates", script)

    def test_compact_lore_rename_menu_reaches_physical_atlas_names(self):
        with open("web/index.html", "r", encoding="utf-8") as handle:
            markup = handle.read()
        with open("web/app.js", "r", encoding="utf-8") as handle:
            script = handle.read()
        with open("web/lore-editor.js", "r", encoding="utf-8") as handle:
            script += handle.read()
        with open("web/atlas-browser.js", "r", encoding="utf-8") as handle:
            script += handle.read()
        for kind in ("range", "river", "lake", "water", "desert"):
            self.assertIn(f'<option value="{kind}"', markup)
        for bucket in ("ranges", "rivers", "lakes", "waters", "deserts"):
            self.assertIn(bucket, script)
        self.assertIn("refreshAtlasLabels", script)
        self.assertIn("/atlas/render-variants", script)

    def test_generation_composer_is_scoped_to_create_not_global_header(self):
        with open("web/index.html", "r", encoding="utf-8") as handle:
            markup = handle.read()
        with open("web/styles.css", "r", encoding="utf-8") as handle:
            styles = handle.read()
        header = markup.split('<header class="app-header">', 1)[1].split("</header>", 1)[0]
        create = markup.split('<section id="tab-explorer"', 1)[1].split('<section id="tab-history"', 1)[0]
        self.assertNotIn('id="header-preset-select"', header)
        self.assertNotIn('id="header-seed-input"', header)
        self.assertIn('id="create-build-details"', create)
        self.assertIn('id="header-preset-select"', create)
        self.assertIn('id="header-seed-input"', create)
        # The Build stage carries the generation contract, after the brief.
        self.assertLess(create.index('class="foundry-layout"'),
                        create.index('id="create-build-details"'))
        self.assertRegex(styles, r"\.nav-tabs\s*\{[^}]*overflow-x:\s*auto")

    def test_expected_client_disconnect_does_not_escape_safe_write(self):
        from studio import StudioHandler

        class DisconnectedWriter:
            def write(self, _body):
                raise BrokenPipeError("browser closed the response")

        handler = StudioHandler.__new__(StudioHandler)
        handler.send_response = lambda _status: None
        handler.send_header = lambda _key, _value: None
        handler.end_headers = lambda: None
        handler.wfile = DisconnectedWriter()
        self.assertFalse(handler._send_bytes(b"map", "image/png"))

    def test_warning_titles_name_the_problem(self):
        report = _Report("test")
        report.add(
            "tectonics.ridge_swell_signal_positive", "Tectonics", "warning",
            "Ridges produce a positive seafloor swell", "Signal not found")
        report.add(
            "ecology.biome_speckle", "Ecology", "warning",
            "Biome regions are spatially coherent", "3.24% are isolated")
        self.assertEqual(report.checks[0]["title"],
                         "The sea floor does not rise where plates pull apart")
        self.assertEqual(report.checks[1]["title"],
                         "Some biomes are scattered as single specks")

    def test_story_affordances_respect_island_avoidance(self):
        metrics = {
            "high_latitude_land_share": 0.05, "coast_complexity": 40,
            "island_count": 30, "inland_sea_area_mkm2": 0.0,
            "twin_mass_ratio": 0.1, "major_continent_count": 1,
            "largest_land_share": 0.91, "polar_land_share": 0.05,
            "tropical_land_share": 0.2,
        }
        stories = story_affordances(
            metrics, "pangaea", [{"rule": "avoid a scattered island world"}])
        self.assertFalse(any("island" in story.lower() for story in stories))

    def test_local_settlement_rename_updates_names_and_lore_references(self):
        lore = {
            "realms": [], "cultures": [], "religions": [],
            "places_of_power": [], "timeline": [],
            "story_hooks": [{"title": "Road to Birchrest",
                              "synopsis": "Birchrest closes its gates."}],
        }
        names = {"cities": {"s1": "Birchrest"}}
        updated = apply_lore_overrides(
            lore, {"renames": {"cities": {"s1": "Birchhaven"}}}, names)
        self.assertEqual(names["cities"]["s1"], "Birchhaven")
        self.assertEqual(updated["story_hooks"][0]["title"],
                         "Road to Birchhaven")

    def test_quick_relief_keeps_major_reaches_and_reduces_minor_noise(self):
        reaches = [
            {"id": index, "stream_order": 1 if index < 18 else 3,
             "mean_discharge_m3s": float(index + 1)}
            for index in range(20)
        ]
        quick = _visible_river_reaches(reaches, 720)
        full = _visible_river_reaches(reaches, 1440)
        self.assertLess(len(quick), len(full))
        self.assertTrue(all(reach in quick for reach in reaches[-2:]))

    def test_deferred_atlas_uses_saved_fields_without_resimulation(self):
        with tempfile.TemporaryDirectory() as world_dir:
            shape = (4, 8)
            land = np.ones(shape, dtype=bool)
            saved = {
                "land": land, "elevation": np.zeros(shape),
                "biome_id": np.zeros(shape, dtype=np.int16),
                "canopy": np.zeros(shape), "is_river": np.zeros(shape, dtype=bool),
                "drainage_km2": np.ones(shape), "lake": np.zeros(shape, dtype=bool),
                "salt_pan": np.zeros(shape, dtype=bool),
                "realm": np.zeros(shape, dtype=np.int16),
                "fantasy_id": np.zeros(shape, dtype=np.int16),
                "fantasy_intensity": np.zeros(shape),
                "boundary_type": np.zeros(shape, dtype=np.int8),
            }
            np.savez_compressed(os.path.join(world_dir, "world_data.npz"), **saved)
            with open(os.path.join(world_dir, "world_config.json"), "w", encoding="utf-8") as handle:
                json.dump({"width": 8, "height": 4, "radius_km": 6371.0}, handle)
            summary = {
                "names": {"world": "Deferred"}, "atlas_plates": [],
                "atlas_render": {"quality": "draft", "completed_count": 0,
                                 "deferred": [{
                                     "kind": "world", "file": "00-world",
                                     "title": "Deferred", "mode": "world",
                                     "region": [-90, 90, -180, 180], "width_px": 600,
                                 }], "complete": False},
            }
            with open(os.path.join(world_dir, "world_summary.json"), "w", encoding="utf-8") as handle:
                json.dump(summary, handle)
            empty = SimpleNamespace(
                river_reaches=[], deltas=[], cradles=[], secondary=[], towns=[],
                roads=[], road_class=[], sea_lanes=[], sea_lane_ends=[], forts=[],
                regions=[], leylines=[])
            write_atlas_source(world_dir, empty, empty, empty, empty)

            def fake_render(_grid, _cfg, _elevation, _land, _hydrology,
                            _biome, _canopy, output_path, **_kwargs):
                Image.new("RGB", (16, 8)).save(output_path)
                if _kwargs.get("companion_path"):
                    Image.new("RGB", (16, 8)).save(_kwargs["companion_path"])

            with patch("world.deferred_atlas.atlas.render_atlas", fake_render):
                result = render_deferred_atlas(world_dir)
            self.assertEqual([row["file"] for row in result["completed"]],
                             ["00-world", "00-world-unlabelled"])
            self.assertFalse(result["deferred"])
            self.assertTrue(os.path.isfile(os.path.join(
                world_dir, "plates", "00-world.webp")))

    def test_lore_rename_is_idempotent_across_derived_exports(self):
        with tempfile.TemporaryDirectory() as world_dir:
            base = {
                "world_name": "Test World",
                "realms": [{
                    "id": "realm_1", "name": "Maunguta", "capital": "Oldport",
                    "culture_id": "culture_1", "culture_name": "Maungutan",
                    "government_type": "Council", "government_desc": "A council.",
                    "motto": "The gate remains", "ruler": {
                        "name": "Aru", "personality": "patient",
                        "secret_motive": "keep the harbour open",
                    },
                    "strategic_strength": "Harbours", "strategic_vulnerability": "Storms",
                    "allies": [], "rivals": [], "disputes": [],
                }],
                "cultures": [{
                    "id": "culture_1", "name": "Maungutan", "exonym": "Gatefolk",
                    "gloss": "people of the gate", "archetype": "maritime",
                    "environment": "coastal", "primary_hearth": "Oldport",
                    "architecture": "stone", "attire": "wool", "diet": "fish",
                    "burial": "sea cairns", "military": "marines",
                    "philosophy": "return", "taboos": "closed gates",
                }],
                "religions": [], "places_of_power": [],
                "timeline": [{"era": "First Era", "summary": "Maunguta rises",
                              "events": [{"year": "12", "event": "Maunguta opens the gate"}]}],
                "story_hooks": [{"title": "Return to Maunguta",
                                  "synopsis": "Maunguta and Birchrest are threatened"}],
                "trade": {"routes": []},
            }
            summary = {
                "names": {"world": "Test World", "realms": {"C1": "Maunguta"},
                          "cities": {"C1": "Oldport", "s1": "Birchrest"}},
                "planet": {}, "cradles": [], "realm_geography": {},
                "lore": base,
            }
            save_generated_lore(world_dir, base)
            with open(os.path.join(world_dir, "world_summary.json"), "w", encoding="utf-8") as handle:
                json.dump(summary, handle)
            with open(os.path.join(world_dir, "WORLDBOOK.md"), "w", encoding="utf-8") as handle:
                handle.write("# Maunguta\n\nMaunguta faces the sea near Birchrest.\n")
            with open(os.path.join(world_dir, "world_features.geojson"), "w", encoding="utf-8") as handle:
                json.dump({"type": "FeatureCollection", "features": [{
                    "type": "Feature", "geometry": {"type": "Point", "coordinates": [0, 0]},
                    "properties": {"name": "Birchrest", "realm": "Maunguta"},
                }]}, handle)
            vectors = os.path.join(world_dir, "vectors")
            os.makedirs(vectors)
            with open(os.path.join(vectors, "world_map.svg"), "w", encoding="utf-8") as handle:
                handle.write("<svg><text>Maunguta</text><text>Birchrest</text></svg>")
            save_lore_overrides(world_dir, {
                "renames": {
                    "realms": {"realm_1": "Maunguta QA"},
                    "cities": {"s1": "Birchhaven"},
                },
            })

            once = reapply_to_world(world_dir)
            twice = reapply_to_world(world_dir)
            self.assertEqual(once, twice)
            self.assertEqual(twice["realms"][0]["name"], "Maunguta QA")
            self.assertEqual(twice["timeline"][0]["events"][0]["event"],
                             "Maunguta QA opens the gate")
            with open(os.path.join(world_dir, "world_summary.json"),
                      "r", encoding="utf-8") as handle:
                refreshed_summary = json.load(handle)
            canonical = {
                record["id"]: record["canonical"]
                for record in refreshed_summary["name_registry"]["records"]
            }
            self.assertEqual(canonical["cities:s1"], "Birchhaven")

            paths = [
                os.path.join(world_dir, "world_lore.json"),
                os.path.join(world_dir, "WORLDBOOK.md"),
                os.path.join(world_dir, "world_features.geojson"),
                os.path.join(vectors, "world_map.svg"),
            ]
            paths.extend(
                os.path.join(root, filename)
                for root, _dirs, files in os.walk(os.path.join(world_dir, "handbooks"))
                for filename in files if filename.endswith(".md")
            )
            paths.extend(
                os.path.join(root, filename)
                for root, _dirs, files in os.walk(os.path.join(world_dir, "codex"))
                for filename in files if filename.endswith(".md")
            )
            for path in paths:
                with open(path, "r", encoding="utf-8") as handle:
                    text = handle.read()
                self.assertNotIn("Maunguta QA QA", text, path)
                self.assertIsNone(re.search(r"\bMaunguta\b(?! QA)", text), path)
                self.assertNotIn("Birchrest", text, path)
            with zipfile.ZipFile(os.path.join(world_dir, "vectors_bundle.zip")) as archive:
                bundled = "\n".join(archive.read(name).decode("utf-8")
                                    for name in archive.namelist())
            self.assertIn("Maunguta QA", bundled)
            self.assertIn("Birchhaven", bundled)
            self.assertNotIn("Maunguta QA QA", bundled)

    def test_progress_cancellation_is_not_swallowed_by_report_shield(self):
        class Stop(RuntimeError):
            pass

        def stop():
            raise Stop("cancel")

        progress = Progress(
            FULL_PIPELINE,
            callback=lambda _fraction, _label: None,
            cancel_check=stop,
        )
        with self.assertRaises(Stop):
            progress.enter("tectonics")

    def test_tectonics_reports_cooperative_internal_boundaries(self):
        class Stop(RuntimeError):
            pass

        cfg = dataclasses.replace(
            CONFIG, width=48, height=24, n_plates=7, n_cratons=5,
            n_assemblies=2, n_microcontinents=1, n_hotspots=1)
        grid = Grid(cfg.width, cfg.height, cfg.radius_km)
        seen = []

        def report(fraction):
            seen.append(float(fraction))
            if fraction >= 0.08:
                raise Stop("cancel inside tectonics")

        with self.assertRaises(Stop):
            Tectonics(grid, cfg, np.random.default_rng(cfg.seed)).run(
                progress=report)
        self.assertGreaterEqual(max(seen), 0.08)

    def _civilization(self, elevation=120.0, harbour=0.04, coast=45.0, warmest=None):
        grid = Grid(8, 4, 100.0)
        shape = (grid.h, grid.w)
        site = grid.w + 1
        land = np.ones(shape, dtype=bool)
        land.reshape(-1)[site + 2] = False
        downstream = np.full(grid.h * grid.w, -1, dtype=np.int64)
        downstream[site] = site + 1
        downstream[site + 1] = site + 2
        civ = Civilization.__new__(Civilization)
        civ.g = grid
        civ.land = land
        civ.elev = np.full(shape, elevation, dtype=float)
        civ.aridity = np.full(shape, 1.4, dtype=float)
        civ.coast_dist = np.full(shape, coast, dtype=float)
        # To the sea's edge: a little under the distance between cell centres.
        civ.shore_dist = np.full(shape, max(0.0, coast - 20.0), dtype=float)
        civ.components = {"harbour": np.full(shape, harbour, dtype=float)}
        civ.hydro = SimpleNamespace(
            drainage_km2=np.full(shape, 120000.0, dtype=float),
            # A great river's driest season (m3/s), wherever a channel runs.
            discharge_min_m3s=np.full(shape, 529.0, dtype=float),
            channel_downstream=downstream,
            # The delta the hydrology built at this river's mouth.
            deltas=[{"row": 1, "col": 3, "reach_km": 120.0}],
        )
        civ.climate = SimpleNamespace(
            precip_wettest=np.full(shape, 1100.0, dtype=float),
            precip_driest=np.full(shape, 300.0, dtype=float),
            precip_warm_season=np.full(shape, 1100.0, dtype=float),
            precip_cold_season=np.full(shape, 300.0, dtype=float),
        )
        if warmest is not None:
            civ.climate.temp_warmest = np.full(shape, warmest, dtype=float)
        return civ, site

    def test_delta_and_maritime_labels_require_low_terminal_coasts(self):
        civ, site = self._civilization()
        self.assertEqual(civ._site_kind(site), "monsoon delta")

        inland, site = self._civilization(elevation=820.0, coast=105.0)
        self.assertNotIn(inland._site_kind(site),
                         {"monsoon delta", "maritime / archipelagic"})

        closed, site = self._civilization()
        closed.hydro.channel_downstream[:] = -1
        self.assertNotEqual(closed._site_kind(site), "monsoon delta")

        # No delta was built, or the rain falls in winter: not a monsoon delta.
        no_delta, site = self._civilization()
        no_delta.hydro.deltas = []
        self.assertNotEqual(no_delta._site_kind(site), "monsoon delta")
        dry_summer, site = self._civilization()
        dry_summer.climate.precip_warm_season, dry_summer.climate.precip_cold_season = (
            dry_summer.climate.precip_cold_season, dry_summer.climate.precip_warm_season)
        self.assertNotEqual(dry_summer._site_kind(site), "monsoon delta")

    def test_no_farming_kind_where_no_month_reaches_ten_degrees(self):
        from world.civilization import COLD_MARGIN
        # The same ground, warm and then polar: only the farming kinds give
        # way. A harbour still fishes, a dry plain and an upland still herd.
        for warmest, expected in ((22.0, "monsoon delta"), (9.5, "maritime / archipelagic")):
            civ, site = self._civilization(warmest=warmest)
            self.assertEqual(civ._site_kind(site), expected)
        for warmest, expected in ((22.0, "rain-fed agrarian heartland"), (9.5, COLD_MARGIN),
                                  (-30.0, COLD_MARGIN)):
            civ, site = self._civilization(harbour=0.0, coast=300.0, warmest=warmest)
            self.assertEqual(civ._site_kind(site), expected)
        for warmest, expected in ((22.0, "river-valley irrigation"), (9.5, "steppe margin / pastoral")):
            civ, site = self._civilization(harbour=0.0, coast=300.0, warmest=warmest)
            civ.hydro.drainage_km2[:] = 200000.0
            civ.aridity[:] = 1.0
            self.assertEqual(civ._site_kind(site), expected)
        for warmest in (22.0, 9.5):
            civ, site = self._civilization(elevation=1500.0, harbour=0.0, coast=300.0, warmest=warmest)
            self.assertEqual(civ._site_kind(site), "highland basin")
        # Ten degrees is the polar line itself: a month that reaches it farms.
        civ, site = self._civilization(harbour=0.0, coast=300.0, warmest=10.0)
        self.assertEqual(civ._site_kind(site), "rain-fed agrarian heartland")

    def test_ground_the_map_draws_as_tundra_is_never_farmland(self):
        from world.civilization import COLD_MARGIN, too_cold_to_farm
        # A site at 11.5 °C drawn as tundra (by an author's biome guide, or by
        # the smoothing before it kept to the polar line) read "rain-fed
        # agrarian heartland".
        for biome, expected in (("temperate_forest", "rain-fed agrarian heartland"),
                                ("tundra", COLD_MARGIN), ("polar_desert", COLD_MARGIN),
                                ("ice_cap", COLD_MARGIN)):
            civ, site = self._civilization(harbour=0.0, coast=300.0, warmest=11.5)
            civ.biome = np.full(civ.land.shape, BIOME_INDEX[biome], dtype=np.int16)
            self.assertEqual(civ._site_kind(site), expected)
        self.assertTrue(too_cold_to_farm(11.5, "Tundra"))
        self.assertTrue(too_cold_to_farm(9.9, "Boreal forest"))
        self.assertFalse(too_cold_to_farm(10.0, "Boreal forest"))
        self.assertFalse(too_cold_to_farm(None, None))

    def test_no_farming_kind_where_only_the_cool_seasons_are_wet(self):
        """Dim Star 576601: eleven rain-fed farming towns past the warmest-
        month line had no growing window in the Agricultural calendar (their
        wet seasons 7-10 °C, their warm one dry), so Living History grew no
        crop there while their markets sold grain. The kind reads the
        calendar's seasons as well, and the record keeps the verdict the
        market, the city plan, the builder and the dossier read."""
        from world.civilization import COLD_MARGIN, settlement_too_cold, too_cold_by_seasons

        def site_with(summer_rain):
            civ, site = self._civilization(harbour=0.0, coast=300.0, warmest=12.5)
            shape = civ.land.shape
            civ.cfg = SimpleNamespace(lapse_rate_c_per_km=6.5)
            civ.biome = np.full(shape, BIOME_INDEX["temperate_forest"], dtype=np.int16)
            civ.surface = SimpleNamespace(
                fertility=np.full(shape, 0.95), soil_depth_m=np.full(shape, 2.0),
                drainage=np.full(shape, 0.65), rockiness=np.full(shape, 0.3))
            civ.hydro.is_river = np.zeros(shape, dtype=bool)
            civ.hydro.lake = np.zeros(shape, dtype=bool)
            civ.hydro.groundwater_storage_mm = np.full(shape, 2500.0)
            civ.climate.precip_annual = np.full(shape, 900.0)
            civ.climate.temp_annual = np.full(shape, 8.0)
            civ.climate.season_weights = np.full(4, 0.25)
            civ.climate.seasons = {
                season: {"temperature": np.full(shape, temperature), "precip_raw": np.full(shape, rain)}
                for season, temperature, rain in (("midwinter", 3.0, 1.0), ("spring", 8.5, 3.0),
                                                  ("midsummer", 12.0, summer_rain), ("autumn", 8.5, 3.0))}
            return civ, site

        civ, site = site_with(0.01)
        self.assertTrue(civ._too_cold(*divmod(site, civ.g.w)))
        self.assertEqual(civ._site_kind(site), COLD_MARGIN)
        civ, site = site_with(3.0)                    # a wet summer: farmland
        self.assertFalse(civ._too_cold(*divmod(site, civ.g.w)))
        self.assertEqual(civ._site_kind(site), "rain-fed agrarian heartland")
        # A record's verdict decides for every reader; a hand-made place
        # without one is read on the polar line.
        harbour = {"kind": "maritime / archipelagic", "temp_warmest_c": 12.5,
                   "biome": "Temperate broadleaf forest", "too_cold_to_farm": True}
        self.assertTrue(settlement_too_cold(harbour) and too_cold_by_seasons(harbour))
        self.assertFalse(settlement_too_cold({**harbour, "too_cold_to_farm": False}))
        self.assertTrue(settlement_too_cold({"kind": COLD_MARGIN, "too_cold_to_farm": False}))
        self.assertTrue(settlement_too_cold({"temp_warmest_c": 9.5}))
        self.assertTrue(settlement_too_cold({}, 9.5))
        self.assertFalse(too_cold_by_seasons({"temp_warmest_c": 9.5, "too_cold_to_farm": True}))

    def test_no_farming_kind_where_it_is_too_dry_and_no_river_waters_it(self):
        """A desert town on a river draining 116,009 km2 (compact 60613 t343)
        had no growing window while its market sold rice and fruit: the
        calendar now waters fields within reach of a reliable river (perennial,
        and still carrying 10 m3/s in its driest season) or fresh lake, so it
        farms. Without one, a site too dry for any window is a dry plain's
        herds, never farmland, and its record says so."""
        from world.civilization import (settlement_cannot_farm, settlement_too_cold,
                                        settlement_too_dry)

        def desert(river, low_flow=529.0, regime=1, catchment=120000.0):
            civ, site = self._civilization(harbour=0.0, coast=300.0, warmest=31.0)
            shape = civ.land.shape
            civ.cfg = SimpleNamespace(lapse_rate_c_per_km=6.5)
            civ.biome = np.full(shape, BIOME_INDEX["hot_desert"], dtype=np.int16)
            civ.surface = SimpleNamespace(
                fertility=np.full(shape, 0.8), soil_depth_m=np.full(shape, 1.5),
                drainage=np.full(shape, 0.65), rockiness=np.full(shape, 0.1))
            civ.hydro.is_river = np.zeros(shape, dtype=bool)
            civ.hydro.is_river.reshape(-1)[site] = river
            civ.hydro.discharge_min_m3s = np.full(shape, low_flow)
            civ.hydro.channel_regime_id = np.where(civ.hydro.is_river, regime, 0).astype(np.int8)
            civ.hydro.drainage_km2 = np.full(shape, catchment)
            civ.hydro.lake = np.zeros(shape, dtype=bool)
            civ.hydro.lake_regime_id = np.zeros(shape, dtype=np.int8)
            civ.hydro.groundwater_storage_mm = np.full(shape, 20.0)
            civ.climate.precip_annual = np.full(shape, 20.0)
            civ.climate.temp_annual = np.full(shape, 21.75)
            civ.climate.season_weights = np.full(4, 0.25)
            civ.climate.seasons = {
                season: {"temperature": np.full(shape, temperature), "precip_raw": np.ones(shape)}
                for season, temperature in (("midwinter", 14.0), ("spring", 22.0),
                                            ("midsummer", 29.0), ("autumn", 22.0))}
            return civ, site

        civ, site = desert(river=False)
        at = divmod(site, civ.g.w)
        self.assertTrue(civ._too_dry(*at))
        self.assertFalse(civ._too_cold(*at))
        self.assertEqual(civ._site_kind(site), "steppe margin / pastoral")
        civ, site = desert(river=True)                # the river waters its fields
        self.assertFalse(civ._too_dry(*divmod(site, civ.g.w)))
        self.assertEqual(civ._site_kind(site), "rain-fed agrarian heartland")
        # Reliable by its driest season's flow, not its catchment: compact
        # 576601 t332's river drains 41,359 km2 and still carries 21 m3/s; a
        # perennial stream of 3 m3/s waters no town's fields, nor does a
        # great river the hydrology calls seasonal.
        civ, site = desert(river=True, low_flow=21.3, catchment=41359.0)
        self.assertFalse(civ._too_dry(*divmod(site, civ.g.w)))
        self.assertEqual(civ._site_kind(site), "rain-fed agrarian heartland")
        for low_flow, regime in ((3.0, 1), (12.0, 2)):
            civ, site = desert(river=True, low_flow=low_flow, regime=regime)
            self.assertTrue(civ._too_dry(*divmod(site, civ.g.w)), (low_flow, regime))
            self.assertEqual(civ._site_kind(site), "steppe margin / pastoral")
        # The record's verdicts decide for every reader; cold reads first.
        town = {"kind": "steppe margin / pastoral", "temp_warmest_c": 31.0,
                "biome": "Subtropical desert", "too_cold_to_farm": False, "too_dry_to_farm": True}
        self.assertTrue(settlement_too_dry(town) and settlement_cannot_farm(town))
        self.assertFalse(settlement_too_cold(town))
        self.assertFalse(settlement_cannot_farm({**town, "too_dry_to_farm": False}))
        self.assertFalse(settlement_too_dry({**town, "too_cold_to_farm": True}))
        self.assertFalse(settlement_too_dry({"kind": "steppe margin / pastoral"}))

    def test_the_maritime_kind_reads_the_distance_to_the_sea_edge(self):
        from world.civilization import COASTAL_KM
        civ, site = self._civilization(harbour=0.04, coast=45.0, warmest=22.0)
        civ.hydro.drainage_km2[:] = 1000.0
        for shore, expected in ((0.0, "maritime / archipelagic"),
                                (COASTAL_KM - 1.0, "maritime / archipelagic"),
                                (COASTAL_KM, "rain-fed agrarian heartland")):
            civ.shore_dist[:] = shore
            self.assertEqual(civ._site_kind(site), expected)

    def test_the_monsoon_delta_reads_the_distance_to_the_sea_edge(self):
        """The delta's coast test was 90 km between cell centres while every
        other coastal reading had moved to the shore distance: a delta town
        must be on the coast by the one coastal line."""
        from world.civilization import COASTAL_KM
        for centres, shore, expected in ((45.0, 0.0, "monsoon delta"),
                                         (100.0, 0.0, "monsoon delta"),
                                         (75.0, COASTAL_KM - 1.0, "monsoon delta"),
                                         (75.0, COASTAL_KM, "rain-fed agrarian heartland")):
            civ, site = self._civilization(coast=centres, warmest=22.0)
            civ.shore_dist[:] = shore
            self.assertEqual(civ._site_kind(site), expected, (centres, shore))

    def test_shore_distance_is_to_the_sea_edge_and_nothing_on_a_coastal_cell(self):
        from world.civilization import shore_distance_km
        from world.sphere import jump_flood_distance
        grid = Grid(64, 32, 6371.0)
        land = np.ones((grid.h, grid.w), dtype=bool)
        land[:, 40:] = False                   # sea from column 40 east
        coast, nearest = jump_flood_distance(grid, ~land)
        shore = shore_distance_km(grid, land, coast, nearest)
        row = grid.h // 2
        ew = 2 * np.pi * 6371.0 / grid.w * np.cos(np.deg2rad(grid.lat2d_deg[row, 0]))
        # A cell beside the sea is on the coast; three cells in, the shore is
        # two and a half cells away, not three cell centres.
        self.assertEqual(shore[row, 39], 0.0)
        self.assertGreater(coast[row, 39], 0.9 * ew)
        self.assertAlmostEqual(shore[row, 37], coast[row, 37] - 0.5 * ew, delta=0.02 * ew)
        self.assertAlmostEqual(shore[row, 37], 2.5 * ew, delta=0.05 * ew)
        self.assertTrue((shore[~land] == 0.0).all())

    def test_cradle_variety_never_reaches_for_a_cold_margin(self):
        from world.civilization import COLD_MARGIN
        grid = Grid(16, 8, 1000.0)

        def pick(scores):
            civ = Civilization.__new__(Civilization)
            civ.g = grid
            civ.land = np.ones((grid.h, grid.w), dtype=bool)
            civ.anchors, civ.adopt = [], []
            # No local rebuild holds this world's peoples (a4ffb810).
            civ.held = None
            # A new world: no saved settlements to hold.
            civ.previous = {}
            # Every place is then sized from the farmland round its cell
            # (world/settlement_population.py): no water routing, so no lakes.
            civ.hydro = None
            civ.cfg = SimpleNamespace(
                civilisation="full", n_cradles=2, cradle_min_separation_km=1.0,
                n_secondary=0, settled_landmass_min_km2=1e12, n_towns=0,
                town_min_separation_km=1.0, port_max_coast_km=160.0, port_share=0.5)
            civ.suitability = np.zeros((grid.h, grid.w))
            kinds = {}
            for (row, col), (score, kind) in scores.items():
                civ.suitability[row, col] = score
                kinds[row * grid.w + col] = kind
            civ._site_kind = lambda idx: kinds.get(int(idx), "rain-fed agrarian heartland")
            civ._describe = lambda idx, primary: {
                "index": int(idx), "kind": kinds[int(idx)],
                "row": int(idx) // grid.w, "col": int(idx) % grid.w,
                "coast_distance_km": 999.0, "harbour": 0.0}
            cradles, _secondary = civ.pick_centres()
            return [record["kind"] for record in cradles]

        farmland = ((2, 2), (1.0, "rain-fed agrarian heartland"))
        cold = ((2, 8), (0.9, COLD_MARGIN))
        steppe = ((5, 12), (0.85, "steppe margin / pastoral"))
        # A different hearth type within reach of the best is taken for
        # variety; a cold margin is not a hearth type, so it is not.
        self.assertEqual(pick(dict([farmland, cold, steppe])),
                         ["rain-fed agrarian heartland", "steppe margin / pastoral"])
        # On its own merit it can still be chosen.
        self.assertEqual(pick(dict([farmland, cold])),
                         ["rain-fed agrarian heartland", COLD_MARGIN])

    def test_a_cold_margin_has_every_kind_table_and_no_farmland_in_it(self):
        from world import lore, markets
        from world.civilization import COLD_MARGIN, CRADLE_TYPES
        for kind in CRADLE_TYPES + [COLD_MARGIN]:
            for table in (lore.KIND_LABEL, lore.KIND_GOV, lore.KIND_TITLE,
                          lore.GOVERNMENT_ALTERNATIVES, markets._WAY_OF_LIFE):
                self.assertIn(kind, table)
        words = " ".join([lore.KIND_LABEL[COLD_MARGIN], *lore.KIND_GOV[COLD_MARGIN]]
                         + [" ".join(option) for option in lore.GOVERNMENT_ALTERNATIVES[COLD_MARGIN]]).lower()
        for farming in ("harvest", "grain", "granar", "field", "farm", "crop", "orchard",
                        "plough", "canal", "terrace", "estate"):
            self.assertNotIn(farming, words)
        self.assertFalse({"grain", "fruit", "rice", "livestock", "flax"}
                         & set(markets._WAY_OF_LIFE[COLD_MARGIN]))
        self.assertEqual(lore.culture_archetype(COLD_MARGIN, {"lat": -81.8}),
                         "hunters and herders of the cold margin")

    def test_biome_smoothing_changes_only_isolated_mutable_land(self):
        grid = Grid(8, 4, 6371.0)
        forest = BIOME_INDEX["temperate_forest"]
        desert = BIOME_INDEX["hot_desert"]
        ocean = BIOME_INDEX["ocean"]
        values = np.full((4, 8), forest, dtype=np.int16)
        values[1, 3] = desert
        values[2, 5] = ocean
        mutable = np.ones(values.shape, dtype=bool)
        mutable[2, 5] = False
        result = smooth_biome_boundaries(grid, values, mutable, passes=1)
        self.assertEqual(result[1, 3], forest)
        self.assertEqual(result[2, 5], ocean)

    def test_biome_smoothing_never_crosses_the_polar_line(self):
        """A lone cell a few tenths of a degree warm of the line took the
        tundra around it, and one just cold of it the forest around it (a
        cold-margin town at 9.95 °C sat on temperate broadleaf forest)."""
        grid = Grid(8, 6, 6371.0)
        tundra = BIOME_INDEX["tundra"]
        forest = BIOME_INDEX["temperate_forest"]
        taiga = BIOME_INDEX["taiga"]
        alpine = BIOME_INDEX["alpine"]
        values = np.full((6, 8), tundra, dtype=np.int16)
        values[:, 4:] = forest
        values[2, 1] = taiga          # warm cell in the tundra
        values[2, 6] = tundra         # polar cell in the forest
        values[4, 6] = alpine         # polar cell, a class drawn on either side
        polar = np.zeros((6, 8), dtype=bool)
        polar[:, :4] = True
        polar[2, 1] = False
        polar[2, 6] = polar[4, 6] = True
        mutable = np.ones(values.shape, dtype=bool)
        result = smooth_biome_boundaries(grid, values, mutable, passes=1, polar=polar)
        self.assertEqual(result[2, 1], taiga)
        self.assertEqual(result[2, 6], tundra)
        self.assertEqual(result[4, 6], alpine)
        self.assertTrue((result == values).all())
        # Without the line, each took its neighbours' class.
        result = smooth_biome_boundaries(grid, values, mutable, passes=1)
        self.assertEqual((result[2, 1], result[2, 6], result[4, 6]), (tundra, forest, forest))
        # On its own side a speck still goes: a lone taiga cell in warm
        # forest, a lone alpine cell in the tundra.
        values[2, 1], values[2, 6] = alpine, taiga
        polar[2, 1], polar[2, 6] = True, False
        result = smooth_biome_boundaries(grid, values, mutable, passes=1, polar=polar)
        self.assertEqual((result[2, 1], result[2, 6]), (tundra, forest))

    def test_travel_lab_routes_across_saved_world_fields(self):
        with tempfile.TemporaryDirectory() as world_dir:
            height, width = 12, 24
            land = np.zeros((height, width), dtype=bool)
            land[4:8, 2:22] = True
            elevation = np.where(land, 160.0, -1400.0)
            summary = {
                "cradles": [{"row": 6, "col": 3, "lat": -7.5, "lon": -127.5,
                              "kind": "rain-fed agrarian heartland", "port": False,
                              "coast_distance_km": 200.0, "suitability": 0.9}],
                "secondary_centres": [{"row": 6, "col": 19, "lat": -7.5, "lon": 112.5,
                                       "kind": "rain-fed agrarian heartland", "port": False,
                                       "coast_distance_km": 200.0, "suitability": 0.8}],
                "towns": [],
                "names": {"cities": {"C1": "Westgate", "s1": "Eastmere"}},
            }
            with open(os.path.join(world_dir, "world_summary.json"), "w", encoding="utf-8") as handle:
                json.dump(summary, handle)
            with open(os.path.join(world_dir, "world_config.json"), "w", encoding="utf-8") as handle:
                json.dump({"radius_km": 6371.0}, handle)
            with open(os.path.join(world_dir, "world_features.geojson"), "w", encoding="utf-8") as handle:
                json.dump({"type": "FeatureCollection", "features": []}, handle)
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                land=land, elevation=elevation,
                biome_id=np.full((height, width), BIOME_INDEX["temperate_grass"], dtype=np.int16),
                realm=np.where(land, 0, -1).astype(np.int16),
                is_river=np.zeros((height, width), dtype=bool),
                resource_primary_id=np.zeros((height, width), dtype=np.int16),
                fantasy_intensity=np.zeros((height, width), dtype=np.float32),
                soil_rockiness=np.zeros((height, width), dtype=np.float32),
                current_u=np.zeros((height, width), dtype=np.float32),
                current_v=np.zeros((height, width), dtype=np.float32),
                temp_annual=np.full((height, width), 15.0, dtype=np.float32),
                temp_coldest=np.full((height, width), 4.0, dtype=np.float32),
                temp_warmest=np.full((height, width), 24.0, dtype=np.float32),
                precip_annual=np.full((height, width), 800.0, dtype=np.float32),
            )
            catalog = travel_places(world_dir)
            self.assertEqual([row["name"] for row in catalog["places"]],
                             ["Westgate", "Eastmere"])
            route = solve_travel_route(
                world_dir, "C1", "s1", "foot", "annual",
                profile="trade", party_size=6)
            self.assertGreater(route["distance_km"], 0)
            self.assertGreater(route["travel_days"], 0)
            self.assertGreater(len(route["route"]["coordinates"]), 1)
            self.assertEqual(route["profile"], "trade")
            self.assertEqual(route["supplies"]["party_size"], 6)
            self.assertIn("ascent_m", route["elevation_profile"])
            self.assertEqual(len(route["alternatives"]), 3)
            self.assertIn("suggested_trade_units", route["tolls"])
            self.assertTrue(route["market_opportunities"])

    def test_lore_overlay_joins_generated_and_author_places(self):
        with tempfile.TemporaryDirectory() as world_dir:
            summary = {
                "cradles": [{"lat": 12, "lon": 30, "kind": "river valley"}],
                "secondary_centres": [{"lat": 15, "lon": 34, "port": True}],
                "towns": [], "passes": [], "places_of_power": [],
                "names": {"cities": {"C1": "Aster", "s1": "Blue Quay"}},
            }
            with open(os.path.join(world_dir, "world_summary.json"), "w", encoding="utf-8") as handle:
                json.dump(summary, handle)
            with open(os.path.join(world_dir, "world_lore.json"), "w", encoding="utf-8") as handle:
                json.dump({"realms": [{"name": "Aster Crown", "capital": "Aster",
                                        "government_desc": "A river council."}],
                           "cultures": [], "places_of_power": [], "story_hooks": [],
                           "timeline": [{"era": "The River Age", "summary": "A first polity.",
                                         "events": [{"id": "found_aster", "year": "Year 1",
                                                     "event": "Aster is founded.",
                                                     "location": "Aster",
                                                     "participants": ["Aster Crown"],
                                                     "persistent_consequence": "The city endures."}]}]}, handle)
            with open(os.path.join(world_dir, "world_features.geojson"), "w", encoding="utf-8") as handle:
                json.dump({"features": [
                    {"geometry": {"type": "Point", "coordinates": [30, 12]},
                     "properties": {"id": "C1", "name": "Aster",
                                    "type": "Capital City"}},
                    {"geometry": {"type": "MultiLineString", "coordinates": [
                        [[30, 12], [34, 15]], [[-170, 4], [-160, 5]],
                     ]},
                     "properties": {"id": "road_1", "name": "Aster Road",
                                    "type": "Road", "route_class": "trunk",
                                    "length_km": 420}},
                ]}, handle)
            with open(os.path.join(world_dir, "overrides.json"), "w", encoding="utf-8") as handle:
                json.dump({"custom_pois": [{"name": "The Red Door", "description": "Author canon",
                                             "lat": -5, "lon": 179.5}]}, handle)
            result = build_lore_overlay(world_dir)
            self.assertEqual(len([row for row in result["features"] if row["name"] == "Aster"]), 1)
            categories = {row["name"]: row["category"] for row in result["features"]}
            self.assertEqual(categories["Blue Quay"], "ports")
            self.assertEqual(categories["The Red Door"], "story_pins")
            self.assertEqual(result["schema_version"], 2)
            self.assertEqual(result["routes"][0]["name"], "Aster Road")
            self.assertEqual(result["routes"][0]["category"], "roads")
            self.assertEqual(len(result["routes"][0]["segments"]), 2)
            self.assertEqual(
                next(row for row in result["features"]
                     if row["name"] == "The Red Door")["icon"], "landmark")
            aster = next(row for row in result["features"] if row["name"] == "Aster")
            self.assertEqual(aster["realm"], "Aster Crown")

            history = update_historical_map(world_dir, {"action": "initialize"})
            self.assertEqual(history["eras"][0]["title"], "The River Age")
            inherited = history["eras"][0]["events"][0]
            self.assertEqual(inherited["source_event_id"], "found_aster")
            self.assertEqual(inherited["geometry"]["coordinates"], [30.0, 12.0])
            self.assertTrue(inherited["persistent"])
            history = update_historical_map(world_dir, {
                "action": "add_era", "era": {"title": "The Long Road", "year_label": "Year 80"},
            })
            era_id = history["active_era_id"]
            update_historical_map(world_dir, {
                "action": "save_event", "era_id": era_id,
                "event": {"id": "migration_1", "type": "migration",
                          "title": "The western crossing", "persistent": True,
                          "geometry": {"type": "line", "coordinates": [[30, 12], [45, 14], [60, 10]]}},
            })
            restored_history = load_historical_map(world_dir)
            self.assertEqual(restored_history["eras"][1]["events"][0]["type"], "migration")
            self.assertEqual(len(restored_history["eras"][1]["events"][0]["geometry"]["coordinates"]), 3)

    def test_chronicle_ui_supports_era_playback_and_map_geometry(self):
        with open("web/index.html", "r", encoding="utf-8") as handle:
            markup = handle.read()
        with open("web/app.js", "r", encoding="utf-8") as handle:
            script = handle.read()
        with open("web/chronicle.js", "r", encoding="utf-8") as handle:
            script += handle.read()
        self.assertIn('data-tab="chronicle"', markup)
        self.assertIn('id="chronicle-timeline"', markup)
        self.assertIn('id="chronicle-cumulative"', markup)
        self.assertIn("visibleChronicleEvents", script)
        self.assertIn("historicalDrawPoints", script)

    def test_regional_lens_summarizes_and_wraps_antimeridian(self):
        with tempfile.TemporaryDirectory() as world_dir:
            height, width = 20, 40
            land = np.ones((height, width), dtype=bool)
            elevation = np.tile(np.arange(width), (height, 1)).astype(float)
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"), land=land,
                elevation=elevation,
                biome_id=np.full((height, width), BIOME_INDEX["temperate_forest"], dtype=np.int16),
                temp_annual=np.full((height, width), 12.5),
                precip_annual=np.full((height, width), 900.0),
                is_river=np.zeros((height, width), dtype=bool),
                lake=np.zeros((height, width), dtype=bool),
                realm=np.zeros((height, width), dtype=np.int16),
            )
            summary = {"names": {"realms": {"C1": "Westreach"},
                                  "cities": {"C1": "Seamwatch"}},
                       "atlas_plates": [{"kind": "region", "file": "11-westreach",
                                          "title": "Westreach", "region": [-10, 10, 170, 190]}],
                       "cradles": [{"lat": 0, "lon": 179}],
                       "secondary_centres": [], "towns": [],
                       "passes": [], "places_of_power": []}
            with open(os.path.join(world_dir, "world_summary.json"), "w", encoding="utf-8") as handle:
                json.dump(summary, handle)
            with open(os.path.join(world_dir, "world_features.geojson"), "w", encoding="utf-8") as handle:
                json.dump({"features": []}, handle)
            os.makedirs(os.path.join(world_dir, "projection_sources"))
            pixels = np.zeros((height, width, 3), dtype=np.uint8)
            pixels[:, :, 0] = np.arange(width, dtype=np.uint8)
            Image.fromarray(pixels).save(os.path.join(world_dir, "projection_sources", "01_relief.png"))
            catalog = region_catalog(world_dir)
            self.assertEqual(catalog["regions"][0]["title"], "Westreach")
            lens = lens_summary(world_dir, 0, 179, 900)
            self.assertEqual(lens["stats"]["dominant_realm"], "Westreach")
            self.assertEqual(lens["stats"]["dominant_biome"], "Temperate broadleaf forest")
            image = render_regional_image(world_dir, 0, 179, 900)
            self.assertTrue(image.startswith(b"\x89PNG\r\n\x1a\n"))

            created = update_regional_projects(world_dir, {
                "action": "create", "title": "Westreach campaign map",
                "lat": 0, "lon": 179, "radius_km": 900, "view": "relief",
            })
            project_id = created["active_id"]
            project = created["projects"][0]
            self.assertEqual(project["parent_world_id"], os.path.basename(world_dir))
            self.assertIn("C1", project["inherited_feature_ids"])
            self.assertEqual(project["inherited_features"][0]["name"], "Seamwatch")

            update_regional_projects(world_dir, {
                "action": "save_pin", "project_id": project_id,
                "pin": {"id": "pin_1", "title": "Hidden ford",
                        "lat": 1, "lon": -179.5, "summary": "Cross at dusk."},
            })
            update_regional_projects(world_dir, {
                "action": "save_route", "project_id": project_id,
                "route": {"id": "route_1", "title": "Smuggler path",
                          "coordinates": [[179, 0], [-179, 1], [-177, 2]]},
            })
            restored = load_regional_projects(world_dir)
            self.assertEqual(restored["projects"][0]["pins"][0]["title"],
                             "Hidden ford")
            self.assertEqual(restored["projects"][0]["routes"][0]["coordinates"][1],
                             [-179.0, 1.0])

    def test_regional_project_ui_has_parent_linked_editing_tools(self):
        with open("web/index.html", "r", encoding="utf-8") as handle:
            markup = handle.read()
        with open("web/app.js", "r", encoding="utf-8") as handle:
            script = handle.read()
        with open("web/regional-projects.js", "r", encoding="utf-8") as handle:
            script += handle.read()
        self.assertIn('id="tab-region-project"', markup)
        self.assertIn('data-region-project-tool="pin"', markup)
        self.assertIn('data-region-project-tool="route"', markup)
        self.assertIn("regionalProjectCoordinate", script)
        self.assertIn("refresh_inherited_features", script)

    def test_cartographer_packs_report_partial_worlds_honestly(self):
        result = build_cartographer_packs({"views": [
            {"id": "relief", "title": "Physical relief", "available": True, "url": "/relief"},
            {"id": "style_nautical", "title": "Nautical", "available": False},
        ]})
        navigator = next(row for row in result["packs"] if row["id"] == "bluewater_navigator")
        self.assertTrue(navigator["ready"])
        self.assertEqual(navigator["available_count"], 1)
        self.assertEqual(navigator["resolved_primary_view"], "relief")


if __name__ == "__main__":
    unittest.main()

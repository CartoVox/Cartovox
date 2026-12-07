"""The routing layer: which way into CartoVox, and what the world is for.

Create opened on "choose a recipe and reproducible seed", which assumes the
author already wanted the candidate search. That assumption is why people who
had seen the project kept asking whether CartoVox can import a map or explain its
winds — it can, and they could not find it.

These tests hold the two things that make a routing layer trustworthy: every
destination it offers exists, and it never sets anything without saying so.
"""

import dataclasses
import re
import unittest
from pathlib import Path
from unittest import mock

from world import workflows as wf
from world.config import CONFIG

WEB = Path(__file__).resolve().parent.parent / "web"


class CatalogueTests(unittest.TestCase):
    def test_the_catalogue_validates(self):
        self.assertEqual(wf.validate(), [])

    def test_all_six_starting_paths_are_offered(self):
        self.assertEqual({row["id"] for row in wf.PATHS},
                         {"generate", "import", "draw", "region", "disc", "deep_time"})


    def test_every_purpose_the_feedback_named_is_present(self):
        self.assertEqual({row["id"] for row in wf.PURPOSES},
                         {"campaign", "climate", "atlas", "texture_base",
                          "writing"})


    def test_identifiers_are_unique(self):
        for group in (wf.PATHS, wf.PURPOSES):
            ids = [row["id"] for row in group]
            self.assertEqual(len(ids), len(set(ids)))

    def test_every_purpose_explicitly_declares_domestication_intent(self):
        for row in wf.PURPOSES:
            self.assertIsInstance(row.get("domestication_intent"), bool,
                                  row["id"])
        broken = dict(wf.PURPOSES[0])
        broken.pop("domestication_intent")
        with mock.patch.object(wf, "PURPOSES", (broken,)):
            self.assertTrue(any("domestication-hearth intent" in problem
                                for problem in wf.validate()))


class DestinationTests(unittest.TestCase):
    """Every route has to lead somewhere that exists."""

    def test_every_named_tab_exists_in_the_client(self):
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        present = set(re.findall(r'id="tab-([a-z-]+)"', markup))
        for tab in wf.TABS:
            self.assertIn(tab, present, f"no #tab-{tab} in the client")

    def test_every_action_element_exists_where_it_claims_to(self):
        # An action promising "Choose a heightfield" must point at a control
        # that is really there, or it is a sentence describing where a
        # control is hidden — the thing this layer exists to replace.
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        for row in wf.PATHS:
            element = row["first_action"].get("element")
            if element:
                self.assertIn(f'id="{element}"', markup,
                              f"{row['id']} points at missing #{element}")

    def test_every_tour_task_ends_on_a_live_control(self):
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        for task in wf.CAPABILITY_TOUR:
            self.assertIn(task["tab"], wf.TABS, task["id"])
            self.assertTrue(task["element"], task["id"])
            self.assertIn(f'id="{task["element"]}"', markup, task["id"])

    def test_every_tour_task_states_whether_it_needs_a_world(self):
        # The client sends world-dependent steps to the library instead of to a
        # control that cannot act yet. A task that omitted the flag would be
        # offered from an empty library and end on nothing, so the catalogue
        # requires an explicit answer rather than defaulting to False.
        for task in wf.CAPABILITY_TOUR:
            self.assertIsInstance(task.get("requires_world"), bool, task["id"])
        broken = dict(wf.CAPABILITY_TOUR[0])
        broken.pop("requires_world")
        with mock.patch.object(wf, "CAPABILITY_TOUR", (broken,)):
            self.assertTrue(any("requires a committed world" in problem
                                for problem in wf.validate()))

    def test_every_route_ends_on_a_live_control(self):
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        for path_id in wf.PATH_INDEX:
            next_action = wf.resolve(path_id, "writing")["next_action"]
            self.assertTrue(next_action["element"], path_id)
            self.assertIn(f'id="{next_action["element"]}"', markup, path_id)

    def test_every_action_names_a_real_tab(self):
        for path_id in ("import", "draw"):
            for step in wf.resolve(path_id, "climate")["steps"]:
                self.assertIn(step["tab"], wf.TABS)

    def test_the_drawn_world_route_opens_the_canvas_then_reviews_then_commits(self):
        # Drawing a world is the import pipeline with the author holding the
        # brush, so it must end on the same review-and-commit controls.
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        resolved = wf.resolve("draw", "writing")
        self.assertEqual(
            [step.get("element") for step in resolved["steps"]],
            ["btn-draw-world", "import-workshop", "btn-generate-full"])
        for step in resolved["steps"]:
            self.assertIn(f'id="{step["element"]}"', markup, step["label"])
        surface = resolved["create_surface"]
        self.assertTrue(surface["show_generation_toolbar"])
        self.assertFalse(surface["show_candidate_search"])
        self.assertFalse(surface["show_checklist"])
        self.assertEqual(resolved["next_action"]["element"], "btn-draw-world")


class ConfigTests(unittest.TestCase):
    """A purpose may only set settings that exist."""

    def test_every_override_is_a_real_config_field(self):
        fields = {field.name for field in dataclasses.fields(CONFIG)}
        for row in wf.PURPOSES:
            for name in row["config"]:
                self.assertIn(name, fields,
                              f"purpose {row['id']} sets unknown field {name}")

    def test_every_override_is_inside_its_documented_bounds(self):
        from world.config import LIMITS
        for row in wf.PURPOSES:
            for name, value in row["config"].items():
                bounds = LIMITS.get(name)
                if bounds is None or isinstance(value, bool):
                    continue
                self.assertGreaterEqual(value, bounds[0], f"{row['id']}.{name}")
                self.assertLessEqual(value, bounds[1], f"{row['id']}.{name}")

    def test_a_purpose_may_only_set_what_the_studio_exposes(self):
        # Settings hidden from the studio are dropped silently by the client,
        # so declaring one meant the explanation announced something that had
        # not happened.
        from world.config import _HIDDEN_IN_STUDIO
        for row in wf.PURPOSES:
            for name in row["config"]:
                self.assertNotIn(name, _HIDDEN_IN_STUDIO,
                                 f"purpose {row['id']} sets hidden {name}")

    def test_a_purpose_never_announces_a_setting_that_changes_nothing(self):
        # Setting a field to its own default does nothing, and saying so is
        # worse than staying quiet.
        for row in wf.PURPOSES:
            for name, value in row["config"].items():
                self.assertNotEqual(
                    getattr(CONFIG, name), value,
                    f"purpose {row['id']} sets {name} to its own default")

    def test_the_climate_purpose_turns_on_the_finer_sampling(self):
        # G1 built the twelve-sample tier; this is what makes it findable.
        resolved = wf.resolve("generate", "climate")
        self.assertEqual(resolved["overrides"]["climate_samples_per_year"], 12)

    def test_the_texture_purpose_produces_an_unlabelled_base(self):
        overrides = wf.resolve("generate", "texture_base")["overrides"]
        self.assertFalse(overrides["draw_titles"])
        # No graticule: since Delta V9 no world draws one unless asked.
        self.assertNotIn("draw_graticule", overrides)
        self.assertFalse(CONFIG.draw_graticule)
        self.assertGreater(overrides["data_map_detail_scale"], 1)

    def test_only_the_atlas_purpose_asks_for_the_slowest_stage(self):
        for row in wf.PURPOSES:
            self.assertEqual(row["atlas"], row["id"] == "atlas", row["id"])

    def test_non_atlas_purposes_start_with_a_quick_commit(self):
        for row in wf.PURPOSES:
            resolved = wf.resolve("generate", row["id"])
            self.assertEqual(
                resolved["tier"],
                "full" if row["id"] == "atlas" else "quick", row["id"])

    def test_nation_brief_is_surfaced_only_for_writing_and_game_routes(self):
        for row in wf.PURPOSES:
            visible = wf.resolve("generate", row["id"])["create_surface"][
                "show_nation_brief"]
            self.assertEqual(visible, row["id"] in ("campaign", "writing"),
                             row["id"])

    def test_domestication_intent_is_offered_only_for_writing_and_game(self):
        for path in wf.PATHS:
            for purpose in wf.PURPOSES:
                resolved = wf.resolve(path["id"], purpose["id"])
                visible = resolved["create_surface"][
                    "show_domestication_intent"]
                self.assertEqual(
                    visible, purpose["id"] in ("campaign", "writing"),
                    f"{path['id']}.{purpose['id']}")
                self.assertNotIn("use_domestication_hearths",
                                 resolved["overrides"])


class ResolveTests(unittest.TestCase):
    def test_a_resolution_explains_everything_it_set(self):
        # Nothing may be configured silently.
        resolved = wf.resolve("generate", "texture_base")
        joined = " ".join(resolved["explanation"])
        for name in resolved["overrides"]:
            self.assertIn(name, joined, f"{name} was set without saying so")

    def test_the_explanation_always_states_the_atlas_decision(self):
        for purpose in wf.PURPOSE_INDEX:
            joined = " ".join(wf.resolve("generate", purpose)["explanation"])
            self.assertIn("atlas", joined.lower(), purpose)

    def test_non_atlas_explanation_promises_a_later_saved_world_render(self):
        joined = " ".join(wf.resolve("generate", "writing")["explanation"])
        self.assertIn("Quick", joined)
        self.assertIn("later without re-simulating", joined)

    def test_each_path_contributes_its_own_first_step(self):
        for path_id in wf.PATH_INDEX:
            steps = wf.resolve(path_id, "campaign")["steps"]
            self.assertEqual(steps[0]["label"],
                             wf.PATH_INDEX[path_id]["first_action"]["label"])

    def test_generated_world_flow_ends_search_then_commit(self):
        """Describe, preview candidates, build: the road Create's step line
        draws. One known seed is the shortcut beside the search, so it is not
        a step of this road, and the route starts on the brief, not on a
        search that would score seeds against nothing."""
        resolved = wf.resolve("generate", "writing")
        self.assertEqual(
            [step.get("element") for step in resolved["steps"][-2:]],
            ["btn-roll-batch", "btn-generate-full"])
        self.assertNotIn("btn-quick-preview",
                         [step.get("element") for step in resolved["steps"]])
        self.assertEqual(resolved["next_action"]["element"], "create-describe-title")
        self.assertEqual(resolved["steps"][-1]["label"], "Create Quick world")

    def test_post_world_tools_are_not_presented_as_creation_steps(self):
        resolved = wf.resolve("generate", "writing")
        self.assertNotIn("Open the Compendium",
                         [step["label"] for step in resolved["steps"]])
        self.assertIn("Open the Compendium",
                      [step["label"] for step in resolved["after_create"]])

    def test_non_generate_paths_hide_the_seed_foundry(self):
        imported = wf.resolve("import", "writing")["create_surface"]
        deep_time = wf.resolve("deep_time", "writing")["create_surface"]
        self.assertTrue(imported["show_generation_toolbar"])
        self.assertFalse(imported["show_candidate_search"])
        self.assertFalse(imported["show_checklist"])
        self.assertFalse(deep_time["show_generation_toolbar"])
        # A region has its own sheet: neither the seed search nor the toolbar.
        region = wf.resolve("region", "writing")["create_surface"]
        self.assertFalse(region["show_generation_toolbar"])
        self.assertFalse(region["show_candidate_search"])
        # A disc world is the region's sheet in its disc mode.
        disc = wf.resolve("disc", "writing")["create_surface"]
        self.assertFalse(disc["show_generation_toolbar"])
        self.assertFalse(disc["show_candidate_search"])

    def test_import_and_deep_time_add_a_review_step_before_the_purpose(self):
        for path_id, expected in (("import", "coastline"),
                                  ("deep_time", "era")):
            labels = " ".join(step["label"].lower()
                              for step in wf.resolve(path_id, "campaign")["steps"])
            self.assertIn(expected, labels, path_id)

    def test_unknown_answers_fall_back_rather_than_raising(self):
        # A stale bookmark or an older client should still open Create.
        for bad in ("", "nonsense", None):
            resolved = wf.resolve(bad, bad)
            self.assertEqual(resolved["path"]["id"], wf.DEFAULT_PATH)
            self.assertEqual(resolved["purpose"]["id"], wf.DEFAULT_PURPOSE)

    def test_the_catalogue_is_json_safe(self):
        import json
        json.dumps(wf.catalog())
        json.dumps(wf.resolve("import", "atlas"))


    def test_the_task_tour_covers_hidden_and_late_capabilities(self):
        self.assertEqual(
            [row["id"] for row in wf.CAPABILITY_TOUR],
            ["tools_overview", "import_map", "saved_recipes",
             "scientific_maps",
             "decision_maps", "lands_gazetteer", "explain_climate",
             "regional_lens",
             "regional_project", "vector_export", "render_studio"],
        )
        self.assertEqual(wf.catalog()["capability_tour"],
                         [dict(row) for row in wf.CAPABILITY_TOUR])


class ClientTests(unittest.TestCase):
    """Client behaviour the Python side cannot exercise directly."""

    def setUp(self):
        # The actual owners retain these contracts after D-06's extraction.
        self.source = '\n'.join((WEB / name).read_text(encoding="utf-8") for name in (
            'app-help.js', 'app-create-settings.js', 'app-world-exploration.js'))
        self.route_source = (WEB / "create-routing.js").read_text(
            encoding="utf-8")
        self.brief_source = (WEB / "world-brief.js").read_text(
            encoding="utf-8")

    def _code_of(self, name):
        """One function's body with its comments stripped.

        Asserting on the raw text matched the word `requestAnimationFrame`
        inside the comment explaining why it is *not* used.
        """
        source = (self.route_source if f"function {name}" in self.route_source
                  else self.source)
        body = source[source.index(f"function {name}"):]
        following = re.search(r"\n\s*(?:async\s+)?function\s+\w+\(",
                              body[1:])
        if following:
            body = body[:following.start() + 1]
        return "\n".join(line for line in body.splitlines()
                          if not line.strip().startswith("//"))


if __name__ == "__main__":
    unittest.main()



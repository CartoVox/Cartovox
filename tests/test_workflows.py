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

    def test_the_strip_and_the_start_cards_share_one_list_of_ways_in(self):
        """Create's strip had no Flat world while its start cards did (UI
        follow-up 3.4). Both are drawn from create-workspace.js START_DOORS,
        whose rows are the server's paths in order, with the flat world's
        door before Deep Time."""
        shell = (WEB / "create-workspace.js").read_text(encoding="utf-8")
        block = shell[shell.index("const START_DOORS"):shell.index("]);", shell.index("const START_DOORS"))]
        doors = re.findall(r"\bid: '(\w+)'", block)
        paths = [row["id"] for row in wf.PATHS]
        expected = paths[:paths.index("deep_time")] + ["ringworld", "torus", "flat"] + paths[paths.index("deep_time"):]
        self.assertEqual(doors, expected)
        routing = (WEB / "create-routing.js").read_text(encoding="utf-8")
        self.assertIn("AtlasCreateWorkspace?.START_DOORS", routing)
        self.assertIn("startCards(question.rows)", routing)

    def test_every_purpose_the_feedback_named_is_present(self):
        self.assertEqual({row["id"] for row in wf.PURPOSES},
                         {"campaign", "climate", "atlas", "texture_base",
                          "writing"})

    def test_every_path_and_purpose_reads_as_prose(self):
        for row in list(wf.PATHS) + list(wf.PURPOSES):
            self.assertTrue(row["name"], row["id"])
            self.assertGreater(len(row["summary"]), 20, row["id"])
            self.assertGreater(len(row["detail"]), 40, row["id"])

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
        self.assertEqual(resolved["next_action"]["element"], "brief-thesis")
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

    def test_it_says_it_is_not_a_replacement_for_advanced_settings(self):
        self.assertIn("advanced settings", wf.catalog()["note"].lower())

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

    def test_tour_steps_are_tasks_not_feature_names(self):
        for task in wf.CAPABILITY_TOUR:
            self.assertGreater(len(task["summary"]), 40, task["id"])
            self.assertRegex(task["label"],
                             r"^(See|Bring|Save|Explore|Explain|Study|Author|Take|Compose)\b")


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

    def test_declining_the_questions_configures_nothing(self):
        # Resolving a skip fell back to the default purpose, so an author who
        # declined came back to a bar telling them they had chosen "Running a
        # game" — and to an atlas toggle flipped without them.
        self.assertIn("renderSkippedRoute", self.route_source)
        self.assertIn("workflow.SKIPPED", self.route_source)
        self.assertIn("Nothing has been set for you", self.route_source)

    def test_a_route_step_waits_for_layout_without_needing_a_visible_window(self):
        # requestAnimationFrame does not run while the window is hidden, so a
        # step in a minimised shell would have done nothing until the author
        # came back.
        code = self._code_of("revealControl")
        self.assertIn("setTimeout(", code)
        self.assertNotIn("requestAnimationFrame(", code)

    def test_a_route_step_reveals_the_control_not_just_the_tab(self):
        code = self._code_of("revealControl")
        # Opens collapsed disclosures and walks out to something with a box.
        self.assertIn("DETAILS", code)
        self.assertIn("getBoundingClientRect", code)

    def test_create_can_never_be_left_blank_by_an_unanswered_catalogue(self):
        # `loading` hides the whole workspace and shows no wizard yet, so any
        # path that leaves Create in that state strands the author on an empty
        # tab. Both the hung request and the failed saved-route restore have to
        # land on the full manual surface instead.
        loading = self.route_source[self.route_source.index(
            "async function loadCreateRoute"):]
        loading = loading[:loading.index("function renderCreateRoute")]
        self.assertIn("ROUTE_TIMEOUT_MS", loading)
        self.assertIn("abandoned = true", loading)
        self.assertIn("setCreateRouteSurface('manual')", loading)

        applying = self._code_of("applyCreateRoute")
        self.assertIn("if (options.silent)", applying)
        self.assertIn("setCreateRouteSurface('manual')", applying)

    def test_an_unresolved_answer_says_so_instead_of_absorbing_the_click(self):
        applying = self._code_of("applyCreateRoute")
        self.assertIn("could not be applied", applying)
        self.assertNotIn("catch (error) { return; }", applying)

    def test_the_purpose_pre_fills_advanced_settings_rather_than_bypassing_it(self):
        self.assertIn("loadSettingsSchema?.({ values: resolved.overrides })",
                      self.route_source)

    def test_the_first_screen_hides_and_inerts_every_dense_surface(self):
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        css = (WEB / "dashboard-shell.css").read_text(encoding="utf-8")
        self.assertIn('data-create-route-state="loading"', markup)
        self.assertIn('data-create-route-state="asking"', css)
        self.assertIn('> #creation-checklist', css)
        self.assertIn('> .create-workspace', css)
        self.assertIn("element.inert = !!unavailable", self.route_source)

    def test_the_wizard_finishes_on_the_resolved_live_control(self):
        code = self._code_of("applyCreateRoute")
        self.assertIn("resolved.next_action", code)
        self.assertIn("switchTab?.(next.tab)", code)
        self.assertIn("revealControl?.(next.element)", code)

    def test_the_route_bar_and_setup_guide_share_one_change_transition(self):
        changer = self._code_of("openCreateRouteChooser")
        self.assertIn("workflow.changeRoute", changer)
        self.assertIn("renderCreateRoute()", changer)
        setup = self._code_of("setupCreateRoute")
        self.assertIn(
            "listen(elements.change, 'click', openCreateRouteChooser)",
            setup)

    def test_writing_and_game_surface_nation_brief_near_the_top(self):
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        # The brief is sections since 2026-10-02: the realms lead Peoples.
        peoples = markup.index('id="brief-section-peoples"')
        self.assertLess(markup.index('id="nation-brief-panel"', peoples),
                        markup.index('class="brief-grid"', peoples))
        self.assertIn(
            "elements.nationBrief.open = surface.nationBrief.surfaced",
            self.route_source)

    def test_writing_and_game_offer_the_causal_domestication_choice(self):
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        workflow = (WEB / "create-workflow.js").read_text(encoding="utf-8")
        self.assertIn('id="domestication-intent"', markup)
        self.assertIn("Let crops shape the first civilizations", markup)
        for consequence in ("hearths", "realms", "roads", "names"):
            self.assertIn(consequence, markup)
        self.assertIn("show_domestication_intent", workflow)
        self.assertIn("surface.domestication.visible", self.route_source)

    def test_domestication_choice_is_explicit_persistent_and_clearable(self):
        collect = self.source[self.source.index(
            "function collectSettingsOverrides"):]
        collect = collect[:collect.index("async function loadSettingsSchema")]
        self.assertIn("?.checked", collect)
        self.assertIn("out.use_domestication_hearths = true", collect)
        self.assertIn(
            "brief.civilisation?.use_domestication_hearths === true",
            self.brief_source)
        self.assertIn("reconcileDomestication();", self.brief_source)
        clear = self.route_source[self.route_source.index(
            "function clearDomesticationIntent"):]
        clear = clear[:clear.index("function setCreateRouteSurface")]
        self.assertIn("control.checked = false", clear)

    def test_capability_tour_routes_then_reveals_the_live_control(self):
        code = self.source[self.source.index("function goToCapabilityTask"):]
        code = code[:code.index("function setupCapabilityTour")]
        self.assertIn("switchTab(task.tab)", code)
        self.assertIn("prepareCapabilityTask(task)", code)
        self.assertIn("revealControl(task.element)", code)

    def test_world_tasks_land_on_a_live_prerequisite_when_no_world_is_open(self):
        code = self.source[self.source.index("function goToCapabilityPrerequisite"):]
        code = code[:code.index("function setupCapabilityTour")]
        self.assertIn("task.requires_world && !state.activeWorldId", code)
        self.assertIn("#archive-grid [data-ui-action=\"open-world\"]", code)
        self.assertIn("target.focus", code)

    def test_capability_tour_is_dismissible_and_restartable_from_help(self):
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="capability-tour-dismiss"', markup)
        self.assertIn("CAPABILITY_TOUR_KEY", self.source)
        self.assertIn("localStorage.setItem(CAPABILITY_TOUR_KEY, 'true')",
                      self.source)
        self.assertIn("data-start-capability-tour", markup)

    def test_crosslinks_point_only_at_capability_that_is_not_already_on_screen(self):
        """Export alone, now that Create's door came to the author.

        A crosslink is a short route to something an author cannot see from
        where they are standing. Reminding someone about a control they are
        looking at is not routing; it is a line of text between them and the
        work.

        World's pointed at Explain climate and the Regional Lens, both of
        them buttons in `.map-hud-tools`, on the map, in view.

        Create's pointed at map import. The sheet-first Create workspace put
        that door on the Create stage itself, one Import/Draw segment away,
        so the sentence describing how to reach it became a sentence about
        something already on screen and was removed with it. Two other tests
        hold the same line from the other side -- the stage carries no
        crosslink, and the route bar carries no import task -- and this one
        went on demanding the deleted markup for a release.

        Export's survives because Render Studio genuinely is elsewhere. Its
        sentence is markup the World shell consumes rather than renders:
        world-workspace.js promotes the button into the View panel's map aids
        and removes the sentence around it. So this counts the source, and
        `test_world_workspace_layout` counts the screen.
        """
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertEqual(
            markup.count('data-capability-crosslink="export"'), 1)
        for surface in ("create", "world"):
            self.assertEqual(
                markup.count(f'data-capability-crosslink="{surface}"'), 0,
                f"{surface} can reach that capability without being told")
        self.assertNotIn("capability-crosslink-world", markup)
        # Everything the retired crosslinks advertised stays reachable where
        # it now lives, or removing the sentence would have removed the route.
        hud = markup[markup.index('class="map-hud-tools"'):]
        hud = hud[:hud.index("</div>")]
        self.assertIn('id="btn-climate-explain"', hud)
        self.assertIn('id="btn-region-lens"', hud)
        self.assertIn('id="heightfield-drop"', markup)
        self.assertIn('id="terrain-heightfield-file"', markup)
        self.assertNotIn('class="modal capability-tour', markup)

    def test_a_tour_task_lands_on_the_sheet_that_now_holds_its_control(self):
        """The catalogue names the sheet a control sits on in the markup, and
        the Create shell moves two of them onto its own stage.

        "Bring in an existing map" therefore switched to Advanced settings and
        revealed a control that had left it: 329 controls, none of them the
        door, nothing focused. The client offers each task to that shell
        first; the catalogue stays as it is, because it is still right when
        the shell has not built the doors.
        """
        shell = (WEB / "create-workspace.js").read_text(encoding="utf-8")
        self.assertIn("function claimCapabilityTask", shell)
        # Every door the shell adopts must be a control a task can name.
        for element in ("heightfield-drop", "terrain-heightfield-file",
                        "btn-draw-world"):
            self.assertIn(f"'{element}':", shell)
        self.assertIn("claimCapabilityTask?.(task)", self.source)
        moved = {"heightfield-drop", "btn-draw-world"}
        claimed = {task["element"] for task in wf.CAPABILITY_TOUR
                   if task["element"] in moved}
        self.assertEqual(claimed, {"heightfield-drop"},
                         "a task naming a door the shell moves must be "
                         "claimed by it, or the tour lands on an empty sheet")

    def test_the_tour_opens_by_saying_what_the_tools_are(self):
        """A reader who does not know what the instruments are cannot be
        helped by being shown a ninth one. The tester who met this tour said
        so: "There should be a basic tools overview ... I am VERY overwhelmed
        and don't know how to use most stuff."
        """
        first = wf.CAPABILITY_TOUR[0]
        self.assertEqual(first["id"], "tools_overview")
        self.assertEqual(first["element"], "map-hud-tools")
        # The list has to be opened, not merely scrolled to: it is a
        # <details>, and a closed one shows nothing at all.
        self.assertEqual(first["prepare"], "tools_menu")
        self.assertIn("task.prepare === 'tools_menu'", self.source)
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        dock = (WEB / "map-dock.js").read_text(encoding="utf-8")
        self.assertIn("'map-tools-menu'", dock)
        self.assertIn("map-hud-tools", markup)

    def test_the_map_steps_land_in_the_library_that_lists_them(self):
        """Both steps name a set of maps. A tester followed them and could
        not find what they named: "It should open the Map Library window
        where those things are actually selected, took me a while to realize
        that's where those were."
        """
        named = [task for task in wf.CAPABILITY_TOUR
                 if task.get("prepare") == "map_views"]
        self.assertEqual({task["id"] for task in named},
                         {"scientific_maps", "decision_maps"})
        for task in named:
            self.assertEqual(task["element"], "generated-map-library",
                             "a step that names sixteen maps has to land on "
                             "the library listing them, not on the layer bar")
            self.assertTrue(task["map_views"])
        # Selecting a view is not the same as opening the panel it lives in.
        self.assertIn("setMapLibraryOpen(true", self.source)
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="generated-map-library"', markup)

    def test_a_hidden_instrument_is_not_offered_as_a_guided_step(self):
        """At Essentials the tour is a tour of what is actually there; a step
        landing on a control the author has chosen not to see is a dead end
        with a "Show me" button on it."""
        self.assertIn("surfaceDepthDomain?.hidesTool?.(task.element)",
                      self.source)
        depth = (WEB / "surface-depth.js").read_text(encoding="utf-8")
        # Every tool the depth can hide must be a real control, or the filter
        # silently stops matching and the dead ends come back.
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        block = depth[depth.index("ADVANCED_TOOLS = Object.freeze(["):]
        for element in block[:block.index("]")].split("'")[1::2]:
            self.assertIn(f'id="{element}"', markup)

    def test_climate_explanation_has_a_real_armed_map_action(self):
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        interactions = (WEB / "map-interactions.js").read_text(encoding="utf-8")
        inspector = (WEB / "cell-inspector.js").read_text(encoding="utf-8")
        self.assertIn('id="btn-climate-explain"', markup)
        self.assertIn("setClimateExplainArmed", self.source)
        self.assertIn("{ explainClimate: true }", interactions)
        # Since the World panel's findings ask for the explanation and a
        # section to land on, the inspector lands again once it has arrived.
        self.assertIn("if (options.explainClimate) {\n"
                      "            await explainClimate(lat, lon);",
                      inspector)


if __name__ == "__main__":
    unittest.main()


class DockToolTests(unittest.TestCase):
    """The World shell moved the map instruments behind the dock's Tools
    menu. The browser suite has to know which ones, or a test clicks a hidden
    button and reports a timeout instead of a moved control -- which is how a
    fifth of that suite came to be red."""

    def test_the_browser_suite_knows_which_tools_the_dock_owns(self):
        import re

        shell = (WEB / "world-workspace.js").read_text(encoding="utf-8")
        # The tools are declared by group (Inspect, Geography, ...); the
        # flat list the dock adopts is TOOL_GROUPS' ids in order.
        block = shell[shell.index("const TOOL_GROUPS = Object.freeze(["):]
        block = block[:block.index("].map(")]
        groups = re.findall(r"ids:\s*\[([^]]*)]", block)
        # Report stands in the menu's foot, outside the groups.
        foot = shell[shell.index("const TOOL_FOOTER = Object.freeze(["):]
        groups.append(foot[:foot.index("]")])
        owned = tuple(control for group in groups
                      for control in re.findall(r"'([a-z0-9-]+)'", group))
        self.assertTrue(owned, "the shell no longer declares its tools")

        conftest = (Path(__file__).resolve().parent / "e2e" / "conftest.py"
                    ).read_text(encoding="utf-8")
        listed = conftest[conftest.index("DOCK_TOOLS = ("):]
        listed = tuple(re.findall(r'"([a-z0-9-]+)"', listed[:listed.index(")")]))
        self.assertEqual(set(owned), set(listed),
                         "the dock adopted a control the browser suite still "
                         "expects to find where it used to be")
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        # Child maps is constructed by the shell itself. Existing instruments
        # are adopted from index.html; both kinds are exercised by the live
        # dock layout journeys in test_world_workspace_layout.py.
        constructed = set(re.findall(r"\w+\.id = '([a-z0-9-]+)'", shell))
        for control in owned:
            self.assertTrue(f'id="{control}"' in markup or control in constructed,
                            f"the dock adopts #{control}, which does not exist")

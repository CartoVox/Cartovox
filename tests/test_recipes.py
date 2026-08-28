"""Saving a tuned configuration, and not losing one by accident.

Advanced Settings has 288 inputs. Until now the only way to keep a combination
was to generate a world with it: half an hour of tuning preserved by a
one-minute simulation, or not at all. A tester found the gap by looking for
Save beside Load and not finding it.

What they *would* have found is the sharper half of this. "Load from preset"
loaded nothing — it discarded every override and re-read the selected preset,
which is exactly what "Clear overrides" beside it already did. Two identical
buttons, one named as though it restored something, sitting where an author
goes looking for Save. It is gone, and the surviving destructive action asks
first and says how much there is to lose.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")


def _fn(name, end="\n}"):
    """One function's body, comments stripped.

    Assertions about what code must *not* contain kept matching the comment
    explaining the very rule being asserted.
    """
    start = APP.index(f"function {name}")
    body = APP[start:APP.index(end, start)]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    return re.sub(r"//[^\n]*", "", body)


def _markup():
    """index.html without HTML comments.

    Prose explaining a removed control is not the control. Asserting on the
    raw file kept matching the comment that records why it went.
    """
    return re.sub(r"<!--.*?-->", "", INDEX, flags=re.S)


class DestructiveSettingsActionTests(unittest.TestCase):
    def test_the_misleading_duplicate_is_gone(self):
        markup = _markup()
        self.assertNotIn('id="btn-settings-preset"', markup)
        self.assertNotIn("Load from preset", markup)
        self.assertNotIn("btn-settings-preset", APP)
        # The comment recording why it went is expected to survive.
        self.assertIn("Load from preset", INDEX)

    def test_clearing_overrides_asks_first_and_names_the_cost(self):
        # "Are you sure" without a number is a dialog people learn to dismiss.
        block = APP[APP.index("if (btnReset) {"):]
        block = block[:block.index("if (btnSaveRecipe)")]
        self.assertIn("requestConfirmation", block)
        self.assertIn("collectSettingsOverrides()", block)
        self.assertIn("Discard ${count} changed setting", block)
        self.assertIn("Save these as a recipe first", block)
        # Nothing to discard means nothing to ask about.
        self.assertIn("if (count && !await requestConfirmation", block)

    def test_the_side_actions_offer_save_where_load_used_to_be(self):
        markup = _markup()
        actions = markup[markup.index('<div class="side-actions">'):]
        actions = actions[:actions.index("</div>")]
        self.assertIn('id="btn-settings-save-recipe"', actions)
        self.assertIn("Save as recipe", actions)
        self.assertIn('id="btn-settings-reset"', actions)


class RecipeStoreTests(unittest.TestCase):
    def test_a_recipe_stores_the_overrides_not_the_whole_configuration(self):
        # 336 fields of which almost none were chosen would be a snapshot, not
        # a recipe, and it would stop matching the moment a preset moved.
        block = _fn("saveCurrentRecipe", "\n}")
        self.assertIn("collectSettingsOverrides()", block)
        self.assertIn("preset,", block)
        self.assertIn("overrides,", block)
        self.assertNotIn("settingsValues", block)

    def test_a_corrupt_or_hostile_store_costs_recipes_not_the_session(self):
        block = _fn("readRecipes", "\n}")
        self.assertIn("Array.isArray(saved)", block)
        self.assertIn("catch (_error)", block)
        self.assertIn("return []", block)
        # Every field is re-derived rather than trusted as-is.
        self.assertIn("cleanRecipeName(entry.name)", block)
        # Capping lives in orderRecipes now, which both readers and writers use.
        self.assertIn("orderRecipes(clean)", block)

    def test_names_are_bounded_plain_text(self):
        block = _fn("cleanRecipeName", "\n}")
        self.assertIn("MAX_RECIPE_NAME", block)
        self.assertIn(".trim()", block)
        self.assertIn(".slice(0, MAX_RECIPE_NAME)", block)

    def test_a_recipe_name_never_becomes_markup(self):
        # The name came from a person, and it is rendered into a <select>.
        block = _fn("renderPresetOptions", "\n}")
        self.assertIn("option.textContent = recipe.name", block)
        self.assertNotIn("innerHTML", block)

    def test_saving_the_same_name_twice_replaces_rather_than_duplicates(self):
        block = _fn("saveCurrentRecipe", "\n}")
        self.assertIn("recipe.name === name", block)
        self.assertIn("recipes[existing] = record", block)


class RecipeApplicationTests(unittest.TestCase):
    def test_the_schema_loads_under_the_real_preset_not_the_recipe_id(self):
        # `loadSettingsSchema` reads the preset back off the picker, and an
        # unknown id silently resolves to Balanced on the server. The select
        # must still name the preset while the schema loads.
        block = _fn("applyRecipe", "\n}")
        load = block.index("await loadSettingsSchema")
        point = block.index("headerPresetSelect.value = recipe.id")
        self.assertLess(load, point,
                        "the picker was pointed at the recipe id before the "
                        "schema loaded, so the wrong preset would be fetched")
        self.assertLess(block.index("syncPresetUI(recipe.preset)"), load)

    def test_a_partly_applied_recipe_says_so(self):
        # A field can be retired between Atlas versions; `loadSettingsSchema`
        # drops unknown keys. Reporting "loaded" regardless would be a lie.
        block = _fn("applyRecipe", "\n}")
        self.assertIn("applied === asked", block)
        self.assertIn("no longer part of Atlas", block)

    def test_choosing_a_recipe_does_not_go_down_the_preset_path(self):
        handler = APP[APP.index(
            "elements.headerPresetSelect.addEventListener('change'"):]
        handler = handler[:handler.index("});")]
        self.assertIn("if (await applyRecipe(e.target.value)) return;", handler)

    def test_deleting_a_recipe_keeps_the_settings_on_the_sheet(self):
        block = APP[APP.index("if (btnDeleteRecipe) {"):]
        block = block[:block.index("\n  }")]
        self.assertIn("requestConfirmation", block)
        self.assertIn("The settings stay on the sheet", block)
        self.assertIn("writeRecipes(readRecipes().filter", block)
        # Deleting a recipe must not touch settingsValues.
        self.assertNotIn("settingsValues", block)


class RecipeTransferTests(unittest.TestCase):
    """Import follows the custom-theme discipline: data in, confirmed, then applied."""

    def test_an_import_is_bounded_and_parsed_as_data(self):
        block = _fn("validateRecipe", "\n}")
        self.assertIn("MAX_RECIPE_BYTES", block)
        self.assertIn("JSON.parse(raw)", block)
        self.assertIn("catch (_error)", block)
        self.assertIn("not valid JSON", block)
        # A hostile file is an input, not an exception.
        self.assertNotIn("throw ", block)

    def test_only_real_setting_names_survive_an_import(self):
        # `__proto__`, `constructor.prototype`, `../../etc/passwd` and
        # `n_cratons; DROP` are all rejected by one shape rule rather than by
        # a blocklist that has to anticipate them.
        block = _fn("validateRecipe", "\n}")
        self.assertIn("/^[a-z][a-z0-9_]*$/.test(field)", block)
        self.assertIn("is not a setting name", block)
        # And a value has to be something a form control could hold.
        self.assertIn("typeof value === 'object'", block)

    def test_an_unknown_preset_falls_back_and_says_so(self):
        block = _fn("validateRecipe", "\n}")
        self.assertIn("presets.has(preset)", block)
        self.assertIn("is not one this Atlas has", block)

    def test_choosing_a_file_never_changes_the_sheet_on_its_own(self):
        block = APP[APP.index("if (recipeFile) {"):]
        block = block[:block.index("const btnDeleteRecipe")]
        self.assertIn("requestConfirmation", block)
        # The confirmation happens before anything is written or applied.
        confirm = block.index("requestConfirmation")
        self.assertLess(confirm, block.index("writeRecipes"))
        self.assertLess(confirm, block.index("applyRecipe"))

    def test_an_export_carries_the_recipe_and_nothing_else(self):
        # Assert on the serialised object, not the whole function: the status
        # message says "no worlds, no paths", which is prose about the absence
        # rather than the presence of either.
        block = _fn("exportCurrentRecipe", "\n}")
        payload = block[block.index("JSON.stringify({"):block.index("}, null, 2)")]
        self.assertEqual(
            sorted(re.findall(r"^\s*(\w+):", payload, re.M)),
            ["name", "overrides", "preset", "schemaVersion"])

    def test_transfer_out_is_offered_only_for_the_authors_own_recipes(self):
        block = _fn("syncRecipeControls", "\n}")
        self.assertIn("btn-settings-export-recipe", block)
        self.assertIn("btn-settings-delete-recipe", block)
        self.assertIn("currentRecipe()", block)


class ReuseWorldRecipeTests(unittest.TestCase):
    def test_the_world_panel_offers_it(self):
        self.assertIn('data-ui-action="reuse-world-recipe"', APP)
        self.assertIn("case 'reuse-world-recipe':", APP)

    def test_the_seed_is_not_carried_over(self):
        # "Another world like this one" means the same recipe, not the same
        # world. Copying the seed would rebuild the one they already have.
        block = _fn("reuseWorldRecipe", "\n}")
        self.assertIn("row.field !== 'seed'", block)
        self.assertIn("seed is not copied", block)

    def test_it_goes_through_the_same_path_as_a_saved_recipe(self):
        block = _fn("reuseWorldRecipe", "\n}")
        self.assertIn("applyRecipe(record.id)", block)
        self.assertIn("switchTab('explorer')", block)
        self.assertIn("requestConfirmation", block)

    def test_a_full_recipe_list_still_loads_the_settings(self):
        # Running out of saved slots must not mean the action does nothing.
        block = _fn("reuseWorldRecipe", "\n}")
        self.assertIn("authoredRecipes().length < MAX_RECIPES", block)
        self.assertIn("loadSettingsSchema({ reset: true, values: overrides })",
                      block)
        # The message is split across a template/string concatenation.
        joined = re.sub(r"[`']\s*\n\s*\+\s*[`']", "", block)
        self.assertIn("were not saved as a recipe", joined)


class GenerationMemoryTests(unittest.TestCase):
    """The settings behind a run, kept without the author predicting it.

    A tester generated from the Advanced Settings page, did not like the
    result, and went back to change one thing — and found the sheet at
    defaults. That was not user error: generating opens the new world, and
    opening a world resets the sheet to that world's own configuration. The
    tuning was discarded as a side effect of using it.
    """

    def test_every_run_keeps_its_settings(self):
        block = _fn("triggerFullGeneration", "\n}")
        self.assertIn("rememberGenerationRecipe(preset)", block)

    def test_it_is_kept_before_the_request_not_after_it(self):
        # A cancelled or failed run cost exactly the same tuning as one that
        # finished, so waiting for success would miss the worst cases.
        block = _fn("triggerFullGeneration", "\n}")
        self.assertLess(block.index("rememberGenerationRecipe(preset)"),
                        block.index("fetch('/api/generate'"))

    def test_a_run_on_preset_defaults_is_not_remembered(self):
        # There is nothing to recover: the sheet already comes back as it was.
        block = _fn("rememberGenerationRecipe", "\n}")
        self.assertIn("if (!Object.keys(overrides).length) return;", block)

    def test_the_reserved_slot_does_not_cost_the_author_a_recipe(self):
        store = _fn("orderRecipes", "\n}")
        self.assertIn("entry.id === AUTO_RECIPE_ID", store)
        self.assertIn("slice(0, 1)", store)
        self.assertIn("entry.id !== AUTO_RECIPE_ID", store)
        # Every cap the author can hit counts only their own recipes.
        self.assertIn("authoredRecipes().length >= MAX_RECIPES",
                      _fn("saveCurrentRecipe", "\n}"))

    def test_the_reserved_slot_cannot_capture_an_authored_recipe(self):
        # Saving under the same name replaces by name. If that could match the
        # auto record, the next run would overwrite work the author named.
        block = _fn("saveCurrentRecipe", "\n}")
        self.assertIn("recipe.id !== AUTO_RECIPE_ID", block)

    def test_the_planet_row_stays_out_of_the_remembered_recipe(self):
        # Planet overrides ride on top of a recipe; freezing them into one
        # would turn a planet choice into settings that then outrank it.
        block = _fn("rememberGenerationRecipe", "\n}")
        self.assertIn("collectSettingsOverrides()", block)
        self.assertNotIn("planetOverrides", block)


class PresetChangeGuardTests(unittest.TestCase):
    def test_changing_shape_asks_before_discarding(self):
        block = _fn("confirmPresetChange", "\n}")
        self.assertIn("requestConfirmation", block)
        self.assertIn("Discard ${count} changed setting", block)
        self.assertIn("Save as recipe", block)

    def test_it_stays_quiet_when_there_is_nothing_to_lose(self):
        block = _fn("confirmPresetChange", "\n}")
        self.assertIn("if (!count) return true;", block)
        # And when the sheet is already saved: warning about safe work is how
        # a dialog becomes one people dismiss unread.
        self.assertIn("overridesAreSaved(", block)

    def test_saved_means_this_exact_sheet_not_merely_some_recipe(self):
        block = _fn("overridesAreSaved", "\n}")
        self.assertIn("recipe.preset === preset", block)
        self.assertIn("Object.keys(recipe.overrides).length === keys.length",
                      block)
        self.assertIn("keys.every(", block)

    def test_both_ways_of_changing_shape_are_guarded(self):
        pills = APP[APP.index("elements.presetPills.querySelectorAll"):]
        pills = pills[:pills.index("resolvePlanetComposition();")]
        self.assertIn("await confirmPresetChange(", pills)
        handler = APP[APP.index(
            "elements.headerPresetSelect.addEventListener(\'change\'"):]
        handler = handler[:handler.index("syncRecipeControls();")]
        self.assertIn("await confirmPresetChange(", handler)
        # The guard runs before the recipe path, which replaces the sheet too.
        self.assertLess(handler.index("confirmPresetChange"),
                        handler.index("applyRecipe"))

    def test_cancelling_puts_the_picker_back(self):
        # Without this the sheet keeps the old preset while the picker shows
        # the new one, which is a lie the next generation would act on.
        handler = APP[APP.index(
            "elements.headerPresetSelect.addEventListener(\'change\'"):]
        handler = handler[:handler.index("syncRecipeControls();")]
        self.assertIn("e.target.value = presetSelectionBeforeChange", handler)
        self.assertIn("addEventListener('focus'", APP)

    def test_rebuilding_the_list_does_not_move_the_selection(self):
        block = _fn("renderPresetOptions", "\n}")
        self.assertIn("const selected = select.value", block)
        self.assertIn("restorePresetSelection(select, selected)", block)
        # Including the early return for an author with no recipes yet.
        self.assertEqual(block.count("restorePresetSelection(select, selected)"), 2)


if __name__ == "__main__":
    unittest.main()

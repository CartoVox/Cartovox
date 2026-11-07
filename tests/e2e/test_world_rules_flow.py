"""The rules of the world: one Advanced group, kept as named sets and files."""
import json

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan
from e2e.test_create_flow import _open_advanced

pytestmark = pytest.mark.e2e

GROUP = "RULES OF THE WORLD"


def _set(page, name, value):
    control = page.locator(f'#settings-body [data-setting="{name}"][type="number"]')
    control.fill(str(value))
    control.dispatch_event("change")
    page.wait_for_function(f"state.settingsValues.{name} === {value}")


def test_rules_are_one_group_saved_used_exported_and_imported(atlas_page, tmp_path):
    page = _open_advanced(atlas_page)
    page.evaluate(f"openAdvancedSettings({{group: {json.dumps(GROUP)}}})")
    extra = page.locator(f'[data-settings-extra="{GROUP}"]')
    expect(extra).to_be_visible()
    rows = page.locator(f'[data-settings-group="{GROUP}"] [data-setting-row]')
    names = rows.evaluate_all("rows => rows.map(row => row.dataset.settingRow)")
    assert names[:3] == ["wind_strength", "wind_belt_strength", "erosion_strength"]
    assert {"stream_power_area_exponent", "dry_line_scale", "treeline_base_m"} <= set(names)
    expect(page.locator("#btn-rules-load")).to_be_disabled()

    _set(page, "wind_strength", 2)
    page.locator("#rules-preset-name").fill("Windswept")
    page.locator("#btn-rules-save").click()
    expect(page.locator("#rules-preset-status")).to_contain_text("Windswept")
    expect(page.locator("#rules-preset-select")).to_have_value("Windswept")
    clipped = scan(page)
    assert not clipped, format_rows(clipped)

    _set(page, "wind_strength", 1)
    page.locator("#btn-rules-load").click()
    page.wait_for_function("state.settingsValues.wind_strength === 2")
    # Using a set is one step of Undo.
    page.locator("#btn-settings-undo").click()
    page.wait_for_function("state.settingsValues.wind_strength === 1")

    with page.expect_download() as download:
        page.locator("#btn-rules-export").click()
    shared = json.loads(open(download.value.path(), encoding="utf-8").read())
    assert shared["kind"] == "cartovox-world-rules"
    assert shared["name"] == "Windswept" and shared["rules"]["wind_strength"] == 1

    shared["name"] = "Parched"
    shared["rules"]["dry_line_scale"] = 1.6
    path = tmp_path / "parched.cartovox-rules.json"
    path.write_text(json.dumps(shared), encoding="utf-8")
    page.locator("#rules-preset-file").set_input_files(str(path))
    page.wait_for_function("state.settingsValues.dry_line_scale === 1.6")
    expect(page.locator("#rules-preset-select")).to_have_value("Parched")
    expect(page.locator("#rules-preset-status")).to_contain_text("Parched")

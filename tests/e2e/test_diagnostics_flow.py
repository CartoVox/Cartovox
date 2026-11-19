"""Real-browser privacy and lifecycle checks for opt-in local diagnostics."""

from __future__ import annotations

import json

import pytest


pytestmark = pytest.mark.e2e

ENABLED_KEY = "cartovox.localDiagnosticsEnabled.v1"
JOURNAL_KEY = "cartovox.localDiagnostics.v1"


def test_local_diagnostics_opt_in_export_delete_and_persist(atlas_page):
    page = atlas_page.page
    page.locator("[data-app-settings-launcher]:visible").click()
    dialog = page.locator("#app-settings")
    dialog.wait_for(state="visible")
    dialog.locator('[data-settings-section="data"]').click()

    off = dialog.get_by_role("radio", name="Off", exact=True)
    on = dialog.get_by_role("radio", name="On", exact=True)
    export = dialog.get_by_role(
        "button", name="Export local support bundle", exact=True)
    delete = dialog.get_by_role(
        "button", name="Delete recorded diagnostics", exact=True)
    assert off.is_checked()
    assert export.is_disabled()
    assert delete.is_disabled()
    assert page.evaluate(
        "key => localStorage.getItem(key)", ENABLED_KEY) is None
    assert page.evaluate(
        "key => localStorage.getItem(key)", JOURNAL_KEY) is None

    on.check()
    assert page.evaluate(
        "key => localStorage.getItem(key)", ENABLED_KEY) == "true"
    dialog.locator('[data-settings-section="appearance"]').click()
    dialog.locator('[data-settings-section="data"]').click()
    assert export.is_enabled()
    assert delete.is_enabled()

    journal, summary = page.evaluate("""key => [
        JSON.parse(localStorage.getItem(key)),
        document.getElementById('settings-diagnostics-summary').textContent
    ]""", JOURNAL_KEY)
    events = journal["events"]
    assert f"{len(events)} of 500 retained events" in summary
    assert [row["data"]["control"] for row in events if row["type"] == "feature_use"] == [
        "data:settingssection:appearance", "data:settingssection:data",
    ]
    serialized = json.dumps(journal)
    assert "world_professionalization" not in serialized
    assert "Meridian Test World" not in serialized

    export.scroll_into_view_if_needed()
    with page.expect_download() as download_info:
        export.click()
    download = download_info.value
    assert download.suggested_filename.startswith("atlas-local-diagnostics-")
    bundle = json.loads(download.path().read_text(encoding="utf-8"))
    assert bundle["privacy"] == {
        "local_only": True,
        "automatic_upload": False,
        "world_content_included": False,
        "world_identifiers_included": False,
        "paths_included": False,
        "request_or_response_bodies_included": False,
    }
    assert len(bundle["events"]) >= 2

    # The journal remains enabled. Observe deletion on the click itself,
    # before a later preview or job status can legitimately record a new event.
    page.evaluate("""key => window.addEventListener('click', () => {
        window.afterDiagnosticsDelete = {
            journal: localStorage.getItem(key),
            empty: ['export', 'delete'].every(action =>
                document.querySelector('[data-diagnostics-action="' + action + '"]').disabled),
            summary: document.getElementById('settings-diagnostics-summary').textContent
        };
    }, {once:true})""", JOURNAL_KEY)
    delete.click()
    cleared = page.evaluate("window.afterDiagnosticsDelete")
    assert cleared["journal"] is None and cleared["empty"], cleared
    assert "0 of 500 retained events" in cleared["summary"]
    assert on.is_checked()
    assert "deleted" in dialog.locator(
        "#settings-diagnostics-feedback").inner_text().lower()

    dialog.locator('[data-settings-section="appearance"]').click()
    dialog.locator('[data-settings-section="data"]').click()
    off.check()
    assert page.evaluate(
        "key => localStorage.getItem(key)", ENABLED_KEY) == "false"
    assert delete.is_enabled()
    delete.click()
    assert delete.is_disabled() and export.is_disabled()
    bounds = dialog.bounding_box()
    assert bounds is not None
    assert bounds["x"] >= 0 and bounds["y"] >= 0
    assert bounds["x"] + bounds["width"] <= atlas_page.viewport["width"] + 1
    assert bounds["y"] + bounds["height"] <= atlas_page.viewport["height"] + 1

    dialog.get_by_role("button", name="Close app settings", exact=True).click()
    atlas_page.reload()
    page.locator("[data-app-settings-launcher]:visible").click()
    dialog.locator('[data-settings-section="data"]').click()
    assert dialog.get_by_role("radio", name="Off", exact=True).is_checked()
    assert "Off · 0 retained events" in dialog.locator(
        "#settings-diagnostics-summary").inner_text()


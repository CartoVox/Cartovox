"""The main Create surface owns a complete, non-destructive default reset."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_reset_is_visible_outside_advanced_and_covers_every_pending_input():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    block = app[app.index("async function resetAllCreateInputs"):
                app.index("async function loadSettingsSchema")]

    # In Describe's step head, outside the Advanced section.
    assert 'id="btn-reset-create-defaults"' in html
    assert html.index('id="btn-reset-create-defaults"') < \
        html.index('id="brief-section-advanced"')
    for action in (
        "createGenerationControlsDomain.resetPreferences()",
        "syncPresetUI('balanced')",
        "loadSettingsSchema({ reset: true })",
        "applyStarterBrief('balanced', true)",
        "planetClassificationDomain.reset()",
        "nationBriefDomain.clear()",
        "tectonicDirectorDomain.clearAll()",
        "clearTerrainImport()",
        "forgetSettingsDraft()",
    ):
        assert action in block
    assert "Saved worlds and named recipes are not deleted" in block


def test_advanced_draft_status_is_visible_and_immediate_close_is_guarded():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    recipes = (ROOT / "web" / "generation-recipes.js").read_text(
        encoding="utf-8")

    assert 'id="settings-draft-status"' in html
    assert "add(win, 'pagehide', flushSettingsDraft)" in recipes
    assert "doc.visibilityState === 'hidden'" in recipes
    assert "Recovered ${count} Advanced change" in recipes

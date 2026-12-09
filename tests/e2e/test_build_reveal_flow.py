"""Exercise the build reveal with real controls and a scripted job."""

from pathlib import Path

import pytest
from playwright.sync_api import expect

from e2e.conftest import FIXTURE_ID
from e2e.test_brief_describe_choices_flow import _describe


pytestmark = pytest.mark.e2e
PREVIEW = Path(__file__).resolve().parents[2] / "web/shapes/twin_hemispheres.jpg"


def test_details_and_flat_preview_keep_the_build_open(atlas_page, tmp_path):
    page = _describe(atlas_page)
    page.locator("#create-step-build").click()
    job = {
        "kind": "generation", "world_id": FIXTURE_ID,
        "status": "queued", "cancellable": True, "progress": 0,
        "current_step": "Waiting for memory", "logs": [], "log_from": 0, "log_total": 0,
    }
    page.route("**/api/generate", lambda route: route.fulfill(json={"world_id": job["world_id"]}))
    page.route("**/api/generate/status?*", lambda route: route.fulfill(json=job))
    page.route("**/previews/build-*.jpg?*", lambda route: route.fulfill(path=PREVIEW))
    page.locator("#btn-generate-full").click()

    modal = page.locator("#generation-modal")
    forming = modal.locator(".build-stage-forming")
    details = modal.locator("#generation-details")
    opener = modal.get_by_role("button", name="Details", exact=True)
    close_details = modal.get_by_role("button", name="Close build details")
    close_build = modal.get_by_role("button", name="Close build progress")
    transcript = modal.locator("#generation-log-terminal")
    expect(forming).to_be_visible()
    opener.click()
    expect(close_details).to_be_focused()
    expect(transcript).to_be_hidden()
    close_details.click()
    expect(details).to_be_hidden()
    expect(opener).to_be_focused()
    opener.click()
    page.keyboard.press("Escape")
    expect(details).to_be_hidden()
    expect(opener).to_be_focused()
    expect(modal).to_be_visible()

    phases = (
        ("Tectonic plates", None), ("Terrain", "relief"), ("Climate", "climate"),
        ("Hydrology", "climate"), ("Biomes", "biomes"), ("Roads", "biomes"),
        ("Data maps", "map"), ("Atlas plates", "map"), ("Checking the world", "map"),
    )
    for index, (phase, frame) in enumerate(phases, 1):
        job.update(status="running", progress=10 * index, current_step=phase)
        if phase == "Biomes":
            job.update(logs=["Classifying the ground", "Applying wetland rules", "Drawing biome preview"], log_total=3)
        if frame:
            job["live_preview"] = {
                "file": f"previews/build-{frame}.jpg", "stage": frame, "label": phase,
            }
        expect(modal.locator("#generation-step-text")).to_have_text(phase)
        if frame:
            page.wait_for_function("""() => {
                const image = document.getElementById('generation-preview-image');
                return image.complete && image.naturalWidth > 0;
            }""")
        for theme in ("dark", "light"):
            atlas_page.set_theme(theme)
            for width, height in ((1180, 720), (1280, 800), (1920, 1080), (2880, 1800)):
                page.set_viewport_size({"width": width, "height": height})
                assert forming.is_visible() is (frame is None), (phase, theme, width)
                if phase == "Biomes" and width in (1180, 2880):
                    opener.click()
                    expect(close_details).to_be_focused()
                    expect(transcript).to_contain_text("Applying wetland rules")
                    expect(transcript).to_be_visible()
                    drawer = details.bounding_box()
                    close = close_build.bounding_box()
                    assert close["y"] + close["height"] <= drawer["y"]
                    assert drawer["x"] + drawer["width"] <= width
                    assert modal.locator("#build-stage-ladder").evaluate("""ladder => {
                        const drawerLeft = document.getElementById('generation-details').getBoundingClientRect().left;
                        return ladder.children.length === 6 && [...ladder.children].every(rung => {
                            const box = rung.getBoundingClientRect();
                            return box.width > 0 && box.right <= drawerLeft;
                        });
                    }""")
                    page.screenshot(path=str(tmp_path / f"reveal-{theme}-{width}.png"), animations="disabled")
                    close_details.click()
                    expect(modal).to_be_visible()

    job.update(status="completed", progress=100)
    expect(modal).to_have_attribute("data-interaction-state", "completed")
    page.wait_for_function("!state.isGenerating")
    expect(forming).to_be_hidden()
    # Owner 9 Dec: the picture kept under for the cross-fade leaves once the new one is in,
    # so a narrower picture never shows an older one at its sides.
    page.wait_for_function("document.getElementById('generation-preview-under').hidden")
    # ...and the app's Back, carried over this layer, never covers the eyebrow.
    back = page.locator("#app-back")
    if back.is_visible():
        b = back.bounding_box()
        title = modal.locator("#modal-title").bounding_box()
        assert b["x"] + b["width"] <= title["x"] or b["y"] + b["height"] <= title["y"] or title["y"] + title["height"] <= b["y"], (b, title)
    page.keyboard.press("Escape")
    expect(modal).to_be_hidden()

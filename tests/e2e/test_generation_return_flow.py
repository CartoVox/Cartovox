"""Return to the same build dialog after Work elsewhere.

Actual Create/import controls and the job poller are exercised with explicit
queued/running/completed API fixtures. No simulation timings are measured and
no physical build is started by this navigation regression.
"""
import pytest
from playwright.sync_api import expect

from e2e.test_brief_describe_choices_flow import _describe
from e2e.test_create_flow import _attach_relief


pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("foundation", ["seed", "import"])
def test_build_footer_returns_to_the_same_generation_without_library(
        atlas_page, tmp_path, foundation):
    page = atlas_page.page
    if foundation == "import":
        atlas_page.open_workspace("create", "explorer")
        _attach_relief(page)
        page.locator("[data-confirm-import]").click()
        # Confirming opens On the planet; Build is one click on from there.
        page.locator("[data-import-continue]").click()
    else:
        _describe(atlas_page)
        page.locator("#create-step-build").click()
    expect(page.locator("#create-stage-build")).to_be_visible()
    return_button = page.locator("#btn-create-build-generation")
    expect(return_button).to_be_hidden()

    job = {
        "kind": "generation", "world_id": "world_generation_return_fixture",
        "status": "queued", "cancellable": True, "progress": 0,
        "current_step": "Waiting for memory", "elapsed": 0, "eta": None,
        "logs": [], "log_from": 0, "log_total": 0,
    }
    starts = []

    def start(route):
        starts.append(route.request.post_data_json)
        route.fulfill(json={"world_id": job["world_id"]})

    page.route("**/api/generate", start)
    page.route("**/api/generate/status?*", lambda route: route.fulfill(json=job))
    if foundation == "import":
        page.get_by_label("Name this world").fill("The Glass Sea")
    with page.expect_response("**/api/generate"):
        page.locator("#btn-generate-full").click()
    modal = page.locator("#generation-modal")
    expect(modal).to_be_visible()
    expect(page.locator("#generation-step-text")).to_have_text("Waiting for memory")
    page.locator("#btn-work-elsewhere").click()
    expect(modal).to_be_hidden()
    expect(page.locator("#tab-explorer.active")).to_be_visible()
    # Build owns its inline status, so the global dock is suppressed here.
    expect(page.locator("#generation-dock")).to_be_hidden()
    expect(return_button).to_be_visible()
    expect(return_button).to_be_enabled()
    return_button.click()
    expect(modal).to_be_visible()
    expect(modal).to_have_attribute("data-job-world-id", job["world_id"])
    expect(page.locator('#modal-title')).to_contain_text('Queued')
    expect(page.locator('#build-source-note')).to_contain_text('keeps your brief')
    assert len(starts) == 1

    # Later polls keep the same route back; enlarging text must leave the
    # footer action reachable at desktop, laptop and compact widths.
    job.update(status="running", progress=17, current_step="Solving climate",
               world_name="The Glass Sea", elapsed=223, eta=190)
    expect(page.locator("#generation-step-text")).to_have_text("Solving climate")
    page.locator("#btn-work-elsewhere").click()
    for theme in ("dark", "light"):
        atlas_page.set_theme(theme)
        page.evaluate("document.documentElement.style.fontSize='125%'")
        return_button.scroll_into_view_if_needed()
        assert return_button.evaluate("""el => {
          const r=el.getBoundingClientRect();
          return r.left >= 0 && r.right <= innerWidth + 1
            && r.top >= 0 && r.bottom <= innerHeight;
        }""")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.evaluate("document.documentElement.style.fontSize=''")
    atlas_page.set_theme("dark")
    page.screenshot(path=str(tmp_path / f"generation-return-{foundation}-{atlas_page.viewport['name']}.png"))
    return_button.click()
    expect(modal).to_be_visible()
    expect(page.locator("#generation-step-text")).to_have_text("Solving climate")
    assert len(starts) == 1
    page.locator("#btn-work-elsewhere").click()

    # Library keeps its existing control, and returning to Build still offers
    # the footer action. Navigation never starts a second generation request.
    atlas_page.open_workspace("home", "archive")
    expect(page.locator("#btn-dock-details")).to_be_visible()
    expect(page.locator('#dock-title')).to_have_text('The Glass Sea · Calculating')
    job.update(progress=88, current_step="Drawing data maps")
    expect(page.locator('#dock-title')).to_have_text('The Glass Sea · Drawing')
    assert page.title() == "CartoVox"
    page.locator("#btn-dock-details").click()
    expect(modal).to_be_visible()
    page.locator("#btn-work-elsewhere").click()
    atlas_page.open_workspace("create", "explorer")
    expect(return_button).to_be_visible()

    # Finishing elsewhere does not lose the transcript or force an open-world
    # navigation. The footer retains details until that job notice is cleared.
    job.update(status="completed", progress=100, current_step="Saved", eta=None)
    page.wait_for_function("!state.isGenerating")
    expect(modal).to_be_hidden()
    expect(page.locator("#tab-explorer.active")).to_be_visible()
    expect(return_button).to_be_visible()
    return_button.click()
    expect(modal).to_be_visible()
    expect(modal).to_have_attribute("data-interaction-state", "completed")
    expect(modal).to_have_attribute("data-job-world-id", job["world_id"])
    assert len(starts) == 1
    if foundation == "import":
        assert starts[0]["terrain_import"]["interpretation"]["confirmed"] is True
    expect(page.locator('#modal-title')).to_have_text('The Glass Sea · Complete')
    page.locator('#btn-generation-library').click()
    expect(page.locator('#tab-archive.active')).to_be_visible()
    expect(page.locator('#btn-dock-library')).to_be_visible()
    page.locator("#btn-dock-dismiss").click()
    atlas_page.open_workspace("create", "explorer")
    expect(return_button).to_be_hidden()

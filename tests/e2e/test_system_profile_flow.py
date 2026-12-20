"""Review the desktop recommendations in Essentials before saving anything."""

import pytest
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e


@pytest.mark.viewports("desktop")
def test_system_profile_search_review_cancel_and_apply(atlas_page):
    page = atlas_page.page
    page.evaluate("""() => {
        atlasAppSettings.set({workspace: {surface: 'essentials'}});
        const profile = {
            platform: 'linux', version: '6.12', session: 'wayland', desktop: 'KDE Plasma',
            compositor: 'KWin', gpus: [{vendor: 'NVIDIA', device: '0x2803'}],
            nvidia_driver: '570.1', processors: 4, memory_gb: 8, install: 'appimage',
            webgl: {renderer: 'SwiftShader'},
        };
        const recommendations = [
            {setting: 'safe_graphics', value: true, rule: 'x1-x3-nvidia-wayland'},
            {setting: 'memory_allowance_gb', value: 4, rule: 'x4-low-memory'},
            {setting: 'undoDepth', value: 'light', rule: 'x4-low-memory'},
            {setting: 'build_cores', value: 2, rule: 'm2-quiet-builds'},
            {setting: 'build_priority', value: 'background', rule: 'm2-quiet-builds'},
            {setting: 'writingSave', value: 'pause', rule: 'm2-quiet-builds'},
            {setting: 'mapDetail', value: 'original', rule: 'x3-software-webgl'},
        ];
        const graphics = {ok: true, supported: true, safe: false, saved: false,
            choice: null, next: false, automatic: null, forced_by: null};
        window.graphicsWrites = [];
        window.pywebview = {api: {
            system_profile: async () => ({ok: true, profile, recommendations}),
            graphics_settings: async () => ({...graphics}),
            set_safe_graphics: async (on, expected) => {
                window.graphicsWrites.push({on, expected});
                Object.assign(graphics, {saved: on, choice: on, next: on});
                return {...graphics};
            },
        }};
    }""")
    machine = {"build_cores": None, "build_priority": "normal", "memory_allowance_gb": None,
               "processors": 4, "installed_gb": 8, "min_gb": 4,
               "gpu": {"supported_platform": False}}
    writes = []

    def performance(route):
        if route.request.method == "POST":
            change = route.request.post_data_json
            writes.append(change)
            machine.update({key: value for key, value in change.items() if key != "expected"})
        route.fulfill(json=machine)

    page.route("**/api/performance", performance)
    page.locator("#app-settings-launcher").click()
    search = page.locator("#app-settings-find")
    search.fill("This computer")
    details = page.locator("#this-computer")
    expect(details).to_be_visible()
    expect(details).to_contain_text("Wayland · KDE Plasma")
    expect(details).to_contain_text("KWin")
    expect(details).to_contain_text("NVIDIA 0x2803")
    expect(details).to_contain_text("SwiftShader")
    expect(details).to_contain_text("AppImage")
    search.clear()
    page.locator('[data-settings-section="performance"]').click()

    suggest = page.locator("#computer-recommend")
    review = page.locator("#computer-review")
    suggest.click()
    expect(review).to_be_visible()
    expect(review.locator("li")).to_have_count(7)
    expect(review).to_contain_text("Safe graphics: Off → On.")
    expect(review).to_contain_text("Memory for atlas plates: Automatic → 4 GB.")
    expect(review).to_contain_text("Uses less memory on a computer with 8 GB or less.")
    assert not writes and page.evaluate("window.graphicsWrites") == []
    review.get_by_role("button", name="Cancel").click()
    expect(review).to_be_hidden()
    assert not writes and page.evaluate("window.graphicsWrites") == []

    suggest.click()
    expect(review).to_be_visible()
    page.locator('[data-settings-section="editing"]').click()
    page.locator('label.settings-option:has(input[name="undo-depth"][value="deep"])').click()
    page.locator('[data-settings-section="performance"]').click()
    machine["build_cores"] = 3
    page.locator("#computer-apply").click()
    expect(review).to_be_hidden()
    expect(page.locator("#computer-profile-status")).to_have_text("Your newer settings choices were kept.")
    assert writes == [{"build_priority": "background", "memory_allowance_gb": 4,
                       "expected": {"build_priority": "normal", "memory_allowance_gb": None}}]
    assert machine["build_cores"] == 3
    assert page.evaluate("window.graphicsWrites.map(row => [row.on, row.expected.choice])") == [[True, None]]
    workspace = page.evaluate("atlasAppSettings.get().workspace")
    assert workspace["undoDepth"] == "deep"
    assert workspace["writingSave"] == "pause"
    assert workspace["mapDetail"] == "original"

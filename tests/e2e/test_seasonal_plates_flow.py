"""Export twelve monthly satellite-look seasonal plates and a looping GIF."""

from __future__ import annotations

import hashlib
import json
import zipfile

from PIL import Image
import pytest
from playwright.sync_api import expect

from e2e.clipped_text import CANDIDATES, SCAN, format_rows


pytestmark = pytest.mark.e2e


@pytest.mark.viewports(
    "desktop",
    reason="the journey resizes the open dialog across all six languages and verifies the full export",
)
def test_seasonal_plates_export_and_localized_layout(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    npz_path = atlas_page.server.world_dir / "world_data.npz"
    npz_before = hashlib.sha256(npz_path.read_bytes()).hexdigest()

    page.locator("#btn-export-dropdown").click()
    page.locator("#export-intent-share").click()
    page.locator('[data-export-format="btn-dl-seasonal-plates"]').click()

    dialog = page.locator("#seasonal-plates-dialog")
    expect(dialog).to_be_visible()

    estimate = dialog.locator("#seasonal-plates-estimate")
    start_btn = dialog.locator("#seasonal-plates-start")
    expect(start_btn).to_be_enabled(timeout=30_000)
    expect(estimate).to_be_visible()
    assert estimate.inner_text().strip()

    dialog.locator("#seasonal-compare summary").click()
    captions = dialog.locator("#seasonal-pair figcaption")
    expect(captions).to_have_text(["Month 1", "Month 7"], timeout=30000)
    dialog.locator("#seasonal-compare-month").press("ArrowRight")
    expect(captions).to_have_text(["Month 2", "Month 8"], timeout=30000)
    dialog.locator("#seasonal-compare summary").click()
    sources = dialog.locator("#seasonal-plates-sources")
    sources.locator("summary").click()
    expect(dialog.locator("#seasonal-plates-sources-list li")).to_have_count(4)

    for language, title in (
        ("en", "Seasonal plates"),
        ("de", "Jahreszeitentafeln"),
        ("fr", "Planches saisonnières"),
        ("es", "Láminas estacionales"),
        ("pt", "Pranchas sazonais"),
        ("pl", "Plansze sezonowe"),
    ):
        page.evaluate("language => { window.atlasAppSettings.set({appearance: {language}}); }", language)
        expect(dialog.locator("h3")).to_have_text(title, timeout=30_000)
        missing = dialog.locator('select, option, input[type=checkbox], #seasonal-plates-start').evaluate_all(
            "nodes => nodes.filter(n => !AtlasUiHints.instance.explanationFor(n)).map(n => n.id || n.text)")
        assert not missing, (language, missing)
        for width, height in ((1440, 1000), (1280, 720), (390, 844)):
            page.set_viewport_size({"width": width, "height": height})
            page.evaluate("async () => { await document.fonts.ready; }")
            rows = page.evaluate(SCAN, {
                "candidates": (
                    f"#seasonal-plates-dialog :is({CANDIDATES}, p, li, summary, label, select, option)"
                ),
                "userText": [],
            })
            clipped = [row for row in rows if "seasonal-plates" in row["selector"]]
            assert not clipped, f"{language} at {width}×{height}\n{format_rows(clipped)}"
            assert dialog.evaluate("node => node.scrollWidth <= node.clientWidth + 1"), (
                f"horizontal scroll in {language} at {width}×{height}"
            )

    page.evaluate("() => { window.atlasAppSettings.set({appearance: {language: 'en'}}); }")
    expect(page.locator("html")).to_have_attribute("lang", "en", timeout=30_000)
    page.set_viewport_size({"width": 1440, "height": 1000})

    dialog.locator("#seasonal-plates-width").select_option("720")
    dialog.locator("#seasonal-plates-fps").select_option("3")
    expect(dialog.locator("#seasonal-plates-summary")).to_contain_text("720 ×", timeout=15_000)
    expect(start_btn).to_be_enabled(timeout=15_000)

    start_btn.click()
    zip_link = dialog.locator("#seasonal-plates-download-zip")
    gif_link = dialog.locator("#seasonal-plates-download-gif")
    expect(zip_link).to_be_visible(timeout=90_000)
    expect(gif_link).to_be_visible(timeout=15_000)

    with page.expect_download() as caught_zip:
        zip_link.click()
    zip_dl = caught_zip.value
    assert zip_dl.suggested_filename.endswith("_seasonal_plates.zip")
    with zipfile.ZipFile(zip_dl.path()) as bundle:
        names = set(bundle.namelist())
        for month in range(1, 13):
            assert f"month_{month:02d}.png" in names
        assert "seasonal_year.gif" in names
        assert "seasonal_plates.json" in names
        assert bundle.testzip() is None
        info = json.loads(bundle.read("seasonal_plates.json"))
        assert info["months_count"] == 12
        assert 1.2 <= info["vegetation_lag_months"] <= 1.6
        for field in ("snow_cover", "wetness", "sea_ice", "vegetation"):
            assert field in info["derivations"]
        assert bundle.read("month_01.png") != bundle.read("month_07.png")

    with page.expect_download() as caught_gif:
        gif_link.click()
    gif_dl = caught_gif.value
    assert gif_dl.suggested_filename.endswith("_seasonal_plates.gif")
    with Image.open(gif_dl.path()) as gif:
        assert gif.n_frames == 12
        assert gif.info.get("loop") == 0

    dialog.locator("#seasonal-plates-close").click()
    expect(dialog).to_be_hidden()

    assert hashlib.sha256(npz_path.read_bytes()).hexdigest() == npz_before

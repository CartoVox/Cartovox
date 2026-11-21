"""Capture states inside an existing journey without moving its focus or scroll."""
import os

from tests.e2e.test_visual_baselines import _compare_screen


def compare_feature(atlas_page, name, *, locator=None):
    """Hold a settled feature state on the desktop during visual gates."""
    if atlas_page.viewport["name"] != "desktop":
        return
    return compare_feature_page(atlas_page.page, name, locator=locator)


def compare_feature_page(page, name, *, locator=None):
    """Compare a feature hosted outside the normal workspace, such as a local export."""
    if os.environ.get("ATLAS_FEATURE_BASELINES") != "1":
        return
    # Readiness is declared at each screenshot point. Preserve the journey's
    # focus and scroll, including the keyboard map's active cell.
    page.evaluate("""async () => {
      await document.fonts.ready;
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    }""")
    return _compare_screen(page, name, "desktop", locator=locator, transient_mask=True)

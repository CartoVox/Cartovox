"""Living History: run a century, scrub it, ask why a border is there, pin a realm and run again."""
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import _build_saved_fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import living_history_world  # noqa: E402

pytestmark = pytest.mark.e2e

WORLD_ID = "world_living_history_fixture"


@pytest.fixture
def history_page(atlas_page, tmp_path):
    """The Meridian fixture carrying the Living History test world's ground, realms and towns."""
    from world.manager import rebuild_index
    path = atlas_page.server.data_root / "worlds" / WORLD_ID

    def remove():
        if path.exists():
            shutil.rmtree(path)
        rebuild_index()

    remove()
    try:
        _build_saved_fixture(WORLD_ID, "Living History World", "Living History fixture baseline")
        ground = living_history_world.build(tmp_path / "ground")
        with np.load(ground / "world_data.npz") as data:
            np.savez_compressed(path / "world_data.npz", **{key: data[key] for key in data.files})
        summary = json.loads((path / "world_summary.json").read_text())
        made = json.loads((ground / "world_summary.json").read_text())
        summary["planet"] = {**summary.get("planet", {}), **made["planet"]}
        for key in ("cradles", "secondary_centres", "towns"):
            summary[key] = made[key]
        summary.setdefault("names", {}).update(made["names"])
        (path / "world_summary.json").write_text(json.dumps(summary))
        lore = json.loads((path / "world_lore.json").read_text())
        lore["realms"] = json.loads((ground / "world_lore.json").read_text())["realms"]
        (path / "world_lore.json").write_text(json.dumps(lore))
        # The realms sheet is drawn from the saved fields, which are now the
        # history ground's rather than the fixture's; keep a drawn one.
        shutil.copyfile(path / "styles" / "style_modern.png", path / "styles" / "style_realms.png")
        atlas_page.reload()
        yield atlas_page
    finally:
        remove()


def _open_chronicle(history_page):
    page = history_page.page
    page.get_by_role("button", name="Open Living History World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Living History World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    # The world has finished opening (it lands on its map) before the Chronicle is asked for.
    page.locator("#world-dashboard .eyebrow").filter(has_text="Active r0001").wait_for(state="attached")
    history_page.open_workspace("write", "dossier")
    history_page.open_tab("chronicle")
    # The Chronicle opens on Read; the run is reached from its own entry.
    expect(page.locator("#chronicle-context-read")).to_have_attribute("aria-selected", "true")
    expect(page.locator("#chronicle-history-run")).to_be_hidden()
    history_page.open_chronicle_context("run")
    expect(page.locator("#chronicle-history-summary")).to_contain_text("Nothing has been run")
    expect(page.locator("#chronicle-history-consequences")).to_contain_text(
        "events you edited stay as you wrote them")
    return page


def _wait_for_the_run(page):
    progress = page.locator("#chronicle-history-progress")
    expect(progress).not_to_have_class("chronicle-history-progress is-running", timeout=60_000)
    expect(page.locator("#chronicle-history-summary")).to_contain_text("standing at the end", timeout=60_000)


def test_a_century_is_run_scrubbed_traced_and_pinned(history_page, tmp_path):
    page = _open_chronicle(history_page)
    page.locator("#chronicle-history-span").fill("100")
    page.locator("#chronicle-history-tempo").select_option("turbulent")
    page.locator("#chronicle-history-run").click()
    _wait_for_the_run(page)

    # The Chronicle now reads by year across the run, over the run's own map.
    timeline = page.locator("#chronicle-timeline")
    expect(timeline).to_have_attribute("min", "0")
    expect(timeline).to_have_attribute("max", "99")
    overlay = page.locator("#chronicle-map-overlay")
    expect(overlay.locator(".history-political")).to_have_count(1)
    expect(page.locator(".chronicle-growth-controls")).to_be_hidden()
    expect(page.locator("#chronicle-history-health")).to_contain_text("checks pass")
    world = history_page.server.data_root / "worlds" / WORLD_ID
    run = json.loads((world / "history_run.json").read_text())
    told = next(row for row in run["events"] if row["prominence"] >= 2)
    timeline.fill(str(told["year"]))
    expect(overlay.locator(".history-political")).to_have_attribute("data-year", str(told["year"]))
    # Reading the year: its events, each saying where it came from, and no
    # editing control in view.
    history_page.open_chronicle_context("read")
    events = page.locator("#chronicle-events")
    expect(events).to_be_visible()
    chosen = f'lh_{told["id"]}'
    run_row = events.locator(f'[data-chronicle-edit-event="{chosen}"]')
    expect(run_row.locator(".chronicle-provenance")).to_have_text("From your history run")
    # The fixture's own road is the author's, and says so in the same place.
    expect(events.get_by_role("button", name="Meridian Road opened").locator(
        ".chronicle-provenance")).to_have_text("Your event")
    read = page.locator("#chronicle-read")
    assert read.locator("input:visible, select:visible, textarea:visible").count() == 0
    expect(page.locator("#chronicle-save-event")).to_be_hidden()
    expect(page.locator("#chronicle-branch")).to_be_hidden()
    page.locator(".chronicle-stage").screenshot(path=str(tmp_path / "living-history-year.png"))

    # Selecting an event opens its editor, which says where it came from;
    # Escape returns to Read and to the event that was selected.
    first = run_row
    first.click()
    expect(page.locator("#chronicle-context-edit")).to_have_attribute("aria-selected", "true")
    expect(page.locator("#chronicle-event-title")).to_be_focused()
    expect(page.locator("#chronicle-event-provenance")).to_contain_text("From your history run.")
    expect(page.locator("#chronicle-delete-event")).to_be_visible()
    page.keyboard.press("Escape")
    expect(read).to_be_visible()
    expect(page.locator(f'[data-chronicle-edit-event="{chosen}"]')).to_be_focused()

    # Unsaved work survives leaving Edit, and Read says it is there.
    first.click()
    page.locator("#chronicle-event-description").fill("Told again by the author.")
    page.locator("#chronicle-context-read").click()
    expect(page.locator("#chronicle-draft-note")).to_contain_text("Unsaved changes to the event")
    expect(page.locator("#chronicle-draft-dot")).to_be_visible()
    page.locator("#chronicle-draft-resume").click()
    expect(page.locator("#chronicle-event-description")).to_have_value("Told again by the author.")
    page.locator("#chronicle-cancel-event").click()
    page.get_by_role("dialog").get_by_role("button", name="Discard changes", exact=True).click()
    expect(page.locator("#chronicle-draft-dot")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(read).to_be_visible()

    # Why is this border here? Click the start of the first border drawn.
    point = page.evaluate("""() => {
      const d = document.querySelector('.history-borders')?.getAttribute('d') || '';
      const m = d.match(/M([\\d.]+),([\\d.]+)/);
      return m ? [Number(m[1]), Number(m[2])] : null;
    }""")
    assert point, "a turbulent century leaves at least one border between realms"
    box = overlay.bounding_box()
    # The fixture has no whole-world base map, so its empty-state card lies
    # over the sheet; the click is handed to the overlay directly.
    overlay.dispatch_event("pointerdown", {"clientX": box["x"] + box["width"] * point[0] / 1000,
                                           "clientY": box["y"] + box["height"] * point[1] / 500})
    why = page.locator("#chronicle-why")
    expect(why).to_be_visible()
    expect(why).to_contain_text("The line itself")
    expect(overlay.locator(".history-why-edge")).to_have_count(1)
    why.screenshot(path=str(tmp_path / "living-history-why.png"))
    page.locator("#chronicle-why-close").click()
    expect(why).to_be_hidden()

    # Pin a realm, run again: the pin is reported, and the edited history keeps it.
    history_page.open_chronicle_context("run")
    page.locator(".chronicle-history-pins summary").click()
    page.locator("#chronicle-pin-kind").select_option("realm_endures")
    page.locator("#chronicle-pin-realm").select_option("realm_2")
    page.locator("#chronicle-pin-add").click()
    pins = page.locator("#chronicle-history-pins")
    expect(pins).to_contain_text("Realm B never falls")
    expect(page.locator("#chronicle-history-summary")).to_contain_text("your pins changed")
    page.locator("#chronicle-history-run").click()
    page.get_by_role("dialog").get_by_role("button", name="Run history", exact=True).click()
    _wait_for_the_run(page)
    expect(pins).to_contain_text(r"held")
    rerun = json.loads((world / "history_run.json").read_text())
    assert rerun["pins"][0]["status"] in {"held", "held_by_pin"}
    assert next(row for row in rerun["realms"] if row["id"] == "realm_2")["ended"] is None
    page.locator(".chronicle-controls").screenshot(path=str(tmp_path / "living-history-panel.png"))

"""The web of relations: a section for each kind of name, tie names that fit
the pair, and points dragged into an arrangement the world keeps."""
import json

from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, province_page  # noqa: F401 (a world of its own)

pytestmark = pytest.mark.e2e


def _seed(world) -> None:
    """A culture, a tongue and two people beside the fixture's realms."""
    from world.manifest import atomic_write_json

    summary = json.loads((world / "world_summary.json").read_text())
    summary.setdefault("names", {})["tongues"] = {
        "vahlen": {"label": "Vahlen", "blurb": "Hard consonants.", "stress": "initial"}}
    atomic_write_json(str(world / "world_summary.json"), summary)
    culture = {"id": "culture_1", "name": "Seed People", "demonym": "Seeder",
               "archetype": "fishers", "philosophy": "The tide decides.",
               "environment": "coast", "primary_hearth": "Haven"}
    for name in ("world_lore.json", "world_lore.generated.json"):
        path = world / name
        lore = json.loads(path.read_text()) if path.exists() else {}
        lore["cultures"] = [culture]
        atomic_write_json(str(path), lore)
    characters = world / "codex" / "characters"
    characters.mkdir(parents=True, exist_ok=True)
    (characters / "Ada.md").write_text("---\nname: Ada\nparents: Bran\n---\nA pilot.\n", encoding="utf-8")
    from world.manager import rebuild_index
    rebuild_index()


def _open(page, province_page):
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Province Test World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    province_page.open_workspace("write", "dossier")
    open_compendium_section(page, "relations")


def _datalist(page, selector):
    return page.eval_on_selector_all(f"{selector} option", "options => options.map(row => row.value)")


def test_sections_fitting_ties_and_a_dragged_arrangement(province_page):
    world = province_page.server.data_root / "worlds" / WORLD_ID
    _seed(world)
    province_page.reload()
    page = province_page.page
    _open(page, province_page)
    web = page.locator("#relations-graph")
    expect(web.locator(".relations-node")).to_have_count(4)
    # No file was touched by opening the web.
    assert not (world / "relations.json").exists()

    sections = page.locator(".relations-sections button")
    expect(sections).to_have_count(5)
    for index, button in enumerate(sections.all()):
        assert button.is_visible(), f"section {index} is hidden"
        assert button.evaluate("el => el.scrollWidth <= el.clientWidth + 1 "
                               "&& el.scrollHeight <= el.clientHeight + 1"), \
            f"section {index} clips its label"

    page.get_by_role("button", name="Cultures", exact=True).click()
    expect(web.locator(".relations-node")).to_have_count(1)
    expect(web.locator(".relations-node")).to_contain_text("Seed People")
    page.get_by_role("button", name="Languages", exact=True).click()
    expect(web.locator(".relations-node")).to_have_count(1)
    expect(web.locator(".relations-node")).to_contain_text("Vahlen")
    page.get_by_role("button", name="People", exact=True).click()
    expect(web.locator(".relations-node")).to_have_count(2)
    expect(web.locator('.relations-node', has_text="Ada")).to_have_count(1)

    # The offered tie names fit the two names chosen: realms get war and
    # vassalage, people get kin and teachers, never the other way round.
    page.get_by_role("button", name="Realms", exact=True).click()
    expect(web.locator(".relations-node")).to_have_count(2)
    page.locator("#relations-add-from").select_option(value="realms:C1")
    page.locator("#relations-add-to").select_option(value="realms:C2")
    realm_ties = _datalist(page, "#relations-kinds-add")
    assert "at war with" in realm_ties and "mentor of" not in realm_ties
    page.get_by_role("button", name="People", exact=True).click()
    page.locator("#relations-add-from").select_option(value="characters:Ada")
    page.locator("#relations-add-to").select_option(value="named:Bran")
    people_ties = _datalist(page, "#relations-kinds-add")
    assert "mentor of" in people_ties and "at war with" not in people_ties

    # Dragging a point arranges the web, and only then is the layout saved.
    page.get_by_role("button", name="Realms", exact=True).click()
    node = web.locator('[data-relations-node="realms:C1"]')
    circle = node.locator("circle")
    expect(circle).to_be_visible()
    before = node.get_attribute("transform")
    circle.scroll_into_view_if_needed()
    box = circle.bounding_box()
    assert box
    start = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    # Drag toward the window's middle so a point near a compact window's edge
    # stays on screen while the pointer travels.
    view = page.viewport_size
    dx = max(-60, min(60, view["width"] / 2 - start[0]))
    dy = max(-40, min(40, view["height"] / 2 - start[1]))
    if abs(dx) < 8 and abs(dy) < 8:
        dx, dy = -40, -30
    with page.expect_response(lambda response: response.url.endswith("/drawn-relations")
                              and response.request.method == "PATCH") as saved:
        page.mouse.move(*start)
        page.mouse.down()
        page.mouse.move(start[0] + dx, start[1] + dy, steps=8)
        page.mouse.up()
    assert saved.value.ok
    body = saved.value.request.post_data_json
    assert body["action"] == "arrange" and "realms:C1" in body["positions"]
    expect(page.locator("#relations-edit-status")).to_have_text("Saved.")

    stored = json.loads((world / "relations.json").read_text())
    assert stored["layout"]["realms:C1"] == body["positions"]["realms:C1"]
    moved = web.locator('[data-relations-node="realms:C1"]').get_attribute("transform")
    assert moved != before
    # The arrangement survives leaving the section and coming back.
    page.get_by_role("button", name="Cultures", exact=True).click()
    page.get_by_role("button", name="Realms", exact=True).click()
    again = web.locator('[data-relations-node="realms:C1"]').get_attribute("transform")
    assert again == moved


def test_gedcom_download_can_be_selected_and_imported(province_page, tmp_path):
    from world.family import world_graph
    from world.manuscript.characters import create_character

    world = str(province_page.server.data_root / "worlds" / WORLD_ID)
    create_character(world, "Loïc Keller", {"parents": "Alba Keller"})
    page = province_page.page
    _open(page, province_page)
    with page.expect_download() as download:
        page.locator('[data-relations-export="gedcom"]').click()
    file = tmp_path / download.value.suggested_filename
    assert file.suffix == ".ged"
    download.value.save_as(file)
    reader = page.locator("#relations-gedcom-file")
    page.locator('[data-relations-export="gedcom"]').press("Tab")
    opener = page.get_by_role("button", name="Import GEDCOM…")
    expect(opener).to_be_focused()
    with page.expect_file_chooser() as choose:
        opener.press("Enter")
    choose.value.set_files(file)
    plan = page.locator("#relations-gedcom-plan")
    expect(plan).to_contain_text("New character pages: 1")
    expect(plan).to_contain_text("Alba Keller")
    page.locator("#relations-gedcom-apply").click()
    expect(plan).to_be_empty()
    expect(page.locator("#relations-export-status")).to_contain_text("Made 1 character page and filled 0.")
    assert world_graph(world)["people"]["Alba Keller"]["page"]
    reader.set_input_files(file)
    expect(plan).to_contain_text("New character pages: 0")
    expect(page.locator("#relations-gedcom-apply")).to_have_count(0)


def test_replacing_a_gedcom_preview_retires_the_previous_import(province_page, tmp_path):
    page = province_page.page
    _open(page, province_page)
    reader = page.locator("#relations-gedcom-file")
    plan = page.locator("#relations-gedcom-plan")

    def choose(name):
        path = tmp_path / f"{name}.ged"
        path.write_text(f"0 HEAD\n1 CHAR UTF-8\n0 @I1@ INDI\n1 NAME {name}\n0 TRLR\n")
        reader.set_input_files(path)

    choose("Alba")
    expect(plan).to_contain_text("Alba.ged: 1 person in 0 families.")
    # Hold a replacement in flight, then choose a third file.
    held = []
    page.route("**/family-tree/gedcom", lambda route: held.append(route), times=1)
    with page.expect_request("**/family-tree/gedcom"):
        choose("Bruno")
    expect(plan).to_be_empty()
    choose("Carla")
    expect(plan).to_contain_text("Carla.ged")
    with page.expect_response("**/family-tree/gedcom") as late:
        held[0].continue_()
    late.value.finished()
    expect(plan).to_contain_text("Carla.ged")
    plan.get_by_role("button", name="Cancel").click()
    expect(plan).to_be_empty()
    expect(page.get_by_role("button", name="Import GEDCOM…")).to_be_focused()

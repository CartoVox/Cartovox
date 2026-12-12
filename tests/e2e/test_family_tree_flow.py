"""Family trees: characters whose pages name their parents and spouses, read back as a tree in the dossier."""
from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

from test_provinces_flow import WORLD_ID, province_page  # noqa: F401 (a world of its own)

pytestmark = pytest.mark.e2e


def test_a_dynasty_is_read_as_a_tree(province_page, tmp_path, viewport):
    from world.manuscript.characters import create_character
    world = str(province_page.server.data_root / "worlds" / WORLD_ID)
    create_character(world, "Alda Venn", {"aliases": "Alda", "house": "Venn", "parents": "Old Tam",
                                           "spouses": "Brun Holt", "born": "290"})
    create_character(world, "Brun Holt", {"born": "288", "died": "330"})
    create_character(world, "Mara Venn", {"parents": "Alda, Brun Holt", "born": "312"})
    create_character(world, "Tobbe", {"parents": "Alda Venn, Brun Holt", "born": "309"})

    page = province_page.page
    if viewport["name"] in ("desktop", "laptop"):
        page.set_viewport_size({"width": viewport["width"], "height": 900 if viewport["name"] == "desktop" else 800})
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.wait_for_function("""() => document.getElementById('active-world-title')?.textContent
      ?.includes('Province Test World')""")
    page.locator("#active-world-badge").wait_for(state="hidden")
    page.locator("#world-dashboard .eyebrow[data-active-revision='r0001']").wait_for(state="attached")
    province_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill("Mara Venn")
    # Scoped to the results: the campaign page's "Characters players know"
    # list names her too, earlier in the document and inside a closed panel.
    page.locator("#gazetteer-results").get_by_text("Mara Venn", exact=True).first.click()
    tree = page.locator(".ms-family")
    expect(tree).to_be_visible()
    expect(tree.locator(".ms-family-row")).to_have_count(3)               # grandparents, parents, Mara
    expect(tree).to_contain_text("Old Tam")
    expect(tree.locator(".ms-family-person.is-unwritten")).to_have_text("Old Tam")
    expect(tree.locator(".ms-family-couple").filter(has_text="Alda Venn")).to_contain_text("⚭")
    expect(page.get_by_text("Brothers and sisters", exact=True).first).to_be_visible()
    tree.screenshot(path=str(tmp_path / "family-tree.png"))
    tree.locator('[data-gazetteer-id="characters:Alda Venn"]').click()
    expect(page.locator(".ms-family-person.is-root")).to_contain_text("Alda Venn")
    expect(page.locator(".ms-family")).to_contain_text("Tobbe")
    expect(page.locator(".ms-family")).to_contain_text("Mara Venn")

    opener = page.get_by_role("button", name="Open family tree", exact=True)
    opener.click()
    chart = page.get_by_role("dialog", name="Family tree · Alda Venn")
    expect(chart).to_be_visible()
    expect(chart.locator("[data-family-person]")).to_have_count(5)
    chart.get_by_role("button", name="Zoom in").click()
    chart.get_by_role("button", name="Fit tree").click()
    chart.locator('[data-family-person="Mara Venn"]').press("Enter")
    chart = page.get_by_role("dialog", name="Family tree · Mara Venn")
    expect(chart).to_be_visible()
    chart.screenshot(path=str(tmp_path / f"full-family-{viewport['width']}.png"))
    chart.get_by_role("checkbox", name="Player-safe edition").check()
    for label, signature in [("Download PDF", b"%PDF-"), ("Download PNG", b"\x89PNG")]:
        with page.expect_download() as started:
            chart.get_by_role("link", name=label).click()
        assert started.value.path().read_bytes().startswith(signature)
    chart.press("Escape")
    expect(opener).to_be_focused()
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    expect(page.locator("html")).to_have_attribute("lang", "de")
    page.locator("[data-family-chart]").first.click()
    with page.expect_download() as german:
        page.get_by_role("link", name="PNG herunterladen", exact=True).click()
    assert german.value.suggested_filename == "Stammbaum.png"
    assert german.value.path().read_bytes().startswith(b"\x89PNG")
    page.keyboard.press("Escape")


def test_edit_family_on_the_chart(province_page, tmp_path, viewport):
    from world.family import world_graph
    from world.manuscript.characters import create_character
    world = str(province_page.server.data_root / "worlds" / WORLD_ID)
    create_character(world, "Mara Venn")
    create_character(world, "Brun Holt", {"aliases": "Oak"})
    page = province_page.page
    if viewport["name"] in ("desktop", "laptop"):
        page.set_viewport_size({"width": viewport["width"], "height": 900 if viewport["name"] == "desktop" else 800})
    page.get_by_role("button", name="Open Province Test World", exact=True).click()
    page.locator("#world-dashboard .eyebrow[data-active-revision='r0001']").wait_for(state="attached")
    province_page.open_workspace("write", "dossier")
    open_compendium_section(page, "gazetteer")
    page.locator("#gazetteer-search").fill("Mara Venn")
    page.locator("#gazetteer-results").get_by_text("Mara Venn", exact=True).first.click()
    page.get_by_role("button", name="Open family tree").click()
    chart = page.locator(".family-chart")
    editor = page.locator(".family-editor")
    plus = chart.locator('[data-family-add="Mara Venn"]')
    plus.click()
    editor.locator('[name="search"]').fill("Alda Venn")
    editor.get_by_role("button", name="Save", exact=True).click()
    alda = chart.locator('[data-family-person="Alda Venn"]')
    expect(alda).to_be_visible()
    plus.click()
    editor.locator('[name="search"]').fill("Oak")
    editor.get_by_role("button", name="Save", exact=True).click()
    brun = chart.locator('[data-family-person="Brun Holt"]')
    expect(brun).to_be_visible()
    alda.drag_to(brun)
    editor.locator('[name="kind"]').select_option("spouse")
    editor.get_by_role("button", name="Save", exact=True).click()
    couple = chart.locator('[data-family-link="spouse"]')
    expect(couple).to_have_accessible_name("Alda Venn · Married · Brun Holt")
    couple.click()
    editor.locator('[name="status"]').select_option("betrothed")
    editor.locator('[name="secret"]').check()
    editor.screenshot(path=str(tmp_path / "edit-family.png"))
    editor.get_by_role("button", name="Save", exact=True).click()
    expect(couple).to_have_accessible_name("Alda Venn · Betrothed · Brun Holt · Secret")
    couple.hover()
    expect(chart.locator("[role=status]")).to_contain_text("Betrothed")
    assert world_graph(world)["relations"]["spouse", "Alda Venn", "Brun Holt"]["secret"]
    safe = chart.get_by_role("checkbox", name="Player-safe edition")
    safe.check()
    expect(chart.locator('[data-kind="spouse"]')).to_have_count(0)
    with page.expect_download() as download:
        chart.get_by_role("link", name="Download PDF").click()
    assert download.value.path().read_bytes().startswith(b"%PDF-")
    safe.uncheck()
    expect(couple).to_be_visible()
    chart.get_by_role("button", name="Undo", exact=True).click()
    expect(couple).to_have_accessible_name("Alda Venn · Married · Brun Holt")
    couple.click()
    editor.get_by_role("button", name="Remove relationship").click()
    expect(couple).to_have_count(0)
    chart.get_by_role("button", name="Undo", exact=True).click()
    expect(couple).to_be_visible()
    chart.screenshot(path=str(tmp_path / "edited-chart.png"))
    chart.get_by_role("button", name="Close", exact=True).click()
    expect(page.locator(".ms-family")).to_contain_text("Alda Venn")
    province_page.set_theme("dark")
    page.evaluate("() => window.__atlasInterfaceLanguage.set('de')")
    page.locator('[data-family-chart="Mara Venn"]').click()
    expect(plus).to_be_visible()
    expect(chart.locator("h2")).to_contain_text("Stammbaum")
    assert chart.evaluate("el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight")
    chart.screenshot(path=str(tmp_path / "family-dark-de.png"))
    plus.press("Enter")
    editor.locator('[name="kind"]').select_option("sibling")
    editor.locator('[name="search"]').fill("Helene")
    assert editor.evaluate("el => el.scrollWidth <= el.clientWidth && el.scrollHeight <= el.clientHeight")
    editor.screenshot(path=str(tmp_path / "sibling-dark-de.png"))
    editor.get_by_role("button", name="Speichern", exact=True).click()
    expect(chart.locator('[data-family-person="Helene"]')).to_be_visible()
    chart.get_by_role("button", name="Rückgängig", exact=True).click()
    expect(chart.locator('[data-family-person="Helene"]')).to_have_count(0)
    assert "Helene" not in world_graph(world)["people"]
    chart.press("Escape")

"""Move between a planner interior's storeys without opening the Inspector."""
import pytest
from playwright.sync_api import expect

from conftest import reveal
from test_art_capacity_flow import open_scene
from test_scene_capacity_flow import load_recipe
from test_standalone_scene_flow import navigating
from world.scene_interiors import _interior

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop', 'minimum')]


def test_floors_on_the_plan_and_automatic_stair_links(atlas_page, tmp_path):
    page = open_scene(atlas_page)
    plan = _interior([[0, 0], [22, 0], [22, 14], [0, 14]], [], 'inn', 'Star', (50, 50), 3)
    load_recipe(page, tmp_path, {key: plan[key] for key in ('scene', 'objects', 'object_layers')})
    floor = page.locator('.scene-canvas-view-bar #render-scene-level')
    expect(floor).to_be_visible()
    expect(floor.locator('option')).to_have_count(3)

    def links():
        return page.evaluate("""() => Object.fromEntries(CartoVoxSceneStudio.payload().appearance.objects
          .filter(item => ['stairs', 'trapdoor'].includes(item.kind))
          .map(item => [item.id, item.stair_to]))""")

    generated = links()
    assert len(generated) == 4 and all(generated.get(b) == a for a, b in generated.items())
    for level, layer in [(2, 'floor-2'), (1, 'floor-1'), (0, 'base')]:
        floor.select_option(str(level))
        assert page.evaluate("""() => {
          const d = AtlasRenderObjects.debug;
          return [...new Set(d.drawnIds().map(d.layerOf))];
        }""") == [layer]
        expect(page.locator('[data-floor-below]')).to_have_count(int(level > 0))

    def place(kind):
        page.locator('[data-scene-mode="place"]').click()
        page.locator('#render-object-kind').select_option(kind)
        page.locator('#btn-object-add').click()
        return page.evaluate('AtlasRenderObjects.debug.selectedIds()[0]')

    lower = place('stairs')
    floor.select_option('1')
    upper = place('trapdoor')
    assert links() == {**generated, lower: upper, upper: lower}
    reveal(page, '#render-object-stair_to')
    landing = page.locator('#render-object-stair_to')
    expect(landing).to_have_value(lower)
    landing.select_option('')
    page.locator('#btn-object-apply').click()
    assert links() == {**generated, lower: '', upper: ''}
    reveal(page, '#btn-object-undo')
    page.locator('#btn-object-undo').click()
    assert links() == {**generated, lower: upper, upper: lower}
    page.wait_for_function("document.querySelector('#map-document-status').dataset.saveState === 'saved'")
    with navigating(atlas_page):
        page.reload(wait_until='domcontentloaded')
    page.get_by_role('button', name='Open My scene', exact=True).click()
    expect(floor).to_have_value('1')
    assert links() == {**generated, lower: upper, upper: lower}
    page.evaluate("window.__atlasInterfaceLanguage.set('de')")
    expect(floor.locator('option:checked')).to_have_text('Stockwerk 1')
    assert floor.evaluate("""el => {
      const r=el.getBoundingClientRect(), bar=el.closest('.scene-canvas-view-bar');
      return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight &&
        bar.scrollWidth <= bar.clientWidth+1 && document.elementFromPoint(r.x+r.width/2,r.y+r.height/2) === el;
    }""")
    page.screenshot(path=str(tmp_path / 'floor-de.png'))

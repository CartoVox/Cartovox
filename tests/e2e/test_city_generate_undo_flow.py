"""Generate is one undoable step (CB1 Phase H), and the finished plan shows no stale
intent arterial over its winding streets."""
import pytest

from test_city_styles_layout_flow import _generate, _open

pytestmark = pytest.mark.e2e


def _doc_hash(page):
    return page.evaluate("""() => {
      const d=window.CartoVoxCityBuilder.state.doc, enc=new TextEncoder();
      let h=0x811c9dc5;
      const add=bytes=>{for(const b of bytes){h^=b;h=Math.imul(h,0x01000193)>>>0;}};
      add(enc.encode(JSON.stringify(d.header)));
      for(const [id,raw] of d.chunks){add(enc.encode(id));add(new Uint8Array(raw));}
      add(new Uint8Array(d.terrainFiles.height));
      add(enc.encode(JSON.stringify(d.terrainFiles.water)));
      add(enc.encode(JSON.stringify(d.names||null)));
      return h.toString(16);
    }""")


@pytest.mark.viewports('desktop')
def test_generate_is_one_undoable_step_and_leaves_no_stale_arterial_overlay(atlas_page):
    # The shared opener starts the builder in German since 22fbaa98e; this
    # journey names its buttons in English.
    page = _open(atlas_page, german=False)
    _generate(page, 'castle-town', 'Before Generate', population='3000', seed='42')
    page.wait_for_function('!window.CartoVoxCityBuilder.editor.busy && !window.CartoVoxCityBuilder.state.busy')
    before = _doc_hash(page)
    assert page.locator('.city-ov-road').count() == 0

    _generate(page, 'walled-medina', 'After Generate', population='3000', seed='42')
    page.wait_for_function('!window.CartoVoxCityBuilder.editor.busy && !window.CartoVoxCityBuilder.state.busy')
    assert page.evaluate('window.CartoVoxCityBuilder.history.canUndo') is True
    # The medina's style line is not drawn over the winding streets the plan built.
    assert page.locator('.city-ov-road').count() == 0

    page.get_by_role('button', name='Undo', exact=True).click()
    page.wait_for_function('!window.CartoVoxCityBuilder.editor.busy && !window.CartoVoxCityBuilder.state.busy')
    assert _doc_hash(page) == before

"""Deferred styles remain discoverable and become cached pictures on first use."""
import hashlib
from urllib.parse import parse_qs, urlsplit
import pytest

pytestmark=pytest.mark.e2e


def wait_for_style(page, key):
    """The selected style may already have swapped to its screen-density drawing."""
    page.wait_for_function("""key => {
      const image = document.querySelector('#active-map-img');
      if (!image?.complete || !image.naturalWidth || state.activeLayer !== 'style_' + key) return false;
      const url = new URL(image.currentSrc);
      return url.pathname.endsWith('/styles/' + key)
        || (url.pathname.endsWith('/scaled-map') && url.searchParams.get('view') === 'style_' + key);
    }""", arg=key, timeout=120_000)


def test_first_use_style_is_visible_then_kept_without_editing_numeric_fields(atlas_page):
    page=atlas_page.page
    root=atlas_page.server.world_dir
    key='tolkien'
    output=root/'styles'/f'style_{key}.png'
    if output.exists():output.unlink()  # Owned disposable browser fixture only.
    before=hashlib.sha256((root/'world_data.npz').read_bytes()).hexdigest()
    atlas_page.open_fixture_world()
    atlas_page.open_map_library()
    held=[]
    holding={"value":True}
    pattern="**/styles/tolkien?*"
    def hold_first_read(route):
        if holding["value"]:
            held.append(route)
            if parse_qs(urlsplit(route.request.url).query).get('globe') != ['1']:
                page.evaluate("window.__testHeldDeferredStyle = true")
        else:route.continue_()
    page.route(pattern,hold_first_read)

    def inspect_first_use():
        button=page.locator('[data-layer="style_tolkien"]')
        assert 'deferred' in button.inner_text().lower()
        assert not button.is_disabled()
        page.wait_for_function("window.__testHeldDeferredStyle === true")
        # Desktop may also prefetch the globe texture. Observe the selected
        # map's own read and release every legitimate retained image read.
        assert any(parse_qs(urlsplit(route.request.url).query).get('globe') != ['1']
                   for route in held), "Cartography must hold its selected deferred map"
        holding["value"]=False
        for route in held[:]:route.continue_()
        page.unroute(pattern,hold_first_read)

    # The group's first look is Tolkien. Hold that real read to inspect the
    # deferred label, then complete it before selecting any other drawing.
    with page.expect_request(pattern):
        atlas_page.select_map_group("cartography",before_settle=inspect_first_use)
    wait_for_style(page, 'tolkien')
    assert 'deferred' not in page.locator('[data-layer="style_tolkien"]').inner_text().lower()
    assert output.is_file()
    stamp=output.stat().st_mtime_ns
    page.locator('[data-layer="style_modern"]').click()
    wait_for_style(page, 'modern')
    page.locator('[data-layer="style_tolkien"]').click()
    wait_for_style(page, 'tolkien')
    assert output.stat().st_mtime_ns==stamp
    assert hashlib.sha256((root/'world_data.npz').read_bytes()).hexdigest()==before

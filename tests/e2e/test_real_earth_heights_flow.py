"""Real Earth height packs from the world's record: offered with their size,
downloaded only on a click, verified, installed and removed (RD51)."""
import functools
import hashlib
import http.server
import json
import threading

import pytest
from playwright.sync_api import expect

from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


class _Counting(http.server.SimpleHTTPRequestHandler):
    hits = []

    def do_GET(self):  # noqa: N802 - the stdlib's name
        _Counting.hits.append(self.path)
        super().do_GET()

    def log_message(self, *args):
        pass


@pytest.fixture
def pack_server(tmp_path, monkeypatch):
    import numpy as np
    from world import earth_heights as eh
    files = tmp_path / "served"
    files.mkdir()
    blocks = {(row, column): eh.encode_block(np.full((30, 30), 400 + row, np.int16))
              for row in range(38, 46) for column in range(178, 190)}
    eh.write_pack(files / "test-2m.cvxh", {"pack": "earth-heights-test", "samples_per_degree": 30}, blocks)
    data = (files / "test-2m.cvxh").read_bytes()
    _Counting.hits = []
    server = None
    for port in range(8360, 8380):
        try:
            server = http.server.ThreadingHTTPServer(
                ("127.0.0.1", port), functools.partial(_Counting, directory=str(files)))
            break
        except OSError:
            continue
    assert server is not None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/"
    rows = [
        {"id": "earth-heights-2m", "quality": "2m", "samples_per_degree": 30, "filename": "test-2m.cvxh",
         "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "url": base + "test-2m.cvxh"},
        {"id": "earth-heights-30s", "quality": "30s", "samples_per_degree": 120, "filename": "test-30s.cvxh",
         "size": 0, "sha256": "", "url": base + "test-30s.cvxh"},
    ]
    catalogue = tmp_path / "catalogue.json"
    catalogue.write_text(json.dumps(rows))
    monkeypatch.setenv(eh.TEST_CATALOGUE_ENV, str(catalogue))
    eh._STATE.clear()
    eh._PACKS.clear()
    yield eh
    for path in (eh.folder().iterdir() if eh.folder().exists() else []):
        path.unlink()
    eh._STATE.clear()
    eh._PACKS.clear()
    server.shutdown()
    server.server_close()


@pytest.mark.viewports('desktop', 'laptop', 'minimum')
def test_height_packs_download_and_remove_from_the_record(atlas_page, pack_server):
    page = atlas_page.page
    config = atlas_page.server.world_dir / 'world_config.json'
    config.write_text(json.dumps({**json.loads(config.read_text()), 'real_earth': 'observed'}))
    atlas_page.reload()
    atlas_page.open_fixture_world()
    atlas_page.open_world_panel().locator('.build-record-panel > summary').click()
    record = page.locator('#world-build-record')
    panel = record.locator('[data-earth-heights]')
    expect(panel.get_by_role('heading', name='Finer heights')).to_be_visible()
    standard = panel.locator('[data-earth-heights-row="earth-heights-2m"]')
    finest = panel.locator('[data-earth-heights-row="earth-heights-30s"]')
    expect(standard).to_contain_text('Standard heights')
    expect(standard).to_contain_text('MB')
    expect(standard.get_by_role('button', name='Download')).to_be_visible()
    expect(finest).to_contain_text('Not available yet')
    expect(finest.locator('[data-earth-heights-action]')).to_have_count(0)
    # The one-line description is on show, not folded behind a hint.
    expect(standard.locator('.earth-heights-line')).to_be_visible()
    # Nothing was fetched by showing the offer.
    assert _Counting.hits == []
    standard.scroll_into_view_if_needed()
    rows = scan(page, '[data-earth-heights] *')
    assert not rows, format_rows(rows)

    standard.get_by_role('button', name='Download').click()
    expect(standard).to_contain_text('Installed, in use', timeout=15000)
    assert _Counting.hits == ['/test-2m.cvxh']
    assert [p.name for p in pack_server.folder().iterdir()] == ['test-2m.cvxh']
    rows = scan(page, '[data-earth-heights] *')
    assert not rows, format_rows(rows)

    standard.get_by_role('button', name='Remove').click()
    expect(standard.get_by_role('button', name='Download')).to_be_visible()
    assert list(pack_server.folder().iterdir()) == []

    # In another language the offer is translated.
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    expect(panel.get_by_role('heading', name='Feinere Höhen')).to_be_visible()
    expect(standard).to_contain_text('Standardhöhen')
    page.evaluate("atlasAppSettings.set({appearance:{language:'en'}})")

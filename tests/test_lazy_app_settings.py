"""Payload and installed-pack contract for the lazy settings surface."""
from pathlib import Path

from desktop.build.web_pack import build_pack
from scripts.runtime_markup import workspace_markup
from world.web_assets import WebAssets

ROOT = Path(__file__).resolve().parents[1]


def test_settings_fragment_is_absent_from_entrypoint_but_reachable_in_inventory():
    index = (ROOT / 'web/index.html').read_text()
    fragment = (ROOT / 'web/app-settings.html').read_text()
    assert 'id="app-settings"' not in index
    assert 'data-settings-fragment="app-settings.html"' in index
    assert 'id="app-settings"' in fragment
    assert len(fragment.encode()) > 38000
    composed = workspace_markup(ROOT)
    for identity in ('app-settings', 'settings-panel-releases', 'custom-theme-picker'):
        assert composed.count(f'id="{identity}"') == 1


def test_settings_fragment_can_be_read_from_sealed_installed_assets(tmp_path):
    source = tmp_path / 'web'
    source.mkdir()
    fragment = (ROOT / 'web/app-settings.html').read_bytes()
    (source / 'app-settings.html').write_bytes(fragment)
    pack = tmp_path / 'web.pack'
    report = build_pack(source, pack)
    assert 'app-settings.html' in report['digests']
    assets = WebAssets(str(tmp_path / 'no-loose-assets'), str(pack))
    body, etag = assets.read('app-settings.html')
    assert b'id="app-settings"' in body
    assert etag
    assert assets.read('../app-settings.html') is None

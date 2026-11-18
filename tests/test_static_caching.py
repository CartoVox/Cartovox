"""Static dashboard assets carry a validator, so a reload is 304s, not 7 MB.

The 304 machinery in ``_send_file`` was complete and never reached from the
static branch: every script, style and font was served ``Cache-Control:
no-cache`` with nothing to revalidate against, so the browser re-fetched
every body on every reload.
"""

import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import studio


ROOT = Path(__file__).resolve().parents[1]


def _handler(path: str, if_none_match: str = ""):
    instance = studio.StudioHandler.__new__(studio.StudioHandler)
    instance.path = path
    instance.server = SimpleNamespace(
        server_address=("127.0.0.1", 43125),
        atlas_session_token="test-session-token")
    instance.headers = {"Host": "127.0.0.1:43125"}
    if if_none_match:
        instance.headers["If-None-Match"] = if_none_match
    instance.file_responses = []
    instance.json_responses = []
    instance._send_json = lambda body, status=200: (
        instance.json_responses.append((body, status)))
    instance._send_file = lambda path, *args, **kwargs: (
        instance.file_responses.append((path, args, kwargs)))
    return instance


def test_the_file_etag_follows_size_and_modification_time(tmp_path):
    asset = tmp_path / "app.js"
    asset.write_text("one", encoding="utf-8")
    first = studio.StudioHandler._file_etag(str(asset))
    assert first and first.startswith('"') and first.endswith('"')
    assert studio.StudioHandler._file_etag(str(asset)) == first
    asset.write_text("two!", encoding="utf-8")
    os.utime(asset, ns=(time.time_ns(), time.time_ns() + 5_000_000))
    assert studio.StudioHandler._file_etag(str(asset)) != first
    assert studio.StudioHandler._file_etag(str(tmp_path / "missing")) is None


def test_static_assets_are_served_with_their_validator():
    handler = _handler("/vendor/marked.min.js")
    handler.byte_responses = []
    handler._send_bytes = lambda body, content_type, *args, **kwargs: (
        handler.byte_responses.append((body, content_type, kwargs)))
    with patch.object(studio.StudioHandler, "_trusted_host", return_value=True):
        handler.do_GET()
    assert len(handler.byte_responses) == 1
    body, content_type, kwargs = handler.byte_responses[0]
    path = ROOT / "web" / "vendor" / "marked.min.js"
    assert body == path.read_bytes()
    assert content_type == "application/javascript; charset=utf-8"
    assert kwargs["etag"] == studio.StudioHandler._file_etag(str(path))


def test_a_matching_validator_answers_304_without_the_body(tmp_path):
    asset = tmp_path / "styles.css"
    asset.write_bytes(b"body{}")
    etag = studio.StudioHandler._file_etag(str(asset))

    handler = studio.StudioHandler.__new__(studio.StudioHandler)
    handler.headers = {"If-None-Match": etag}
    sent = {"statuses": [], "headers": [], "body": b""}
    handler.send_response = sent["statuses"].append
    handler.send_header = lambda key, value: sent["headers"].append((key, value))
    handler.end_headers = lambda: None
    handler.send_error = lambda *args: None
    handler.wfile = SimpleNamespace(write=lambda data: sent.__setitem__("body", sent["body"] + data))
    handler._send_file(str(asset), etag=etag)
    assert sent["statuses"] == [304]
    assert ("ETag", etag) in sent["headers"]
    assert sent["body"] == b""


def test_woff2_has_a_stable_content_type():
    assert studio.static_content_type("C:/CartoVox/web/vendor/fonts/Inter.woff2") == "font/woff2"


def _sent(handler):
    sent = {"statuses": [], "headers": []}
    handler.send_response = sent["statuses"].append
    handler.send_header = lambda key, value: sent["headers"].append((key, value))
    handler.end_headers = lambda: None
    handler.wfile = SimpleNamespace(write=lambda data: None)
    return sent


def test_an_update_can_never_be_answered_from_the_previous_install(tmp_path, monkeypatch):
    """A Delta V5 tester saw "the previous version for a second" on opening
    the Library. That was the Library's own first paint (library.js), not the
    HTTP cache, and this pins why it cannot be the cache: the page is never
    stored, every asset is revalidated before use, and the validator an
    installed build sends changes with the asset's bytes even when its size
    does not, so the old build's copy is never confirmed as current."""
    from desktop.build.web_pack import build_pack
    from world.web_assets import WebAssets

    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<p>__ATLAS_SESSION_TOKEN__</p>", encoding="utf-8")
    etags = []
    for build in ("OLD", "NEW"):
        (web / "library.js").write_text(f"window.build = '{build}';\n", encoding="utf-8")
        build_pack(web, tmp_path / f"{build}.pack")
        assets = WebAssets(str(tmp_path / "absent"), str(tmp_path / f"{build}.pack"))
        body, etag = assets.read("library.js")
        assert build.encode() in body
        etags.append(etag)
        monkeypatch.setattr(studio, "WEB_ASSETS", assets)

        handler = _handler("/library.js", if_none_match=etags[0])
        sent = _sent(handler)
        with patch.object(studio.StudioHandler, "_trusted_host", return_value=True):
            handler.do_GET()
        headers = dict(sent["headers"])
        # The old build's validator is only good against the old build.
        assert sent["statuses"] == ([304] if build == "OLD" else [200])
        assert headers["Cache-Control"] == "no-cache"
        assert headers["ETag"] == etag

        page = _handler("/")
        page_sent = _sent(page)
        with patch.object(studio.StudioHandler, "_trusted_host", return_value=True):
            page.do_GET()
        assert page_sent["statuses"] == [200]
        assert dict(page_sent["headers"])["Cache-Control"] == "no-store"
    assert etags[0] != etags[1]


def test_only_a_versioned_url_lets_a_browser_skip_revalidation(tmp_path, monkeypatch):
    """``immutable`` on an unversioned URL is what would let an updated app
    run last version's script. The page names each script and style by its
    validator (studio.versioned_page), and only that exact name is kept
    without asking; the bare name, or a stale version, still revalidates."""
    from world.web_assets import WebAssets

    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text(
        '<link rel="stylesheet" href="styles.css">'
        '<link rel="preload" href="font.woff2" as="font">'
        '<script src="app.js" defer></script>'
        '<script src="https://example.com/x.js"></script>'
        '<script src="missing.js"></script>', encoding="utf-8")
    (web / "app.js").write_text("window.app = 1;\n", encoding="utf-8")
    (web / "styles.css").write_text("body{}", encoding="utf-8")
    (web / "font.woff2").write_bytes(b"font")
    assets = WebAssets(str(web))
    monkeypatch.setattr(studio, "WEB_ASSETS", assets)
    version = studio.asset_version(assets.read("app.js")[1])
    assert assets.tag("app.js") == assets.read("app.js")[1]

    page = studio.versioned_page((web / "index.html").read_text(encoding="utf-8"))
    assert f'src="app.js?v={version}"' in page
    assert f'href="styles.css?v={studio.asset_version(assets.tag("styles.css"))}"' in page
    # A preloaded font stays the URL its style sheet asks for; another
    # site's script and a file this build lacks are left as written.
    assert 'href="font.woff2"' in page
    assert 'src="https://example.com/x.js"' in page and 'src="missing.js"' in page

    def cache_control(path):
        handler = _handler(path)
        sent = _sent(handler)
        with patch.object(studio.StudioHandler, "_trusted_host", return_value=True):
            handler.do_GET()
        assert sent["statuses"] == [200]
        return dict(sent["headers"])["Cache-Control"]

    assert cache_control(f"/app.js?v={version}") == studio.IMMUTABLE_CACHE_CONTROL
    assert "immutable" in studio.IMMUTABLE_CACHE_CONTROL
    assert cache_control("/app.js") == "no-cache"
    assert cache_control("/app.js?v=an-older-build") == "no-cache"
    # The page itself is never stored.
    source = (ROOT / "studio.py").read_text(encoding="utf-8")
    static = source[source.index("# Static Web UI Files"):source.index("def _receive_project_backup")]
    assert "asset = WEB_ASSETS.read(relative)" in static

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

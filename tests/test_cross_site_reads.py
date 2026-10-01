"""A foreign web page cannot drive the local API with reads, or run a world file.

GETs carry no session token, and some write (exports, zips, previews). Any page
the author visits could fire one at the loopback port with ``<img src>``, since
the Host header alone does not say who asked. And a world folder can hold an
HTML or SVG page that arrived inside a shared project; served as a live page on
the dashboard's origin it could read the session token.
"""

import http.client
import os
import threading

import pytest

import studio
from world.manager import worlds_dir


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    httpd, port = studio.create_server(0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        httpd.shutdown()
        httpd.server_close()


def _get(port, path, **headers):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("GET", path, headers={"Host": f"127.0.0.1:{port}", **headers})
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


def test_the_dashboard_and_native_clients_can_still_read(server):
    assert _get(server, "/api/health", **{"Sec-Fetch-Site": "same-origin"})[0] == 200
    assert _get(server, "/api/health", **{"Sec-Fetch-Site": "none"})[0] == 200
    assert _get(server, "/api/health")[0] == 200
    assert _get(server, "/api/health", Origin=f"http://127.0.0.1:{server}")[0] == 200


@pytest.mark.parametrize("headers", [
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site"},
    {"Origin": "https://evil.example"},
    {"Origin": "http://127.0.0.1:1"},
    {"Origin": "null"},
])
def test_an_api_read_from_another_site_is_refused(server, headers):
    status, _headers, body = _get(server, "/api/storage", **headers)
    assert status == 403
    assert b"Cross-site" in body


def test_world_files_are_sandboxed_and_web_pages_are_downloads(server):
    world = os.path.join(worlds_dir(), "world_probe")
    os.makedirs(world)
    with open(os.path.join(world, "evil.html"), "w", encoding="utf-8") as handle:
        handle.write("<script>fetch('/')</script>")
    with open(os.path.join(world, "art.svg"), "w", encoding="utf-8") as handle:
        handle.write("<svg xmlns='http://www.w3.org/2000/svg'/>")

    status, headers, _body = _get(server, "/api/worlds/world_probe/file/evil.html")
    assert status == 200
    assert headers.get("Content-Security-Policy") == "sandbox"
    assert headers.get("Content-Disposition", "").startswith("attachment")

    status, headers, _body = _get(server, "/api/worlds/world_probe/file/art.svg")
    assert status == 200
    assert headers.get("Content-Security-Policy") == "sandbox"
    assert "Content-Disposition" not in headers


def test_a_route_for_an_unlisted_world_still_stays_inside_the_library(tmp_path):
    # /migrate may name a folder the library does not list yet, so it skips
    # the existence check, but never the containment check.
    from studio_routes.world_actions import dispatch_world_action_route
    response = dispatch_world_action_route(
        "/api/worlds/../migrate", body={}, worlds_root=str(tmp_path / "worlds"))
    assert response is not None and response.status == 400


def test_the_server_binds_only_a_loopback_interface(monkeypatch):
    import sys
    monkeypatch.setattr(sys, "argv", ["studio.py", "--host", "0.0.0.0"])
    with pytest.raises(SystemExit):
        import runpy
        runpy.run_path(studio.__file__, run_name="__main__")

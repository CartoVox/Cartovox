"""An installed build keeps its code out of sight.

"If anyone has some CS knowledge they can replicate my code from the app's
installation folder." Three measures, each tested here:

* no CartoVox ``.py`` ships -- the app is compiled from a staging copy with
  every docstring removed, checked to differ from the source in nothing else;
* the interface ships comment-stripped and sealed in one ``web.pack``;
* the server hands that interface only to the app's own window.
"""
from __future__ import annotations

import ast
import http.client
import json
import os
import subprocess
import threading
from pathlib import Path

import pytest

from desktop.build.stage_sources import stage, strip_docstrings, verify_stripped
from desktop.build.web_minify import minify_asset, strip_css, strip_html, strip_js
from desktop.build.web_pack import build_pack, packed_names
from world.web_assets import WebAssets, seal, unseal

ROOT = Path(__file__).resolve().parents[1]


# -- docstrings -----------------------------------------------------------

def test_docstrings_go_and_nothing_else_moves():
    source = '''"""Module notes."""
from __future__ import annotations


def f(x):
    """What f does,
    over two lines."""
    return x + 1  # a comment


class C:
    """C's notes."""
    value = "a string that is not a docstring"

    def g(self): """one-liner"""; return 2
'''
    stripped = strip_docstrings(source)
    verify_stripped(source, stripped)
    assert "Module notes" not in stripped and "over two lines" not in stripped
    assert "a string that is not a docstring" in stripped
    assert stripped.count("\n") == source.count("\n")
    namespace = {}
    exec(compile(stripped, "t.py", "exec"), namespace)
    assert namespace["f"](1) == 2 and namespace["C"]().g() == 2
    assert namespace["f"].__doc__ == ""


def test_the_whole_application_stages_cleanly(tmp_path):
    counts = stage(ROOT, tmp_path / "stage")
    assert counts["python_files"] > 250 and counts["docstrings_removed"] > 2000
    staged = tmp_path / "stage"
    assert not (staged / "desktop" / "build").exists()
    # CartoVox 1.0 has no access codes: no code list, no issuer.
    assert not (staged / "desktop" / "delta_access").exists()
    assert not (staged / "desktop" / "usage_report.py").exists()
    # Every module the application imports from the checkout's top level is
    # staged, or the frozen app would start and then fail to generate.
    top_level = {path.stem for path in ROOT.glob("*.py")}
    imported = set()
    for path in staged.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imported.add(node.module.split(".")[0])
    missing = sorted(name for name in imported & top_level if not (staged / f"{name}.py").is_file())
    assert missing == []
    sample = (staged / "world" / "flat_land.py").read_text()
    assert "Two testers asked for the same thing" not in sample
    ast.parse(sample)


# -- the interface ---------------------------------------------------------

def test_the_stripper_keeps_strings_templates_and_regexes():
    js = ("// note\nconst a = 'x // y';\nconst t = `line\n  ${a /* keep? */}\n  // inside`;\n"
          "const r = /a\\/b[/]/g; /* gone */ const d = 4 / 2 / 1;\n")
    out = strip_js(js)
    assert "note" not in out and "gone" not in out
    assert "'x // y'" in out and "`line\n  ${a  }\n  // inside`" in out
    assert "/a\\/b[/]/g" in out and "4 / 2 / 1" in out
    assert strip_css("/* why */\n.a { content: '/* keep */'; }\n") == ".a { content: '/* keep */'; }\n"
    html = strip_html("<!-- plan -->\n<pre>\n  keep  </pre>\n  <p>text</p>\n"
                      "<script>\n  // why\n  run();\n</script>\n")
    assert "plan" not in html and "why" not in html
    assert "<pre>\n  keep  </pre>" in html and "<p>text</p>" in html and "run();" in html


def test_every_stripped_script_still_parses():
    node = subprocess.run(["which", "node"], capture_output=True, text=True).stdout.strip()
    if not node:
        pytest.skip("node is required to parse the scripts")
    import tempfile
    failures = []
    with tempfile.TemporaryDirectory() as folder:
        for relative in packed_names(ROOT / "web"):
            if not relative.endswith(".js"):
                continue
            target = Path(folder) / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(minify_asset(relative, (ROOT / "web" / relative).read_bytes()))
            result = subprocess.run([node, "--check", str(target)], capture_output=True, text=True)
            if result.returncode:
                failures.append(relative)
    assert failures == []


def test_the_pack_holds_the_interface_sealed(tmp_path):
    report = build_pack(ROOT / "web", tmp_path / "web.pack")
    raw = (tmp_path / "web.pack").read_bytes()
    assert b"function" not in raw and b"<html" not in raw
    assert report["files"] == len(packed_names(ROOT / "web")) > 200
    assert "ARCHITECTURE.md" not in packed_names(ROOT / "web")
    assert not any(name.startswith("vendor/") for name in packed_names(ROOT / "web"))
    assert unseal(seal(b"round trip")) == b"round trip"
    assets = WebAssets(str(tmp_path / "no-web-folder"), str(tmp_path / "web.pack"))
    body, etag = assets.read("app.js")
    assert body == minify_asset("app.js", (ROOT / "web" / "app.js").read_bytes())
    assert etag.startswith('"p')
    assert assets.read("../studio.py") is None and assets.read("ARCHITECTURE.md") is None


# -- serving only to the window ---------------------------------------------

@pytest.fixture()
def window_server(monkeypatch, tmp_path):
    import studio
    monkeypatch.setenv("CARTOVOX_WINDOW_KEY", "window-key-123")
    build_pack(ROOT / "web", tmp_path / "web.pack")
    monkeypatch.setattr(studio, "WEB_ASSETS", WebAssets(str(ROOT / "web"), str(tmp_path / "web.pack")))
    server, port = studio.create_server(0, "127.0.0.1")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield port
    server.shutdown()
    server.server_close()


def _get(port, path, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.request("GET", path, headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response, body


def test_a_browser_tab_gets_nothing_and_the_window_gets_the_interface(window_server):
    port = window_server
    response, body = _get(port, "/app.js")
    assert response.status == 403 and b"own window" in body
    response, _ = _get(port, "/")
    assert response.status == 403
    # Native lifecycle probes remain available before the window launches.
    response, _ = _get(port, "/api/health")
    assert response.status == 200
    # The window's first request hands over the key and gets a cookie.
    response, _ = _get(port, "/?cvx-launch=wrong")
    assert response.status == 403
    response, _ = _get(port, "/?cvx-launch=window-key-123")
    assert response.status == 302 and response.getheader("Location") == "/"
    cookie = response.getheader("Set-Cookie")
    assert "cvx_window=window-key-123" in cookie and "HttpOnly" in cookie
    # Strict was withheld when the unlock screen (an HTML string, so another
    # site to the webview) moved to the launch address: every first unlock
    # landed on "runs in its own window".
    assert "SameSite=Lax" in cookie
    response, body = _get(port, "/app.js", {"Cookie": "cvx_window=window-key-123"})
    assert response.status == 200
    assert body == minify_asset("app.js", (ROOT / "web" / "app.js").read_bytes())
    response, body = _get(port, "/", {"X-CartoVox-Window": "window-key-123"})
    assert response.status == 200 and b"__ATLAS_SESSION_TOKEN__" not in body


def test_a_server_started_by_hand_serves_the_source_as_before(monkeypatch):
    import studio
    monkeypatch.delenv("CARTOVOX_WINDOW_KEY", raising=False)
    server, port = studio.create_server(0, "127.0.0.1")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        response, body = _get(port, "/app.js")
        assert response.status == 200
        assert body == (ROOT / "web" / "app.js").read_bytes()
    finally:
        server.shutdown()
        server.server_close()


def test_the_installed_window_has_no_web_inspector():
    launcher = (ROOT / "desktop" / "launcher.py").read_text(encoding="utf-8")
    assert 'debug=_debug_enabled() and not getattr(sys, "frozen", False)' in launcher


def test_first_packed_page_reads_only_its_member_and_directory(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import io
    import random
    import zipfile
    from world import web_assets

    large = random.Random(611).randbytes(2 * 1024 * 1024)
    page = b"index" * 20000
    clear = io.BytesIO()
    with zipfile.ZipFile(clear, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("index.html", page)
        archive.writestr("later.bin", large)

    class Counted(io.BytesIO):
        transferred = 0

        def read(self, size=-1):
            data = super().read(size)
            self.transferred += len(data)
            return data

    stream = Counted(seal(clear.getvalue()))
    monkeypatch.setattr(web_assets, "open_shared", lambda path, mode: stream)
    store = WebAssets(".", "example.pack")
    assert store.read("index.html")[0] == page
    assert stream.transferred < len(page) + 4096
    with ThreadPoolExecutor(4) as pool:
        names = ["later.bin", "index.html"] * 4
        results = list(pool.map(store.read, names))
    assert [row[0] for row in results] == [large, page] * 4


def test_an_existing_version_one_pack_still_opens(tmp_path):
    import hashlib
    import io
    import zipfile

    clear = io.BytesIO()
    with zipfile.ZipFile(clear, "w") as archive:
        archive.writestr("index.html", b"old page")
    key = hashlib.sha256(b"CartoVox Delta interface pack, version 1").digest()
    nonce = bytes(range(16))
    body = clear.getvalue()
    mask = hashlib.shake_256(key + nonce).digest(len(body))
    old = b"CVXWEB1\n" + nonce + bytes(a ^ b for a, b in zip(body, mask))
    pack = tmp_path / "web.pack"
    pack.write_bytes(old)
    assert unseal(old) == body
    assert WebAssets(str(tmp_path), str(pack)).read("index.html")[0] == b"old page"

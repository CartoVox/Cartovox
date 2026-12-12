"""Discover history is local, independent of worlds and of the webview profile."""
import json
import subprocess
import sys

from studio_routes import discover
from world import discover_downloads, style_packs

JUNIPER = "style-juniper-ledger"
BELL = "style-sounding-bell"


def test_downloads_are_per_pack_and_recovered_from_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    assert discover.get_discover().body["downloads"] == {}
    first = discover.post_discover_download({"id": JUNIPER, "path": "/ignored"}).body
    assert first["at"] > 0 and first["saved"] is False
    assert discover_downloads.saved_path(JUNIPER) is None
    history = tmp_path / "discover-downloads.json"
    assert json.loads(history.read_text())[JUNIPER] == {"at": first["at"]}
    assert discover.post_discover_download({"id": "six-straits"}).status == 400
    assert discover.post_discover_download({"id": "../file"}).status == 400
    assert discover.get_discover().body["downloads"] == {JUNIPER: first}
    second = discover_downloads.record(BELL)
    again = discover_downloads.record(JUNIPER)
    assert again["at"] >= first["at"]
    assert discover.get_discover().body["downloads"] == {JUNIPER: again, BELL: second}
    fresh = subprocess.check_output([
        sys.executable, "-c", "import json; from studio_routes.discover import get_discover; "
        "print(json.dumps(get_discover().body['downloads']))",
    ], text=True)
    assert json.loads(fresh) == {JUNIPER: again, BELL: second}
    history.write_text("invalid")
    assert discover.get_discover().body["downloads"] == {}


def test_only_apply_changes_the_world_and_undo_restores_its_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    world = str(tmp_path)
    style_packs.apply(world, {"discover_entry": JUNIPER})
    style_packs.preview(world, {"discover_entry": BELL})
    assert style_packs.read(world)["style"]["source"] == f"discover:{JUNIPER}"
    style_packs.apply(world, {"discover_entry": BELL})
    assert style_packs.read(world)["style"]["source"] == f"discover:{BELL}"
    style_packs.undo(world)
    assert style_packs.read(world)["style"]["source"] == f"discover:{JUNIPER}"
    assert discover.get_discover().body["downloads"] == {}


def test_native_save_checks_the_file_and_reveals_only_the_recorded_copy(tmp_path, monkeypatch):
    from desktop import api, downloads
    from world.web_assets import WebAssets

    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    asset = f"assets/discover/{JUNIPER}/{JUNIPER}.cvxstyle"
    data = WebAssets.default().read(asset)[0]
    chosen = tmp_path / "My Juniper (2).cvxstyle"
    assert downloads._discover_receipt(asset, chosen, timeout=0) is None
    chosen.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    assert downloads._discover_receipt(asset, chosen, timeout=0) is None
    assert discover.get_discover().body["downloads"] == {}
    chosen.write_bytes(data)
    receipt = downloads._discover_receipt(asset, chosen, timeout=0)
    assert receipt["id"] == JUNIPER and receipt["saved"]
    assert "path" not in discover.get_discover().body["downloads"][JUNIPER]
    shown = []
    monkeypatch.setattr(api, "_reveal_download", shown.append)
    bridge = api.DesktopApi(None)
    assert not bridge.reveal_discover_download(str(chosen))["ok"]
    assert bridge.reveal_discover_download(JUNIPER)["ok"]
    chosen.unlink()
    assert not bridge.reveal_discover_download(JUNIPER)["ok"]
    assert shown == [chosen]
    assert JUNIPER in discover.get_discover().body["downloads"]


def test_desktop_uses_the_asset_url_even_when_the_save_dialog_renames_it(tmp_path, monkeypatch):
    import threading
    from types import SimpleNamespace

    from desktop import downloads
    from world.web_assets import WebAssets

    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    asset = f"assets/discover/{BELL}/{BELL}.cvxstyle"
    chosen = tmp_path / "Renamed.cvxstyle"
    ready = threading.Event()

    def send(script):
        if "cartovox:discover-downloaded" in script:
            assert BELL in script and str(tmp_path) not in script
            ready.set()

    downloads._destination(SimpleNamespace(run_js=send), str(chosen), False,
                           f"http://127.0.0.1/{asset}?version=1")
    assert not ready.is_set()
    chosen.write_bytes(WebAssets.default().read(asset)[0])
    assert ready.wait(5)
    assert discover_downloads.saved_path(BELL) == chosen

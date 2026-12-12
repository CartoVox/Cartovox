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

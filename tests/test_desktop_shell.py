"""The desktop shell: menu bar, opened project files, second launches and
the offer to reopen a world after CartoVox closed without being quit."""

import json
import os
import re
import shutil
import subprocess
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from desktop import app_menu
from desktop.shell import (
    HANDOFF_STALE_SECONDS, OPENED_FILES_DIR_ENV, Handoff, OpenedFiles, RunRecord,
    project_paths,
)

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def test_a_run_that_never_finished_is_reported_once_at_the_next_launch(tmp_path):
    record = RunRecord(tmp_path)
    assert record.begin("0.9.17") is None
    record.note({"id": "aldermere_1", "name": "Aldermere"}, "Building a world (62% · Rivers)")
    # The process dies here: no finish().
    again = RunRecord(tmp_path)
    previous = again.begin("0.9.17")
    assert previous["world"] == {"id": "aldermere_1", "name": "Aldermere"}
    assert previous["work"] == "Building a world (62% · Rivers)"
    again.finish()
    # A run that closed by its own hand leaves nothing to offer.
    assert RunRecord(tmp_path).begin("0.9.17") is None


def test_the_run_record_keeps_only_short_text(tmp_path):
    record = RunRecord(tmp_path)
    record.begin()
    record.note({"id": "w" * 500, "name": "n\n" * 200}, "x" * 900)
    saved = json.loads((tmp_path / "last-run.json").read_text(encoding="utf-8"))
    assert len(saved["world"]["id"]) == 120 and len(saved["world"]["name"]) <= 120
    assert "\n" not in saved["world"]["name"] and len(saved["work"]) == 160
    record.note(None, "")
    assert json.loads((tmp_path / "last-run.json").read_text())["world"] is None


def test_only_existing_project_files_are_taken_from_a_launch(tmp_path):
    project = tmp_path / "Aldermere.cartovox"
    project.write_bytes(b"PK")
    picture = tmp_path / "map.png"
    picture.write_bytes(b"x")
    found = project_paths(["--flag", str(picture), str(project), str(tmp_path / "gone.cartovox"), ""])
    assert found == [project.resolve()]


def test_an_opened_project_is_kept_by_token_and_given_to_the_page_once(tmp_path):
    project = tmp_path / "Aldermere.cartovox"
    project.write_bytes(b"PK..")
    opened = OpenedFiles(tmp_path / "state")
    entry = opened.add(project)
    assert re.fullmatch(r"[0-9a-f]{32}", entry["token"]) and entry["name"] == "Aldermere.cartovox"
    assert entry["kind"] == "project" and entry["bytes"] == 4
    ticket = json.loads((tmp_path / "state" / "opened" / f"{entry['token']}.json").read_text())
    assert ticket == {"path": str(project)}
    assert opened.take() == [entry] and opened.take() == []
    assert opened.add(tmp_path / "map.png") is None
    opened.clear()
    assert not list((tmp_path / "state" / "opened").glob("*.json"))


def test_a_second_launch_hands_its_request_to_the_open_window(tmp_path):
    handoff = Handoff(tmp_path)
    sent = handoff.send([tmp_path / "a.cartovox"])
    old = handoff.send()
    stale = time.time() - HANDOFF_STALE_SECONDS - 10
    os.utime(old, (stale, stale))
    requests = handoff.receive()
    assert [request["paths"] for request in requests] == [[str(tmp_path / "a.cartovox")]]
    assert not sent.exists() and not old.exists()
    assert handoff.receive() == []


def test_the_window_answers_a_second_launch_and_the_launch_then_quits(tmp_path):
    from desktop.launcher import _hand_over
    session = SimpleNamespace(app_data_dir=tmp_path, owner_pid=lambda: None)
    answered = []
    handoff = Handoff(tmp_path)
    handoff.watch(answered.append, interval=0.02)
    try:
        assert _hand_over(session, [tmp_path / "x.cartovox"], wait=3.0) is True
    finally:
        handoff.stop()
    assert answered and answered[0]["paths"] == [str(tmp_path / "x.cartovox")]
    # Nobody answering: the launch says CartoVox is open instead of hanging.
    assert _hand_over(session, [], wait=0.1) is False
    assert not list((tmp_path / "handoff").glob("*.json"))


class ShellWindow:
    def __init__(self):
        self.scripts, self.calls = [], []
        self.on_top = False
        self.uid = "main"

    def run_js(self, script):
        self.scripts.append(script)

    def restore(self):
        self.calls.append("restore")

    def show(self):
        self.calls.append("show")


def make_shell(tmp_path):
    from desktop.api import DesktopApi
    from desktop.launcher import DesktopShell
    session = SimpleNamespace(app_data_dir=tmp_path / "state", log_path=tmp_path / "log",
                              url="http://127.0.0.1:1", active_jobs=lambda: [])
    api = DesktopApi(session, path_opener=lambda _path: None,
                     url_opener=lambda _url: True)
    window = ShellWindow()
    return DesktopShell(window, session, api, platform="win32"), window, api


def test_menu_choices_reach_the_page_or_the_shell(tmp_path):
    shell, window, api = make_shell(tmp_path)
    shell.dispatch("page:act:import")
    assert window.scripts == ['globalThis.CartoVoxDesktopShell?.run("act:import")']
    opened = []
    api._path_opener = opened.append
    shell.dispatch("shell:worlds-folder")
    assert opened and opened[0].name == "worlds"


def test_a_second_launch_brings_the_window_forward_with_its_project(tmp_path):
    shell, window, api = make_shell(tmp_path)
    project = tmp_path / "Aldermere.cartovox"
    project.write_bytes(b"PK")
    shell.answer({"paths": [str(project), str(tmp_path / "notes.txt")]})
    assert window.calls == ["show"]  # restored only when it was minimized
    assert window.scripts == ["window.dispatchEvent(new Event('cartovox:desktop-open'))"]
    files = api.take_opened_files()["files"]
    assert [row["name"] for row in files] == ["Aldermere.cartovox"]
    shell.minimized = True
    shell.answer({"paths": []})
    assert window.calls[-2:] == ["restore", "show"]


def test_the_page_tells_the_shell_its_world_and_the_menu_its_words(tmp_path):
    shell, _window, api = make_shell(tmp_path)
    noted, updates = [], []
    api._session.run_record = SimpleNamespace(note=lambda world, work: noted.append((world, work)))
    api._shell_update = updates.append
    api.sync_shell({"world": {"id": "w1", "name": "Aldermere"}, "work": "Building",
                    "recent": [{"id": "w1", "name": "Aldermere"}, {"name": "no id"}],
                    "labels": {"File": "Datei", "Not a label": "x"}})
    assert noted == [({"id": "w1", "name": "Aldermere"}, "Building")]
    assert updates == [{"labels": {"File": "Datei"}, "recent": [{"id": "w1", "name": "Aldermere"}]}]


def test_the_recovery_offer_is_given_once(tmp_path):
    _shell, _window, api = make_shell(tmp_path)
    api._session.previous_run = {"world": {"id": "w1", "name": "Aldermere"}, "work": "Building",
                                 "started": "2026-11-11T09:00:00+00:00"}
    first = api.take_recovery()["recovery"]
    assert first["world"]["name"] == "Aldermere" and first["work"] == "Building"
    assert api.take_recovery()["recovery"] is None


def test_every_menu_item_is_wired_to_something_that_exists():
    command_source = (ROOT / "web" / "atlas-command.js").read_text(encoding="utf-8")
    shell_source = (ROOT / "web" / "desktop-shell.js").read_text(encoding="utf-8")
    launcher_source = (ROOT / "desktop" / "launcher.py").read_text(encoding="utf-8")
    for _title, items in app_menu.MENU:
        for entry in items:
            if entry is None or entry["action"] in ("services", app_menu.RECENT):
                continue
            action = entry["action"]
            if action.startswith("page:menu:"):
                name = action[len("page:"):]
                assert (f"'{name}'" in shell_source
                        or name.startswith("menu:workspace:")), action
            elif action.startswith("page:"):
                assert f"id: '{action[5:]}'" in command_source, action
            elif action.startswith("shell:"):
                assert f'"{action}"' in launcher_source, action
            else:
                assert action.startswith("sel:") and action.endswith(":"), action
    # Every label is offered for translation, and every one is in the catalogue.
    catalogue = json.loads((ROOT / "web" / "locales" / "de.json").read_text(encoding="utf-8"))
    missing = [label for label in app_menu.labels() if label not in catalogue["messages"]]
    assert missing == []


def test_zoom_steps_like_a_browser():
    assert app_menu.next_zoom(1.0, 1) == 1.1 and app_menu.next_zoom(1.0, -1) == 0.9
    assert app_menu.next_zoom(2.0, 1) == 2.0 and app_menu.next_zoom(0.67, -1) == 0.67
    assert app_menu.next_zoom(1.5, 0) == 1.0
    assert app_menu.supported("darwin") and not app_menu.supported("win32")


def test_an_opened_project_is_imported_by_its_token_and_only_once(tmp_path, monkeypatch):
    from studio_routes import actions
    imported = []
    monkeypatch.setattr(actions, "import_project_backup_upload",
                        lambda path, root: imported.append((path, root)) or
                        actions.JsonResponse({"world_id": "w1"}, 201))
    context = {"worlds_root": lambda: str(tmp_path / "worlds")}
    monkeypatch.delenv(OPENED_FILES_DIR_ENV, raising=False)
    assert actions.post_project_backup_import_opened({"token": "0" * 32}, {}, context).status == 404
    assert actions.OPENED_FILES_DIR_ENV == OPENED_FILES_DIR_ENV

    project = tmp_path / "Aldermere.cartovox"
    project.write_bytes(b"PK")
    entry = OpenedFiles(tmp_path / "state").add(project)
    monkeypatch.setenv(OPENED_FILES_DIR_ENV, str(tmp_path / "state" / "opened"))
    for bad in ("../../etc/passwd", "ABC", ""):
        assert actions.post_project_backup_import_opened({"token": bad}, {}, context).status == 404
    answer = actions.post_project_backup_import_opened({"token": entry["token"]}, {}, context)
    assert answer.status == 201 and imported == [(str(project), str(tmp_path / "worlds"))]
    again = actions.post_project_backup_import_opened({"token": entry["token"]}, {}, context)
    assert again.status == 404 and len(imported) == 1


def _node(script):
    module = (ROOT / "web" / "desktop-shell.js").as_posix()
    source = textwrap.dedent(f"""
        const shell = require({json.dumps(module)});
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_drop_is_read_as_a_project_a_map_or_neither():
    result = _node("""
      const named = (...names) => names.map(name => ({ name }));
      return [
        shell.classify(named('Aldermere.cartovox', 'map.png')),
        shell.classify(named('coast.PNG', 'relief.psd', 'rivers.geojson', 'shore.svg')),
        shell.classify(named('notes.docx')),
        shell.classify([]),
      ];
    """)
    assert result == ["project", "map", None, None]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_open_recent_menu_lists_worlds_that_open_newest_first():
    result = _node("""
      return shell.recentWorlds([
        { id: 'old', name: 'Old', updated_at: 1 },
        { id: 'new', name: 'New', updated_at: 9 },
        { id: 'busy', name: 'Busy', updated_at: 10, project_status: 'generating' },
        { id: 'kept', name: 'Kept', updated_at: 11, archived: true },
        { id: 'made', created_at: 5 },
      ]);
    """)
    assert result == [{"id": "new", "name": "New"}, {"id": "made", "name": "made"},
                      {"id": "old", "name": "Old"}]

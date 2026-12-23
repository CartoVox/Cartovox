"""Where the desktop window's downloads go (desktop/downloads.py).

Settings › Data & privacy › Where downloads go: asked each time, in a
dialog that opens in the last folder the author saved to, or saved straight
into one folder they chose, never over a file already there; the page is
told where each one went. These drive the pure helpers and the Windows and
Qt handlers with the fakes of tests/test_desktop_downloads.py; the Mac's
panel was driven for real during the fix.
"""
import json
import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from desktop import downloads
from desktop.api import DesktopApi
from desktop.downloads import SavePlan, edge_download_starting, qt_download_requested
from tests.test_desktop_api import make_session
from tests.test_desktop_shell import NODE, _node
from tests.test_desktop_downloads import (
    FOLDER, WINFORMS, FakeDownloadRequest, FakeFileDialog, FakeSaveFileDialog, _edge_args,
)

ROOT = Path(__file__).resolve().parents[1]


def test_a_name_already_in_the_folder_gets_a_number_never_an_overwrite(tmp_path):
    folder = str(tmp_path)
    assert downloads.unique_path(folder, "Disc plate.png") == os.path.join(folder, "Disc plate.png")
    (tmp_path / "Disc plate.png").write_bytes(b"kept")
    (tmp_path / "Disc plate (2).png").write_bytes(b"kept")
    assert downloads.unique_path(folder, "Disc plate.png") == os.path.join(folder, "Disc plate (3).png")
    # A path already promised to a download still being written is taken too.
    taken = {os.path.join(folder, "Disc plate (3).png")}
    assert downloads.unique_path(folder, "Disc plate.png", taken) == os.path.join(folder, "Disc plate (4).png")
    # A name with no extension keeps its number whole.
    (tmp_path / "Map v1.5").write_bytes(b"kept")
    assert downloads.unique_path(folder, "Map v1.5") == os.path.join(folder, "Map v1.5 (2)")
    (tmp_path / "Pack.atlas-scene").write_bytes(b"kept")
    assert downloads.unique_path(folder, "Pack.atlas-scene") == os.path.join(folder, "Pack (2).atlas-scene")


def test_the_choice_is_kept_in_the_state_folder_and_a_damaged_one_asks(tmp_path):
    assert downloads.read_choice(tmp_path) == downloads.DownloadChoice()
    choice = downloads.DownloadChoice(downloads.FOLDER, str(tmp_path / "maps"), str(tmp_path / "last"))
    downloads.write_choice(tmp_path, choice)
    assert downloads.read_choice(tmp_path) == choice
    (tmp_path / downloads.PREFERENCES_FILENAME).write_text("{not json", encoding="utf-8")
    assert downloads.read_choice(tmp_path).mode == downloads.ASK
    # Saving into a folder with no folder named asks.
    (tmp_path / downloads.PREFERENCES_FILENAME).write_text('{"mode": "folder", "folder": ""}', encoding="utf-8")
    assert downloads.read_choice(tmp_path).mode == downloads.ASK
    assert downloads.read_choice(None) == downloads.DownloadChoice()


def test_destinations_save_into_the_folder_or_ask_from_the_last_one(tmp_path):
    state, maps, last = tmp_path / "state", tmp_path / "maps", tmp_path / "last"
    maps.mkdir()
    last.mkdir()
    places = downloads.Destinations(state)
    plan = SavePlan("Disc plate.png", "png")
    # Asking: no automatic path; the dialog opens where it always did
    # until the author has saved somewhere.
    assert places.automatic(plan) is None
    assert places.start_folder(FOLDER) == FOLDER
    places.chosen(str(last / "Disc plate.png"))
    assert places.start_folder(FOLDER) == str(last)
    assert downloads.read_choice(state).last_folder == str(last)
    # Always this folder: two downloads of one name never share a path.
    downloads.write_choice(state, downloads.DownloadChoice(downloads.FOLDER, str(maps), str(last)))
    first, second = places.automatic(plan), places.automatic(plan)
    assert first == str(maps / "Disc plate.png") and second == str(maps / "Disc plate (2).png")
    # A folder that has gone is asked about, starting in the last folder.
    maps.rmdir()
    assert places.automatic(plan) is None
    last.rmdir()
    assert places.start_folder(FOLDER) == FOLDER
    # Without a state folder nothing is remembered.
    downloads.Destinations().chosen(str(tmp_path / "x.png"))
    assert downloads.Destinations().start_folder("d") == "d"


def test_the_page_is_told_the_name_and_folder_in_one_safe_event():
    script = downloads.saved_script(os.path.join(FOLDER, 'Ash "Reach" <b>.png'), True)
    assert script.startswith('window.dispatchEvent(new CustomEvent("cartovox:download-saved", {detail: ')
    detail = script[script.index("{detail: ") + len("{detail: "):script.rindex("}))")]
    assert json.loads(detail) == {"name": 'Ash "Reach" <b>.png', "folder": FOLDER, "automatic": True}


def test_the_page_is_told_off_the_ui_thread():
    ran = []
    done = threading.Event()

    def run_js(script):
        ran.append((threading.current_thread().name, script))
        done.set()

    downloads.tell_page(SimpleNamespace(run_js=run_js), os.path.join(FOLDER, "a.png"), False)
    assert done.wait(5)
    assert ran[0][0] == "cartovox-download-saved" and "a.png" in ran[0][1]
    downloads.tell_page(SimpleNamespace(), "x", False)  # no window: nothing to tell
    downloads.tell_page(None, "x", False)


@pytest.fixture
def told(monkeypatch):
    calls = []
    monkeypatch.setattr(downloads, "tell_page", lambda window, path, automatic: calls.append((path, automatic)))
    return calls


def test_webview2_saves_into_the_chosen_folder_without_a_dialog(tmp_path, told):
    maps = tmp_path / "maps"
    maps.mkdir()
    (maps / "Disc plate.png").write_bytes(b"kept")
    places = downloads.Destinations(tmp_path / "state")
    downloads.write_choice(places.state_folder, downloads.DownloadChoice(downloads.FOLDER, str(maps)))
    FakeSaveFileDialog.answer, FakeSaveFileDialog.shown = "unused", []
    args = _edge_args(os.path.join(FOLDER, "Disc plate.png"), "image/png")
    edge_download_starting(SimpleNamespace(form=None), None, args, winforms=WINFORMS, destinations=places)
    assert FakeSaveFileDialog.shown == [] and args.Cancel is False
    assert args.ResultFilePath == str(maps / "Disc plate (2).png")
    assert told == [(str(maps / "Disc plate (2).png"), True)]


def test_webview2_asks_from_the_last_folder_and_remembers_the_new_one(tmp_path, told):
    last, other = tmp_path / "last", tmp_path / "other"
    last.mkdir()
    other.mkdir()
    places = downloads.Destinations(tmp_path / "state")
    places.chosen(str(last / "earlier.png"))
    FakeSaveFileDialog.answer, FakeSaveFileDialog.shown = "Disc plate.png", []
    args = _edge_args(os.path.join(FOLDER, "Disc plate.png"), "image/png")
    edge_download_starting(SimpleNamespace(form=None), None, args, winforms=WINFORMS, destinations=places)
    assert FakeSaveFileDialog.shown[0].InitialDirectory == str(last)
    assert args.ResultFilePath == str(last / "Disc plate.png")
    assert told == [(str(last / "Disc plate.png"), False)]
    places.chosen(str(other / "Disc plate.png"))
    assert downloads.read_choice(places.state_folder).last_folder == str(other)


def test_qt_saves_into_the_chosen_folder_or_asks_from_the_last_one(tmp_path, told):
    maps, last = tmp_path / "maps", tmp_path / "last"
    maps.mkdir()
    last.mkdir()
    places = downloads.Destinations(tmp_path / "state")
    places.chosen(str(last / "earlier.png"))
    FakeFileDialog.answer, FakeFileDialog.made = "Disc plate.png", []
    download = FakeDownloadRequest("Disc plate.png", "image/png", "http://127.0.0.1:1/api/plate")
    qt_download_requested(SimpleNamespace(), download, file_dialog=FakeFileDialog, destinations=places)
    assert FakeFileDialog.made[0].start == str(last / "Disc plate.png")
    assert (download.state, download.directory) == ("accepted", str(last))
    downloads.write_choice(places.state_folder, downloads.DownloadChoice(downloads.FOLDER, str(maps), str(last)))
    FakeFileDialog.made = []
    download = FakeDownloadRequest("Disc plate.png", "image/png", "http://127.0.0.1:1/api/plate")
    qt_download_requested(SimpleNamespace(), download, file_dialog=FakeFileDialog, destinations=places)
    assert FakeFileDialog.made == []
    assert (download.state, download.directory, download.file_name) == ("accepted", str(maps), "Disc plate.png")
    assert told == [(str(last / "Disc plate.png"), False), (str(maps / "Disc plate.png"), True)]


def test_install_keeps_the_choice_in_the_state_folder_it_is_given(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "_destinations", downloads.Destinations())
    downloads.install(SimpleNamespace(initialize=lambda gui=None: None), tmp_path)
    assert downloads._destinations.state_folder == tmp_path


class FakeDefaults:
    """NSUserDefaults: what the app has saved."""

    def __init__(self, **saved):
        self.saved = dict(saved)

    def objectForKey_(self, key):
        return self.saved.get(key)

    def setBool_forKey_(self, value, key):
        self.saved[key] = bool(value)


def test_the_mac_save_panel_opens_expanded_until_the_author_collapses_it():
    # Before: the owner's app had saved no save-panel state, so every panel
    # opened collapsed on "Where: Downloads".
    fresh = FakeDefaults(NSNavLastUserSetHideExtensionButtonState=0)
    assert downloads.expand_save_panels(fresh) == list(downloads.EXPANDED_SAVE_PANEL)
    assert all(fresh.saved[key] is True for key in downloads.EXPANDED_SAVE_PANEL)
    # An author who collapsed the panel keeps it collapsed.
    collapsed = FakeDefaults(**{key: False for key in downloads.EXPANDED_SAVE_PANEL})
    assert downloads.expand_save_panels(collapsed) == []
    assert not any(collapsed.saved.values())
    source = (ROOT / "desktop" / "downloads.py").read_text(encoding="utf-8")
    assert "expand_save_panels(Foundation.NSUserDefaults.standardUserDefaults())" in source


# ---- the bridge Settings uses -------------------------------------------------

def test_the_bridge_reads_sets_and_chooses_where_downloads_go(tmp_path):
    maps = tmp_path / "maps"
    maps.mkdir()
    picked = []
    api = DesktopApi(make_session(tmp_path), folder_picker=lambda: picked[-1] if picked else None)
    assert api.download_settings() == {"ok": True, "mode": "ask", "folder": "", "folder_exists": False}
    # Saving into a folder starts by choosing one.
    assert api.set_download_mode("folder")["needs_folder"] is True
    cancelled = api.choose_download_folder()
    assert cancelled["ok"] is False and cancelled["cancelled"] is True and cancelled["mode"] == "ask"
    picked.append(maps)
    assert api.choose_download_folder() == {"ok": True, "mode": "folder", "folder": str(maps),
                                            "folder_exists": True}
    assert api.set_download_mode("ask")["mode"] == "ask"
    # The folder is kept for when the author turns it back on.
    assert api.set_download_mode("folder") == {"ok": True, "mode": "folder", "folder": str(maps),
                                               "folder_exists": True}
    assert api.set_download_mode("elsewhere") == {"ok": False, "error": "Unknown download choice."}
    picked.append(tmp_path / "missing")
    assert api.choose_download_folder() == {"ok": False, "error": "Choose a folder that exists."}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_settings_choose_a_folder_and_each_save_says_where_it_went():
    result = _node("""
      const listeners = {}, boxListeners = {}, notices = [], calls = [];
      const node = () => ({ hidden: true, textContent: '' });
      const radios = ['ask', 'folder'].map(value => ({ value, checked: false }));
      radios.forEach(radio => { radio.closest = () => radio; });
      const box = { hidden: true, dataset: {}, querySelectorAll: () => radios,
        addEventListener: (type, fn) => { boxListeners[type] = fn; } };
      const nodes = { 'settings-downloads': box, 'settings-downloads-folder-row': node(),
        'settings-downloads-folder': node(), 'settings-downloads-status': node() };
      const win = { setInterval: () => 0, clearInterval() {}, setTimeout: fn => fn(), clearTimeout() {},
        addEventListener: (type, fn) => { listeners[type] = fn; }, removeEventListener() {},
        AtlasInteractionState: { notify: (doc, notice) => notices.push(notice) } };
      const doc = { getElementById: id => nodes[id] || null, body: null, addEventListener() {} };
      let saved = { mode: 'ask', folder: '' };
      const answers = {
        download_settings: () => ({ ok: true, ...saved, folder_exists: Boolean(saved.folder) }),
        set_download_mode: mode => (mode === 'folder' && !saved.folder
          ? { ok: false, needs_folder: true, ...saved } : (saved = { ...saved, mode }, { ok: true, ...saved })),
        choose_download_folder: () => (saved = { mode: 'folder', folder: '/Maps' },
          { ok: true, ...saved, folder_exists: true }),
      };
      const call = (name, arg) => { calls.push(name); return Promise.resolve(answers[name]?.(arg) || {}); };
      shell.create({ document: doc, window: win, call }).start();
      const tick = () => new Promise(resolve => setImmediate(resolve));
      return tick().then(async () => {
        const shown = { hidden: box.hidden, ask: radios[0].checked };
        // Choosing "Always save to this folder" with none chosen asks for one.
        radios[1].checked = true;
        await boxListeners.change({ target: radios[1] });
        listeners['cartovox:download-saved']({ detail: { name: 'Disc plate.png', folder: '/Maps' } });
        return { shown, calls: calls.filter(name => name.includes('download')),
          folder: nodes['settings-downloads-folder'].textContent,
          row: nodes['settings-downloads-folder-row'].hidden, checked: radios.map(r => r.checked), notices };
      });
    """)
    assert result["shown"] == {"hidden": False, "ask": True}
    assert result["calls"] == ["download_settings", "set_download_mode", "choose_download_folder"]
    assert result["folder"] == "/Maps" and result["row"] is False and result["checked"] == [False, True]
    assert result["notices"] == [{"kind": "completed", "saveKey": "downloads:/Maps",
                                  "title": "Saved Disc plate.png", "detail": "In /Maps"}]

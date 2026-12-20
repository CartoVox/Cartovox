import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

from desktop.api import DesktopApi


def make_session(root: Path):
    state = root / "state"
    log_path = state / "logs" / "cartovox.log"
    log_path.parent.mkdir(parents=True)
    return SimpleNamespace(
        app_data_dir=state,
        log_path=log_path,
        url="http://127.0.0.1:1",
        active_jobs=lambda: [],
    )


def test_app_info_describes_local_library_without_reading_world_contents(
    tmp_path, monkeypatch
):
    data = tmp_path / "data"
    worlds = data / "worlds"
    (worlds / "world_one").mkdir(parents=True)
    (worlds / "world_two").mkdir()
    (worlds / ".trash").mkdir()
    monkeypatch.setattr("desktop.api.data_root", lambda: data)
    monkeypatch.setattr("desktop.api.worlds_root", lambda: worlds)

    api = DesktopApi(make_session(tmp_path), path_opener=lambda _path: None)
    info = api.get_app_info()

    assert info["ok"] is True
    assert info["world_count"] == 2
    assert info["data_path"] == str(data)
    assert info["worlds_path"] == str(worlds)
    assert info["disk_free_bytes"] > 0
    assert info["disk_total_bytes"] >= info["disk_free_bytes"]
    assert "version" in info


def test_folder_bridge_is_allowlisted(tmp_path, monkeypatch):
    data = tmp_path / "data"
    worlds = data / "worlds"
    opened = []
    monkeypatch.setattr("desktop.api.data_root", lambda: data)
    monkeypatch.setattr("desktop.api.worlds_root", lambda: worlds)
    api = DesktopApi(make_session(tmp_path), path_opener=opened.append)

    assert api.open_folder("worlds")["ok"] is True
    assert opened == [worlds]
    assert worlds.is_dir()
    assert api.open_folder("../../outside")["ok"] is False
    assert opened == [worlds]


def test_show_folder_opens_one_world_folder_and_nothing_else(tmp_path, monkeypatch):
    worlds = tmp_path / "data" / "worlds"
    (worlds / "dhurrond-1a2b3c4d").mkdir(parents=True)
    opened = []
    monkeypatch.setattr("desktop.api.worlds_root", lambda: worlds)
    api = DesktopApi(make_session(tmp_path), path_opener=opened.append)

    result = api.open_world_folder("dhurrond-1a2b3c4d")
    assert result["ok"] is True
    assert opened == [Path(result["path"])]
    assert opened[0].resolve() == (worlds / "dhurrond-1a2b3c4d").resolve()
    # Only an id crosses the bridge; a path, a missing world or a parent are refused.
    for bad in ("../outside", "/etc", "missing-00000000", ".."):
        assert api.open_world_folder(bad)["ok"] is False
    assert len(opened) == 1


def test_installed_app_can_change_library_without_deleting_the_old_one(
    tmp_path, monkeypatch
):
    current = tmp_path / "current"
    selected = tmp_path / "selected"
    world = current / "worlds" / "world_one"
    world.mkdir(parents=True)
    (world / "summary.json").write_text("{}", encoding="utf-8")
    active = {"root": current}
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr("desktop.api.data_root", lambda: active["root"])
    monkeypatch.setattr(
        "desktop.api.worlds_root", lambda: active["root"] / "worlds")

    def change(target, *, copy_worlds):
        assert copy_worlds is True
        target = Path(target)
        (target / "worlds" / "world_one").mkdir(parents=True)
        (target / "worlds" / "world_one" / "summary.json").write_text("{}")
        active["root"] = target
        return {"changed": True, "data_root": str(target),
                "copied_worlds": 1, "old_data_retained": True}

    monkeypatch.setattr("desktop.api.set_data_root_preference", change)
    api = DesktopApi(
        make_session(tmp_path), path_opener=lambda _path: None,
        folder_picker=lambda: selected)

    result = api.change_data_folder()

    assert result["ok"] is True
    assert result["copied_worlds"] == 1
    assert result["app_info"]["data_path"] == str(selected)
    assert (world / "summary.json").is_file()


def test_library_change_waits_for_active_world_work(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    session = make_session(tmp_path)
    session.active_jobs = lambda: [{"world_id": "world_busy"}]
    picked = []
    api = DesktopApi(
        session, path_opener=lambda _path: None,
        folder_picker=lambda: picked.append(True) or tmp_path / "new")

    result = api.change_data_folder()

    assert result["ok"] is False
    assert "still running" in result["error"]
    assert picked == []


def test_diagnostics_redact_paths_and_exclude_personal_worlds(tmp_path, monkeypatch, caplog):
    data = tmp_path / "private-data"
    worlds = data / "worlds"
    private_world = worlds / "world_secret"
    private_world.mkdir(parents=True)
    (private_world / "private-lore.md").write_text("my private canon")
    cache = private_world / "projection_sources"
    cache.mkdir()
    (cache / "01_relief@2x.png").write_bytes(b"display-cache")
    (cache / "01_relief@2x.png.cache.json").write_text(
        "{}", encoding="utf-8")
    session = make_session(tmp_path)
    session.log_path.write_text(
        f"Opened {private_world}\nHome is {Path.home()}\n", encoding="utf-8"
    )
    opened = []
    monkeypatch.setattr("desktop.api.data_root", lambda: data)
    monkeypatch.setattr("desktop.api.worlds_root", lambda: worlds)
    api = DesktopApi(session, path_opener=opened.append)
    monkeypatch.setattr(
        api,
        "_server_snapshot",
        lambda: {"reachable": True, "active_job_count": 0, "safe_to_close": True},
    )

    api._system_profile = SimpleNamespace(snapshot=lambda: {
        "platform": "linux", "gpus": [{"vendor": "NVIDIA", "device": str(Path.home() / "driver")}],
    })
    with caplog.at_level("INFO"):
        api.record_webgl("opened", "ring", {"renderer": "llvmpipe\nMesa",
                                           "vendor": "Mesa", "version": "WebGL 2.0"})
        api.record_webgl("opened", "city", {"renderer": "secondary device"})
        api.record_webgl("lost", "city")
        api.record_webgl("restored", "city")
    assert "WebGL opened: view=ring renderer=llvmpipe Mesa vendor=Mesa version=WebGL 2.0" in caplog.text
    assert "secondary device" not in caplog.text
    assert "WebGL context lost: view=city" in caplog.text
    assert "WebGL context restored: view=city" in caplog.text

    result = api.create_diagnostics_bundle()

    assert result["ok"] is True
    bundle = Path(result["path"])
    assert bundle.is_file()
    assert opened == [bundle.parent]
    with zipfile.ZipFile(bundle) as archive:
        report = json.loads(archive.read("diagnostics.json"))
        assert report["webgl"] == {
            "first_view": {"view": "ring", "renderer": "llvmpipe Mesa",
                           "vendor": "Mesa", "version": "WebGL 2.0"},
            "context_losses": 1, "context_restorations": 1,
        }
        assert report["system_profile"]["gpus"][0]["device"] == "<HOME>/driver"
        assert report["system_profile"]["webgl"] == report["webgl"]["first_view"]
        assert report["recommended_settings"] == [
            {"setting": "mapDetail", "value": "original", "rule": "x3-software-webgl"},
        ]
        assert set(archive.namelist()) == {
            "README.txt",
            "diagnostics.json",
            "logs/cartovox.log.txt",
        }
        report = json.loads(archive.read("diagnostics.json"))
        log = archive.read("logs/cartovox.log.txt").decode("utf-8")
    assert report["library"]["world_count"] == 1
    assert report["library"]["display_cache"]["worlds_with_cache"] == 1
    assert report["library"]["display_cache"]["total_bytes"] > 0
    assert report["library"]["display_cache"]["contains_world_content"] is False
    assert "world_secret" not in json.dumps(
        report["library"]["display_cache"], sort_keys=True)
    assert report["privacy"]["world_files_included"] is False
    # App settings and custom themes live in browser storage; this bundle is
    # assembled in Python and never reads it, so a theme cannot reach a support
    # archive. Asserted, not assumed, because the absence is the promise.
    assert report["privacy"]["app_preferences_included"] is False
    assert report["privacy"]["custom_themes_included"] is False
    serialised = json.dumps(report, sort_keys=True)
    for leaked in ("appPreferences", "customThemes", "data-app-theme",
                   "parchment-light", "cartovox-dark", "atlas-dark", "textScale"):
        assert leaked not in serialised, leaked
    assert str(private_world) not in log
    assert str(Path.home()) not in log
    assert "<ATLAS_WORLDS>" in log
    assert "my private canon" not in log

    with_profile = api.create_diagnostics_bundle({
        "surface": "essentials", "focus": "novelist+gm",
        "visibility_overrides": 5, "pins": 2, "first_views": 1,
        "ignored": "my private canon",
    })
    assert with_profile["ok"] is True
    with zipfile.ZipFile(with_profile["path"]) as archive:
        report = json.loads(archive.read("diagnostics.json"))
    assert report["workspace_profile"] == {
        "surface": "essentials", "focus": "novelist+gm",
        "visibility_overrides": 5, "pins": 2, "first_views": 1,
    }
    assert report["privacy"]["workspace_profile_included"] is True
    assert "my private canon" not in json.dumps(report)


def test_dashboard_support_is_native_only_and_first_run_aware():
    root = Path(__file__).resolve().parents[1]
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    # App settings mounts its markup on first open (49e3d7bc).
    settings = (root / "web" / "app-settings.html").read_text(encoding="utf-8")
    app = (root / "web" / "app.js").read_text(encoding="utf-8")
    desktop = (root / "web" / "desktop-integration.js").read_text(
        encoding="utf-8")
    navigation = (root / "web" / "workspace-navigation.js").read_text(
        encoding="utf-8")
    map_catalog_client = (root / "web" / "map-catalog.js").read_text(
        encoding="utf-8")
    cell_inspector = (root / "web" / "cell-inspector.js").read_text(
        encoding="utf-8")
    js = "\n".join((
        app, desktop, navigation, map_catalog_client, cell_inspector))
    map_catalog = (root / "world" / "map_catalog.py").read_text(
        encoding="utf-8")

    assert 'id="desktop-support"' in settings
    assert 'class="manual-limits desktop-support hidden"' in settings
    assert "pywebviewready" in js
    assert "cartovox.desktopWelcomeVersion" in js
    assert "create_diagnostics_bundle" in js
    assert 'id="btn-desktop-updates-discord"' in settings
    assert "open_feedback_page" in js
    assert "CartoVox components are out of sync" in js
    assert "/maps" in js
    assert "data-retry-map-catalog" in js
    assert "cache: 'no-store'" in js
    assert "state.activeWorldId !== worldId" in js
    assert 'id="btn-toggle-world-panel"' in html
    assert "setupWorldPanel()" in js
    assert "WORLD_PANEL_COLLAPSE_KEY" in js
    assert "/rainfall-bands" in map_catalog
    assert "seasonal_temperature" in map_catalog
    assert 'id="btn-desktop-feedback"' in settings
    # CartoVox 1.0 has no Delta tester slot to show.
    assert 'id="desktop-beta-id"' not in settings
    assert "delta_access" not in js


def test_source_bridge_does_not_check_or_install_updates(tmp_path):
    api = DesktopApi(make_session(tmp_path), path_opener=lambda _path: None)
    assert api.update_status() == {"available": False}
    for action in ("check", "download", "restart", "notes", "reveal", "skip", "unskip"):
        assert api.update_action(action) == {"available": False}
    assert not (tmp_path / "updates").exists()


def test_feedback_bridge_opens_only_the_fixed_support_server(tmp_path):
    opened = []
    api = DesktopApi(
        make_session(tmp_path),
        path_opener=lambda _path: None,
        url_opener=lambda url: opened.append(url) or True,
    )

    result = api.open_feedback_page()

    assert result["ok"] is True
    assert opened == ["https://discord.gg/Y5aRPkk8g2"]


def test_players_view_opens_only_a_scene_page_on_this_server(tmp_path):
    opened = []
    api = DesktopApi(make_session(tmp_path), path_opener=lambda _path: None,
                     window_opener=lambda url, title: opened.append((url, title)))
    scene = "scene_" + "a" * 32

    assert api.open_players_view(scene, "composition") == {"ok": True}
    assert opened == [(f"http://127.0.0.1:1/scene-player.html?scene={scene}&document=composition",
                       "CartoVox · Scene · Players")]
    # Anything but a scene id and a saved map id is refused before a window opens.
    for bad in [("https://example.com", "composition"), (scene, "../x"), (scene + "&x=1", "composition")]:
        assert api.open_players_view(*bad)["ok"] is False
    assert len(opened) == 1


def test_native_tabletop_opens_a_separate_allowlisted_window(tmp_path):
    from urllib.parse import urlparse, parse_qs
    opened = []
    api = DesktopApi(make_session(tmp_path), window_opener=lambda url, title: opened.append((url, title)))
    scene = 'scene_' + 'a' * 32
    assert api.open_tabletop(scene)['ok']
    assert opened[-1][1] == "CartoVox · Tabletop · GM"
    api.sync_shell({"labels": {"Tabletop · Players": "Table virtuelle · Joueurs"}})
    assert urlparse(opened[-1][0]).path == '/tabletop.html'
    assert parse_qs(urlparse(opened[-1][0]).query)['scene'] == [scene]
    # A scene with no world leaves world_id out rather than sending it empty.
    assert 'world_id=' not in opened[-1][0] and 'channel=' not in opened[-1][0]
    assert api.open_tabletop(scene, 'composition', True)['ok']
    assert opened[-1][1] == 'CartoVox · Table virtuelle · Joueurs'
    assert parse_qs(urlparse(opened[-1][0]).query)['players'] == ['1']
    assert api.open_tabletop()['ok']
    for args in [('https://example.com',), (scene, '../outside'), ('', 'composition', True), (scene, 'composition', 'yes')]:
        assert not api.open_tabletop(*args)['ok']
    assert len(opened) == 3


def test_tabletop_native_window_has_bridge_and_async_save_on_close(tmp_path, monkeypatch):
    from types import SimpleNamespace
    class Event:
        def __init__(self): self.handlers = []
        def __iadd__(self, handler): self.handlers.append(handler); return self
    opened = []
    def create(title, url, **kwargs):
        window = SimpleNamespace(events=SimpleNamespace(closing=Event()))
        opened.append((window, title, url, kwargs)); return window
    monkeypatch.setitem(sys.modules, 'webview', SimpleNamespace(create_window=create))
    api = DesktopApi(make_session(tmp_path))
    assert api.open_tabletop('scene_' + 'a' * 32)['ok']
    window, title, url, options = opened[0]
    assert options['js_api'] is api and window._cartovox_tabletop
    assert len(window.events.closing.handlers) == 1
    assert api.open_tabletop('scene_' + 'a' * 32, players=True)['ok']
    assert opened[1][0]._cartovox_player and not opened[1][0].events.closing.handlers


def test_notes_inbox_native_picker_grants_only_selected_folder(tmp_path,monkeypatch):
    from world import notes_inbox
    data=tmp_path/'data';data.mkdir()
    monkeypatch.setattr(notes_inbox.paths,'data_root',lambda:data)
    selected=tmp_path/'phone';selected.mkdir();(selected/'Capture.md').write_text('A captured note')
    opened=[]
    api=DesktopApi(make_session(tmp_path),folder_picker=lambda:selected,path_opener=opened.append)
    result=api.choose_notes_inbox()
    assert result['ok'] and result['path']==str(selected) and len(result['files'])==1
    assert api.open_folder('inbox')['ok'] and opened==[selected]
    assert api.open_folder(str(selected))['ok'] is False
    cancelled=DesktopApi(make_session(tmp_path/'cancel'),folder_picker=lambda:None).choose_notes_inbox()
    assert cancelled=={'ok':False,'cancelled':True}


def test_the_window_title_stays_plain_cartovox(tmp_path):
    from desktop import launcher

    api = DesktopApi(make_session(tmp_path))
    assert launcher.WINDOW_TITLE == launcher.RELEASE_NAME == f"CartoVox {launcher.RELEASE_NUMBER}"
    assert not hasattr(api, "set_window_title")


def test_the_display_notice_is_given_once_after_the_page_was_reopened(tmp_path):
    import logging
    from desktop.startup_watch import RenderCrashWatch

    api = DesktopApi(make_session(tmp_path), path_opener=lambda _path: None)
    assert api.take_display_notice() == {"ok": True, "notice": None}
    watch = RenderCrashWatch(logging.getLogger("test.render"), soon=lambda _callback: None,
                             safe_graphics=True)
    watch._window = None
    watch.terminated(3, 9)
    api._render_watch = watch
    assert api.take_display_notice()["notice"] == {
        "reason": "killed", "repeated": False, "safe_graphics": True}
    assert api.take_display_notice()["notice"] is None


from app_composition_probe import run_app_section

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from world import paths


class DesktopPathTests(unittest.TestCase):
    def test_source_checkout_keeps_the_existing_local_worlds_folder(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(paths.DATA_DIR_ENV, None)
            with mock.patch.object(sys, "frozen", False, create=True):
                self.assertEqual(paths.data_root(), paths.project_root())
                self.assertEqual(paths.worlds_root(), paths.project_root() / "worlds")

    def test_explicit_data_directory_wins_in_source_and_frozen_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.dict(os.environ, {paths.DATA_DIR_ENV: folder}):
                with mock.patch.object(sys, "frozen", True, create=True):
                    self.assertEqual(paths.data_root(), Path(folder).resolve())

    def test_frozen_app_uses_a_valid_saved_library_preference(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            default = root / "default"
            selected = root / "selected"
            selected.mkdir()
            default.mkdir()
            (default / paths.STORAGE_PREFERENCE_FILENAME).write_text(
                '{"data_root": "' + str(selected) + '"}', encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop(paths.DATA_DIR_ENV, None)
                with mock.patch.object(sys, "frozen", True, create=True), \
                        mock.patch.object(paths, "user_data_root",
                                          return_value=default):
                    self.assertEqual(paths.data_root(), selected.resolve())

    def test_changing_library_copies_worlds_and_keeps_the_old_library(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            current = root / "current"
            selected = root / "selected"
            world = current / "worlds" / "world_one"
            world.mkdir(parents=True)
            (world / "summary.json").write_text("{}", encoding="utf-8")
            default = root / "default"
            with mock.patch.object(paths, "data_root", return_value=current), \
                    mock.patch.object(paths, "user_data_root",
                                      return_value=default):
                result = paths.set_data_root_preference(selected)

            self.assertEqual(result["copied_worlds"], 1)
            self.assertTrue((world / "summary.json").is_file())
            self.assertTrue(
                (selected / "worlds" / "world_one" / "summary.json").is_file())
            preference = json.loads(
                (default / paths.STORAGE_PREFERENCE_FILENAME).read_text(
                    encoding="utf-8"))
            self.assertEqual(preference["data_root"], str(selected.resolve()))
            self.assertTrue(preference["old_data_retained"])

    def test_a_long_library_copy_blocks_no_save_and_settles_what_changed(self):
        """Saves in any world go on while the libraries copy; what they wrote
        (and the notes inbox preference file) arrives in the new folder."""
        import shutil
        import threading
        from world.document_lock import document_lock
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            current, selected, default = root / "current", root / "selected", root / "default"
            for name in ("world_one", "world_two"):
                (current / "worlds" / name).mkdir(parents=True)
                (current / "worlds" / name / "lore.json").write_text("before", encoding="utf-8")
            (current / ".notes-inbox-location.json").write_text('{"path": null}', encoding="utf-8")
            copying, saved = threading.Event(), threading.Event()
            original = shutil.copytree

            def slow(source, *args, **kwargs):
                copying.set()
                self.assertTrue(saved.wait(10))
                return original(source, *args, **kwargs)
            outcome = {}
            with mock.patch.object(paths, "data_root", return_value=current), \
                    mock.patch.object(paths, "user_data_root", return_value=default), \
                    mock.patch.object(paths.shutil, "copytree", slow):
                mover = threading.Thread(target=lambda: outcome.update(paths.set_data_root_preference(selected)))
                mover.start()
                self.assertTrue(copying.wait(10))
                for name in ("world_one", "world_two"):
                    with document_lock(current / "worlds" / name, timeout=.5):
                        (current / "worlds" / name / "lore.json").write_text("after", encoding="utf-8")
                saved.set()
                mover.join(30)
            self.assertEqual(outcome["copied_worlds"], 2)
            for name in ("world_one", "world_two"):
                self.assertEqual((selected / "worlds" / name / "lore.json").read_text(encoding="utf-8"), "after")
            self.assertEqual((selected / ".notes-inbox-location.json").read_text(encoding="utf-8"), '{"path": null}')

    def test_platform_user_data_locations_are_conventional(self):
        home = Path("/Users/example")
        self.assertEqual(
            paths.user_data_root(platform="darwin", environ={}, home=home),
            home / "Library" / "Application Support" / "CartoVox",
        )
        self.assertEqual(
            paths.user_data_root(
                platform="win32",
                environ={"LOCALAPPDATA": r"C:\Users\Example\AppData\Local"},
                home=Path(r"C:\Users\Example"),
            ),
            Path(r"C:\Users\Example\AppData\Local") / "CartoVox",
        )
        self.assertEqual(
            paths.user_data_root(
                platform="linux",
                environ={"XDG_DATA_HOME": "/home/example/.data"},
                home=Path("/home/example"),
            ),
            Path("/home/example/.data/cartovox"),
        )

    def test_frozen_resources_resolve_inside_the_bundle(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(sys, "_MEIPASS", folder, create=True):
                self.assertEqual(paths.resource_path("web"), Path(folder).resolve() / "web")

    def test_desktop_server_requests_loopback_and_accepts_an_ephemeral_port(self):
        import studio

        fake_server = mock.Mock()
        fake_server.server_address = ("127.0.0.1", 43125)
        with mock.patch.object(
            studio, "ThreadingHTTPServer", return_value=fake_server
        ) as constructor:
            server, port = studio.create_server(0)

        constructor.assert_called_once_with(("127.0.0.1", 0), studio.StudioHandler)
        self.assertIs(server, fake_server)
        self.assertEqual(port, 43125)

    def test_source_startup_advertises_the_bound_address_after_host_resolution(self):
        import studio

        server = mock.Mock()
        server.server_address = ("127.0.0.1", 43125)
        server.serve_forever.side_effect = KeyboardInterrupt
        with mock.patch.object(studio, "create_server", return_value=(server, 43125)), \
                mock.patch("builtins.print") as output:
            studio.run_server(port=0, host="localhost")

        output.assert_any_call(" Open your browser at: http://127.0.0.1:43125")
        server.server_close.assert_called_once_with()

    def test_loopback_server_rejects_cross_origin_writes_and_dns_rebinding(self):
        import studio

        token = "test-session-token"

        def handler(headers):
            instance = studio.StudioHandler.__new__(studio.StudioHandler)
            instance.server = SimpleNamespace(
                server_address=("127.0.0.1", 43125),
                atlas_session_token=token,
            )
            instance.headers = headers
            instance.rejection = None
            instance._send_json = lambda body, status=200: setattr(
                instance, "rejection", (body, status)
            )
            return instance

        missing_token = handler({"Host": "127.0.0.1:43125"})
        self.assertFalse(missing_token._authorize_mutation())
        self.assertEqual(missing_token.rejection[1], 403)

        cross_origin = handler({
            "Host": "127.0.0.1:43125",
            "Origin": "https://attacker.example",
            studio.SESSION_HEADER: token,
        })
        self.assertFalse(cross_origin._authorize_mutation())
        self.assertEqual(cross_origin.rejection[1], 403)

        rebound = handler({
            "Host": "attacker.example:43125",
            studio.SESSION_HEADER: token,
        })
        self.assertFalse(rebound._trusted_host())
        self.assertFalse(rebound._authorize_mutation())

        valid = handler({
            "Host": "localhost:43125",
            "Origin": "http://127.0.0.1:43125",
            studio.SESSION_HEADER: token,
        })
        self.assertTrue(valid._authorize_mutation())
        self.assertIsNone(valid.rejection)

    def test_dashboard_contains_session_placeholder_for_runtime_injection(self):
        index = (
            Path(__file__).resolve().parents[1] / "web" / "index.html"
        ).read_text(encoding="utf-8")
        app = (
            Path(__file__).resolve().parents[1] / "web" / "app.js"
        ).read_text(encoding="utf-8")

        self.assertIn(
            'name="atlas-session-token" content="__ATLAS_SESSION_TOKEN__"',
            index,
        )
        self.assertIn("headers.set('X-Atlas-Session'", app)

    def test_world_workspace_sidebar_is_scrollable_and_collapsible(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / 'web' / 'index.html').read_text(encoding='utf-8')
        css = (root / 'web' / 'styles.css').read_text(encoding='utf-8')
        self.assertIn('id="world-context-panel"', html)
        self.assertIn('aria-controls="world-context-panel"', html)
        self.assertIn('.studio-layout.world-panel-collapsed', css)
        self.assertIn('overflow-y: auto', css)
        result = run_app_section('shell', """
          const calls=[];services.workspaceNavigationDomain={setWorldPanelCollapsed:(...args)=>{
            calls.push(args);return 'collapsed';}};
          return {value:section.setWorldPanelCollapsed(true,{persist:false}),calls};
        """)
        self.assertEqual(result, {'value': 'collapsed', 'calls': [[True, {'persist': False}]]})

    def test_json_api_disables_stale_browser_caching(self):
        import studio

        handler = studio.StudioHandler.__new__(studio.StudioHandler)
        with mock.patch.object(handler, "_send_bytes") as send_bytes:
            handler._send_json({"ok": True})

        send_bytes.assert_called_once_with(
            b'{"ok": true}',
            "application/json; charset=utf-8",
            status=200,
            cache_control="no-store",
        )


if __name__ == "__main__":
    unittest.main()

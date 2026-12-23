"""Fixture deletion cannot race a disconnected client's pending publication."""
from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import shutil
import threading

import pytest

from http_request_lifecycle import RequestLifecycle


@contextmanager
def serving(on_request, protocol='HTTP/1.0'):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = protocol

        def do_GET(self):
            on_request(self.path)
            try:
                self.send_response(200)
                self.send_header('Content-Length', '4')
                self.end_headers()
                self.wfile.write(b'done')
            except (BrokenPipeError, ConnectionResetError):
                pass  # The first regression deliberately closes its client.

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    lifecycle = RequestLifecycle().install(server)
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={'poll_interval': 0.01}, daemon=True)
    thread.start()
    try:
        yield server.server_address, lifecycle
    finally:
        server.shutdown()
        with lifecycle.quiesce(timeout=3):
            server.server_close()
        thread.join(timeout=3)
        assert not thread.is_alive()


def disconnected_request(address, path='/read'):
    client = http.client.HTTPConnection(*address, timeout=3)
    client.request('GET', path)
    client.close()


def test_cleanup_waits_for_a_disconnected_read_to_finish_publishing(tmp_path):
    world = tmp_path / 'world'
    arms = world / 'arms'
    arms.mkdir(parents=True)
    started, release, finished, removed = [threading.Event() for _ in range(4)]
    errors = []

    def publish(_path):
        started.set()
        assert release.wait(3)
        (arms / 'late.svg').write_text('<svg/>')
        finished.set()

    with serving(publish) as (address, lifecycle):
        disconnected_request(address)
        assert started.wait(3)

        def cleanup():
            try:
                with lifecycle.quiesce(timeout=3):
                    assert finished.is_set()
                    shutil.rmtree(world)
                removed.set()
            except BaseException as error:
                errors.append(error)

        thread = threading.Thread(target=cleanup)
        thread.start()
        try:
            assert not removed.wait(0.1)
        finally:
            release.set()
        thread.join(timeout=3)
        assert not thread.is_alive()
        assert not errors
        assert removed.is_set() and not world.exists()


def test_new_reads_wait_until_cleanup_finishes_and_resume_after_an_error():
    handled = threading.Event()
    with serving(lambda _path: handled.set()) as (address, lifecycle):
        with pytest.raises(ValueError, match='cleanup failed'):
            with lifecycle.quiesce(timeout=3):
                disconnected_request(address)
                assert not handled.wait(0.1)
                raise ValueError('cleanup failed')
        assert handled.wait(3)


def test_a_drain_timeout_resumes_dispatch_without_removing_data():
    started, release, next_read = [threading.Event() for _ in range(3)]

    def read(path):
        if path == '/slow':
            started.set()
            assert release.wait(3)
        else:
            next_read.set()

    with serving(read) as (address, lifecycle):
        disconnected_request(address, '/slow')
        assert started.wait(3)
        try:
            with pytest.raises(TimeoutError, match='handlers did not finish'):
                with lifecycle.quiesce(timeout=0.05):
                    pytest.fail('Cleanup must not begin while the read is active')
            disconnected_request(address, '/next')
            assert next_read.wait(3)
        finally:
            release.set()


def test_an_idle_connection_does_not_hold_up_cleanup_and_its_late_read_waits_for_it():
    """A browser's spare connection with no request on it is not a read in
    flight; a request sent on it during cleanup waits for cleanup to end."""
    import socket
    import time
    handled = threading.Event()
    with serving(lambda _path: handled.set()) as (address, lifecycle):
        idle = socket.create_connection(address, timeout=3)
        try:
            time.sleep(0.2)  # the server has accepted it and is waiting
            with lifecycle.quiesce(timeout=1):
                idle.sendall(b'GET /late HTTP/1.0\r\n\r\n')
                assert not handled.wait(0.2)
            assert handled.wait(3)
            assert idle.recv(64).startswith(b'HTTP/1.0 200')
        finally:
            idle.close()


def test_an_answered_connection_kept_open_does_not_hold_up_cleanup():
    """HTTP/1.1 keeps the connection of an answered read for the next one: the
    thread waits for a request, so nothing of the world is still being read."""
    import socket
    handled = []
    with serving(handled.append, protocol="HTTP/1.1") as (address, lifecycle):
        kept = socket.create_connection(address, timeout=3)
        try:
            for turn in range(3):
                with lifecycle.quiesce(timeout=1):
                    kept.sendall(b'GET /%d HTTP/1.1\r\nHost: a\r\n\r\n' % turn)
                    kept.settimeout(0.2)
                    with pytest.raises(TimeoutError):
                        kept.recv(1)
                    kept.settimeout(3)
                answer = b''
                while not answer.endswith(b'done'):
                    answer += kept.recv(256)
                assert answer.startswith(b'HTTP/1.1 200') and handled[-1] == f'/{turn}'
            # Two sent together: the second is already in the reader's buffer.
            kept.sendall(b'GET /a HTTP/1.1\r\nHost: a\r\n\r\nGET /b HTTP/1.1\r\nHost: a\r\n\r\n')
            answer = b''
            while answer.count(b'done') < 2:
                answer += kept.recv(256)
            assert handled[-2:] == ['/a', '/b']
        finally:
            kept.close()


def test_recovery_fixture_outlives_browser_diagnostics_and_only_cleans_its_world(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys
    import textwrap

    repo = Path(__file__).resolve().parents[1]
    trial = tmp_path / "test_recovery_order.py"
    trial.write_text(textwrap.dedent("""
        from contextlib import contextmanager
        from types import SimpleNamespace

        import pytest
        from e2e import conftest as harness
        from e2e.conftest import _recovery_world, recovery_page
        from world import manager, trash

        @pytest.fixture
        def isolated_library():
            pass

        @pytest.fixture
        def atlas_server(tmp_path, monkeypatch):
            events = []
            world = tmp_path / "worlds" / "world_recovery_fixture"
            other = world.with_name("unrelated")
            other.mkdir(parents=True)
            entries = [{"world_id": "unrelated", "entry_id": "keep"}]
            removed = harness._remove_fixture_tree

            class Lifecycle:
                @contextmanager
                def quiesce(self):
                    events.append("quiesce")
                    yield

            def build(world_id, *_args):
                assert world_id == world.name
                events.append("build")
                world.mkdir()
                (world / "fixture").write_text("owned world")
                entries.append({"world_id": world_id, "entry_id": "remove"})

            def remove(path):
                assert events[-1] == "quiesce"
                assert path == world
                events.append("remove")
                removed(path)

            monkeypatch.setattr(harness, "_build_saved_fixture", build)
            monkeypatch.setattr(harness, "_remove_fixture_tree", remove)
            monkeypatch.setattr(manager, "rebuild_index", lambda: events.append("index"))
            monkeypatch.setattr(trash, "list_trash", lambda: entries)
            monkeypatch.setattr(trash, "delete_trash_entry", lambda entry: events.append(entry + "-trash"))
            yield SimpleNamespace(data_root=tmp_path, request_lifecycle=Lifecycle(), events=events, world=world)

            assert not world.exists() and other.is_dir()
            assert events == ["quiesce", "index", "build", "browser", "reload", "journey",
                              "capture", "close", "quiesce", "remove", "remove-trash", "index"]

        @pytest.fixture
        def atlas_page(atlas_server):
            assert atlas_server.world.is_dir()
            atlas_server.events.append("browser")
            yield SimpleNamespace(reload=lambda: atlas_server.events.append("reload"))
            # These represent the outer atlas_page's artifact capture and
            # context.close(), both still able to inspect the recovery world.
            assert atlas_server.world.is_dir()
            atlas_server.events.extend(["capture", "close"])

        def test_journey(recovery_page, atlas_server):
            atlas_server.events.append("journey")
    """))
    env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONPATH=os.pathsep.join(
        map(str, (repo, repo / "tests", repo / "tests" / "e2e"))))
    env.pop("PYTEST_ADDOPTS", None)
    env.pop("PYTEST_PLUGINS", None)
    result = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                             str(trial)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr

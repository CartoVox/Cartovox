"""Fixture deletion cannot race a disconnected client's pending publication."""
from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import shutil
import threading

import pytest

from http_request_lifecycle import RequestLifecycle


@contextmanager
def serving(on_request):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            on_request(self.path)
            try:
                self.send_response(200)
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

import logging
import os
import threading

import pytest

from desktop.lifecycle import (
    AlreadyRunningError,
    DesktopSession,
    LOGGER_NAME,
    SingleInstanceLock,
    configure_logging,
)


class FakeServer:
    def __init__(self):
        self.server_address = ("127.0.0.1", 43125)
        self.serving = threading.Event()
        self.stopped = threading.Event()
        self.shutdown_calls = 0
        self.close_calls = 0

    def serve_forever(self, poll_interval=0.5):
        self.serving.set()
        self.stopped.wait(timeout=2)

    def shutdown(self):
        self.shutdown_calls += 1
        self.stopped.set()

    def server_close(self):
        self.close_calls += 1


def test_single_instance_lock_releases_for_next_process(tmp_path):
    path = tmp_path / "atlas.lock"
    first = SingleInstanceLock(path)
    second = SingleInstanceLock(path)

    first.acquire()
    with pytest.raises(AlreadyRunningError):
        second.acquire()

    first.release()
    second.acquire()
    second.release()


def test_desktop_session_owns_server_and_stops_idempotently(tmp_path):
    server = FakeServer()
    session = DesktopSession(
        app_data_dir=tmp_path,
        server_factory=lambda port, host: (server, server.server_address[1]),
        readiness_probe=lambda url: server.serving.is_set(),
        active_work_probe=lambda url: [{"world_id": "world_test"}],
        startup_timeout=1,
    )

    session.start()
    assert session.url == "http://127.0.0.1:43125"
    assert session.running
    assert session.log_path.exists()
    assert session.webview_storage_dir.is_dir()
    assert session.active_jobs() == [{"world_id": "world_test"}]

    session.stop()
    session.stop()
    assert not session.running
    assert server.shutdown_calls == 1
    assert server.close_calls == 1

    # A clean stop also releases the single-instance guard.
    with SingleInstanceLock(tmp_path / "atlas-studio.lock"):
        pass


def test_startup_failure_releases_single_instance_lock(tmp_path):
    def fail_factory(port, host):
        raise RuntimeError("no server")

    session = DesktopSession(
        app_data_dir=tmp_path,
        server_factory=fail_factory,
        readiness_probe=lambda url: False,
    )
    with pytest.raises(RuntimeError, match="no server"):
        session.start()

    with SingleInstanceLock(tmp_path / "atlas-studio.lock"):
        pass


def test_server_that_exits_during_startup_closes_without_shutdown(tmp_path):
    server = FakeServer()
    server.stopped.set()
    session = DesktopSession(
        app_data_dir=tmp_path,
        server_factory=lambda port, host: (server, server.server_address[1]),
        readiness_probe=lambda url: False,
        startup_timeout=0.2,
    )

    with pytest.raises(RuntimeError, match="stopped during startup"):
        session.start()

    assert server.shutdown_calls == 0
    assert server.close_calls == 1
    with SingleInstanceLock(tmp_path / "atlas-studio.lock"):
        pass


def test_frozen_session_keeps_matplotlib_cache_between_launches(
    tmp_path, monkeypatch
):
    server = FakeServer()
    monkeypatch.setattr("desktop.lifecycle.sys.frozen", True, raising=False)
    monkeypatch.delenv("MPLCONFIGDIR", raising=False)
    session = DesktopSession(
        app_data_dir=tmp_path,
        server_factory=lambda port, host: (server, server.server_address[1]),
        readiness_probe=lambda url: server.serving.is_set(),
        startup_timeout=1,
    )

    session.start()
    try:
        assert (tmp_path / "cache" / "matplotlib").is_dir()
        assert os.environ["MPLCONFIGDIR"] == str(
            tmp_path / "cache" / "matplotlib"
        )
    finally:
        session.stop()


def test_configure_logging_does_not_duplicate_same_file_handler(tmp_path):
    logger = logging.getLogger(LOGGER_NAME)
    original_handlers = list(logger.handlers)
    logger.handlers.clear()
    try:
        first = configure_logging(tmp_path)
        second = configure_logging(tmp_path)
        assert first == second
        assert len(logger.handlers) == 1
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.handlers[:] = original_handlers

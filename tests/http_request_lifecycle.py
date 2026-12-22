"""Drain real HTTP handlers before a fixture removes their temporary data."""
from contextlib import contextmanager
import selectors
import sys
import threading
import traceback


class RequestLifecycle:
    def __init__(self):
        self._condition = threading.Condition()
        self._active = 0
        self._paused = False
        self._threads = set()

    def _still_running(self):
        """Where each unfinished handler is, for the drain that gave up."""
        frames = sys._current_frames()
        return "".join(f"\n--- handler {ident}\n" + "".join(traceback.format_stack(frames[ident])[-14:])
                       for ident in sorted(self._threads) if ident in frames)

    def install(self, server):
        dispatch = server.process_request
        handle = server.process_request_thread

        def tracked_dispatch(request, address):
            with self._condition:
                self._condition.wait_for(lambda: not self._paused)
                self._active += 1
            try:
                dispatch(request, address)
            except BaseException:
                self._finished()
                raise

        def tracked_handler(request, address):
            try:
                self._await_request(request)
                self._threads.add(threading.get_ident())
                handle(request, address)
            finally:
                self._threads.discard(threading.get_ident())
                self._finished()

        server.RequestHandlerClass = self._between_requests(server.RequestHandlerClass)
        server.process_request = tracked_dispatch
        server.process_request_thread = tracked_handler
        return self

    def _between_requests(self, handler):
        """The same for a kept-alive connection whose last request is answered:
        it waits for the page's next one, which a page that is gone never
        sends, so its thread is in readline, not in a read."""
        lifecycle = self

        class Tracked(handler):
            def handle_one_request(self):
                if getattr(self, "_answered_once", False) and not self._sent_ahead():
                    lifecycle._await_request(self.connection, self.connection.gettimeout())
                self._answered_once = True
                super().handle_one_request()

            def _sent_ahead(self):
                """Whether bytes of the next request are already buffered."""
                timeout = self.connection.gettimeout()
                self.connection.settimeout(0)
                try:
                    return bool(self.rfile.peek(1))
                except OSError:
                    return True     # closed: the handler's own read says so
                finally:
                    self.connection.settimeout(timeout)

        Tracked.__name__ = Tracked.__qualname__ = handler.__name__
        return Tracked

    def _await_request(self, request, timeout=None):
        """A connection the browser opened but has sent nothing on (a
        preconnect, or a spare it kept after the page left) is no read: it
        does not hold up a drain while it waits. WebKit leaves one open after
        a burst of region tiles, which held every drain to its timeout. Bytes
        that arrive during a cleanup wait for it like a new dispatch does."""
        with selectors.DefaultSelector() as waiting:
            waiting.register(request, selectors.EVENT_READ)
            if waiting.select(0):
                return
            with self._condition:
                self._active -= 1
                self._condition.notify_all()
            try:
                waiting.select(timeout)
            finally:
                with self._condition:
                    self._condition.wait_for(lambda: not self._paused)
                    self._active += 1

    def _finished(self):
        with self._condition:
            self._active -= 1
            self._condition.notify_all()

    @contextmanager
    def quiesce(self, timeout=30):
        """Stop dispatch, drain accepted handlers, then allow fixture cleanup.

        Closing a browser does not stop a server thread already publishing an
        image. Reserve handlers at dispatch so a thread that has not started
        yet is also drained. New dispatch resumes even if cleanup raises.
        """
        with self._condition:
            if not self._condition.wait_for(lambda: not self._paused, timeout):
                raise TimeoutError('Another HTTP fixture cleanup did not finish')
            self._paused = True
            if not self._condition.wait_for(lambda: self._active == 0, timeout):
                self._paused = False
                self._condition.notify_all()
                raise TimeoutError('HTTP handlers did not finish before fixture cleanup'
                                   + self._still_running())
        try:
            yield
        finally:
            with self._condition:
                self._paused = False
                self._condition.notify_all()

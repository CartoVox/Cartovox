"""A server killed in the middle of a save leaves the old version or the new one.

The power-loss half of T-7: every save of a world's lore and of a book's
chapter goes through an atomic replace (write a temporary file, then
``os.replace`` it over the old one). This proves it from outside: a real
Studio server takes a stream of large saves and is killed with SIGKILL at a
random moment, again and again; after each kill every file it was writing
still reads, and each holds exactly one of the versions that were sent.

Runs with the browser suite (it starts real server processes) but needs no
browser.
"""
from __future__ import annotations

import json
import os
import random
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

pytestmark = [pytest.mark.e2e,
              pytest.mark.skipif(not hasattr(signal, "SIGKILL"), reason="needs SIGKILL")]

ROOT = Path(__file__).resolve().parents[2]
ROUNDS = 6


def _port() -> int:
    chosen = os.environ.get("CARTOVOX_KILL_SAVE_PORT")
    if chosen:
        return int(chosen)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Server:
    def __init__(self, data_root: Path, port: int):
        self.port = port
        env = {**os.environ, "CARTOVOX_DATA_DIR": str(data_root), "PYTHONUNBUFFERED": "1"}
        self.process = subprocess.Popen(
            [sys.executable, str(ROOT / "studio.py"), "--port", str(port)],
            cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 60
        while True:
            try:
                page = urllib.request.urlopen(self.url("/"), timeout=2).read().decode()
                break
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                assert self.process.poll() is None, "the server exited while starting"
                assert time.monotonic() < deadline, "the server did not start"
                time.sleep(0.1)
        self.token = re.search(r'name="atlas-session-token"\s+content="([^"]+)"', page).group(1)

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def send(self, method: str, path: str, body: dict | None = None) -> dict:
        request = urllib.request.Request(
            self.url(path), method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-Atlas-Session": self.token})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())

    def kill(self) -> None:
        self.process.send_signal(signal.SIGKILL)
        self.process.wait(timeout=30)


def test_a_killed_save_leaves_the_old_or_the_new_world_and_book(tmp_path):
    from professionalization_world import WORLD_ID, build_professionalization_world
    from world.lore_override import get_lore_overrides
    from world.manuscript import list_manuscript, read_chapter, update_manuscript

    data_root = tmp_path / "data"
    world = build_professionalization_world(data_root / "worlds")
    book = update_manuscript(str(world), {"action": "create_book", "title": "Saved"})["book"]["id"]
    update_manuscript(str(world), {"action": "create_chapter", "book": book, "title": "One"})
    chapter = list_manuscript(str(world))["books"][0]["chapters"][0]["file"]

    # Large enough that a write takes a while, and every version distinct.
    def chapter_text(n: int) -> str:
        return f"<!-- version {n} -->\n" + (f"Line {n} of a long chapter.\n" * 60_000)

    def note_text(n: int) -> str:
        return f"version {n}\n" + ("A long article about the harbour. " * 6_000)

    sent_chapters = {_text(world, book, chapter, read_chapter)}
    sent_notes = {None}
    saved: list[int] = []
    refused: list[str] = []
    rng = random.Random(20261110)
    counter = iter(range(1, 10_000))
    port = _port()
    for _round in range(ROUNDS):
        server = Server(data_root, port)
        stop = threading.Event()

        def save_forever():
            while not stop.is_set():
                n = next(counter)
                text = chapter_text(n)
                sent_chapters.add(text)
                try:
                    server.send("PATCH", f"/api/worlds/{WORLD_ID}/manuscript", {
                        "action": "save_chapter", "book": book, "chapter": chapter, "markdown": text})
                    current = server.send("GET", f"/api/worlds/{WORLD_ID}/lore_overrides")
                    overrides = dict(current.get("overrides") or current)
                    overrides["notes"] = {"harbour": note_text(n)}
                    sent_notes.add(note_text(n))
                    server.send("PATCH", f"/api/worlds/{WORLD_ID}/lore_overrides", {
                        "overrides": overrides, "revision": current.get("revision")})
                    saved.append((n, time.monotonic()))
                except urllib.error.HTTPError as error:
                    refused.append(f"{error.code}: {error.read()[:200]!r}")
                    return
                except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
                    return  # the server is gone

        saver = threading.Thread(target=save_forever, daemon=True)
        before = len(saved)
        saver.start()
        # Wait until this server has finished one whole cycle of saves, then
        # kill it at a random moment inside the next cycle.
        deadline = time.monotonic() + 120
        while len(saved) < before + 2 and saver.is_alive():
            assert time.monotonic() < deadline, "no save finished"
            time.sleep(0.02)
        assert not refused, refused
        cycle = saved[-1][1] - saved[-2][1]
        time.sleep(rng.uniform(0, cycle))
        server.kill()
        stop.set()
        saver.join(timeout=30)
        assert not saver.is_alive()

        # Every file the saves touched reads, and holds one sent version.
        text = _text(world, book, chapter, read_chapter)
        assert text in sent_chapters, "the chapter is neither its old nor its new text"
        notes = get_lore_overrides(str(world)).get("notes") or {}
        assert notes.get("harbour") in sent_notes, "the lore is neither its old nor its new version"
        for name in ("lore_overrides.json", "world.json", "world_lore.json"):
            path = world / name
            if path.exists():
                json.loads(path.read_text(encoding="utf-8"))
        manifest = list_manuscript(str(world))["books"][0]
        assert [row["file"] for row in manifest["chapters"]] == [chapter]
    assert not refused, refused


def _text(world: Path, book: str, chapter: str, read_chapter) -> str:
    return read_chapter(str(world), book, chapter)["markdown"]

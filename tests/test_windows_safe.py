"""Windows file and process behaviour, faked on any system, and the source
guard that keeps every replacement going through world/windows_safe.py.

Testers' Windows logs showed two classes of failure the other systems never
show: ``os.replace`` refused with WinError 5 while another handle held the
target, and ``os.kill(pid, 0)`` used as a liveness probe, which on Windows
is CTRL_C_EVENT.
"""
from __future__ import annotations

import ast
import json
import os
from pathlib import Path

import pytest

from world import windows_safe

ROOT = Path(__file__).resolve().parents[1]

#: The app's own Python: what ships and runs on an author's machine. Release
#: tooling (desktop/build, scripts/) runs on build machines and is not here.
RUNTIME_SOURCES = sorted(
    path for path in (*ROOT.glob("*.py"), *(ROOT / "world").rglob("*.py"),
                      *(ROOT / "studio_routes").rglob("*.py"),
                      *(ROOT / "desktop").rglob("*.py"))
    if not {".build", "build", "dist", "__pycache__"} & set(path.relative_to(ROOT).parts))

HELPER = ROOT / "world" / "windows_safe.py"


@pytest.fixture
def windows(monkeypatch):
    """Windows as world.windows_safe sees it, waits recorded not slept."""
    waits = []
    monkeypatch.setattr(windows_safe, "WINDOWS", True)
    monkeypatch.setattr(windows_safe.time, "sleep", waits.append)
    return waits


def _refusing(monkeypatch, name, refusals, error=None):
    """``os.<name>`` refused ``refusals`` times as Windows refuses a held file."""
    real, calls = getattr(os, name), []

    def call(source, target):
        calls.append((source, target))
        if len(calls) <= refusals:
            raise error or PermissionError(13, "Access is denied", str(target), 5)
        return real(source, target)

    monkeypatch.setattr(os, name, call)
    return calls


def test_a_replace_refused_a_few_times_succeeds(tmp_path, monkeypatch, windows):
    (tmp_path / "new").write_text("new", encoding="utf-8")
    (tmp_path / "old").write_text("old", encoding="utf-8")
    calls = _refusing(monkeypatch, "replace", 3)
    windows_safe.replace_file(tmp_path / "new", tmp_path / "old")
    assert (tmp_path / "old").read_text(encoding="utf-8") == "new"
    assert len(calls) == 4 and windows == [0.01, 0.02, 0.04]


def test_a_replace_held_for_good_fails_after_about_a_second(tmp_path, monkeypatch, windows):
    (tmp_path / "new").write_bytes(b"x")
    calls = _refusing(monkeypatch, "replace", 99)
    with pytest.raises(PermissionError):
        windows_safe.replace_file(tmp_path / "new", tmp_path / "old")
    assert len(calls) == len(windows_safe.BACKOFF_SECONDS) + 1
    assert 0.9 < sum(windows) < 1.2


def test_elsewhere_every_call_is_the_plain_one(tmp_path, monkeypatch):
    monkeypatch.setattr(windows_safe, "WINDOWS", False)
    waits = []
    monkeypatch.setattr(windows_safe.time, "sleep", waits.append)
    (tmp_path / "a").write_bytes(b"a")
    for name, call in (("replace", windows_safe.replace_file),
                       ("rename", windows_safe.rename_path)):
        calls = _refusing(monkeypatch, name, 1)
        with pytest.raises(PermissionError):
            call(tmp_path / "a", tmp_path / "b")
        assert len(calls) == 1
    assert waits == []


def test_other_errors_are_never_retried(tmp_path, monkeypatch, windows):
    calls = _refusing(monkeypatch, "rename", 99, FileExistsError(17, "exists"))
    with pytest.raises(FileExistsError):
        windows_safe.rename_path(tmp_path / "a", tmp_path / "b")
    assert len(calls) == 1 and windows == []


def test_a_folder_rename_waits_out_a_held_file(tmp_path, monkeypatch, windows):
    (tmp_path / "book").mkdir()
    (tmp_path / "book" / "one.md").write_text("one", encoding="utf-8")
    calls = _refusing(monkeypatch, "rename", 2)
    windows_safe.rename_path(tmp_path / "book", tmp_path / "renamed")
    assert (tmp_path / "renamed" / "one.md").read_text(encoding="utf-8") == "one"
    assert len(calls) == 3


def test_a_windows_move_never_falls_back_to_a_half_copy(tmp_path, monkeypatch, windows):
    # shutil.move copies when the rename fails for any reason; on Windows a
    # held file is one, and removing the original then fails half way.
    source = tmp_path / "book"
    source.mkdir()
    (source / "one.md").write_text("one", encoding="utf-8")
    trash = tmp_path / "trash"
    trash.mkdir()
    _refusing(monkeypatch, "rename", 99)
    monkeypatch.setattr(windows_safe.shutil, "move",
                        lambda *_a: pytest.fail("copied after a refused rename"))
    with pytest.raises(PermissionError):
        windows_safe.move_path(source, trash)
    assert (source / "one.md").exists() and not (trash / "book").exists()


def test_a_windows_move_into_a_folder_lands_where_shutil_puts_it(tmp_path, monkeypatch, windows):
    source = tmp_path / "book"
    source.mkdir()
    trash = tmp_path / "trash"
    trash.mkdir()
    _refusing(monkeypatch, "rename", 1)
    assert windows_safe.move_path(source, trash) == str(trash / "book")
    assert (trash / "book").is_dir() and not source.exists()


def test_a_windows_move_across_volumes_still_copies(tmp_path, monkeypatch, windows):
    source = tmp_path / "a.md"
    source.write_text("a", encoding="utf-8")
    _refusing(monkeypatch, "rename", 99, OSError(18, "Invalid cross-device link"))
    moved = []
    monkeypatch.setattr(windows_safe.shutil, "move", lambda s, t: moved.append((s, t)) or t)
    windows_safe.move_path(source, tmp_path / "b.md")
    assert moved == [(source, tmp_path / "b.md")]


def test_a_windows_folder_removal_clears_read_only_and_waits_out_a_held_file(
        tmp_path, monkeypatch, windows):
    folder = tmp_path / "world"
    (folder / "maps").mkdir(parents=True)
    held = folder / "maps" / "relief.png"
    held.write_bytes(b"x")
    held.chmod(0o444)
    real, refusals = os.unlink, []

    def unlink(path, *args, **kwargs):
        if Path(path).name == "relief.png" and len(refusals) < 2:
            refusals.append(path)
            raise PermissionError(13, "Access is denied", str(path), 5)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)
    windows_safe.remove_tree(folder)
    assert not folder.exists() and len(refusals) == 2 and windows == [0.01]


def test_publish_new_never_replaces_a_file_that_is_there(tmp_path, monkeypatch):
    for flag in (False, True):
        monkeypatch.setattr(windows_safe, "WINDOWS", flag)
        if flag:
            # os.rename refuses an existing target on Windows; here it is faked.
            real = os.rename

            def rename(source, target, real=real):
                if os.path.exists(target):
                    raise FileExistsError(17, "Cannot create a file when that file already exists")
                real(source, target)
            monkeypatch.setattr(os, "rename", rename)
        first, second, target = (tmp_path / f"first{flag}", tmp_path / f"second{flag}",
                                 tmp_path / f"target{flag}")
        first.write_text("first", encoding="utf-8")
        second.write_text("second", encoding="utf-8")
        windows_safe.publish_new(first, target)
        with pytest.raises(FileExistsError):
            windows_safe.publish_new(second, target)
        assert target.read_text(encoding="utf-8") == "first" and not first.exists()


def test_temporary_names_are_unique_and_known_to_the_storage_sweep(tmp_path):
    from world.storage import TEMP_PREFIXES

    target = tmp_path / ("a-very-long-world-name-" * 6 + ".json")
    names = {windows_safe.temporary_beside(target) for _ in range(50)}
    assert len(names) == 50
    for name in names:
        base = os.path.basename(name)
        assert base.startswith(TEMP_PREFIXES) and len(base) < 64
        assert os.path.dirname(name) == str(tmp_path)


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_a_temporary_file_takes_the_mode_open_would_give(tmp_path):
    os.umask(umask := os.umask(0))
    target = tmp_path / "plain.txt"
    with open(target, "w", encoding="utf-8"):
        pass
    replaced = tmp_path / "replaced.txt"
    windows_safe.atomic_write_text(replaced, "x")
    assert (replaced.stat().st_mode & 0o777) == (target.stat().st_mode & 0o777) == 0o666 & ~umask


def test_a_failed_write_leaves_the_target_and_no_temporary(tmp_path, monkeypatch, windows):
    target = tmp_path / "world.json"
    target.write_text("old", encoding="utf-8")
    _refusing(monkeypatch, "replace", 99)
    with pytest.raises(PermissionError):
        windows_safe.atomic_write_bytes(target, b"new")
    assert [p.name for p in tmp_path.iterdir()] == ["world.json"]
    assert target.read_text(encoding="utf-8") == "old"
    with pytest.raises(RuntimeError):
        with windows_safe.replacing(target) as temporary:
            Path(temporary).write_bytes(b"half")
            raise RuntimeError("the writer failed")
    assert [p.name for p in tmp_path.iterdir()] == ["world.json"]


def test_writers_that_had_a_fixed_temporary_name_now_retry_and_share_none(tmp_path, monkeypatch, windows):
    """Three writers that used ``<name>.tmp``: two writers met on it, and a
    refused replace left it behind."""
    from world import import_workshop, name_continuity

    (tmp_path / "name_sites.json.tmp").write_text("another writer's half", encoding="utf-8")
    calls = _refusing(monkeypatch, "replace", 2)
    path = name_continuity.write_sites(str(tmp_path), {"a": {"row": 1}}, 7)
    assert json.loads(Path(path).read_text(encoding="utf-8"))["sites"] == {"a": {"row": 1}}
    assert len(calls) == 3
    import_workshop.write_import_report(
        str(tmp_path), {"import_report": {"markdown": "# Import\n"}})
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "import_report.md", "name_sites.json", "name_sites.json.tmp"]


def test_open_shared_reads_as_open_does(tmp_path):
    path = tmp_path / "summary.json"
    path.write_bytes(b'{"name": "\xc3\x86rendal"}\r\n')
    with windows_safe.open_shared(path) as handle:
        assert handle.read() == path.read_bytes()
    with windows_safe.open_shared(path, "r", encoding="utf-8") as handle:
        with open(path, "r", encoding="utf-8") as plain:
            assert handle.read() == plain.read()
    assert windows_safe.read_bytes(path) == path.read_bytes()
    with pytest.raises(FileNotFoundError):
        windows_safe.read_bytes(tmp_path / "missing")


@pytest.mark.skipif(os.name != "nt", reason="the Windows sharing mode")
def test_on_windows_a_file_being_read_can_be_replaced():
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "index.json"
        path.write_text("old", encoding="utf-8")
        with windows_safe.open_shared(path, "r", encoding="utf-8") as handle:
            windows_safe.atomic_write_text(path, "new")
            assert handle.read() == "old"
        assert path.read_text(encoding="utf-8") == "new"


def test_the_shared_reader_opens_with_delete_sharing(tmp_path, monkeypatch):
    """What the Windows reader asks CreateFileW for, faked with a real fd."""
    import ctypes
    import sys
    import types

    asked = []
    real_fd = os.open(tmp_path / "f", os.O_RDWR | os.O_CREAT)
    os.write(real_fd, b"bytes")
    os.lseek(real_fd, 0, os.SEEK_SET)

    class Kernel:
        def CreateFileW(self, *args):
            asked.append(args)
            return 1234

        def CloseHandle(self, handle):
            pass

    monkeypatch.setattr(windows_safe, "WINDOWS", True)
    monkeypatch.setattr(windows_safe, "_kernel32", lambda: Kernel())
    monkeypatch.setitem(sys.modules, "msvcrt", types.SimpleNamespace(
        open_osfhandle=lambda handle, flags: real_fd if handle == 1234 else -1))
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 0, raising=False)
    assert windows_safe.read_bytes(tmp_path / "f") == b"bytes"
    (name, access, share, _security, disposition, _flags, _template), = asked
    assert name == str(tmp_path / "f") and access == 0x80000000 and disposition == 3
    assert share == 0x7, "read, write and delete sharing"


def test_the_shared_reader_reports_a_missing_file_as_open_does(monkeypatch):
    import ctypes
    import sys
    import types

    class Kernel:
        def CreateFileW(self, *args):
            return ctypes.c_void_p(-1).value  # INVALID_HANDLE_VALUE

    monkeypatch.setattr(windows_safe, "WINDOWS", True)
    monkeypatch.setattr(windows_safe, "_kernel32", lambda: Kernel())
    monkeypatch.setitem(sys.modules, "msvcrt", types.SimpleNamespace())
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 2, raising=False)
    monkeypatch.setattr(ctypes, "FormatError", lambda code: "The system cannot find the file specified.",
                        raising=False)
    error = OSError(0, "x", "y", 2) if os.name == "nt" else None
    if error is None:
        # OSError picks FileNotFoundError from a winerror only on Windows;
        # elsewhere the constructor ignores it, so only the shape is checked.
        with pytest.raises(OSError) as raised:
            windows_safe.read_bytes("missing.json")
        assert raised.value.filename == "missing.json"
    else:
        with pytest.raises(FileNotFoundError):
            windows_safe.read_bytes("missing.json")


def test_process_alive_never_signals_on_windows(monkeypatch):
    monkeypatch.setattr(windows_safe, "WINDOWS", True)
    monkeypatch.setattr(os, "kill", lambda *_a: pytest.fail("os.kill on Windows is CTRL_C_EVENT"))
    monkeypatch.setattr(windows_safe, "_windows_alive", lambda pid: pid == 7)
    assert windows_safe.process_alive(7) and not windows_safe.process_alive(8)


def test_process_alive_on_posix_reads_what_kill_answers(monkeypatch):
    monkeypatch.setattr(windows_safe, "WINDOWS", False)
    answers = {1: None, 2: ProcessLookupError(3, "No such process"),
               3: PermissionError(1, "Operation not permitted"), 4: OSError(22, "Invalid argument")}

    def kill(pid, signal):
        assert signal == 0
        if answers[pid] is not None:
            raise answers[pid]
    monkeypatch.setattr(os, "kill", kill)
    assert windows_safe.process_alive(1) and windows_safe.process_alive(3)
    assert not windows_safe.process_alive(2)
    with pytest.raises(OSError):
        windows_safe.process_alive(4)


def test_a_geologic_run_of_a_dead_server_on_windows_is_not_waited_on(tmp_path, monkeypatch):
    from world import geologic_history_jobs as jobs

    (tmp_path / jobs.HEARTBEAT_FILENAME).write_text("", encoding="utf-8")
    monkeypatch.setattr(windows_safe, "WINDOWS", True)
    monkeypatch.setattr(os, "kill", lambda *_a: pytest.fail("os.kill on Windows"))
    monkeypatch.setattr(windows_safe, "_windows_alive", lambda pid: False)
    assert not jobs._owner_running(str(tmp_path), {"owner_token": "other"}, 999999)
    monkeypatch.setattr(windows_safe, "_windows_alive", lambda pid: True)
    assert jobs._owner_running(str(tmp_path), {"owner_token": "other"}, 999999)


@pytest.mark.parametrize("name, refused", [
    ("CON", True), ("nul.md", True), ("Com1", True), ("LPT9.txt", True), ("aux .md", True),
    ("COM¹", True), ("Con. The Beginning", True), ("trailing.", True), ("trailing ", True),
    ("Conquest", False), ("Nulmar", False), ("COM10", False), ("Mr. Smith", False),
    ("ashen-reach-1a2b3c4d", False), ("con-1a2b3c4d", False),
])
def test_names_windows_cannot_hold(name, refused):
    assert windows_safe.windows_refuses_name(name) is refused


def test_world_folder_names_are_always_ones_windows_can_hold():
    # Folders follow world names since 451c995a; the random suffix is what
    # keeps a world called Con or Nul from being a device.
    from world.world_ids import new_world_id

    for name in ("CON", "nul", "Aux.", "Com1", "LPT1 ", "PRN.txt", "...", " ", "ÆRENDAL", "æRendal"):
        world_id = new_world_id(name)
        assert not windows_safe.windows_refuses_name(world_id), world_id
        assert world_id == world_id.lower(), "case-only clashes cannot happen"


def test_a_book_or_chapter_windows_cannot_hold_is_refused(tmp_path):
    from world.manuscript import books
    from world.manuscript.base import ManuscriptError

    for title in ("CON", "nul"):
        with pytest.raises(ManuscriptError, match="Windows keeps that name"):
            books.create_book(str(tmp_path), title)
    books.create_book(str(tmp_path), "Dawn")
    for title in ("Aux", "COM1. The Port"):
        with pytest.raises(ManuscriptError, match="Windows keeps that name"):
            books.create_chapter(str(tmp_path), "Dawn", title)
    books.create_chapter(str(tmp_path), "Dawn", "One")
    with pytest.raises(ManuscriptError, match="Windows keeps that name"):
        books.rename_chapter(str(tmp_path), "Dawn", "One", "PRN")
    with pytest.raises(ManuscriptError, match="Windows keeps that name"):
        books.rename_book(str(tmp_path), "Dawn", "LPT1")


def test_a_book_renamed_by_case_only_is_renamed(tmp_path):
    # On a disk that ignores case (Windows, macOS) "dawn" already exists: it
    # is the same book, and the change of case was refused as a clash.
    from world.manuscript import books

    books.create_book(str(tmp_path), "Dawn")
    books.create_chapter(str(tmp_path), "Dawn", "One")
    books.rename_book(str(tmp_path), "Dawn", "DAWN")
    rows = books.list_manuscript(str(tmp_path))["books"]
    assert [(row["id"], row["title"], len(row["chapters"])) for row in rows] == [("DAWN", "DAWN", 1)]


def test_a_chapter_path_too_long_for_windows_is_refused(tmp_path, monkeypatch):
    from world.manuscript import books
    from world.manuscript.base import ManuscriptError

    # A title holds at most 120 characters, so the world's own folder must be
    # deep enough for one to cross Windows' limit; a short --basetemp is not.
    world = tmp_path / ("w" * max(1, 150 - len(str(tmp_path))))
    books.create_book(str(world), "Dawn")
    # Windows' own measure, without making every read in the test a Windows one.
    monkeypatch.setattr(books, "too_long_for_windows",
                        lambda path: len(os.path.abspath(path)) > windows_safe.WINDOWS_MAX_PATH)
    with pytest.raises(ManuscriptError, match="too long"):
        books.create_chapter(str(world), "Dawn", "A" * 120)
    books.create_chapter(str(world), "Dawn", "One")


# ---------------------------------------------------------------------------
# The source guard
# ---------------------------------------------------------------------------

def _bare_calls(path: Path, root: Path = ROOT) -> list[str]:
    """Replacements, renames and liveness probes made around the helper."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        attr, value = node.func.attr, node.func.value
        owner = value.id if isinstance(value, ast.Name) else None
        label = None
        if owner == "os" and attr in ("replace", "rename", "renames"):
            label = f"os.{attr}"
        elif owner == "shutil" and attr == "move":
            label = "shutil.move"
        elif owner == "shutil" and attr == "rmtree" and not any(
                keyword.arg in ("ignore_errors", "onexc", "onerror") for keyword in node.keywords):
            # ignore_errors=True is a deliberate best-effort cleanup of a
            # temporary folder; anything that must finish uses remove_tree.
            label = "shutil.rmtree"
        elif owner == "os" and attr == "kill" and len(node.args) == 2 and \
                isinstance(node.args[1], ast.Constant) and node.args[1].value == 0:
            label = "os.kill(pid, 0)"
        elif attr in ("replace", "rename") and owner != "os" and len(node.args) == 1 \
                and not node.keywords:
            # Path.replace / Path.rename: str.replace always takes two.
            label = f"Path.{attr}"
        if label:
            found.append(f"{path.relative_to(root)}:{node.lineno} {label}")
    return found


def test_every_replacement_and_rename_goes_through_the_windows_safe_helper():
    """A bare ``os.replace`` fails on Windows whenever a virus scanner, a sync
    client or one of our own readers has the target open; ``os.kill(pid, 0)``
    sends Ctrl+C there. Use world.windows_safe."""
    failures = [failure for path in RUNTIME_SOURCES if path != HELPER
                for failure in _bare_calls(path)]
    assert not failures, ("Use world.windows_safe (replace_file, rename_path, move_path, "
                          "remove_tree, process_alive) instead of:\n" + "\n".join(failures))


def test_the_guard_sees_each_shape(tmp_path):
    source = tmp_path / "sample.py"
    source.write_text(
        "import os, shutil\n"
        "os.replace(a, b)\n"
        "os.rename(a, b)\n"
        "shutil.move(a, b)\n"
        "shutil.rmtree(a)\n"
        "shutil.rmtree(a, ignore_errors=True)\n"
        "os.kill(pid, 0)\n"
        "temporary.replace(target)\n"
        "folder.rename(destination)\n"
        "text.replace('a', 'b')\n"
        "os.kill(pid, 9)\n"
        "replace_file(a, b)\n", encoding="utf-8")
    found = [row.split(" ", 1)[1] for row in _bare_calls(source, tmp_path)]
    assert found == ["os.replace", "os.rename", "shutil.move", "shutil.rmtree", "os.kill(pid, 0)",
                     "Path.replace", "Path.rename"]


def test_windows_path_budget_counts_supplementary_characters(tmp_path, monkeypatch):
    path = tmp_path / "𐐀.md"
    monkeypatch.setattr(windows_safe, "WINDOWS", True)
    monkeypatch.setattr(windows_safe, "WINDOWS_MAX_PATH", len(str(path)))
    assert windows_safe.too_long_for_windows(path)
    assert not windows_safe.too_long_for_windows(tmp_path / "A.md")

"""File and process calls that hold on Windows as they do elsewhere.

Windows differs from POSIX in ways testers' logs showed the app tripping on:

* It will not replace or rename a file another handle has open -- a virus
  scanner, a sync client, one of CartoVox's own readers mid-read -- and
  answers ``PermissionError`` (access denied, sharing violation) until that
  handle closes, usually within milliseconds. :func:`replace_file`,
  :func:`rename_path` and :func:`move_path` retry for about a second there,
  and :func:`remove_tree` does the same for each file a folder removal is
  refused, clearing a read-only attribute first.
* Python's ``open`` shares a file for reading and writing but not for
  deletion, so one of our readers blocks every replacement for as long as it
  holds the file. :func:`open_shared` and :func:`read_bytes` also share
  deletion there.
* ``os.kill(pid, 0)`` is no liveness probe: signal 0 is CTRL_C_EVENT.
  :func:`process_alive` asks OpenProcess there.

Elsewhere each function is exactly the call it wraps. Every replacement and
rename in the app, and every folder removal in world/ that is not
deliberately best-effort, goes through here (tests/test_windows_safe.py
holds the line), so a fix to one is a fix to all.
"""
from __future__ import annotations

from contextlib import contextmanager
import functools
import os
import re
import secrets
import shutil
import stat
import time
from typing import Iterator, Union

PathLike = Union[str, "os.PathLike[str]"]

WINDOWS = os.name == "nt"
#: Waits between attempts, about a second in all.
BACKOFF_SECONDS = (0.01, 0.02, 0.04, 0.08, 0.15, 0.25, 0.25, 0.25)


def _patiently(call, *args):
    for delay in (*BACKOFF_SECONDS, None) if WINDOWS else (None,):
        try:
            return call(*args)
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)


def replace_file(source: PathLike, target: PathLike) -> None:
    """``os.replace``, retried briefly where Windows refuses it."""
    _patiently(os.replace, source, target)


def files_equal(source: PathLike, target: PathLike) -> bool:
    """Compare a staged product to a regular file in bounded chunks."""
    try:
        held = os.lstat(target)
        if stat.S_ISREG(held.st_mode) and held.st_size == os.stat(source).st_size:
            with open_shared(target) as old, open(source, "rb") as new:
                equal = False
                while block := new.read(1024 * 1024):
                    if block != old.read(len(block)):
                        break
                else:
                    equal = not old.read(1)
            return equal
    except OSError:
        pass
    return False


def replace_if_changed(source: PathLike, target: PathLike) -> bool:
    """Consume a finished temporary product. Keep an identical regular file
    in place, including its timestamps. Never follow a link for comparison."""
    if files_equal(source, target):
        discard(source)
        return False
    replace_file(source, target)
    return True


def rename_path(source: PathLike, target: PathLike) -> None:
    """``os.rename``, retried briefly where Windows refuses it.

    Unlike :func:`replace_file` this never replaces an existing target on
    Windows (``FileExistsError``), which is what a folder move wants.
    """
    _patiently(os.rename, source, target)


def move_path(source: PathLike, target: PathLike) -> str:
    """``shutil.move``; on Windows its first rename is retried briefly.

    ``shutil.move`` falls back to copying when the rename fails for any
    reason, and on Windows a held file is a reason: the copy then succeeds
    and removing the original fails half way, leaving the folder in both
    places. A refused rename is retried and then raised instead; a rename
    across volumes still copies.
    """
    if WINDOWS:
        destination = os.fspath(target)
        if os.path.isdir(destination):
            destination = os.path.join(
                destination, os.path.basename(os.fspath(source).rstrip("/\\")))
        if not os.path.exists(destination):
            try:
                _patiently(os.rename, source, destination)
                return destination
            except PermissionError:
                raise
            except OSError:
                pass
    return shutil.move(source, target)


def remove_tree(path: PathLike) -> None:
    """``shutil.rmtree``; on Windows a refused file is retried briefly.

    Windows will not delete a read-only file (a copy from a synced folder or
    an archive keeps the attribute) nor one another handle holds, and a bare
    ``rmtree`` then stops half way through the folder. A refused entry has
    its read-only attribute cleared and is retried like a held rename; any
    other error, or a refusal that outlasts the retries, is raised.
    """
    if not WINDOWS:
        shutil.rmtree(path)
        return

    def retry(function, target, error):
        if not isinstance(error, PermissionError):
            raise error
        mode = os.stat(target).st_mode
        if not mode & stat.S_IWRITE:
            os.chmod(target, mode | stat.S_IWRITE)
        _patiently(function, target)

    shutil.rmtree(path, onexc=retry)


def publish_new(source: PathLike, target: PathLike) -> None:
    """Give ``source`` the name ``target`` unless ``target`` already exists.

    POSIX links and unlinks, so a writer that arrives second gets
    ``FileExistsError`` instead of replacing the first one's file. Windows
    has that refusal in ``os.rename`` itself, and does not need the hard
    link that a FAT or exFAT drive, or a network share, would refuse.
    """
    if WINDOWS:
        rename_path(source, target)
        return
    os.link(source, target)
    os.unlink(source)


def temporary_beside(target: PathLike, suffix: str = "") -> str:
    """A new empty file beside ``target`` to write it whole, then replace it.

    The name is unique, so two writers never share one, and starts ``.tmp-``,
    so the storage sweep knows a leftover. Unlike ``mkstemp`` it takes the
    usual file mode, so the file that replaces ``target`` keeps the mode a
    plain ``open`` gave it. ``suffix`` is for writers that name the format
    by extension (NumPy appends ``.npz`` to a name without one).
    """
    target = os.fspath(target)
    parent = os.path.dirname(os.path.abspath(target))
    # Short, so a long world name cannot push the path past Windows' limit.
    stem = os.path.basename(target)[:40]
    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    while True:
        path = os.path.join(parent, f".tmp-{stem}-{secrets.token_hex(4)}{suffix}")
        try:
            os.close(os.open(path, flags, 0o666))
            return path
        except FileExistsError:
            continue


def discard(path: PathLike) -> None:
    """Remove a temporary file if it is there; never raises."""
    try:
        os.unlink(path)
    except OSError:
        pass


@contextmanager
def replacing(target: PathLike, suffix: str = "", *, if_changed: bool = False) -> Iterator[str]:
    """A temporary path beside ``target`` that replaces it on success.

    The body writes the whole new file to the yielded path. If it raises,
    the temporary file is removed and ``target`` is untouched.
    """
    temporary = temporary_beside(target, suffix)
    try:
        yield temporary
        if if_changed:
            replace_if_changed(temporary, target)
        else:
            replace_file(temporary, target)
    except BaseException:
        discard(temporary)
        raise


def atomic_write_bytes(target: PathLike, data: bytes, *, fsync: bool = False) -> None:
    """Write ``target`` whole through a temporary file beside it; ``fsync``
    puts the bytes on disk before the replacement names them."""
    with replacing(target) as temporary:
        with open(temporary, "wb") as handle:
            handle.write(data)
            if fsync:
                handle.flush()
                os.fsync(handle.fileno())


def atomic_write_text(target: PathLike, text: str, *, encoding: str = "utf-8",
               newline: str | None = None) -> None:
    """Write ``target`` whole as text through a temporary file beside it."""
    with replacing(target) as temporary:
        with open(temporary, "w", encoding=encoding, newline=newline) as handle:
            handle.write(text)


def open_shared(path: PathLike, mode: str = "rb", *, encoding: str | None = None,
                newline: str | None = None, buffering: int = -1):
    """``open`` for reading; on Windows the handle also shares deletion, so
    a writer can replace or remove the file while it is being read."""
    if not WINDOWS or mode not in ("r", "rt", "rb"):
        return open(path, mode, encoding=encoding, newline=newline, buffering=buffering)
    return open(_shared_descriptor(path), mode, encoding=encoding, newline=newline, buffering=buffering)


def read_bytes(path: PathLike) -> bytes:
    """A file's whole content, read through :func:`open_shared`."""
    with open_shared(path) as handle:
        return handle.read()


@functools.lru_cache(maxsize=None)
def _kernel32():
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel32


def _shared_descriptor(path: PathLike) -> int:
    import ctypes
    import msvcrt

    kernel32 = _kernel32()
    name = os.fspath(path)
    handle = kernel32.CreateFileW(
        name, 0x80000000,  # GENERIC_READ
        0x7,  # FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
        None, 3, 0x80, None)  # OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL
    if not handle or handle == ctypes.c_void_p(-1).value:
        code = ctypes.get_last_error()
        # The winerror picks the subclass: FileNotFoundError for 2 and 3.
        raise OSError(0, ctypes.FormatError(code), name, code)
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDONLY)
    except BaseException:
        kernel32.CloseHandle(handle)
        raise


#: Names Windows keeps for devices, with or without an extension.
_DEVICE_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"]
    + [f"{port}{n}" for port in ("COM", "LPT") for n in (*"0123456789", "\u00b9", "\u00b2", "\u00b3")])


def windows_refuses_name(name: str) -> bool:
    """Whether Windows cannot hold a file or folder called ``name``.

    A device name (``CON``, ``nul.md``, ``COM1``) or one ending in a dot or
    a space. Checked on every system: a world saved on a Mac is backed up,
    synced and opened on Windows too.
    """
    stem = name.split(".", 1)[0].rstrip(" ")
    return stem.upper() in _DEVICE_NAMES or name != name.rstrip(" .")


#: Characters no Windows file name may hold.
_FORBIDDEN = re.compile(r'[\x00-\x1f<>:"/\\|?*]')


def windows_safe_name(name: str, mark: str = "_") -> str:
    """``name`` as a file or folder name every system keeps.

    The characters Windows forbids become ``-`` and trailing dots and spaces
    go. A device name keeps its letters with ``mark`` after them, before any
    extension: ``Aux.md`` becomes ``Aux_.md``, or ``Aux (realm).md`` with
    ``mark=" (realm)"``. A name every system already keeps comes back as it
    was, and an empty one stays empty for the caller's own fallback.
    """
    name = _FORBIDDEN.sub("-", name).rstrip(" .")
    head, dot, rest = name.partition(".")
    if head.rstrip(" ").upper() in _DEVICE_NAMES:
        name = head.rstrip(" ") + mark + dot + rest
    return name


#: The longest path Windows opens unless long paths are switched on for the
#: whole system, which they are not by default.
WINDOWS_MAX_PATH = 259


def too_long_for_windows(path: PathLike) -> bool:
    """Whether this machine is Windows and ``path`` is longer than it opens."""
    if not WINDOWS:
        return False
    absolute = os.fsdecode(os.path.abspath(path))
    # Win32 counts UTF-16 code units. A non-BMP letter takes two of them.
    return len(absolute.encode("utf-16-le", errors="surrogatepass")) // 2 > WINDOWS_MAX_PATH


def process_alive(pid: int) -> bool:
    """Whether a process with this id is running.

    POSIX asks ``os.kill(pid, 0)``: gone is ``ProcessLookupError``, another
    user's process is ``PermissionError`` (alive), and any other ``OSError``
    is raised for the caller to judge. Windows cannot ask that way -- signal
    0 is CTRL_C_EVENT, so the windowed app (no console) got OSError back, and
    one with a console would have sent itself Ctrl+C -- and asks OpenProcess.
    """
    if WINDOWS:
        return _windows_alive(pid)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _windows_alive(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        # Access denied means a process exists; anything else (an invalid
        # parameter) means no process has that id.
        return ctypes.get_last_error() == 5
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)

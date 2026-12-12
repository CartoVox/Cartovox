"""Real Earth close-zoom heights: optional downloaded packs (RD51).

The app ships ETOPO 2022 at a quarter degree (world/real_earth.py) and
Natural Earth's coast at 1/128 degree (world/earth_coast.py). Finer heights
are not in the installer: an author may download a pack of ETOPO 2022 at
2', 1' or 30" (tools/earth_height_packs.py cuts them) from the public
releases repository. Nothing here touches the network until the author
clicks Download; the app carries each pack's size and SHA-256 and installs
a download only after both agree. Without a pack everything draws as before.

A pack (``.cvxh``) is one file: ``MAGIC``, a little-endian uint32 header
length and a JSON header, a uint64 offset table of 180 x 360 + 1 entries
(one-degree blocks, rows from the north pole, columns from 180 W; a block
is present when its next offset is larger), then the blocks: int16 metres,
each row delta-coded west to east, zlib-compressed. A sample's centre is at
(i + 0.5) / samples_per_degree degrees from its block's north-west corner.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import tempfile
import threading
import zlib
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np

from .ui_text import Text
from .windows_safe import replace_file

MAGIC = b"CVXHGT1\0"
BLOCK_ROWS, BLOCK_COLUMNS = 180, 360
#: Blocks south of this are not in a pack: Real Earth's measured coast is
#: never read there (world/earth_coast.py AGREEMENT_LATITUDES).
SOUTH_LIMIT_DEG = -60.0
CITATION = ("NOAA National Centers for Environmental Information. 2022: ETOPO 2022 15 Arc-Second "
            "Global Relief Model. https://doi.org/10.25921/fd45-gt74")
LICENSE = "CC0-1.0"
RELEASE_TAG = "real-earth-heights-v1"
RELEASE_URL = f"https://github.com/harsit14/cartovox-releases/releases/download/{RELEASE_TAG}/"
RELEASE_HOSTS = {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
FORBIDDEN_PORTS = {8080, 8081, 8765, 51921}
#: A proof or test may point the catalogue at a loopback server
#: (http://127.0.0.1:PORT) with its own JSON catalogue; nothing else.
TEST_CATALOGUE_ENV = "CARTOVOX_EARTH_HEIGHTS_TEST_CATALOGUE"
CHUNK = 256 * 1024

#: The packs, coarsest first. ``size`` and ``sha256`` are the published
#: files' (tools/earth_height_packs.py prints them); RMS against ETOPO's
#: 15" heights on land, measured on five 15-degree tiles: 116 m, 71 m and
#: 37 m (the shipped quarter degree: 290 m).
QUALITIES = {
    "2m": {"id": "earth-heights-2m", "samples_per_degree": 30, "filename": "real-earth-heights-2m-v1.cvxh",
           "size": 21728512,
           "sha256": "117eed146c73fd8a5f273d86f321a5cae4a22980237323d3f04a3eb8238abf36"},
    "1m": {"id": "earth-heights-1m", "samples_per_degree": 60, "filename": "real-earth-heights-1m-v1.cvxh",
           "size": 73910810,
           "sha256": "ab9b7d79bf97483e2ffda3e71d7d88f12a88c7d45990596e11d725cc77ac4c53"},
    "30s": {"id": "earth-heights-30s", "samples_per_degree": 120, "filename": "real-earth-heights-30s-v1.cvxh",
            "size": 254510557,
            "sha256": "e05f38e4a25e4b16ed15981cf867511b47fce7ffae438ed87b6c1e055fb61054"},
}


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

def encode_block(block: np.ndarray) -> bytes:
    """One block's int16 heights, each row delta-coded, compressed."""
    block = np.asarray(block, dtype=np.int16)
    delta = block.copy()
    delta[:, 1:] = (block[:, 1:].astype(np.int32) - block[:, :-1].astype(np.int32)).astype(np.int16)
    return zlib.compress(delta.astype("<i2").tobytes(), 9)


def decode_block(data: bytes, side: int) -> np.ndarray:
    delta = np.frombuffer(zlib.decompress(data), dtype="<i2").reshape(side, side)
    return np.cumsum(delta, axis=1, dtype=np.int16)


def write_pack(path: Path, header: dict, blocks: dict) -> None:
    """``blocks`` maps (row, column) to :func:`encode_block` bytes."""
    offsets = np.zeros(BLOCK_ROWS * BLOCK_COLUMNS + 1, dtype="<u8")
    payload = io.BytesIO()
    for index in range(BLOCK_ROWS * BLOCK_COLUMNS):
        data = blocks.get(divmod(index, BLOCK_COLUMNS))
        if data:
            payload.write(data)
        offsets[index + 1] = payload.tell()
    head = json.dumps({"schema_version": 1, **header}, sort_keys=True).encode("utf-8")
    with open(path, "wb") as stream:
        stream.write(MAGIC + struct.pack("<I", len(head)) + head)
        stream.write(offsets.tobytes())
        stream.write(payload.getvalue())


class Pack:
    """An installed pack, read a block at a time (thread-safe)."""

    CACHE_BLOCKS = 256

    def __init__(self, path):
        self.path = Path(path)
        with open(self.path, "rb") as stream:
            if stream.read(len(MAGIC)) != MAGIC:
                raise ValueError("not a Real Earth height pack")
            (length,) = struct.unpack("<I", stream.read(4))
            self.header = json.loads(stream.read(length).decode("utf-8"))
            self.offsets = np.frombuffer(stream.read(8 * (BLOCK_ROWS * BLOCK_COLUMNS + 1)), dtype="<u8")
            self.base = stream.tell()
        self.samples = int(self.header["samples_per_degree"])
        self.present = (np.diff(self.offsets) > 0).reshape(BLOCK_ROWS, BLOCK_COLUMNS)
        self._lock = threading.Lock()
        self._cache: OrderedDict = OrderedDict()
        #: What this pack is (:func:`identity`), set by :func:`finest`.
        self.identity = None

    def block(self, row: int, column: int):
        """A block's heights, or None when the pack has no block there."""
        if not self.present[row, column]:
            return None
        key = (row, column)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
            index = row * BLOCK_COLUMNS + column
            start, end = int(self.offsets[index]), int(self.offsets[index + 1])
            with open(self.path, "rb") as stream:
                stream.seek(self.base + start)
                data = stream.read(end - start)
            block = decode_block(data, self.samples)
            self._cache[key] = block
            while len(self._cache) > self.CACHE_BLOCKS:
                self._cache.popitem(last=False)
            return block

    def values(self, rows: np.ndarray, columns: np.ndarray):
        """Heights at global sample indices (rows from the north pole,
        columns from 180 W, wrapping), and where the pack has them."""
        side = self.samples
        rows = np.asarray(rows, dtype=np.int64)
        columns = np.asarray(columns, dtype=np.int64) % (BLOCK_COLUMNS * side)
        inside = (rows >= 0) & (rows < BLOCK_ROWS * side)
        rows = np.clip(rows, 0, BLOCK_ROWS * side - 1)
        block_row, block_column = rows // side, columns // side
        covered = inside & self.present[block_row, block_column]
        out = np.zeros(rows.shape, dtype=np.float32)
        if covered.any():
            keys = block_row[covered] * BLOCK_COLUMNS + block_column[covered]
            local_rows, local_columns = rows[covered] % side, columns[covered] % side
            found = np.empty(keys.shape, dtype=np.float32)
            order = np.argsort(keys, kind="stable")
            unique, starts = np.unique(keys[order], return_index=True)
            ends = np.append(starts[1:], order.size)
            for key, start, end in zip(unique.tolist(), starts.tolist(), ends.tolist()):
                picks = order[start:end]
                block = self.block(*divmod(key, BLOCK_COLUMNS))
                found[picks] = block[local_rows[picks], local_columns[picks]]
            out[covered] = found
        return out, covered

    def sample(self, longitude, latitude):
        """Bilinear heights at points (degrees), and where all four of a
        point's samples are in the pack."""
        u = (np.asarray(longitude, np.float64) + 180.0) * self.samples - 0.5
        v = (90.0 - np.asarray(latitude, np.float64)) * self.samples - 0.5
        c0, r0 = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
        fu, fv = (u - c0).astype(np.float32), (v - r0).astype(np.float32)
        a, ka = self.values(r0, c0)
        b, kb = self.values(r0, c0 + 1)
        c, kc = self.values(r0 + 1, c0)
        d, kd = self.values(r0 + 1, c0 + 1)
        heights = (a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv
        return heights.astype(np.float32), ka & kb & kc & kd


    def reach(self, longitude, latitude, fade_deg: float):
        """How far (0-1) each point is inside the pack's blocks: 0 at the
        side of a block the pack leaves out (it keeps only blocks with land,
        so the open sea's are missing), 1 from ``fade_deg`` degrees in,
        smooth between. The sea floor drawn from the pack eases into the
        map's own across it instead of stepping on a whole degree (ZM1c)."""
        x = np.asarray(longitude, np.float64) + 180.0
        y = 90.0 - np.asarray(latitude, np.float64)
        column, row = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
        fx, fy = x - column, y - row
        row = np.clip(row, 0, BLOCK_ROWS - 1)
        far = np.where(self.present[row, column % BLOCK_COLUMNS], np.inf, 0.0)
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr == dc == 0:
                    continue
                absent = ~self.present[np.clip(row + dr, 0, BLOCK_ROWS - 1), (column + dc) % BLOCK_COLUMNS]
                if not absent.any():
                    continue
                ax = 0.0 if dc == 0 else (fx if dc < 0 else 1.0 - fx)
                ay = 0.0 if dr == 0 else (fy if dr < 0 else 1.0 - fy)
                far = np.where(absent, np.minimum(far, np.hypot(ax, ay)), far)
        t = np.clip(far / float(fade_deg), 0.0, 1.0)
        return (t * t * (3.0 - 2.0 * t)).astype(np.float32)

# ---------------------------------------------------------------------------
# The catalogue and what is installed
# ---------------------------------------------------------------------------

def catalogue() -> list:
    """The packs the app offers: id, quality, samples a degree, file name,
    size, SHA-256 and the address it downloads from."""
    test = os.environ.get(TEST_CATALOGUE_ENV)
    if test:
        rows = json.loads(Path(test).read_text(encoding="utf-8"))
        for row in rows:
            _check_url(row["url"], loopback=True)
        return rows
    return [{"quality": quality, **{k: v for k, v in spec.items()},
             "url": RELEASE_URL + spec["filename"]} for quality, spec in QUALITIES.items()]


def _entry(pack_id: str) -> dict:
    for row in catalogue():
        if row["id"] == pack_id:
            return row
    raise ValueError(Text("There is no such Real Earth height pack."))


def folder() -> Path:
    from .paths import data_root
    return data_root() / "reference" / "earth-heights"


def _installed_path(row: dict) -> Path | None:
    path = folder() / row["filename"]
    try:
        if not path.is_symlink() and path.is_file() and path.stat().st_size == int(row["size"]):
            return path
    except OSError:
        pass
    return None


_PACKS: dict = {}
_PACKS_LOCK = threading.Lock()


def finest():
    """The finest installed pack (:class:`Pack`), or None: the one the map
    and rings read."""
    rows = [row for row in catalogue() if _installed_path(row) is not None]
    if not rows:
        return None
    row = max(rows, key=lambda r: int(r["samples_per_degree"]))
    path = _installed_path(row)
    key = (str(path), row["sha256"])
    with _PACKS_LOCK:
        if key not in _PACKS:
            try:
                _PACKS.clear()
                pack = Pack(path)
                pack.identity = _identity(row)
                _PACKS[key] = pack
            except (OSError, ValueError):
                return None
        return _PACKS[key]


def identity() -> str | None:
    """What the finest installed pack is, for tile cache keys; None without one."""
    for row in sorted(catalogue(), key=lambda r: -int(r["samples_per_degree"])):
        if _installed_path(row) is not None:
            return _identity(row)
    return None


def _identity(row: dict) -> str:
    return f"{row['id']}:{row['sha256'][:16]}"


# ---------------------------------------------------------------------------
# Downloading, only when the author asks
# ---------------------------------------------------------------------------

_LOCK = threading.Lock()
_STATE: dict = {}


def _check_url(url: str, *, loopback: bool = False) -> None:
    target = urlsplit(url)
    if loopback:
        ok = (target.scheme == "http" and target.hostname == "127.0.0.1" and target.port is not None
              and target.port not in FORBIDDEN_PORTS)
    else:
        ok = target.scheme == "https" and target.hostname in RELEASE_HOSTS and target.port in (None, 443)
    if not ok or target.username or target.password or target.fragment:
        raise ValueError(Text("This height pack points to an unsupported download address."))


def _open(url: str):
    """The response for a pack's address, following redirects only to the
    release hosts (or, for a test catalogue, the same loopback server)."""
    from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener
    loopback = bool(os.environ.get(TEST_CATALOGUE_ENV))
    _check_url(url, loopback=loopback)

    class Checked(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            _check_url(newurl, loopback=loopback)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    handlers = [ProxyHandler({}), Checked()]
    if not loopback:
        # The updater's trust: Python's own store, else the system's CA
        # bundle (python.org's macOS Python ships none, and failed GitHub's).
        from desktop.update_manifest import _tls
        handlers.append(HTTPSHandler(context=_tls()))
    request = Request(url, headers={"User-Agent": "CartoVox", "Accept-Encoding": "identity"})
    return build_opener(*handlers).open(request, timeout=20)


def status() -> list:
    """Every pack with its size, whether it is installed, and any download's
    progress or error."""
    rows = []
    with _LOCK:
        for row in catalogue():
            state = _STATE.get(row["id"], {})
            rows.append({"id": row["id"], "quality": row["quality"],
                         "samples_per_degree": int(row["samples_per_degree"]),
                         "size": int(row["size"]), "installed": _installed_path(row) is not None,
                         "published": bool(row.get("sha256")) and int(row["size"]) > 0,
                         "phase": state.get("phase", "idle"), "received": int(state.get("received", 0)),
                         "error": state.get("error")})
    finest_row = next((row for row in sorted(rows, key=lambda r: -r["samples_per_degree"])
                       if row["installed"]), None)
    for row in rows:
        row["in_use"] = finest_row is not None and row["id"] == finest_row["id"]
    return rows


def start_download(pack_id: str) -> None:
    """Download a pack in the background (the author clicked Download)."""
    row = _entry(pack_id)
    if not row.get("sha256") or not int(row.get("size") or 0):
        raise ValueError(Text("This height pack is not published yet."))
    with _LOCK:
        if _STATE.get(pack_id, {}).get("phase") == "downloading":
            return
        cancel = threading.Event()
        _STATE[pack_id] = {"phase": "downloading", "received": 0, "error": None, "cancel": cancel}
    threading.Thread(target=_download, args=(row, cancel), daemon=True,
                     name=f"cartovox-{pack_id}").start()


def cancel_download(pack_id: str) -> None:
    with _LOCK:
        state = _STATE.get(pack_id)
        if state and state.get("phase") == "downloading":
            state["cancel"].set()


def remove(pack_id: str) -> None:
    """Remove an installed pack (and stop its download, if one runs)."""
    row = _entry(pack_id)
    cancel_download(pack_id)
    path = folder() / row["filename"]
    with _PACKS_LOCK:
        _PACKS.clear()
    if path.is_file() and not path.is_symlink():
        path.unlink()
    with _LOCK:
        _STATE.pop(pack_id, None)


def _set(pack_id: str, **changes) -> None:
    with _LOCK:
        _STATE.setdefault(pack_id, {}).update(changes)


def _download(row: dict, cancel: threading.Event) -> None:
    """Stream to a private temporary file beside the target, hashing as it
    goes; installed only when the size and SHA-256 the app carries agree.
    A cancel or any failure removes the temporary file: nothing installed."""
    pack_id, size = row["id"], int(row["size"])
    temporary = None
    try:
        target_folder = folder()
        target_folder.mkdir(parents=True, exist_ok=True)
        if target_folder.is_symlink():
            raise OSError("the height pack folder is a symbolic link")
        handle, name = tempfile.mkstemp(prefix=".download-", suffix=".part", dir=target_folder)
        temporary = Path(name)
        digest, received = hashlib.sha256(), 0
        with os.fdopen(handle, "wb") as stream, _open(row["url"]) as response:
            while True:
                if cancel.is_set():
                    raise _Cancelled
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                received += len(chunk)
                if received > size:
                    raise ValueError(DAMAGED)
                digest.update(chunk)
                stream.write(chunk)
                _set(pack_id, received=received)
        if cancel.is_set():
            raise _Cancelled
        if received != size or digest.hexdigest() != row["sha256"]:
            raise ValueError(DAMAGED)
        Pack(temporary)  # a readable pack, not only the right bytes
        replace_file(temporary, target_folder / row["filename"])
        temporary = None
        with _PACKS_LOCK:
            _PACKS.clear()
        _set(pack_id, phase="idle", received=size, error=None)
    except _Cancelled:
        _set(pack_id, phase="idle", received=0, error=None)
    except ValueError as error:
        _set(pack_id, phase="error", received=0,
             error=error.args[0] if error.args and isinstance(error.args[0], Text) else DAMAGED)
    except Exception:  # noqa: BLE001 - any network or disk failure leaves nothing installed
        _set(pack_id, phase="error", received=0,
             error=Text("The download stopped before it finished. Nothing was installed."))
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass


DAMAGED = Text("The download was damaged or did not come from CartoVox. Nothing was installed.")


class _Cancelled(Exception):
    pass

"""The dashboard's files, from the source folder or from the sealed pack.

A source checkout serves ``web/`` as it is. An installed build ships the
same files comment-stripped and sealed in one ``web.pack`` (built by
``desktop/build/web_pack.py``), so the installation folder holds no readable
interface code; only ``web/vendor/`` -- the third-party libraries and fonts,
which carry their own licences -- stays loose beside it.

The seal is a keyed stream cipher over a zip archive. It is not meant to
resist someone who takes the app apart; it keeps the code from being read by
anyone who merely opens the folder.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import io
import os
import posixpath
import threading
import zipfile
from typing import Optional, Tuple

from .paths import resource_path
from .windows_safe import open_shared

PACK_NAME = "web.pack"
PACK_ENV = "CARTOVOX_WEB_PACK"
MAGIC = b"CVXWEB2\n"
_LEGACY_MAGIC = b"CVXWEB1\n"
NONCE_BYTES = 16
_BLOCK = 64 * 1024
_HEADER = len(MAGIC) + NONCE_BYTES
_KEY = hashlib.sha256(b"CartoVox Delta interface pack, version 1").digest()


@lru_cache(maxsize=8)
def _block_stream(nonce: bytes, number: int) -> bytes:
    return hashlib.shake_256(_KEY + nonce + number.to_bytes(8, "little")).digest(_BLOCK)


def _xor(data: bytes, mask: bytes) -> bytes:
    return (int.from_bytes(data, "little") ^ int.from_bytes(mask, "little")).to_bytes(len(data), "little")


def _transform(data: bytes, nonce: bytes, offset: int = 0) -> bytes:
    """A ZIP read can start in any block without decoding the ones before it."""
    result = bytearray()
    while len(result) < len(data):
        index = len(result)
        block, start = divmod(offset + index, _BLOCK)
        count = min(_BLOCK - start, len(data) - index)
        mask = _block_stream(nonce, block)[start:start + count]
        result.extend(_xor(data[index:index + count], mask))
    return bytes(result)


def seal(archive: bytes, nonce: Optional[bytes] = None) -> bytes:
    nonce = nonce if nonce is not None else os.urandom(NONCE_BYTES)
    if len(nonce) != NONCE_BYTES:
        raise ValueError("Invalid interface pack nonce")
    return MAGIC + nonce + _transform(archive, nonce)


def unseal(data: bytes) -> bytes:
    if len(data) < _HEADER:
        raise ValueError("Not a CartoVox interface pack")
    nonce, body = data[len(MAGIC):_HEADER], data[_HEADER:]
    if data.startswith(_LEGACY_MAGIC):
        return _xor(body, hashlib.shake_256(_KEY + nonce).digest(len(body)))
    if not data.startswith(MAGIC):
        raise ValueError("Not a CartoVox interface pack")
    return _transform(body, nonce)


class _PackStream(io.BufferedIOBase):
    """The sealed file's ZIP bytes, seekable at the offsets in its directory."""

    def __init__(self, source, nonce: bytes):
        self.source = source
        self.nonce = nonce

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.source.tell() - _HEADER

    def seek(self, offset, whence=os.SEEK_SET):
        position = self.source.seek(offset + _HEADER if whence == os.SEEK_SET else offset, whence)
        if position < _HEADER:
            raise OSError("Seek before the start of the interface archive")
        return position - _HEADER

    def read(self, size=-1):
        offset = self.tell()
        return _transform(self.source.read(size), self.nonce, offset)

    def close(self):
        self.source.close()
        super().close()


def _open_pack(path: str) -> zipfile.ZipFile:
    source = open_shared(path, "rb")
    try:
        header = source.read(_HEADER)
        if header.startswith(_LEGACY_MAGIC):
            with source:
                return zipfile.ZipFile(io.BytesIO(unseal(header + source.read())))
        if len(header) != _HEADER or not header.startswith(MAGIC):
            raise ValueError("Not a CartoVox interface pack")
        return zipfile.ZipFile(_PackStream(source, header[len(MAGIC):]))
    except BaseException:
        source.close()
        raise


def _clean_relative(relative: str) -> Optional[str]:
    text = str(relative or "").replace("\\", "/").lstrip("/")
    if not text or "\x00" in text:
        return None
    normal = posixpath.normpath(text)
    if normal.startswith("../") or normal == ".." or normal.startswith("/"):
        return None
    return normal


def _file_etag(stat: os.stat_result) -> str:
    return f'"{stat.st_size:x}-{stat.st_mtime_ns:x}"'


class WebAssets:
    """Read one dashboard file: ``(bytes, etag)`` or None."""

    def __init__(self, web_dir: str, pack_path: Optional[str] = None):
        self.web_dir = os.path.realpath(web_dir)
        self.pack_path = pack_path
        self._archive: Optional[zipfile.ZipFile] = None
        self._lock = threading.Lock()

    @classmethod
    def default(cls) -> "WebAssets":
        override = os.environ.get(PACK_ENV, "").strip()
        pack = override or str(resource_path(PACK_NAME))
        return cls(str(resource_path("web")), pack if os.path.isfile(pack) else None)

    @property
    def packed(self) -> bool:
        return self.pack_path is not None

    def _open(self) -> zipfile.ZipFile:
        with self._lock:
            if self._archive is None:
                self._archive = _open_pack(self.pack_path)
            return self._archive

    def read(self, relative: str) -> Optional[Tuple[bytes, str]]:
        name = _clean_relative(relative)
        if name is None:
            return None
        if self.pack_path is not None:
            archive = self._open()
            try:
                info = archive.getinfo(name)
            except KeyError:
                info = None
            if info is not None:
                body = archive.read(info)
                return body, f'"p{info.CRC:08x}-{info.file_size:x}"'
        path = os.path.realpath(os.path.join(self.web_dir, name))
        if not path.startswith(self.web_dir + os.sep) or not os.path.isfile(path):
            return None
        stat = os.stat(path)
        with open(path, "rb") as handle:
            body = handle.read()
        return body, _file_etag(stat)

    def tag(self, relative: str) -> Optional[str]:
        """The validator ``read`` would give the file, without reading it:
        what the page's versioned URL for it names (studio.py
        ``versioned_page``). None for a file this source cannot serve."""
        name = _clean_relative(relative)
        if name is None:
            return None
        if self.pack_path is not None:
            try:
                info = self._open().getinfo(name)
            except KeyError:
                info = None
            if info is not None:
                return f'"p{info.CRC:08x}-{info.file_size:x}"'
        path = os.path.realpath(os.path.join(self.web_dir, name))
        if not path.startswith(self.web_dir + os.sep):
            return None
        try:
            stat = os.stat(path)
        except OSError:
            return None
        return _file_etag(stat) if os.path.isfile(path) else None

    def names(self) -> list:
        """Every file this source can serve, relative, sorted."""
        found = set()
        if self.pack_path is not None:
            found.update(info.filename for info in self._open().infolist()
                         if not info.is_dir())
        for folder, _dirs, files in os.walk(self.web_dir):
            for file in files:
                found.add(os.path.relpath(os.path.join(folder, file), self.web_dir)
                          .replace(os.sep, "/"))
        return sorted(found)

"""Transport policy shared by every CartoVox HTTP route."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import hmac
import json
import os
import urllib.parse
from typing import Any

from world.import_limits import TRACING_DRAFT_BYTES
from world.ui_text import Text, error_body


SESSION_HEADER = "X-Atlas-Session"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
MAX_JSON_BODY_BYTES = 36 * 1024 * 1024
MAX_SETTLEMENT_JSON_BODY_BYTES = 64 * 1024 * 1024  # 48 MiB source plus encoded PNG.
# A city save: its header, terrain and changed district chunks, each gzipped
# and base64 (world/city_document.py). A two-million-person city in one
# district is about 40 MB of it.
MAX_CITY_JSON_BODY_BYTES = 96 * 1024 * 1024
# A tracing draft carries the picture being traced, as large as the importer
# accepts (world/import_limits.py); a drawing draft has no such picture.
MAX_TRACING_DRAFT_BODY_BYTES = TRACING_DRAFT_BYTES + 1024 * 1024
MAX_DRAWING_DRAFT_BODY_BYTES = 96 * 1024 * 1024
MAX_OUTLINE_JSON_BODY_BYTES = 44 * 1024 * 1024  # 32 MB image encoded as base64.
# A manuscript arrives base64-encoded inside its JSON body, which costs a third
# again on top of the file. The general 36 MB ceiling capped an import at about
# a 26 MB file; that is under a heavily-edited novel with a cover image in it,
# and the author met a refusal that talked about request bodies.
MAX_WRITING_IMPORT_BODY_BYTES = 176 * 1024 * 1024  # a 128 MB file, base64.
# One portable structure (16 MiB) with up to 128 MiB of artwork originals,
# base64: what a map loads (render-structures.js PORTABLE_FILE_BYTES) a
# structure library imports too, one entry to a request if it must.
MAX_STRUCTURE_LIBRARY_BODY_BYTES = 192 * 1024 * 1024
MAX_ATLAS_COLLECTION_BODY_BYTES = 704 * 1024 * 1024  # 512 MiB collection, base64 and metadata.
MAX_SCENE_BACKUP_BODY_BYTES = 1408 * 1024 * 1024  # 1 GiB scene/tree backup, base64.
MAX_PROJECT_BACKUP_BYTES = 20 * 1024 * 1024 * 1024


@dataclass(frozen=True)
class RequestPolicyError:
    message: str
    status: int

    @property
    def body(self) -> dict[str, Any]:
        # A message written as a world/ui_text Text is said in the reader's
        # language beside its English.
        return error_body(self.message) if isinstance(self.message, Text) else {"error": self.message}


def request_origin(value: str) -> tuple[str, int] | None:
    """Return a validated loopback host/port pair from Host or Origin."""

    try:
        parsed = urllib.parse.urlsplit(
            value if "://" in value else f"//{value}")
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return None
    if hostname not in LOOPBACK_HOSTS or port is None:
        return None
    return hostname, port


def trusted_host(headers: Mapping[str, str], server_port: int) -> bool:
    authority = request_origin(headers.get("Host", ""))
    return bool(authority and authority[1] == int(server_port))


def cross_site_read(headers: Mapping[str, str], server_port: int) -> bool:
    """True when a browser says another site asked for this API read.

    A GET needs no session token, and some GETs write: exports, zips and
    cached previews. Any web page could fire one with ``<img src=...>`` at
    the local port, because the Host header alone does not say who asked.
    Browsers state it in ``Sec-Fetch-Site`` and, for scripted requests,
    ``Origin``; only the dashboard's own origin and a typed address
    (``none``) may read. Clients that send neither header -- the desktop
    shell's own health checks, scripts, tests -- are not browsers on a
    foreign page and pass.
    """

    site = str(headers.get("Sec-Fetch-Site", "") or "").strip().lower()
    if site and site not in ("same-origin", "none"):
        return True
    origin = headers.get("Origin")
    if origin:
        authority = request_origin(origin)
        if not authority or authority[1] != int(server_port):
            return True
    return False


def mutation_error(headers: Mapping[str, str], server_port: int,
                   expected_token: str) -> RequestPolicyError | None:
    """Authorize a same-process local mutation or return its stable refusal."""

    if not trusted_host(headers, server_port):
        return RequestPolicyError("Untrusted local request host", 403)
    origin = headers.get("Origin")
    if origin:
        authority = request_origin(origin)
        if not authority or authority[1] != int(server_port):
            return RequestPolicyError(
                "Cross-origin requests are not supported", 403)
    supplied = headers.get(SESSION_HEADER, "")
    if not expected_token or not hmac.compare_digest(
            supplied, expected_token):
        return RequestPolicyError(
            "Missing or invalid CartoVox session token", 403)
    return None


def content_length(headers: Mapping[str, str]) -> tuple[int | None,
                                                         RequestPolicyError | None]:
    raw = headers.get("Content-Length", "0")
    try:
        length = int(raw)
    except (TypeError, ValueError):
        return None, RequestPolicyError(
            "Content-Length must be a number", 400)
    if length < 0:
        return None, RequestPolicyError(
            "Content-Length must not be negative", 400)
    return length, None


def decode_json_object(raw: bytes) -> tuple[dict[str, Any] | None,
                                            RequestPolicyError | None]:
    if not raw:
        return {}, None
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, RequestPolicyError(
            "Request body is not valid JSON", 400)
    if not isinstance(body, dict):
        return None, RequestPolicyError(
            "Request body must be a JSON object", 400)
    return body, None


_SHEET_DIR_OVERRIDE: ContextVar[tuple[str, str] | None] = ContextVar(
    "cvx_sheet_dir_override", default=None)


@contextmanager
def scoped_sheet_directory(world_id: str, sheet_dir: str) -> Iterator[None]:
    """Scope ``resolve_world_directory`` to a validated ring sheet subfolder."""
    token = _SHEET_DIR_OVERRIDE.set((str(world_id), os.path.realpath(sheet_dir)))
    try:
        yield
    finally:
        _SHEET_DIR_OVERRIDE.reset(token)


def resolve_world_directory(root: str, world_id: str, *,
                            must_exist: bool = True
                            ) -> tuple[str | None, RequestPolicyError | None]:
    """Resolve one immediate child of the library without path traversal."""

    worlds_root = os.path.realpath(root)
    candidate = os.path.realpath(os.path.join(worlds_root, str(world_id)))
    if os.path.dirname(candidate) != worlds_root:
        return None, RequestPolicyError("Invalid world", 400)
    if must_exist and not os.path.isdir(candidate):
        # A world whose folder moved to follow its name is still found by
        # the id a link, a bookmark or another window still holds.
        from world.world_move import resolve_alias
        moved = resolve_alias(worlds_root, str(world_id))
        candidate = os.path.realpath(os.path.join(worlds_root, moved or world_id))
        if os.path.dirname(candidate) != worlds_root:
            return None, RequestPolicyError("Invalid world", 400)
        if not os.path.isdir(candidate):
            # The lookup may have waited for a refused move to restore the
            # original folder, or for a move back to this particular name.
            return None, RequestPolicyError(Text("World not found"), 404)
    override = _SHEET_DIR_OVERRIDE.get()
    if (override is not None and override[0] == str(world_id)
            and override[1].startswith(candidate + os.sep)
            and (not must_exist or os.path.isdir(override[1]))):
        candidate = override[1]
    if must_exist:
        # Its own biomes are the table of this request's work before the
        # route reads any of its maps, names or keys (world/custom_biomes.py;
        # each request runs in a context of its own, studio.py).
        from world.custom_biomes import use_world
        try:
            use_world(candidate)
        except (OSError, ValueError, TypeError, KeyError):
            pass
    return candidate, None

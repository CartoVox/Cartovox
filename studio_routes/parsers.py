"""Shared, transport-neutral request validation for local Studio routes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TypeAlias


JsonObject: TypeAlias = dict[str, Any]
QueryParams: TypeAlias = Mapping[str, Sequence[str]]


@dataclass(frozen=True)
class JsonResponse:
    """A JSON payload plus the HTTP status the compatibility handler sends."""

    body: JsonObject
    status: int = 200
    body_etag: bool = False
    cache_control: str = "no-store"
    headers: Mapping[str, str] | None = None


@dataclass(frozen=True)
class BinaryResponse:
    """An in-memory response whose transport metadata remains explicit."""

    body: bytes
    content_type: str
    status: int = 200
    cache_control: str | None = "no-cache"
    body_etag: bool = False
    etag: str | None = None
    #: The name a download saves as (``Content-Disposition``); None shows it.
    download_name: str | None = None


@dataclass(frozen=True)
class FileResponse:
    """A validated local file plus its download and cache contract."""

    path: str
    status: int = 200
    download_name: str | None = None
    content_type: str | None = None
    cache_control: str = "no-cache"
    etag: str | None = None
    #: Serve under ``Content-Security-Policy: sandbox``: for files a world
    #: folder holds but CartoVox did not necessarily write, so an HTML or SVG
    #: page that arrived inside a shared project cannot run as the dashboard.
    sandboxed: bool = False
    #: A one-off file written for this download, removed once it is sent.
    remove_after: bool = False


RouteResponse: TypeAlias = JsonResponse | BinaryResponse | FileResponse


class RequestValidationError(ValueError):
    """A client-correctable request error with stable user-facing copy."""

    def __init__(self, message: str, *, status: int = 400) -> None:
        super().__init__(message)
        self.status = status

    def response(self) -> JsonResponse:
        return JsonResponse({"error": str(self)}, self.status)


def query_value(query: QueryParams, name: str,
                default: str | None = None) -> str | None:
    """Return the first query value, matching ``parse_qs`` route semantics."""

    values = query.get(name) or ()
    return str(values[0]) if values else default


def query_flag(query: QueryParams, name: str,
               default: bool = False) -> bool:
    """Read the boolean spellings accepted by every Studio query route."""

    raw = query_value(query, name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return True if normalized == "" else default


def optional_object(body: Mapping[str, Any], name: str, *,
                    label: str) -> JsonObject:
    """Return an optional JSON object or raise a stable validation error."""

    value = body.get(name)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise RequestValidationError(f"{label} must be an object")
    return value


def optional_object_or_none(body: Mapping[str, Any], name: str, *,
                            label: str) -> JsonObject | None:
    """Return a nullable JSON object while rejecting every other container."""

    value = body.get(name)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise RequestValidationError(f"{label} must be an object")
    return value


def optional_list(body: Mapping[str, Any], name: str, *,
                  label: str) -> list[Any]:
    """Return an optional JSON list or raise a stable validation error."""

    value = body.get(name)
    if value is None:
        return []
    if not isinstance(value, list):
        raise RequestValidationError(f"{label} must be a list")
    return value


def error_text(error: BaseException) -> str:
    """Return an exception message without ``KeyError`` repr punctuation."""

    if isinstance(error, KeyError) and error.args:
        return str(error.args[0])
    return str(error)

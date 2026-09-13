"""Storage breakdown, retention policy, and preview-first cache cleanup."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import JsonResponse, QueryParams, query_flag
from world import storage
from world.manager import worlds_dir
from world import paths


def get_storage(query: QueryParams) -> JsonResponse:
    """Report where CartoVox-owned bytes live, enforcing retention first."""

    report = storage.storage_report(worlds_dir(), str(paths.data_root()))
    if query_flag(query, "enforce", False):
        report["retention"] = storage.enforce_retention(
            worlds_dir(), str(paths.data_root()))
        report = storage.storage_report(worlds_dir(), str(paths.data_root())) | {
            "retention": report["retention"]}
    return JsonResponse(report)


def get_storage_policy() -> JsonResponse:
    return JsonResponse({
        "policy": storage.read_policy(str(paths.data_root())),
        "limits": {
            "cache_max_bytes": [storage.MIN_CACHE_MAX_BYTES,
                                storage.MAX_CACHE_MAX_BYTES],
            "cache_max_age_days": [storage.MIN_CACHE_MAX_AGE_DAYS,
                                   storage.MAX_CACHE_MAX_AGE_DAYS],
        },
    })


def post_storage_policy(body: Mapping[str, Any]) -> JsonResponse:
    updates = {}
    for key in ("cache_max_bytes", "cache_max_age_days"):
        if key in body:
            try:
                updates[key] = int(body[key])
            except (TypeError, ValueError):
                return JsonResponse({"error": f"{key} must be a number"}, 400)
    for key in ("auto_evict", "backups_include_cache"):
        if key in body:
            updates[key] = bool(body[key])
    policy = storage.write_policy(updates, str(paths.data_root()))
    return JsonResponse({"policy": policy, "saved": True})


def _plan_arguments(body: Mapping[str, Any]) -> dict[str, Any]:
    world_ids = body.get("world_ids")
    if world_ids is not None and not isinstance(world_ids, list):
        raise ValueError("world_ids must be a list")
    categories = body.get("categories") or ["derived_cache"]
    if not isinstance(categories, list):
        raise ValueError("categories must be a list")
    older = body.get("older_than_days")
    if older is not None:
        older = int(older)
    return {
        "world_ids": [str(item) for item in world_ids]
        if world_ids is not None else None,
        "categories": tuple(str(item) for item in categories),
        "older_than_days": older,
    }


def post_storage_cleanup_preview(body: Mapping[str, Any]) -> JsonResponse:
    """List every file a cleanup would remove before anything is deleted."""

    try:
        plan = storage.plan_cleanup(worlds_dir(), **_plan_arguments(body))
    except (TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 400)
    return JsonResponse(plan)


def post_storage_cleanup(body: Mapping[str, Any]) -> JsonResponse:
    """Remove exactly the previewed files; a stale preview is refused."""

    if not body.get("plan_token"):
        return JsonResponse(
            {"error": "Preview the cleanup before removing anything."}, 400)
    try:
        arguments = _plan_arguments(body)
        result = storage.apply_cleanup(
            {"plan_token": body["plan_token"], **arguments}, worlds_dir())
    except (TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, 409)
    return JsonResponse(result)

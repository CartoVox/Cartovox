"""Very large maps of a continent, a region or the whole world (world/large_maps.py).

* ``GET …/large-map/plan?number=N&size=…&view=…&format=…&layers=…``: the
  picture's size and the export's estimate (time, disk, memory), with
  ``fits`` and the refusal when it will not fit this machine; a region is
  ``region=<id>&level=<level>`` instead of ``number``, and the whole world
  ``scope=world&projection=<id>``.
* ``POST …/large-map/export`` (the same choices as JSON): the export as a
  background job; its outputs carry the download address.
* ``GET …/large-map/download?id=<export id>``: the finished file, under a
  name that ends in its format's extension.
* ``GET …/large-map/latest?number=N`` (or ``region=…&level=…``, or
  ``scope=world``): the newest finished export of that map still kept, so
  the panel offers its file again however it was left.
* ``POST …/large-map/preview`` (the same choices as JSON): Render Studio's
  live preview of a closer map's sheet, a small PNG drawn on the spot.
* ``GET …/large-map/sheet?number=N`` (or ``region=…``) and ``POST
  …/large-map/sheet`` (``{"subject", "sheet"}``): the art direction, painting
  and artwork Render Studio keeps for a closer map (world/closer_sheet.py).
* ``POST …/large-map/oblique`` (``{"id", "pitch", "relief", "shade", "sky"}``):
  tilt a finished sheet; ``GET …/large-map/oblique?id=…`` serves the picture.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any
import zipfile

from studio_routes.parsers import FileResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query
from world.ui_text import Text, error_body


def request_from_query(query: Query) -> dict[str, Any]:
    """The export choices a plan's query string carries, as the export's body."""
    region = query_value(query, "region")
    subject: dict[str, Any] = ({"kind": "region", "id": region,
                                "level": query_value(query, "level", "standard")}
                               if region else {"kind": "continent",
                                               "number": query_value(query, "number", "")})
    if query_value(query, "scope") == "world":
        # The whole world, in one of the World map's projections.
        subject = {"kind": "world", "projection": query_value(query, "projection", "")}
    body: dict[str, Any] = {"subject": subject}
    for key in ("size", "format", "view", "season", "text_scale", "title", "peak_heights"):
        value = query_value(query, key)
        if value not in (None, ""):
            body[key] = value
    layers = query_value(query, "layers")
    if layers is not None:
        body["layers"] = [name for name in str(layers).split(",") if name and name != "none"]
    return body


def _answer(read: Callable[[], RouteResponse]) -> RouteResponse:
    from world.continents import ContinentsUnavailable
    try:
        return read()
    except ContinentsUnavailable as exc:
        return JsonResponse({**error_body(exc), "needs_update": True}, 409)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except LookupError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except (ValueError, TypeError, EOFError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 503)


def get_large_map_plan(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    """What a large map export will make and what it will take."""
    from world.glyph_fallback import with_script_font_notice
    from world.large_maps import plan
    from world.ui_text import sidecars
    return _answer(lambda: JsonResponse(sidecars(with_script_font_notice(
        plan(world_dir, request_from_query(query)), world_dir))))


def _download(world_dir: str, export_id: str) -> RouteResponse:
    """The file and the name it was given when it was made (a name ending in
    its format's extension, world/download_names.py)."""
    from world.large_maps import FORMATS, finished_file
    path, name = finished_file(world_dir, export_id)
    return FileResponse(path, download_name=name, content_type=FORMATS.get(path.rsplit(".", 1)[-1]))


def get_large_map_download(_world_id: str, world_dir: str, query: Query,
                           _params: Mapping[str, str]) -> RouteResponse:
    """A finished large map."""
    return _answer(lambda: _download(world_dir, query_value(query, "id", "") or ""))


def get_large_map_latest(world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> RouteResponse:
    """The newest finished large map of a continent, a region or the whole
    world still kept (``latest`` is null when there is none): the panel
    offers it again when it opens."""
    from world.large_maps import latest_file
    return _answer(lambda: JsonResponse({"latest": latest_file(
        world_dir, world_id, request_from_query(query)["subject"])}))


def get_large_map_poster(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> RouteResponse:
    """A finished raster large map printed across A4 or Letter pages
    (world/poster_print.py), as a PDF."""
    def read() -> RouteResponse:
        import os
        from world import poster_print
        from world.large_maps import finished_file
        path, name = finished_file(world_dir, query_value(query, "id", "") or "")
        if not path.endswith(".png"):
            raise ValueError("Only a PNG large map prints as a poster")
        chosen = poster_print.options(lambda key, default: query_value(query, key, default))
        data, shape = poster_print.tile(poster_print.open_picture(path), title=name.rsplit(".", 1)[0], **chosen)
        target = os.path.join(os.path.dirname(path), f"poster-{shape['paper']}-{shape['across']}x{shape['down']}.pdf")
        with open(target, "wb") as stream:
            stream.write(data)
        return FileResponse(target, download_name=f"{name.rsplit('.', 1)[0]} poster {shape['across']}x{shape['down']}.pdf",
                            content_type="application/pdf")
    return _answer(read)


def post_large_map_preview(_world_id: str, world_dir: str, body: Mapping[str, Any],
                           _context: Mapping[str, Callable[..., Any]]) -> RouteResponse:
    """Render Studio's live preview of a continent, region or disc sheet:
    the export's choices drawn small, as a PNG (world/large_maps.preview)."""
    from studio_routes.parsers import BinaryResponse
    from world.large_maps import preview
    return _answer(lambda: BinaryResponse(preview(world_dir, body or {}), content_type="image/png",
                                          cache_control="no-store"))


def post_large_map_export(world_id: str, world_dir: str, body: Mapping[str, Any],
                          context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    """Export a large map in the background. A request that will not fit
    this machine's disk or memory is refused with its estimate."""
    from world.jobs import JobLaunch
    from world.large_maps import new_export_id, plan, run_job
    from world.manifest import load_manifest
    answer: dict[str, Any] = {}

    def read() -> RouteResponse:
        answer.update(plan(world_dir, body or {}))
        return JsonResponse({})

    failed = _answer(read)
    if failed.status != 200:
        return failed
    estimate = answer["estimate"]
    from studio_routes.job_costs import precheck

    if not estimate["fits"] and estimate["refusal"]["reason"] == "disk":
        return JsonResponse({"error": estimate["refusal"]["message"], "refused": True,
                             "estimate": estimate}, 409)
    checked = precheck(body, answer["cost"])
    if checked is not None:
        return JsonResponse({**checked.body, "estimate": estimate}, checked.status)
    request = answer["request"]
    export_id = new_export_id()
    manifest = load_manifest(world_dir) or {}
    launch = context.get("launch")
    if launch is None:
        raise RuntimeError("Job route lacks context launch")
    payload, status = launch(JobLaunch(
        world_id=world_id, seed=manifest.get("seed"),
        preset=str(manifest.get("preset") or "balanced"),
        first_line=(f"[   0.0s] exporting a {request['long_px']}-pixel {request['format'].upper()} "
                    f"of {answer['subject']['name']}"),
        first_step=Text("Placing the names and symbols…"),
        runner=lambda handle: run_job(handle, world_dir, world_id, request, export_id),
        kind="large_map_export", cancellable=True,
        # Nothing of the world is written: the file goes in its export cache.
        world_dir=None,
        memory_estimate_bytes=int(estimate["peak_bytes"]),
        started_response={"export_id": export_id, "estimate": estimate,
                          "width": answer["width"], "height": answer["height"]}))
    return JsonResponse(payload, status)


def _subject(world_dir: str, raw: Any) -> dict[str, Any]:
    """A closer map's subject, checked; the whole world has no sheet."""
    from world.large_maps import clean_request
    subject = clean_request({"subject": raw})["subject"]
    if subject["kind"] == "world":
        raise ValueError("Render Studio keeps the whole world's art in its map document")
    return subject


def get_large_map_sheet(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    """The art direction, painting and artwork kept for a closer map's sheet."""
    from world import closer_sheet
    return _answer(lambda: JsonResponse({"sheet": closer_sheet.load(
        world_dir, _subject(world_dir, request_from_query(query)["subject"]))}))


def post_large_map_sheet(_world_id: str, world_dir: str, body: Mapping[str, Any],
                         _context: Mapping[str, Callable[..., Any]]) -> RouteResponse:
    """Keep a closer map's art direction, painting and artwork."""
    from world import closer_sheet
    body = body or {}
    return _answer(lambda: JsonResponse({"sheet": closer_sheet.save(
        world_dir, _subject(world_dir, body.get("subject") or {}), body.get("sheet"))}))


def post_large_map_oblique(_world_id: str, world_dir: str, body: Mapping[str, Any],
                           _context: Mapping[str, Callable[..., Any]]) -> RouteResponse:
    """Tilt a finished closer-map sheet and report what the camera did; the
    picture comes back through the GET beside it."""
    from world import closer_sheet, oblique

    def number(key: str, fallback: float) -> float:
        raw = (body or {}).get(key)
        if raw in (None, ""):
            return fallback
        try:
            return float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be a number") from None

    return _answer(lambda: JsonResponse(closer_sheet.oblique(
        world_dir, str((body or {}).get("id") or ""),
        pitch_deg=number("pitch", oblique.DEFAULT_PITCH_DEGREES),
        relief_share=number("relief", oblique.DEFAULT_RELIEF_SHARE),
        face_shade=number("shade", oblique.DEFAULT_FACE_SHADE),
        sky=str((body or {}).get("sky") or "clear"))))


def get_large_map_oblique(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> RouteResponse:
    """The tilted picture of a finished closer-map sheet."""
    from world import closer_sheet
    return _answer(lambda: FileResponse(
        closer_sheet.oblique_file(world_dir, query_value(query, "id", "") or ""),
        content_type="image/png", cache_control="private, no-cache, must-revalidate"))

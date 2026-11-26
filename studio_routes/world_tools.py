"""Saved-world Render Studio and tester-report GET/download adapters."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import os
import re

from studio_routes.parsers import FileResponse, JsonResponse, RouteResponse
from studio_routes.request import resolve_world_directory
from world.ui_text import Text, error_body


Query = Mapping[str, Sequence[str]]
Context = Mapping[str, Callable[[str], Mapping]]
RouteAdapter = Callable[
    [str, str, Query, Mapping[str, str], Context], RouteResponse]


@dataclass(frozen=True)
class WorldToolRoute:
    """One world-scoped tool read rooted at a validated saved world."""

    pattern: str
    expression: re.Pattern[str]
    adapter: RouteAdapter


def _world_route(pattern: str, suffix: str,
                 adapter: RouteAdapter) -> WorldToolRoute:
    return WorldToolRoute(
        pattern=pattern,
        expression=re.compile(
            rf"^/api/worlds/(?P<world_id>[^/]+)/{suffix}$"),
        adapter=adapter,
    )


def _query_value(query: Query, name: str) -> str:
    values = query.get(name) or ()
    return str(values[0]) if values else ""


def get_map_documents(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str], _context: Context) -> JsonResponse:
    from world import map_documents
    try:
        identifier = _query_value(query, "id")
        if not identifier:
            return JsonResponse(map_documents.list_documents(world_dir))
        revision = _query_value(query, "revision")
        return JsonResponse({"document": map_documents.read_document(
            world_dir, identifier, int(revision) if revision else None)})
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_render_list(_world_id: str, world_dir: str, _query: Query,
                    _params: Mapping[str, str],
                    _context: Context) -> JsonResponse:
    from world import render_studio
    return JsonResponse({"renders": render_studio.list_renders(world_dir)})


def get_render_job(world_id: str, _world_dir: str, _query: Query,
                   _params: Mapping[str, str], context: Context) -> JsonResponse:
    supplier = context.get("render_job")
    if supplier is None:
        raise RuntimeError("Render Studio job route lacks job context")
    return JsonResponse(dict(supplier(world_id)))


def get_render_view(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str],
                    _context: Context) -> RouteResponse:
    from world import render_studio
    try:
        bundle = render_studio.resolve_render(
            world_dir, _query_value(query, "name"))
        target = render_studio.ensure_composite(bundle)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 409)
    return FileResponse(
        target, content_type="image/png",
        cache_control="private, no-cache, must-revalidate")


def get_render_oblique(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str],
                       _context: Context) -> RouteResponse:
    """The oblique picture a POST built, served back without rebuilding it."""
    from world import render_studio
    try:
        bundle = render_studio.resolve_render(
            world_dir, _query_value(query, "name"))
    except (FileNotFoundError, ValueError) as exc:
        return JsonResponse(error_body(exc), 404)
    target = os.path.join(bundle, render_studio.OBLIQUE_FILENAME)
    if not os.path.isfile(target):
        return JsonResponse(
            error_body(Text("This render has no oblique view yet")), 404)
    return FileResponse(
        target, content_type="image/png",
        cache_control="private, no-cache, must-revalidate")


def get_render_download(world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str],
                        _context: Context) -> RouteResponse:
    from world import render_studio
    name = _query_value(query, "name")
    try:
        bundle = render_studio.resolve_render(world_dir, name)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    if not os.path.isdir(bundle):
        return JsonResponse(error_body(Text("No such render")), 404)
    target = bundle + ".zip"
    try:
        render_studio.archive(bundle, target)
    except OSError as exc:
        return JsonResponse(error_body(exc), 400)
    from world.world_ids import export_stem
    return FileResponse(target, download_name=f"{export_stem(world_dir)}_{name}.zip")


def get_render_psd(_world_id: str, world_dir: str, query: Query,
                   _params: Mapping[str, str],
                   _context: Context) -> RouteResponse:
    """A finished render as one layered Photoshop file, written for this
    download and removed once it is sent: an 8K stack is hundreds of
    megabytes that the bundle already holds as PNGs."""
    import tempfile
    from world import render_psd, render_studio
    name = _query_value(query, "name")
    try:
        bundle = render_studio.resolve_render(world_dir, name)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    if not os.path.isdir(bundle):
        return JsonResponse(error_body(Text("No such render")), 404)
    descriptor, target = tempfile.mkstemp(
        prefix=".layers-", suffix=".psd", dir=os.path.dirname(bundle))
    os.close(descriptor)
    try:
        written = render_psd.bundle_psd(bundle, target)
    except FileNotFoundError as exc:
        os.unlink(target)
        return JsonResponse(error_body(exc), 404)
    except (OSError, TypeError, ValueError) as exc:
        os.unlink(target)
        return JsonResponse(error_body(exc), 409)
    from world.world_ids import export_stem
    suffix = "psb" if written["version"] == 2 else "psd"
    return FileResponse(target, download_name=f"{export_stem(world_dir)}_{name}.{suffix}",
                        content_type="image/vnd.adobe.photoshop", remove_after=True)


def get_tester_reports(_world_id: str, world_dir: str, _query: Query,
                       _params: Mapping[str, str],
                       _context: Context) -> JsonResponse:
    from world import tester_report
    return JsonResponse({"reports": tester_report.list_reports(world_dir)})


def get_tester_download(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str],
                        _context: Context) -> RouteResponse:
    from world import tester_report
    name = _query_value(query, "name")
    try:
        folder = tester_report.resolve_report(world_dir, name)
    except ValueError as exc:
        return JsonResponse(error_body(exc), 400)
    if not os.path.isdir(folder):
        return JsonResponse(error_body(Text("No such report")), 404)
    target = folder + ".zip"
    try:
        tester_report.archive(folder, target)
    except OSError as exc:
        return JsonResponse(error_body(exc), 400)
    return FileResponse(target, download_name=f"{name}.zip")


def get_unknown_tool(_world_id: str, _world_dir: str, _query: Query,
                     _params: Mapping[str, str],
                     _context: Context) -> JsonResponse:
    return JsonResponse(error_body(Text("Unknown API endpoint")), 404)


WORLD_TOOL_ROUTES = (
    _world_route("/api/worlds/{world_id}/map-documents", "map-documents", get_map_documents),
    _world_route("/api/worlds/{world_id}/render-studio/renders",
                 "render-studio/renders", get_render_list),
    _world_route("/api/worlds/{world_id}/render-studio/job",
                 "render-studio/job", get_render_job),
    _world_route("/api/worlds/{world_id}/render-studio/view",
                 "render-studio/view", get_render_view),
    _world_route("/api/worlds/{world_id}/render-studio/oblique",
                 "render-studio/oblique", get_render_oblique),
    _world_route("/api/worlds/{world_id}/render-studio/download",
                 "render-studio/download", get_render_download),
    _world_route("/api/worlds/{world_id}/render-studio/psd",
                 "render-studio/psd", get_render_psd),
    _world_route("/api/worlds/{world_id}/tester-report/reports",
                 "tester-report/reports", get_tester_reports),
    _world_route("/api/worlds/{world_id}/tester-report/download",
                 "tester-report/download", get_tester_download),
    # Keep the two historical wildcard identities governed as compatibility
    # fallbacks. Specific routes above always win; unknown tool actions retain
    # the established 404 rather than falling through to the world-detail GET.
    _world_route("/api/worlds/{world_id}/render-studio/{path}",
                 r"render-studio/(?P<path>[^/]+)", get_unknown_tool),
    _world_route("/api/worlds/{world_id}/tester-report/{path}",
                 r"tester-report/(?P<path>[^/]+)", get_unknown_tool),
)


def dispatch_world_tool_route(
    path: str,
    *,
    query: Query | None,
    worlds_root: str,
    context: Context | None = None,
) -> RouteResponse | None:
    """Dispatch a registered world-tool GET, or return None."""

    for route in WORLD_TOOL_ROUTES:
        match = route.expression.fullmatch(path)
        if match is None:
            continue
        params = match.groupdict()
        world_id = params["world_id"]
        world_dir, error = resolve_world_directory(worlds_root, world_id)
        if error:
            return JsonResponse(error.body, error.status)
        assert world_dir is not None
        return route.adapter(
            world_id, world_dir, query or {}, params, context or {})
    return None

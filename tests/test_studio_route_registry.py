from pathlib import Path
from studio_routes.scenes import SCENE_ROUTES
from studio_routes.collection import COLLECTION_ROUTES
from studio_routes.cities import CITY_ROUTES
from studio_routes.uploads import UPLOAD_ROUTES

from studio_routes.registry import (
    ACTION_ROUTES, EXACT_ROUTES, GLOBAL_JOB_ROUTES, HISTORY_ROUTES,
    LIBRARY_ROUTES, WORLD_ACTION_ROUTES, WORLD_EXPORT_ROUTES,
    WORLD_JOB_ROUTES, WORLD_MUTATION_ROUTES, WORLD_READ_ROUTES,
    WORLD_TOOL_ROUTES, dispatch_exact_route, route_inventory,
)
from studio_routes.request import (
    MAX_JSON_BODY_BYTES, content_length, decode_json_object, mutation_error,
    request_origin, resolve_world_directory, trusted_host,
)


def test_exact_registry_is_unique_and_inventory_matches_runtime():
    keys = [(route.method, route.path) for route in EXACT_ROUTES]
    assert len(keys) == len(set(keys))
    assert all(path.startswith("/api/") for _method, path in keys)
    dynamic = [
        ("GET", route.pattern)
        for route in (*WORLD_READ_ROUTES, *WORLD_EXPORT_ROUTES,
                      *WORLD_TOOL_ROUTES)
    ]
    dynamic.extend(
        (route.method, route.pattern) for route in WORLD_MUTATION_ROUTES)
    dynamic.extend((route.method, route.pattern) for route in LIBRARY_ROUTES)
    dynamic.extend((route.method, route.pattern) for route in HISTORY_ROUTES)
    dynamic.extend(
        ("POST", route.pattern)
        for route in (*ACTION_ROUTES, *WORLD_ACTION_ROUTES,
                      *GLOBAL_JOB_ROUTES, *WORLD_JOB_ROUTES))
    dynamic.append(("POST", "/api/project-backup/import"))
    dynamic.extend((*SCENE_ROUTES, *COLLECTION_ROUTES, *CITY_ROUTES, *UPLOAD_ROUTES))
    assert len(dynamic) == len(set(dynamic))
    assert {(row["method"], row["pattern"]) for row in route_inventory()} == (
        set(keys) | set(dynamic))


def test_registry_dispatches_none_query_body_and_lazy_context_routes():
    health = dispatch_exact_route("GET", "/api/health")
    assert health.body == {"status": "ok", "app": "CartoVox"}

    workflows = dispatch_exact_route("GET", "/api/workflows", query={})
    assert workflows.status == 200 and workflows.body["paths"]

    celestial = dispatch_exact_route(
        "POST", "/api/celestial-summary", body={"values": {}})
    assert celestial.status == 200

    calls = []
    state = dispatch_exact_route(
        "GET", "/api/app-state",
        context={"active_jobs": lambda: calls.append("called") or []})
    assert calls == ["called"]
    assert state.body["safe_to_close"] is True
    assert dispatch_exact_route("GET", "/api/not-a-route") is None


def test_request_policy_centralizes_loopback_and_same_process_authorization():
    assert request_origin("localhost:43125") == ("localhost", 43125)
    assert request_origin("https://attacker.example") is None
    headers = {"Host": "127.0.0.1:43125", "X-Atlas-Session": "token"}
    assert trusted_host(headers, 43125)
    assert mutation_error(headers, 43125, "token") is None

    cross_origin = dict(headers, Origin="https://attacker.example")
    assert mutation_error(cross_origin, 43125, "token").message == (
        "Cross-origin requests are not supported")
    assert mutation_error(headers, 43125, "wrong").message == (
        "Missing or invalid CartoVox session token")


def test_request_policy_rejects_bad_lengths_and_non_object_json():
    assert content_length({"Content-Length": "12"}) == (12, None)
    length, error = content_length({"Content-Length": "many"})
    assert length is None and error.status == 400
    length, error = content_length({"Content-Length": "-1"})
    assert length is None and "negative" in error.message

    assert decode_json_object(b'{"ok": true}') == ({"ok": True}, None)
    body, error = decode_json_object(b"[")
    assert body is None and error.message == "Request body is not valid JSON"
    body, error = decode_json_object(b"[]")
    assert body is None and error.message == "Request body must be a JSON object"
    assert MAX_JSON_BODY_BYTES == 36 * 1024 * 1024


def test_request_policy_resolves_only_immediate_world_children(tmp_path):
    root = tmp_path / "worlds"
    world = root / "world_abc123"
    world.mkdir(parents=True)
    resolved, error = resolve_world_directory(str(root), "world_abc123")
    assert Path(resolved) == world and error is None

    resolved, error = resolve_world_directory(str(root), "..")
    assert resolved is None and error.status == 400
    resolved, error = resolve_world_directory(str(root), "missing")
    assert resolved is None and error.status == 404


def test_compatibility_handler_delegates_transport_policy_and_registry():
    source = (Path(__file__).resolve().parents[1] / "studio.py").read_text()
    assert "dispatch_exact_route(" in source
    assert "dispatch_world_read_route(" in source
    assert "dispatch_world_export_route(" in source
    assert "dispatch_world_mutation_route(" in source
    assert "dispatch_world_tool_route(" in source
    assert "dispatch_library_route(" in source
    assert "dispatch_history_route(" in source
    assert "dispatch_action_route(" in source
    assert "dispatch_world_action_route(" in source
    assert "dispatch_job_route(" in source
    assert "return trusted_host(self.headers, self._server_port)" in source
    assert "mutation_error(self.headers, self._server_port, expected)" in source
    assert "parse_content_length(self.headers)" in source
    assert "decode_json_object(self.rfile.read(content_len))" in source
    assert "resolve_world_directory(" in source


def test_every_family_route_lies_under_the_prefixes_that_load_it():
    import re
    from studio_routes import registry
    for family in registry.FAMILIES.values():
        for table in family.tables:
            for route in getattr(registry, table):
                pattern = route[1] if isinstance(route, tuple) else route.pattern
                literal = re.split(r"[{<(\[\\]", pattern)[0]
                assert family.owns(literal), (family.module, pattern)
    # Every exact adapter resolves.
    assert all(callable(route.adapter) for route in EXACT_ROUTES)


def test_the_server_imports_only_the_readiness_adapter_before_the_first_request():
    import subprocess
    import sys
    script = (
        "import sys, studio\n"
        "from studio_routes.registry import FAMILIES, EXACT_ROUTES, dispatch_exact_route\n"
        "modules = {f'studio_routes.{f.module}' for f in FAMILIES.values()}\n"
        "modules |= {'studio_routes.' + r.target.split(':')[0] for r in EXACT_ROUTES}\n"
        "modules.discard('studio_routes.registry')\n"
        "print(sorted(m for m in modules if m in sys.modules))\n"
        "dispatch_exact_route('GET', '/api/health')\n"
        "print('studio_routes.read' in sys.modules, 'studio_routes.jobs' in sys.modules)\n")
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                            cwd=Path(__file__).resolve().parents[1], timeout=120)
    assert result.returncode == 0, result.stderr
    loaded, after = result.stdout.strip().splitlines()
    assert loaded == "['studio_routes.probe']"
    assert after == "False False"

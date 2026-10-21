"""Disk-aware source uploads stay useful without becoming unbounded."""

from types import SimpleNamespace

from world import import_limits


def test_import_limit_tracks_free_disk_between_memory_safe_bounds(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        import_limits.shutil, "disk_usage",
        lambda _path: SimpleNamespace(total=10**12, used=0, free=20 * 10**9))
    report = import_limits.import_limit(tmp_path)

    assert report["source_bytes"] == 100_000_000
    assert report["free_disk_share"] == 0.005
    assert report["json_request_bytes"] > report["source_bytes"]

    monkeypatch.setattr(
        import_limits.shutil, "disk_usage",
        lambda _path: SimpleNamespace(total=10**9, used=0, free=10**8))
    assert import_limits.import_limit(tmp_path)["source_bytes"] == \
        import_limits.MIN_SOURCE_BYTES

    monkeypatch.setattr(
        import_limits.shutil, "disk_usage",
        lambda _path: SimpleNamespace(total=10**15, used=0, free=10**15))
    assert import_limits.import_limit(tmp_path)["source_bytes"] == \
        import_limits.MAX_SOURCE_BYTES
    maximum = import_limits.import_limit(tmp_path)
    assert maximum['rebuild_source_bytes'] == import_limits.MAX_REBUILD_SOURCE_BYTES
    assert maximum['json_request_bytes'] > maximum['rebuild_source_bytes'] * 4 / 3


def test_import_limit_is_available_through_the_exact_route(
    tmp_path, monkeypatch
):
    from studio_routes.registry import dispatch_exact_route

    monkeypatch.setattr("studio_routes.read.worlds_root", lambda: tmp_path)
    response = dispatch_exact_route("GET", "/api/import-workshop/limits")

    assert response is not None
    assert response.status == 200
    assert response.body["source_bytes"] >= import_limits.MIN_SOURCE_BYTES

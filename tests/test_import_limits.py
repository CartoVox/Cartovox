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


def test_a_refusal_says_the_limit_why_it_is_that_and_what_to_do(
    tmp_path, monkeypatch
):
    """A 16 GB drive (a tmpfs /tmp, a nearly full laptop) gives a 70 MB
    limit. The refusal names it, says it is 0.5% of the free space on the
    drive with the worlds, and points at the way to a bigger one."""
    monkeypatch.setattr(
        import_limits.shutil, "disk_usage",
        lambda _path: SimpleNamespace(total=16 * 1024**3, used=0,
                                      free=int(13.6 * 1024**3)))
    report = import_limits.import_limit(tmp_path)
    refusal = import_limits.too_large_text(
        "large-coast.png", report["source_bytes"], report)

    assert str(refusal) == (
        "large-coast.png is larger than the current 70 MB limit. "
        "The limit is 0.5% of the free space on the drive that holds your "
        "worlds, which has 13.6 GB free. To import a bigger map, free some "
        "space on that drive, or move your worlds to a larger drive with "
        "Change save folder in App settings.")
    # Each sentence travels as its own message, so each is translated.
    assert [part["key"] for part in refusal.message()["join"]] == [
        "{name} is larger than the current {limit} MB limit.",
        import_limits.DISK_LIMIT_ADVICE]

    # No drive is big enough past 2 GB: then the advice is a smaller file.
    monkeypatch.setattr(
        import_limits.shutil, "disk_usage",
        lambda _path: SimpleNamespace(total=10**15, used=0, free=10**15))
    report = import_limits.import_limit(tmp_path)
    assert str(import_limits.limit_advice(report, report["source_bytes"])) \
        == import_limits.LARGEST_LIMIT_ADVICE
    assert str(import_limits.limit_advice(
        report, report["rebuild_source_bytes"])) == \
        import_limits.LARGEST_LIMIT_ADVICE

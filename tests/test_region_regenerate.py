"""Rebuilding a finished region map is an explicit replace, not a second Generate."""

from __future__ import annotations

from studio_routes.jobs import _launch_region_level
from studio_routes.parsers import JsonResponse

ESTIMATE = {"fits": True, "peak_bytes": 1, "cost": {"fits": True, "peak_bytes": 1}}


def _record(status):
    return {"levels": {"standard": {"status": status, "estimate": ESTIMATE}}}


def test_replace_discards_a_finished_level_and_builds_it_again(monkeypatch):
    deleted = []
    launched = []

    def discard(*args):
        deleted.append(args)

    def launch(*_args, **_kwargs):
        launched.append(True)
        return JsonResponse({"started": True})

    monkeypatch.setattr("world.region_generation.delete", discard)
    monkeypatch.setattr("world.region_maps.region_record", lambda *_args: _record("not_generated"))
    monkeypatch.setattr("world.region_peoples.wanted", lambda *_args: False)
    monkeypatch.setattr("world.disc_worlds.disc_of", lambda *_args: None)
    monkeypatch.setattr("studio_routes.jobs.load_manifest", lambda *_args: {"seed": 1})
    monkeypatch.setattr("studio_routes.jobs._launch", launch)
    answer = _launch_region_level(
        "world", "/tmp/cvx-fk6", "r0123456789", "standard", _record("generated"), {},
        body={"replace": True})
    assert deleted == [("/tmp/cvx-fk6", "r0123456789", "standard")]
    assert launched == [True]
    assert answer.body["started"] is True


def test_a_plain_request_for_a_finished_level_stays_ready(monkeypatch):
    deleted = []
    monkeypatch.setattr("world.region_generation.delete", lambda *args: deleted.append(args))
    monkeypatch.setattr("world.region_peoples.wanted", lambda *_args: False)
    answer = _launch_region_level(
        "world", "/tmp/cvx-fk6", "r0123456789", "standard", _record("generated"), {},
        body={})
    assert answer.body["status"] == "ready"
    assert deleted == []

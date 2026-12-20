"""Route tests for seasonal plates plan, costed export launch, and downloads."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import zipfile

from PIL import Image

from studio_routes.jobs import dispatch_job_route
from studio_routes.parsers import FileResponse, JsonResponse
from studio_routes.world_read import dispatch_world_read_route
from tests.test_seasonal_plates import _make_flat_world, _make_planet_world


class _FakeHandle:
    def __init__(self):
        self.steps = []
        self.completed = None
        self.failed = None
        self.cancelled_with = None
        self.protected = []

    def progress(self, fraction, step):
        self.steps.append((fraction, str(step)))

    def stop_requested(self):
        return False

    def protect(self, label):
        self.protected.append(label)

    def complete(self, step, outputs=None):
        self.completed = (str(step), outputs)

    def cancelled(self, error, step, log_line):
        self.cancelled_with = (error, str(step), log_line)

    def fail(self, error, step):
        self.failed = (error, str(step))


def _world_hashes(world_dir: Path) -> dict[str, str]:
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(world_dir.iterdir())
        if p.is_file()
    }


def test_plan_route_reports_dimensions_derivations_and_cost(tmp_path):
    root = tmp_path / "worlds"
    _make_planet_world(root / "world_alpha")

    response = dispatch_world_read_route(
        "/api/worlds/world_alpha/seasonal-plates/plan",
        query={"preview_month": ["9"], "width": ["720"], "projection": ["equal-earth"], "fps": ["3"], "captions": ["true"]},
        worlds_root=str(root),
    )
    assert isinstance(response, JsonResponse)
    assert response.status == 200
    body = response.body
    assert body["world_shape"] == "planet"
    assert [frame["month"] for frame in body["preview"]] == [9, 3]
    assert all(frame["png"].startswith("iVBOR") for frame in body["preview"])
    assert body["preview"][0]["png"] != body["preview"][1]["png"]
    assert body["width"] == 720
    assert body["months"] == 12
    assert body["cost"]["peak_bytes"] > 0
    assert "_source_inputs" not in body
    assert "snow_cover" in body["derivations"]
    assert "vegetation" in body["derivations"]
    invalid = dispatch_world_read_route(
        "/api/worlds/world_alpha/seasonal-plates/plan",
        query={"preview_month": ["spring"]}, worlds_root=str(root),
    )
    assert invalid.status == 400 and "i18n" in invalid.body


def test_plan_route_returns_409_when_world_has_no_saved_terrain(tmp_path):
    root = tmp_path / "worlds"
    empty_world = root / "world_empty"
    empty_world.mkdir(parents=True)

    response = dispatch_world_read_route(
        "/api/worlds/world_empty/seasonal-plates/plan",
        query={},
        worlds_root=str(root),
    )
    assert isinstance(response, JsonResponse)
    assert response.status == 409
    assert "error" in response.body


def test_export_route_honours_estimate_only_and_refuses_oversized_jobs(tmp_path, monkeypatch):
    root = tmp_path / "worlds"
    _make_planet_world(root / "world_cost")
    launched = []

    def fake_launch(spec):
        launched.append(spec)
        return ({"status": "started", "world_id": spec.world_id, **(spec.started_response or {})}, 202)

    context = {"worlds_root": lambda: str(root), "launch": fake_launch}

    # estimate_only returns 200 with cost and never launches a job.
    est = dispatch_job_route(
        "/api/worlds/world_cost/seasonal-plates/export",
        body={"width": 720, "projection": "equal-earth", "fps": 2, "estimate_only": True},
        worlds_root=str(root),
        context=context,
    )
    assert est is not None and est.status == 200
    assert "cost" in est.body
    assert launched == []

    # Tight machine room triggers Costed jobs 409 refusal before launch.
    import world.job_costs as jc
    monkeypatch.setattr(jc, "machine_room", lambda *, reclaim=True: (16 * 1024 ** 2, 512 * 1024 ** 2))
    refused = dispatch_job_route(
        "/api/worlds/world_cost/seasonal-plates/export",
        body={"width": 4096, "projection": "equal-earth", "fps": 2},
        worlds_root=str(root),
        context=context,
    )
    assert refused is not None and refused.status == 409
    assert refused.body["refused"] is True
    assert refused.body["cost"]["fits"] is False
    assert launched == []


def test_export_launch_run_and_download_keeps_world_byte_identical(tmp_path):
    root = tmp_path / "worlds"
    world_dir = _make_planet_world(root / "world_export")
    _make_flat_world(root / "world_other", edge="ring", outline="rectangle", swing_c=10.0)
    before = _world_hashes(world_dir)

    launched = []

    def fake_launch(spec):
        launched.append(spec)
        return ({"status": "started", "world_id": spec.world_id, **(spec.started_response or {})}, 202)

    resp = dispatch_job_route(
        "/api/worlds/world_export/seasonal-plates/export",
        body={"width": 720, "projection": "equal-earth", "fps": 2, "captions": True},
        worlds_root=str(root),
        context={"worlds_root": lambda: str(root), "launch": fake_launch},
    )
    assert resp is not None and resp.status == 202
    assert len(launched) == 1
    job = launched[0]
    assert job.kind == "seasonal_plates"
    assert job.cancellable is True
    assert job.world_dir is None
    export_id = resp.body["export_id"]
    assert job.world_id == export_id

    handle = _FakeHandle()
    job.runner(handle)
    assert handle.failed is None
    assert handle.completed is not None
    outputs = handle.completed[1]["seasonal_plates"]
    assert outputs["export_id"] == export_id
    assert outputs["months"] == 12

    # Download ZIP, GIF and manifest JSON through the read route.
    zip_resp = dispatch_world_read_route(
        "/api/worlds/world_export/seasonal-plates/download",
        query={"id": [export_id], "file": ["seasonal_plates.zip"]},
        worlds_root=str(root),
    )
    assert isinstance(zip_resp, FileResponse)
    assert zip_resp.content_type == "application/zip"
    assert zip_resp.download_name.endswith("_seasonal_plates.zip")
    with zipfile.ZipFile(zip_resp.path) as zf:
        assert "month_01.png" in zf.namelist()
        assert "month_12.png" in zf.namelist()
        assert "seasonal_year.gif" in zf.namelist()
        assert "seasonal_plates.json" in zf.namelist()

    gif_resp = dispatch_world_read_route(
        "/api/worlds/world_export/seasonal-plates/download",
        query={"id": [export_id], "file": ["seasonal_year.gif"]},
        worlds_root=str(root),
    )
    assert isinstance(gif_resp, FileResponse)
    assert gif_resp.content_type == "image/gif"
    with Image.open(gif_resp.path) as gif:
        assert gif.n_frames == 12
        assert gif.info.get("loop") == 0

    info_resp = dispatch_world_read_route(
        "/api/worlds/world_export/seasonal-plates/download",
        query={"id": [export_id], "file": ["seasonal_plates.json"]},
        worlds_root=str(root),
    )
    assert isinstance(info_resp, FileResponse)
    info = json.loads(Path(info_resp.path).read_text(encoding="utf-8"))
    assert info["world_id"] == "world_export"

    # Security checks: invalid id, invalid filename, and cross-world download all refused.
    bad_id = dispatch_world_read_route(
        "/api/worlds/world_export/seasonal-plates/download",
        query={"id": ["../escape"], "file": ["seasonal_plates.zip"]},
        worlds_root=str(root),
    )
    assert isinstance(bad_id, JsonResponse) and bad_id.status == 400

    bad_file = dispatch_world_read_route(
        "/api/worlds/world_export/seasonal-plates/download",
        query={"id": [export_id], "file": ["world_data.npz"]},
        worlds_root=str(root),
    )
    assert isinstance(bad_file, JsonResponse) and bad_file.status == 400

    wrong_world = dispatch_world_read_route(
        "/api/worlds/world_other/seasonal-plates/download",
        query={"id": [export_id], "file": ["seasonal_plates.zip"]},
        worlds_root=str(root),
    )
    assert isinstance(wrong_world, JsonResponse) and wrong_world.status == 404

    assert _world_hashes(world_dir) == before

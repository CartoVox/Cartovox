"""Tests for IM-1 Part A streamed chunked uploads, Path handoff, and reference tracing drafts."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

import studio
from studio_routes.request import SESSION_HEADER
from world import import_guides, import_limits, import_mosaic, import_workshop, tracing_drafts, upload_stream


REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_sample_png(width: int = 160, height: int = 96, seed: int = 7) -> bytes:
    """Create a deterministic synthetic coastline map PNG (land island in ocean)."""
    yy, xx = np.mgrid[0:height, 0:width]
    cx, cy = width * 0.5, height * 0.5
    rx, ry = width * 0.28, height * 0.30
    angle = np.arctan2(yy - cy, xx - cx)
    wobble = 1.0 + 0.14 * np.sin(3.0 * angle + seed) + 0.08 * np.cos(5.0 * angle - seed)
    dist = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
    land = dist < wobble

    rgb = np.zeros((height, width, 3), dtype=np.uint8)
    rgb[~land] = (34, 88, 152)
    rgb[land] = (142, 168, 104)
    # Add an upland core so elevation / outline detectors have clear contrast
    upland = dist < (wobble * 0.45)
    rgb[upland] = (182, 164, 128)
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def _http(
    base_url: str,
    method: str,
    path: str,
    *,
    body: bytes | None = None,
    json_body: dict | None = None,
    headers: dict[str, str] | None = None,
    token: str | None = None,
) -> tuple[int, bytes, dict[str, str]]:
    req_headers = dict(headers or {})
    if token:
        req_headers.setdefault(SESSION_HEADER, token)
    if json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(f"{base_url}{path}", data=body, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read(), dict(resp.headers.items())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers.items())


@pytest.fixture
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(data_dir))
    monkeypatch.delenv("CARTOVOX_UPLOAD_QUOTA_BYTES", raising=False)
    return data_dir


@pytest.fixture
def live_server(isolated_data_dir: Path):
    server, port = studio.create_server(0)
    token = str(server.atlas_session_token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{port}"

        def call(method: str, path: str, *, body=None, json_body=None, headers=None):
            return _http(base_url, method, path, body=body, json_body=json_body, headers=headers, token=token)

        yield call, isolated_data_dir
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _upload_via_http(
    call,
    payload: bytes,
    *,
    filename: str = "map.png",
    purpose: str = "import_source",
    world_id: str | None = None,
    chunk_size: int = 4096,
) -> dict:
    open_body = {
        "filename": filename,
        "size": len(payload),
        "content_type": "image/png",
        "purpose": purpose,
    }
    if world_id is not None:
        open_body["world_id"] = world_id
    status, raw, _ = call("POST", "/api/uploads", json_body=open_body)
    assert status == 201, raw
    opened = json.loads(raw)
    uid = opened["upload_id"]
    offset = 0
    while offset < len(payload):
        chunk = payload[offset : offset + chunk_size]
        c_status, c_raw, _ = call(
            "POST",
            f"/api/uploads/{uid}/chunk",
            body=chunk,
            headers={
                "Content-Type": "application/octet-stream",
                "X-Upload-Offset": str(offset),
            },
        )
        assert c_status == 200, c_raw
        offset += len(chunk)
    digest = hashlib.sha256(payload).hexdigest()
    f_status, f_raw, _ = call(
        "POST",
        f"/api/uploads/{uid}/commit",
        json_body={"size": len(payload), "sha256": digest},
    )
    assert f_status == 200, f_raw
    return json.loads(f_raw)


def test_chunked_upload_roundtrip_and_file_serve(live_server):
    call, data_dir = live_server
    payload = _make_sample_png()
    committed = _upload_via_http(call, payload, filename="continent.png", chunk_size=1024)
    uid = committed["upload_id"]
    assert committed["status"] == "committed"
    assert committed["size"] == len(payload)
    assert committed["sha256"] == hashlib.sha256(payload).hexdigest()
    assert committed["url"] == f"/api/uploads/{uid}/file"

    # Stored under private data_dir/uploads/session with mode 0700 on folder
    uploaded = upload_stream.resolve_upload(uid)
    assert uploaded.path.is_file()
    assert str(uploaded.path).startswith(str((data_dir / "uploads" / "session").resolve()))
    assert (data_dir / "uploads").stat().st_mode & 0o777 == 0o700

    # Status endpoint reports committed metadata
    s_status, s_raw, _ = call("GET", f"/api/uploads/{uid}")
    assert s_status == 200
    assert json.loads(s_raw)["status"] == "committed"

    # File endpoint streams exact bytes back with nosniff
    f_status, f_bytes, f_headers = call("GET", f"/api/uploads/{uid}/file")
    assert f_status == 200
    assert f_bytes == payload
    lower_headers = {k.lower(): v for k, v in f_headers.items()}
    assert lower_headers.get("x-content-type-options") == "nosniff"


def test_chunk_order_refusal_then_recovery(live_server):
    call, _ = live_server
    payload = b"0123456789abcdef" * 200
    status, raw, _ = call(
        "POST",
        "/api/uploads",
        json_body={"filename": "order.png", "size": len(payload), "purpose": "import_source"},
    )
    assert status == 201
    uid = json.loads(raw)["upload_id"]

    # Send chunk at offset 512 before offset 0 -> 409 offset_mismatch
    bad_status, bad_raw, _ = call(
        "POST",
        f"/api/uploads/{uid}/chunk",
        body=payload[512:1024],
        headers={"Content-Type": "application/octet-stream", "X-Upload-Offset": "512"},
    )
    assert bad_status == 409
    bad_body = json.loads(bad_raw)
    assert bad_body["reason"] == "offset_mismatch"
    assert bad_body["expected_offset"] == 0

    # Sending in order succeeds and commits
    mid = len(payload) // 2
    for start, end in ((0, mid), (mid, len(payload))):
        ok_status, ok_raw, _ = call(
            "POST",
            f"/api/uploads/{uid}/chunk",
            body=payload[start:end],
            headers={"Content-Type": "application/octet-stream", "X-Upload-Offset": str(start)},
        )
        assert ok_status == 200, ok_raw
    c_status, c_raw, _ = call(
        "POST",
        f"/api/uploads/{uid}/commit",
        json_body={"size": len(payload), "sha256": hashlib.sha256(payload).hexdigest()},
    )
    assert c_status == 200, c_raw
    assert upload_stream.resolve_upload(uid).path.read_bytes() == payload


def test_commit_hash_mismatch_returns_422_and_deletes_partial(live_server):
    call, data_dir = live_server
    payload = b"corrupt-check-bytes" * 100
    status, raw, _ = call(
        "POST",
        "/api/uploads",
        json_body={"filename": "badhash.png", "size": len(payload), "purpose": "import_source"},
    )
    assert status == 201
    uid = json.loads(raw)["upload_id"]

    c_status, _, _ = call(
        "POST",
        f"/api/uploads/{uid}/chunk",
        body=payload,
        headers={"Content-Type": "application/octet-stream", "X-Upload-Offset": "0"},
    )
    assert c_status == 200

    wrong_hash = "0" * 64
    f_status, f_raw, _ = call(
        "POST",
        f"/api/uploads/{uid}/commit",
        json_body={"size": len(payload), "sha256": wrong_hash},
    )
    assert f_status == 422
    assert json.loads(f_raw)["reason"] == "hash_mismatch"

    # Partial and metadata were removed so corrupt data cannot be resolved
    session_dir = data_dir / "uploads" / "session"
    assert not (session_dir / f"{uid}.part").exists()
    assert not (session_dir / f"{uid}.meta").exists()
    with pytest.raises(upload_stream.UploadError):
        upload_stream.resolve_upload(uid)


def test_quota_and_limit_refusal(live_server, monkeypatch: pytest.MonkeyPatch):
    call, _ = live_server
    monkeypatch.setenv("CARTOVOX_UPLOAD_QUOTA_BYTES", "20000")

    # Exceeding folder quota on open -> 413 quota_exceeded
    st, raw, _ = call(
        "POST",
        "/api/uploads",
        json_body={"filename": "too-big-for-quota.png", "size": 25000, "purpose": "import_source"},
    )
    assert st == 413
    assert json.loads(raw)["reason"] == "quota_exceeded"

    # Fill 15000 bytes, then a second 10000-byte upload must be refused by quota
    first_payload = b"A" * 15000
    _upload_via_http(call, first_payload, filename="first.png", chunk_size=5000)

    st2, raw2, _ = call(
        "POST",
        "/api/uploads",
        json_body={"filename": "second.png", "size": 10000, "purpose": "import_source"},
    )
    assert st2 == 413
    assert json.loads(raw2)["reason"] == "quota_exceeded"

    # Per-file disk-aware limit > MAX_SOURCE_BYTES -> 413 too_large
    monkeypatch.delenv("CARTOVOX_UPLOAD_QUOTA_BYTES", raising=False)
    st3, raw3, _ = call(
        "POST",
        "/api/uploads",
        json_body={
            "filename": "huge.png",
            "size": import_limits.MAX_SOURCE_BYTES + 1024,
            "purpose": "import_source",
        },
    )
    assert st3 == 413
    refused = json.loads(raw3)
    assert refused["reason"] == "too_large"
    # The limit, why it is that, and the way on, each sentence translatable.
    assert refused["error"].startswith("huge.png is larger than the current ")
    assert " MB limit. " in refused["error"]
    assert [part["key"] for part in refused["i18n"]["error"]["join"]][1] in (
        import_limits.DISK_LIMIT_ADVICE, import_limits.LARGEST_LIMIT_ADVICE)


def test_resume_after_dropped_chunk_rolls_back_and_completes(isolated_data_dir: Path):
    payload = os.urandom(32768)
    worlds_root = str(isolated_data_dir / "worlds")
    opened = upload_stream.open_upload(
        filename="resume.png",
        size=len(payload),
        purpose="import_source",
        worlds_root=worlds_root,
    )
    uid = opened["upload_id"]

    # First chunk succeeds (0..16384)
    res1 = upload_stream.write_chunk_stream(
        uid, 0, io.BytesIO(payload[:16384]), 16384, worlds_root=worlds_root
    )
    assert res1["offset"] == 16384

    # Second chunk drops halfway (declares 16384 bytes, stream ends after 5000)
    with pytest.raises(upload_stream.UploadError) as exc_info:
        upload_stream.write_chunk_stream(
            uid, 16384, io.BytesIO(payload[16384 : 16384 + 5000]), 16384, worlds_root=worlds_root
        )
    assert exc_info.value.reason == "incomplete_chunk"

    # Authoritative status rolled back cleanly to 16384
    status = upload_stream.upload_status(uid)
    assert status["status"] == "open"
    assert status["offset"] == 16384

    # Resume from authoritative offset and commit
    res2 = upload_stream.write_chunk_stream(
        uid, status["offset"], io.BytesIO(payload[16384:]), 16384, worlds_root=worlds_root
    )
    assert res2["offset"] == len(payload)
    committed = upload_stream.commit_upload(uid, size=len(payload), sha256=hashlib.sha256(payload).hexdigest())
    assert committed["status"] == "committed"
    assert upload_stream.resolve_upload(uid).path.read_bytes() == payload


def test_cancel_deletes_partial_file_immediately(live_server):
    call, data_dir = live_server
    payload = b"cancel-me" * 512
    st, raw, _ = call(
        "POST",
        "/api/uploads",
        json_body={"filename": "cancel.png", "size": len(payload), "purpose": "import_source"},
    )
    assert st == 201
    uid = json.loads(raw)["upload_id"]
    call(
        "POST",
        f"/api/uploads/{uid}/chunk",
        body=payload[:1024],
        headers={"Content-Type": "application/octet-stream", "X-Upload-Offset": "0"},
    )
    part_path = data_dir / "uploads" / "session" / f"{uid}.part"
    meta_path = data_dir / "uploads" / "session" / f"{uid}.meta"
    assert part_path.is_file()
    assert meta_path.is_file()

    del_status, del_raw, _ = call("DELETE", f"/api/uploads/{uid}")
    assert del_status == 200
    assert json.loads(del_raw)["deleted"] is True
    assert not part_path.exists()
    assert not meta_path.exists()

    get_status, _, _ = call("GET", f"/api/uploads/{uid}")
    assert get_status == 404


def test_cleanup_startup_and_24h_respects_pinned_drafts(isolated_data_dir: Path):
    now = time.time()
    worlds_root = str(isolated_data_dir / "worlds")
    # 1. Open partial from a dead PID -> removed by startup cleanup
    stale_open = upload_stream.open_upload(
        filename="dead.png", size=4096, purpose="import_source", worlds_root=worlds_root
    )
    dead_uid = stale_open["upload_id"]
    meta_path = isolated_data_dir / "uploads" / "session" / f"{dead_uid}.meta"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["pid"] = 99999999  # non-existent PID
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    # 2. Fresh open partial from current PID -> kept by startup cleanup, removed after 24h
    live_open = upload_stream.open_upload(
        filename="live.png", size=4096, purpose="import_source", worlds_root=worlds_root
    )
    live_uid = live_open["upload_id"]

    # 3. Unpinned committed upload -> kept at startup, removed after 24h
    unpinned = upload_stream.store_committed_bytes(
        b"unpinned-data", filename="unpinned.png", worlds_root=worlds_root
    )
    unpinned_uid = unpinned["upload_id"]

    # 4. Pinned committed upload -> kept at startup AND kept past 24h
    pinned = upload_stream.store_committed_bytes(
        b"pinned-data", filename="pinned.png", worlds_root=worlds_root
    )
    pinned_uid = pinned["upload_id"]
    upload_stream.pin_upload(pinned_uid, "draft:abc123")

    # 5. Orphan .part file without metadata -> removed at startup
    orphan = isolated_data_dir / "uploads" / "session" / "orphan.part"
    orphan.write_bytes(b"leftover")

    startup_report = upload_stream.cleanup_uploads(startup=True, now=now)
    assert startup_report["removed_partials"] == 1
    assert startup_report["removed_orphans"] == 1
    assert not (isolated_data_dir / "uploads" / "session" / f"{dead_uid}.part").exists()
    assert not orphan.exists()
    assert (isolated_data_dir / "uploads" / "session" / f"{live_uid}.part").is_file()
    assert upload_stream.resolve_upload(unpinned_uid).path.is_file()
    assert upload_stream.resolve_upload(pinned_uid).path.is_file()

    # 25 hours later: expired open partial and unpinned committed upload are cleaned up; pinned survives
    aged_report = upload_stream.cleanup_uploads(startup=False, now=now + 25 * 3600)
    assert aged_report["removed_partials"] == 1
    assert aged_report["removed_committed"] == 1
    assert not (isolated_data_dir / "uploads" / "session" / f"{live_uid}.part").exists()
    with pytest.raises(upload_stream.UploadError):
        upload_stream.resolve_upload(unpinned_uid)
    assert upload_stream.resolve_upload(pinned_uid).path.read_bytes() == b"pinned-data"


def test_legacy_base64_tracing_draft_loads_unchanged(isolated_data_dir: Path):
    png = _make_sample_png(120, 80)
    data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    # Write a legacy pre-IM1 draft directly to tracing-drafts/
    legacy_id = "11223344556677889900aabbccddeeff"
    legacy_dir = isolated_data_dir / "tracing-drafts"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_record = {
        "format": "cartovox-tracing-draft",
        "version": 1,
        "revision": 1,
        "id": legacy_id,
        "name": "Old Peninsula",
        "source_name": "old.png",
        "source_data_url": data_url,
        "source_width": 120,
        "source_height": 80,
        "saved_at": "2026-12-10T10:00:00Z",
        "polygons": [{"kind": "land", "points": [[10, 10], [80, 10], [50, 60]]}],
        "active": None,
        "undo": [],
        "redo": [],
    }
    (legacy_dir / f"{legacy_id}.json").write_text(json.dumps(legacy_record), encoding="utf-8")

    listing = tracing_drafts.draft_action({"action": "list"})["drafts"]
    assert any(item["id"] == legacy_id and item["name"] == "Old Peninsula" for item in listing)

    loaded = tracing_drafts.draft_action({"action": "read", "id": legacy_id})["draft"]
    assert loaded["name"] == "Old Peninsula"
    assert loaded["source_data_url"] == data_url
    assert loaded["source_width"] == 120
    assert loaded["source_height"] == 80

    # Re-saving legacy base64 payload still succeeds
    resaved = tracing_drafts.draft_action({
        "action": "save",
        "id": legacy_id,
        "revision": 1,
        "draft": {
            "format": "cartovox-tracing-draft",
            "version": 1,
            "name": "Old Peninsula Revised",
            "source_name": "old.png",
            "source_data_url": data_url,
            "source_width": 120,
            "source_height": 80,
            "polygons": [{"kind": "land", "points": [[10, 10], [80, 10], [50, 60]]}],
        },
    })
    assert resaved["id"] == legacy_id
    assert resaved["revision"] == 2
    reloaded = tracing_drafts.draft_action({"action": "read", "id": legacy_id})["draft"]
    assert reloaded["name"] == "Old Peninsula Revised"
    assert reloaded["source_width"] == 120


def test_reference_tracing_draft_pins_upload_and_streams_portable_file(live_server):
    call, data_dir = live_server
    png = _make_sample_png(160, 96)
    committed = _upload_via_http(call, png, filename="archipelago.png", purpose="tracing_source")
    uid = committed["upload_id"]
    draft_id = "223344556677889900aabbccddeeff11"

    # Save reference-backed draft via HTTP
    st, raw, _ = call(
        "POST",
        "/api/tracing-drafts",
        json_body={
            "action": "save",
            "id": draft_id,
            "revision": 0,
            "draft": {
                "format": "cartovox-tracing-draft",
                "version": 1,
                "name": "Archipelago Trace",
                "source_name": "archipelago.png",
                "source_upload_id": uid,
                "source_width": 160,
                "source_height": 96,
                "polygons": [{"kind": "land", "points": [[10, 10], [100, 10], [60, 70]]}],
            },
        },
    )
    assert st == 200, raw
    saved_meta = json.loads(raw)
    assert saved_meta["id"] == draft_id
    assert saved_meta["revision"] == 1

    r_st, r_raw, _ = call("POST", "/api/tracing-drafts", json_body={"action": "read", "id": draft_id})
    assert r_st == 200, r_raw
    saved = json.loads(r_raw)["draft"]
    assert saved["source_upload_id"] == uid
    assert saved["source_url"] == f"/api/uploads/{uid}/file"

    # Saved JSON on disk has NO embedded base64 data URL (tiny reference-only JSON)
    draft_file = data_dir / "tracing-drafts" / f"{draft_id}.json"
    assert draft_file.stat().st_size < 2048
    draft_disk = json.loads(draft_file.read_text(encoding="utf-8"))
    assert draft_disk["source_upload_id"] == uid
    assert draft_disk.get("source_data_url", "") == ""

    # Upload is pinned so 24h cleanup preserves it
    upload_stream.cleanup_uploads(now=time.time() + 48 * 3600)
    assert upload_stream.resolve_upload(uid).path.is_file()

    # Streamed portable export bundles the image cleanly for offline saving
    exp_st, exp_bytes, exp_headers = call("GET", f"/api/tracing-drafts/{draft_id}/file")
    assert exp_st == 200
    assert "attachment" in {k.lower(): v for k, v in exp_headers.items()}.get("content-disposition", "")
    portable = json.loads(exp_bytes.decode("utf-8"))
    assert portable["name"] == "Archipelago Trace"
    assert portable["source_data_url"].startswith("data:image/png;base64,")
    decoded = base64.b64decode(portable["source_data_url"].split(",", 1)[1])
    assert decoded == png

    # Importing that portable file back through chunked upload converts it to a reference draft
    port_up = _upload_via_http(
        call,
        exp_bytes,
        filename="archipelago.cartovox-trace.json",
        purpose="tracing_draft",
    )
    imp_st, imp_raw, _ = call(
        "POST",
        "/api/tracing-drafts",
        json_body={"action": "import_file", "upload_id": port_up["upload_id"]},
    )
    assert imp_st == 200, imp_raw
    imported = json.loads(imp_raw)["draft"]
    assert imported["source_upload_id"]
    assert imported["source_url"].startswith("/api/uploads/")
    assert imported.get("source_data_url", "") == ""
    assert upload_stream.resolve_upload(imported["source_upload_id"]).path.read_bytes() == png


def test_path_handoff_parity_across_inspect_outline_guides_and_mosaic(live_server):
    call, _ = live_server
    png = _make_sample_png(160, 96)
    data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    committed = _upload_via_http(call, png, filename="parity.png", purpose="import_source")
    uid = committed["upload_id"]

    # 1. resolve_source_input returns a Path, never reads bytes into memory
    src_obj, src_name, src_size = upload_stream.resolve_source_input({"upload_id": uid, "filename": "parity.png"})
    assert isinstance(src_obj, Path)
    assert src_name == "parity.png"
    assert src_size == len(png)

    # 2. /api/import-workshop/inspect parity
    st_up, raw_up, _ = call(
        "POST",
        "/api/import-workshop/inspect",
        json_body={"upload_id": uid, "filename": "parity.png"},
    )
    st_b64, raw_b64, _ = call(
        "POST",
        "/api/import-workshop/inspect",
        json_body={"data_url": data_url, "filename": "parity.png"},
    )
    assert st_up == 200 and st_b64 == 200
    ins_up = json.loads(raw_up)
    ins_b64 = json.loads(raw_b64)
    assert ins_up == ins_b64

    # 3. /api/world-canvas/detect-outline parity
    out_up_st, out_up_raw, _ = call(
        "POST",
        "/api/world-canvas/detect-outline",
        json_body={"upload_id": uid},
    )
    out_b64_st, out_b64_raw, _ = call(
        "POST",
        "/api/world-canvas/detect-outline",
        json_body={"data_url": data_url},
    )
    assert out_up_st == 200 and out_b64_st == 200
    assert json.loads(out_up_raw) == json.loads(out_b64_raw)

    # 4. import_guides.decode_guides + read_guide Path vs bytes parity
    decoded_up, _ = import_guides.decode_guides(
        {"height": {"name": "parity.png", "upload_id": uid}},
        max_bytes=import_limits.MAX_SOURCE_BYTES,
    )
    decoded_b64, _ = import_guides.decode_guides(
        {"height": {"name": "parity.png", "data_url": data_url}},
        max_bytes=import_limits.MAX_SOURCE_BYTES,
    )
    assert isinstance(decoded_up["height"]["path"], Path)
    main_info = {"field": np.zeros((96, 160), dtype=np.float32), "width": 160, "height": 96}
    guide_from_path = import_guides.read_guide(decoded_up["height"]["path"], "parity.png", main_info, kind="height")
    guide_from_bytes = import_guides.read_guide(decoded_b64["height"]["data"], "parity.png", main_info, kind="height")
    assert np.array_equal(guide_from_path["field"], guide_from_bytes["field"])

    # 5. /api/import-workshop/mosaic prepare + build via upload_id
    left_png = _make_sample_png(100, 80, seed=1)
    right_png = _make_sample_png(100, 80, seed=2)
    u_left = _upload_via_http(call, left_png, filename="left.png", purpose="import_mosaic")["upload_id"]
    u_right = _upload_via_http(call, right_png, filename="right.png", purpose="import_mosaic")["upload_id"]
    m_st, m_raw, _ = call(
        "POST",
        "/api/import-workshop/mosaic",
        json_body={
            "step": "build",
            "sections": [
                {"id": "s1", "name": "left.png", "upload_id": u_left, "tx": 0, "ty": 0, "scale": 1.0, "rotation": 0.0},
                {"id": "s2", "name": "right.png", "upload_id": u_right, "tx": 80, "ty": 0, "scale": 1.0, "rotation": 0.0},
            ],
        },
    )
    assert m_st == 200, m_raw
    mosaic = json.loads(m_raw)
    assert mosaic["upload_id"]
    assert mosaic["url"] == f"/api/uploads/{mosaic['upload_id']}/file"
    assert upload_stream.resolve_upload(mosaic["upload_id"]).path.is_file()


def test_js_upload_stream_sha256_and_resume_cancel():
    """Verify web/upload-stream.js incremental SHA-256 matches Python and resumes/cancels cleanly."""
    vectors = [
        b"",
        b"abc",
        b"a" * 64,
        b"b" * 128,
        os.urandom(150_000),
    ]
    expected = [hashlib.sha256(v).hexdigest() for v in vectors]
    payload_b64 = [base64.b64encode(v).decode("ascii") for v in vectors]

    script = f"""
const stream = require({json.dumps(str(REPO_ROOT / "web" / "upload-stream.js"))});
const vectors = {json.dumps(payload_b64)}.map((s) => Buffer.from(s, 'base64'));
const hashes = vectors.map((buf) => {{
  const h = stream.createSha256();
  for (let i = 0; i < buf.length; i += 4093) {{
    h.update(buf.subarray(i, Math.min(buf.length, i + 4093)));
  }}
  return h.hex();
}});

// Mock fetch to verify chunked slicing, resume after 409 offset_mismatch, and DELETE on cancel.
async function runResumeAndCancel() {{
  const data = new Uint8Array(180000);
  for (let i = 0; i < data.length; i++) data[i] = (i * 31) & 255;
  const blob = new Blob([data], {{ type: 'image/png' }});
  blob.name = 'resumable.png';

  let received = 0;
  let injectedDrop = false;
  let chunkCalls = 0;
  let cancelledId = null;

  global.fetch = async (url, opts = {{}}) => {{
    const method = (opts.method || 'GET').toUpperCase();
    if (url === '/api/uploads' && method === 'POST') {{
      const body = JSON.parse(opts.body);
      return {{
        ok: true, status: 201,
        json: async () => ({{ upload_id: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', chunk_bytes: 65536, size: body.size }}),
      }};
    }}
    if (url.endsWith('/chunk') && method === 'POST') {{
      chunkCalls++;
      const off = Number(opts.headers['X-Upload-Offset']);
      if (!injectedDrop && off > 0) {{
        injectedDrop = true;
        return {{
          ok: false, status: 409,
          json: async () => ({{ error: 'Out of order', reason: 'offset_mismatch', expected_offset: received }}),
        }};
      }}
      const len = opts.body instanceof Uint8Array
        ? opts.body.byteLength
        : (await opts.body.arrayBuffer()).byteLength;
      received = off + len;
      return {{ ok: true, status: 200, json: async () => ({{ offset: received }}) }};
    }}
    if (url === '/api/uploads/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' && method === 'GET') {{
      return {{ ok: true, status: 200, json: async () => ({{ status: 'open', offset: received }}) }};
    }}
    if (url.endsWith('/commit') && method === 'POST') {{
      const body = JSON.parse(opts.body);
      return {{
        ok: true, status: 200,
        json: async () => ({{
          upload_id: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
          status: 'committed',
          size: body.size,
          sha256: body.sha256,
          url: '/api/uploads/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/file',
        }}),
      }};
    }}
    if (method === 'DELETE') {{
      cancelledId = url;
      return {{ ok: true, status: 200, json: async () => ({{ cancelled: true }}) }};
    }}
    throw new Error('Unexpected fetch: ' + method + ' ' + url);
  }};

  const progressEvents = [];
  const committed = await stream.uploadFile(blob, {{
    purpose: 'import_source',
    chunkBytes: 65536,
    onProgress: (p) => progressEvents.push(p.percent),
  }});
  const resumeChunkCalls = chunkCalls;

  // Now test abort -> DELETE cleanup
  const ctrl = new AbortController();
  let aborted = false;
  received = 0;
  try {{
    await stream.uploadFile(blob, {{
      purpose: 'import_source',
      chunkBytes: 65536,
      signal: ctrl.signal,
      onProgress: (p) => {{ if (p.uploadedBytes > 0) ctrl.abort(); }},
    }});
  }} catch (err) {{
    aborted = Boolean(err && err.name === 'AbortError');
  }}

  const expectedDataHash = (() => {{
    const h = stream.createSha256();
    h.update(data);
    return h.hex();
  }})();

  console.log(JSON.stringify({{
    hashes,
    committed,
    expectedDataHash,
    chunkCalls: resumeChunkCalls,
    injectedDrop,
    progressEnd: progressEvents[progressEvents.length - 1],
    aborted,
    cancelledId,
  }}));
}}

runResumeAndCancel().catch((err) => {{ console.error(err); process.exit(1); }});
"""
    proc = subprocess.run(["node", "-"], input=script, capture_output=True, text=True)
    assert proc.returncode == 0, f"node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    result = json.loads(proc.stdout)
    assert result["hashes"] == expected
    assert result["injectedDrop"] is True
    assert result["chunkCalls"] == 4  # 3 chunks + 1 retried after 409
    assert result["committed"]["sha256"] == result["expectedDataHash"]
    assert result["committed"]["size"] == 180000
    assert result["progressEnd"] == 100
    assert result["aborted"] is True
    assert result["cancelledId"] == "/api/uploads/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


# --- Review fixes (16 Dec) -----------------------------------------------


class _GatedStream:
    """A request body that hands over its first half, then waits on a gate:
    a client that stalls mid-chunk."""

    def __init__(self, payload: bytes, gate: threading.Event):
        self.payload, self.gate, self.pos = payload, gate, 0
        self.waiting = threading.Event()

    def read(self, size: int) -> bytes:
        if self.pos >= len(self.payload) // 2:
            self.waiting.set()
            self.gate.wait(10)
        piece = self.payload[self.pos:self.pos + min(size, 1024)]
        self.pos += len(piece)
        return piece


def _open(size: int, name: str = "map.png", purpose: str = "import_source") -> str:
    return upload_stream.open_upload(filename=name, size=size, worlds_root=import_limits.Path("."),
                                     purpose=purpose)["upload_id"]


def test_a_stalled_chunk_blocks_no_other_upload_and_a_cancel_mid_chunk_sticks(isolated_data_dir: Path):
    payload = b"x" * 8192
    stalled, other = _open(len(payload)), _open(len(payload))
    gate = threading.Event()
    stream = _GatedStream(payload, gate)
    outcome: dict = {}

    def write():
        try:
            outcome["result"] = upload_stream.write_chunk_stream(
                stalled, 0, stream, len(payload), worlds_root=isolated_data_dir)
        except upload_stream.UploadError as exc:
            outcome["error"] = exc

    worker = threading.Thread(target=write)
    worker.start()
    assert stream.waiting.wait(5)
    # The store lock is free while the stalled client trickles: status, a
    # second upload and a commit all answer at once.
    assert upload_stream.upload_status(stalled)["offset"] == 0
    upload_stream.write_chunk_stream(other, 0, io.BytesIO(payload), len(payload), worlds_root=isolated_data_dir)
    assert upload_stream.commit_upload(other, size=len(payload),
                                       sha256=hashlib.sha256(payload).hexdigest())["status"] == "committed"
    # A second writer to the busy upload is refused, not interleaved.
    with pytest.raises(upload_stream.UploadError) as busy:
        upload_stream.write_chunk_stream(stalled, 0, io.BytesIO(payload), len(payload),
                                         worlds_root=isolated_data_dir)
    assert busy.value.reason == "busy" and not busy.value.consumed
    # Cleanup leaves the busy upload alone; a cancel removes it and the
    # chunk, when it finishes, does not bring it back.
    upload_stream.cleanup_uploads(startup=True, now=time.time() + 3600)
    upload_stream.cancel_upload(stalled)
    gate.set()
    worker.join(5)
    assert outcome["error"].reason == "not_found" and outcome["error"].consumed
    session = isolated_data_dir / "uploads" / "session"
    assert not list(session.glob(f"{stalled}*"))


def test_limits_are_the_ones_the_upload_opened_under(isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch):
    payload = b"y" * 4096
    uid = _open(len(payload))
    # Free disk shrinks as the file is written; the limit it opened under holds.
    monkeypatch.setattr(upload_stream, "import_limit", lambda root: {
        "source_bytes": 1, "rebuild_source_bytes": 1, "upload_quota_bytes": 1})
    upload_stream.write_chunk_stream(uid, 0, io.BytesIO(payload[:2048]), 2048, worlds_root=isolated_data_dir)
    # ...but a disk that is really full refuses, before any byte is read.
    monkeypatch.setattr(upload_stream.shutil, "disk_usage",
                        lambda path: type("U", (), {"free": 1024})())
    with pytest.raises(upload_stream.UploadError) as full:
        upload_stream.write_chunk_stream(uid, 2048, io.BytesIO(payload[2048:]), 2048,
                                         worlds_root=isolated_data_dir)
    assert full.value.status == 507 and full.value.reason == "disk_full" and not full.value.consumed
    body = full.value.body()
    assert body["i18n"]["error"]["key"] == "Not enough free disk space for {name}."


def test_pinned_draft_pictures_do_not_fill_the_upload_quota(isolated_data_dir: Path,
                                                            monkeypatch: pytest.MonkeyPatch):
    png = _make_sample_png(64, 32)
    monkeypatch.setenv("CARTOVOX_UPLOAD_QUOTA_BYTES", str(len(png) + 100))
    kept = upload_stream.store_committed_bytes(png, filename="kept.png", worlds_root=isolated_data_dir,
                                               purpose="tracing_source")
    with pytest.raises(upload_stream.UploadError) as refused:
        _open(len(png))
    assert refused.value.reason == "quota_exceeded"
    upload_stream.pin_upload(kept["upload_id"], "tracing-draft:x")
    assert _open(len(png))


def test_uploads_are_served_as_pictures_or_opaque_bytes_sandboxed(live_server):
    call, _ = live_server
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    status, raw, _ = call("POST", "/api/uploads", json_body={
        "filename": "map.svg", "size": len(svg), "content_type": "image/svg+xml"})
    uid = json.loads(raw)["upload_id"]
    call("POST", f"/api/uploads/{uid}/chunk", body=svg, headers={"X-Upload-Offset": "0"})
    call("POST", f"/api/uploads/{uid}/commit",
         json_body={"size": len(svg), "sha256": hashlib.sha256(svg).hexdigest()})
    status, body, headers = call("GET", f"/api/uploads/{uid}/file")
    lowered = {key.lower(): value for key, value in headers.items()}
    assert status == 200 and body == svg
    assert lowered["content-type"].startswith("application/octet-stream")
    assert "sandbox" in lowered.get("content-security-policy", "")
    png = _make_sample_png(32, 16)
    committed = _upload_via_http(call, png, filename="small.png")
    _, _, headers = call("GET", f"/api/uploads/{committed['upload_id']}/file")
    assert {k.lower(): v for k, v in headers.items()}["content-type"].startswith("image/png")


def test_chunk_refusals_say_themselves_and_keep_the_connection_usable(live_server):
    call, _ = live_server
    status, raw, _ = call("POST", "/api/uploads", json_body={"filename": "m.png", "size": 10})
    uid = json.loads(raw)["upload_id"]
    status, raw, _ = call("POST", f"/api/uploads/{uid}/chunk", body=b"abcde",
                          headers={"X-Upload-Offset": "3"})
    answer = json.loads(raw)
    assert status == 409 and answer["reason"] == "offset_mismatch" and answer["expected_offset"] == 0
    assert answer["i18n"]["error"]["key"].startswith("The upload was interrupted")
    status, raw, _ = call("POST", f"/api/uploads/{uid}/chunk", body=b"abcde",
                          headers={"X-Upload-Offset": "nope"})
    assert status == 400 and json.loads(raw)["reason"] == "invalid_offset"
    status, raw, _ = call("POST", f"/api/uploads/{uid}/chunk", body=b"abcde",
                          headers={"X-Upload-Offset": "0"})
    assert status == 200 and json.loads(raw)["offset"] == 5


def _portable(png: bytes, mask: bytes | None = None, *, escaped: bool = False, spaced: bool = False) -> bytes:
    draft = {
        "format": "cartovox-tracing-draft", "version": 1, "name": "Coast",
        "source_name": "coast.png", "source_width": 160, "source_height": 96,
        "polygons": [{"kind": "land", "points": [[10, 10], [100, 10], [60, 70]]}],
        "source_data_url": "data:image/png;base64," + base64.b64encode(png).decode(),
    }
    if mask is not None:
        draft["land_mask_data_url"] = "data:image/png;base64," + base64.b64encode(mask).decode()
    text = json.dumps(draft, indent=2 if spaced else None)
    if escaped:
        text = text.replace("/", "\\/")
    return text.encode()


@pytest.mark.parametrize("escaped,spaced", [(False, False), (True, True)])
def test_portable_draft_pictures_stream_to_disk_on_import(isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch,
                                                         escaped: bool, spaced: bool):
    png, mask = _make_sample_png(160, 96, seed=3), _make_sample_png(160, 96, seed=9)
    # Small reading blocks: every key, header and base64 run straddles a block edge.
    monkeypatch.setattr(tracing_drafts, "_PORTABLE_BLOCK", 97)
    portable = upload_stream.store_committed_bytes(
        _portable(png, mask, escaped=escaped, spaced=spaced), filename="coast.cartovox-trace.json",
        worlds_root=isolated_data_dir, purpose="tracing_draft", content_type="application/json")
    draft = tracing_drafts.draft_action({"action": "import_file", "upload_id": portable["upload_id"]})["draft"]
    assert upload_stream.resolve_upload(draft["source_upload_id"]).path.read_bytes() == png
    # The small land mask stays inline, where the page reads it.
    assert draft["land_mask_data_url"] == "data:image/png;base64," + base64.b64encode(mask).decode()
    assert "land_mask_upload_id" not in draft
    assert draft["source_data_url"] == "" and draft["polygons"][0]["points"][1] == [100, 10]
    # No scratch file is left behind.
    assert not list((isolated_data_dir / "uploads" / "session").glob("scratch-*"))


def test_a_damaged_portable_draft_leaves_no_scratch(isolated_data_dir: Path):
    broken = _portable(_make_sample_png(160, 96))[:-40]
    portable = upload_stream.store_committed_bytes(
        broken, filename="b.cartovox-trace.json", worlds_root=isolated_data_dir,
        purpose="tracing_draft", content_type="application/json")
    with pytest.raises(ValueError):
        tracing_drafts.draft_action({"action": "import_file", "upload_id": portable["upload_id"]})
    session = isolated_data_dir / "uploads" / "session"
    assert not list(session.glob("scratch-*"))
    assert len(list(session.glob("*.meta"))) == 1  # only the draft file itself


def test_a_draft_lets_go_of_a_picture_it_replaced(isolated_data_dir: Path):
    first = upload_stream.store_committed_bytes(_make_sample_png(160, 96, seed=1), filename="a.png",
                                                worlds_root=isolated_data_dir, purpose="tracing_source")
    second = upload_stream.store_committed_bytes(_make_sample_png(160, 96, seed=2), filename="b.png",
                                                 worlds_root=isolated_data_dir, purpose="tracing_source")
    draft_id = "aa" * 16
    base = {"format": "cartovox-tracing-draft", "version": 1, "name": "T", "source_name": "a.png",
            "source_width": 160, "source_height": 96, "polygons": []}
    tracing_drafts.draft_action({"action": "save", "id": draft_id, "revision": 0,
                                 "draft": dict(base, source_upload_id=first["upload_id"])})
    tracing_drafts.draft_action({"action": "save", "id": draft_id, "revision": 1,
                                 "draft": dict(base, source_upload_id=second["upload_id"])})
    upload_stream.cleanup_uploads(now=time.time() + 48 * 3600)
    with pytest.raises(upload_stream.UploadError):
        upload_stream.resolve_upload(first["upload_id"])
    assert upload_stream.resolve_upload(second["upload_id"]).path.is_file()

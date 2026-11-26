"""Native Wonderdraft symbol packs: sprites/ layout, .wonderdraft_symbols metadata, anchors, radius, tint modes."""

from __future__ import annotations

import base64
import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import map_symbols
from world import symbol_packs as packs

FIXTURE_ROOT = Path(__file__).resolve().parent / "fixtures" / "wonderdraft_pack"


def _fixture_files(prefix: str = "") -> list[dict[str, str]]:
    rows = []
    # Put .wonderdraft_symbols before pictures, matching browser folder upload order.
    all_files = sorted(
        (p for p in FIXTURE_ROOT.rglob("*") if p.is_file()),
        key=lambda p: (0 if p.name == ".wonderdraft_symbols" else 1, str(p)),
    )
    for path in all_files:
        rel = path.relative_to(FIXTURE_ROOT).as_posix()
        if prefix:
            rel = f"{prefix}/{rel}"
        rows.append({"path": rel, "data": base64.b64encode(path.read_bytes()).decode("ascii")})
    return rows


def _fixture_zip(prefix: str = "MyWonderPack") -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(p for p in FIXTURE_ROOT.rglob("*") if p.is_file()):
            rel = path.relative_to(FIXTURE_ROOT).as_posix()
            archive.writestr(f"{prefix}/{rel}" if prefix else rel, path.read_bytes())
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture()
def base(tmp_path):
    return str(tmp_path / "data")


@pytest.mark.parametrize("mode", ["folder", "zip"])
def test_wonderdraft_pack_imports_categories_anchors_radius_and_draw_modes(base, mode):
    payload = (
        {"name": "WonderFixture", "files": _fixture_files()}
        if mode == "folder"
        else {"name": "WonderFixture", "zip": _fixture_zip()}
    )
    result = packs.import_pack(payload, base)
    assert result["added"] == 6
    assert result["skipped"] == []

    pack = packs.symbols(result["pack"]["id"], base)
    by_name = {s["name"]: s for s in pack["symbols"]}

    # Category mapping
    assert by_name["Spire Peak"]["kind"] == "mountains"
    assert by_name["Spire Peak"]["group"] == "peaks"
    assert by_name["Ash Volcano"]["kind"] == "volcanoes"
    assert by_name["Painted Ridge"]["kind"] == "mountains"
    assert by_name["Tall Pine"]["kind"] == "trees"
    assert packs.tree_kind(by_name["Tall Pine"]) == 0  # pine -> conifer
    assert by_name["Stone Keep"]["kind"] == "towns"
    assert by_name["Compass Star"]["kind"] == "symbols"
    assert by_name["Compass Star"]["group"] == "nautical"

    # Draw modes & tint flags
    assert by_name["Spire Peak"]["draw_mode"] == "sample_color" and by_name["Spire Peak"]["tint"] is True
    assert by_name["Ash Volcano"]["draw_mode"] == "normal" and by_name["Ash Volcano"]["tint"] is False
    assert by_name["Painted Ridge"]["draw_mode"] == "custom_colors" and by_name["Painted Ridge"]["tint"] is True
    assert by_name["Tall Pine"]["draw_mode"] == "custom_colors" and by_name["Tall Pine"]["tint"] is True
    assert by_name["Compass Star"]["draw_mode"] == "normal" and by_name["Compass Star"]["tint"] is False

    # Anchors preserved from offset_x / offset_y relative to trimmed bounds
    spire = by_name["Spire Peak"]
    assert spire["offset_x"] == 4.0 and spire["offset_y"] == -18.0
    assert 0.0 < spire["anchor_x"] < 0.5  # positive offset_x shifts anchor left of centre
    assert spire["anchor_y"] > 0.7        # negative offset_y places anchor near foot

    ridge = by_name["Painted Ridge"]
    assert ridge["offset_x"] == -6.0 and ridge["offset_y"] == -16.0
    assert ridge["anchor_x"] > 0.5        # negative offset_x shifts anchor right of centre

    # Radius preserved
    assert spire["radius"] == 30.0
    assert by_name["Ash Volcano"]["radius"] == 44.0
    assert ridge["radius"] == 24.0


def test_pack_stamps_honours_anchors_mirroring_radius_and_tint_modes(base):
    pack_id = packs.import_pack({"name": "Wonder", "zip": _fixture_zip()}, base)["pack"]["id"]
    fallback = SimpleNamespace(painted=False)
    stamps = packs.PackStamps(pack_id, fallback, map_style="natural", base=base)

    manifest = packs.load(pack_id, base)
    by_name = {s["name"]: s for s in manifest["symbols"]}

    # Anchor & mirror check on Painted Ridge (offset_x=-6 -> anchor_x > 0.5)
    ridge = by_name["Painted Ridge"]
    img_a, ax_a, ay_a = stamps._sprite(ridge, "mountains", 60, 60, 0.92, mirror=False)
    img_b, ax_b, ay_b = stamps._sprite(ridge, "mountains", 60, 60, 0.92, mirror=True)
    assert ax_a > img_a.width // 2
    assert ax_b < img_b.width // 2
    assert ay_a == ay_b

    # Custom colors mode remaps Red, Green, Blue channels to distinct colours (not raw FF0000/00FF00/0000FF)
    arr = np.asarray(img_a)
    opaque = arr[..., 3] > 200
    assert opaque.any()
    # Original had pure (255,0,0), (0,255,0), (0,0,255); after custom_colors none remain pure primary masks
    assert not ((arr[opaque, 0] > 245) & (arr[opaque, 1] < 10) & (arr[opaque, 2] < 10)).any()
    assert not ((arr[opaque, 1] > 245) & (arr[opaque, 0] < 10) & (arr[opaque, 2] < 10)).any()

    # Normal mode preserves original volcano colour without tinting
    volcano = by_name["Ash Volcano"]
    v_img, _, _ = stamps._sprite(volcano, "volcanoes", 60, 60, 0.92, mirror=False)
    v_arr = np.asarray(v_img)
    v_opaque = v_arr[..., 3] > 200
    assert abs(float(v_arr[v_opaque, 0].mean()) - 120.0) < 12.0

    # Radius affects placed footprint size (smaller radius -> larger canvas around footprint)
    spire = by_name["Spire Peak"]  # radius=30
    s_img, _, _ = stamps._sprite(spire, "mountains", 60, 60, 0.92, mirror=False)
    r_img, _, _ = stamps._sprite(ridge, "mountains", 60, 60, 0.92, mirror=False)  # radius=24
    assert r_img.width > s_img.width


def test_world_library_and_picture_bytes_honour_wonderdraft_metadata(base):
    pack_id = packs.import_pack({"name": "Wonder", "zip": _fixture_zip()}, base)["pack"]["id"]
    lib = packs.world_library(map_symbols.library(), pack_id, "natural", base)

    mountain_layers = [
        sym["layers"][0] for sym in lib["symbols"].values() if sym["kind"] == "mountain"
    ]
    assert mountain_layers
    assert all("anchor_x" in layer and "anchor_y" in layer and "radius" in layer for layer in mountain_layers)
    assert any("tint=" in layer["href"] for layer in mountain_layers)

    # picture_bytes with tint on a custom_colors symbol uses recolour_custom and keeps black outline black
    manifest = packs.load(pack_id, base)
    keep = next(s for s in manifest["symbols"] if s["name"] == "Stone Keep")
    png_bytes = packs.picture_bytes(pack_id, keep["id"], tint="#4477aa", base=base)
    img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    arr = np.asarray(img)
    # Interior was pure red (255, 0, 0) -> becomes primary tint #4477aa
    center = arr[arr.shape[0] // 2, arr.shape[1] // 2]
    assert abs(int(center[0]) - 0x44) <= 2 and abs(int(center[1]) - 0x77) <= 2 and abs(int(center[2]) - 0xAA) <= 2
    # Border was pure black (0, 0, 0) -> stays black
    edge = arr[0, 0]
    assert edge[0] == 0 and edge[1] == 0 and edge[2] == 0


def test_multibatch_folder_upload_and_invalid_wonderdraft_json_handling(base):
    all_files = _fixture_files()
    meta_only = [f for f in all_files if f["path"].endswith(".wonderdraft_symbols")]
    pics = [f for f in all_files if not f["path"].endswith(".wonderdraft_symbols")]

    # First batch carries metadata + one picture, second batch carries the rest via add_files.
    first = packs.import_pack({"name": "Batched", "files": meta_only + pics[:1]}, base)
    second = packs.add_files(first["pack"]["id"], pics[1:], base)
    assert first["added"] + second["added"] == 6
    by_name = {s["name"]: s for s in packs.symbols(first["pack"]["id"], base)["symbols"]}
    assert by_name["Tall Pine"]["draw_mode"] == "custom_colors"
    assert by_name["Tall Pine"]["radius"] == 18.0

    # Invalid .wonderdraft_symbols JSON is reported in skipped without losing the PNGs.
    bad_meta = {"path": "sprites/mountains/peaks/.wonderdraft_symbols", "data": base64.b64encode(b"{not json").decode()}
    one_pic = next(f for f in pics if "spire_peak.png" in f["path"])
    res = packs.import_pack({"name": "BadMeta", "files": [bad_meta, one_pic]}, base)
    assert res["added"] == 1
    assert any(".wonderdraft_symbols" in str(line) for line in res["skipped"])

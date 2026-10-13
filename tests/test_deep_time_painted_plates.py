"""Plates the author paints in Deep Time (Delta V3, TF-15).

"I'd like to be able to draw my own plates." A painting numbers plates as
the author sees them; the run has exactly those plates, each painted plate
must be one piece, unpainted ground joins the nearest painted plate, and a
painted plate carries its outline through the run as a rigid body instead of
being redrawn from a moving seed every step.
"""
from __future__ import annotations

import base64
import dataclasses
import io
import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
from PIL import Image
import pytest

from studio_routes.geologic_history import dispatch_history_route
from world.geologic_history import (
    CycleConfig, GeologicCycle, initial_plate_preview, load_plate_mask,
    painted_plate_count)

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
W, H = 96, 48


def _config(n_plates, **overrides):
    return dataclasses.replace(
        CycleConfig(), width=W, height=H, n_plates=n_plates,
        plate_mask="initial_plates.png", **overrides).validate()


def _halves():
    """Two plates split down the middle, the seam plate wrapping round."""
    painting = np.zeros((H, W), dtype=np.int16)
    painting[:, 24:72] = 1
    painting[:, :24] = 2
    painting[:, 72:] = 2
    return painting


def _rigid_claims(cycle):
    """Where each cell stood at the start, turned back through each plate's
    rotation: the outline a painted plate should still have."""
    g = cycle.grid
    flat = g.xyz.reshape(-1, 3)
    claims = np.zeros((g.h * g.w, cycle.cfg.n_plates), dtype=bool)
    for index in range(cycle.cfg.n_plates):
        previous = flat @ cycle.plate_rotation[index]
        lat = np.arcsin(np.clip(previous[:, 2], -1.0, 1.0))
        lon = np.arctan2(previous[:, 1], previous[:, 0])
        row = np.clip(np.floor((np.pi / 2 - lat) / np.pi * g.h).astype(int),
                      0, g.h - 1)
        col = np.floor((lon + np.pi) / (2 * np.pi) * g.w).astype(int) % g.w
        claims[:, index] = cycle.painted_plates[row, col] == index
    sole = (claims.sum(axis=1) == 1).reshape(g.h, g.w)
    return np.argmax(claims, axis=1).reshape(g.h, g.w), sole


def test_the_run_starts_from_exactly_the_painting():
    cycle = GeologicCycle(_config(2), None, _halves())
    painted = cycle.state.plate_id
    assert set(np.unique(painted)) == {0, 1}
    # Plate 2 wraps across the seam and is still one plate.
    assert painted[10, 0] == painted[10, 95] == painted[10, 5]
    assert painted[10, 40] != painted[10, 0]
    assert cycle.painted_numbers == [1, 2]


def test_unpainted_ground_joins_the_nearest_painted_plate():
    painting = np.zeros((H, W), dtype=np.int16)
    painting[20:28, 10:20] = 1
    painting[20:28, 60:70] = 2
    cycle = GeologicCycle(_config(2), None, painting)
    plate = cycle.state.plate_id
    assert (plate >= 0).all()
    assert plate[24, 12] == 0 and plate[24, 65] == 1
    assert plate[24, 30] == 0 and plate[24, 50] == 1


def test_a_plate_in_pieces_is_refused_in_plain_words():
    painting = _halves()
    painting[10:14, 40:44] = 2          # a speck of plate 2 inside plate 1
    with pytest.raises(ValueError, match="Plate 2 is painted in 2 separate pieces"):
        GeologicCycle(_config(2), None, painting)


def test_one_plate_or_the_wrong_count_is_refused():
    painting = np.zeros((H, W), dtype=np.int16)
    painting[:, :48] = 1
    with pytest.raises(ValueError, match="at least two plates"):
        GeologicCycle(_config(2), None, painting)
    with pytest.raises(ValueError, match="3 plates but 2 were painted"):
        GeologicCycle(_config(3), None, _halves())
    # Two plates need the painting; the model still seeds three at least.
    with pytest.raises(ValueError, match="between 3 and 80"):
        dataclasses.replace(CycleConfig(), n_plates=2).validate()


def test_continental_plates_come_first_and_a_placed_plate_lends_its_heading():
    crust = np.zeros((H, W), dtype=bool)
    crust[8:40, 2:22] = True             # crust only under painted plate 2
    painting = _halves()
    cfg = _config(2, plate_hints=((0.0, -120.0, 90.0),))
    cycle = GeologicCycle(cfg, crust, painting)
    assert cycle.continental_plate_count == 1
    # Painted plate 2 (crust) is model plate 0; painted plate 1 is plate 1.
    assert cycle.painted_numbers == [2, 1]
    assert cycle.state.plate_id[24, 12] == 0
    # The hint at 120 W stands on painted plate 2 and sends it east.
    seed = cycle.plate_seed_xyz[0]
    velocity = np.cross(cycle.plate_euler_xyz[0], seed)
    east = np.cross([0.0, 0.0, 1.0], seed)
    assert velocity @ east / (np.linalg.norm(velocity) * np.linalg.norm(east)) > 0.99


def test_painted_outlines_survive_the_steps():
    """The point of carrying the painting rigidly: after twenty steps the
    map still is the painting, moved. A seed-drawn mosaic loses it in a few
    (measured 40-75% agreement at step 0 for 1-16 seeds per plate)."""
    base = dataclasses.replace(CycleConfig(), seed=991, width=W, height=H)
    painting = (GeologicCycle(base).state.plate_id + 1).astype(np.int16)
    from world.analysis import label_components
    grid = GeologicCycle(base).grid
    for number in range(1, int(painting.max()) + 1):
        labels, pieces = label_components(grid, painting == number)
        for piece in pieces[1:]:
            painting[labels == int(piece["id"])] = 0
    cfg = dataclasses.replace(base, n_plates=int(painting.max()),
                              plate_mask="initial_plates.png")
    cycle = GeologicCycle(cfg, None, painting)
    for _ in range(20):
        cycle.step()
    truth, sole = _rigid_claims(cycle)
    agreement = float((cycle.state.plate_id[sole] == truth[sole]).mean())
    # 0.99 at Studio's 240x120; the coarse test grid gives the crust pass,
    # which re-labels the cells continental crust lands on, a larger share.
    assert agreement > 0.9, agreement
    assert sole.mean() > 0.25
    # Every plate is still on the map, and the map is still a partition.
    assert len(np.unique(cycle.state.plate_id)) == cfg.n_plates


def test_without_a_painting_the_painted_path_is_never_taken(monkeypatch):
    """Neutrality: an unpainted run must not touch the new code. The saved
    arrays were also hashed at the parent commit and after this change for
    four runs (two grids, hints, legacy layout) and were identical."""
    called = []
    monkeypatch.setattr(
        GeologicCycle, "_painted_plates_now",
        lambda self: called.append(1) or self._nearest_plate(self.grid.xyz))
    cfg = dataclasses.replace(CycleConfig(), width=W, height=H,
                              duration_myr=30.0)
    cycle = GeologicCycle(cfg)
    assert cycle.painted_plates is None and cycle.plate_rotation is None
    cycle.run()
    assert called == []


def _png(painting: np.ndarray) -> bytes:
    rgba = np.zeros((*painting.shape, 4), dtype=np.uint8)
    rgba[..., 0] = painting
    rgba[..., 3] = 255
    out = io.BytesIO()
    Image.fromarray(rgba, mode="RGBA").save(out, format="PNG")
    return out.getvalue()


def test_the_painting_round_trips_through_a_png_at_any_size():
    painting = _halves()
    big = np.kron(painting, np.ones((5, 5), dtype=np.int16))   # 240x480
    loaded = load_plate_mask(io.BytesIO(_png(big)), W, H)
    np.testing.assert_array_equal(loaded, painting)
    assert painted_plate_count(loaded) == 2


def test_the_preview_is_the_run_start_and_the_route_serves_it(tmp_path):
    cfg = _config(2)
    preview = initial_plate_preview(cfg, None, _halves())
    ids = np.frombuffer(base64.b64decode(preview["ids"]), dtype=np.uint8)
    cycle = GeologicCycle(cfg, None, _halves())
    np.testing.assert_array_equal(
        ids.reshape(H, W), cycle.state.plate_id + 1)
    assert preview["plate_count"] == 2

    data_url = "data:image/png;base64," + base64.b64encode(
        _png(_halves())).decode("ascii")
    served = dispatch_history_route(
        "POST", "/api/geologic-history/initial-plates",
        worlds_root=str(tmp_path),
        body={"seed": 60613, "height": 48, "plate_mask": data_url})
    assert served.status == 200
    assert served.body["plate_count"] == 2 and served.body["width"] == W
    # Without a painting the generated mosaic comes back, and a painting in
    # pieces is refused with the same plain words the run would use.
    generated = dispatch_history_route(
        "POST", "/api/geologic-history/initial-plates",
        worlds_root=str(tmp_path), body={"seed": 60613, "height": 48})
    assert generated.body["plate_count"] == 12
    broken = _halves()
    broken[10:14, 40:44] = 2
    refused = dispatch_history_route(
        "POST", "/api/geologic-history/initial-plates",
        worlds_root=str(tmp_path),
        body={"seed": 60613, "height": 48, "plate_mask": "data:image/png;base64,"
              + base64.b64encode(_png(broken)).decode("ascii")})
    assert refused.status == 400
    assert "Plate 2 is painted in 2 separate pieces" in refused.body["error"]


def test_a_painted_run_records_its_plates(tmp_path):
    data_url = "data:image/png;base64," + base64.b64encode(
        _png(_halves())).decode("ascii")
    response = dispatch_history_route(
        "POST", "/api/geologic-history/run", worlds_root=str(tmp_path),
        body={"seed": 5, "height": 48, "duration_myr": 100,
              "n_plates": 12, "plate_mask": data_url})
    from tests.test_geologic_history_jobs import wait_for_history
    manifest = wait_for_history(tmp_path, response)
    config = manifest["config"]
    assert config["n_plates"] == 2
    assert config["plate_mask"] == "initial_plates.png"
    assert manifest["selected_foundation"]["painted_plates"] is True
    directory = tmp_path / ".geologic-history" / manifest["id"]
    assert (directory / "initial_plates.png").is_file()
    with np.load(directory / "history_data.npz") as data:
        first = data["s000_plate_id"]
        last = data[f"{manifest['snapshots'][-1]['array_prefix']}_plate_id"]
    assert set(np.unique(first)) == {0, 1}
    assert set(np.unique(last)) == {0, 1}
    listing = dispatch_history_route(
        "GET", "/api/geologic-histories", worlds_root=str(tmp_path))
    assert listing.body["histories"][0]["painted_plates"] is True


def test_the_editor_sends_the_painting_with_the_run():
    script = (ROOT / "web" / "geologic-history.js").read_text(encoding="utf-8")
    route = (ROOT / "studio_routes" / "geologic_history.py").read_text(encoding="utf-8")
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for control in ("history-paint-plates", "history-plate-canvas",
                    "history-plate-swatches", "history-plate-fill",
                    "history-plate-clear", "history-show-plates",
                    "history-adopt-plates", "history-plates-painted"):
        assert f'id="{control}"' in page, control
    assert "payload.plate_mask = plateDataUrl()" in script
    assert "/api/geologic-history/initial-plates" in script
    assert 'body.get("plate_mask")' in route


def _run_editor(script: str):
    module = (ROOT / "web" / "deep-time-editor.js").as_posix()
    completed = subprocess.run(
        [NODE, "-e", f"const editor = require({json.dumps(module)});\n{script}"],
        capture_output=True, text=True, timeout=30)
    if completed.returncode:
        raise AssertionError(completed.stderr)
    return json.loads(completed.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required for editor geometry")
def test_the_editor_paints_fills_and_checks_pieces_across_the_seam():
    result = _run_editor("""
      const width = 12, height = 6;
      const ids = new Uint8Array(width * height);
      // A stroke from the right edge out past it wraps onto the left.
      editor.stampPlateStroke(ids, width, height, {x: 11, y: 3}, {x: 13, y: 3}, 0.6, 1);
      const wrapped = ids[3 * width + 0] === 1 && ids[3 * width + 11] === 1;
      // Fill the rest with plate 2, then read the audit on the run grid.
      const filled = editor.fillPlateRegion(ids, width, height, 5, 0, 2);
      const audit = editor.analysePlates(ids, width, height);
      // Two specks of plate 3 far apart are two pieces.
      ids[0] = 3; ids[5 * width + 6] = 3;
      const split = editor.analysePlates(ids, width, height);
      const sampled = editor.samplePlates(ids, width, height, 6, 3);
      process.stdout.write(JSON.stringify({wrapped, filled,
        plates: audit.plates, pieces: audit.pieces, split: split.split,
        threePieces: split.pieces[3], sampledLength: sampled.length,
        sampledFirst: sampled[0]}));
    """)
    assert result["wrapped"] is True
    assert result["filled"] > 0
    assert result["plates"] == [1, 2]
    assert result["pieces"] == {"1": 1, "2": 1}
    assert result["split"] == [3] and result["threePieces"] == 2
    # Target pixel 0 samples the source pixel under its centre, which is
    # source pixel 1 (plate 2), the way the server's nearest sampling does.
    assert result["sampledLength"] == 18 and result["sampledFirst"] == 2

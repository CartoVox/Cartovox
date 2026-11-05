"""The World map's polyhedral turn: "Fewest cuts" on the World map itself.

What is held: a turned icosahedron's projection id carries its turn and
comes back as the same rotation; the browser's copy draws the turned sheet
exactly as the server does, both ways; the world's turn is found once, kept
with the world and found again when the land changes (but not when the
fields are only written again); the presentation saves the choice and the
World map's catalogue names the turned id; a sheet warps through it.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import icosahedral as ico
from world import presentation as pr

ROOT = Path(__file__).resolve().parents[1]


def _land(seed=3, shape=(90, 180)):
    rows, cols = np.mgrid[0:shape[0], 0:shape[1]]
    noise = np.random.default_rng(seed).normal(0.0, 0.25, shape)
    return (np.sin(cols / (9.0 + seed)) + np.cos(rows / 7.0) + noise) > 0.8


def _world(directory, land, *, turn="fewest-cuts"):
    elevation = np.where(land, 400.0, -2000.0).astype(np.float32)
    np.savez_compressed(os.path.join(directory, "world_data.npz"), land=land, elevation=elevation)
    body = {"schema_version": 2, "projection": "icosahedron", "map_style": "natural"}
    if turn:
        body["polyhedral_turn"] = turn
    Path(directory, "presentation.json").write_text(json.dumps(body))
    return str(directory)


def _points(count, seed):
    points = np.random.default_rng(seed).normal(size=(count, 3))
    return ico.degrees(points / np.linalg.norm(points, axis=1, keepdims=True))


def test_a_turn_id_carries_its_rotation():
    rotation = ico.fewest_cuts_rotation(_land())
    token = ico.turn_id(rotation)
    assert ico.is_turn_id(token) and pr.normalise_projection(token) == token
    assert pr.projection_base(token) == "icosahedron"
    again = ico.rotation_of(token)
    assert np.allclose(again @ again.T, np.eye(3), atol=1e-12)
    assert np.abs(again - rotation).max() < 1e-5
    # The id is its own canonical form: written again it is the same.
    assert ico.turn_id(again) == token
    assert pr.describe(token)["id"] == token and pr.describe(token)["short"] == "Polyhedral"
    with pytest.raises(ValueError):
        ico.rotation_of("icosahedron-turn-p1")


def test_the_turned_sheet_goes_there_and_back():
    token = ico.turn_id(ico.fewest_cuts_rotation(_land()))
    lon, lat = _points(4000, 5)
    fx, fy = pr.forward_fraction(token, lon, lat)
    back_lon, back_lat, ok = pr.inverse_fraction(token, fx, fy)
    assert ok.all()
    east = (back_lon - lon + 180.0) % 360.0 - 180.0
    assert np.abs(east * np.cos(np.radians(lat))).max() < 1e-7
    assert np.abs(back_lat - lat).max() < 1e-7
    # Turned, the same point lands somewhere else on the same strip.
    plain_x, _plain_y = pr.forward_fraction("icosahedron", lon, lat)
    assert np.abs(plain_x - fx).max() > 0.05
    assert pr.sheet_aspect(token) == pytest.approx(pr.sheet_aspect("icosahedron"))


@pytest.mark.skipif(not shutil.which("node"), reason="node is required for the browser's copy")
def test_the_browser_draws_the_same_turned_sheet():
    token = ico.turn_id(ico.fewest_cuts_rotation(_land(seed=4)))
    lon, lat = _points(400, 9)
    fx, fy = pr.forward_fraction(token, lon, lat)
    script = f"""
      const p = require({json.dumps(str(ROOT / 'web' / 'map-projection.js'))});
      const id = {json.dumps(token)};
      const pts = {json.dumps(np.column_stack([lon, lat]).tolist())};
      const sheet = {json.dumps(np.column_stack([fx, fy]).tolist())};
      p.setActive(id);
      process.stdout.write(JSON.stringify({{
        f: pts.map(([a, b]) => p.toFraction(id, a, b)),
        back: sheet.map(([x, y]) => p.fromFraction(id, x, y)),
        active: p.activeId(), aspect: p.describe(id).aspect, base: p.base(id),
        lens: p.activeToFraction(pts[0][0], pts[0][1]),
        faces: p.outlines(id).length, sky: p.fromFraction(id, 0.02, 0.02)}}));
    """
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True,
                                    check=True, timeout=60).stdout)
    assert np.abs(np.array([q["x"] for q in out["f"]]) - fx).max() < 1e-12
    assert np.abs(np.array([q["y"] for q in out["f"]]) - fy).max() < 1e-12
    east = (np.array([q["lon"] for q in out["back"]]) - lon + 180.0) % 360.0 - 180.0
    assert np.abs(east * np.cos(np.radians(lat))).max() < 1e-9
    assert np.abs(np.array([q["lat"] for q in out["back"]]) - lat).max() < 1e-9
    assert out["active"] == token and out["base"] == "icosahedron"
    assert out["lens"]["x"] == pytest.approx(fx[0], abs=1e-12)
    assert out["aspect"] == pytest.approx(pr.sheet_aspect("icosahedron"), abs=1e-4)
    assert out["faces"] == 20 and out["sky"] is None


def test_the_turn_is_kept_and_found_again_when_the_land_changes(tmp_path):
    world = _world(tmp_path, _land(seed=3))
    first = pr.viewing_projection(world)
    assert ico.is_turn_id(first)
    record = json.loads((tmp_path / pr.TURN_FILE).read_text())
    assert record["projection"] == first
    assert record["land_on_cuts"]["fewest-cuts"] < record["land_on_cuts"]["pole"]
    # A warped sheet kept for this turn, to see it cleared with the turn.
    cache = tmp_path / "projections" / first
    cache.mkdir(parents=True)
    # The fields written again with the same land: the same turn, no search.
    land = _land(seed=3)
    np.savez_compressed(tmp_path / "world_data.npz", land=land,
                        elevation=np.where(land, 900.0, -100.0).astype(np.float32))
    assert pr.viewing_projection(world) == first and cache.is_dir()
    # A rebuild that moved the land: a new turn, and the old one's sheets go.
    moved = np.roll(_land(seed=7), 40, axis=1)
    np.savez_compressed(tmp_path / "world_data.npz", land=moved,
                        elevation=np.where(moved, 400.0, -2000.0).astype(np.float32))
    second = pr.viewing_projection(world)
    assert ico.is_turn_id(second) and second != first
    assert json.loads((tmp_path / pr.TURN_FILE).read_text())["projection"] == second
    assert not cache.exists()


def test_pole_up_is_the_default_and_the_choice_is_saved(tmp_path):
    world = _world(tmp_path, _land(), turn=None)
    assert "polyhedral_turn" not in pr.load_presentation(world)
    assert pr.viewing_projection(world) == "icosahedron"
    assert not (tmp_path / pr.TURN_FILE).exists()
    saved = pr.save_presentation(world, {"polyhedral_turn": "fewest-cuts"})
    assert saved["polyhedral_turn"] == "fewest-cuts"
    assert ico.is_turn_id(pr.viewing_projection(world))
    # Another projection keeps the choice for later, but draws plainly.
    pr.save_presentation(world, {"projection": "robinson"})
    assert pr.viewing_projection(world) == "robinson"
    assert pr.save_presentation(world, {"polyhedral_turn": "pole"}).get("polyhedral_turn") is None


def test_the_catalogue_and_the_warp_use_the_turn(tmp_path):
    from world.map_tiles import render_tile  # noqa: F401  (the id is accepted there)
    world = _world(tmp_path, _land(seed=5))
    token = pr.viewing_projection(world)
    sheet = Image.new("RGB", (180, 90), (20, 60, 160))
    plain = np.asarray(pr.project_image(sheet, "icosahedron"))
    turned = np.asarray(pr.project_image(sheet, token))
    assert plain.shape == turned.shape and (turned[..., 3] > 0).mean() > 0.5
    # The vector map's lens draws through the same solid.
    from world.vector_map import Lens
    lens = Lens(token, 0.0, (0.0, 0.0, 100.0, 50.0), 0.1)
    assert np.allclose(lens.solid.rotation, ico.rotation_of(token))
    x, y = lens.point(12.0, 34.0)
    fx, fy = pr.forward_fraction(token, 12.0, 34.0)
    assert (x, y) == pytest.approx((float(fx) * 100.0, float(fy) * 50.0))

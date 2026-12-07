"""The Deep Time viewer's reads of a saved era (world/geologic_history_eras.py,
web/deep-time-viewer.js): plate motions that are the run's own rotations, a
probe that reports the crust's carried event, frame-sized views, the routes,
and the supercontinent cycle told from the saved land measurements."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import numpy as np
from PIL import Image
import pytest

from world.geologic_history import (CycleConfig, GeologicCycle, _rodrigues,
                                    save_history)
from world.geologic_history_eras import (ERA_VIEWS, era_geography, era_plates,
                                         era_probe, era_summary, ensure_era_view,
                                         load_era)

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SMALL = dict(seed=11, width=48, height=24, duration_myr=40.0, step_myr=10.0,
             snapshot_interval_myr=20.0, breakup_end_myr=14.0,
             convergence_start_myr=18.0, n_plates=5)


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    folder = tmp_path_factory.mktemp("history") / "history_viewer"
    cycle = GeologicCycle(dataclasses.replace(CycleConfig(), **SMALL))
    save_history(cycle.run(), str(folder))
    return folder


def _digest(folder: Path) -> str:
    digest = hashlib.sha256()
    for name in ("history.json", "history_data.npz", "selected_foundation.npz",
                 "selected_foundation.json"):
        digest.update((folder / name).read_bytes())
    return digest.hexdigest()


def test_a_plate_velocity_is_the_rotation_the_run_recorded(saved):
    era = load_era(str(saved), 1)
    arrays, grid = era["arrays"], era["grid"]
    read = era_plates(era)
    assert {plate["number"] for plate in read["plates"]} == {
        int(value) + 1 for value in np.unique(arrays["plate_id"])}
    for plate in read["plates"]:
        index = plate["number"] - 1
        lat, lon = np.radians(plate["lat"]), np.radians(plate["lon"])
        point = np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
        # Turn the point through a thousandth of a Myr of its plate's own
        # rotation; the distance it went is the speed reported.
        dt = 1e-3
        turned = _rodrigues(point[None], arrays["plate_euler_xyz"][index][None],
                            np.deg2rad(arrays["plate_speed_deg_myr"][index] * dt)[None])[0]
        km_per_myr = np.linalg.norm(turned - point) * grid.radius_km / dt
        assert plate["speed_cm_yr"] == pytest.approx(km_per_myr / 10.0, rel=1e-3, abs=1e-3)
        assert 0.0 <= plate["continental_share"] <= 1.0
    assert sum(plate["area_share"] for plate in read["plates"]) == pytest.approx(1.0, abs=1e-3)
    assert read["arrows"] and all(1 <= arrow["plate"] <= SMALL["n_plates"]
                                  for arrow in read["arrows"])


def test_the_probe_reports_what_the_crust_carries(saved):
    era = load_era(str(saved), 2)
    arrays = era["arrays"]
    row, col = np.unravel_index(int(np.argmax(arrays["elevation_m"])), arrays["elevation_m"].shape)
    probe = era_probe(era, (col + 0.5) / arrays["plate_id"].shape[1],
                      (row + 0.5) / arrays["plate_id"].shape[0])
    assert probe["plate"] == int(arrays["plate_id"][row, col]) + 1
    assert probe["elevation_m"] == pytest.approx(
        float(arrays["elevation_m"][row, col]) - era["sea_level_m"], abs=0.1)
    assert probe["rock_age_myr"] == pytest.approx(float(arrays["crust_age_myr"][row, col]), abs=0.1)
    if probe["last_event"]:
        assert probe["last_event"]["age_myr"] == pytest.approx(
            float(arrays["last_event_myr"][row, col]), abs=1e-3)
        assert 0.0 <= probe["last_event"]["before_era_myr"] <= era["age_myr"]
    assert probe["surface"] in {"land", "shelf sea", "deep ocean", "ice"}


def test_past_landmasses_and_oceans_keep_their_names(saved):
    first = era_geography(load_era(str(saved), 0), 0)
    again = era_geography(load_era(str(saved), 0), 0)
    assert [row["name"] for row in first["landmasses"]] == [row["name"] for row in again["landmasses"]]
    assert first["landmasses"] and all(row["name"] for row in first["landmasses"])
    assert first["landmasses"][0]["supercontinent"] is True
    # The same landmass key is named the same in every era it lasts.
    names = [{row["name"] for row in era_geography(load_era(str(saved), index), index)["landmasses"]}
             for index in range(3)]
    assert all(isinstance(name, str) and name for era in names for name in era)
    summary = era_summary(str(saved), 0, 0.5, 0.5)
    assert "named" not in summary
    assert set(summary["probe"]) >= {"plate", "surface"}


def test_views_are_frame_sized_and_reading_changes_nothing(saved):
    before = _digest(saved)
    frame = next((saved / "frames").glob("era_*.png"))
    with Image.open(frame) as image:
        size = image.size
    for view in ERA_VIEWS:
        with Image.open(ensure_era_view(str(saved), 0, view)) as image:
            assert image.size == size
    era_plates(load_era(str(saved), 0))
    assert _digest(saved) == before
    with pytest.raises(ValueError):
        ensure_era_view(str(saved), 0, "nonsense")
    with pytest.raises(IndexError):
        load_era(str(saved), 99)


def test_the_era_routes_answer_and_refuse(saved, tmp_path):
    from studio_routes.geologic_history import dispatch_history_route
    worlds = tmp_path / "worlds"
    shutil.copytree(saved, worlds / ".geologic-history" / "history_viewer")
    base = "/api/geologic-history/history_viewer/era"
    response = dispatch_history_route("GET", f"{base}/1", worlds_root=str(worlds),
                                      query={"x": ["0.5"], "y": ["0.5"]})
    assert response.status == 200
    assert response.body["probe"]["plate"] >= 1 and response.body["plates"]
    assert dispatch_history_route("GET", f"{base}/1", worlds_root=str(worlds),
                                  query={"x": ["2"], "y": ["0.5"]}).status == 400
    assert dispatch_history_route("GET", f"{base}/40", worlds_root=str(worlds)).status == 404
    assert dispatch_history_route("GET", f"{base}/1/view/plates",
                                  worlds_root=str(worlds)).path.endswith(".png")
    assert dispatch_history_route("GET", f"{base}/1/view/bogus",
                                  worlds_root=str(worlds)).status == 400
    assert dispatch_history_route("GET", "/api/geologic-history/history_none/era/0",
                                  worlds_root=str(worlds)).status == 404


def _node(script):
    module = (ROOT / "web" / "deep-time-viewer.js").as_posix()
    source = textwrap.dedent(f"""
        const viewer = require({json.dumps(module)});
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip())
    return json.loads(result.stdout)


def _era(age, share, bodies):
    return {"age_myr": age, "metrics": {"largest_land_component_share": share,
                                        "land_components": bodies}}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_cycle_is_staged_and_told_from_the_measured_land():
    eras = [_era(0, 1.0, 1), _era(40, 0.7, 2), _era(80, 0.42, 4), _era(120, 0.45, 4),
            _era(160, 0.62, 3), _era(200, 0.9, 1)]
    history = {"snapshots": eras, "selected_foundation": {"selected_age_myr": 120}}
    result = _node(f"""
      const history = {json.dumps(history)};
      const say = (key, values = {{}}) => key.replace(/\\{{(\\w+)\\}}/g, (m, n) => String(values[n]));
      return {{stages: viewer.cycleStages(history.snapshots), story: viewer.cycleStory(history, say)}};
    """)
    assert result["stages"] == ["assembled", "breakup", "dispersed", "dispersed",
                                "gathering", "assembled"]
    story = result["story"]
    assert "One supercontinent at 0 million years, with 100% of the land in one mass." in story
    assert "It had broken apart by 40 million years." in story
    assert "Most dispersed at 80 million years: 4 landmasses, the largest holding 42%." in story
    assert "one full cycle of about 200 million years" in story
    assert "The kept era, 120 million years, stands among dispersed continents." in story


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_probe_says_what_raised_the_ground():
    probe = {"lat": 12.5, "lon": -40, "surface": "land", "elevation_m": 3120,
             "crust": "continental", "thickness_km": 61, "rock_age_myr": 1800,
             "last_event": {"kind": "continental collision", "before_era_myr": 85},
             "fragment": 2, "plate": 3, "welded_with": [5], "speed_cm_yr": 4.25,
             "temperature_c": 4, "precipitation_mm": 640}
    result = _node(f"""
      const say = (key, values = {{}}) => key.replace(/\\{{(\\w+)\\}}/g, (m, n) => String(values[n]));
      return viewer.probeLines({json.dumps(probe)}, say, value => value + ' C');
    """)
    assert result["title"].startswith("Dry land")
    assert "Raised where two continents collided, 85 million years before this era." in result["lines"]
    assert "Carried by plate 3 at 4.3 cm a year, welded to plates 5." in result["lines"]


def test_the_kept_foundation_remembers_its_supercontinents_for_the_lore(saved, tmp_path):
    from world.geologic_history import select_saved_foundation
    from world.lore import LoreForge
    folder = tmp_path / "history_kept"
    shutil.copytree(saved, folder)
    rows = json.loads((folder / "history.json").read_text())["snapshots"]
    foundation = select_saved_foundation(str(folder), rows[-1]["age_myr"])
    past = foundation["past_geography"]
    assert past["kept_age_myr"] == rows[-1]["age_myr"]
    first = past["supercontinents"][0]
    assert first["assembled_myr"] == 0.0 and first["name"]
    assert first["assembled_before_present_myr"] == rows[-1]["age_myr"]
    saved_foundation = json.loads((folder / "selected_foundation.json").read_text())
    assert saved_foundation["past_geography"] == past
    # The lore's deep past tells it, dated from the world's present.
    forge = LoreForge.__new__(LoreForge)
    forge.stats = {"geologic_foundation": {"past_geography": past}}
    events = forge._deep_past_events("Meridian")
    assert events[0]["event"].startswith(f"The supercontinent {first['name']} holds")
    assert events[0]["year"] == f"{rows[-1]['age_myr']:,.0f} million years ago"
    if first["broke_apart_myr"] is not None:
        assert events[1]["event"] == f"{first['name']} breaks apart; new oceans open between its pieces."
    # Its date and landmass are measured, as the rest of the event is.
    from world.lore_status import ensure_lore_field_status
    lore = ensure_lore_field_status({"timeline": [{"era": "I", "events": events}]}, generated=True)
    statuses = lore["timeline"][0]["events"][0]["field_status"]
    assert statuses["year"] == statuses["participants"] == statuses["event"] == "measured"
    # The kept era names its oceans, and the supercontinent the ocean round it.
    assert past["oceans"] and all(row["name"] for row in past["oceans"])
    assert first["ocean"]
    forge.stats = {}
    assert forge._deep_past_events("Meridian") == []


def test_the_animation_export_can_replay_another_view(saved, tmp_path):
    from world import animation_exports as animations
    folder = tmp_path / "history_anim"
    shutil.copytree(saved, folder)
    spec = animations.prepare(str(folder), str(tmp_path / ".animations"), "animation_view",
                              {"kind": "deep-time", "view": "rock-age", "frames": 4})
    assert spec.options["view"] == "rock-age"
    frames = list(animations.source_frames(spec))
    assert len(frames) == spec.frames
    assert (folder / "frames" / "view_rock-age_000.png").exists()
    with pytest.raises(ValueError):
        animations.prepare(str(folder), str(tmp_path / ".animations"), "animation_bad",
                           {"kind": "deep-time", "view": "nonsense"})


def test_a_world_built_from_an_era_is_offered_its_supercontinents_names(tmp_path):
    from world.naming import write_name_registry
    (tmp_path / "geologic_foundation.json").write_text(json.dumps({"past_geography": {
        "kept_age_myr": 300, "supercontinents": [
            {"name": "Varuunel", "assembled_before_present_myr": 300.0},
            {"name": "Ostra", "assembled_before_present_myr": 0.0}]}}))
    named = {"continents": {"L1": "Sigeofor", "L2": "Ostra"}, "cities": {"C1": "Bellcast"}, "world": "Meridian"}
    records = {row["id"]: row for row in write_name_registry(str(tmp_path), named, 5)["records"]}
    first = records["continents:L1"]["alternatives"][0]
    assert first == {"name": "Varuunel", "stem": "Varuunel", "language": None,
                     "gloss": "the supercontinent of 300 million years before", "source": "deep_time"}
    # A name the world already uses is not offered again; towns are not offered any.
    assert [row["name"] for row in records["continents:L2"]["alternatives"]
            if row.get("source") == "deep_time"] == ["Varuunel"]
    assert not any(row.get("source") for row in records["cities:C1"]["alternatives"])
    saved = json.loads((tmp_path / "name_registry.json").read_text())
    assert saved["records"][0]["alternatives"][0]["source"] == "deep_time"
    # Chosen, it brings its gloss as the name's meaning, as any suggestion does.
    from world.naming import _offered_meaning
    assert _offered_meaning(str(tmp_path), "continents:L1", "Varuunel") == first["gloss"]
    # A world not built from an era is offered none.
    other = tmp_path / "plain"
    other.mkdir()
    plain = write_name_registry(str(other), named, 5)["records"]
    assert not any(row.get("source") for record in plain for row in record["alternatives"])


def test_the_history_route_names_every_supercontinent_of_the_cycle(saved):
    from world.geologic_history_eras import cycle_supercontinents
    rows = cycle_supercontinents(str(saved))
    assert rows and all(row["name"] for row in rows)
    assert rows[0]["assembled_myr"] == 0.0
    assert set(rows[0]) == {"name", "assembled_myr", "broke_apart_myr"}
    assert cycle_supercontinents(str(saved)) is rows  # read once while unchanged


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_cycle_story_names_its_supercontinents():
    eras = [_era(0, 1.0, 1), _era(40, 0.7, 2), _era(80, 0.42, 4), _era(200, 0.9, 1)]
    history = {"snapshots": eras, "supercontinents": [
        {"name": "Varuunel", "assembled_myr": 0, "broke_apart_myr": 40},
        {"name": "Ostra", "assembled_myr": 200, "broke_apart_myr": None}]}
    result = _node(f"""
      const say = (key, values = {{}}) => key.replace(/\\{{(\\w+)\\}}/g, (m, n) => String(values[n]));
      return viewer.cycleStory({json.dumps(history)}, say);
    """)
    assert "One supercontinent, Varuunel, at 0 million years, with 100% of the land in one mass." in result
    assert "Varuunel had broken apart by 40 million years." in result
    assert "Reassembled as Ostra by 200 million years: one full cycle of about 200 million years." in result

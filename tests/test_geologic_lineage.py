"""Following a continent is a read of its saved geometry, not a world edit."""

import hashlib
from urllib.parse import parse_qs

import numpy as np

from studio_routes.geologic_history import dispatch_history_route
from world.geologic_lineage import continent_lineage
from world.manifest import atomic_write_json


def save_lineage_fixture(directory, frame_url=None):
    """A wide landmass splits into two and then joins again further east."""
    directory.mkdir(parents=True, exist_ok=True)
    arrays = {}
    snapshots = []
    for at, spans in enumerate(([(8, 24)], [(9, 16), (19, 27)], [(12, 28)], [])):
        ground = np.zeros((24, 48), dtype=np.int16)
        terrane = np.full(ground.shape, -1, dtype=np.int16)
        for left, right in spans:
            ground[8:16, left:right] = 1
            terrane[8:16, left:right] = 1 if left < 15 else 2
        prefix = f"s{at:03d}"
        arrays[f"{prefix}_elevation_m"] = np.where(ground, 1000, -3000).astype(np.float32)
        arrays[f"{prefix}_crust_kind"] = ground
        arrays[f"{prefix}_terrane_id"] = terrane
        snapshots.append({"age_myr": at * 20, "array_prefix": prefix,
                          "metrics": {"land_components": len(spans),
                                      "largest_land_component_share": (1 if len(spans) == 1 else .53) if spans else 0},
                          **({"frame_url": frame_url} if frame_url else {})})
    np.savez_compressed(directory / "history_data.npz", **arrays)
    atomic_write_json(str(directory / "history.json"), {
        "kind": "geologic-cycle-history", "config": {"seed": 7, "duration_myr": 60, "width": 48, "height": 24},
        "snapshots": snapshots, "selected_foundation": {"selected_age_myr": 0},
    })


def test_follow_highlights_both_split_parts_and_the_joined_land(tmp_path):
    source = tmp_path / ".geologic-history" / "history_lineage"
    save_lineage_fixture(source)
    archive = source / "history_data.npz"
    before = hashlib.sha256(archive.read_bytes()).hexdigest()

    track = continent_lineage(str(source), 0, .25, .5)
    rows = track["eras"]
    assert (track["width"], track["height"]) == (48, 24)
    assert len(rows[1]["names"]) == 2
    assert [run for run in rows[1]["runs"] if run[0] == 12] == [[12, 9, 16], [12, 19, 27]]
    assert len(rows[2]["names"]) == 1
    assert [run for run in rows[2]["runs"] if run[0] == 12] == [[12, 12, 28]]
    assert rows[3] is None
    earlier = continent_lineage(str(source), 1, .25, .5)
    assert earlier["eras"][0] == rows[0]
    assert earlier["eras"][2] == rows[2]
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before


def test_follow_route_answers_ocean_empty_and_rejects_out_of_range_coordinates(tmp_path):
    save_lineage_fixture(tmp_path / ".geologic-history" / "history_lineage")
    path = "/api/geologic-history/history_lineage/era/0/lineage"
    # Sea is a fair click with nothing to follow: no 400 in the console.
    sea = dispatch_history_route("GET", path, query=parse_qs("x=0&y=0"), worlds_root=str(tmp_path))
    assert sea.status == 200
    assert sea.body["eras"] == [None, None, None, None]
    assert sea.body["note"] == "Choose a continent on the map to follow."
    assert sea.body["i18n"]["note"]["key"] == "Choose a continent on the map to follow."
    response = dispatch_history_route("GET", path, query=parse_qs("x=1.1&y=.5"), worlds_root=str(tmp_path))
    assert response.status == 400
    assert response.body["i18n"]["error"]["key"] == "Choose a point inside the Deep Time map."

"""A hexcrawl sheet: hexes of the stated size, read from the saved world."""

from __future__ import annotations

import csv
import io
import json
import zipfile

import numpy as np
import pytest

from world import hexcrawl


@pytest.fixture
def world(tmp_path):
    height, width = 90, 180
    lat = 90.0 - (np.arange(height) + 0.5) * 2.0
    lon = -180.0 + (np.arange(width) + 0.5) * 2.0
    lon2, lat2 = np.meshgrid(lon, lat)
    land = (lon2 > 0) & (lon2 < 60) & (lat2 > -20) & (lat2 < 40)
    biome = np.where(land, 14, 0)           # land one biome, sea another
    river = land & (np.abs(lat2 - 10) < 1.1)
    realm = np.where(land, 0, -1)
    np.savez(tmp_path / "world_data.npz", elevation=np.where(land, 500.0, -3000.0), land=land,
             biome_id=biome, is_river=river, lake=np.zeros_like(land), realm=realm)
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.0}))
    (tmp_path / "world_summary.json").write_text(json.dumps({"world_name": "Testland", "names": {
        "world": "Testland", "realms": {"C1": "Eastmark"}, "cities": {"C1": "Hightown"}},
        "cradles": [{"lat": 11.0, "lon": 21.0, "row": 39, "col": 100, "realm_id": 0}]}))
    return tmp_path


def test_the_plan_counts_hexes_and_refuses_what_cannot_be_played(world):
    plan = hexcrawl.plan(6371.0, 500, {"north": 40, "south": -20, "west": 0, "east": 60})
    assert plan["within_limit"] and plan["middle_latitude"] == 10.0
    assert plan["columns"] == int(np.floor(60 * 111.19 * np.cos(np.radians(10)) / 500)) + 1
    assert not hexcrawl.plan(6371.0, 5)["within_limit"]
    with pytest.raises(ValueError, match="km across"):
        hexcrawl.plan(6371.0, 0.5)
    with pytest.raises(ValueError, match="north above south"):
        hexcrawl.plan(6371.0, 100, {"north": -5, "south": 5, "west": 0, "east": 1})
    with pytest.raises(ValueError, match="larger hex or a smaller region"):
        hexcrawl.build(str(world), 5)


def test_each_hex_is_read_from_the_world(world):
    sheet = hexcrawl.build(str(world), 400, {"north": 40, "south": -20, "west": -20, "east": 80})
    cells = sheet["hexes"]
    assert len({cell["hex"] for cell in cells}) == len(cells)
    on_land = [cell for cell in cells if cell["land_share"] == 1.0]
    at_sea = [cell for cell in cells if cell["land_share"] == 0.0]
    assert on_land and at_sea
    assert all(cell["terrain"] != "Open ocean" and cell["realm"] == "Eastmark" for cell in on_land)
    assert all(cell["terrain"] == "Open ocean" and cell["realm"] == "" for cell in at_sea)
    assert any(cell["coast"] for cell in cells) and any(cell["river"] for cell in on_land)
    town = [cell for cell in cells if cell["settlements"]]
    assert [cell["settlements"] for cell in town] == [["Hightown"]]
    assert abs(town[0]["latitude"] - 11.0) < 3.0 and abs(town[0]["longitude"] - 21.0) < 4.0


def test_the_archive_holds_the_table_the_map_and_how_it_was_read(world):
    data, sheet = hexcrawl.archive(str(world), 600, {"north": 40, "south": -20, "west": -20, "east": 80})
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        assert sorted(bundle.namelist()) == ["README.txt", "hexes.csv", "hexes.json", "hexmap.svg"]
        rows = list(csv.DictReader(io.StringIO(bundle.read("hexes.csv").decode())))
        svg = bundle.read("hexmap.svg").decode()
        note = bundle.read("README.txt").decode()
    assert len(rows) == len(sheet["hexes"]) and rows[0]["hex"] == sheet["hexes"][0]["hex"]
    assert svg.count("<polygon") == len(rows) and "Hightown" in svg
    assert "600 km across" in note and "10.0° latitude" in note


def test_the_route_serves_the_archive(world):
    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_exports import dispatch_world_export_route
    folder = world / "world_hex"
    folder.mkdir()
    for name in ("world_data.npz", "world_config.json", "world_summary.json"):
        (folder / name).write_bytes((world / name).read_bytes())
    response = dispatch_world_export_route(
        "/api/worlds/world_hex/export/hexcrawl",
        query={"size_km": ["500"], "north": ["40"], "south": ["-20"], "west": ["-20"], "east": ["80"]},
        worlds_root=str(world))
    assert isinstance(response, FileResponse) and response.download_name == "world_hex_hexcrawl_500km.zip"
    refused = dispatch_world_export_route("/api/worlds/world_hex/export/hexcrawl", query={"size_km": ["2"]},
                                          worlds_root=str(world))
    assert isinstance(refused, JsonResponse) and refused.status == 400


def test_the_setup_counts_hexes_as_the_server_does():
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    module = (Path(__file__).resolve().parents[1] / "web" / "map-exports.js").as_posix()
    cases = [(6371, 100, None), (6100, 250, {"north": 40, "south": -10, "west": 40, "east": 120}),
             (3000, 30, {"north": 70, "south": 60, "west": -10, "east": 30})]
    for radius, size, bounds in cases:
        script = (f"const m=require({json.dumps(module)});"
                  f"process.stdout.write(JSON.stringify(m.hexPlan({radius},{size},{json.dumps(bounds)})))")
        browser = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        server = hexcrawl.plan(radius, size, bounds)
        assert (browser["columns"], browser["rows"], browser["within_limit"]) == \
            (server["columns"], server["rows"], server["within_limit"])

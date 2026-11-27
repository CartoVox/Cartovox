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
        assert sorted(bundle.namelist()) == ["README.txt", "hexes.csv", "hexes.json", "hexmap.svg", "key-players.md", "key-players.pdf",
                                             "key.md", "key.pdf"]
        rows = list(csv.DictReader(io.StringIO(bundle.read("hexes.csv").decode())))
        svg = bundle.read("hexmap.svg").decode()
        note = bundle.read("README.txt").decode()
    assert len(rows) == len(sheet["hexes"]) and rows[0]["hex"] == sheet["hexes"][0]["hex"]
    assert svg.count("<polygon") == len(rows) and "Hightown" in svg
    assert "600 km across" in note and "10.0° latitude" in note


def test_a_sheet_too_long_to_print_still_downloads_with_its_markdown_key(world, monkeypatch):
    """A whole world at the dialog's default 100 km keys tens of thousands of
    hexes; the printed booklet's 400-page cap refused the whole sheet, so the
    Export menu's default hexcrawl failed every time on a real world."""
    from world import hex_key

    def too_long(*_args, players=False, **_kwargs):
        if players:
            return b"%PDF-players"
        raise ValueError("That would print more than 400 pages")

    monkeypatch.setattr(hex_key, "booklet_pdf", too_long)
    data, _sheet = hexcrawl.archive(str(world), 600, {"north": 40, "south": -20, "west": -20, "east": 80})
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        names = set(bundle.namelist())
        note = bundle.read("README.txt").decode()
    assert {"hexes.csv", "hexmap.svg", "key.md", "key-players.md"} <= names
    # The players' booklet, shorter, still prints.
    assert "key.pdf" not in names and "key-players.pdf" in names
    assert "key.pdf is left out" in note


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
    # The keyed booklet alone, printed, for the GM or the players.
    booklet = dispatch_world_export_route(
        "/api/worlds/world_hex/export/hexcrawl",
        query={"size_km": ["500"], "north": ["40"], "south": ["-20"], "west": ["-20"], "east": ["80"],
               "format": ["key"], "players": ["1"], "grid": ["flat"]},
        worlds_root=str(world))
    assert isinstance(booklet, FileResponse) and booklet.download_name == "world_hex_hex_key_players_500km.pdf"
    with open(booklet.path, "rb") as stream:
        assert stream.read(5) == b"%PDF-"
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
    cases = [(6371, 100, None, None), (6100, 250, {"north": 40, "south": -10, "west": 40, "east": 120}, None),
             (3000, 30, {"north": 70, "south": 60, "west": -10, "east": 30}, None),
             (6371, 100, {"north": 84, "south": 60, "west": 0, "east": 36}, [6000, 3000])]
    for (radius, size, bounds, sheet_km), grid in [(case, grid) for case in cases for grid in hexcrawl.GRIDS]:
        script = (f"const m=require({json.dumps(module)});"
                  f"process.stdout.write(JSON.stringify(m.hexPlan({radius},{size},{json.dumps(bounds)},{json.dumps(grid)},{json.dumps(sheet_km)})))")
        browser = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)
        server = hexcrawl.plan(radius, size, bounds, grid, sheet_km=sheet_km)
        assert (browser["columns"], browser["rows"], browser["hexes"], browser["within_limit"]) == \
            (server["columns"], server["rows"], server["hexes"], server["within_limit"])


@pytest.mark.parametrize("grid", ["pointy", "flat", "square"])
def test_every_grid_lays_the_hexes_its_plan_counts_and_finds_them_again(world, grid):
    bounds = {"north": 40, "south": -20, "west": -20, "east": 80}
    plan = hexcrawl.plan(6371.0, 600, bounds, grid)
    sheet = hexcrawl.build(str(world), 600, bounds, grid=grid)
    assert len(sheet["hexes"]) == plan["hexes"] and sheet["grid"] == grid
    assert len({cell["hex"] for cell in sheet["hexes"]}) == plan["hexes"]
    # Each hex's middle falls back in the hex it was laid as.
    for column, row in [(0, 0), (1, 1), (2, 3), (3, 2)]:
        x, y = hexcrawl._middle(column, row, 600, grid)
        assert tuple(int(n) for n in hexcrawl._cell_of(np.array(x), np.array(y), 600, grid)) == (column, row)
    assert any(cell["settlements"] == ["Hightown"] for cell in sheet["hexes"])
    assert hexcrawl.svg(sheet).count("<polygon") == plan["hexes"]


def test_letters_number_columns_and_a_nested_sheet_keys_fine_hexes_to_their_hex(world):
    bounds = {"north": 30, "south": 0, "west": 10, "east": 50}
    assert hexcrawl.label(0, 6, 2, "letters") == "A07" and hexcrawl.label(27, 0, 2, "letters") == "AB01"
    data, sheet = hexcrawl.archive(str(world), 900, bounds, grid="flat", numbering="letters", nest=3)
    assert sheet["hexes"][0]["hex"] == "A01" and sheet["nested"] > len(sheet["hexes"])
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        names = bundle.namelist()
        rows = list(csv.DictReader(io.StringIO(bundle.read("nested.csv").decode())))
        note = bundle.read("README.txt").decode()
    parents = {cell["hex"] for cell in sheet["hexes"]}
    assert rows and {row["parent"] for row in rows} <= parents | {""}
    assert sum(row["parent"] != "" for row in rows) > 0.9 * len(rows)
    assert any(name.startswith("nested/") and name.endswith(".svg") for name in names)
    assert "flat-top hexes" in note and "by column letter" in note and "Nested:" in note
    with pytest.raises(ValueError):
        hexcrawl.archive(str(world), 900, bounds, grid="triangle")


def test_the_hex_key_booklet_keeps_the_authors_notes_and_a_players_copy(world):
    from world import hex_key
    bounds = {"north": 40, "south": -20, "west": -20, "east": 80}
    sheet = hexcrawl.build(str(world), 600, bounds)
    town = next(cell for cell in sheet["hexes"] if cell["settlements"])
    sea = next(cell for cell in sheet["hexes"] if cell["land_share"] < .5)
    saved = hex_key.update(str(world), {"revision": 0, "key": hex_key.key_of("pointy", 600, town["column"], town["row"]),
                                        "title": "The Old Mill", "notes": "The miller hides the ledger.", "gm_only": False})
    hex_key.update(str(world), {"revision": saved["revision"], "key": hex_key.key_of("pointy", 600, sea["column"], sea["row"]),
                                "title": "Wreck", "notes": "A drowned bell.", "gm_only": True})
    with pytest.raises(hex_key.Conflict):
        hex_key.update(str(world), {"revision": 0, "key": "pointy:600:1:1", "title": "Late"})
    here = hex_key.whats_here(str(world), sheet)
    assert "Towns: Hightown" in here[town["hex"]]
    assert any(line.startswith("Crossing: about") for line in here[town["hex"]])
    gm = hex_key.booklet(str(world), sheet, here=here)
    players = hex_key.booklet(str(world), sheet, players=True, here=here)
    assert f"## {town['hex']}" in gm and "The Old Mill" in gm and "A drowned bell. *(GM only)*" in gm
    assert "The Old Mill" in players and "Wreck" not in players and "drowned bell" not in players
    data, _sheet = hexcrawl.archive(str(world), 600, bounds)
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        assert "The Old Mill" in bundle.read("key.md").decode()
        assert "Wreck" not in bundle.read("key-players.md").decode()
        # The same booklets printed: the text is the Markdown's, on pages.
        from pypdf import PdfReader
        gm_pdf = "".join(page.extract_text() for page in PdfReader(io.BytesIO(bundle.read("key.pdf"))).pages)
        players_pdf = "".join(page.extract_text() for page in PdfReader(io.BytesIO(bundle.read("key-players.pdf"))).pages)
        assert "The Old Mill" in gm_pdf and "drowned bell" in gm_pdf
        assert "The Old Mill" in players_pdf and "Wreck" not in players_pdf
    # An empty key removes it.
    current = hex_key.read(str(world))
    hex_key.update(str(world), {"revision": current["revision"], "key": hex_key.key_of("pointy", 600, sea["column"], sea["row"]),
                                "title": "", "notes": ""})
    assert len(hex_key.read(str(world))["keys"]) == 1
    assert hex_key.crossing_hours(24, "Temperate rainforest", 300)["foot"] > hex_key.crossing_hours(24, "Grassland", 300)["foot"]


def test_nested_hexes_over_a_built_region_map_read_its_finer_ground(world, monkeypatch):
    """A fine hex is far smaller than a world cell: over a region map built
    in the world it reads that map's own cells, the finest map first."""
    from world import battle_ground, region_generation, region_views

    class Frame:
        h, w, cell_km = 100, 100, 0.5

        def __init__(self, west, east):
            self.west, self.east = west, east

        def fractions(self, lat, lon):
            lon = np.asarray(lon, dtype=float)
            return (lon - self.west) / (self.east - self.west), np.full(lon.shape, .5)

    frames = {"home": Frame(-5, 5)}
    monkeypatch.setattr(battle_ground, "_built_regions", lambda _folder: [("home", "standard")])
    monkeypatch.setattr(region_views, "_plan", lambda _folder, rid, _level: (
        {"steps": [type("Step", (), {"frame": frames[rid]})()]}, {}))

    def fields(_folder, _rid, _level, names, *, window, plan):
        r0, r1, c0, c1 = window
        shape = (r1 - r0, c1 - c0)
        # Land west of the frame's middle column, sea east of it.
        columns = np.arange(c0, c1)[None, :].repeat(shape[0], axis=0)
        # One narrow river down column 30, and no lake.
        return {"land": columns < 50, "elevation": np.where(columns < 50, 812.0, -40.0),
                "biome_id": np.full(shape, 3), "is_river": columns == 30, "lake": np.zeros(shape, bool)}
    monkeypatch.setattr(region_generation, "level_fields", fields)
    bounds = {"north": 4, "south": -4, "west": -12, "east": 12}
    sheet = hexcrawl.child_sheet(str(world), 400, bounds)
    fine = hexcrawl.nested(str(world), sheet, 4, bounds)
    assert fine["finer_from"] == ["home"]
    inland = [cell for cell in fine["hexes"] if -4 < cell["longitude"] < -1]
    offshore = [cell for cell in fine["hexes"] if 1 < cell["longitude"] < 4]
    outside = [cell for cell in fine["hexes"] if cell["longitude"] < -7]
    assert inland and all(cell["elevation_m"] == 812 and cell["land_share"] == 1 for cell in inland)
    assert offshore and all(cell["land_share"] == 0 for cell in offshore)
    assert outside and not any(cell["elevation_m"] == 812 for cell in outside)
    # Its rivers and lakes are the region map's: the narrow river is found in
    # the fine hexes it crosses, and nowhere else over the map.
    crossed = [cell for cell in fine["hexes"] if abs(cell["longitude"] + 2) < 0.25]
    clear = [cell for cell in fine["hexes"] if -5 < cell["longitude"] < 5 and abs(cell["longitude"] + 2) > 0.7]
    assert crossed and all(cell["river"] for cell in crossed)
    assert clear and not any(cell["river"] or cell["lake"] for cell in clear)


def test_a_flat_crawl_keeps_the_authors_outline_and_open_eastern_edge(world):
    from world.hex_map import Reading
    config = {"world_shape": "flat", "flat_width_km": 1800, "flat_height_km": 900}
    (world / "world_config.json").write_text(json.dumps(config))
    h, w = 90, 180
    inside = np.ones((h, w), bool)
    inside[:, :30] = False
    heights = np.where(inside, 100, -5000)
    heights[:, -1] = 345
    np.savez(world / "world_data.npz", elevation=heights, land=inside, flat_inside=inside)
    read = Reading(str(world), 100, None, grid="square")
    assert len(read.sheet["hexes"]) == 16 * 10
    assert min(c["longitude"] for c in read.sheet["hexes"]) == -120
    assert max(c["longitude"] for c in read.sheet["hexes"]) == 180
    assert read.hex_of(90., 180.) == (18, 0)
    assert all(c["land_share"] == 1 and c["elevation_m"] >= 100 for c in read.sheet["hexes"])
    with pytest.raises(ValueError, match="eastern edge"):
        hexcrawl.build(str(world), 100, {"north": 50, "south": 30, "west": 120, "east": 190})

"""Sharpen as I zoom: the windows the World map asks for, where their plates
lie, and the route that draws them (web/map-sharpen.js,
world/sharpen_window.py, GET …/downscale/sharpen)."""

import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import numpy as np
import pytest

from world import downscale as ds
from world import sharpen_window as sw

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _run(source: str):
    module = (ROOT / "web" / "map-sharpen.js").as_posix()
    result = subprocess.run(
        [NODE, "-e", textwrap.dedent(f"""
            const sharpen = require({json.dumps(module)});
            {source}
        """)],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_every_view_lies_inside_its_window_and_small_pans_keep_it():
    """A window holds the view it was chosen for, is never wider than the
    server re-simulates whole, and a pan of a few percent of the view asks
    for the same window again (so the plate is found kept)."""
    result = _run("""
        const out = { outside: 0, wide: 0, kept: 0, pans: 0, none: 0 };
        let seed = 7;
        const random = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
        for (let i = 0; i < 4000; i++) {
          const width = 1 + random() * 79, height = 1 + random() * 60;
          const west = -180 + random() * (360 - width), north = 90 - random() * (180 - height);
          const seen = { north, south: north - height, west, east: west + width };
          const window = sharpen.windowFor(seen);
          if (!window) { out.none += 1; continue; }
          if (!sharpen.contains(window, seen)) out.outside += 1;
          if (window.east - window.west > 90 || window.north - window.south > 90) out.wide += 1;
          const nudge = width * 0.03;
          const panned = sharpen.windowFor({ ...seen, west: west + nudge, east: west + width + nudge });
          out.pans += 1;
          if (JSON.stringify(panned) === JSON.stringify(window)) out.kept += 1;
        }
        process.stdout.write(JSON.stringify(out));
    """)
    assert result["outside"] == 0 and result["wide"] == 0
    assert result["none"] == 0, "every view up to 80 degrees across has a window"
    assert result["kept"] / result["pans"] > 0.75, result


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_refinement_and_plate_width_follow_the_screen():
    result = _run("""
        process.stdout.write(JSON.stringify({
          scales: [4, 5, 9.9, 10, 19, 20, 40].map(sharpen.wantedScale),
          // A window 30 degrees across a plate 21,000 px wide is 1,750 px:
          // drawn at 2,048, not rounded up to 4,096.
          pixels: [sharpen.platePixels({ west: 0, east: 30 }, 21000, 1),
                   sharpen.platePixels({ west: 0, east: 30 }, 21000, 2),
                   sharpen.platePixels({ west: 0, east: 80 }, 40000, 2)],
        }));
    """)
    assert result["scales"] == [2, 2, 2, 4, 4, 8, 8]
    assert result["pixels"] == [2048, 4096, 4096]


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_the_browser_places_a_plate_where_the_server_drew_it():
    """A plate shown before its lines arrive is placed from the window's
    whole cells, which must be the raster the server re-simulated."""
    elevation = np.full((90, 180), -1500.0)
    elevation[30:60, 40:140] = 400.0
    fields = {"elevation": elevation}
    cases = [(40.0, 10.0, -30.0, 30.0), (37.3, 21.9, 12.4, 33.1), (90.0, 70.0, 100.0, 140.0)]
    served = []
    for bounds in cases:
        result = ds.downscale_window(fields, bounds=bounds, scale=2, seed=3)
        rows, columns = result["elevation"].shape
        north, south, west, east = result["extent"]
        # The raster is exactly the extent's cells, refined.
        assert round((north - south) / 2.0 * 2) == rows
        assert round((east - west) / 2.0 * 2) == columns
        served.append(result["extent"])
    shown = _run(f"""
        const cases = {json.dumps(cases)};
        process.stdout.write(JSON.stringify(cases.map(([north, south, west, east]) => {{
          const e = sharpen.cellExtent({{ north, south, west, east }}, {{ width: 180, height: 90 }});
          return [e.north, e.south, e.west, e.east];
        }})));
    """)
    assert np.allclose(shown, served)


class _Frame:
    """A frame holding a latitude and longitude box."""

    def __init__(self, north, south, west, east):
        self.box = (north, south, west, east)

    def fractions(self, lat, lon):
        north, south, west, east = self.box
        return (np.asarray(lon) - west) / (east - west), (north - np.asarray(lat)) / (north - south)


def test_a_built_map_draws_a_window_it_holds_nearly_all_of():
    lat, lon = sw._probe((50.0, 40.0, 0.0, 20.0))
    assert sw.held_share(_Frame(55, 35, -5, 25), lat, lon) == 1.0
    # Its sea margin a little short of the window's edge: still the map's.
    assert sw.held_share(_Frame(55, 35, 0.5, 25), lat, lon) >= sw.HOLD_SHARE
    assert sw.held_share(_Frame(55, 35, 10, 25), lat, lon) < sw.HOLD_SHARE
    assert sw.plate_size((50.0, 40.0, 0.0, 20.0), 1024) == (1024, 512)
    assert sw.plate_size((50.0, 40.0, 0.0, 20.0), 1 << 20)[0] == sw.MAX_PX


def test_a_world_without_built_maps_opens_none(tmp_path):
    assert sw.generated_maps(str(tmp_path)) == []
    assert sw.built_cover(str(tmp_path), (50.0, 40.0, 0.0, 20.0)) is None


def test_the_sharpen_route_draws_the_window_and_leaves_the_world_as_saved(tmp_path):
    """Without a built continent or region the window is the HD region's
    relief: a plate, and its lines with the rectangle the plate covers.
    Nothing is written beside the world's saved files."""
    from PIL import Image
    import io

    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_map_reads import get_downscale_sharpen
    from tests.professionalization_world import build_professionalization_world

    world = build_professionalization_world(tmp_path)
    before = {path.name for path in world.iterdir()}
    ds._RECENT.clear()
    query = {"north": ["24"], "south": ["0"], "west": ["-36"], "east": ["0"],
             "scale": ["2"], "px": ["600"]}
    picture = get_downscale_sharpen("w", str(world), query, {})
    assert isinstance(picture, FileResponse) and picture.content_type == "image/png"
    assert Path(picture.path).parent.name == ".map-tiles"
    lines = get_downscale_sharpen("w", str(world), {**query, "kind": ["geography"]}, {})
    assert isinstance(lines, JsonResponse) and lines.status == 200
    body = lines.body
    assert body["source"] == "downscale" and len(body["extent"]) == 4
    with Image.open(io.BytesIO(Path(picture.path).read_bytes())) as image:
        assert image.size == (body["width"], body["height"])
    north, south, west, east = body["extent"]
    assert north >= 24 and south <= 0 and west <= -36 and east >= 0
    assert {path.name for path in world.iterdir()} - before <= {".map-tiles"}
    bad = get_downscale_sharpen("w", str(world), {**query, "scale": ["3"]}, {})
    assert isinstance(bad, JsonResponse) and bad.status == 400

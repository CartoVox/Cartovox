"""The continent map's locator card (web/continent-maps.js locatorGeometry)."""
import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is required for the viewer's geometry")


def _run(source: str):
    module = (ROOT / "web" / "continent-maps.js").as_posix()
    laea = (ROOT / "web" / "map-projection-laea.js").as_posix()
    result = subprocess.run(
        [NODE, "-e", textwrap.dedent(f"""
            const viewer = require({json.dumps(module)});
            const laea = require({json.dumps(laea)});
            const outlineOf = frame => {{
              const out = [];
              for (const [ax, ay, bx, by] of [[0, 0, 1, 0], [1, 0, 1, 1], [1, 1, 0, 1], [0, 1, 0, 0]]) {{
                for (let k = 0; k < 16; k += 1) {{
                  const at = laea.fromFraction(frame, ax + (bx - ax) * k / 16, ay + (by - ay) * k / 16);
                  if (at && Number.isFinite(at.lat)) out.push([at.lat, at.lon]);
                }}
              }}
              return out;
            }};
            const sheetFrame = (sheet, lat0, lon0, w, h) => ({{ lat0, lon0, radius_km: 6371, cell_km: 10,
              width: w / 10, height: h / 10, x_min_km: -w / 2, y_max_km: h / 2, sheet }});
            const report = (frame) => {{
              const outline = outlineOf(frame);
              const g = viewer.locatorGeometry(frame, outline);
              const xs = outline.map(([lat, lon]) => g.x(lon)), ys = outline.map(([lat]) => g.y(lat));
              const mid = g.place(g.x(frame.lon0) / g.width, g.y(frame.lat0) / g.height);
              return {{ width: g.width, height: g.height, sheet: g.sheet, pictures: g.pictures,
                box: [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)],
                mid, corner: g.place(0, 0), far: g.place(1, 1) }};
            }};
            {source}
        """)],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_ring_belt_keeps_its_length_to_width_and_its_continent_framed_inside():
    """The tester's ring: a 12,000 x 2,000 km belt drew as a 2:1 globe,
    squashed into the card's bottom (bug 2026-12-12)."""
    out = _run("""
        const sheet = { width_km: 12000, height_km: 2000, wraps: true, edge: 'ring' };
        console.log(JSON.stringify(report(sheetFrame(sheet, 30, 120, 1800, 900))));
    """)
    assert out["sheet"] and out["width"] == 200 and 48 <= out["height"] <= 150
    middle = [p for p in out["pictures"] if p["x"] <= 100 <= p["x"] + p["width"]][0]
    assert middle["width"] / middle["height"] == pytest.approx(6.0, rel=0.02)
    # Three copies along the ring's length, none across its width.
    assert len(out["pictures"]) == 3 and len({round(p["y"], 6) for p in out["pictures"]}) == 1
    left, top, right, bottom = out["box"]
    assert 0 <= left < right <= 200 and 0 <= top < bottom <= out["height"]
    # No sea past the belt's long edges: the belt fills the card's height.
    assert middle["y"] <= 0.5 and middle["y"] + middle["height"] >= out["height"] - 0.5
    # The card's middle is the continent's middle, and its points go back to places.
    assert out["mid"]["lat"] == pytest.approx(30, abs=1e-6)
    assert out["mid"]["lon"] == pytest.approx(120, abs=1e-6)


def test_a_thin_ring_is_letterboxed_and_a_bounded_sheet_stops_at_its_ends():
    out = _run("""
        const thin = { width_km: 40000, height_km: 1000, wraps: true, edge: 'ring' };
        const flat = { width_km: 8000, height_km: 6000, wraps: false };
        console.log(JSON.stringify({
          thin: report(sheetFrame(thin, 0, -170, 3000, 800)),
          flat: report(sheetFrame(flat, 70, 160, 1600, 1600)),
        }));
    """)
    thin = out["thin"]
    assert thin["height"] == 48
    belt = thin["pictures"][1]
    assert belt["width"] / belt["height"] == pytest.approx(40.0, rel=0.02)
    # Centred across the card, with nothing past its edges above and below.
    assert belt["y"] > 0 and belt["y"] + belt["height"] < 48
    assert belt["y"] == pytest.approx(48 - belt["y"] - belt["height"], abs=0.01)
    flat = out["flat"]
    assert len(flat["pictures"]) == 1
    sheet = flat["pictures"][0]
    # A corner frame keeps the sheet's corner on the card's edge, not past it.
    assert sheet["x"] + sheet["width"] == pytest.approx(200, abs=0.01)
    assert sheet["y"] == pytest.approx(0, abs=0.01)
    assert sheet["width"] / sheet["height"] == pytest.approx(8000 / 6000, rel=0.02)
    assert flat["corner"]["lat"] <= 90 and flat["far"]["lon"] <= 180


def test_a_globe_card_is_the_two_to_one_window_it_always_was():
    out = _run("""
        const frame = { lat0: 48, lon0: 10, radius_km: 6371, cell_km: 10, width: 300, height: 200,
          x_min_km: -1500, y_max_km: 1000 };
        console.log(JSON.stringify(report(frame)));
    """)
    assert (out["width"], out["height"], out["sheet"]) == (200, 100, False)
    assert [p["width"] / p["height"] for p in out["pictures"]] == pytest.approx([2.0] * 3)

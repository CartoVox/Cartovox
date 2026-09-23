"""Behavior-preserving frontend Travel domain extraction."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run_travel(script):
    module = (WEB / "travel.js").as_posix()
    source = textwrap.dedent(f"""
        const travel = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_travel_geometry_splits_at_the_dateline_without_losing_segments():
    result = _run_travel("""
        const controller = travel.create({document: {}, state: {}});
        return controller.svgGeometry([
          [170, 10], [179, 11], [-179, 12], [-170, 13], [-160, 14],
        ]);
    """)
    assert len(result) == 2
    assert [[row["lon"] for row in segment] for segment in result] == [
        [170, 179], [-179, -170, -160],
    ]
    assert result[0][0]["x"] == pytest.approx(972.2222222222)
    assert result[1][0]["x"] == pytest.approx(2.7777777778)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_travel_lifecycle_registers_once_and_disposes_owned_listeners():
    result = _run_travel("""
        const changes = [];
        const ids = ['travel-start', 'travel-end', 'travel-solve',
                     'travel-save-campaign', 'travel-results', 'travel-swap'];
        const controls = Object.fromEntries(ids.map(id => [id, {
          addEventListener(type) { changes.push(['add', id, type]); },
          removeEventListener(type) { changes.push(['remove', id, type]); },
        }]));
        const controller = travel.create({
          document: {getElementById: id => controls[id] || null}, state: {},
        });
        const first = controller.init();
        const second = controller.init();
        controller.dispose();
        controller.dispose();
        return {
          same: first === controller && second === controller,
          lifecycle: ['init', 'render', 'dispose'].every(
            name => typeof controller[name] === 'function'),
          changes,
        };
    """)
    assert result["same"] is True
    assert result["lifecycle"] is True
    assert result["changes"] == [
        *[["add", id_, event] for id_, event in (
            ("travel-start", "change"),
            ("travel-end", "change"),
            ("travel-solve", "click"),
            ("travel-save-campaign", "click"),
            ("travel-results", "click"),
            ("travel-swap", "click"),
        )],
        *[["remove", id_, event] for id_, event in (
            ("travel-start", "change"),
            ("travel-end", "change"),
            ("travel-solve", "click"),
            ("travel-save-campaign", "click"),
            ("travel-results", "click"),
            ("travel-swap", "click"),
        )],
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_named_place_options_escape_identity_name_and_classification():
    result = _run_travel("""
        const controller = travel.create({document: {}, state: {}});
        return controller.placeOption({
          id: `city\"<&`, name: `Harbor <Nine>`, tier: 'city',
          kind: `realm's seat`, port: true,
        });
    """)
    assert result == (
        '<option value="city&quot;&lt;&amp;">Harbor &lt;Nine&gt; — '
        'city · realm&#039;s seat · port</option>'
    )


def test_travel_loads_before_app_and_keeps_private_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert index.index('src="travel.js"') < index.index('src="app.js"')
    assert "const travelDomain = window.AtlasTravel.create({" in app
    for name, owner in (
        ("travelElements", "elements"),
        ("resetTravelLab", "reset"),
        ("refreshTravelModes", "refreshModes"),
        ("loadTravelLab", "load"),
        ("travelSvgGeometry", "svgGeometry"),
        ("renderTravelRoute", "render"),
        ("solveTravelRoute", "solve"),
        ("setupTravelLab", "init"),
    ):
        assert f"function {name}" in app
        assert f"travelDomain.{owner}" in app


def test_travel_module_owns_routes_payload_and_recalculation_contract():
    source = (WEB / "travel.js").read_text(encoding="utf-8")
    assert "/travel/places" in source
    assert "/travel/route" in source
    for field in (
        "start_id", "end_id", "mode", "season", "profile", "party_size",
    ):
        assert f"{field}:" in source
    assert "el.profile.value = choice.profile" in source
    assert "await solveTravelRoute()" in source


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_journey_downloads_as_csv_with_its_header_and_one_row_per_entry():
    source = textwrap.dedent(f"""
        const travel = require({json.dumps((WEB / "travel.js").as_posix())});
        process.stdout.write(travel.journeyCsv({{
          start: {{ name: 'Highport' }}, end: {{ name: 'Vale, End' }}, mode_label: 'On foot',
          season_label: 'Typical year', profile_label: 'Balanced', distance_km: 120, travel_days: 5,
          journal: [
            {{ day: 1, until: 2, title: 'Days 1–2', ground: 'Temperate forest', lat: 37.5, lon: -77.5,
               distance_km: 54.2, text: 'Through "old" woods; a river to ford.' }},
            {{ day: 3, until: 5, title: 'Days 3–5', ground: 'Grassland', lat: 37.4, lon: -76.1,
               distance_km: 65.8, text: "Journey's end." }},
          ],
        }}));
    """)
    output = subprocess.run([NODE, "-e", source], capture_output=True, check=True).stdout.decode("utf-8")
    lines = output.split("\r\n")  # RFC 4180 line endings
    assert lines[0] == "From,To,Mode,Season,Route,Distance (km),Days"
    assert lines[1] == 'Highport,"Vale, End",On foot,Typical year,Balanced,120,5'
    assert lines[3].startswith("First day,Last day,Entry,Ground,Latitude,Longitude")
    assert lines[4] == '1,2,Days 1–2,Temperate forest,37.5,-77.5,54.2,"Through ""old"" woods; a river to ford."'
    assert len([line for line in lines[4:] if line]) == 2


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_route_downloads_as_gpx_with_its_track_heights_and_journal():
    import xml.etree.ElementTree as ET
    result = {
        "start": {"name": "Highport"}, "end": {"name": "Vale & End"}, "mode": "foot",
        "mode_label": "On foot", "season_label": "Typical year", "profile_label": "Balanced",
        "distance_km": 120, "travel_days": 5,
        "route": {"coordinates": [[-77.5, 37.5], [-77.0, 37.5], [-76.5, 37.4], [-76.1, 37.4]]},
        "elevation_profile": {"samples": [{"distance_km": 0, "elevation_m": 100},
                                          {"distance_km": 60, "elevation_m": 700},
                                          {"distance_km": 120, "elevation_m": 300}]},
        "journal": [{"title": "Days 1–2", "ground": "Temperate forest", "lat": 37.5, "lon": -77.2,
                     "text": "Through <old> woods."},
                    {"title": "Days 3–5", "ground": "Grassland", "lat": None, "lon": None, "text": "Unplaced."}],
    }
    script = (f"const travel=require({json.dumps((WEB / 'travel.js').as_posix())});"
              f"const r={json.dumps(result)};"
              "process.stdout.write(JSON.stringify({land: travel.journeyGpx(r, 6100),"
              " ship: travel.journeyGpx({...r, mode: 'ship'}, 6100),"
              " none: travel.journeyGpx({...r, route: {coordinates: [[0, 0]]}})}));")
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, check=True).stdout)
    ns = {"g": "http://www.topografix.com/GPX/1/1"}
    root = ET.fromstring(out["land"])
    assert root.tag == "{http://www.topografix.com/GPX/1/1}gpx" and root.get("version") == "1.1"
    assert root.find("g:metadata/g:name", ns).text == "Highport → Vale & End"
    assert "radius is 6,100 km" in root.find("g:metadata/g:desc", ns).text
    points = root.findall("g:trk/g:trkseg/g:trkpt", ns)
    assert [(float(p.get("lat")), float(p.get("lon"))) for p in points] == [
        (37.5, -77.5), (37.5, -77.0), (37.4, -76.5), (37.4, -76.1)]
    heights = [int(p.find("g:ele", ns).text) for p in points]
    assert heights[0] == 100 and heights[-1] == 300 and max(heights) <= 700
    waypoints = [w.find("g:name", ns).text for w in root.findall("g:wpt", ns)]
    # The unplaced journal entry is left out rather than put at 0°, 0°.
    assert waypoints == ["Highport", "Days 1–2", "Vale & End"]
    assert root.findall("g:wpt", ns)[1].find("g:desc", ns).text == "Through <old> woods."
    ship = ET.fromstring(out["ship"])
    assert all(p.find("g:ele", ns) is None for p in ship.findall("g:trk/g:trkseg/g:trkpt", ns))
    assert out["none"] is None

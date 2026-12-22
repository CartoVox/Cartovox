"""Behavior-preserving frontend Travel domain extraction."""

from functools import partial
from node_helpers import run_commonjs
import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


_run_travel = partial(run_commonjs, WEB / "travel.js", binding='travel')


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
def test_fit_reframes_the_short_journey_after_panning_or_zooming():
    result = _run_travel("""
        const handlers = {};
        const urls = [];
        const style = {setProperty() {}};
        const button = id => ({addEventListener: (_, fn) => { handlers[id] = fn; }});
        const nodes = {
          'tab-travel': {classList: {contains: () => true}},
          'travel-map-image': {},
          'travel-map-canvas': {addEventListener() {}, getBoundingClientRect: () => ({width: 800, height: 400})},
          'travel-map-stage': {addEventListener() {}, classList: {toggle() {}}, style},
          'travel-route-overlay': {innerHTML: ''},
          'travel-zoom-fit': button('fit'), 'travel-zoom-out': button('out'),
        };
        const route = {coordinates: [[30, 12], [32, 13]]};
        const state = {activeWorldId: 'w', mapPresentation: {projection: 'equal-earth'}};
        const lens = {toFraction(id, lon, lat) {
          return {x: (lon + 180) / 360, y: (90 - lat) / 180 + (id === 'gott' ? 0.1 : 0)};
        }};
        const controller = travel.create({
          document: {getElementById: id => nodes[id]}, window: {AtlasMapProjection: lens}, state,
          fetch(url) { urls.push(url); return new Promise(() => {}); },
        });
        controller.init();
        controller.setMapView("01_relief");
        state.travelResult = {route};
        controller.renderGeometry(route);
        const original = style.transform;
        // The World projection becomes available while its background panels finish.
        state.mapPresentation.projection = 'gott';
        for (let i = 0; i < 5; i += 1) handlers.out();
        const zoomedOut = style.transform;
        handlers.fit();
        const refit = style.transform;
        handlers.fit();
        const refitAgain = style.transform;
        state.travelResult = null;
        handlers.fit();
        return {original, zoomedOut, refit, refitAgain, noRoute: style.transform,
                urls, svg: nodes['travel-route-overlay'].innerHTML};
    """)
    assert result["original"].endswith("scale(24)")
    assert result["zoomedOut"] != result["original"]
    assert result["refit"] == result["refitAgain"] == result["original"]
    assert result["noRoute"] == "translate(0px, 0px) scale(1)"
    assert 'class="travel-route-line"' in result["svg"]
    assert len(result["urls"]) >= 3
    assert all("projection=equal-earth" in url for url in result["urls"])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_route_is_drawn_in_the_projection_the_journey_sheet_was_asked_for():
    """The sheet beneath the route is warped into the world's projection, so
    every overlay point goes through the same lens -- not the stretched
    grid -- and the polyline breaks where that projection tears."""
    projection = (WEB / "map-projection.js").as_posix()
    result = _run_travel(f"""
        const lens = require({json.dumps(projection)});
        const asked = [];
        const nodes = {{
          'tab-travel': {{classList: {{contains: name => name === 'active'}}}},
          'travel-map-image': {{}},
          'travel-route-overlay': {{innerHTML: ''}},
          'travel-map': {{getBoundingClientRect: () => ({{width: 1000, height: 500}})}},
          'travel-map-stage': {{classList: {{toggle() {{}}}}, style: {{setProperty() {{}}}}}},
        }};
        const state = {{activeWorldId: 'w', mapPresentation: {{projection: 'equal-earth'}}}};
        const controller = travel.create({{
          document: {{getElementById: id => nodes[id] || null}},
          window: {{AtlasMapProjection: lens}}, state, storage: null,
          fetch: url => {{ asked.push(url); return new Promise(() => {{}}); }},
        }});
        controller.setMapView('01_relief');
        const route = [[150, 55], [170, 58], [179, 60], [-179, 60], [-160, 62]];
        const oval = controller.svgGeometry(route);
        const want = route.map(([lon, lat]) => lens.toFraction('equal-earth', lon, lat));
        controller.renderGeometry({{coordinates: route}});
        const svg = nodes['travel-route-overlay'].innerHTML;
        const inland = [[99.4, 49.4], [120, 52], [141.6, 47.4]];
        controller.fitRoute(inland, false);
        const fit = nodes['travel-map-stage'].style.transform.match(/-?[0-9.]+/g).map(Number);
        const ground = inland.map(([lon, lat]) => lens.toFraction('equal-earth', lon, lat));
        state.mapPresentation = {{projection: 'gott'}};
        controller.setMapView('01_relief');
        const disks = controller.svgGeometry([[90, 3], [90, 1], [90, -1], [90, -3]]);
        const dateline = controller.svgGeometry([[178, 40], [-178, 40], [-174, 40]]);
        return {{oval, want, svg, fit, ground, src: asked[asked.length - 1],
                disks: disks.map(s => s.map(p => p.lat)),
                dateline: dateline.map(s => s.map(p => p.lon))}};
    """)
    assert "projection=gott" in result["src"]
    # The dateline still splits the oval sheet, now where Equal Earth puts it.
    assert [[row["lon"] for row in segment] for segment in result["oval"]] == [
        [150, 170, 179], [-179, -160],
    ]
    drawn = [row for segment in result["oval"] for row in segment]
    for row, want in zip(drawn, result["want"]):
        assert row["x"] == pytest.approx(want["x"] * 1000)
        assert row["y"] == pytest.approx(want["y"] * 500)
    # 150°E at 55°N is well inside the oval's edge, not at the stretched 916.7.
    assert drawn[0]["x"] == pytest.approx(result["want"][0]["x"] * 1000)
    assert drawn[0]["x"] < 900
    start, end = result["want"][0], result["want"][-1]
    assert f'class="travel-route-start" cx="{start["x"] * 1000:.2f}" cy="{start["y"] * 500:.2f}"' in result["svg"]
    assert f'class="travel-route-end" cx="{end["x"] * 1000:.2f}" cy="{end["y"] * 500:.2f}"' in result["svg"]
    # Fit centres the frame on the route where the sheet draws it, not on
    # where the stretched grid would have put it (x 0.83, y 0.22).
    tx, ty, scale = result["fit"]
    xs = [row["x"] for row in result["ground"]]
    ys = [row["y"] for row in result["ground"]]
    assert (500 - tx) / scale == pytest.approx((min(xs) + max(xs)) / 2 * 1000, abs=0.5)
    assert (250 - ty) / scale == pytest.approx((min(ys) + max(ys)) / 2 * 500, abs=0.5)
    # On the Gott disks the equator is the tear and the dateline is not.
    assert result["disks"] == [[3, 1], [-1, -3]]
    assert result["dateline"] == [[178, -178, -174]]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_sheet_is_read_only_while_travel_is_shown_and_a_closed_world_cancels_it():
    """A world opening with Travel hidden asks for no projected sheet; Travel
    shown asks for it once; a world closing mid-read aborts it quietly."""
    result = _run_travel("""
        const reads = [];
        let shown = false;
        const image = {dataset: {}, removeAttribute(name) { delete this[name]; }};
        const nodes = {
          'tab-travel': {classList: {contains: name => name === 'active' && shown}},
          'travel-map-image': image,
        };
        const state = {activeWorldId: 'w', mapPresentation: {projection: 'equal-earth'}};
        const fetch = (url, options) => new Promise((resolve, reject) => {
          const read = {url, signal: options.signal, resolve};
          reads.push(read);
          options.signal.addEventListener('abort', () => {
            const error = new Error('aborted');
            error.name = 'AbortError';
            reject(error);
          });
        });
        let made = 0;
        const URL = {createObjectURL: () => `blob:sheet-${++made}`, revokeObjectURL() {}};
        const controller = travel.create({
          document: {getElementById: id => nodes[id] || null},
          window: {URL}, state, storage: null, fetch,
        });
        const unhandled = [];
        process.on('unhandledRejection', error => unhandled.push(String(error)));
        const settle = () => new Promise(done => setTimeout(done, 0));

        controller.setMapView('01_relief');
        const hiddenReads = reads.length;
        // Travel shown, its catalogue already read: the sheet is asked for once.
        state.travelCatalog = {worldId: 'w', includeKey: 'w|planet|||canon'};
        shown = true;
        await controller.load();
        await controller.load();
        const shownReads = reads.length;
        const asked = reads[0]?.url || '';
        // The world closes mid-read: cancelled, nothing drawn, nothing thrown.
        controller.reset();
        await settle();
        const aborted = reads[0].signal.aborted;
        const afterClose = {src: image.src || '', sheet: image.dataset.sheet || ''};
        // Another world, read to the end: its picture and its address.
        state.activeWorldId = 'v';
        controller.setMapView('02_biomes');
        reads[1].resolve({ok: true, blob: async () => ({})});
        await settle();
        await settle();
        return {hiddenReads, shownReads, asked, aborted, afterClose, unhandled,
                src: image.src, sheet: image.dataset.sheet};
    """)
    assert result["hiddenReads"] == 0
    assert result["shownReads"] == 1
    assert "/api/worlds/w/file/01_relief.png?projection=equal-earth" in result["asked"]
    assert result["aborted"] is True
    assert result["afterClose"] == {"src": "", "sheet": ""}
    assert result["unhandled"] == []
    assert result["src"].startswith("blob:sheet-")
    assert "/api/worlds/v/file/02_biomes.png" in result["sheet"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_late_world_open_catalogue_leaves_the_authors_journey_intact():
    result = _run_travel("""
        const requests = [];
        const state = {activeWorldId: 'w', activeWorldData: {active_revision: 'r1'}, travelInclude: ['a', 'b']};
        const controller = travel.create({
          document: {getElementById: id => id === 'tab-travel' ? {} : null},
          state,
          fetch(url) {
            return new Promise(resolve => requests.push({url, resolve}));
          },
        });
        const prime = {force: true, signal: new AbortController().signal};
        const late = controller.load(prime);
        const route = {route: {coordinates: [[30, 12], [32, 13]]}};
        state.travelCatalog = {worldId: 'w', includeKey: 'w|planet|a,b||canon|r1'};
        state.travelResult = route;
        requests[0].resolve({ok: true, json: async () => ({})});
        await late;
        const preserved = state.travelResult === route;
        await controller.load(prime);
        const duplicate = requests.length;
        state.travelInclude = ['a', 'c'];
        const changedEndpoints = controller.load(prime);
        requests[1].resolve({ok: false, json: async () => ({error: 'Unlisted endpoint'})});
        await changedEndpoints;
        const clearedEndpoints = state.travelResult === null;
        state.travelCatalog = {worldId: 'w', includeKey: 'w|planet|a,c||canon|r1'};
        state.travelResult = route;
        state.activeWorldData.active_revision = 'r2';
        const rebuilt = controller.load(prime);
        requests[2].resolve({ok: false, json: async () => ({error: 'Changed world'})});
        await rebuilt;
        return {preserved, duplicate, clearedEndpoints, clearedRevision: state.travelResult === null,
                changed: requests[1].url};
    """)
    assert result == {"preserved": True, "duplicate": 1, "clearedEndpoints": True,
                      "clearedRevision": True, "changed": "/api/worlds/w/travel/places?include=a%2Cc"}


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
            ("travel-results", "keydown"),
            ("travel-swap", "click"),
        )],
        *[["remove", id_, event] for id_, event in (
            ("travel-start", "change"),
            ("travel-end", "change"),
            ("travel-solve", "click"),
            ("travel-save-campaign", "click"),
            ("travel-results", "click"),
            ("travel-results", "keydown"),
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
    # The kind is written under the list, not in it: in the list it made
    # the chosen entry too long to show whole (no text cut off, 2026-10-02).
    assert result == (
        '<option value="city&quot;&lt;&amp;">Harbor &lt;Nine&gt; — '
        'city · port</option>'
    )


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('campaign', 'travelDomain', [
        ('travelElements', 'elements', []),
        ('resetTravelLab', 'reset', []),
        ('refreshTravelModes', 'refreshModes', []),
        ('loadTravelLab', 'load', [{'force': True, 'persist': False}]),
        ('travelSvgGeometry', 'svgGeometry', [[[179, 12], [-179, 14]]]),
        ('renderTravelRoute', 'render', [{'id': 'world-a', 'name': 'World A', 'seed': 17}]),
        ('solveTravelRoute', 'solve', []),
        ('setupTravelLab', 'init', []),
    ])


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
          party_size: 13, year: 50, history_branch: 'other-line', history: {{basis: 'alternate'}},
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
    assert lines[0] == "From,To,Mode,Season,Route,Party size,Year,Calendar year,History branch,History basis,Distance (km),Days"
    assert lines[1] == 'Highport,"Vale, End",On foot,Typical year,Balanced,13,50,50,other-line,alternate,120,5'
    assert lines[3].startswith("First day,Last day,Entry,Ground,Latitude,Longitude")
    assert lines[4] == '1,2,Days 1–2,Temperate forest,37.5,-77.5,54.2,"Through ""old"" woods; a river to ford."'
    assert len([line for line in lines[4:] if line]) == 2


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_journeys_csv_and_gpx_write_its_year_in_the_world_calendar():
    """FK-12: with eras set the CSV keeps the history year for tools and adds
    the calendar's ("1254 TA"); the GPX description reads the calendar's."""
    source = textwrap.dedent(f"""
        globalThis.AtlasWorldCalendar = {{ year: y => `${{Number(y) + 1204}} TA` }};
        const travel = require({json.dumps((WEB / "travel.js").as_posix())});
        const r = {{ start: {{ name: 'Highport' }}, end: {{ name: 'Vale' }}, mode: 'foot', mode_label: 'On foot',
          season_label: 'Typical year', distance_km: 120, travel_days: 5, year: 50,
          route: {{ coordinates: [[0, 0], [1, 1]] }}, journal: [] }};
        process.stdout.write(JSON.stringify({{ csv: travel.journeyCsv(r), gpx: travel.journeyGpx(r) }}));
    """)
    out = json.loads(subprocess.run([NODE, "-e", source], capture_output=True, check=True).stdout.decode("utf-8"))
    assert out["csv"].split("\r\n")[1].split(",")[6:8] == ["50", "1254 TA"]
    assert "Year 1254 TA · " in out["gpx"] and "Year 50 " not in out["gpx"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_route_downloads_as_gpx_with_its_track_heights_and_journal():
    import xml.etree.ElementTree as ET
    result = {
        "start": {"name": "Highport"}, "end": {"name": "Vale & End"}, "mode": "foot",
        "mode_label": "On foot", "season_label": "Typical year", "profile_label": "Balanced",
        "distance_km": 120, "travel_days": 5,
        "party_size": 13, "year": 50, "history_branch": "other-line",
        "history": {"basis":"alternate", "branch_title":"Earlier railway", "status":"partial",
                    "note":"Only explicit Chronicle changes are known.",
                    "physical_basis":"Terrain uses the saved physical world."},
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
    assert "Year 50" in root.find("g:metadata/g:desc", ns).text
    assert "Earlier railway (other-line)" in root.find("g:metadata/g:desc", ns).text
    assert "13 travellers" in root.find("g:metadata/g:desc", ns).text
    assert "Terrain uses the saved physical world." in root.find("g:metadata/g:desc", ns).text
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


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_travel_suggests_the_capital_to_its_nearest_port():
    """Item 43: Travel opens on a journey from the capital to its nearest
    port; with no port, to the capital's nearest neighbour."""
    result = _run_travel("""
        const places = [
          {id: 'town', tier: 'Town', lat: 0, lon: 1},
          {id: 'cap', tier: 'Capital', lat: 0, lon: 0},
          {id: 'far-port', tier: 'Town', lat: 0, lon: 9, port: true},
          {id: 'near-port', tier: 'Town', lat: 3, lon: 0, port: true},
        ];
        return {
          port: travel.suggestedEndpoints(places),
          inland: travel.suggestedEndpoints(places.filter(row => !row.port)),
          alone: travel.suggestedEndpoints(places.slice(1, 2)),
        };
    """)
    assert result['port'] == {'start': 'cap', 'end': 'near-port', 'port': True}
    assert result['inland'] == {'start': 'cap', 'end': 'town', 'port': False}
    assert result['alone'] is None


@pytest.mark.parametrize("edge,parts", [("wrap", 2), ("sea", 1)])
def test_a_route_over_a_doughnuts_top_goes_on_from_its_bottom(edge, parts):
    result = _run_travel(f"""
        const controller = travel.create({{
          document: {{getElementById: () => null}}, storage: null,
          state: {{activeWorldId: 'w', activeWorldData: {{flat_world: {{edge: '{edge}'}}}}}},
        }});
        return controller.svgGeometry([[40, 80], [41, 90], [41, -90], [42, -80]]);
    """)
    assert len(result) == parts

"""Executable contracts for measured areas, the map grid and hover readings."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required")


def _run(script):
    source = (
        f"const geometry=require({json.dumps((WEB / 'map-geometry.js').as_posix())});\n"
        f"const extras=require({json.dumps((WEB / 'map-extras.js').as_posix())});\n"
        f"const hover=require({json.dumps((WEB / 'map-hover-reading.js').as_posix())});\n"
        + script)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def test_spherical_polygon_area_matches_known_shapes():
    result = _run("""
      const R=6371;
      const quarter=[{lat:0,lon:0},{lat:0,lon:90},{lat:90,lon:90},{lat:90,lon:0}];   // one eighth of the sphere
      const box=[{lat:10,lon:10},{lat:10,lon:20},{lat:20,lon:20},{lat:20,lon:10}];
      const reversed=[...box].reverse();
      const dateline=[{lat:-5,lon:175},{lat:-5,lon:-175},{lat:5,lon:-175},{lat:5,lon:175}];
      process.stdout.write(JSON.stringify({
        eighth:geometry.sphericalPolygonAreaKm2(quarter,R)/(4*Math.PI*R*R),
        box:geometry.sphericalPolygonAreaKm2(box,R),
        reversed:geometry.sphericalPolygonAreaKm2(reversed,R),
        dateline:geometry.sphericalPolygonAreaKm2(dateline,R),
        tooFew:geometry.sphericalPolygonAreaKm2(box.slice(0,2),R),
        noRadius:geometry.sphericalPolygonAreaKm2(box,0)}));
    """)
    assert result["eighth"] == pytest.approx(1 / 8, rel=1e-6)
    # A 10 x 10 degree box near the equator: R^2 * dlon * (sin lat2 - sin lat1).
    expected = 6371 ** 2 * (10 * 3.141592653589793 / 180) * (
        __import__("math").sin(20 * 3.141592653589793 / 180) - __import__("math").sin(10 * 3.141592653589793 / 180))
    assert result["box"] == pytest.approx(expected, rel=1e-6)
    assert result["reversed"] == pytest.approx(result["box"], rel=1e-9)
    assert result["dateline"] > 0 and result["dateline"] == pytest.approx(
        6371 ** 2 * (10 * 3.141592653589793 / 180) * 2 * __import__("math").sin(5 * 3.141592653589793 / 180), rel=1e-6)
    assert result["tooFew"] is None and result["noRadius"] is None


def test_grid_patterns_are_sized_in_degrees_or_this_worlds_kilometres():
    result = _run("""
      const square=extras.gridPatternMarkup('square','10',6371);
      const hexEarth=extras.gridPatternMarkup('hex','500',6371);
      const hexSmall=extras.gridPatternMarkup('hex','500',3185.5);
      process.stdout.write(JSON.stringify({square:[square.width,square.height,(square.shapes.match(/<path/g)||[]).length],
        hexEarth:[hexEarth.width,hexEarth.height,(hexEarth.shapes.match(/<polygon/g)||[]).length],
        hexSmall:[hexSmall.width,hexSmall.height]}));
    """)
    assert result["square"] == [pytest.approx(1000 / 36), pytest.approx(1000 / 36), 1]
    width, height, hexes = result["hexEarth"]
    degrees = 500 / (2 * 3.141592653589793 * 6371 / 360)
    assert width == pytest.approx(degrees / 360 * 1000, rel=1e-6)
    assert height == pytest.approx(width / 3 ** 0.5 * 3, rel=1e-6)
    assert hexes == 3
    assert result["hexSmall"][0] == pytest.approx(width * 2, rel=1e-6), \
        "a planet half the size makes a 500 km hex twice as wide in degrees"


def test_hover_reading_lines_say_what_and_why():
    result = _run("""
      const reading={land:true,elevation_m:364,biome:{name:'Wetland / marsh'},temperature_c:26.2,precipitation_mm:737,aridity:1.11,drainage_km2:6841,
        koppen:{code:'Aw',name:'Tropical savanna, dry winter',why:'Half the year wet.'},
        wind:{from:'ENE',speed:5.9,belt:'trade easterlies',why:'Bent west.'}};
      const sea={land:false,elevation_m:-3000,biome:{name:'Open ocean'},wind:{from:null,speed:0,belt:'westerlies',why:'Storm track.'}};
      const t=hover.readingText;
      process.stdout.write(JSON.stringify({
        koppen:t('koppen',reading), koppenSea:t('koppen',sea), wind:t('wind',reading), calm:t('wind',sea),
        biome:t('biome',reading), relief:t('relief',sea), drainage:t('drainage',reading), none:t('koppen',null),
        layers:Object.keys(hover.LAYERS).length, coord:hover.formatCoordinate(-12.34,56.78)}));
    """)
    assert result["koppen"] == "Aw Tropical savanna, dry winter — Half the year wet."
    assert result["koppenSea"] == "Open ocean"
    assert result["wind"].startswith("trade easterlies: from the ENE, 5.9 m/s — Bent west.")
    assert result["calm"].startswith("westerlies: calm, 0.0 m/s")
    assert result["biome"] == "Wetland / marsh · Aw Tropical savanna, dry winter · 26.2 °C · 737 mm"
    # Figures group thousands with a no-break space (web/formatting.js).
    assert result["relief"] == "sea floor -3\u00a0000 m · Open ocean"
    assert "6\u00a0841 km² drains through here" in result["drainage"]
    assert result["none"] == "" and result["layers"] >= 10
    assert result["coord"] == "12.3°S 56.8°E"


def test_the_hover_module_and_grid_are_wired_into_the_page():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    # Loaded with the World workspace, not by the Library.
    assert ('<script src="map-hover-reading.js" defer type="application/x-cartovox-workspace" '
            'data-workspace-asset="world"></script>') in index
    assert index.index('map-extras.js') < index.index('map-hover-reading.js'), \
        "the reading module borrows the plate box from map extras"
    extras = (WEB / "map-extras.js").read_text(encoding="utf-8")
    assert "'cartovox.mapGrid'" in extras
    assert "hudButton('btn-map-grid'" in extras
    settings = (WEB / "app-settings.js").read_text(encoding="utf-8")
    assert "'cartovox.mapGrid'" in settings


def test_the_grid_overlay_hides_through_the_attribute_an_svg_honours():
    # An SVG element has no `hidden` property; only the attribute reaches CSS.
    result = _run("""
      const attrs = new Map();
      const svgNode = () => ({
        attributes: attrs, innerHTML: '', style: {},
        setAttribute(name, value) { attrs.set(name, value); },
        removeAttribute(name) { attrs.delete(name); },
      });
      const plain = () => ({ style: {}, hidden: false, children: [], dataset: {},
        setAttribute() {}, appendChild() {}, append() {}, addEventListener() {},
        replaceChildren() {}, querySelectorAll() { return []; } });
      const stage = plain(), viewport = plain();
      const doc = {
        createElementNS: () => svgNode(),
        createElement: () => plain(),
        getElementById: id => ({ 'map-container': stage, 'map-viewport': viewport }[id] || null),
        querySelector: () => null,
      };
      const win = { localStorage: { getItem() { return null; }, setItem() {} },
        addEventListener() {}, removeEventListener() {}, matchMedia: () => ({ matches: false }),
        CartoVoxState: {} };
      const api = extras.create ? extras.create(doc, win) : null;
      if (!api) { process.stdout.write(JSON.stringify({skipped: true})); }
      else {
        api.setGrid('square'); const shown = attrs.has('hidden');
        api.setGrid('off'); const hiddenAgain = attrs.has('hidden');
        process.stdout.write(JSON.stringify({shown, hiddenAgain}));
      }
    """)
    if not result.get("skipped"):
        assert result == {"shown": False, "hiddenAgain": True}
    source = (WEB / "map-extras.js").read_text(encoding="utf-8")
    assert "grid.svg.hidden" not in source
    assert "grid.svg.setAttribute('hidden', '')" in source
    assert "grid.svg.removeAttribute('hidden')" in source


def test_the_codex_search_field_keeps_room_for_its_icon():
    survey = (WEB / "survey-sheet.css").read_text(encoding="utf-8")
    assert "padding: var(--space-1) var(--field-pad-right) var(--space-1) var(--field-pad-left);" in (survey + (WEB / "styles.css").read_text(encoding="utf-8"))
    assert "--field-pad-left: 10px; --field-pad-right: 10px;" in survey
    assert "#app .search-field { --field-pad-left: 32px; }" in survey



def test_the_square_grid_follows_the_projection_and_ends_at_the_worlds_edge():
    """Delta V1 tester: the map grid "doesn't cover full map, a chunk from the
    edge in each side". A straight lattice cannot lie on a Robinson or Equal
    Earth sheet; the graticule is now drawn through the projection."""
    result = _run(f"""
      const projection=require({json.dumps((WEB / 'map-projection.js').as_posix())});
      const out={{}};
      for (const id of ['equirectangular','robinson','equal-earth','mollweide','mercator','gott']) {{
        projection.setActive(id); projection.setCentre(0);
        const g=extras.projectedGraticule(10, projection);
        const nums=(g.lines.match(/-?[0-9.]+/g)||[]).map(Number);
        const xs=nums.filter((_,i)=>i%2===0), ys=nums.filter((_,i)=>i%2===1);
        out[id]={{empty:!g.lines, moves:(g.lines.match(/M/g)||[]).length,
          minX:Math.min(...xs), maxX:Math.max(...xs), minY:Math.min(...ys), maxY:Math.max(...ys),
          outline:extras.projectedOutline(projection)}};
      }}
      projection.setActive('equirectangular'); projection.setCentre(40);
      const turned=extras.projectedGraticule(10, projection);
      out.turned={{empty:!turned.lines}};
      process.stdout.write(JSON.stringify(out));
    """)
    assert result["equirectangular"]["empty"] is True, "the plain sheet keeps its pattern"
    assert result["turned"]["empty"] is False, "a turned sheet's meridians move with it"
    for id in ("robinson", "equal-earth", "mollweide", "mercator", "gott"):
        row = result[id]
        assert not row["empty"]
        assert -0.5 <= row["minX"] and row["maxX"] <= 1000.5 and -0.5 <= row["minY"] and row["maxY"] <= 500.5, id
        assert row["maxX"] - row["minX"] > 990, f"{id}: the grid reaches both edges of the world"
    assert result["robinson"]["outline"] and result["mollweide"]["outline"]
    assert not result["mercator"]["outline"]
    # A hex grid on the double disk is clipped to both disks.
    assert isinstance(result["gott"]["outline"], list) and len(result["gott"]["outline"]) == 2


def test_no_grid_on_a_composite_sheet_and_none_before_the_picture_has_a_size():
    result = _run("""
      globalThis.state = { activeLayer: 'globes', mapCatalog: [{ id: 'globes', inspectable: false }, { id: 'relief' }] };
      const attrs = new Map();
      const svg = { attributes: attrs, innerHTML: '', style: {},
        setAttribute(n, v) { attrs.set(n, v); }, removeAttribute(n) { attrs.delete(n); }, hasAttribute(n) { return attrs.has(n); } };
      const plain = () => ({ style: {}, hidden: false, children: [], dataset: {}, textContent: '',
        classList: { values: new Set(), toggle(n, on) { on ? this.values.add(n) : this.values.delete(n); } },
        setAttribute() {}, removeAttribute() {}, hasAttribute() { return false; }, appendChild() {}, append() {},
        addEventListener() {}, replaceChildren() {}, querySelectorAll() { return []; },
        getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 400 }) });
      const stage = plain(), viewport = plain();
      const img = { naturalWidth: 0, naturalHeight: 0, offsetWidth: 800, offsetHeight: 400, offsetLeft: 0, offsetTop: 0,
        getAttribute: n => (n === 'src' ? '/map.png' : null),
        getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 400 }) };
      stage.clientWidth = 800; stage.clientHeight = 400;
      const doc = { createElementNS: () => svg, createElement: () => plain(),
        getElementById: id => ({ 'map-container': stage, 'map-viewport': viewport, 'active-map-img': img }[id] || null),
        querySelector: () => null };
      const win = { localStorage: { getItem() { return null; }, setItem() {} }, addEventListener() {}, removeEventListener() {} };
      const api = extras.create(doc, win);
      api.setGrid('square');
      const composite = { hidden: attrs.has('hidden') };
      state.activeLayer = 'relief';
      api.setGrid('square');
      const loading = { hidden: attrs.has('hidden'), waiting: attrs.has('data-waiting') };
      img.naturalWidth = 2000; img.naturalHeight = 1000; img.offsetLeft = 10; img.offsetTop = 20;
      api.setGrid('square');
      const ready = { waiting: attrs.has('data-waiting'), left: svg.style.left, top: svg.style.top, width: svg.style.width, height: svg.style.height };
      process.stdout.write(JSON.stringify({ composite, loading, ready }));
    """)
    assert result["composite"]["hidden"] is True
    assert result["loading"] == {"hidden": False, "waiting": True}
    assert result["ready"] == {"waiting": False, "left": "10px", "top": "20px", "width": "800px", "height": "400px"}


def test_the_grid_is_laid_out_at_its_size_on_screen_at_any_zoom():
    """Delta V16 tester: "the latitude lines are all blurry". Laid out at the
    plate's unzoomed size, the zoom magnified lines already drawn: at 1°
    zoomed in they were thick soft bands. Laid out at the zoomed size and
    scaled back down (map-geometry.js fitPlateOverlay), a 1 px line is 1 px
    on screen at any zoom, and the grid still lies exactly on the plate."""
    result = _run("""
      globalThis.state = { activeLayer: 'relief', mapCatalog: [{ id: 'relief' }], mapZoom: 1 };
      const attrs = new Map();
      const svg = { attributes: attrs, innerHTML: '', style: {}, dataset: {},
        setAttribute(n, v) { attrs.set(n, v); }, removeAttribute(n) { attrs.delete(n); }, hasAttribute(n) { return attrs.has(n); } };
      svg.style.setProperty = (name, value) => { svg.style[name] = value; };
      const plain = () => ({ style: {}, hidden: false, children: [], dataset: {}, textContent: '',
        classList: { values: new Set(), toggle(n, on) { on ? this.values.add(n) : this.values.delete(n); } },
        setAttribute() {}, removeAttribute() {}, hasAttribute() { return false; }, appendChild() {}, append() {},
        addEventListener() {}, replaceChildren() {}, querySelectorAll() { return []; },
        getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 400 }) });
      const stage = plain(), viewport = plain();
      const img = { naturalWidth: 2000, naturalHeight: 1000, offsetWidth: 800, offsetHeight: 400, offsetLeft: 10, offsetTop: 20,
        getAttribute: n => (n === 'src' ? '/map.png' : null),
        getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 400 }) };
      stage.clientWidth = 800; stage.clientHeight = 400;
      const doc = { createElementNS: () => svg, createElement: () => plain(),
        getElementById: id => ({ 'map-container': stage, 'map-viewport': viewport, 'active-map-img': img }[id] || null),
        querySelector: () => null };
      const win = { localStorage: { getItem() { return null; }, setItem() {} }, addEventListener() {}, removeEventListener() {},
        AtlasMapGeometry: geometry };
      const api = extras.create(doc, win);
      const laid = () => ({ width: svg.style.width, height: svg.style.height, translate: svg.style.translate,
        transform: svg.style.transform, viewBox: attrs.get('viewBox') });
      api.setGrid('square');
      const whole = laid();
      state.mapZoom = 8;
      api.setGrid('square');
      const zoomed = laid();
      process.stdout.write(JSON.stringify({ whole, zoomed }));
    """)
    # The viewBox is the plate's whatever the zoom, so no line moves.
    assert result["whole"] == {"width": "800px", "height": "400px", "translate": "10px 20px",
                               "transform": "", "viewBox": "0 0 1000 500"}
    assert result["zoomed"] == {"width": "6400px", "height": "3200px", "translate": "10px 20px",
                                "transform": "scale(0.125)", "viewBox": "0 0 1000 500"}
    css = (WEB / "survey-sheet.css").read_text(encoding="utf-8")
    assert "vector-effect: non-scaling-stroke" in css.split(".map-grid-overlay path", 1)[1].split("}", 1)[0]

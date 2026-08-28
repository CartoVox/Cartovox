"""Pure map-workspace state transitions and dashboard integration contract."""

import json
import re
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
WORKSPACE = (ROOT / "web" / "map-workspace.js").read_text(encoding="utf-8")


def _run_workspace(source: str):
    module = (ROOT / "web" / "map-workspace.js").as_posix()
    result = subprocess.run(
        [NODE, "-e", textwrap.dedent(f"""
            const workspace = require({json.dumps(module)});
            {source}
        """)],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_zoom_transitions_preserve_pointer_anchor_and_bounds():
    result = _run_workspace("""
        process.stdout.write(JSON.stringify({
          around: workspace.zoomAround({
            zoom: 1, pan: {x: 20, y: -10}, point: {x: 100, y: 50},
            factor: 2,
          }),
          lowerBound: workspace.zoomBy({
            zoom: 0.61, pan: {x: 5, y: 7}, factor: 0.1,
          }),
          upperBound: workspace.zoomBy({
            zoom: 5.9, pan: {x: 5, y: 7}, factor: 2,
          }),
          reset: workspace.resetView(),
        }));
    """)
    assert result == {
        "around": {"zoom": 2, "pan": {"x": -60, "y": -70}},
        "lowerBound": {"zoom": 0.6, "pan": {"x": 5, "y": 7}},
        "upperBound": {"zoom": 6, "pan": {"x": 5, "y": 7}},
        "reset": {"zoom": 1, "pan": {"x": 0, "y": 0}},
    }


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_pan_clamp_and_coordinate_focus_keep_the_map_recoverable():
    result = _run_workspace("""
        process.stdout.write(JSON.stringify({
          clamped: workspace.clampPan({
            pan: {x: 4000, y: -4000}, zoom: 2,
            plateWidth: 1000, plateHeight: 500,
            viewportWidth: 800, viewportHeight: 400,
          }),
          focus: workspace.focusPoint({
            zoom: 1, point: {x: 750, y: 100},
            stageWidth: 1000, stageHeight: 500,
          }),
        }));
    """)
    assert result["clamped"] == {"x": 880, "y": -440}
    assert result["focus"] == {
        "zoom": 2.5, "pan": {"x": -625, "y": 375},
    }


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_catalogue_selection_keeps_requested_then_relief_then_first_available():
    result = _run_workspace("""
        const views = [
          {id: 'relief', group: 'terrain', available: true},
          {id: 'atlas', group: 'atlas', available: false},
          {id: 'biomes', group: 'climate', available: true},
        ];
        const groups = [{id: 'terrain'}];
        process.stdout.write(JSON.stringify({
          requested: workspace.catalogueSelection({views, groups}, 'biomes'),
          relief: workspace.catalogueSelection({views, groups}, 'atlas'),
          empty: workspace.catalogueSelection({views: 'bad', groups: null}, 'relief'),
        }));
    """)
    assert result["requested"]["selected"]["id"] == "biomes"
    assert result["relief"]["selected"]["id"] == "relief"
    assert result["requested"]["groups"] == [{"id": "terrain"}]
    assert result["empty"] == {"views": [], "groups": [], "selected": None}


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_density_target_uses_advertised_scale_and_globe_stays_at_one_x():
    result = _run_workspace("""
        const capability = {
          endpoint: '/api/worlds/a/scaled-map?cache=1', view: 'biomes',
          supported_scales: [1, 2, 3, 4],
          simulation_dimensions: {width: 1440, height: 720},
        };
        const base = {
          viewId: 'biomes', capability,
          originalUrl: '/worlds/a/02_biomes.png', originalScale: 1,
          viewportWidth: 900, mapZoom: 1, devicePixelRatio: 2,
          currentScale: 1,
        };
        process.stdout.write(JSON.stringify({
          auto: workspace.detailTarget({...base, selection: 'auto'}),
          explicit: workspace.detailTarget({...base, selection: '3'}),
          filtered: workspace.detailTarget({
            ...base, selection: 'auto', compatible: false,
          }),
          globe: workspace.globeTextureUrl(base),
        }));
    """)
    assert result["auto"] == {
        "url": "/api/worlds/a/scaled-map?cache=1&view=biomes&scale=2",
        "scale": 2,
        "original": False,
    }
    assert result["explicit"]["scale"] == 3
    assert result["filtered"] == {
        "url": "/worlds/a/02_biomes.png", "scale": 1, "original": True,
    }
    assert result["globe"].endswith("view=biomes&scale=1")


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_density_target_preserves_dynamic_property_for_map_and_globe():
    result = _run_workspace("""
        const capability = {
          endpoint: '/api/worlds/a/scaled-map', view: 'soil_properties',
          supported_scales: [1, 2, 3, 4],
          simulation_dimensions: {width: 1440, height: 720},
        };
        const base = {
          viewId: 'soil_properties', capability, variant: 'organic_carbon',
          originalUrl: '/api/worlds/a/dynamic-map?view=soil_properties&variant=organic_carbon',
          originalScale: 1, currentScale: 1,
          viewportWidth: 900, mapZoom: 1, devicePixelRatio: 2,
        };
        process.stdout.write(JSON.stringify({
          map: workspace.detailTarget({...base, selection: '3'}),
          globe: workspace.globeTextureUrl(base),
        }));
    """)
    assert result["map"] == {
        "url": "/api/worlds/a/scaled-map?view=soil_properties&scale=3&variant=organic_carbon",
        "scale": 3,
        "original": False,
    }
    assert result["globe"].endswith(
        "view=soil_properties&scale=1&variant=organic_carbon")


def test_dashboard_loads_the_module_and_delegates_controller_decisions():
    assert INDEX.index('src="map-density.js"') < INDEX.index('src="map-workspace.js"')
    assert INDEX.index('src="map-workspace.js"') < INDEX.index('src="app.js"')
    for call in (
        "AtlasMapWorkspace.zoomAround", "AtlasMapWorkspace.zoomBy",
        "AtlasMapWorkspace.clampPan", "AtlasMapWorkspace.focusPoint",
        "AtlasMapWorkspace.detailTarget", "AtlasMapWorkspace.globeTextureUrl",
        "AtlasMapWorkspace.catalogueSelection",
    ):
        assert call in APP
    assert "Math.max(0, (width - viewportWidth) / 2)" in WORKSPACE
    assert "const requested = views.find" in WORKSPACE


GLOBE = (ROOT / "web" / "globe.js").read_text(encoding="utf-8")


def _uncommented(source: str) -> str:
    """Assertions kept matching the comment explaining the rule asserted."""
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//[^\n]*", "", source)


def test_the_globe_reuses_the_map_image_instead_of_fetching_it_again():
    """One render, one transfer, two consumers.

    The globe and the flat map want identical pixels on a world-map view, and
    the texture loader used to fetch them independently. The two requests were
    concurrent -- the second was in flight before the first finished -- so no
    cache, and no ETag, could collapse them. Choosing one filter cost 2.2 MB
    where 1.1 MB was needed.
    """
    globe = _uncommented(GLOBE)
    assert "updateTexture(imageUrl, source = null)" in globe
    assert "new THREE.Texture(source)" in globe
    # Guarded: a half-loaded or stale element would wrap the previous map.
    assert "source.complete" in globe
    assert "source.naturalWidth > 0" in globe


def test_the_shared_element_is_matched_on_a_resolved_url():
    """`currentSrc` is absolute; these callers pass a root-relative path.

    Compared raw, the check is false every single time and silently falls back
    to the second fetch it exists to prevent -- which is exactly what happened
    on the first attempt, and only the request count revealed it.
    """
    globe = _uncommented(GLOBE)
    app = _uncommented(APP)
    assert "new URL(imageUrl, window.location.href).href" in globe
    assert "new URL(url, window.location.href).href" in app
    assert "img.currentSrc === url" not in app, "raw comparison is back"
    assert "source.currentSrc === imageUrl" not in globe, "raw comparison is back"


def test_an_already_decoded_image_is_handed_over_immediately():
    """Re-assigning the same `src` fires no load event.

    Waiting for one would leave the globe showing the previous world.
    """
    app = _uncommented(APP)
    helper = app[app.index("function updateGlobeTextureFrom"):]
    helper = helper[:helper.index("\n}")]
    assert "img.complete" in helper
    assert "addEventListener(" in helper
    # And a caller with no element of its own still gets a normal load.
    assert "if (!img) {" in helper

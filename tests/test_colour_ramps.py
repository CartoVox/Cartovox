"""The author's own colour ramps (owner idea #12, 26 November 2026): kept
with the world, shared as a preset file, and offered beside the built-in
gradients on the maps measured in their units, painted on the server so a
picture and an export are the same colours."""

import json

import numpy as np
import pytest

from studio_routes.colour_ramps import get_colour_ramps, patch_colour_ramps
from world import colour_ramps, map_palettes
from world.dynamic_map_paint import _paint_scalar

COLD_WARM = {"name": "Cold to warm", "kind": "temperature",
             "stops": [[-20, "#2040ff"], [0, "#ffffff"], [30, "#ff2000"]]}


def test_a_ramp_is_cleaned_and_kept_with_the_world(tmp_path):
    saved = colour_ramps.save(str(tmp_path), [COLD_WARM, {**COLD_WARM, "name": "Cold to warm"}])
    assert [row["id"] for row in saved["ramps"]] == ["cold-to-warm", "cold-to-warm-2"]
    assert saved["ramps"][0]["stops"][0] == [-20.0, "#2040ff"]
    assert json.loads((tmp_path / colour_ramps.SAVED_FILE).read_text())["ramps"][1]["name"] == "Cold to warm"
    # An empty list takes the file away: the world has no ramps again.
    colour_ramps.save(str(tmp_path), [])
    assert not (tmp_path / colour_ramps.SAVED_FILE).exists()


@pytest.mark.parametrize("bad", [
    {"name": "x", "kind": "temperature", "stops": [[10, "#ffffff"], [5, "#000000"]]},
    {"name": "x", "kind": "temperature", "stops": [[10, "#ffffff"]]},
    {"name": "x", "kind": "temperature", "stops": [[-200, "#ffffff"], [5, "#000000"]]},
    {"name": "x", "kind": "relative", "stops": [[0, "white"], [100, "#000000"]]},
    {"name": "", "kind": "relative", "stops": [[0, "#ffffff"], [100, "#000000"]]},
    {"name": "x", "kind": "plaid"},
    {"name": "x", "kind": "realms", "colours": ["#ffffff"]},
    {"name": "x", "kind": "height", "stops": {"land": [[0, "#ffffff"]], "sea": []}},
])
def test_a_ramp_that_breaks_a_rule_is_refused(bad):
    with pytest.raises(ValueError):
        colour_ramps.clean_ramp(bad)


def test_a_height_ramp_is_a_render_studio_colours_by_height():
    ramp = colour_ramps.clean_ramp({"name": "Alpine", "kind": "height", "stops": {
        "land": [[0, "#3a7a3a"], [3000, "#ffffff"]], "sea": [[-6000, "#001030"], [0, "#4080c0"]]}})
    from world.map_appearance import clean_custom_ramp
    assert clean_custom_ramp(ramp["stops"]) == ramp["stops"]


def test_a_preset_file_round_trips_and_a_stray_file_is_refused():
    shared = colour_ramps.preset([COLD_WARM, {"name": "Banner", "kind": "realms",
                                              "colours": ["#aa0000", "#00aa00", "#0000aa"]}])
    assert shared["format"] == colour_ramps.PRESET_FORMAT
    assert [row["kind"] for row in colour_ramps.from_preset(json.loads(json.dumps(shared)))] == ["temperature", "realms"]
    with pytest.raises(ValueError):
        colour_ramps.from_preset({"ramps": []})


def test_routes_read_save_and_add_a_preset(tmp_path):
    world = str(tmp_path)
    assert get_colour_ramps("w", world, {}, {}).body["ramps"] == []
    saved = patch_colour_ramps("w", world, {"ramps": [COLD_WARM]}, {}).body
    assert saved["ramps"][0]["id"] == "cold-to-warm"
    added = patch_colour_ramps("w", world, {"preset": colour_ramps.preset([COLD_WARM])}, {}).body
    assert [row["id"] for row in added["ramps"]] == ["cold-to-warm", "cold-to-warm-2"]
    refused = patch_colour_ramps("w", world, {"ramps": [{"kind": "relative"}]}, {})
    assert refused.status == 400


def test_a_value_ramp_lays_its_stops_at_their_values_on_the_maps_range():
    ramp = colour_ramps.clean_ramp(COLD_WARM)
    placed = colour_ramps.positions(ramp, -40.0, 40.0, "°C")
    # -20 °C is a quarter of the way along -40..40, 0 the middle.
    assert placed[1] == (pytest.approx(0.25), "#2040ff")
    assert placed[2] == (pytest.approx(0.5), "#ffffff")
    assert placed[0][0] == 0.0 and placed[-1][0] == 1.0
    # On a map in other units it spans the map from its first stop to its last.
    spread = colour_ramps.positions(ramp, 0.0, 1.0, "index")
    assert [at for at, _ in spread] == pytest.approx([0.0, 20 / 50, 1.0])


def test_world_ramps_join_the_gradient_choices_where_their_units_fit(tmp_path):
    world = str(tmp_path)
    colour_ramps.save(world, [COLD_WARM, {"name": "Any", "kind": "relative",
                                          "stops": [[0, "#000000"], [100, "#ffffff"]]}])
    temperature = [row["key"] for row in map_palettes.options(world, ["°C"], -40, 40)]
    index = [row["key"] for row in map_palettes.options(world, ["index"])]
    assert temperature[-2:] == ["ramp:cold-to-warm", "ramp:any"]
    assert "ramp:cold-to-warm" not in index and "ramp:any" in index
    assert map_palettes.options(None, ["°C"])[-1]["key"] == "RdBu_r"
    assert map_palettes.is_known("ramp:any", world) and not map_palettes.is_known("ramp:missing", world)


def test_a_height_ramps_sea_half_colours_the_ocean_depth_map(tmp_path):
    world = str(tmp_path)
    height = {"name": "Sea and land", "kind": "height", "stops": {
        "land": [[0, "#5b8a4a"], [5000, "#f4f1ea"]],
        "sea": [[-6000, "#0b2a52"], [-1000, "#1f5a92"], [0, "#7fb6dc"]]}}
    colour_ramps.save(world, [height])
    ramp = colour_ramps.load(world)[0]
    # Depths rise from the shore: 1,000 m down is a sixth of 0..6,000 m.
    placed = colour_ramps.positions(ramp, 0.0, 6000.0, "m below sea level")
    assert placed == [(0.0, "#7fb6dc"), (pytest.approx(1 / 6), "#1f5a92"), (1.0, "#0b2a52")]
    depth = [row["key"] for row in map_palettes.options(world, ["m below sea level"], 0, None)]
    assert depth[-1] == "ramp:sea-and-land"
    assert "ramp:sea-and-land" not in [row["key"] for row in map_palettes.options(world, ["°C"])]
    assert map_palettes.is_known("ramp:sea-and-land", world)
    assert map_palettes.colormap("ramp:sea-and-land", world, 0, 6000, "m below sea level")(0.0)[2] > 0.8


def test_the_server_paints_a_temperature_map_in_the_authors_ramp(tmp_path):
    world = str(tmp_path)
    colour_ramps.save(world, [COLD_WARM])
    temps = np.array([[-20.0, 0.0, 30.0, 40.0]])
    land = np.ones_like(temps, dtype=bool)
    rgb = np.zeros(temps.shape + (3,))
    painted = _paint_scalar(rgb.copy(), {"temp_annual": temps}, "temperature", land,
                            map_style="natural", palette="ramp:cold-to-warm", world_dir=world)
    # Graded by the look as every map is; the order of the hues is the ramp's.
    assert painted[0, 0, 2] > painted[0, 0, 0]
    assert painted[0, 2, 0] > painted[0, 2, 2]
    assert painted[0, 1].min() > 200
    np.testing.assert_allclose(painted[0, 2], painted[0, 3], atol=1.0)
    with pytest.raises(ValueError):
        _paint_scalar(rgb.copy(), {"temp_annual": temps}, "temperature", land,
                      palette="ramp:missing", world_dir=world)


def test_the_studio_says_a_broken_ramp_before_it_saves_and_reads_only_its_own_files():
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to exercise browser modules")
    web = Path(__file__).resolve().parents[1] / "web"
    source = f"""
      const studio = require({json.dumps(str(web / 'colour-ramp-studio.js'))});
      const designer = require({json.dumps(str(web / 'compass-designer.js'))});
      const ok = {{name: 'Warm', kind: 'temperature', stops: [[-10, '#0000ff'], [30, '#ff0000']]}};
      const out = {{
        ok: studio.problem(ok),
        falling: studio.problem({{...ok, stops: [[10, '#0000ff'], [0, '#ff0000']]}}),
        unnamed: studio.problem({{...ok, name: ' '}}),
        height: studio.problem({{name: 'H', kind: 'height', stops: studio.STARTS.height}}),
        realms: studio.problem({{name: 'R', kind: 'realms', colours: studio.STARTS.realms}}),
        preset: studio.readPreset(JSON.stringify(studio.presetOf([ok]))).ramps.length,
        stray: (() => {{ try {{ studio.readPreset('{{"ramps": []}}'); return 'read'; }} catch (e) {{ return 'refused'; }} }})(),
        added: studio.withStop([[0, '#000000'], [100, '#ffffff']]),
        names: [studio.freshName('Colours by height', []),
          studio.freshName('Colours by height', [{{name: 'Colours by height'}}]),
          studio.freshName('Colours by height', [{{name: 'Colours by height'}}, {{name: 'Colours by height 2'}}])],
        rose: designer.complete('compass', {{points: 32, stray: 1}}),
      }};
      process.stdout.write(JSON.stringify(out));
    """
    result = subprocess.run([node, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["ok"] is None and out["height"] is None and out["realms"] is None
    assert out["falling"] and out["unnamed"]
    assert out["preset"] == 1 and out["stray"] == "refused"
    assert out["added"] == [[0, "#000000"], [50, "#000000"], [100, "#ffffff"]]
    assert out["names"] == ["Colours by height", "Colours by height 2", "Colours by height 3"]
    assert out["rose"]["points"] == 32 and "stray" not in out["rose"]
    # The studio's starting ramps pass the server's own rules.
    from world.colour_ramps import clean_ramp
    clean_ramp({"name": "H", "kind": "height", "stops": {
        "land": [[0, "#5b8a4a"], [500, "#a8b46a"], [1500, "#c49a62"], [3000, "#8a6e5a"], [5000, "#f4f1ea"]],
        "sea": [[-6000, "#0b2a52"], [-1000, "#1f5a92"], [0, "#7fb6dc"]]}})

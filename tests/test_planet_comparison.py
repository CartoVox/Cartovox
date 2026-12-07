"""A saved world beside Earth (world/planet_comparison.py, Sky & planet)."""
import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from test_weather_year import build_world
from world import planet_comparison as pc

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@pytest.fixture
def world(tmp_path):
    return build_world(str(tmp_path))


def _rows(body):
    return {row["id"]: row for row in body["rows"]}


def test_every_row_sits_beside_earths_figure(world):
    rows = _rows(pc.compare(world))
    assert set(rows) <= set(pc.EARTH)
    assert rows["radius_km"]["earth"] == 6371.0
    # A ratio is the world's value over Earth's; a temperature is a difference.
    radius = rows["radius_km"]
    assert radius["ratio"] == pytest.approx(radius["world"] / 6371.0, abs=1e-3)
    temperature = rows["mean_temperature_c"]
    assert temperature["ratio"] is None
    assert temperature["difference"] == pytest.approx(temperature["world"] - 13.9, abs=1e-3)


def test_a_longer_day_and_year_are_read_from_the_settings(world):
    path = os.path.join(world, "world_config.json")
    config = json.load(open(path))
    config.update(day_length_hours=48.0, year_length_days=200.0, radius_km=3185.5)
    json.dump(config, open(path, "w"))
    rows = _rows(pc.compare(world))
    assert rows["day_hours"]["ratio"] == pytest.approx(2.0)
    # Two hundred of its own 48-hour days are four hundred of Earth's.
    assert rows["year_earth_days"]["world"] == pytest.approx(400.0)
    assert rows["surface_area_mkm2"]["ratio"] == pytest.approx(0.25, abs=1e-3)


def test_a_moonless_world_says_so(world):
    path = os.path.join(world, "world_config.json")
    config = json.load(open(path))
    config["moon_mass_lunar"] = 0.0
    json.dump(config, open(path, "w"))
    rows = _rows(pc.compare(world))
    assert rows["moon_mass"]["world"] is None and rows["moon_mass"]["moonless"] is True


def test_a_world_without_fields_is_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        pc.compare(str(tmp_path))


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize(("system", "cooler"), [("metric", "-2.5 °C"), ("imperial", "-4.5 °F")])
def test_the_change_column_reads_plainly(system, cooler):
    module = (ROOT / "web" / "sky-observatory.js").as_posix()
    script = textwrap.dedent(f"""
        const sky = require({json.dumps(module)});
        globalThis.document = {{documentElement: {{getAttribute: name =>
          name === "data-unit-system" ? {json.dumps(system)} : null}}}};
        process.stdout.write(JSON.stringify([
          sky.earthChange({{id: 'radius_km', world: 6371, ratio: 1.001, difference: 0}}),
          sky.earthChange({{id: 'day_hours', world: 48, ratio: 2, difference: 24}}),
          sky.earthChange({{id: 'mean_temperature_c', world: 11.4, ratio: null, difference: -2.5}}),
          sky.earthChange({{id: 'moon_mass', world: null, moonless: true}}),
        ]));
    """)
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["As Earth", "×2.00", cooler, "No moon"]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_night_skys_dome_brightens_through_twilight():
    module = (ROOT / "web" / "sky-observatory.js").as_posix()
    script = textwrap.dedent(f"""
        const sky = require({json.dumps(module)});
        const level = ink => ink.match(/\\d+/g).map(Number).reduce((a, b) => a + b, 0);
        process.stdout.write(JSON.stringify([-40, -18, -9, -3, 0, 20].map(
          altitude => sky.domeColours(altitude).map(level))));
    """)
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    zenith = [row[0] for row in json.loads(result.stdout)]
    # Deep night is one colour; from there the sky only grows lighter.
    assert zenith[0] == zenith[1]
    assert zenith == sorted(zenith) and zenith[-1] > zenith[1]

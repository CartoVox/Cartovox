"""Colours by height: an author's own ramp, the same rules on both sides."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from world.cartography import DEFAULTS, clean_appearance
from world.map_appearance import clean_custom_ramp, ramp, ramp_stops, style_options

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

GOOD = {"land": [[0, "#112233"], [2000, "#AABBCC"], [9000, "#ffffff"]],
        "sea": [[-11000, "#000011"], [0, "#99ccff"]]}
BAD = [
    {"land": [[0, "#112233"]], "sea": GOOD["sea"]},                       # one stop
    {"land": [[0, "#112233"], [0, "#223344"]], "sea": GOOD["sea"]},       # not rising
    {"land": [[-5, "#112233"], [10, "#223344"]], "sea": GOOD["sea"]},     # below the sea
    {"land": GOOD["land"], "sea": [[-12000, "#000000"], [0, "#ffffff"]]},  # too deep
    {"land": [[0, "red"], [10, "#223344"]], "sea": GOOD["sea"]},          # not hex
    {"land": [[True, "#112233"], [10, "#223344"]], "sea": GOOD["sea"]},   # a boolean
    {"land": GOOD["land"]},                                                # no sea
    {"land": [[i * 100, "#101010"] for i in range(17)], "sea": GOOD["sea"]},
]


def test_a_ramp_is_cleaned_and_replaces_the_palette():
    clean = clean_custom_ramp(GOOD)
    assert clean["land"][1] == [2000.0, "#aabbcc"]
    land, sea = ramp_stops("natural", clean)
    assert land[0] == (0.0, (0x11, 0x22, 0x33)) and sea[-1] == (0.0, (0x99, 0xcc, 0xff))
    assert np.allclose(ramp(np.array([1000.0]), land)[0], [(0x11 + 0xaa) / 2, (0x22 + 0xbb) / 2, (0x33 + 0xcc) / 2])
    assert ramp_stops("natural", None) == ramp_stops("natural")


@pytest.mark.parametrize("value", BAD)
def test_a_bad_ramp_is_refused(value):
    with pytest.raises(ValueError):
        clean_custom_ramp(value)


def test_appearance_carries_the_ramp_and_defaults_to_none():
    assert DEFAULTS["custom_ramp"] is None
    assert clean_appearance({}, [])["custom_ramp"] is None
    assert clean_appearance({"custom_ramp": GOOD}, [])["custom_ramp"]["sea"][0] == [-11000.0, "#000011"]


def test_every_palette_offers_its_whole_ramp_to_start_from():
    for style in style_options():
        assert clean_custom_ramp(style["ramp"])["land"][0][0] == 0.0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_browser_applies_the_same_rules():
    cases = [GOOD, *BAD, None]
    script = f"""
      const api = require({json.dumps(str(ROOT / 'web' / 'render-ramp.js'))});
      const cases = {json.dumps(cases)};
      const out = cases.map(value => {{ try {{ return api.validate(value); }} catch (error) {{ return 'refused'; }} }});
      const added = api.withStop([[0, '#000000'], [100, '#111111'], [1000, '#222222']]);
      out.push(added, api.gradient([[0, '#000000'], [50, '#ffffff'], [100, '#ff0000']]));
      process.stdout.write(JSON.stringify(out));
    """
    result = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                       check=True).stdout)
    assert result[0] == clean_custom_ramp(GOOD)
    assert result[1:1 + len(BAD)] == ["refused"] * len(BAD)
    assert result[1 + len(BAD)] is None
    # A new stop goes halfway up the widest gap, in the colour below it.
    assert result[-2] == [[0, "#000000"], [100, "#111111"], [550, "#111111"], [1000, "#222222"]]
    assert result[-1] == "linear-gradient(to right, #000000 0.0%, #ffffff 50.0%, #ff0000 100.0%)"

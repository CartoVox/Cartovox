"""The Import/Export page lists the same kinds the catalog names, and each
name is one tests/test_download_names.py already pins."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _catalog():
    script = (
        "const c = require(%s); process.stdout.write(JSON.stringify("
        "{presets: c.PRESETS, kinds: c.KINDS}));" % json.dumps(str(WEB / "import-export-catalog.js"))
    )
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_destinations_match_the_layer_export_and_the_saved_layers():
    catalog = _catalog()
    source = (WEB / "map-exports.js").read_text(encoding="utf-8")
    from world.export_layers import LAYERS
    assert set(LAYERS) == {
        "heightmap", "land", "sea", "water", "biome", "rainfall", "temperature",
        "night-lights", "rivers", "contours", "hillshade",
    }
    for name, layers in catalog["presets"].items():
        assert f"{name}: [{', '.join(repr(layer) for layer in layers)}]" in source
        assert set(layers) <= set(LAYERS)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_every_kind_names_a_pinned_file_and_an_import_or_a_reason():
    catalog = _catalog()
    html = (WEB / "index.html").read_text(encoding="utf-8")
    pins = (ROOT / "tests" / "test_download_names.py").read_text(encoding="utf-8")
    page_ids = set()
    for kind in catalog["kinds"]:
        assert kind["route"] and kind["file"], kind["id"]
        blob = pins
        if kind["fileIn"]:
            blob = (ROOT / kind["fileIn"]).read_text(encoding="utf-8")
        assert kind["file"] in blob, kind["id"]
        assert kind["import"] or kind["why"], kind["id"]
        if not kind["page"]:
            continue
        page_ids.add(kind["id"])
        tag = html.split(f'data-kind="{kind["id"]}"', 1)
        assert len(tag) == 2, kind["id"]
        opener = tag[0].rsplit("<", 1)[-1] + tag[1].split(">", 1)[0]
        if kind["quotes"]:
            assert 'data-export-setup="true"' in opener, kind["id"]
            assert "data-export-url" not in opener, kind["id"]
    assert page_ids == set(re.findall(r'data-kind="([^"]+)"', html))

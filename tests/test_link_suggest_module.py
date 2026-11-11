"""[[ links offered under every lore box (web/link-suggest.js)."""
import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")

WORLD = {
    "summary": {"name_registry": {"records": [
        {"type": "cities", "canonical": "Toane"},
        {"type": "realms", "canonical": "Toatono"},
        {"type": "rivers", "canonical": "The Running Water of Toamotu"},
        {"type": "cities", "generated": "Nattoheimr"},
    ]}},
    "lore": {"realms": [{"name": "Toatono"}], "cultures": [{"name": "The Nattish"}],
             "religions": [{"name": "Faith question for Toatono"}, {"name": "The Ebb"}]},
}


def _run(script):
    source = textwrap.dedent(f"""
        const links = require({json.dumps((WEB / 'link-suggest.js').as_posix())});
        const world = {json.dumps(WORLD)};
        process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """)
    process = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if process.returncode:
        raise AssertionError(process.stderr.strip() or "node failed")
    return json.loads(process.stdout)


def test_only_an_open_link_before_the_caret_asks_for_names():
    out = _run("""
        return [links.query('salt with [[Toa', 15), links.query('salt with [[Toa]] and', 21),
                links.query('[[', 2), links.query('no link here', 12),
                links.query('[[Toa', 3)];
    """)
    assert out == ["Toa", None, "", None, "T"]


def test_realms_and_peoples_come_before_towns_and_word_starts_count():
    out = _run("""
        const names = links.worldNames(world);
        return { all: names.map(row => row.name),
                 toa: links.matches(names, 'toa').map(row => row.name),
                 nat: links.matches(names, 'nat').map(row => row.name) };
    """)
    # Each name once; an unnamed faith question is not a name to link.
    assert out["all"] == ["Toane", "Toatono", "The Running Water of Toamotu", "Nattoheimr",
                          "The Nattish", "The Ebb"]
    assert out["toa"] == ["Toatono", "Toane", "The Running Water of Toamotu"]
    assert out["nat"] == ["Nattoheimr", "The Nattish"]


def test_a_chosen_name_finishes_the_link_and_reuses_a_typed_close():
    out = _run("""
        return [links.complete('salt with [[Toa and more', 15, 'Toatono'),
                links.complete('salt with [[Toa]] and more', 15, 'Toatono')];
    """)
    assert out[0] == {"value": "salt with [[Toatono]] and more", "caret": 21}
    assert out[1] == {"value": "salt with [[Toatono]] and more", "caret": 21}

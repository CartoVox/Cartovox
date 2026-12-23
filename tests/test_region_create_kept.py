"""Create › a disc or region keeps the planet it searched between visits
(web/region-create.js keptSheet / keepSheet): a reload, or a trip to the
other shape, searches the kept globe again rather than building another
hidden one."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _run(script):
    source = f"""
      const api = require({json.dumps(str(ROOT / 'web' / 'region-create.js'))});
      process.stdout.write(JSON.stringify((() => {{ {script} }})()));
    """
    out = subprocess.run([NODE, "-e", source], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_a_disc_and_a_region_each_keep_their_own_planet_and_step():
    result = _run("""
      const now = 1_000_000_000;
      let sheets = api.keepSheet({}, 'disc', { worldId: 'disc-a', key: '["k"]', at: now, step: 'build', chosen: 0, seed: 77 });
      sheets = api.keepSheet(sheets, 'region', { worldId: 'host-b', key: '["r"]', at: now, step: 'describe' });
      // Stored as JSON and read back, as localStorage holds it.
      sheets = JSON.parse(JSON.stringify(sheets));
      return {
        disc: api.keptSheet(sheets, 'disc', now + 1000),
        region: api.keptSheet(sheets, 'region', now + 1000),
        none: api.keptSheet(sheets, 'flat', now),
        forgotten: api.keptSheet(api.keepSheet(sheets, 'disc', null), 'disc', now),
        regionAfter: api.keptSheet(api.keepSheet(sheets, 'disc', null), 'region', now),
      };
    """)
    assert result["disc"] == {"worldId": "disc-a", "key": '["k"]', "at": 1_000_000_000,
                              "seed": 77, "step": "build", "chosen": 0}
    # A step with nothing to show again opens on the planet's candidates.
    assert result["region"]["worldId"] == "host-b" and result["region"]["step"] == "candidates"
    assert result["region"]["chosen"] is None
    assert result["none"] is None and result["forgotten"] is None
    assert result["regionAfter"]["worldId"] == "host-b"


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_a_planet_older_than_the_server_keeps_one_or_malformed_is_not_looked_for():
    result = _run("""
      const now = 1_000_000_000;
      const sheets = api.keepSheet({}, 'disc', { worldId: 'disc-a', key: 'k', at: now });
      return {
        fresh: Boolean(api.keptSheet(sheets, 'disc', now + api.HOST_KEPT_MS - 1)),
        stale: api.keptSheet(sheets, 'disc', now + api.HOST_KEPT_MS + 1),
        junk: [api.keptSheet(null, 'disc'), api.keptSheet({ disc: 'x' }, 'disc'),
               api.keptSheet({ disc: { worldId: 3, key: 'k', at: now } }, 'disc', now),
               api.keptSheet({ disc: { worldId: 'w', key: 'k' } }, 'disc', now)],
        cleaned: api.keepSheet([1, 2], 'disc', null),
      };
    """)
    assert result["fresh"] is True and result["stale"] is None
    assert result["junk"] == [None, None, None, None]
    assert result["cleaned"] == {}


def test_the_sheet_searches_a_kept_planet_again_and_forgets_it_once_built():
    source = (ROOT / "web" / "region-create.js").read_text(encoding="utf-8")
    revive = source[source.index("async function revive()"):source.index("function restore()")]
    # The kept planet is searched, never built: no host is asked for.
    assert "search(inputs(), { quiet: true })" in revive
    assert "/api/region-world/host" not in revive
    # Its Build step shows the detail and the estimate once the plan is read.
    read_plan = source[source.index("async function readPlan()"):source.index("let appliedWords")]
    assert "if (chosen) renderBuildFacts();" in read_plan
    # Kept in the sheet's own remembered choices, cleared when it becomes a world.
    assert "rolled, sheets: keepShown()" in source
    built = source[source.index("// A finished region world starts this sheet afresh"):]
    assert built.index("remember();") < built.index("reloadWorld")


GERMAN = {
    "{time} · {disk} on disk · {memory} memory": "{time} · {disk} auf dem Datenträger · {memory} Arbeitsspeicher",
    "about {count} min": "etwa {count} min",
}


def _level_estimate(table):
    script = f"""
      const table = {json.dumps(table)};
      globalThis.AtlasInterfaceLanguage = {{ t: (key, values = {{}}) =>
        (table[key] || key).replace(/{{(\\w+)}}/g, (_, name) => String(values[name] ?? '')) }};
      const api = require({json.dumps(str(ROOT / 'web' / 'region-create.js'))});
      const level = {{ total_seconds: 120, estimate: {{ disk_bytes: 298 * 1024 ** 2, peak_bytes: 10.4 * 1024 ** 3 }} }};
      process.stdout.write(JSON.stringify(api.levelModel(level).estimate));
    """
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required")
def test_a_level_cards_long_fact_breaks_between_words_not_inside_one():
    assert "298 MB on disk" in _level_estimate({})
    german = _level_estimate(GERMAN)
    # Held whole, the German fact was wider than the card and broke inside
    # "Datenträ / ger"; now only the number keeps to its unit.
    assert "298 MB auf dem Datenträger" in german
    assert "GB Arbeitsspeicher" in german

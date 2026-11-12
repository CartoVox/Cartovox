"""The codex's Trade page names each realm's coins, not only the author's currency line."""
import json

from world.codex import _realm_coins, _write_trade


def test_the_trade_page_lists_each_realms_coins_by_name(tmp_path):
    coins = [{"realm": "Westreach", "coins": [
        {"name": "Aurel", "metal": "gold", "of_next": 20, "next": "Sil"},
        {"name": "Sil", "metal": "silver", "of_next": 12, "next": "Cop"},
        {"name": "Cop", "metal": "copper", "of_next": None, "next": None}]}]
    _write_trade(str(tmp_path), "Test", {"currency_system": "Salt and silver by weight",
                                         "field_status": {"currency_system": "author"}}, [], coins=coins)
    page = (tmp_path / "Trade_and_Economy.md").read_text(encoding="utf-8")
    assert "**Currency**: Salt and silver by weight" in page
    assert "- **Westreach**: Aurel (gold, 20 Sil) · Sil (silver, 12 Cop) · Cop (copper)" in page
    _write_trade(str(tmp_path), "Test", {}, [], coins=[])
    assert "**Coins**" not in (tmp_path / "Trade_and_Economy.md").read_text(encoding="utf-8")


def test_the_detailed_realms_are_given_their_coins(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world = build_professionalization_world(tmp_path)
    lore = json.loads((world / "world_lore.json").read_text())
    summary = json.loads((world / "world_summary.json").read_text())
    rows = _realm_coins(str(world), lore, summary, lore["realms"])
    assert [row["realm"] for row in rows] == ["Westreach", "Eastmark"]
    assert all(len(row["coins"]) >= 3 and row["coins"][-1]["next"] is None for row in rows)
    assert rows[0]["coins"][0]["of_next"] and rows[0]["coins"][0]["next"] == rows[0]["coins"][1]["name"]


def test_the_compendium_trade_page_names_each_realms_coins_as_the_vault_does():
    """web/codex-content.js reads GET coinage once for the saved world and
    draws the coins when they arrive."""
    import shutil
    import subprocess
    import textwrap
    from pathlib import Path
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to exercise browser modules")
    module = (Path(__file__).resolve().parents[1] / "web/codex-content.js").as_posix()
    source = textwrap.dedent(f"""
        const content = require({json.dumps(module)});
        const asked = [];
        const realms = [{{realm: {{name: 'Westreach'}}, coins: [
          {{name: 'Aurel', metal: 'gold', of_next: 20}}, {{name: 'Sil', metal: 'silver', of_next: 12}},
          {{name: 'Cop', metal: 'copper', of_next: null}}]}}];
        const state = {{activeWorldId: 'w', activeWorldData: {{}}, activeCodexView: 'trade'}};
        let drawn = 0;
        const controller = content.create({{document: {{}}, state, renderActiveCodexView: () => {{ drawn += 1; }},
          fetch: async url => {{ asked.push(url); return {{ok: true, json: async () => ({{realms}})}}; }}}});
        const before = controller.trade({{}});
        setTimeout(() => {{
          const after = controller.trade({{}});
          controller.trade({{}});
          process.stdout.write(JSON.stringify({{before, after, asked, drawn}}));
        }}, 20);
    """)
    result = subprocess.run([node, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert "Coins" not in out["before"] and out["drawn"] == 1
    assert "<li><strong>Westreach</strong>: Aurel (gold, 20 Sil) · Sil (silver, 12 Cop) · Cop (copper)</li>" in out["after"]
    # Read once for the saved world, however often the page is drawn.
    assert out["asked"] == ["/api/worlds/w/coinage?limit=24"]

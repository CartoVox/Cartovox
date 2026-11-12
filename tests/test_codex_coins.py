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

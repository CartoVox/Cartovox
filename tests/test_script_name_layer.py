"""Town names in their tongue's script as a World map lettering layer."""
from pathlib import Path

from world.lore_map import CATEGORIES, _script_names

ROOT = Path(__file__).resolve().parents[1]


def _summary():
    return {"names": {"tongues": {"aeloria": {"label": "Aelorian"}},
                      "etymology": {"cities": {"C1": {"lang": "aeloria"}, "t4": {"lang": "aeloria"},
                                               "t9": {"lang": "nobody"}}}}}


def test_each_named_town_is_written_in_its_tongue_and_the_hand_is_sent_once(tmp_path):
    features = [
        {"id": "C1", "name": "Celebion", "category": "capitals", "lat": 10.0, "lon": 20.0},
        {"id": "t4", "name": "Oren Dor", "category": "settlements", "lat": 11.0, "lon": 21.0},
        {"id": "t9", "name": "Elsewhere", "category": "settlements", "lat": 12.0, "lon": 22.0},
        {"id": "P1", "name": "The Spire", "category": "wonders", "lat": 13.0, "lon": 23.0},
    ]
    rows, hands = _script_names(str(tmp_path), _summary(), features)
    assert [row["id"] for row in rows] == ["script:C1", "script:t4"]
    assert all(row["category"] == "script_names" for row in rows)
    hand = hands["aeloria"]
    signs = rows[1]["script"]["signs"]
    # A gap between the two words, every other unit a sign of the hand.
    assert "" in signs and all(unit in hand["signs"] for unit in signs if unit)
    assert all(hand["signs"][unit]["d"].startswith("M") for unit in signs if unit)
    assert rows[0]["summary"] == "Celebion, written in Aelorian"
    # The same names always write the same way.
    again, _ = _script_names(str(tmp_path), _summary(), features)
    assert again == rows
    layer = next(row for row in CATEGORIES if row["id"] == "script_names")
    assert layer["default"] is False


def test_the_overlay_draws_a_script_name_from_the_hand():
    source = (ROOT / "web" / "world-exploration.js").read_text(encoding="utf-8")
    assert "if (feature.category === 'script_names') return scriptName(" in source
    css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    assert ".lore-script-signs {" in css

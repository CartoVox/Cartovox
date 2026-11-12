"""Advanced settings help speaks the interface language (world/ui_text.py).

Each sentence the settings sheet shows -- a setting's name, hover line and
definition, its unit, cost, warnings, the systems it reaches and why it
works with others, the group headings and questions -- leaves
world/setting_help.py as a ``Text``: the English every caller reads,
remembering its message. The settings-help route attaches the sidecars the
sheet says them from (web/advanced-settings.js sayAll), so every message it
can send must be a catalogue message, and each must say the English beside
it.
"""
import csv
from pathlib import Path

from world import setting_help
from world.ui_text import Text, english, keys, sidecars

ROOT = Path(__file__).resolve().parents[1]


def catalog():
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        return {row[0] for row in csv.reader(source, delimiter="\t") if row}


def _said(tree, found):
    if isinstance(tree, dict):
        for name, message in (tree.get("i18n") or {}).items():
            # A list of sentences carries a message per sentence (or None).
            pairs = (zip(message, tree[name]) if isinstance(message, list)
                     else [(message, tree[name])])
            for said, written in pairs:
                if said is None:
                    continue
                assert english(said) == written, name
                found |= keys(said)
        for item in tree.values():
            _said(item, found)
    elif isinstance(tree, list):
        for item in tree:
            _said(item, found)
    return found


def test_every_settings_help_message_is_a_catalog_message():
    found = _said(sidecars(setting_help.describe()), set())
    # A gate switched off names the settings it silences.
    off = {gate: False for gate in setting_help.GATES}
    for field in setting_help.CONFIG.__dataclass_fields__:
        for row in setting_help.warnings_for(field, off):
            found |= keys(sidecars({"text": row["text"]}))
    assert len(found) > 900
    assert sorted(found - catalog()) == []


def test_the_sheet_reads_the_same_english():
    payload = setting_help.describe()
    field = next(row for group in payload["groups"] for row in group["fields"]
                 if row["field"] == "n_plates")
    # The same strings, each remembering its message.
    assert isinstance(field["label"], Text) and isinstance(field["hint"], Text)
    assert field["hint"] == setting_help.HINTS["n_plates"]
    gate = next(iter(setting_help.GATES))
    count = len(setting_help.GATES[gate])
    text = next(row["text"] for row in setting_help.warnings_for(gate) if row["kind"] == "gate")
    assert text == (f"Turning this off makes {count} other setting"
                    f"{'' if count == 1 else 's'} do nothing.")

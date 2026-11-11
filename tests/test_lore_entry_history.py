"""Earlier versions of one described entry, read back from the world's revisions."""
import json

import pytest

from world.lore_entry_history import entry_history, entry_path
from world.manifest import record_revision


def _save(world, overrides):
    (world / "lore_overrides.json").write_text(json.dumps(overrides))
    record_revision(str(world), kind="canon_edit", label="Lore and canon edit")


def test_each_distinct_version_of_an_entry_is_listed_newest_first(tmp_path):
    (tmp_path / "world_config.json").write_text("{}")
    _save(tmp_path, {})
    _save(tmp_path, {"religions": {"religion_1": {"commandment": "Pay the ebb"}}})
    # A save elsewhere leaves this faith's words as they were.
    _save(tmp_path, {"religions": {"religion_1": {"commandment": "Pay the ebb"}},
                     "realms": {"realm_2": {"motto": "Salt"}}})
    _save(tmp_path, {"religions": {"religion_1": {"commandment": "Pay the ebb and no more"}},
                     "realms": {"realm_2": {"motto": "Salt"}}})

    history = entry_history(str(tmp_path), "religions", "religion_1")
    values = [row["value"] for row in history["versions"]]
    assert values == [{"commandment": "Pay the ebb and no more"}, {"commandment": "Pay the ebb"}, None]
    assert [row["current"] for row in history["versions"]] == [True, False, False]
    assert history["current"] == {"commandment": "Pay the ebb and no more"}


def test_eras_and_trade_are_read_where_the_canon_engine_keeps_them():
    assert entry_path("eras", "The Long Peace") == ("timeline", "eras", "The Long Peace")
    assert entry_path("trade", "") == ("trade",)
    with pytest.raises(ValueError):
        entry_path("renames", "realm_1")
    with pytest.raises(ValueError):
        entry_path("realms", "")


def test_a_world_without_revisions_has_only_its_current_words(tmp_path):
    (tmp_path / "lore_overrides.json").write_text(json.dumps({"realms": {"realm_1": {"motto": "Iron"}}}))
    history = entry_history(str(tmp_path), "realms", "realm_1")
    assert history["current"] == {"motto": "Iron"}
    assert history["versions"] == []

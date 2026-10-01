"""The author's continuity log survives every vault rebuild.

The Series Bible once told the author to "record every canon decision here",
but the Bible is a generated page and ``build_codex_vault`` deletes
``codex/_generated`` on every rename. The log now lives beside that folder and
is written once.
"""

from pathlib import Path

from world.codex import CONTINUITY_LOG, build_codex_vault


def _lore() -> dict:
    return {
        "schema_version": 3,
        "world_name": "Logworld",
        "cultures": [],
        "realms": [],
        "religions": [],
        "trade": {"resources": [], "routes": [], "currency_system": None},
        "timeline": [],
        "story_hooks": [],
        "places_of_power": [],
        "author_questions": [],
        "interpretation_alternatives": [],
    }


def _stats() -> dict:
    return {
        "planet": {},
        "names": {"tongues": {}},
        "landmasses": [],
        "cradles": [],
        "secondary_centres": [],
        "mountain_ranges": [],
        "rivers": [],
        "water_bodies": [],
    }


def test_the_continuity_log_is_outside_the_generated_namespace(tmp_path: Path):
    build_codex_vault(str(tmp_path), _lore(), _stats())
    codex = tmp_path / "codex"
    log = codex / f"{CONTINUITY_LOG}.md"
    assert log.is_file()
    assert not (codex / "_generated" / f"{CONTINUITY_LOG}.md").exists()
    assert "## Continuity log" in log.read_text(encoding="utf-8")


def test_a_rebuild_keeps_what_the_author_wrote_in_the_log(tmp_path: Path):
    build_codex_vault(str(tmp_path), _lore(), _stats())
    log = tmp_path / "codex" / f"{CONTINUITY_LOG}.md"
    written = "# Continuity Log\n\n- 2026-10-01: the ford is impassable in spring.\n"
    log.write_text(written, encoding="utf-8")

    build_codex_vault(str(tmp_path), _lore(), _stats())

    assert log.read_text(encoding="utf-8") == written


def test_no_generated_page_asks_the_author_to_write_into_it(tmp_path: Path):
    build_codex_vault(str(tmp_path), _lore(), _stats())
    generated = tmp_path / "codex" / "_generated"
    for page in generated.rglob("*.md"):
        text = page.read_text(encoding="utf-8")
        assert "Record every canon decision here" not in text, page
        assert "[[Novel_Series_Bible]] and `lore_overrides.json`" not in text, page
    bible = (generated / "Novel_Series_Bible.md").read_text(encoding="utf-8")
    assert f"[[{CONTINUITY_LOG}]]" in bible

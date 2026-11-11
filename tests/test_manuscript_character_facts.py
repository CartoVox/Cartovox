"""Character facts across a series, on a Dramatis personae page, and in
Checks when a scene gives a fact a value that does not hold there."""

from __future__ import annotations

import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, export_book, set_book_style, update_manuscript
from world.manuscript.base import ManuscriptError
from world.manuscript.fact_checks import fact_issues
from world.manuscript.omnibus import export_omnibus
from world.manuscript.planning import dramatis_text, facts_at_end, series_facts

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _world(tmp_path: Path) -> str:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    for book, chapters in (("First", ("Dawn", "Crowning")), ("Second", ("Exile", "Return"))):
        create_book(str(world), book)
        for title in chapters:
            create_chapter(str(world), book, title, markdown=f"{title} came.\n")
    _run(str(world), "First", character_facts=[
        {"character": "Ilse Varn", "fact": "Age", "value": "17", "from": "Dawn"},
        {"character": "Ilse Varn", "fact": "Title", "value": "Queen", "from": "Crowning"},
        {"character": "Bram", "fact": "Allegiance", "value": "The Crown", "from": "Dawn"}])
    return str(world)


def _run(world: str, book: str, **planning) -> dict:
    return update_manuscript(world, {"book": book, "action": "set_planning", "planning": planning})["book"]


def test_a_later_book_opens_with_the_facts_the_earlier_one_ends_with(tmp_path):
    world = _world(tmp_path)
    second = _run(world, "Second", series_follows="First", character_facts=[
        {"character": "Ilse Varn", "fact": "Title", "value": "", "from": "Exile"}])
    assert {(row["character"], row["fact"], row["value"], row["book"]) for row in second["series_facts"]} == {
        ("Ilse Varn", "Age", "17", "First"), ("Ilse Varn", "Title", "Queen", "First"),
        ("Bram", "Allegiance", "The Crown", "First")}
    from world.manuscript.storage import _load_manifest
    manifest = _load_manifest(str(Path(world) / "codex" / "novels" / "Second"))
    # The exile clears her title; her age carries on from the first book.
    assert facts_at_end(manifest, second["series_facts"]) == [
        {"character": "Ilse Varn", "fact": "Age", "value": "17"},
        {"character": "Bram", "fact": "Allegiance", "value": "The Crown"}]
    with pytest.raises(ManuscriptError):
        _run(world, "First", series_follows="Second")
    with pytest.raises(ManuscriptError):
        _run(world, "Second", series_follows="Second")
    with pytest.raises(ManuscriptError):
        _run(world, "Second", series_follows="Nowhere")
    # A renamed book is still the one the next book follows.
    renamed = update_manuscript(world, {"action": "rename_book", "book": "First", "title": "Opening"})
    assert renamed
    listing = update_manuscript(world, {"book": "Second", "action": "set_planning",
                                        "planning": {"scene_fields": []}})["book"]
    assert listing["series_follows"] == "Opening" and listing["series_facts"]
    # The earlier book's manifest is remembered, and read again once it changes.
    changed = update_manuscript(world, {"book": "Opening", "action": "set_planning", "planning": {"character_facts": [
        {"character": "Bram", "fact": "Allegiance", "value": "The Rebels", "from": "Dawn"}]}})
    second = next(row for row in changed["manuscript"]["books"] if row["id"] == "Second")
    assert [(row["character"], row["value"]) for row in second["series_facts"]] == [("Bram", "The Rebels")]


def test_series_reading_stops_at_a_loop_or_a_missing_book():
    books = {"a": {"title": "A", "series_follows": "b", "chapters": [{"file": "x"}],
                   "character_facts": [{"character": "C", "fact": "F", "value": "1", "from": "x"}]},
             "b": {"title": "B", "series_follows": "a", "chapters": [], "character_facts": []}}
    rows = series_facts({"series_follows": "a"}, books.get, "self")
    assert rows == [{"character": "C", "fact": "F", "value": "1", "book": "A"}]
    assert series_facts({"series_follows": "gone"}, books.get) == []


def test_the_dramatis_personae_page_prints_the_cast_as_the_book_ends(tmp_path):
    world = _world(tmp_path)
    assert dramatis_text([{"character": "b", "fact": "Z", "value": "1"}, {"character": "A", "fact": "Y", "value": "2"}]) \
        == "**A**\nY: 2\n\n**b**\nZ: 1"
    markdown = Path(export_book(world, "First", "markdown")["path"]).read_text(encoding="utf-8")
    assert "Dramatis personae" not in markdown
    set_book_style(world, "First", {"dramatis_personae": True, "acknowledgements": "Thanks."})
    markdown = Path(export_book(world, "First", "markdown")["path"]).read_text(encoding="utf-8")
    cast = markdown.index("## Dramatis personae")
    assert cast < markdown.index("## Acknowledgements")
    assert "**Ilse Varn**\nAge: 17 · Title: Queen" in markdown and "**Bram**\nAllegiance: The Crown" in markdown
    with zipfile.ZipFile(export_book(world, "First", "epub")["path"]) as bundle:
        assert "Dramatis personae" in bundle.read("OEBPS/dramatis.xhtml").decode("utf-8")
    with zipfile.ZipFile(export_book(world, "First", "docx")["path"]) as bundle:
        document = bundle.read("word/document.xml").decode("utf-8")
    assert "Dramatis personae" in document and "<w:b/>" in document
    # An omnibus reads its books as one series in the chosen order.
    _run(world, "Second", character_facts=[{"character": "Ilse Varn", "fact": "Age", "value": "19", "from": "Exile"}])
    text = Path(export_omnibus(world, ["First", "Second"], "markdown", "Saga")["path"]).read_text(encoding="utf-8")
    assert "Age: 19 · Title: Queen" in text


def test_checks_find_a_title_used_before_it_holds_and_after_it_changes():
    manifest = {"chapters": [{"file": "Dawn", "title": "Dawn"}, {"file": "Crowning", "title": "Crowning"},
                             {"file": "Exile", "title": "Exile"}],
                "character_facts": [
                    {"character": "Ilse Varn", "fact": "Title", "value": "Princess", "from": "Dawn"},
                    {"character": "Ilse Varn", "fact": "Title", "value": "Queen", "from": "Crowning"},
                    {"character": "Ilse Varn", "fact": "Age", "value": "18", "from": "Crowning"}]}

    def found(chapter, text):
        return fact_issues(manifest, chapter, [{"id": "open", "text": text}], {"open": "Scene 1"})

    early = found("Dawn", "Queen Ilse rode out. Later the princess slept.")
    assert [(row["kind"], row["quote"], row["confidence"]) for row in early] == [("fact", "Queen", "high")]
    assert "only from “Crowning”" in early[0]["message"] and "here it is Princess" in early[0]["message"]
    late = found("Exile", "Princess Ilse was gone. Ilse, now eighteen, wept.")
    assert [row["quote"] for row in late] == ["Princess"]
    assert "has changed since" in late[0]["message"]
    age = found("Dawn", "Ilse turned 18 that winter.")
    assert [(row["quote"], row["confidence"]) for row in age] == [("18", "low")]
    # The right value, a value far from the name, or another sentence: quiet.
    assert found("Crowning", "Queen Ilse, eighteen, took the throne.") == []
    assert found("Dawn", "Ilse waited. The queen of the south had eighteen ships.") == []
    assert fact_issues({"chapters": manifest["chapters"]}, "Dawn", [{"id": "open", "text": "Queen Ilse"}], {}) == []


def test_checks_read_number_words_in_the_book_language():
    from world.manuscript.fact_checks import _number_words, prose_language
    chapters = [{"file": "Dawn", "title": "Dawn"}, {"file": "Crowning", "title": "Crowning"}]
    facts = [{"character": "Ilse", "fact": "Age", "value": "17", "from": "Dawn"},
             {"character": "Ilse", "fact": "Age", "value": "21", "from": "Crowning"}]

    def found(style, text):
        manifest = {"chapters": chapters, "character_facts": facts, "style": style}
        return [row["quote"] for row in fact_issues(manifest, "Dawn", [{"id": "open", "text": text}], {})]

    assert found({"language": "de"}, "Ilse, einundzwanzig, lachte.") == ["einundzwanzig"]
    assert found({"language": "fr"}, "Ilse, vingt et un ans, riait.") == ["vingt et un"]
    assert found({"language": "pl"}, "Ilse, dwadzieścia jeden lat, śmiała się.") == ["dwadzieścia jeden"]
    # Following the app's language, a chapter's commonest words tell which.
    assert found({}, "Ilse war einundzwanzig, und sie war nicht die Königin.") == ["einundzwanzig"]
    assert found({}, "Ilse was twenty-one and the queen.") == ["twenty-one"]
    assert found({"language": "es"}, "Ilse, veintiuno, y la reina.") == ["veintiuno"]
    assert _number_words("91", ("fr",))[1:] == ["quatre-vingt-onze"]
    # "One" never matches the language's article.
    assert "un" not in _number_words("1", ("fr",)) and "ein" not in _number_words("1", ("de",))
    assert prose_language({"language": "pt"}, ["the and of"]) == "pt"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_world_panel_and_read_view_carry_the_series_facts():
    book = {"chapters": [{"file": "One"}, {"file": "Two"}],
            "series_facts": [{"character": "Ilse", "fact": "Title", "value": "Queen", "book": "First"},
                             {"character": "Ilse", "fact": "Age", "value": "17", "book": "First"}],
            "character_facts": [{"id": "k1", "character": "Ilse", "fact": "Age", "value": "18", "from": "Two"}]}
    script = f"""
        const P = require({json.dumps((ROOT / 'web' / 'manuscript-planning.js').as_posix())});
        const book = {json.dumps(book)};
        console.log(JSON.stringify({{ one: P.factsAt(book, 'One').map(r => [r.fact, r.value, r.at, r.book || '']),
          cast: P.dramatisText(book) }}));
    """
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert sorted(out["one"]) == [["Age", "17", -1, "First"], ["Title", "Queen", -1, "First"]]
    assert out["cast"] == "**Ilse**\nAge: 18 · Title: Queen"

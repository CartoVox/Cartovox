"""A book's Glossary: the world pages its chapters link, once each, with
their kind and the opening of the page, as a back page in Read and every
export."""

from __future__ import annotations

import zipfile
from pathlib import Path

from studio_routes.world_read import dispatch_world_read_route
from world.manuscript import create_book, create_chapter, export_book, list_manuscript, set_book_style
from world.manuscript.glossary import _description
from world.manuscript.omnibus import export_omnibus

WORLD_ID = "world_glossary"


def _world(tmp_path: Path, **style) -> str:
    world = tmp_path / WORLD_ID
    generated = world / "codex" / "_generated"
    (generated / "cities").mkdir(parents=True)
    (generated / "realms").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    (world / "world_lore.json").write_text('{"realms": []}', encoding="utf-8")
    (generated / "cities" / "Salt_Gate.md").write_text(
        "---\ntype: city\n---\n# Salt Gate\n\n| Population | 4,000 |\n\n"
        "Salt Gate is a harbour town on the [[Varn|Varnish]] shore. It trades fish and salt. "
        "Its walls are older than the realm.\n", encoding="utf-8")
    (generated / "realms" / "Varn.md").write_text("# Varn\n\n## Facts\n- big\n", encoding="utf-8")
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="She reached [[Salt_Gate|the gate]] at dusk.\n")
    create_chapter(str(world), "Book", "Two", markdown="The [[Varn]] riders, back at [[Salt_Gate]]. See [[One]].\n")
    set_book_style(str(world), "Book", {"glossary": True, **style})
    return str(world)


def test_the_glossary_page_prints_in_every_export(tmp_path):
    world = _world(tmp_path, language="es")
    markdown = Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    page = markdown.split("## Glosario", 1)[1]
    assert page.index("**Salt Gate**") < page.index("**Varn**")
    assert "Ciudad. Salt Gate is a harbour town on the Varnish shore. It trades fish and salt." in page
    assert "**Varn**\nReino." in page and "**One**" not in page
    with zipfile.ZipFile(export_book(world, "Book", "docx")["path"]) as bundle:
        assert ">Glosario<" in bundle.read("word/document.xml").decode("utf-8")
    with zipfile.ZipFile(export_book(world, "Book", "epub")["path"]) as bundle:
        assert 'epub:type="glossary"' in bundle.read("OEBPS/glossary.xhtml").decode("utf-8")
    book_id = list_manuscript(world)["books"][0]["id"]
    omnibus = Path(export_omnibus(world, [book_id], "markdown", "Saga")["path"]).read_text(encoding="utf-8")
    assert "## Glosario" in omnibus and omnibus.count("**Salt Gate**") == 1


def test_a_book_without_the_page_prints_none_and_read_asks_the_server(tmp_path):
    world = _world(tmp_path)
    set_book_style(world, "Book", {"glossary": False})
    assert "Glossary" not in Path(export_book(world, "Book", "markdown")["path"]).read_text(encoding="utf-8")
    response = dispatch_world_read_route(f"/api/worlds/{WORLD_ID}/manuscript/glossary",
                                         query={"book": ["Book"], "lang": ["de"]}, worlds_root=str(tmp_path))
    assert response.status == 200
    assert [row["name"] for row in response.body["entries"]] == ["Salt Gate", "Varn"]
    assert response.body["text"].startswith("**Salt Gate**\nStadt. Salt Gate is")


def test_an_author_folder_page_goes_by_its_own_kind(tmp_path):
    world = Path(_world(tmp_path))
    (world / "codex" / "my_artifacts").mkdir()
    (world / "codex" / "my_artifacts" / "Brand.md").write_text(
        "---\ntags:\n  - gear\nkind:\n  - \"[[Relic]]\"\n---\n# Brand\n\nA sword that burns when its bearer lies.\n",
        encoding="utf-8")
    (world / "codex" / "my_artifacts" / "Ring.md").write_text(
        "---\ntype: heirloom\n---\n# Ring\n\nThe ring the queen pawned in the war.\n", encoding="utf-8")
    (world / "codex" / "my_artifacts" / "Cup.md").write_text(
        "# Cup\n\nA plain cup of horn that never empties.\n", encoding="utf-8")
    create_chapter(str(world), "Book", "Three", markdown="[[Brand]], [[Ring]] and [[Cup]].\n")
    response = dispatch_world_read_route(f"/api/worlds/{WORLD_ID}/manuscript/glossary",
                                         query={"book": ["Book"]}, worlds_root=str(tmp_path))
    kinds = {row["name"]: row["kind"] for row in response.body["entries"]}
    # The page's kind property, else its type; never the folder's name.
    assert kinds["Brand"] == "Relic" and kinds["Ring"] == "Heirloom" and kinds["Cup"] == ""
    assert kinds["Salt Gate"] == "City"
    assert "**Cup**\nA plain cup of horn that never empties." in response.body["text"]


def test_a_page_description_is_its_first_prose():
    long = "# X\n\nThe " + "very " * 80 + "long sentence.\n"
    assert _description(long).endswith("…") and len(_description(long)) <= 240
    assert _description("# X\n\n> quote\n\nShort.\n\nA real opening line here. And more.") == \
        "A real opening line here. And more."

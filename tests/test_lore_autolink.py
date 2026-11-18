"""Only unique, resolvable names in prose are proposed; no files are saved."""
import pytest

from professionalization_world import build_professionalization_world
from test_lore_import import imported, source
from world import lore_autolink as links


def names(*titles):
    return {title.casefold(): dict(name=title, title=title, id=title) for title in titles}


def test_longest_names_case_whitespace_boundaries_and_unicode_preserve_visible_prose():
    before = "Ada Lovelace met Ada in Éast Port. ADA crossed Éast\tPort; Éast Portal stayed. Cadaver."
    result = links.propose(before, names("Ada", "Ada Lovelace", "Éast Port"))
    assert result["text"] == ("[[Ada Lovelace]] met [[Ada]] in [[Éast Port]]. [[Ada|ADA]] crossed "
                              "[[Éast Port|Éast\tPort]]; Éast Portal stayed. Cadaver.")
    assert len(result["changes"]) == 5
    assert links.propose(result["text"], names("Ada", "Ada Lovelace", "Éast Port"))["changes"] == []


@pytest.mark.parametrize("protected", [
    "# Ada\n", "Ada\n===\n", "Ada\n---\n", "    Ada\n", "\tAda\n",
    "```python\nAda\n```\n", "~~~\nAda\n~~~\n", "> ```\nAda\n> ```\n",
    "`Ada`", "``Ada ` Ada``", "[[Ada]]", "[[Elsewhere|Ada]]", "![[Ada]]",
    "[Ada](https://example.test/Ada_(Ada))", "![Ada](Ada.png)", "[Ada][Ada]",
    "[Ada]", "[Ada]: /Ada\n", "https://example.test/Ada", "Ada@example.test",
    "<span>Ada</span>", "<!-- Ada\nAda -->", "\\Ada",
    "---\ntitle: Ada\n---\n", "[Ada", "`Ada",
])
def test_existing_markdown_constructs_are_byte_preserved(protected):
    assert links.propose(protected, names("Ada"))["text"] == protected


def test_prose_between_protected_spans_and_after_fences_is_linked():
    text = "# Ada\n\nAda **Ada** `Ada` and [Ada](https://x).\n```\nAda\n```\nAda\n"
    result = links.propose(text, names("Ada"))
    assert result["text"] == "# Ada\n\n[[Ada]] **[[Ada]]** `Ada` and [Ada](https://x).\n```\nAda\n```\n[[Ada]]\n"


def test_ambiguous_long_names_block_a_shorter_unique_name_and_self_links_are_left():
    choices = dict(names("Ada", "Grey", "North"), **{"grey blight": None})
    result = links.propose("Grey Blight and Grey. Ada saw North.", choices, exclude="Ada", title="North")
    assert result["text"] == "Grey Blight and [[Grey]]. Ada saw North."
    assert result["ambiguous"] == 1


def test_bounded_preview_can_be_repeated_without_nesting_links():
    result = links.propose("Ada " * 215, names("Ada"))
    assert len(result["changes"]) == 200 and result["limited"]
    again = links.propose(result["text"], names("Ada"))
    assert len(again["changes"]) == 15 and not again["limited"]


def test_proposals_never_grow_beyond_the_imported_page_save_limit():
    text = "x" * (512 * 1024 - 4) + " Ada"
    result = links.propose(text, names("Ada"))
    assert result["text"] == text and not result["changes"]
    assert result["limited"] and result["limit"] == "size"


def test_live_world_names_imported_aliases_and_duplicate_titles_are_compared_without_writes(tmp_path):
    world = build_professionalization_world(tmp_path)
    imported(world, [source("ports.csv", "title,body,aliases\nAshford,A harbour.,the Ford\nWatch,First.,\nWatch,Second.,\nWestreach,Conflicts with the realm.,\n")])
    # The geosites the names come from are kept in a derived cache on first read.
    def files():
        return {path.relative_to(world): path.read_bytes() for path in world.rglob("*")
                if path.is_file() and ".geosites-cache" not in path.parts}
    before = files()
    result = links.preview(world, "The Ford traded with Eastmark. Watch came from Westreach.")
    assert result["text"] == "[[the Ford|The Ford]] traded with [[Eastmark]]. Watch came from Westreach."
    assert result["ambiguous"] == 2
    assert files() == before
    assert next(row for row in result["changes"] if row["before"] == "The Ford")["target"] == "Ashford"


def test_damaged_import_refuses_automatic_linking(tmp_path):
    world = build_professionalization_world(tmp_path)
    batch = imported(world, [source("port.md", "# Port\nA place.")])
    path = world / "codex" / "Imported lore" / batch["id"] / ".import" / "report.json"
    assert path.is_file()
    path.write_text("damaged")
    with pytest.raises(ValueError):
        links.preview(world, "Port in Eastmark.")

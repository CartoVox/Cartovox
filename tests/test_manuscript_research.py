"""A book's research shelf: pictures, PDFs and clippings kept beside it,
linked like vault pages, brought in from Scrivener, and never exported."""
import base64
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, export_book, list_link_targets, list_manuscript
from world.manuscript.base import ManuscriptError
from world.manuscript.books import update_manuscript
from world.manuscript.research import MAX_CLIPPING_CHARS

ROOT = Path(__file__).resolve().parents[1]
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PDF = b"%PDF-1.4\n%fake\n"


def _book(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    create_book(str(world), "Novel")
    create_chapter(str(world), "Novel", "One", markdown="She read the [[Salt map]].\n")
    return world


def _do(world, **command):
    return update_manuscript(str(world), {"book": "Novel", **command})


def _data(raw):
    return "data:application/octet-stream;base64," + base64.b64encode(raw).decode()


def test_the_shelf_keeps_pictures_pdfs_and_clippings_by_title(tmp_path):
    world = _book(tmp_path)
    picture = _do(world, action="add_research", title="Salt map", name="scan.png", data=_data(PNG))["research"]
    assert picture == {**picture, "title": "Salt map", "kind": "image", "file": "Salt map.png",
                       "path": "codex/novels/Novel/research/Salt map.png", "bytes": len(PNG)}
    _do(world, action="add_research", name="Tide tables.pdf", data=_data(PDF))
    clip = _do(world, action="add_research", title="Salt map", text="  Salt is life.  ")["research"]
    # Two items never share a title; the clipping is Markdown.
    assert clip["file"] == "Salt map 2.md" and clip["kind"] == "text"
    assert (world / clip["path"]).read_text(encoding="utf-8") == "Salt is life.\n"
    book = list_manuscript(str(world))["books"][0]
    assert [(row["title"], row["kind"]) for row in book["research"]] == [
        ("Salt map", "image"), ("Salt map 2", "text"), ("Tide tables", "pdf")]
    # The shelf is no chapter: the book still has its one chapter.
    assert [row["file"] for row in book["chapters"]] == ["One"]

    renamed = _do(world, action="rename_research", file="Salt map 2.md", title="Salt notes")["research"]
    assert renamed["file"] == "Salt notes.md"
    _do(world, action="set_clipping", file="Salt notes.md", text="Salt is wealth.")
    assert (world / renamed["path"]).read_text(encoding="utf-8") == "Salt is wealth.\n"
    _do(world, action="delete_research", file="Tide tables.pdf")
    assert not (world / "codex/novels/Novel/research/Tide tables.pdf").exists()


@pytest.mark.parametrize("command, message", [
    ({"name": "fake.png", "data": _data(b"GIF89a....")}, "not the picture"),
    ({"name": "notes.docx", "data": _data(b"PK\x03\x04")}, "Add a picture"),
    ({"name": "big.pdf", "data": _data(b"%PDF-" + b"0" * (8 * 1024 * 1024))}, "at most 8 MiB"),
    ({"title": "Empty", "text": "   "}, "clipping first"),
    ({"title": "Long", "text": "x" * (MAX_CLIPPING_CHARS + 1)}, "at most"),
])
def test_the_shelf_refuses_what_it_cannot_keep(tmp_path, command, message):
    world = _book(tmp_path)
    with pytest.raises(ManuscriptError, match=message):
        _do(world, action="add_research", **command)
    with pytest.raises(KeyError):
        _do(world, action="delete_research", file="../manuscript.json")


def test_research_is_linked_like_a_page_and_left_out_of_exports(tmp_path):
    world = _book(tmp_path)
    _do(world, action="add_research", title="Salt map", name="scan.png", data=_data(PNG))
    _do(world, action="add_research", title="Harbour notes", text="Boats at dawn.")
    targets = {row["title"]: row for row in list_link_targets(str(world))["targets"]}
    assert targets["Salt map"] == {"title": "Salt map", "path": "codex/novels/Novel/research/Salt map.png",
                                   "kind": "research", "label": "Research"}
    assert targets["Harbour notes"]["kind"] == "research"
    for fmt in ("markdown", "html"):
        exported = Path(export_book(str(world), "Novel", fmt)["path"]).read_text(encoding="utf-8")
        assert "Boats at dawn" not in exported and "She read the" in exported


def test_a_scrivener_project_brings_its_research_folder(tmp_path):
    from tests.test_scrivener_import import _data_url, _item, _post, _rtf, _zip
    binder = ('<ScrivenerProject Version="2.0"><Binder>'
              + _item("D", "DraftFolder", "Manuscript", [_item("C1", "Text", "Opening")])
              + _item("R", "ResearchFolder", "Research", [
                  _item("R1", "Text", "Notes on salt"), _item("R2", "Image", "Harbour sketch"),
                  _item("R3", "PDF", "Old charter"), _item("R4", "WebArchive", "A web page")])
              + "</Binder></ScrivenerProject>").encode()
    files = {"Salt.scrivx": binder, "Files/Data/C1/content.rtf": _rtf("It began at the coast."),
             "Files/Data/R1/content.rtf": _rtf("Salt was money."), "Files/Data/R2/content.png": PNG,
             "Files/Data/R3/content.pdf": PDF, "Files/Data/R4/content.webarchive": b"bplist"}
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    response = _post(world, filename="Salt.scriv.zip", data_url=_data_url(_zip(files, folder="Salt.scriv")),
                     create_book=True, book_title="Salt")
    assert response.status == 201, response.body
    assert response.body["research"] == {"added": 3, "skipped": 0}
    book = next(b for b in list_manuscript(str(world))["books"] if b["id"] == "Salt")
    assert [(row["title"], row["kind"]) for row in book["research"]] == [
        ("Harbour sketch", "image"), ("Notes on salt", "text"), ("Old charter", "pdf")]
    assert "Salt was money" in (world / "codex/novels/Salt/research/Notes on salt.md").read_text(encoding="utf-8")
    assert [row["file"] for row in book["chapters"]] == ["Opening"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_link_finds_its_shelf_item_by_title_or_path():
    script = r"""
const r = require('./web/manuscript-research.js');
const book = {research: [{title: 'Salt map', file: 'Salt map.png', path: 'codex/novels/N/research/Salt map.png'}]};
process.stdout.write(JSON.stringify([r.findItem(book, 'salt map')?.file, r.findItem(book, 'Salt map.png')?.file,
  r.findItem(book, 'codex/novels/N/research/Salt map.png')?.file, r.findItem(book, 'Other')]));
"""
    out = json.loads(subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True,
                                    check=True).stdout)
    assert out == ["Salt map.png", "Salt map.png", "Salt map.png", None]


def test_device_named_research_can_move_between_platforms(tmp_path):
    world = _book(tmp_path)
    first = _do(world, action="add_research", title="NUL", text="First")["research"]
    second = _do(world, action="add_research", title="NUL_", text="Second")["research"]
    assert [first["file"], second["file"]] == ["NUL_.md", "NUL_ 2.md"]
    renamed = _do(world, action="rename_research", file=first["file"], title="COM1")["research"]
    assert renamed["file"] == "COM1_.md"

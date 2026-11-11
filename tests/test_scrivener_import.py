"""A Scrivener project (.scriv) imports from its binder, not from guesses.

A tester chose their actual Scrivener project and CartoVox refused it: the
import took only files Scrivener exports. These build small projects in both
on-disk layouts and import them the three ways they can arrive.
"""

import base64
import io
import json
import zipfile
from pathlib import Path

import pytest

from world.manuscript import list_manuscript
from world.writing_interchange import prepare_writing_file


def _rtf(*paragraphs: str) -> bytes:
    body = "\\par\n".join(paragraphs)
    return ("{\\rtf1\\ansi\\ansicpg1252\\cocoartf2761\n"
            "{\\fonttbl\\f0\\fnil\\fcharset0 Palatino-Roman;}\n"
            "{\\colortbl;\\red255\\green255\\blue255;}\n"
            "\\pard\\tx360\\fi360\\sl264\\slmult1\\pardirnatural\\partightenfactor0\n"
            "\\f0\\fs26 \\cf0 " + body + "}").encode("latin-1")


def _item(key, kind, title, children=(), include=True, legacy=False):
    ident = f'ID="{key}"' if legacy else f'UUID="{key}"'
    meta = f"<MetaData><IncludeInCompile>{'Yes' if include else 'No'}</IncludeInCompile></MetaData>"
    kids = f"<Children>{''.join(children)}</Children>" if children else ""
    return f'<BinderItem {ident} Type="{kind}"><Title>{title}</Title>{meta}{kids}</BinderItem>'


def _scrivener3_project():
    """Manuscript > Part One > two chapters of scenes, plus a loose chapter."""
    binder = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ScrivenerProject Version="2.0" Creator="SCRMAC-3.3">'
        "<Binder>"
        + _item("D", "DraftFolder", "Manuscript", [
            _item("P1", "Folder", "Part One", [
                _item("C1", "Folder", "The Salt Road", [
                    _item("S1", "Text", "Arrival"),
                    _item("S2", "Text", "Night market"),
                    _item("SX", "Text", "Cut scene", include=False),
                ]),
                _item("C2", "Folder", "Chapter", [
                    _item("S3", "Text", ""),
                ]),
            ]),
            _item("C3", "Text", "Epilogue"),
        ])
        + _item("R", "ResearchFolder", "Research", [_item("R1", "Text", "Notes on salt")])
        + _item("T", "TrashFolder", "Trash", [_item("T1", "Text", "Old opening")])
        + "</Binder></ScrivenerProject>").encode("utf-8")
    data = "Files/Data"
    return {
        "Salt Roads.scrivx": binder,
        f"{data}/S1/content.rtf": _rtf("The caravan came in at dusk.", "Mara counted the {\\i camels}."),
        f"{data}/S1/synopsis.txt": b"Mara reaches the coast.",
        f"{data}/S2/content.rtf": _rtf(
            "Lanterns everywhere.{\\Scrv_annot \\color={0,0,1} \\text=check this \\end_Scrv_annot}"),
        f"{data}/SX/content.rtf": _rtf("This scene was cut."),
        f"{data}/S3/content.rtf": _rtf("The second chapter begins."),
        f"{data}/C1/synopsis.txt": b"The arrival at Saltmere.",
        f"{data}/C1/notes.rtf": _rtf("Remember the tide tables."),
        f"{data}/C3/content.rtf": _rtf("Years later, the road was quiet."),
        f"{data}/R1/content.rtf": _rtf("Research is not the book."),
        f"{data}/T1/content.rtf": _rtf("Trash is not the book."),
        # Never read: media and search indexes ride along in real projects.
        "Files/search.indexes": b"\x00" * 64,
        f"{data}/S1/content.comments": b"<Comments/>",
    }


def _zip(files, folder="Salt Roads.scriv"):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for path, data in files.items():
            archive.writestr(f"{folder}/{path}" if folder else path, data)
    return stream.getvalue()


def _world(tmp_path: Path) -> Path:
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    return world


def _post(world, **body):
    from studio_routes.world_actions import post_writing_import

    return post_writing_import("w", str(world), {"source": "scrivener", **body}, {})


def _data_url(raw: bytes) -> str:
    return "data:application/octet-stream;base64," + base64.b64encode(raw).decode()


def test_the_binder_decides_the_chapters_scenes_and_cards():
    prepared = prepare_writing_file(_zip(_scrivener3_project()), "Salt Roads.scriv.zip", "scrivener")
    sections = prepared["sections"]
    assert prepared["stem"] == "Salt Roads"
    # A part holding only folders is not a chapter; its chapters follow in
    # order, and a loose text document in the Draft is a chapter of its own.
    assert [section["title"] for section in sections] == ["The Salt Road", "Chapter 2", "Epilogue"]
    first = sections[0]
    assert first["markdown"].startswith("The caravan came in at dusk.")
    assert "*camels*" in first["markdown"]
    assert "<!-- atlas:scene id=s2 -->" in first["markdown"]
    assert first["scenes"] == [
        {"id": "open", "title": "Arrival", "summary": "Mara reaches the coast."},
        {"id": "s2", "title": "Night market", "summary": ""},
    ]
    assert first["synopsis"] == "The arrival at Saltmere."
    assert first["notes"] == "Remember the tide tables."
    # The part folder's title rides on the first chapter inside it.
    assert [section.get("part", "") for section in sections] == ["Part One", "", ""]
    everything = "\n".join(section["markdown"] for section in sections)
    # Excluded from compile, research, trash and inline annotations stay out.
    for absent in ("This scene was cut", "Research is not", "Trash is not", "check this"):
        assert absent not in everything
    assert "Lanterns everywhere." in everything
    # The Codex copy reads as a book, with breaks, not HTML comments.
    assert "# The Salt Road" in prepared["markdown"]
    assert "atlas:scene" not in prepared["markdown"]


def test_scrivener_2_numbered_documents_are_read_too():
    binder = ('<ScrivenerProject Version="1.0"><Binder>'
              + _item("0", "DraftFolder", "Draft", [
                  _item("3", "Text", "Chapter One", legacy=True),
                  _item("4", "Text", "Chapter Two", legacy=True),
              ], legacy=True)
              + "</Binder></ScrivenerProject>").encode()
    files = {"project.scrivx": binder,
             "Files/Docs/3.rtf": _rtf("It began in winter."),
             "Files/Docs/3_synopsis.txt": b"Winter.",
             "Files/Docs/4.rtf": _rtf("Spring came late.")}
    # Zipped from inside the folder: no .scriv directory in the paths.
    sections = prepare_writing_file(_zip(files, folder=""), "Old Novel.zip", "scrivener")["sections"]
    assert [(s["title"], s["markdown"].strip(), s["synopsis"]) for s in sections] == [
        ("Chapter One", "It began in winter.", "Winter."),
        ("Chapter Two", "Spring came late.", ""),
    ]


def test_a_zipped_project_becomes_a_book_with_its_cards(tmp_path):
    world = _world(tmp_path)
    raw = _zip(_scrivener3_project())
    preview = _post(world, filename="Salt Roads.scriv.zip", data_url=_data_url(raw), preview=True)
    plan = preview.body["preview"]
    assert plan["chapter_count"] == 3
    assert plan["chapters"][0] == {"title": "The Salt Road", "words": 12}

    response = _post(world, filename="Salt Roads.scriv.zip", data_url=_data_url(raw),
                     create_book=True, book_title="Salt Roads")
    assert response.status == 201, response.body
    book = next(b for b in list_manuscript(str(world))["books"] if b["id"] == "Salt Roads")
    chapter = book["chapters"][0]
    assert [row["file"] for row in book["chapters"]] == ["The Salt Road", "Chapter 2", "Epilogue"]
    assert chapter["synopsis"] == "The arrival at Saltmere."
    assert chapter["notes"] == "Remember the tide tables."
    assert [row["title"] for row in chapter["scenes"]] == ["Arrival", "Night market"]
    assert [row["part"] for row in book["chapters"]] == ["Part One", "", ""]
    # The original project is kept whole beside the import.
    manifest = json.loads((world / "writing_imports" / "manifest.json").read_text())
    kept = world / manifest["imports"][-1]["original_file"]
    assert kept.name == "Salt Roads.scriv.zip" or kept.suffix == ".zip"
    assert zipfile.ZipFile(kept).read("Salt Roads.scriv/Salt Roads.scrivx")


def test_a_project_picked_as_a_folder_imports_the_same(tmp_path):
    world = _world(tmp_path)
    files = [{"path": f"Salt Roads.scriv/{path}", "data_url": _data_url(data)}
             for path, data in _scrivener3_project().items()]
    response = _post(world, files=files, create_book=True, book_title="Salt Roads")
    assert response.status == 201, response.body
    book = next(b for b in list_manuscript(str(world))["books"] if b["id"] == "Salt Roads")
    assert [row["file"] for row in book["chapters"]] == ["The Salt Road", "Chapter 2", "Epilogue"]
    manifest = json.loads((world / "writing_imports" / "manifest.json").read_text())
    assert manifest["imports"][-1]["original_name"] == "Salt Roads.scriv.zip"


@pytest.mark.parametrize("files, message", [
    ({"notes.txt": b"hello"}, "No Scrivener project was found"),
    ({"x.scrivx": b"<ScrivenerProject><Binder/></ScrivenerProject>"}, "no Draft"),
    ({"x.scrivx": b"not xml"}, "could not be read"),
])
def test_a_zip_that_is_not_a_usable_project_says_why(files, message):
    with pytest.raises(ValueError, match=message):
        prepare_writing_file(_zip(files), "x.zip", "scrivener")


def test_a_folder_without_a_binder_says_to_choose_the_scriv_folder(tmp_path):
    response = _post(_world(tmp_path), files=[
        {"path": "Novel/Files/Data/A/content.rtf", "data_url": _data_url(_rtf("x"))}])
    assert response.status == 400
    assert "Choose the .scriv folder itself" in response.body["error"]


def test_a_folder_path_cannot_climb_out(tmp_path):
    response = _post(_world(tmp_path), files=[
        {"path": "../Novel.scriv/x.scrivx", "data_url": _data_url(b"<x/>")}])
    assert response.status == 400
    assert "unusable path" in response.body["error"]


def test_ellipsus_still_refuses_a_zip():
    with pytest.raises(ValueError, match="Ellipsus import accepts"):
        prepare_writing_file(_zip(_scrivener3_project()), "Salt Roads.scriv.zip", "ellipsus")


def _one_scene_project(rtf: bytes) -> dict:
    binder = ('<ScrivenerProject><Binder>'
              + _item("D", "DraftFolder", "Manuscript", [_item("S1", "Text", "Opening")])
              + "</Binder></ScrivenerProject>").encode("utf-8")
    return {"Novel.scrivx": binder, "Files/Data/S1/content.rtf": rtf}


def test_an_emoji_written_as_a_surrogate_pair_is_read_as_the_emoji(tmp_path):
    # RTF spells a character outside the basic plane as two signed 16-bit
    # units: U+1F600 is \u-10179 \u-8704, each with its own fallback.
    project = _one_scene_project(_rtf("Smile \\u-10179?\\u-8704? end, caf\\u233?."))
    prepared = prepare_writing_file(_zip(project, "Novel.scriv"), "Novel.scriv.zip", "scrivener")
    assert prepared["sections"][0]["markdown"] == "Smile \U0001F600 end, café.\n"
    # A surrogate with no partner cannot be written; it is a replacement mark.
    lone = _one_scene_project(_rtf("Half \\u-10179? a pair."))
    prepared_lone = prepare_writing_file(_zip(lone, "Novel.scriv"), "Novel.scriv.zip", "scrivener")
    assert prepared_lone["sections"][0]["markdown"] == "Half � a pair.\n"
    world = _world(tmp_path)
    response = _post(world, filename="Novel.scriv.zip",
                     data_url=_data_url(_zip(project, "Novel.scriv")))
    assert response.status == 201, response.body
    page = world / response.body["imported"]["codex_page"]
    assert "\U0001F600" in page.read_text(encoding="utf-8")


def test_a_failed_store_leaves_no_original_and_no_empty_page(tmp_path):
    from world.writing_interchange import store_prepared_writing

    world = _world(tmp_path)
    prepared = prepare_writing_file(_zip(_scrivener3_project()), "Salt Roads.scriv.zip", "scrivener")
    broken = {**prepared, "markdown": "A page that cannot be UTF-8: \udc80"}
    for _ in range(2):
        with pytest.raises(UnicodeEncodeError):
            store_prepared_writing(str(world), broken)
    assert [path for path in world.rglob("*") if path.is_file()] == []


def test_a_project_zipped_with_backslashes_reads_like_any_other():
    # Windows PowerShell's Compress-Archive writes Novel.scriv\Files\Data\...
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for path, data in _scrivener3_project().items():
            archive.writestr("Salt Roads.scriv\\" + path.replace("/", "\\"), data)
    prepared = prepare_writing_file(stream.getvalue(), "Salt Roads.scriv.zip", "scrivener")
    assert [section["title"] for section in prepared["sections"]] == [
        "The Salt Road", "Chapter 2", "Epilogue"]

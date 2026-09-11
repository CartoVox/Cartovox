"""Writing-app transfers preserve Atlas and author-owned content."""

import io
import json
import zipfile
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from pypdf import PdfReader, PdfWriter

from world.writing_interchange import (
    _combined_docx,
    decode_data_url,
    export_writing_bundle,
    import_writing_file,
    prepare_writing_file,
    split_writing_chapters,
)


def _world(tmp_path: Path) -> Path:
    world = tmp_path / "world"
    generated = world / "codex" / "_generated"
    author = world / "codex" / "My notes"
    generated.mkdir(parents=True)
    author.mkdir(parents=True)
    (world / "WORLDBOOK.md").write_text(
        "# Test World\n\nSee [[realms/North|the North]].\n",
        encoding="utf-8")
    (generated / "Overview.md").write_text(
        "# Overview\n\n![[world_map.png]]\n", encoding="utf-8")
    (author / "Draft.md").write_text(
        "# My draft\n\nAuthor text.\n", encoding="utf-8")
    return world


def _text_pdf(pages: list[list[str]]) -> bytes:
    """A small standards-compliant text PDF, built without a test-only library."""
    font_id = 3 + len(pages) * 2
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        ("<< /Type /Pages /Count %d /Kids [%s] >>" % (
            len(pages), " ".join(f"{3 + index * 2} 0 R" for index in range(len(pages)))
         )).encode("ascii"),
    ]
    for index, lines in enumerate(pages):
        page_id = 3 + index * 2
        content_id = page_id + 1
        content_lines = ["BT", "/F1 12 Tf", "72 720 Td"]
        for line_index, line in enumerate(lines):
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            content_lines.append(f"({escaped}) Tj")
            if line_index + 1 < len(lines):
                content_lines.append("0 -18 Td")
        content_lines.append("ET")
        stream = "\n".join(content_lines).encode("ascii")
        objects.extend([
            (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
             f"/Resources << /Font << /F1 {font_id} 0 R >> >> "
             f"/Contents {content_id} 0 R >>").encode("ascii"),
            b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
            + stream + b"\nendstream",
        ])
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    data = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for object_id, payload in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{object_id} 0 obj\n".encode("ascii"))
        data.extend(payload)
        data.extend(b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    data.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        data.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    data.extend((f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
                 f"startxref\n{xref}\n%%EOF\n").encode("ascii"))
    return bytes(data)


def test_scrivener_transfer_has_rtf_outline_pages_and_portable_links(tmp_path):
    world = _world(tmp_path)
    bundle = export_writing_bundle(str(world), "scrivener")

    with zipfile.ZipFile(bundle) as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read("atlas-transfer-manifest.json"))
        pages = "\n".join(
            archive.read(name).decode("utf-8")
            for name in names if name.startswith("pages/"))

    assert {"Atlas Codex.rtf", "Atlas Binder.opml", "README.txt"} <= names
    assert manifest["target"] == "scrivener"
    assert manifest["page_count"] == 3
    assert "the North" in pages
    assert "[[realms/North|the North]]" not in pages
    assert "Author text." in pages


def test_ellipsus_transfer_has_valid_docx_and_individual_markdown(tmp_path):
    world = _world(tmp_path)
    bundle = export_writing_bundle(str(world), "ellipsus")

    with zipfile.ZipFile(bundle) as archive:
        docx = archive.read("Atlas Codex.docx")
        assert "README.txt" in archive.namelist()
        assert sum(name.startswith("pages/") for name in archive.namelist()) == 3
    with zipfile.ZipFile(io.BytesIO(docx)) as document:
        root = ET.fromstring(document.read("word/document.xml"))
    text = "".join(root.itertext())
    assert "Test World" in text
    assert "My draft" in text


@pytest.mark.parametrize(
    ("source", "filename", "raw", "needle"),
    [
        ("ellipsus", "chapter.md", b"# Chapter\n\nText", "Text"),
        ("scrivener", "chapter.rtf", b"{\\rtf1 Chapter\\par Text}", "Text"),
        ("scrivener", "binder.opml",
         b'<opml><body><outline text="Arc" _note="Plan"/></body></opml>',
         "Plan"),
    ],
)
def test_imports_become_unique_author_pages_and_keep_originals(
        tmp_path, source, filename, raw, needle):
    world = _world(tmp_path)
    first = import_writing_file(str(world), raw, filename, source)
    second = import_writing_file(str(world), raw, filename, source)

    assert first["codex_page"] != second["codex_page"]
    assert first["original_file"] != second["original_file"]
    assert needle in (world / first["codex_page"]).read_text(encoding="utf-8")
    assert (world / first["original_file"]).read_bytes() == raw
    manifest = json.loads(
        (world / "writing_imports" / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["imports"]) == 2
    assert (world / "codex" / "_generated" / "Overview.md").exists()


def test_docx_import_restores_headings_as_markdown(tmp_path):
    world = _world(tmp_path)
    raw = _combined_docx([{
        "title": "Imported novel",
        "source": "novel.md",
        "markdown": "# Part One\n\nOpening paragraph.\n",
    }])
    result = import_writing_file(str(world), raw, "novel.docx", "ellipsus")
    markdown = (world / result["codex_page"]).read_text(encoding="utf-8")
    assert "# Imported novel" in markdown
    assert "# Part One" in markdown
    assert "Opening paragraph." in markdown


def test_chapter_detection_preserves_front_matter_and_named_sections():
    sections = split_writing_chapters(
        "Salt Roads\nBy H. Author\n\nCHAPTER ONE\nTHE ARRIVAL\n\nMara came ashore.\n\n"
        "Chapter II: The Bell\n\nIt rang.\n\nEPILOGUE\n\nThe tide returned.",
        "Salt Roads.pdf")
    assert [row["title"] for row in sections] == [
        "Front matter", "Chapter One", "Chapter II: The Bell", "Epilogue",
    ]
    assert sections[0]["markdown"].startswith("Salt Roads")
    assert sections[1]["markdown"] == "THE ARRIVAL\n\nMara came ashore.\n"


def test_chapter_detection_does_not_turn_contents_entries_into_empty_chapters():
    sections = split_writing_chapters(
        "CONTENTS\nChapter One 3\nChapter Two 9\n\nCHAPTER ONE\n\nFirst.\n\n"
        "CHAPTER TWO\n\nSecond.", "Book.pdf")
    assert [row["title"] for row in sections] == [
        "Front matter", "Chapter One", "Chapter Two",
    ]
    assert sections[1]["markdown"] == "First.\n"


def test_pdf_import_removes_page_furniture_and_detects_all_chapters(tmp_path):
    raw = _text_pdf([
        ["Atlas Draft", "Salt Roads", "H. Author", "1"],
        ["Atlas Draft", "CHAPTER ONE", "THE ARRIVAL", "Mara came ashore.", "2"],
        ["Atlas Draft", "CHAPTER TWO: The Bell", "It rang at dusk.", "3"],
        ["Atlas Draft", "EPILOGUE", "The tide returned.", "4"],
    ])
    prepared = prepare_writing_file(raw, "Salt Roads.pdf", "scrivener")
    assert [row["title"] for row in prepared["sections"]] == [
        "Front matter", "Chapter One", "Chapter Two: The Bell", "Epilogue",
    ]
    assert "Atlas Draft" not in prepared["markdown"]
    assert prepared["sections"][2]["markdown"] == "It rang at dusk.\n"

    world = _world(tmp_path)
    imported = import_writing_file(str(world), raw, "Salt Roads.pdf", "scrivener")
    assert imported["detected_chapters"] == 4
    assert (world / imported["original_file"]).read_bytes() == raw


def test_image_only_pdf_explains_that_ocr_is_needed():
    with pytest.raises(ValueError, match="OCRed"):
        prepare_writing_file(_text_pdf([[]]), "scan.pdf", "scrivener")


def test_pdf_bookmarks_detect_chapters_whose_titles_do_not_say_chapter():
    source = PdfReader(io.BytesIO(_text_pdf([
        ["The Crossing", "Mara left the salt road."],
        ["The Return", "She came home at winter."],
    ])))
    writer = PdfWriter()
    writer.append_pages_from_reader(source)
    writer.add_outline_item("The Crossing", 0)
    writer.add_outline_item("The Return", 1)
    stream = io.BytesIO()
    writer.write(stream)

    prepared = prepare_writing_file(stream.getvalue(), "Roads.pdf", "scrivener")
    assert [row["title"] for row in prepared["sections"]] == [
        "The Crossing", "The Return",
    ]
    assert prepared["sections"][1]["markdown"] == "She came home at winter.\n"


def test_docx_import_rejects_archive_paths_and_target_mismatches(tmp_path):
    world = _world(tmp_path)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("../outside", "unsafe")
        archive.writestr("word/document.xml", "<document/>")
    with pytest.raises(ValueError, match="unsafe file path"):
        import_writing_file(
            str(world), stream.getvalue(), "unsafe.docx", "ellipsus")
    with pytest.raises(ValueError, match="Ellipsus import accepts"):
        import_writing_file(str(world), b"{\\rtf1 text}", "draft.rtf", "ellipsus")


def test_data_url_decoder_is_bounded_and_strict():
    assert decode_data_url("data:text/plain;base64,SGVsbG8=") == b"Hello"
    with pytest.raises(ValueError, match="base64"):
        decode_data_url("not-a-data-url")


def test_studio_exposes_both_transfer_exports_and_import_route():
    root = Path(__file__).resolve().parents[1]
    source = (root / "studio_routes" / "world_actions.py").read_text(
        encoding="utf-8")
    assert re.search(r'"writing/import",\s*post_writing_import', source)
    exports = (root / "studio_routes" / "world_exports.py").read_text(
        encoding="utf-8")
    assert '"/api/worlds/{world_id}/export/scrivener"' in exports
    assert '"/api/worlds/{world_id}/export/ellipsus"' in exports


def test_pdf_import_reflows_paragraphs_and_mends_a_novel_layout(tmp_path):
    header = "Dracula\x18\x18"
    footer = "\x18\x18Free eBooks at Planet eBook.com"
    body_1 = [
        "Chapter 1", "J", "onathan Harker's Journal",
        "3 May. Bistritz.--Left Munich at 8:35 P.M., on 1st May,",
        "arriving at Vienna early next morning; should have arrived",
        "at 6:46, but train was an hour late. Buda-Pesth seems a won-",
        "derful place, from the glimpse which I got of it from the",
        "train and the little I could walk through the streets. I feared",
        "to go very far from the station, as we had arrived late and",
        "would start as near the correct time as possible.",
        "The impression I had was that we were leaving the West",
        "and entering the East; the most western of splendid bridges",
        "over the Danube, which is here of noble width and depth,",
        "took us among the traditions of Turkish rule.",
    ]
    body_2 = [
        "We left in pretty good time, and came after nightfall to",
        "Klausenburgh. Here I stopped for the night at the Hotel",
        "Royale. I had for dinner, or rather supper, a chicken done up",
        "some way with red pepper, which was very good but thirsty.",
        "Chapter 1 3", "M", "INA HARKER'S JOURNAL",
        "23 September.--Jonathan is better after a bad night. I am",
        "so glad that he has plenty of work to do, for that keeps his",
        "mind off the terrible things, and oh, I am rejoiced that he is",
        "not now weighed down with the responsibility of his new po -",
        "sition. He will be away all day till late, for he said he could",
        "not lunch at home.",
    ]
    raw = _text_pdf([
        [header, *body_1, "5" + footer],
        [header, *body_2, "6" + footer],
        [header, "The end of the trial.", "7" + footer],
        [header, "Nothing more.", "8" + footer],
    ])
    prepared = prepare_writing_file(raw, "Dracula.pdf", "scrivener")
    markdown = prepared["markdown"]
    assert "Planet eBook" not in markdown and "\x18" not in markdown and "Dracula" not in markdown
    assert [row["title"] for row in prepared["sections"]] == ["Chapter 1", "Chapter 13"]
    first = prepared["sections"][0]["markdown"]
    assert first.startswith("## Jonathan Harker’s Journal\n\n3 May. Bistritz.--Left Munich"), first[:80]
    assert "Buda-Pesth seems a wonderful place" in first
    assert "as possible.\n\nThe impression I had" in first
    assert "Turkish rule.\n\nWe left in pretty good time" in first, "a paragraph runs across the page break"
    second = prepared["sections"][1]["markdown"]
    assert second.startswith("## Mina Harker’s Journal\n\n23 September.--Jonathan"), second[:80]
    assert "his new position. He will" in second

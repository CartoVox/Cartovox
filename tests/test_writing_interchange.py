"""Writing-app transfers preserve Atlas and author-owned content."""

import io
import json
import zipfile
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from world.writing_interchange import (
    _combined_docx,
    decode_data_url,
    export_writing_bundle,
    import_writing_file,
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

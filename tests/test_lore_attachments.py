"""Files kept with imported lore records: PDFs and other files beside the pages,
at import and attached afterwards, listed, downloadable and bounded."""
import base64

import pytest

from world import lore_import as li

PDF = b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"


def source(name, data):
    return dict(name=name, data=base64.b64encode(data if isinstance(data, bytes) else data.encode()).decode())


def imported(tmp_path, *extra):
    files = [source("people.md", "# Ada\n\nHer letters: [[letters.pdf]] and [the map](maps/old%20map.pdf).\n"),
             source("places.md", "# Ashford\n\nA ford.\n"), *extra]
    report, _ = li.prepare(tmp_path, files)
    ids = [page["id"] for page in report["pages"]]
    return li.commit(tmp_path, files, report["token"], ids), report


def test_files_the_pages_link_come_in_with_them(tmp_path):
    result, report = imported(tmp_path, source("letters.pdf", PDF), source("old map.pdf", PDF + b"2"),
                              source("song.txt", "Over the ford\n"))
    rows = {row["name"]: row for row in report["attachments"]}
    assert rows["letters.pdf"] == {"name": "letters.pdf", "bytes": len(PDF), "sha256": li.digest(PDF),
                                   "kind": "file", "pages": ["1"]}
    assert rows["old map.pdf"]["pages"] == ["1"] and rows["song.txt"]["pages"] == []
    # A link to a file the import keeps is not a page left unresolved.
    assert report["pages"][0]["links"] == []
    # A link to a kept file is not a missing page.
    folder = li.batch_folder(tmp_path, result["id"])
    assert (folder / "attachments" / "letters.pdf").read_bytes() == PDF
    listed = {row["name"]: row for row in result["attachments"]}
    assert listed["letters.pdf"] == {"name": "letters.pdf", "bytes": len(PDF), "added": False, "pages": ["1"],
                                     "kind": "file", "exists": True,
                                     "path": f"codex/Imported lore/{result['id']}/attachments/letters.pdf"}
    assert listed["song.txt"]["pages"] == []


@pytest.mark.parametrize("name, data, message", [
    ("page.pdf", b"<html><script>alert(1)</script>", "not what its name says"),
    ("page.html", b"<html></html>", "Choose UTF-8 CSV"),
    ("page.svg", b"<svg/>", "Choose UTF-8 CSV"),
    ("notes.txt", b"\xff\xfe\x00bad", "UTF-8"),
    ("voice.m4a", b"\x00\x00\x00\x18moov", "not the audio"),
])
def test_a_file_that_is_not_what_its_name_says_is_refused(tmp_path, name, data, message):
    with pytest.raises(ValueError, match=message):
        li.prepare(tmp_path, [source("a.md", "# A\n\nText.\n"), source(name, data)])


def test_a_file_attached_after_import_is_kept_listed_and_taken_off(tmp_path):
    result, _ = imported(tmp_path)
    batch = result["id"]
    data = base64.b64encode(PDF).decode()
    read = li.attach(tmp_path, batch, result["revision"], page_id="2", name="deed.pdf", data=data)
    row = next(row for row in read["attachments"] if row["name"] == "deed.pdf")
    assert (row["pages"], row["added"], row["bytes"]) == (["2"], True, len(PDF))
    folder = li.batch_folder(tmp_path, batch)
    assert (folder / "attachments" / "deed.pdf").read_bytes() == PDF
    # The same file on another page is the same attachment; another file of
    # the same name is kept beside it.
    read = li.attach(tmp_path, batch, read["revision"], page_id="1", name="deed.pdf", data=data)
    read = li.attach(tmp_path, batch, read["revision"], page_id="1", name="deed.pdf",
                     data=base64.b64encode(PDF + b"v2").decode())
    rows = {row["name"]: row["pages"] for row in read["attachments"]}
    assert rows == {"deed.pdf": ["2", "1"], "deed (2).pdf": ["1"]}
    # An old revision is refused.
    with pytest.raises(li.Conflict):
        li.attach(tmp_path, batch, result["revision"], page_id="1", name="x.txt",
                  data=base64.b64encode(b"x").decode())
    read = li.attach(tmp_path, batch, read["revision"], page_id="1", name="deed (2).pdf", operation="detach")
    assert not (folder / "attachments" / "deed (2).pdf").exists()
    read = li.attach(tmp_path, batch, read["revision"], page_id="2", name="deed.pdf", operation="detach")
    assert (folder / "attachments" / "deed.pdf").exists()
    read = li.attach(tmp_path, batch, read["revision"], page_id="1", name="deed.pdf", operation="detach")
    assert read["attachments"] == [] and not (folder / ".import" / "attachments.json").exists()


def test_attachments_are_bounded_and_named_plainly(tmp_path, monkeypatch):
    result, _ = imported(tmp_path)
    batch, revision = result["id"], result["revision"]
    for name in ("../x.pdf", ".hidden.pdf", "a/b.pdf", "x" * 181 + ".pdf"):
        with pytest.raises(ValueError, match="plain file name"):
            li.attach(tmp_path, batch, revision, page_id="1", name=name, data=base64.b64encode(PDF).decode())
    with pytest.raises(ValueError, match="attach PDF"):
        li.attach(tmp_path, batch, revision, page_id="1", name="x.exe", data=base64.b64encode(b"MZ").decode())
    with pytest.raises(ValueError, match="saved imported page"):
        li.attach(tmp_path, batch, revision, page_id="9", name="x.pdf", data=base64.b64encode(PDF).decode())
    monkeypatch.setattr(li, "MAX_BATCH_ATTACHMENTS_BYTES", len(PDF) + 10)
    read = li.attach(tmp_path, batch, revision, page_id="1", name="a.pdf", data=base64.b64encode(PDF).decode())
    with pytest.raises(ValueError, match="32 MiB"):
        li.attach(tmp_path, batch, read["revision"], page_id="1", name="b.pdf",
                  data=base64.b64encode(PDF + b"more").decode())
    with pytest.raises(ValueError, match="Only a file attached after the import"):
        li.attach(tmp_path, batch, read["revision"], page_id="1", name="letters.pdf", operation="detach")

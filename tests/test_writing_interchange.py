"""Writing-app transfers preserve CartoVox and author-owned content."""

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
    _rtf_to_markdown,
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


def test_pdf_import_mends_wrapped_letter_headings_and_sign_offs(tmp_path):
    header = "Dracula\x18\x18"
    footer = "\x18\x18Free eBooks at Planet eBook.com"
    prose = [
        "The impression I had was that we were leaving the West",
        "and entering the East; the most western of splendid bridges",
        "over the Danube, which is here of noble width and depth,",
        "took us among the traditions of Turkish rule. We left in",
        "pretty good time, and came after nightfall to the town.",
    ]
    body_1 = [
        "Chapter 5",
        *prose,
        "LETTER, SAMUEL F. BILLINGTON & SON, SOLICI -",
        "TORS WHITBY, TO MESSRS. CARTER, PATERSON &",
        "CO., LONDON.",
        *prose,
        "Yours always, John Seward",
        "LETTER, MITCHELL, SONS & CANDY TO LORD",
        "GODALMING.",
        *prose,
    ]
    body_2 = [
        "Yours, Mina Harker",
        "LETTER, SISTER AGATHA, HOSPITAL OF ST. JOSEPH",
        "AND STE. MARY BUDA-PESTH, TO MISS WILLHELMI -",
        "NA MURRAY",
        *prose,
        "'Yours always.'",
        "John Seward",
        "LETTER, ABRAHAM VAN HELSING, MD, DPh, D.",
        "Lit, ETC, ETC, TO DR. SEWARD",
        *prose,
        "TELEGRAM, VAN HELSING, ANTWERP, TO",
        "SEWARD, CARFAX",
        "(Sent to Carfax, Sussex, as no county given.)",
        *prose,
        "THE WESTMINSTER GAZETTE, 25 SEPTEMBER EX -",
        "TRA SPECIAL",
        "THE HAMPSTEAD HORROR",
        "ANOTHER CHILD INJURED",
        *prose,
        "NOTE LEFT BY VAN HELSING IN HIS PORTMAN -",
        "TEAU, BERKELEY HOTEL DIRECTED TO JOHN",
        "SEWARD, M. D. (Not Delivered)",
        *prose,
        "REPORT FROM PATRICK HENNESSEY, MD, MRC -",
        "SLK, QCPI, ETC, ETC, TO JOHN SEWARD, MD",
        *prose,
    ]
    raw = _text_pdf([
        [header, *body_1, "5" + footer],
        [header, *body_2, "6" + footer],
        [header, "The end of the trial.", "7" + footer],
        [header, "Nothing more.", "8" + footer],
    ])
    markdown = prepare_writing_file(raw, "Dracula.pdf", "scrivener")["markdown"]
    headings = [line for line in markdown.splitlines() if line.startswith("## ")]
    assert headings == [
        "## Letter, Samuel F. Billington & Son, Solicitors Whitby, To Messrs. Carter, Paterson & Co., London",
        "## Letter, Mitchell, Sons & Candy To Lord Godalming",
        "## Letter, Sister Agatha, Hospital Of St. Joseph And Ste. Mary Buda-Pesth, To Miss Willhelmina Murray",
        "## Letter, Abraham Van Helsing, MD, DPh, D. Lit, Etc, Etc, To Dr. Seward",
        "## Telegram, Van Helsing, Antwerp, To Seward, Carfax",
        "## The Westminster Gazette, 25 September Extra Special",
        "## The Hampstead Horror",
        "## Another Child Injured",
        "## Note Left By Van Helsing In His Portmanteau, Berkeley Hotel Directed To John SEWARD, M. D. (Not Delivered)",
        "## Report From Patrick Hennessey, MD, MRCSLK, Qcpi, Etc, Etc, To John Seward, MD",
    ]
    assert "Yours always, John Seward\n\n## Letter, Mitchell" in markdown, "a title in capitals ends the paragraph before it"
    assert "\n\nJohn Seward\n\n## Letter, Abraham" in markdown, "a sign-off on its own line is not a title"
    assert "\n\n(Sent to Carfax, Sussex, as no county given.)\n\n" in markdown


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

    assert {"CartoVox Compendium.rtf", "CartoVox Binder.opml", "README.txt"} <= names
    assert manifest["target"] == "scrivener"
    assert manifest["page_count"] == 3
    assert "the North" in pages
    assert "[[realms/North|the North]]" not in pages
    assert "Author text." in pages


def test_ellipsus_transfer_has_valid_docx_and_individual_markdown(tmp_path):
    world = _world(tmp_path)
    bundle = export_writing_bundle(str(world), "ellipsus")

    with zipfile.ZipFile(bundle) as archive:
        docx = archive.read("CartoVox Compendium.docx")
        assert "README.txt" in archive.namelist()
        assert sum(name.startswith("pages/") for name in archive.namelist()) == 3
    with zipfile.ZipFile(io.BytesIO(docx)) as document:
        root = ET.fromstring(document.read("word/document.xml"))
    text = "".join(root.itertext())
    assert "Test World" in text
    assert "My draft" in text


def test_world_transfers_carry_emphasis_rather_than_typing_it_out(tmp_path):
    # The book export had always converted emphasis; these two never had, so a
    # page of notes left CartoVox with `*its emphasis*` spelled out in asterisks
    # -- the loss the import used to inflict, in the other direction.
    from world.writing_interchange import _combined_docx, _combined_rtf

    pages = [{"source": "Notes.md", "title": "Field notes",
              "markdown": "The *Sea Wolf* came in. **NO**, he said. A `code` word.\n"}]

    with zipfile.ZipFile(io.BytesIO(_combined_docx(pages))) as document:
        body = document.read("word/document.xml").decode("utf-8")
    marked = {}
    for match in re.finditer(r"<w:r>(.*?)</w:r>", body):
        text = re.search(r"<w:t[^>]*>(.*?)</w:t>", match[1])
        if text:
            marked[text[1]] = ("<w:b/>" in match[1], "<w:i/>" in match[1],
                               "Courier" in match[1])
    assert marked["Sea Wolf"] == (False, True, False)
    assert marked["NO"] == (True, False, False)
    assert marked["code"] == (False, False, True)
    assert "*Sea Wolf*" not in body and "**NO**" not in body

    rtf = _combined_rtf(pages).decode("ascii")
    assert r"\i Sea Wolf\i0 " in rtf and r"\b NO\b0 " in rtf
    # And our own reader takes it back to the markdown it came from.
    assert "The *Sea Wolf* came in. **NO**, he said." in _rtf_to_markdown(
        _combined_rtf(pages))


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


def _novel_docx(headings: list[str], *, styled: bool, words: int = 400) -> bytes:
    """A DOCX novel: a title, a prologue, numbered chapters, an epilogue."""
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    def paragraph(text: str, style: str | None = None) -> str:
        props = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        return (f"<w:p>{props}<w:r><w:t xml:space=\"preserve\">"
                f"{text}</w:t></w:r></w:p>")

    prose = " ".join(["the tide came in over the salt road again"] * (words // 8))
    head = "Heading1" if styled else None
    body = [paragraph("Salt Roads", "Title" if styled else None)]
    for title in ["Prologue", *headings, "Epilogue"]:
        body.append(paragraph(title, head))
        body.append(paragraph(prose))
    document = (f'<w:document xmlns:w="{W}"><w:body>'
                + "".join(body) + "</w:body></w:document>")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml",
                         '<Types xmlns="http://schemas.openxmlformats.org/'
                         'package/2006/content-types"><Default Extension="xml"'
                         ' ContentType="application/xml"/></Types>')
        archive.writestr("_rels/.rels",
                         '<Relationships xmlns="http://schemas.openxmlformats.'
                         'org/package/2006/relationships"/>')
        archive.writestr("word/document.xml", document)
    return stream.getvalue()


@pytest.mark.parametrize("scheme", [
    ["1", "2", "3", "4"],
    ["One", "Two", "Three", "Four"],
    ["1.", "2.", "3.", "4."],
    ["I", "II", "III", "IV"],
    ["Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"],
    ["CHAPTER ONE", "CHAPTER TWO", "CHAPTER THREE", "CHAPTER FOUR"],
    ["Part 1", "Part 2", "Part 3", "Part 4"],
])
@pytest.mark.parametrize("styled", [True, False])
def test_a_novel_splits_however_it_numbers_its_chapters(scheme, styled):
    # The reported fault: a book with a prologue, chapters numbered with bare
    # numerals, and an epilogue came back as three sections, the middle one
    # holding eighty-five thousand words. The named-section pattern matched
    # two lines, so the branch that would have found the other thirty never
    # ran. Every scheme below is one a published novel actually uses.
    sections = prepare_writing_file(
        _novel_docx(scheme, styled=styled), "Salt Roads.docx",
        "scrivener")["sections"]
    titles = [row["title"] for row in sections]
    assert titles.count("Prologue") == 1 and titles.count("Epilogue") == 1, titles
    # Prologue, the scheme's four chapters, epilogue -- and nothing merged.
    assert len(titles) - titles.index("Prologue") == 6, titles
    longest = max(len(row["markdown"].split()) for row in sections)
    assert longest < 1_000, f"one section swallowed the book: {titles}"


def test_a_heavily_edited_novel_is_not_refused_for_its_markup(tmp_path):
    # Word splits an edited manuscript into one run per word and stamps each
    # with revision ids, so a perfectly ordinary novel carries several times
    # its own length in markup. The import used to weigh that markup and call
    # the book too large.
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    runs = "".join(
        f'<w:r w:rsidR="00{index:06X}"><w:rPr><w:rFonts w:ascii="Garamond"/>'
        '<w:sz w:val="24"/><w:lang w:val="en-GB"/></w:rPr>'
        f'<w:t xml:space="preserve">word{index} </w:t></w:r>'
        for index in range(70_000))
    document = (f'<w:document xmlns:w="{W}"><w:body><w:p>{runs}</w:p>'
                "</w:body></w:document>")
    assert len(document) > 9 * 1024 * 1024, "the fixture must exceed the old cap"
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("_rels/.rels", "<Relationships/>")
        archive.writestr("word/document.xml", document)
    raw = stream.getvalue()
    assert len(raw) < 2 * 1024 * 1024, "and still be a small file on disk"

    prepared = prepare_writing_file(raw, "Book Two.docx", "scrivener")
    assert "word69999" in prepared["markdown"]


@pytest.mark.parametrize("styled", [True, False])
def test_chapters_named_for_their_viewpoint_are_found(styled):
    # The reported manuscript: chapters are not called "Chapter 1", they are
    # called "Nazar I" and "Cherri I", each viewpoint numbered separately.
    # Nothing that looks for the word "chapter", or for a bare numeral, comes
    # anywhere near those.
    seen: dict[str, int] = {}
    headings = []
    for name in ["Nazar", "Cherri"] * 4:
        seen[name] = seen.get(name, 0) + 1
        headings.append(f"{name} {['', 'I', 'II', 'III', 'IV'][seen[name]]}")
    sections = prepare_writing_file(
        _novel_docx(headings, styled=styled), "Salt Roads.docx",
        "scrivener")["sections"]
    titles = [row["title"] for row in sections]
    assert "Nazar I" in titles and "Cherri IV" in titles, titles
    assert len(titles) - titles.index("Prologue") == 10, titles
    assert max(len(row["markdown"].split()) for row in sections) < 1_000


def test_viewpoints_with_one_shared_sequence_are_found_too():
    # Not every book numbers each viewpoint separately; some give every
    # chapter its own name and one rising sequence across the book.
    prose = "She waited by the water for a long time and said nothing. " * 40
    parts = ["Prologue", prose]
    for heading in ["Aria I", "Bren II", "Cass III", "Dov IV"]:
        parts += [heading, prose]
    parts += ["Epilogue", prose]
    titles = [row["title"] for row in
              split_writing_chapters("\n\n".join(parts), "Book.txt")]
    assert titles == ["Prologue", "Aria I", "Bren II", "Cass III", "Dov IV",
                      "Epilogue"], titles


def test_one_count_that_restarts_does_not_lose_the_whole_book():
    # A real manuscript: forty viewpoint chapters, and one sequence whose
    # siege days restart at II after XLIX. The numbers for that one name no
    # longer rise, and requiring every name to rise threw away all forty
    # boundaries -- the book arrived as a single 110,000-word chapter.
    prose = "She waited by the water for a long time and said nothing. " * 40
    days = ["Day I", "Day IX", "Day XVII", "Day XLIX", "Day II"]
    parts: list[str] = []
    for position, heading in enumerate(
            ["Nazar I", "Zalinor I", "Nazar II", "Zalinor II"] + days):
        parts += [heading, prose] if position else [heading, prose]
    titles = [row["title"] for row in
              split_writing_chapters("\n\n".join(parts), "Book.md")]
    assert titles == ["Nazar I", "Zalinor I", "Nazar II", "Zalinor II"] + days, titles


def test_a_name_whose_numbers_wander_is_still_refused():
    # The rising count is the evidence, so a name that does not count at all
    # keeps none of its lines, even beside names that do.
    prose = "She waited by the water for a long time and said nothing. " * 40
    parts: list[str] = []
    for heading in ["Nazar I", "Bell IX", "Nazar II", "Bell II",
                    "Nazar III", "Bell VII", "Nazar IV", "Bell IV"]:
        parts += [heading, prose]
    titles = [row["title"] for row in
              split_writing_chapters("\n\n".join(parts), "Book.md")]
    assert [title for title in titles if title.startswith("Bell")] == [], titles
    assert "Nazar IV" in titles, titles


def test_a_drop_cap_is_put_back_on_its_word():
    # Word sets a drop cap in its own frame, so every converter hands over a
    # paragraph holding one letter: the chapter opened "N", then "azar beat
    # at his chest", which is a broken sentence, a wrong word count and a
    # name no search can find.
    text = ("***Epigraph in italics***\n\nN\n\n"
            "azar beat at his throbbing chest and roared at the sky.\n\n"
            "The leader of a revolution remembers that feeling.\n")
    prepared = prepare_writing_file(text.encode(), "Book.md", "scrivener")
    body = prepared["markdown"]
    assert "Nazar beat at his throbbing chest" in body
    assert "\nN\n" not in body
    # A single letter that is a word of its own keeps its own line.
    kept = prepare_writing_file(
        b"I\n\nwaited.\n\nThen the gate opened and the road ran east again.\n",
        "Book.md", "scrivener")["markdown"]
    assert kept.startswith("I\n\nwaited.")


def test_a_repeated_line_of_dialogue_is_not_a_viewpoint_scheme():
    # The viewpoint rule keys on shape, so it has to refuse prose that happens
    # to share it. A name needs a number after it and the numbers have to
    # count up, which dialogue does not do.
    prose = "She waited by the water for a long time and said nothing."
    text = "\n\n".join([prose, "Nazar I", prose, "Cherri", prose, "Nazar",
                        prose, "Yes", prose])
    assert len(split_writing_chapters(text, "Book.md")) == 1


def _docx_of(paragraphs: list[str]) -> bytes:
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    document = (f'<w:document xmlns:w="{W}"><w:body>'
                + "".join(paragraphs) + "</w:body></w:document>")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("_rels/.rels", "<Relationships/>")
        archive.writestr("word/document.xml", document)
    return stream.getvalue()


def _run(text: str, *, italic=False, bold=False, style="", off=False) -> str:
    properties = "<w:rPr>"
    if style:
        properties += f'<w:rStyle w:val="{style}"/>'
    if off:
        properties += '<w:i w:val="0"/>'
    properties += ("<w:i/>" if italic else "") + ("<w:b/>" if bold else "")
    properties += "</w:rPr>"
    return (f'<w:r>{properties}<w:t xml:space="preserve">{text}</w:t></w:r>')


def test_docx_import_keeps_the_emphasis_a_novelist_wrote():
    # Only the words used to survive. Interior thought, a ship's name, the
    # stress that tells a line of dialogue which way to read -- all of it was
    # thrown away in silence, and because the prose arrived intact nothing
    # looked wrong until the author read their own book back flattened.
    markdown = prepare_writing_file(_docx_of([
        # Word splits a clause across runs wherever it likes; the markers have
        # to go round the clause, not round each run.
        "<w:p>" + _run("She thought, ") + _run("I will ", italic=True)
        + _run("not", italic=True) + _run(" go back", italic=True)
        + _run(", and closed the door.") + "</w:p>",
        "<w:p>" + _run("The ") + _run("Sea Wolf ", italic=True)
        + _run("came in.") + "</w:p>",
        "<w:p>" + _run("NO", bold=True) + _run(", he said.") + "</w:p>",
        "<w:p>" + _run("House style", style="Emphasis") + _run(" counts.") + "</w:p>",
        "<w:p>" + _run("A toggle turned off", off=True) + _run(" stays plain.") + "</w:p>",
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        + _run("Nazar I", italic=True) + "</w:p>",
    ]), "Salt Roads.docx", "scrivener")["markdown"]

    assert "She thought, *I will not go back*, and closed the door." in markdown
    assert "The *Sea Wolf* came in." in markdown, "markers move outside the space"
    assert "**NO**, he said." in markdown
    assert "*House style* counts." in markdown
    assert "A toggle turned off stays plain." in markdown
    # A heading keeps no markers: they say nothing in a binder, and an italic
    # `*Nazar I*` is a heading the chapter detector no longer recognises.
    assert "# Nazar I" in markdown


def test_rtf_import_keeps_emphasis_and_leaves_the_machinery_out(tmp_path):
    # Scrivener exports RTF, so this is the door a lot of manuscripts come
    # through. It used to strip every control word and delete the braces,
    # which put the font table and the author's name at the top of the book
    # and threw every italic away with the markup that carried it.
    rtf = "\n".join([
        r"{\rtf1\ansi\deff0{\fonttbl{\f0\froman Garamond;}{\f1 Helvetica;}}",
        r"{\colortbl;\red255\green0\blue0;}",
        r"{\info{\author H. Author}{\title Working title}}",
        r"{\*\generator Riched20 10.0;}",
        r"Chapter One\par",
        r"She thought, \i I will not go back\i0 , and closed the door.\par",
        r"\b NO\b0 , he said. It cost a caf\'e9 lunch.\par",
        r"Chapter Two\par",
        r"It rained.\par}",
    ]).encode("latin-1")
    prepared = prepare_writing_file(rtf, "Salt Roads.rtf", "scrivener")
    markdown = prepared["markdown"]

    assert "She thought, *I will not go back*, and closed the door." in markdown
    assert "**NO**, he said. It cost a café lunch." in markdown
    for machinery in ("Garamond", "Helvetica", "H. Author", "Riched20",
                      "Working title", "red255"):
        assert machinery not in markdown, machinery
    assert [row["title"] for row in prepared["sections"]] == [
        "Chapter One", "Chapter Two"]
    # Paragraphs stay paragraphs; one newline would render the chapter as a
    # single block the moment anything displayed it.
    assert "door.\n\n**NO**" in markdown


def test_emphasis_survives_the_round_trip_back_into_word(tmp_path):
    from world.manuscript import export_book

    world = tmp_path / "world_roundtrip"
    (world / "codex").mkdir(parents=True)
    raw = _docx_of([
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>' + _run("Nazar I") + "</w:p>",
        "<w:p>" + _run("The ") + _run("Sea Wolf", italic=True)
        + _run(" came in. ") + _run("NO", bold=True) + _run(", he said.") + "</w:p>",
    ])
    response = _post_writing(world, raw, "Salt Roads.docx")
    assert response.status == 201

    exported = export_book(str(world), response.body["book"], "docx")
    path = exported["path"]
    with zipfile.ZipFile(path) as archive:
        document = archive.read("word/document.xml").decode("utf-8")
    italic = re.search(r"<w:r><w:rPr><w:i/></w:rPr><w:t[^>]*>Sea Wolf</w:t>", document)
    bold = re.search(r"<w:r><w:rPr><w:b/></w:rPr><w:t[^>]*>NO</w:t>", document)
    assert italic and bold, "Word gets its own formatting back, not asterisks"
    assert "*Sea Wolf*" not in document


def _post_writing(world: Path, raw: bytes, filename: str):
    import base64

    from studio_routes.world_actions import post_writing_import

    return post_writing_import("w", str(world), {
        "source": "scrivener", "filename": filename,
        "data_url": "data:x;base64," + base64.b64encode(raw).decode(),
        "create_book": True, "book_title": "Salt Roads",
        "chapter_title": "Salt Roads",
    }, {})


def _note_ref(identifier: int, kind: str = "footnote") -> str:
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    return (f'<w:r xmlns:w="{W}"><w:rPr><w:rStyle w:val="FootnoteReference"/>'
            f'</w:rPr><w:{kind}Reference w:id="{identifier}"/></w:r>')


def _docx_with_notes(paragraphs: list[str], footnotes: str = "",
                     endnotes: str = "") -> bytes:
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    document = (f'<w:document xmlns:w="{W}"><w:body>'
                + "".join(paragraphs) + "</w:body></w:document>")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("_rels/.rels", "<Relationships/>")
        archive.writestr("word/document.xml", document)
        if footnotes:
            archive.writestr("word/footnotes.xml", footnotes)
        if endnotes:
            archive.writestr("word/endnotes.xml", endnotes)
    return stream.getvalue()


def test_docx_footnotes_arrive_beside_the_paragraph_that_raised_them():
    # Notes live in their own part of the file, which the reader never opened,
    # so a note in an imported manuscript was simply gone -- and in fiction a
    # note is not apparatus, it is the joke, the aside, the translator.
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    footnotes = (
        f'<w:footnotes xmlns:w="{W}">'
        '<w:footnote w:id="-1" w:type="separator"><w:p><w:r><w:t>rule</w:t>'
        '</w:r></w:p></w:footnote>'
        '<w:footnote w:id="2"><w:p><w:r><w:t>The room had been hers once.</w:t>'
        '</w:r></w:p></w:footnote>'
        '<w:footnote w:id="3"><w:p><w:r><w:rPr><w:i/></w:rPr>'
        '<w:t>Or so the record says.</w:t></w:r></w:p></w:footnote>'
        "</w:footnotes>")
    endnotes = (f'<w:endnotes xmlns:w="{W}"><w:endnote w:id="5"><w:p><w:r>'
                '<w:t>An endnote at the back.</w:t></w:r></w:p></w:endnote>'
                "</w:endnotes>")
    markdown = prepare_writing_file(_docx_with_notes([
        "<w:p>" + _run("She left the room.") + _note_ref(2) + "</w:p>",
        "<w:p>" + _run("He stayed.") + _note_ref(3)
        + _run(" Later he left too.") + _note_ref(5, "endnote") + "</w:p>",
    ], footnotes, endnotes), "Salt Roads.docx", "scrivener")["markdown"]

    assert "She left the room.[^1]" in markdown
    assert "[^1]: The room had been hers once." in markdown
    # Numbered in the order they appear, not by Word's internal ids, and
    # endnotes share the sequence because both are just notes here.
    assert "He stayed.[^2] Later he left too.[^3]" in markdown
    assert "[^2]: *Or so the record says.*" in markdown, "a note keeps emphasis"
    assert "[^3]: An endnote at the back." in markdown
    assert "rule" not in markdown, "Word's separator notes are not writing"
    # The definition sits with its own paragraph, so it stays in that chapter
    # when the book is split rather than piling up in the last one.
    assert markdown.index("[^1]: ") < markdown.index("He stayed.")


def test_docx_tracked_changes_deliver_the_manuscript_as_it_now_reads():
    author = 'w:id="1" w:author="A" w:date="2020-01-01T00:00:00Z"'
    markdown = prepare_writing_file(_docx_of([
        "<w:p>" + _run("She ")
        + f'<w:del {author}><w:r><w:delText xml:space="preserve">quickly '
        "</w:delText></w:r></w:del>" + _run("left the room.") + "</w:p>",
        "<w:p>" + _run("He ") + f"<w:ins {author}>{_run('certainly ')}</w:ins>"
        + _run("stayed.") + "</w:p>",
        # A moved passage is in the file twice: where it was and where it is.
        "<w:p>" + f"<w:moveFrom {author}>{_run('In its old place. ')}</w:moveFrom>"
        + f"<w:moveTo {author}>{_run('Where it now belongs.')}</w:moveTo>" + "</w:p>",
        "<w:p>" + _run("An ")
        + f"<w:ins {author}>{_run('italic', italic=True)}</w:ins>"
        + _run(" insertion.") + "</w:p>",
    ]), "Salt Roads.docx", "scrivener")["markdown"]

    assert "She left the room." in markdown and "quickly" not in markdown
    assert "He certainly stayed." in markdown, "an insertion is the manuscript"
    assert "Where it now belongs." in markdown
    assert "In its old place." not in markdown, "a moved passage is not two"
    assert "An *italic* insertion." in markdown


def test_rtf_drops_deleted_text_and_keeps_its_footnotes():
    rtf = "\n".join([
        r"{\rtf1\ansi{\fonttbl{\f0 Garamond;}}",
        r"She \deleted quickly \deleted0 left the room.\par",
        r"He \revised certainly \revised0 stayed.\par",
        r"A line with a note.{\up6\chftn}{\*\footnote {\chftn} "
        r"The note, with \i its own\i0  emphasis.}\par",
        r"After the note.\par}",
    ]).encode("latin-1")
    markdown = prepare_writing_file(rtf, "Salt Roads.rtf", "scrivener")["markdown"]

    assert "She left the room." in markdown and "quickly" not in markdown
    assert "He certainly stayed." in markdown
    assert "A line with a note.[^1]" in markdown
    assert "[^1]: The note, with *its own* emphasis." in markdown
    assert markdown.index("[^1]: ") < markdown.index("After the note.")


def test_a_pdf_page_number_is_not_a_chapter():
    # Page numbers are the trap a bare-numeral scheme walks into: they ascend
    # perfectly and there are hundreds of them. What separates them from
    # chapters is that chapters are thousands of words apart.
    pages = []
    for number in range(1, 12):
        pages.append(f"{number}")
        pages.append("She walked on through the rain and said nothing at all.")
    sections = split_writing_chapters("\n\n".join(pages), "Book.pdf")
    assert len(sections) == 1, [row["title"] for row in sections]


def test_repeated_chapter_titles_stay_separate_chapters():
    # Preferring the last occurrence of every title -- the old way of dropping
    # a contents page -- deleted real boundaries from any book whose chapters
    # share a name, and books do that all the time.
    prose = "She waited by the water for a long time."
    text = "\n\n".join(
        line for title in ["Mara", "Jon", "Mara", "Jon", "Mara"]
        for line in (f"# {title}", prose))
    titles = [row["title"] for row in split_writing_chapters(text, "Book.md")]
    assert titles == ["Mara", "Jon", "Mara", "Jon", "Mara"]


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
        ["CartoVox Draft", "Salt Roads", "H. Author", "1"],
        ["CartoVox Draft", "CHAPTER ONE", "THE ARRIVAL", "Mara came ashore.", "2"],
        ["CartoVox Draft", "CHAPTER TWO: The Bell", "It rang at dusk.", "3"],
        ["CartoVox Draft", "EPILOGUE", "The tide returned.", "4"],
    ])
    prepared = prepare_writing_file(raw, "Salt Roads.pdf", "scrivener")
    assert [row["title"] for row in prepared["sections"]] == [
        "Front matter", "Chapter One", "Chapter Two: The Bell", "Epilogue",
    ]
    assert "CartoVox Draft" not in prepared["markdown"]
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


def test_a_book_exported_and_imported_again_keeps_its_scenes(tmp_path):
    """The export prints each scene marker as ``* * *``; the import read that
    as a paragraph, so a round trip (or any manuscript with the usual breaks)
    came back one scene a chapter (QA116S turn 4)."""
    from world.manuscript import create_book, create_chapters
    from world.manuscript.export import export_book
    from world.manuscript.scenes import scene_marker, split_scenes
    world = _world(tmp_path)
    create_book(str(world), "Salt Roads")
    body = (f"First scene.\n\n{scene_marker('s1')}\n\nSecond scene.\n\n"
            f"{scene_marker('s2')}\n\nThird scene.\n")
    create_chapters(str(world), "Salt Roads", [{"title": "Chapter One", "markdown": body}])
    exported = export_book(str(world), "Salt Roads", "docx")
    raw = Path(exported["path"]).read_bytes()
    sections = prepare_writing_file(raw, "Salt Roads.docx", "scrivener")["sections"]
    chapter = next(row for row in sections if "Second scene" in row["markdown"])
    texts = [segment["text"] for segment in split_scenes(chapter["markdown"])]
    assert len(texts) == 3, chapter["markdown"]
    assert "First scene" in texts[0] and "Third scene" in texts[2]
    # Markdown's own breaks too, and no break where none was written.
    marked = prepare_writing_file(b"# One\n\nA.\n\n***\n\nB.\n\n#\n\nC.\n\n# Two\n\nD *e* f.\n",
                                  "book.md", "scrivener")["sections"]
    assert [len(split_scenes(row["markdown"])) for row in marked] == [3, 1]

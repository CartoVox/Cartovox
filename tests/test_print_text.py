"""Short Markdown printed as plain pages (world/print_text.py)."""
import io

import pytest
from pypdf import PdfReader

from world import print_text


def test_markdown_reads_as_headings_bullets_and_paragraphs():
    rows = print_text.blocks("# Title\n\n*A note*\n\n## 0712 · Forest\n\n- Towns: Hightown\n- **Bold** fact\n\nPlain words.")
    assert rows == [("h1", "Title"), ("", ""), ("p", "A note"), ("", ""), ("h2", "0712 · Forest"), ("", ""),
                    ("li", "Towns: Hightown"), ("li", "Bold fact"), ("", ""), ("p", "Plain words.")]


def test_long_text_wraps_inside_the_margins_and_runs_onto_more_pages():
    text = "# Key\n\n" + "\n\n".join(f"## {n:04d} · Grassland\n\n- " + "a long line of words " * 30
                                    for n in range(60))
    pages = print_text.layout(text, "letter")
    assert len(pages) > 3
    width, height = print_text.PAPERS["letter"]
    for page in pages:
        assert all(print_text.MARGIN_IN - 0.2 <= x < width - print_text.MARGIN_IN for x, _y, *_ in page)
        assert all(y < height - print_text.MARGIN_IN for _x, y, *_ in page)
        # A heading never ends a page.
        assert not page[-1][4]
    data = print_text.markdown_pdf(text, title="Key", paper="letter")
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) == len(pages)
    assert "0059 · Grassland" in reader.pages[-1].extract_text()
    with pytest.raises(ValueError):
        print_text.layout(text, "a3")

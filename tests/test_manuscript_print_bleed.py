"""Print / PDF for a printer: a 3 mm or ⅛ inch bleed beyond the trim, crop
marks in the corners outside it, and the safe area Read outlines."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import ManuscriptError, create_book, set_book_style

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def test_the_bleed_and_crop_marks_are_book_style_choices(tmp_path):
    world = tmp_path / "world"
    (world / "codex").mkdir(parents=True)
    (world / "world_summary.json").write_text('{"name": "Test"}', encoding="utf-8")
    create_book(str(world), "Book")
    style = set_book_style(str(world), "Book", {"print_bleed": "0.125in", "crop_marks": True})["style"]
    assert style["print_bleed"] == "0.125in" and style["crop_marks"] is True
    with pytest.raises(ManuscriptError):
        set_book_style(str(world), "Book", {"print_bleed": "1cm"})
    from world.manuscript.presets import PRESET_STYLE_KEYS
    assert {"print_bleed", "crop_marks"} <= set(PRESET_STYLE_KEYS)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_sheet_grows_by_the_bleed_and_the_marks_sit_in_the_corners():
    script = f"""
        const T = require({json.dumps((ROOT / 'web' / 'manuscript-text.js').as_posix())});
        const book = {{ title: 'B', chapters: [{{ title: 'One' }}] }};
        const base = {{ page_size: '5x8', page_margin: 'normal', page_gutter: 'normal' }};
        process.stdout.write(JSON.stringify({{
          plain: T.printStyles(book, base),
          bleed: T.printStyles(book, {{ ...base, print_bleed: '0.125in' }}),
          marks: T.printStyles(book, {{ ...base, print_bleed: '3mm', crop_marks: true }}),
          read: [T.printBleed({{ print_bleed: '0.125in' }}), T.printBleed({{ print_bleed: 'none' }})],
        }}));
    """
    out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout)
    # No bleed: the page is the trim, exactly as before.
    assert "size: 480px 768px; margin: 72px;" in out["plain"] and "corner" not in out["plain"]
    assert "@page atlas-ms-0:right { margin-left: 96px; }" in out["plain"]
    # A ⅛ inch bleed: 12px more on every side, the margins with it, and the
    # running heads held to the trim.
    bleed = out["bleed"]
    assert "size: 504px 792px; margin: 84px;" in bleed and "padding-top: 12px;" in bleed
    assert "@page atlas-ms-0:right { margin-left: 108px; }" in bleed and "corner" not in bleed
    # 3 mm and crop marks: the slug beyond the bleed holds four corners per page rule.
    marks = out["marks"]
    edge = 3 * 96 / 25.4 + 27
    assert f"size: {round((480 + 2 * edge) * 100) / 100}px" in marks
    assert marks.count("@top-left-corner") == marks.count("@bottom-right-corner") >= 4
    assert "stroke%3D'black'" in marks
    assert re.search(r"@page atlas-ms-0:right \{ margin-left: [\d.]+px; @top-left-corner", marks)
    assert out["read"] == [{"bleed": 12, "slug": 0, "edge": 12, "safe": 24},
                           {"bleed": 0, "slug": 0, "edge": 0, "safe": 0}]


def test_read_outlines_the_bleed_and_the_print_copy_does_not():
    read = (ROOT / "web" / "manuscript-read.js").read_text(encoding="utf-8")
    css = (ROOT / "web" / "manuscript-design.css").read_text(encoding="utf-8")
    assert "pagesHost.dataset.bleed = style.print_bleed" in read and "delete content.dataset.bleed;" in read
    assert '#manuscript-read-pages[data-bleed]:not([data-device]) .manuscript-page::after' in css

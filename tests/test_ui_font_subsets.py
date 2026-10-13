"""Subset payloads preserve covered glyphs, variable outlines and licensing."""
from hashlib import sha256
import json
from pathlib import Path
import re

from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont
import pytest

from scripts.subset_ui_fonts import FONT_DIR, STEMS, UNICODE_RANGE, build, ui_codepoints


@pytest.mark.parametrize("stem", STEMS)
def test_subset_keeps_requested_glyphs_metrics_axes_and_outlines(stem):
    source = TTFont(FONT_DIR / (stem + ".ttf"))
    small = TTFont(FONT_DIR / (stem + "-UI.woff2"))
    original = source.getBestCmap()
    selected = small.getBestCmap()
    assert set(selected) == ui_codepoints(original)
    assert len(selected) < len(original)
    assert small["head"].unitsPerEm == source["head"].unitsPerEm
    for cp, glyph in selected.items():
        assert small["hmtx"][glyph] == source["hmtx"][original[cp]]
    if "fvar" in source:
        axes = lambda f: [(a.axisTag, a.minValue, a.defaultValue, a.maxValue)
                          for a in f["fvar"].axes]
        assert axes(small) == axes(source)
        locations = [{a.axisTag: getattr(a, edge) for a in source["fvar"].axes}
                     for edge in ("minValue", "defaultValue", "maxValue")]
    else:
        locations = [None]
    for location in locations:
        left, right = source.getGlyphSet(location=location), small.getGlyphSet(location=location)
        for char in "AVfiéŁ–−€":
            if ord(char) not in selected:
                continue
            a, b = RecordingPen(), RecordingPen()
            left[original[ord(char)]].draw(a)
            right[selected[ord(char)]].draw(b)
            assert a.value == b.value, (stem, location, char)
    # Copyright, family/axis names and embedded licence records remain intact.
    names = lambda f: {(n.nameID, n.platformID, n.platEncID, n.langID, n.toUnicode())
                       for n in f["name"].names}
    assert names(source) <= names(small)
    for tag in ("GSUB", "GPOS"):
        if tag in source:
            assert tag in small
    source.close()
    small.close()


def test_subsets_reproduce_without_mutating_originals_and_match_css_and_receipt():
    originals = {p: sha256(p.read_bytes()).hexdigest() for stem in STEMS
                 for p in (FONT_DIR / (stem + ".ttf"), FONT_DIR / (stem + ".woff2"))}
    result = build(check=True)
    assert result == json.loads((FONT_DIR / "ui-subsets.json").read_text())
    assert result["subset_bytes"] < result["full_bytes"]
    for p, digest in originals.items():
        assert sha256(p.read_bytes()).hexdigest() == digest
    css = (FONT_DIR.parents[1] / "styles.css").read_text()
    faces = re.findall(r"@font-face\s*\{([^}]+)\}", css)
    for row in result["fonts"]:
        full = next(f for f in faces if row["full_woff2"] in f)
        small = next(f for f in faces if row["subset"] in f)
        assert f"unicode-range: {row['full_unicode_range']};" in full
        assert f"unicode-range: {UNICODE_RANGE};" in small
        assert faces.index(small) > faces.index(full)
        for descriptor in ("font-family", "font-style", "font-weight", "font-stretch"):
            read = lambda f: re.search(descriptor + r":\s*([^;]+)", f)
            a, b = read(full), read(small)
            assert (a.group(1) if a else None) == (b.group(1) if b else None)


def test_complete_sources_still_cover_characters_outside_ui_subset():
    for stem in STEMS:
        with TTFont(FONT_DIR / (stem + ".ttf")) as font:
            original = font.getBestCmap()
            assert set(original) - ui_codepoints(original)
    # Vietnamese is authored Latin beyond the interface range; Thai remains
    # in the separate unmodified contextual face used by map lettering.
    with TTFont(FONT_DIR / "Archivo-Variable.ttf") as font:
        assert ord("ễ") in font.getBestCmap()
    with TTFont(FONT_DIR / "NotoSansThai-Variable.ttf") as font:
        assert ord("ก") in font.getBestCmap()

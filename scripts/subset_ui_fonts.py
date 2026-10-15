#!/usr/bin/env python3
"""Build offline UI subsets; keep original faces for all other covered text.

Run in the gate environment: fontTools from the release lock, Brotli from
requirements-test.txt. No downloads or original-font edits are made. --check
reproduces assets in memory.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from fontTools import __version__ as fonttools_version, subset
from fontTools.ttLib import TTFont

FONT_DIR = Path(__file__).resolve().parents[1] / "web/vendor/fonts"
# All six interface locales, combining accents, typographic punctuation,
# currency symbols, navigation arrows, math/unit symbols and presentation ligatures.
RANGES = ((0, 0x017F), (0x0300, 0x036F), (0x2000, 0x2BFF),
          (0xFB00, 0xFB06), (0xFEFF, 0xFEFF))
UNICODE_RANGE = ", ".join(
    f"U+{first:04X}-{last:04X}" if first != last else f"U+{first:04X}"
    for first, last in RANGES)
STEMS = ("Archivo-Variable", "Archivo-Italic-Variable", "DMMono-Regular",
         "DMMono-Medium", "Newsreader-Variable", "Newsreader-Italic-Variable",
         "Cinzel-Variable")


def ui_codepoints(cmap: dict[int, str]) -> set[int]:
    return {cp for cp in cmap if any(first <= cp <= last for first, last in RANGES)}


def unicode_ranges(points: set[int]) -> str:
    """CSS coverage for the original face, excluding the smaller UI face."""
    groups = []
    for cp in sorted(points):
        if groups and cp == groups[-1][1] + 1:
            groups[-1][1] = cp
        else:
            groups.append([cp, cp])
    return ", ".join(f"U+{a:04X}-{b:04X}" if a != b else f"U+{a:04X}"
                     for a, b in groups)


def subset_bytes(source: Path) -> tuple[bytes, int]:
    font = TTFont(source, recalcTimestamp=False)
    points = ui_codepoints(font.getBestCmap())
    options = subset.Options()
    options.layout_features = ["*"]
    options.name_IDs = ["*"]
    options.name_languages = ["*"]
    options.name_legacy = True
    options.glyph_names = True
    # Avoid output changing according to an optional local HarfBuzz install.
    options.harfbuzz_repacker = False
    worker = subset.Subsetter(options=options)
    worker.populate(unicodes=points)
    worker.subset(font)
    font.flavor = "woff2"
    output = BytesIO()
    font.save(output)
    font.close()
    return output.getvalue(), len(points)


def build(*, check: bool = False) -> dict:
    records = []
    for stem in STEMS:
        source = FONT_DIR / (stem + ".ttf")
        original = FONT_DIR / (stem + ".woff2")
        target = FONT_DIR / (stem + "-UI.woff2")
        data, count = subset_bytes(source)
        with TTFont(source) as full:
            cmap = full.getBestCmap()
            outside = set(cmap) - ui_codepoints(cmap)
        if check:
            if not target.is_file() or target.read_bytes() != data:
                raise SystemExit(f"UI subset is stale: {target.name}")
        else:
            target.write_bytes(data)
        records.append({
            "source": source.name, "source_sha256": sha256(source.read_bytes()).hexdigest(),
            "full_woff2": original.name, "full_woff2_bytes": original.stat().st_size,
            "full_woff2_sha256": sha256(original.read_bytes()).hexdigest(),
            "subset": target.name, "subset_bytes": len(data),
            "subset_sha256": sha256(data).hexdigest(), "codepoints": count,
            "full_unicode_range": unicode_ranges(outside),
        })
    manifest = {"fonttools": fonttools_version, "unicode_range": UNICODE_RANGE,
                "full_bytes": sum(row["full_woff2_bytes"] for row in records),
                "subset_bytes": sum(row["subset_bytes"] for row in records), "fonts": records}
    encoded = (json.dumps(manifest, indent=2) + "\n").encode()
    destination = FONT_DIR / "ui-subsets.json"
    if check:
        if not destination.is_file() or destination.read_bytes() != encoded:
            raise SystemExit("UI subset manifest is stale")
    else:
        destination.write_bytes(encoded)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    result = build(check=parser.parse_args().check)
    print(f"UI WOFF2 bytes: {result['full_bytes']:,} → {result['subset_bytes']:,}; "
          f"saved {result['full_bytes'] - result['subset_bytes']:,}")

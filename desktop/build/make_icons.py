"""Generate platform icon files from Atlas Studio's shared compass-globe mark."""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw


INK = "#0e0f11"
PANEL = "#191b1f"
PANEL_EDGE = "#2b2f36"
GLOBE = "#142b3a"
BRASS = "#d8b163"
BRASS_HI = "#e8c584"


def render_icon(size: int = 1024) -> Image.Image:
    """Render the code-native Atlas compass-globe with small-size antialiasing."""
    working_size = max(1024, size)
    scale = working_size / 1024
    image = Image.new("RGBA", (working_size, working_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def box(values):
        return tuple(round(value * scale) for value in values)

    draw.rounded_rectangle(box((48, 48, 976, 976)), radius=round(224 * scale), fill=INK)
    draw.rounded_rectangle(
        box((82, 82, 942, 942)),
        radius=round(192 * scale),
        fill=PANEL,
        outline=PANEL_EDGE,
        width=max(1, round(14 * scale)),
    )

    # A dark ocean disc makes the brass mark legible on light and dark shells.
    draw.ellipse(box((184, 184, 840, 840)), fill=INK)
    globe = box((208, 208, 816, 816))
    ring_stroke = max(1, round(38 * scale))
    grid_stroke = max(1, round(28 * scale))
    draw.ellipse(globe, fill=GLOBE, outline=BRASS, width=ring_stroke)
    draw.ellipse(box((374, 208, 650, 816)), outline=BRASS, width=grid_stroke)
    y = round(512 * scale)
    draw.line(
        (round(208 * scale), y, round(816 * scale), y),
        fill=BRASS,
        width=grid_stroke,
    )

    # Four compass points turn a generic globe into a recognisable Atlas mark.
    outer_points = (
        ((512, 126), (555, 208), (512, 290), (469, 208)),
        ((512, 734), (555, 816), (512, 898), (469, 816)),
        ((126, 512), (208, 469), (290, 512), (208, 555)),
        ((734, 512), (816, 469), (898, 512), (816, 555)),
    )
    inner_points = (
        ((512, 154), (538, 208), (512, 262), (486, 208)),
        ((512, 762), (538, 816), (512, 870), (486, 816)),
        ((154, 512), (208, 486), (262, 512), (208, 538)),
        ((762, 512), (816, 486), (870, 512), (816, 538)),
    )
    for outer, inner in zip(outer_points, inner_points):
        draw.polygon([box((x, y))[0:2] for x, y in outer], fill=INK)
        draw.polygon([box((x, y))[0:2] for x, y in inner], fill=BRASS_HI)

    if working_size != size:
        image = image.resize((size, size), Image.Resampling.LANCZOS)
    return image


def generate_icons(output_dir: Path, platform: str | None = None) -> Path:
    """Create the icon format PyInstaller expects on the active platform."""
    platform = platform or sys.platform
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    source = render_icon()

    if platform.startswith("win"):
        destination = output_dir / "AtlasStudio.ico"
        source.save(
            destination,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                   (128, 128), (256, 256)],
        )
        return destination

    if platform == "darwin":
        destination = output_dir / "AtlasStudio.icns"
        # Pillow writes all standard Retina representations into the ICNS.
        # This is more portable than depending on iconutil's SDK-specific
        # validation of an intermediate .iconset directory.
        source.save(destination, format="ICNS")
        return destination

    destination = output_dir / "AtlasStudio.png"
    source.resize((512, 512), Image.Resampling.LANCZOS).save(destination)
    return destination


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("desktop/.build/icons")
    print(generate_icons(target))

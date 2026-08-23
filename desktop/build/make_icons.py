"""Generate platform icon files from Atlas Studio's existing globe mark."""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw


INK = "#131417"
PANEL = "#24272d"
BRASS = "#d8b163"


def render_icon(size: int = 1024) -> Image.Image:
    """Render the code-native Atlas globe mark at a high working resolution."""
    scale = size / 1024
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def box(values):
        return tuple(round(value * scale) for value in values)

    draw.rounded_rectangle(box((64, 64, 960, 960)), radius=round(205 * scale), fill=INK)
    draw.rounded_rectangle(box((116, 116, 908, 908)), radius=round(165 * scale), fill=PANEL)
    stroke = max(1, round(42 * scale))
    globe = box((218, 218, 806, 806))
    draw.ellipse(globe, outline=BRASS, width=stroke)
    draw.ellipse(box((368, 218, 656, 806)), outline=BRASS, width=stroke)
    y = round(512 * scale)
    draw.line((round(218 * scale), y, round(806 * scale), y), fill=BRASS, width=stroke)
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

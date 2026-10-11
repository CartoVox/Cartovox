"""Generate platform icon files from CartoVox's shared mark.

The compact Atlas Compass mark combines a cartographic ``C``, a folded gold
atlas and a compass star on a rounded teal plate, kept once as
``assets/app-icon/CartoVox-1024.png``. The web shell, the PWA manifest and
every platform icon are resized from that one file, so the dock, the taskbar,
the browser tab and the header all show the same thing. ``tools/brand_assets``
exports the app assets from the approved PNG masters; this module only resizes it.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

MASTER = Path(__file__).resolve().parents[2] / "assets" / "app-icon" / "CartoVox-1024.png"


def render_icon(size: int = 1024) -> Image.Image:
    """The shared mark at ``size`` pixels square, RGBA with a clear surround."""
    with Image.open(MASTER) as source:
        image = source.convert("RGBA")
    if image.size != (size, size):
        image = image.resize((size, size), Image.Resampling.LANCZOS)
    return image


def generate_icons(output_dir: Path, platform: str | None = None) -> Path:
    """Create the icon format PyInstaller expects on the active platform."""
    platform = platform or sys.platform
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    source = render_icon()

    if platform.startswith("win"):
        destination = output_dir / "CartoVox.ico"
        source.save(
            destination,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                   (128, 128), (256, 256)],
        )
        return destination

    if platform == "darwin":
        destination = output_dir / "CartoVox.icns"
        # Pillow writes all standard Retina representations into the ICNS.
        # This is more portable than depending on iconutil's SDK-specific
        # validation of an intermediate .iconset directory.
        source.save(destination, format="ICNS")
        return destination

    destination = output_dir / "CartoVox.png"
    source.resize((512, 512), Image.Resampling.LANCZOS).save(destination)
    return destination


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("desktop/.build/icons")
    print(generate_icons(target))

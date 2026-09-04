# Atlas Studio app icon

`AtlasStudio-wordmark.jpg` is the logo as supplied: a compass rose over a
painted map inside a brass ring, with the ATLAS STUDIO wordmark beneath.

`AtlasStudio-1024.png` is the mark cut from it for use as an icon: the disc
of map and compass with the wordmark painted out and the ring redrawn at the
edge, on a transparent surround. Everything else here and under `web/` is a
resize of that one file: the smaller PNGs, the Windows ICO and the macOS
ICNS. `desktop/build/make_icons.py` regenerates the native icons from the
same master during packaging, so Windows shortcuts, the macOS application
bundle, the Linux desktop entry, the Atlas header, the browser tab, the
Apple touch icon and the web manifest all show the same mark.

To change the logo, replace the wordmark file and the 1024 master, then
re-derive the sizes; nothing draws the mark in code any more.

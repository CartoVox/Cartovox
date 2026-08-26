# Atlas Studio app icon

`AtlasStudio.svg` is the vector master. `AtlasStudio-1024.png` is the universal
raster master, while the smaller PNG, Windows ICO, and macOS ICNS files are
generated from the same code-native compass-globe in
`desktop/build/make_icons.py`.

The same mark appears in the Atlas header, browser tab, Apple touch icon, and
web manifest through the files under `web/`. Desktop release builds regenerate
their native icon during packaging, so Windows shortcuts, the macOS application
bundle, and the Linux desktop entry stay synchronized.

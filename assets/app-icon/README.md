# CartoVox app icon

**Provenance.** The logo was edited by the CartoVox author, who owns it and may
use it however they see fit (stated by the author on 23 September 2026). It is
part of the proprietary application listed in `docs/reference/licensing.md`.

`CartoVox-wordmark-dark.jpg` and `CartoVox-wordmark-light.jpg` are the logo as
supplied: a gold `C` monogram wrapped around a compass rose inside a graticule
ring, with the CARTOVOX wordmark beneath. It comes as two paintings rather than
one because the plate behind the gold belongs to the drawing — the dark lockup
carries a near-black plate, the light one a near-white plate — so each theme
shows the lockup that was painted for it.

`CartoVox-1024.png` is the mark cut from the dark lockup for use as an icon:
the monogram alone, square, with the surround keyed out. The dark plate inside
the compass ring is kept, because the ring encloses it — it is drawing, not
background — and it is what makes the mark read as a seal at taskbar sizes.
Keying is a flood fill inwards from the border, not a colour test, so nothing
enclosed is punched out.

Everything else here and under `web/` is a resize of the two lockups: the
smaller PNGs, the Windows ICO, the macOS ICNS, and the light-plate variants
`web/app-icon-light-192.png` and `web/brand-logo-light.png` that the parchment
theme swaps in. `desktop/build/make_icons.py` regenerates the native icons from
the 1024 master during packaging, so Windows shortcuts, the macOS application
bundle, the Linux desktop entry, the CartoVox header, the browser tab, the
Apple touch icon and the web manifest all show the same mark.

To change the logo, replace the two lockups and run

    python tools/brand_assets.py \
        assets/app-icon/CartoVox-wordmark-dark.jpg \
        assets/app-icon/CartoVox-wordmark-light.jpg

which re-derives every file listed above. Nothing draws the mark in code.
Note that `web/*.png` is gitignored except for an allow-list at the bottom of
`.gitignore`; a new brand file needs a line there or it will not ship.

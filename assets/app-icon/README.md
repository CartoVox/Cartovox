# CartoVox — Atlas Compass

The approved v3 identity uses a cartographic C, a folded gold atlas V and a
compass star. The display emblem adds terrain contours, survey ticks and a
quiet route. The compact icon omits those details to stay legible in the rail,
browser tab, Dock and taskbar.

The CartoVox author approved this AI-assisted vector design on 11 October 2026.
The editable masters were saved in VectorCraft. The outlined wordmark is based
on Newsreader with a bespoke V and adjusted spacing; the font's license is in
`web/vendor/fonts/OFL-Newsreader.txt`. These assets are part of the proprietary
application described in `docs/reference/licensing.md`.

## Masters

- `source/CartoVox-Atlas-Compass-v3.vectorcraft`: native horizontal logo.
- `source/CartoVox-App-Icon-v3.vectorcraft`: native compact app icon.
- `source/CartoVox-Atlas-Compass-{Primary,Reverse}.svg`: transparent horizontal
  lockups with outlined type.
- `source/CartoVox-App-Icon-v3.svg`: compact reverse mark on its teal plate.
- `CartoVox-1024.png`: raster icon master, exported at 1024px.
- `source/CartoVox-Welcome-{Primary,Reverse}.{svg,png}`: the same display emblem
  and wordmark stacked for the welcome screen's existing square logo slot.

Primary is for light backgrounds; Reverse is for dark backgrounds. The compact
icon keeps its teal plate in every theme. The SVGs contain editable vector paths
and do not require installed fonts or embedded images.

## App assets

Run this after exporting updated transparent PNG masters:

```sh
python3 tools/brand_assets.py
```

This regenerates the smaller PNGs, Windows ICO, macOS ICNS, web header and
favicon sizes, Apple touch icon, PWA icons, and both welcome logos. It resizes
the approved artwork without cropping or removing backgrounds. The original
painted JPEG sources have been retired; their history remains in Git.

`desktop/build/make_icons.py` also regenerates native icons from the 1024px
master during packaging. Existing installed applications receive these assets
when rebuilt; changing the source checkout does not modify an installed bundle.

The web PNG paths stay unchanged, preserving theme overrides and manifest
references. New files under `web/` need an exception in `.gitignore` to ship.

# Third-party notices

## Earth elevations

The offline Real Earth foundation samples the centres of a 1440 × 720
equirectangular grid at 0.25° from NOAA ETOPO 2022 v1 (ice surface).
Elevations are rounded to whole metres. Quick Earth resamples this same grid.

The optional offline import example in `web/assets/reference/` contains a
one-degree sample of NOAA ETOPO 2022 v1 ice-surface elevations, taken from
the 60 arc-second global grid. Rows are north to south and elevations are
metres above the EGM2008 geoid. It is an educational terrain input, not an
observed climate product. Sampling misses small islands and local peaks.

NOAA National Centers for Environmental Information. 2022: ETOPO 2022
15 Arc-Second Global Relief Model. DOI: https://doi.org/10.25921/fd45-gt74.
The one-degree sample was accessed on 19 October 2026 and the quarter-degree
sample on 9 December 2026. NOAA dedicates these data under CC0-1.0; see
https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ngdc.mgg.dem%3Aetopo_2022.
The adjacent JSON records the exact sampling request, orientation, checksum
and limitations. `tools/build_earth_example.py` reproduces the 1° example; pass
`--resolution 025deg` to reproduce the Real Earth foundation.

The optional Real Earth height packs (2 arc-minutes, 1 arc-minute and 30
arc-seconds) are not in the installer: an author downloads them from the
`real-earth-heights-v1` release of the public CartoVox releases repository
when they choose to. They hold NOAA ETOPO 2022 v1 ice-surface elevations
from the 30 arc-second global grid, in one-degree blocks with land north of
60° S; the 2′ and 1′ packs are the means of 4 × 4 and 2 × 2 30″ samples.
Elevations are whole metres above the EGM2008 geoid. Each pack's JSON
manifest records its size, SHA-256, sampling and this citation (ETOPO 2022,
above, CC0-1.0); the 30″ grid was accessed on 10 December 2026.
`tools/earth_height_packs.py` reproduces the packs.

## Observed Earth reference data

The Observed Earth data tool adapts the following sources. The shared
ETOPO elevation credit is given above. The companion manifest identifies
the source versions and the transformations applied to each dataset.

- TerraClimate v1.1, Abatzoglou, Dobrowski, Parks and Hegewisch (2018).
  CartoVox averages the 1991–2020 monthly minimum temperatures, maximum
  temperatures and precipitation and resamples the results. CC BY 4.0.
  [TerraClimate](https://www.climatologylab.org/terraclimate.html) ·
  [Publication](https://doi.org/10.1038/sdata.2017.191)
- Beck et al. (2023), *High-resolution (1 km) Köppen-Geiger maps for
  1901–2099 based on constrained CMIP6 projections*. CartoVox adapts the
  1991–2020 categorical map to its Earth grid. CC BY 4.0.
  [Dataset](https://doi.org/10.6084/m9.figshare.21789074.v2)
- M. Friedl and D. Sulla-Menashe, MODIS MCD12Q1 Collection 6.1, NASA
  Land Processes Distributed Active Archive Center. CartoVox aggregates
  the 2020 IGBP land-cover classes supplied through NASA GIBS.
  [Dataset](https://doi.org/10.5067/MODIS/MCD12Q1.061)
- M. L. Messager, B. Lehner, G. Grill, I. Nedeva and O. Schmitt (2016),
  HydroLAKES v1.0. CartoVox adapts the shorelines, surface elevations
  and names to the Quick and Full grids. CC BY 4.0.
  [Dataset and licence](https://www.hydrosheds.org/products/hydrolakes) ·
  [Publication](https://doi.org/10.1038/ncomms13603)
- NASA and NGA, SRTM Water Body Data v2.1. CartoVox samples the public-domain marine polygons where surveyed channels enter the sea. [USGS EROS](https://www.usgs.gov/centers/eros/science/usgs-eros-archive-digital-elevation-shuttle-radar-topography-mission-water)
- **SWOT River Database v17b** — Elizabeth H. Altenau, Tamlin M. Pavelsky, Michael T. Durand, Xiao Yang, Renato P. d. M. Frasson and Liam Bendezu (2025). CartoVox rasterizes reach geometry and downstream connections. [Dataset](https://doi.org/10.5281/zenodo.15299138), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- Natural Earth 1:10m physical vectors. CartoVox resamples the river
  courses and geographical names, and draws Real Earth's zoomed coastline
  from the land and minor-island polygons
  (`web/assets/reference/earth-coast-ne10m.npz`, cut by
  `tools/earth_coast_data.py`). Public domain.
  [Natural Earth terms](https://www.naturalearthdata.com/about/terms-of-use/)

The applicable [Creative Commons Attribution 4.0 International licence](https://creativecommons.org/licenses/by/4.0/)
permits redistribution and adaptation with attribution.

NCEP/NCAR Reanalysis 1 data provided by NOAA PSL, Boulder, Colorado, USA. CartoVox resamples these public-domain 1991–2020 monthly normals where land lacks complete TerraClimate coverage. [NOAA PSL](https://psl.noaa.gov/data/gridded/data.ncep.reanalysis.html)

## Earth's seasons by latitude (reality check)

The seasonal reality check reads `web/assets/reference/earth-zonal-seasons.json`,
2.5° latitude bands of Earth's monthly (wind speed: seasonal) means over sea,
coast and inland ground. `tools/build_earth_zonal_tables.py` reduces it from
the sources below, classified by the ETOPO 2022 quarter-degree land above; the
JSON records each file's URL, licence, citation and SHA-256. The raw data are
not shipped.

- NCEP/NCAR Reanalysis 1 (Kalnay et al. 1996, Bull. Amer. Meteor. Soc. 77,
  437–471): 2 m air temperature, sea-level pressure and 0.995-sigma winds,
  1991–2020 monthly long-term means. Data provided by the NOAA PSL, Boulder,
  Colorado, USA, from their website at https://psl.noaa.gov. Public domain.
- GPCP v2.3 monthly precipitation (Adler et al. 2018, Atmosphere 9, 138),
  1991–2020 long-term mean, from NOAA PSL. Public domain.
- NOAA OI SST V2 (Reynolds et al. 2002, J. Climate 15, 1609–1625),
  1991–2020 monthly long-term mean, from NOAA PSL. Public domain.
- ISCCP-H Basic HGM cloud amount (Young et al. 2018, Earth Syst. Sci. Data
  10, 583–593; Rossow and Schiffer 1999), 2007–2016, from NOAA NCEI. The
  files state "No constraints on data access or use."

## Measured landforms

Sculpt’s Landform tool places small heightfields cut from NOAA ETOPO 2022 v1
15 arc-second ice-surface elevations. Elevations are metres above the EGM2008
geoid, positive up. Each stamp is stored relative to the median of its own
border, so its edge sits on the ground under it. The Island outline tool
places coastlines from Natural Earth’s public-domain 1:10,000,000 land
polygons. Both ship in `web/assets/landforms/library.json`, with each stamp’s
name, place, bounding box, source, version and licence in that file.

NOAA National Centers for Environmental Information. 2022: ETOPO 2022
15 Arc-Second Global Relief Model. DOI: https://doi.org/10.25921/fd45-gt74.
NOAA dedicates these data under CC0-1.0. Natural Earth land is public domain
(https://www.naturalearthdata.com/). `tools/cut_landform_stamps.py` reproduces
the library from those sources. The app does not download them.

## Print colour profile

`assets/icc/FOGRA39L_coated.icc` (`_internal/assets/icc/` in an installed copy)
is the ISO Coated v2 (FOGRA39L) CMYK output profile from the OpenICC profile
set, as packaged in CTAN's `colorprofiles` bundle (version 20181105), copyright
Kai-Uwe Behrmann, Marti Maria, Photogamut, Graeme Gill and ColorSolutions
(basICColor). It is redistributed unmodified under the zlib/libpng licence,
whose full text ships beside it as `LICENSE-FOGRA39L.txt`, and the profile
itself states that it "is free of known copyright restrictions". A
"Print (CMYK)" atlas PDF is separated through it and embeds it as the file's
output intent; the licence covers the profile, not the PDFs you make with it.

CartoVox includes the third-party components listed below. Each is licensed to you
under its own terms, which apply to that component. Where a component's terms conflict
with the CartoVox End User License Agreement (`EULA.md`), that component's terms
govern that component.

This file is incorporated into the End User License Agreement by reference.

**CartoVox version:** CartoVox 1.2.1 (in development)
**Inventory generated:** 29 September 2026

---

## 1. How to read this file

- **Component** — the package or asset as it ships.
- **Where** — where it lives in an installed copy.
- **Licence** — the terms declared by the component's own distribution metadata.
- **Full text** — where the complete licence text is retained.

Every component below is redistributed **unmodified**. CartoVox does not patch,
relicense, or sublicense any of them.

---

## 2. Python runtime libraries

| Component | Version | Licence | Where |
|---|---|---|---|
| NumPy | 2.5.4 or later within 2.x (2.5.4 in the build inputs) | BSD-3-Clause (bundles 0BSD, MIT, Zlib, CC0-1.0 components) | `_internal/numpy/` |
| Pillow | 12.3.0 or later within 12.x (12.3.0 in the build inputs) | MIT-CMU (HPND) | `_internal/PIL/` |
| Matplotlib | 3.11.2 or later within 3.11 (3.11.2 in the build inputs) | Matplotlib licence (BSD-style, 1.3.0 and later) | `_internal/matplotlib/` |
| opencv-python-headless | 4.14.0.94 (pinned) | Apache-2.0 | `_internal/cv2/` |
| uharfbuzz (bundled HarfBuzz) | 0.56.3 (pinned) | Apache-2.0; HarfBuzz MIT-style copyright | `_internal/uharfbuzz*dist-info/licenses/`, `_internal/third-party-licenses/contextual/` |
| python-bidi (unmodified library) | 0.6.11 (pinned) | LGPL-3.0-or-later; embedded Rust components retain their own notices | `_internal/python_bidi*dist-info/licenses/` |
| pypdf | 6.20 or later within 6.x (6.20.1 in the build inputs) | BSD-3-Clause | `_internal/pypdf/` |
| pywebview | 5.4–6.x (6.2.1 in the build inputs) | BSD-3-Clause | `_internal/webview/` |
| cryptography | 50.0.2 (pinned) | Apache-2.0 or BSD-3-Clause | `_internal/cryptography*dist-info/licenses/` |
| pywinrt: winrt-runtime, winrt-Windows.Media.Ocr, winrt-Windows.Graphics.Imaging, winrt-Windows.Storage.Streams, winrt-Windows.Globalization, winrt-Windows.Foundation, winrt-Windows.Foundation.Collections | 3.2.1 (pinned), Windows builds only | MIT (Copyright (c) Microsoft Corporation; Copyright (c) 2021-2025 David Lechner) | `_internal/winrt/` |
| typing_extensions (required by winrt-runtime) | 4.12 or later, Windows builds only | PSF-2.0 | `_internal/` |
| CPython standard library | 3.14 (3.14.8 in the build inputs) | PSF-2.0 | `_internal/` |

Source-development requirements include version ranges. Release builds use the
exact platform-marked pins in `desktop/build/lock-py314.txt`; the build refuses
to freeze an environment whose installed versions differ from that lock.
The exact version of every component in an installed copy is recorded in the
CycloneDX software bill of materials that ships with it at
`_internal/build-provenance/sbom.cdx.json`; that file, not this table, is
authoritative for version numbers.

### 2.1 Components bundled inside the libraries above

Matplotlib, NumPy and Pillow each embed additional third-party material. Their own
licence files ship unchanged inside their packages and cover, at least:

- **Matplotlib** — AMS and BaKoMa Computer Modern fonts, ColorBrewer colour schemes
  (Apache-2.0), Qhull, STIX Fonts, Solarized, Yorick/Gist colour maps, and a
  ResizeObserver polyfill (CC0-1.0). See `_internal/matplotlib/LICENSE/`. It also ships
  the **DejaVu** fonts (Bitstream Vera and Arev font licences; the DejaVu changes are in
  the public domain), whose text is `_internal/matplotlib/mpl-data/fonts/ttf/LICENSE_DEJAVU`,
  and the STIX fonts (SIL OFL 1.1). CartoVox embeds subsets of DejaVu Serif and STIX
  General in the PDF files it writes, and ships locally generated DejaVu Serif and
  DejaVu Sans subsets for city SVG/PDF exports and canvas map lettering; see section
  5.2.
- **NumPy** — a small number of MIT, Zlib, 0BSD and CC0-1.0 sources, enumerated in
  `_internal/numpy/licenses/`.
- **Pillow** — its own `LICENSE` file retains the historical PIL notices.

### 2.2 Note on OpenCV and FFmpeg

The `opencv-python-headless` wheels bundle an FFmpeg build for video I/O. Those FFmpeg
binaries are distributed under LGPL-2.1-or-later with optional components under
GPL. CartoVox uses OpenCV for image analysis only and does not invoke FFmpeg, but
the binaries are present in the package. If you redistribute CartoVox, or if you
require a build without LGPL/GPL components, replace `opencv-python-headless` with a
build compiled without FFmpeg.

### 2.3 Libraries the components above depend on

These are installed because a library in the table above requires them. They ship
unmodified, as compiled modules or inside the application's Python archive, with their
distribution metadata where the packager keeps it.

| Component | Version | Licence | Needed by |
|---|---|---|---|
| contourpy | 1.4.0 | BSD-3-Clause | Matplotlib (also traces CartoVox's vector map bands) |
| cycler | 0.12.1 | BSD-3-Clause | Matplotlib |
| kiwisolver | 1.5.1 | BSD-3-Clause | Matplotlib |
| fontTools | 4.67.0 | MIT | Matplotlib (font subsetting for PDF) |
| pyparsing | 3.3.3 | MIT | Matplotlib |
| python-dateutil | 2.9.0.post0 | Apache-2.0 or BSD-3-Clause (dual) | Matplotlib |
| six | 1.17.0 | MIT | python-dateutil |
| packaging | 26.3 | Apache-2.0 or BSD-2-Clause (dual) | Matplotlib |
| bottle | 0.13.4 | MIT | pywebview |
| proxy_tools | 0.1.0 | MIT | pywebview |
| PyObjC (core, Cocoa, Quartz, Security, UniformTypeIdentifiers, WebKit) | 12.2.2, macOS builds only | MIT | pywebview |
| pythonnet and clr-loader | 3.2.1 and 0.3.1, Windows builds only | MIT | pywebview |
| cffi and pycparser | 2.1.1 and 3.11 | MIT and BSD-3-Clause | cryptography and clr-loader |
| QtPy | 2.4.3, Linux builds only | MIT | pywebview |

### 2.4 The application launcher

The installed application is packaged with **PyInstaller** 6.22.3. The small launcher
program it adds (the "bootloader") is licensed under the GNU General Public License
version 2 or later **with the PyInstaller bootloader exception**, which allows it to be
distributed with a program under any licence, including a proprietary one, provided the
bootloader itself is not modified. CartoVox uses it unmodified. PyInstaller's other parts
run only when a build is made and are not part of the installed application.

---

## 3. Desktop shell components (Linux builds)

| Component | Version | Licence | Where |
|---|---|---|---|
| PySide6, Essentials, Addons, WebEngine, Pdf and shiboken6 | 6.12.0 (WebEngine and Pdf 6.12.0.140) | LGPL-3.0-only, GPL-2.0-only, GPL-3.0-only, or commercial from The Qt Company | `_internal/PySide6/` and matching `_internal/*.dist-info/` |
| Qt 6 | 6.12.0 | LGPL-3.0-only, GPL-2.0-only, GPL-3.0-only, or commercial from The Qt Company | `_internal/PySide6/Qt/` |
| Qt WebEngine's Chromium code | Qt 6.12.0 bundle | BSD and other licences; the most restrictive bundled Chromium component is LGPL-2.1 | `_internal/PySide6/Qt/` |

macOS and Windows builds use the operating system's own web view and do **not**
include PySide6, PyQt6 or Qt. The frozen-build and installed-artifact checks reject
either Python Qt binding on those platforms.

### 3.1 The licence choice used by CartoVox

CartoVox uses the **LGPL-3.0-only** option for PySide6 and the Qt-specific portions of
Qt WebEngine. These components are separate shared libraries loaded by the Python
binding; CartoVox does not statically link, patch or rename them. Chromium material
inside Qt WebEngine remains under the licences recorded by Qt in its bundled
third-party notices.

The complete LGPL-3.0 and GPL-3.0 texts ship under
`_internal/third-party-licenses/qt/` from the reviewed, unmodified copies in
`desktop/legal/qt/`. PySide distribution metadata remains under
`_internal/*.dist-info/`, and Qt's third-party licence inventory remains under
`_internal/PySide6/`.

### 3.2 Replacement and relinking

The installed Debian application stores its replaceable Qt libraries under
`/opt/cartovox/_internal/PySide6/`; the portable build stores the same directory under
`CartoVox/_internal/PySide6/`. A recipient may copy the bundle, replace those LGPL
libraries with a compatible modified build, and run the resulting copy for the purpose
of debugging those modifications. CartoVox does not use integrity checks or access-key
logic to prevent that replacement. Back up the original bundle first because a
different ABI may fail to start and modified Qt builds are outside CartoVox support.

Source for the exact PySide6 and Qt release can be obtained from the Qt for Python
repository identified in the wheel metadata and from The Qt Company's Qt source
archives. EULA section 8.3 controls any conflict: the third-party terms prevail for
those components, including the rights to inspect, modify and relink the LGPL-covered
libraries. The proprietary EULA continues to govern CartoVox's own code and assets.

The candidate release still requires native verification of both Linux artifacts and
the Windows installer. This notice describes the selected source policy; it is not a
claim that an unverified installer passed those platform checks.

---

## 4. Bundled JavaScript

| Component | Version | Licence | Where |
|---|---|---|---|
| three.js | r186 (0.186.1) | MIT | `web/vendor/three.min.js` |
| marked | 15.0.12 | MIT | `web/vendor/marked.min.js` |
| ProseMirror (model, state, view, markdown, keymap, commands, history, inputrules, schema-list, dropcursor, gapcursor, transform) with orderedmap, rope-sequence and w3c-keyname | bundled | MIT | `web/vendor/atlas-editor.min.js` |
| markdown-it | 15.0.2 | MIT | `web/vendor/atlas-editor.min.js` |
| linkify-it, mdurl | bundled with markdown-it | MIT | `web/vendor/atlas-editor.min.js` |
| uc.micro, punycode.js | bundled with markdown-it | MIT | `web/vendor/atlas-editor.min.js` |
| entities | bundled with markdown-it | BSD-2-Clause | `web/vendor/atlas-editor.min.js` |

`web/vendor/atlas-editor.min.js` is built from `tools/atlas-editor/entry.js` with
esbuild; `tools/atlas-editor/package-lock.json` pins every bundled version, and the
bundle's first line names the main ones. `tools/atlas-editor/NOTICE.txt` records the
same attribution.

`web/vendor/three.min.js` is built the same way from `tools/three-bundle/entry.js`
(only the parts of three.js the 3D views use); `tools/three-bundle/package-lock.json`
pins the version, which the bundle's first line names, and
`tools/three-bundle/NOTICE.txt` records the attribution.

---

## 5. Bundled fonts

| Font | Role | Licence | Where |
|---|---|---|---|
| Archivo (variable, roman and italic) | Interface type | SIL OFL 1.1 | `web/vendor/fonts/Archivo-*.ttf` |
| DM Mono (Regular and Medium) | Figures, coordinates and folios | SIL OFL 1.1 | `web/vendor/fonts/DMMono-*.ttf` |
| Newsreader (variable, roman and italic) | Editorial serif | SIL OFL 1.1 | `web/vendor/fonts/Newsreader-*.ttf` |
| Cinzel (variable) | Display and wordmark | SIL OFL 1.1 | `web/vendor/fonts/Cinzel-Variable.ttf` |
| Atkinson Hyperlegible (regular, italic, bold, bold italic) | Write tab reading face (Braille Institute) | SIL OFL 1.1 | `web/vendor/fonts/AtkinsonHyperlegible-*.ttf` |
| OpenDyslexic (regular, italic, bold, bold italic) | Write tab reading face for dyslexic readers (Abbie Gonzalez) | SIL OFL 1.1, Reserved Font Name "OpenDyslexic" | `web/vendor/fonts/OpenDyslexic-*.otf` |

All seven TrueType files are the unmodified fonts distributed by the
[Google Fonts repository](https://github.com/google/fonts). Beside each sits a
WOFF2 conversion of the same file (identical outlines, axes and name table;
a Modified Version under the OFL only in format), which the dashboard loads
first. The complete, family-specific OFL 1.1 texts ship beside them as
`OFL-Archivo.txt`, `OFL-DMMono.txt`, `OFL-Newsreader.txt`, and `OFL-Cinzel.txt`, together with
source URLs and SHA-256 hashes for both forms in `web/vendor/fonts/README.md`.

Atkinson Hyperlegible comes from the same repository, with WOFF2 conversions made
the same way; its licence text is `OFL-AtkinsonHyperlegible.txt`. The town map's
lettering picker offers these bundled faces — CartoVox Serif, Capitals, Sans,
Legible and Script, from Newsreader, Cinzel, Archivo and Atkinson Hyperlegible —
and never downloads a font; the files already ship in `web/vendor/fonts/`. OpenDyslexic's
OpenType and WOFF2 files are the unmodified files published in
[its own repository](https://github.com/antijingoist/opendyslexic) — no conversion,
because its licence reserves the name for unmodified fonts — with its licence text
as `OFL-OpenDyslexic.txt`.

### 5.1 SIL Open Font License 1.1 — notice

The OFL 1.1 requires that the following be preserved. The full text is in the four
`OFL-*.txt` files named above.

> **PREAMBLE.** The goals of the Open Font License (OFL) are to stimulate worldwide
> development of collaborative font projects, to support the font creation efforts of
> academic and linguistic communities, and to provide a free and open framework in
> which fonts may be shared and improved in partnership with others.
>
> **PERMISSION & CONDITIONS.** Permission is hereby granted, free of charge, to any
> person obtaining a copy of the Font Software, to use, study, copy, merge, embed,
> modify, redistribute, and sell modified and unmodified copies of the Font Software,
> subject to the following conditions:
>
> 1. Neither the Font Software nor any of its individual components, in Original or
>    Modified Versions, may be sold by itself.
> 2. Original or Modified Versions of the Font Software may be bundled, redistributed
>    and/or sold with any software, provided that each copy contains the above
>    copyright notice and this license.
> 3. No Modified Version of the Font Software may use the Reserved Font Name(s) unless
>    explicit written permission is granted by the corresponding Copyright Holder.
> 4. The name(s) of the Copyright Holder(s) or the Author(s) of the Font Software shall
>    not be used to promote, endorse or advertise any Modified Version.
> 5. The Font Software, modified or unmodified, in part or in whole, must be distributed
>    entirely under this license, and must not be distributed under any other license.
>    The requirement for fonts to remain under this license does not apply to any
>    document created using the Font Software.

CartoVox does not alter the fonts' outlines, names or axes, ships each
under this licence in both forms, and does not sell them by themselves. The
requirement in condition 5 that fonts "must not be distributed under any other license"
applies to the font files only, and does not extend to maps, documents, or other output
you create with CartoVox.

### 5.2 Fonts inside the files CartoVox writes

PDF files CartoVox writes (the vector map and the bound atlas) embed subsets of fonts
that ship with Matplotlib: DejaVu Serif (Bitstream Vera and Arev font licences) and
STIX General (SIL OFL 1.1). The browser city SVG and PDF exports carry locally generated
DejaVu Serif and DejaVu Sans subsets from the same source, with their licence text at
`web/vendor/fonts/LICENSE_DEJAVU.txt`; the canvas map lettering loads the same subsets
as a last face. All these licences allow the fonts to be embedded in documents that are
sold or distributed; the fonts remain under their licences and the documents do not.
Other SVG files CartoVox writes name the fonts they ask for (for example Georgia, then a
generic serif) and embed none, so nothing of a system font is copied into them.

---

## 6. Full MIT licence text

Applies to three.js, marked, ProseMirror, markdown-it, pywinrt (Windows builds),
fontTools, pyparsing, six, bottle, proxy_tools, PyObjC (macOS builds), pythonnet,
clr-loader and cffi (Windows builds), QtPy (Linux builds), and the MIT-licensed
components of NumPy and Matplotlib.

```
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

Copyright notices: three.js © 2010–2026 three.js authors · marked © 2011–2025
Christopher Jeffrey · ProseMirror, orderedmap, rope-sequence and w3c-keyname © Marijn
Haverbeke and others · markdown-it and mdurl © Vitaly Puzrin and Alex Kocharin ·
linkify-it © Vitaly Puzrin · uc.micro and punycode.js © Mathias Bynens.

---

## 7. Full BSD-3-Clause licence text

Applies to NumPy, pypdf, pywebview, contourpy, cycler, kiwisolver, pycparser (Windows
builds), and python-dateutil (which may also be used under Apache-2.0).

```
Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its contributors
   may be used to endorse or promote products derived from this software
   without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
```

### entities (BSD-2-Clause)

markdown-it decodes HTML entities with the entities package, bundled in
`web/vendor/atlas-editor.min.js` under this licence:

```
Copyright (c) Felix Böhm
All rights reserved.

Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

Redistributions of source code must retain the above copyright notice, this list
of conditions and the following disclaimer.

Redistributions in binary form must reproduce the above copyright notice, this
list of conditions and the following disclaimer in the documentation and/or other
materials provided with the distribution.

THIS IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS
OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT
SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT,
INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY,
WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS, EVEN IF ADVISED OF THE POSSIBILITY OF
SUCH DAMAGE.
```

---

## 8. Other licences referenced

These are not reproduced here because their full texts ship with their packages. Each
is a permissive, non-copyleft licence except where noted in section 3.

| Licence | Applies to | Full text location |
|---|---|---|
| MIT-CMU / HPND | Pillow | `_internal/PIL/LICENSE.txt` |
| Matplotlib licence (BSD-style) | Matplotlib | `_internal/matplotlib/LICENSE/LICENSE` |
| Apache-2.0 | OpenCV, ColorBrewer schemes | `_internal/cv2/LICENSE.txt` |
| PSF-2.0 | CPython | `_internal/` Python licence |
| SIL OFL 1.1 | Archivo, DM Mono, Newsreader, Cinzel, STIX, Computer Modern | `web/vendor/fonts/OFL-*.txt` |
| zlib/libpng | FOGRA39L coated CMYK profile (OpenICC) | `_internal/assets/icc/LICENSE-FOGRA39L.txt` |
| Qhull | Matplotlib | `_internal/matplotlib/LICENSE/LICENSE_QHULL` |
| CC0-1.0 | ResizeObserver polyfill | `_internal/matplotlib/LICENSE/` |
| Bitstream Vera and Arev font licences | DejaVu fonts; the bundled city fallback subsets | `_internal/matplotlib/mpl-data/fonts/ttf/LICENSE_DEJAVU`, `web/vendor/fonts/LICENSE_DEJAVU.txt` |
| Apache-2.0 or BSD-2-Clause | packaging | its distribution metadata |
| GPL-2.0-or-later with the PyInstaller bootloader exception | PyInstaller bootloader | https://github.com/pyinstaller/pyinstaller/blob/develop/COPYING.txt |
| LGPL-3.0-only and GPL-3.0-only | PySide6 and Qt 6 (Linux builds only) | `_internal/third-party-licenses/qt/` |
| BSD and other Chromium notices | Qt WebEngine (Linux builds only) | `_internal/PySide6/Qt/resources/` and matching distribution metadata |

---

## 9. Maintaining this file

This inventory must be regenerated whenever a dependency is added, removed, or has a
version range that resolves differently. The packaged build embeds a CycloneDX software
bill of materials at `_internal/build-provenance/sbom.cdx.json`; that SBOM should carry
the same licence identifiers as this file.

See `docs/reference/licensing.md` for the maintainer checklist and the outstanding
items that must be closed before CartoVox is sold.


### Contextual lettering libraries and fonts

Offline map captions use the unmodified uharfbuzz and python-bidi libraries.
Their distribution metadata and full licence texts ship with the application;
HarfBuzz's complete copyright notice and exact version/source references are
retained in `third-party-licenses/contextual/`. The python-bidi source is at
<https://github.com/MeirKriheli/python-bidi/tree/v0.6.11>. Its LGPL terms allow
use, modification and replacement of that library; they do not replace the
CartoVox licence for other code. The LGPL text and incorporated GPL text are
both retained in the library's `dist-info/licenses` directory.

Noto Sans Arabic, Devanagari, Hebrew, Thai and Khmer caption fallbacks are
unmodified SIL OFL fonts. `web/vendor/fonts/contextual-sources.json` records
the exact upstream files and hashes; family-specific full OFL texts are kept
beside the fonts. These fonts do not replace the interface's existing faces.

## Real Earth physical names

Natural Earth 1:10m physical labels (geographic regions v5.0.0 and marine
areas v5.1.0), lakes v5.0.0, rivers and lake centerlines v5.0.0, geographic
regions elevation points v5.0.0, geographic regions points v5.0.0 and
glaciated areas v5.0.0 supply the names and geometry in
`web/assets/reference/earth-physical-names.npz`: continents, ranges, deserts,
peaks, plateaus, basins, plains and other regions, islands, capes, seas,
oceans, lakes, rivers and glaciers.
All are [public domain](https://www.naturalearthdata.com/about/terms-of-use/).
`tools/build_earth_names.py` rasterizes the major physical features from
those seven local GeoJSON layers. The bundled lookup uses the Natural Earth
quick-start feature service in WGS84, generalized to 0.035° and rounded to
three decimals. Only simulated features that match those locations are named.

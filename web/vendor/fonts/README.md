# Dashboard type

CartoVox bundles its dashboard typography locally. The browser never asks
Google Fonts or another remote host for a stylesheet or font file, and the
intended hierarchy does not depend on fonts installed on the tester's machine.

The TrueType files are the unmodified fonts distributed by the
[Google Fonts repository](https://github.com/google/fonts) (Newsreader and
Cinzel fetched 2026-08-26; Archivo and DM Mono fetched 2026-09-16):

| role | bundled file | variable axes | SHA-256 |
|---|---|---|---|
| interface | `Archivo-Variable.ttf` | width 62–125; weight 100–900 | `0e094a7d3c7c4c25cf1310c4b30014f1dae9332220b1c2c88f4fa996f0b05053` |
| interface italic | `Archivo-Italic-Variable.ttf` | width 62–125; weight 100–900 | `305d13b4eb80e62f7d517f78d7c045250d977552a420f2dbed906f314e761305` |
| figures (regular) | `DMMono-Regular.ttf` | static | `55b4c98f123daebb3ed27947ba47b2af00554fc6284d639a540bcef5e6258ad2` |
| figures (medium) | `DMMono-Medium.ttf` | static | `fd327daf461db87b44a87def475d251bf03b997f7c07d9680592d75dbbfaad0b` |
| editorial serif | `Newsreader-Variable.ttf` | optical size 6–72; weight 200–800 | `8a08d13f8a6c0d51be379a60af84f945f65369a67e509ee3c3bdcc421254d7c1` |
| editorial serif italic | `Newsreader-Italic-Variable.ttf` | optical size 6–72; weight 200–800 | `796668611f80b64d5adf182fde3b6f29ed83b4e7cbec7b96937e84ac01364792` |
| display and wordmark | `Cinzel-Variable.ttf` | weight 400–900 | `f4d83d34d1f6c741193e4acf4b3dff9531e5a67b6aa65228d00a7db72a4e0f34` |

The exact source directories are
[Archivo](https://github.com/google/fonts/tree/main/ofl/archivo),
[DM Mono](https://github.com/google/fonts/tree/main/ofl/dmmono),
[Newsreader](https://github.com/google/fonts/tree/main/ofl/newsreader), and
[Cinzel](https://github.com/google/fonts/tree/main/ofl/cinzel). Each family is
licensed under the SIL Open Font License 1.1; the complete family-specific
license texts are retained beside the font files as `OFL-Archivo.txt`,
`OFL-DMMono.txt`, `OFL-Newsreader.txt`, and `OFL-Cinzel.txt`.

Beside each TrueType file sits a WOFF2 conversion of it, made with fontTools
4.62.1 (`TTFont(path).flavor = "woff2"`; Newsreader and Cinzel on 2026-09-11,
Archivo and DM Mono on 2026-09-16): the same outlines, name table, axes and
every glyph, compressed with Brotli to less than half the bytes. The browser
loads the WOFF2 and falls back to the TrueType file. A format conversion is a
Modified Version under the OFL; none of the four families declares a Reserved
Font Name, and the licence texts ship beside both forms.

| bundled file | bytes | SHA-256 |
|---|---|---|
| `Archivo-Variable.woff2` | 189,240 | `10c694254a982f70386c6d61b9a920722fd84dd360ac7901bb9ebef5fc3ae22e` |
| `Archivo-Italic-Variable.woff2` | 213,744 | `9f986e0815275e2f17d092d4fec8090e6fd291bec4e49a1f6c3d30f64ebde906` |
| `DMMono-Regular.woff2` | 20,676 | `4d52272fd942b5230dfe349211200a619b4efa2e57cc099c22f6e66ec033a38c` |
| `DMMono-Medium.woff2` | 20,816 | `238a4100d55a9e02e56c8e349db5a9b38cd1a25f681bf9e9e114a2c771a30400` |
| `Newsreader-Variable.woff2` | 215,680 | `8fd11a940a645467c2adc6504eaa693de9fbfe744cb9db1577edfe1f52db2144` |
| `Newsreader-Italic-Variable.woff2` | 239,000 | `bd937fed3e78cf14a0d583e4c5dfb22e0a9954e752628ffee36b178dd36583f5` |
| `Cinzel-Variable.woff2` | 47,964 | `e89c74f119ede3ebc752d35d77b8551f558cf9c88755c9a11a7a49d8f3714d73` |

`web/styles.css` is the only place that declares the local `@font-face` rules.
System serif and sans-serif names remain at the end of each stack as a visible
failure mode for an incomplete development checkout, not as the normal product
appearance.


## City map fallback faces

The city SVG/PDF exports and canvas map lettering use `CartoVoxFallbackSerif.woff2`
and `CartoVoxFallbackSans.woff2` after the style's own bundled face. They are
subsets of the DejaVu Serif and DejaVu Sans faces that ship with Matplotlib,
made locally with fontTools 4.67 from Matplotlib's `DejaVuSerif.ttf` and
`DejaVuSans.ttf`; they cover ASCII, Latin-1, Latin Extended-A/B, IPA
Extensions, spacing modifiers, combining marks and Latin Extended Additional.
The unmodified licence text is `LICENSE_DEJAVU.txt` beside them. The matching
`.ttf` files are the same subsets, embedded by the browser PDF sink; the
`.json` files carry their glyph ids and widths for that writer.

| bundled file | bytes | SHA-256 |
|---|---|---|
| `CartoVoxFallbackSerif.woff2` | 50,488 | `5c6de096e81673176f720160d9ed7fa5c1e61580afb7de73de413feaa57ec09b` |
| `CartoVoxFallbackSans.woff2` | 61,988 | `ee600507ba9a6f630668017873a6ea921b34c3eb103fec9a2dfedd1f1fe41ad0` |
| `CartoVoxFallbackSerif.ttf` | 122,728 | `faf0193d4b16ba83058bd20e8a635135a754fdefa2ae0398092a062cb0796862` |
| `CartoVoxFallbackSans.ttf` | 149,932 | `9317d0325ad017b079c6f88257df6507e5f0afffd4d4305741b12de742eb6eb4` |

## Reading faces for the Write tab

Two faces are offered in the manuscript's font choices for readers who find
the book faces hard going: **Atkinson Hyperlegible** (Braille Institute of
America; distinct letterforms for low-vision readers) and **OpenDyslexic**
(Abbie Gonzalez; weighted letter bottoms). Both are SIL Open Font License 1.1.
They are declared in `web/styles.css` with the rest and are only fetched when a
page uses them.

- Atkinson Hyperlegible: the four static TrueType files from
  [google/fonts ofl/atkinsonhyperlegible](https://github.com/google/fonts/tree/main/ofl/atkinsonhyperlegible),
  fetched 2026-09-26, version 1.006, licence `OFL-AtkinsonHyperlegible.txt`
  (no Reserved Font Name). The WOFF2 files beside them are fontTools 4.62.1
  conversions made the same way as the families above.
- OpenDyslexic: the four OpenType and four WOFF2 files from
  [antijingoist/opendyslexic `compiled/`](https://github.com/antijingoist/opendyslexic/tree/master/compiled),
  fetched 2026-09-26, licence `OFL-OpenDyslexic.txt`. Its licence reserves the
  name "OpenDyslexic", so both forms are the upstream files byte for byte;
  nothing here is converted or subset.

| bundled file | bytes | SHA-256 |
|---|---|---|
| `AtkinsonHyperlegible-Regular.ttf` | 54,348 | `7fb917c89019896d0b52ee84b7cbb3304c18cb90b19a62f5e32712bd23e97669` |
| `AtkinsonHyperlegible-Regular.woff2` | 23,220 | `3b49338c815f21270ebad042893f91427135b6dce527473d958a1a0d40910834` |
| `AtkinsonHyperlegible-Italic.ttf` | 54,892 | `021beda4d3c6edfc78872e436d74009f9a1bcb294331908fe5747c61d3dcc514` |
| `AtkinsonHyperlegible-Italic.woff2` | 24,800 | `a81b835f0c68911f7298a62ed73717d2ccc6619c75965401de1b18712ac8bad5` |
| `AtkinsonHyperlegible-Bold.ttf` | 55,256 | `5a3b0c8cc8ca545155150b4512a1fa248298df121c50d6557e651e61fbdab92f` |
| `AtkinsonHyperlegible-Bold.woff2` | 23,792 | `e86e3069048ff7acf9c6340ae64074ba1aacf8b5be93428ad36c94a0a043d5ee` |
| `AtkinsonHyperlegible-BoldItalic.ttf` | 55,288 | `7a46f1b0ef2f64b61065c1a6b5a11fcb9b019b44062d88ba121a083cc39e86bf` |
| `AtkinsonHyperlegible-BoldItalic.woff2` | 25,144 | `80e6c69414fefebfa4079ed1b27139f2f57ec5cd0b50a57c88a04aeec3697f0c` |
| `OpenDyslexic-Regular.otf` | 175,872 | `32f5840fb2bf844bdabafe372591ddfb9286e98117f5b21950aaf54ea856919a` |
| `OpenDyslexic-Regular.woff2` | 103,336 | `0441bc21071e42db57c217f93fbc48d3b55a2987c02814c94dc93621c42e8695` |
| `OpenDyslexic-Italic.otf` | 190,448 | `dfa0185bb0d47cb76cb5d082531822d0dca03152f5b6ec6c9f6e3f8d00b71782` |
| `OpenDyslexic-Italic.woff2` | 107,968 | `b18685dcb99b4ba903549d215c0ae2ab39a5087097614fd4100ae6d387332b47` |
| `OpenDyslexic-Bold.otf` | 184,472 | `5d690ea4c87ccb0d5d5d81487826a395e9b20a6c1d606f1f262c060d2bef4f03` |
| `OpenDyslexic-Bold.woff2` | 108,068 | `b534a0b84ef3cca941ebdb506ce3f4e0010aa4ef881271bac8b6959dbf694fbf` |
| `OpenDyslexic-BoldItalic.otf` | 235,788 | `95894a308f534d152ce96fb764caddded0d56a82d67d4686eb1fb900368228ee` |
| `OpenDyslexic-BoldItalic.woff2` | 117,844 | `d055755690b99774a69e90600d1efc60b99ce05b3092155165609453b4b81c34` |

## Packaging contract

`desktop/build/cartovox.spec` includes the complete `web/` directory in
macOS, Windows, and Linux builds. `desktop/build/build.py` then compares every
source dashboard asset with the frozen copy byte-for-byte, including every
font file and licence in this directory. The release workflow also opens each platform's
finished application or installer and checks these files explicitly.

The separate `assets/fonts/` directory controls type drawn onto illustrated
atlas plates. Those optional author-supplied fonts do not affect the dashboard.


## Contextual map captions

Noto Sans Arabic, Devanagari, Thai and Khmer variable TrueType fonts and the
regular Noto Sans Hebrew face
are bundled unchanged for offline caption shaping. Each has its own retained
`OFL-NotoSans*.txt` licence; `contextual-sources.json` records the pinned
Google Fonts commit, exact upstream URLs and SHA-256 digests. These faces are
map-lettering fallbacks and do not change the interface font. Fonts without
a covered glyph are refused rather than replaced by empty boxes.

## Delta V9 interface subsets

The seven Archivo, DM Mono, Newsreader and Cinzel faces also have `-UI.woff2`
companions. These retain Latin/Latin Extended-A for all six interface locales,
combining accents, punctuation, math/unit symbols and presentation ligatures.
`web/styles.css` selects them with `unicode-range`; each original full face
covers its remaining cmap codepoints through a disjoint range. Unsupported
characters continue to the existing font-family fallbacks without downloading
an original face that also lacks them. Vietnamese and other covered extended
text still request the original locally. Atkinson Hyperlegible, OpenDyslexic,
contextual Noto fonts and the original TrueType/export faces are unchanged.
The Library's italic preload targets its subset.

Regenerate with `python3 scripts/subset_ui_fonts.py`, or verify without edits
using `--check`, in the gate environment: fontTools 4.67.0 from the release lock
and Brotli 1.2.0 from `requirements-test.txt`.
`ui-subsets.json` records source/output hashes, coverage and sizes. The generator
keeps hinting, relevant OpenType layout closure, all layout features, names,
licence metadata and variable axes; all existing OFL notices ship alongside it.
See [fontTools subsetting documentation](https://fonttools.readthedocs.io/en/latest/subset/index.html)
and the [CSS unicode-range descriptor](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/@font-face/unicode-range).

All seven subsets total 806,368 bytes versus 947,120 for their full WOFF2 faces.
In the checked Library fixture, five requested faces total 588,332 bytes versus
685,412 with prior full-face declarations: 97,080 fewer bytes (14.2%). This
reduces font response bodies on initial load, not installed size: keeping the
originals adds the 806,368 subset bytes to shipped assets. Browser timing,
native startup and installer size are separate measurements.

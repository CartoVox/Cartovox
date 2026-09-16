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

## Packaging contract

`desktop/build/cartovox.spec` includes the complete `web/` directory in
macOS, Windows, and Linux builds. `desktop/build/build.py` then compares every
source dashboard asset with the frozen copy byte-for-byte, including all fourteen
font files and all four licenses. The release workflow also opens each platform's
finished application or installer and checks these files explicitly.

The separate `assets/fonts/` directory controls type drawn onto illustrated
atlas plates. Those optional author-supplied fonts do not affect the dashboard.

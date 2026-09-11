# Dashboard type

Atlas Studio bundles its dashboard typography locally. The browser never asks
Google Fonts or another remote host for a stylesheet or font file, and the
intended hierarchy does not depend on fonts installed on the tester's machine.

The TrueType files are the unmodified variable fonts distributed by the
[Google Fonts repository](https://github.com/google/fonts) on 2026-08-26:

| role | bundled file | variable axes | SHA-256 |
|---|---|---|---|
| interface | `Inter-Variable.ttf` | optical size 14–32; weight 100–900 | `29160a80ff49ddcab2c97711247e08b1fab27a484a329ce8b813d820dc559031` |
| editorial serif | `Newsreader-Variable.ttf` | optical size 6–72; weight 200–800 | `8a08d13f8a6c0d51be379a60af84f945f65369a67e509ee3c3bdcc421254d7c1` |
| editorial serif italic | `Newsreader-Italic-Variable.ttf` | optical size 6–72; weight 200–800 | `796668611f80b64d5adf182fde3b6f29ed83b4e7cbec7b96937e84ac01364792` |
| display and wordmark | `Cinzel-Variable.ttf` | weight 400–900 | `f4d83d34d1f6c741193e4acf4b3dff9531e5a67b6aa65228d00a7db72a4e0f34` |

The exact source directories are
[Inter](https://github.com/google/fonts/tree/main/ofl/inter),
[Newsreader](https://github.com/google/fonts/tree/main/ofl/newsreader), and
[Cinzel](https://github.com/google/fonts/tree/main/ofl/cinzel). Each family is
licensed under the SIL Open Font License 1.1; the complete family-specific
license texts are retained beside the font files as `OFL-Inter.txt`,
`OFL-Newsreader.txt`, and `OFL-Cinzel.txt`.

Beside each TrueType file sits a WOFF2 conversion of it, made on 2026-09-11
with fontTools 4.62.1 (`TTFont(path).flavor = "woff2"`): the same outlines,
name table, axes and every glyph, compressed with Brotli to less than half
the bytes. The browser loads the WOFF2 and falls back to the TrueType file.
A format conversion is a Modified Version under the OFL; none of the three
families declares a Reserved Font Name, and the licence texts ship beside
both forms.

| bundled file | bytes | SHA-256 |
|---|---|---|
| `Inter-Variable.woff2` | 350,464 | `35e2ad0a8572099e74b390e1f7ba31ee5d1d8393e88418dc2ca8dae3b12abf39` |
| `Newsreader-Variable.woff2` | 215,680 | `8fd11a940a645467c2adc6504eaa693de9fbfe744cb9db1577edfe1f52db2144` |
| `Newsreader-Italic-Variable.woff2` | 239,000 | `bd937fed3e78cf14a0d583e4c5dfb22e0a9954e752628ffee36b178dd36583f5` |
| `Cinzel-Variable.woff2` | 47,964 | `e89c74f119ede3ebc752d35d77b8551f558cf9c88755c9a11a7a49d8f3714d73` |

`web/styles.css` is the only place that declares the local `@font-face` rules.
System serif and sans-serif names remain at the end of each stack as a visible
failure mode for an incomplete development checkout, not as the normal product
appearance.

## Packaging contract

`desktop/build/atlas_studio.spec` includes the complete `web/` directory in
macOS, Windows, and Linux builds. `desktop/build/build.py` then compares every
source dashboard asset with the frozen copy byte-for-byte, including all eight
font files and all three licenses. The release workflow also opens each platform's
finished application or installer and checks these files explicitly.

The separate `assets/fonts/` directory controls type drawn onto illustrated
atlas plates. Those optional author-supplied fonts do not affect the dashboard.

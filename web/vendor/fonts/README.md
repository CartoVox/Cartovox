# Dashboard type

Atlas Studio bundles its dashboard typography locally. The browser never asks
Google Fonts or another remote host for a stylesheet or font file, and the
intended hierarchy does not depend on fonts installed on the tester's machine.

These are the unmodified variable TrueType files distributed by the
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

`web/styles.css` is the only place that declares the local `@font-face` rules.
System serif and sans-serif names remain at the end of each stack as a visible
failure mode for an incomplete development checkout, not as the normal product
appearance.

## Packaging contract

`desktop/build/atlas_studio.spec` includes the complete `web/` directory in
macOS, Windows, and Linux builds. `desktop/build/build.py` then compares every
source dashboard asset with the frozen copy byte-for-byte, including all four
fonts and all three licenses. The release workflow also opens each platform's
finished application or installer and checks these files explicitly.

The separate `assets/fonts/` directory controls type drawn onto illustrated
atlas plates. Those optional author-supplied fonts do not affect the dashboard.

# Type for the atlas plates

This folder affects lettering rendered into illustrated map images only. The
dashboard's bundled Inter, Newsreader, and Cinzel files and their licenses live
under `web/vendor/fonts/`.

Drop TrueType files in this directory and every plate picks them up, on any
machine, with no code change. `world/atlas.py` looks here **first**, before the
host's font library and before the faces matplotlib installs.

Filenames are matched exactly. The names the renderer looks for:

| role | filenames, in order of preference |
|---|---|
| display (continents, realms, ranges, cartouche) | `EBGaramond-SemiBold.ttf`, `Cinzel-Regular.ttf`, `IMFellEnglish-Regular.ttf`, `EBGaramond-Regular.ttf` |
| body (settlements, apparatus) | `EBGaramond-Regular.ttf`, `IMFellEnglish-Regular.ttf`, `Cinzel-Regular.ttf` |
| italic (all water) | `EBGaramond-Italic.ttf`, `IMFellEnglish-Italic.ttf` |

All three are SIL Open Font License faces and redistributable:

- EB Garamond — <https://github.com/octaviopardo/EBGaramond12>
- IM Fell English — <https://github.com/theleagueof/im-fell-types>
- Cinzel — <https://github.com/NDISCOVER/Cinzel>

Nothing is bundled here in the repository, because fetching a font is a
download and that is the author's call, not the generator's. Without these
files the renderer falls back to the host's serifs (Didot / Georgia on macOS)
and finally to the STIXGeneral and DejaVu Serif faces that ship inside
matplotlib — which is already a dependency, so a plate never degrades to
Pillow's bitmap default and never silently loses its italics.

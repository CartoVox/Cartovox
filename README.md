# CartoVox

**CartoVox — created by [Harsit Upadhya](https://github.com/harsit14).**

CartoVox is a desktop fantasy-world generator and worldbuilding studio. It
simulates a planet from its tectonic history upward (plates, mountains,
seasonal climate, ocean currents, rivers, lakes, soils, biomes, settlement,
realms, roads and history), draws it as maps and printed atlases in many
cartographic styles, and gives you a place to write the book that is set in
it, checked against the world. It runs entirely on your own computer: no
account, no generative AI, and your worlds never leave the machine.

## Status

CartoVox 1.3.1 is the final release by the original author. The project is
not maintained: there will be no further releases, fixes or support from the
original author. The source is published so that anyone can keep using,
studying, changing and building it under the licence below.

## Run from source

CartoVox runs on macOS 14 or later, Windows 10 or later and 64-bit Linux
desktops. You need **Python 3.14** (the release was built and tested with CPython
3.14), a C compiler for the optional native kernel, and Node.js only if you
want to run the browser-module tests.

```sh
python3.14 -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
# Optional, but builds are several times faster with it: compile the native
# climate and hydrology kernel into native/atlas_transport.
python desktop/build/build.py --transport-kernel
python studio.py --port 8080
```

Then open <http://127.0.0.1:8080/> in a browser. Worlds are saved under
`worlds/` beside the checkout; set `CARTOVOX_DATA_DIR` to keep them somewhere
else. To install the exact library versions the release shipped with, add
`-c desktop/build/constraints-py314.txt` to the `pip install` line.

The desktop window (instead of a browser tab) needs the desktop extras:

```sh
pip install -r desktop/requirements.txt
python -m desktop.launcher
```

Automatic update checks are off by default. A fork that publishes its own
signed releases can point the updater at its own feed: see the comment above
`REPOSITORY` in `desktop/update_manifest.py`.

## Tests

```sh
pip install -r requirements-test.txt
python -m pytest -q tests                 # the unit suite
ATLAS_E2E=1 python -m pytest -q tests/e2e # browser journeys (needs Playwright)
```

See `tests/README.txt` for the suite's conventions. The visual baselines are
recorded on your own machine the first time they run.

## Build installers

`desktop/build/build.py` freezes the app with PyInstaller and, with
`--installer`, wraps it in a macOS DMG, a Windows Setup (NSIS) or a Debian
package; `--linux-appimage` and `--linux-portable` make the other Linux
packages (`scripts/build_linux_portable.sh` runs the portable build in a
container). Install the pinned build tools first:

```sh
pip install -r desktop/build/requirements.txt
python desktop/build/build.py --installer
```

Builds are unsigned unless you set your own signing credentials (see
`desktop/build/signing.py`). An installer you build must carry your own name
and icon if you have changed the program (see "Name and logo" below).

## Licence

CartoVox — Copyright (C) 2026 Harsit Upadhya.

- The source code is licensed under the **GNU Affero General Public License,
  version 3 or later** (`LICENSE`). If you distribute CartoVox or a modified
  version, or let people use a modified version over a network, you must
  offer them its complete source under the same licence.
- CartoVox's own artwork and data are licensed under **CC BY 4.0**
  (`LICENSE-ASSETS.md`), except the logo and app icon.
- Third-party components keep their own licences (`THIRD-PARTY-NOTICES.md`).
- Additional term under AGPL-3.0 section 7(e): CartoVox declines to grant
  rights under trademark law for the CartoVox name, logo and app icon
  (`TRADEMARKS.md`).

The worlds, maps and writing you make with CartoVox are yours.

## Name and logo

"CartoVox", the CartoVox logo and the app icon are trademarks of Harsit
Upadhya. Neither licence grants any right to use them. A modified version
must use a different name and must not use the logo or icon; it may say it is
"based on CartoVox by Harsit Upadhya". See `TRADEMARKS.md`.

## No support

This source is provided as is, without warranty (sections 15 and 16 of the
AGPL). Issues and pull requests are not monitored.

## About the author

CartoVox was created, designed and developed by Harsit Upadhya
([github.com/harsit14](https://github.com/harsit14)). Contributors are listed
in `AUTHORS.md`.

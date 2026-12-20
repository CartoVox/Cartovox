# CartoVox — Fantasy World Generator

**CartoVox simulates a planet from its tectonic history upward, draws it as a
printed atlas, lets you write your novel inside it, and checks that the two
never disagree.**

1. **It simulates a real planet** — plates to rain shadows to rivers to
   farmland. Click any place on the map and ask it why it is wet or dry.
2. **It draws a printed atlas** — eight cartographic styles, from Tolkien
   sepia to Swiss analytical relief, and named publication plates at up to
   4800 × 2721.
3. **It writes the book beside the world** — and checks the two against each
   other: rename a settlement once and the dossier, routes and Compendium
   follow, and Write's checks report names your book misspells and journeys
   it makes too fast for the distance.
4. **It is yours** — it runs on your own computer with no account and no
   generative AI, your worlds never leave it, and everything you make is yours
   to publish and sell.

It is one simulation with many views of it, not a bundle of tools: the river
on the relief map is the same river in the drainage view, the gazetteer and
the GeoJSON export. If you have an hour, the
[first hour with CartoVox](docs/reference/first-hour.md) walks you through it
in nine steps, each ending on something to look at.

Describe the world you want: CartoVox searches for it, simulates its physics,
and hands you an illustrated atlas, a naming system, a history, and a place to
write the book.

Most generators give you the first random landmass and wish you luck. CartoVox takes
a written brief — *three continents around a contested sea*, *a cold world with a
drowned interior* — searches reproducible seeds against it, and then simulates
the winner from plate tectonics upward: climate, ocean currents, rivers, biomes,
soils, resources, settlement, realms, roads, and history. Every number in the
dossier is measured from that simulation, not invented.

CartoVox runs locally. Your worlds stay on your computer.

![The Create workspace](docs/screenshots/dashboard-create.jpg)

## What it is

**A world simulator.** One seed and one configuration produce a spherical planet
with moving plates and a real geological history. Elevation, seasonal climate,
precipitation, drainage basins, soils, and biomes all follow from the same causal
chain, and you can inspect any link in it by clicking a cell.

**An illustrated atlas.** The same world can be drawn as a published-quality map
in styles that range from a sepia hand-drawn survey to a modern colour atlas,
with named publication plates at up to 4800 × 2721 and a no-label painting base
for your own artwork.

**A writing workspace.** Names come from a language-aware naming system, history
becomes a Chronicle you can play forward, and the manuscript word processor lives
inside the same vault as the lore. Scene places, dates and travel connect to
the saved world, and Continuity Check flags supported inconsistencies for you
to review.

**Continents and regions at their own detail.** Any continent of a world can
be built as its own map, several times finer, and a world can be one region
at its true size, from a 50-mile county to a continent, with a map up to
16,384 pixels across. Region worlds have their own towns, roads and
divisions, and their own Travel and Campaign tables; see
[continent maps and region worlds](docs/reference/continents-and-regions.md).

![The Write workspace: measured author questions the world raises](docs/screenshots/dashboard-write.jpg)

[Read the full feature inventory](docs/reference/manual.md) — or keep reading for
what it costs you in time and disk, which most pages bury.

![The World workspace: map, health score, and measured findings](docs/screenshots/dashboard-world.jpg)

## Getting CartoVox

Download the installer for your computer from [CartoVox releases](https://github.com/harsit14/cartovox-releases/releases/latest).
Release announcements and support are on
[CartoVox Discord](https://discord.gg/Y5aRPkk8g2).
From CartoVox 1.0 a build opens for anyone who installs it: there is no access
code to enter. The invite-only Delta programme, and its codes, ended with
Delta V16.1.

The latest distributed version is **CartoVox 1.3**. Apple Silicon and Windows
installations can update from within CartoVox. On Linux, 1.0.1 links to the
release page and the 1.1 Debian and portable editions support in-app updates.
Intel Mac and AppImage users can install updates from the release page.

| Platform | Installer |
| --- | --- |
| macOS (Apple Silicon) | `CartoVox-1.3-macOS-arm64.dmg` |
| macOS (Intel) | `CartoVox-1.3-macOS-x64.dmg` |
| Windows x64 | `CartoVox-1.3-Windows-Setup.exe` |
| Debian 12+ / Ubuntu 22.04+ x64 | `CartoVox-1.3-Linux-x64.deb` |
| Other glibc 2.34+ x86-64 | `CartoVox-1.3-Linux-x64-glibc2.34-portable.tar.gz` |
| Single-file Linux app, glibc 2.34+ x86-64 | `CartoVox-1.3-Linux-x86_64.AppImage` |

CartoVox 1.3.1 is being built. These are the planned names for its
installers; they are not downloads yet.

| Platform | Installer |
| --- | --- |
| macOS (Apple Silicon) | `CartoVox-1.3.1-macOS-arm64.dmg` (upcoming) |
| macOS (Intel) | `CartoVox-1.3.1-macOS-x64.dmg` (upcoming) |
| Windows x64 | `CartoVox-1.3.1-Windows-Setup.exe` (upcoming) |
| Debian 12+ / Ubuntu 22.04+ x64 | `CartoVox-1.3.1-Linux-x64.deb` (upcoming) |
| Other glibc 2.34+ x86-64 | `CartoVox-1.3.1-Linux-x64-glibc2.34-portable.tar.gz` (upcoming) |
| Single-file Linux app, glibc 2.34+ x86-64 | `CartoVox-1.3.1-Linux-x86_64.AppImage` (upcoming) |



For scale, the **Delta V15 (0.9.16)** installers measure: macOS disk image
**115.1 MB**, Windows setup **86.8 MB**, Debian package **281.6 MB** and
portable Linux archive **361.9 MB** (decimal MB). Their hashes match the local
release's checksum file. These are download sizes; installed size and world
storage are additional. The Linux builds carry their own Qt web engine.

From Delta V9, Linux needs **glibc 2.34 or newer**: Ubuntu 22.04 or later,
Debian 12 or later, Fedora 35 or later, RHEL, Rocky Linux or AlmaLinux 9 or
later, or a current Arch. The Qt release CartoVox now uses is built for that
floor, so RHEL 8 and its relatives, Debian 11, Ubuntu 20.04 and Slackware 15.0
are no longer supported.

Both Mac installers require macOS 14 or later. In About This Mac, look for
**Chip** to choose Apple Silicon or **Processor** to choose Intel.

Installers are currently unsigned,
so macOS Gatekeeper and Windows SmartScreen will warn you. Each release
publishes checksums so you can verify the file you downloaded, and you should
never install CartoVox from a mirror or a third-party link.

**CartoVox sends nothing about you unless you turn on anonymous usage
reports. It also checks for new versions, and you can turn that off.** Your worlds stay on this computer. Use **Help →
Check for updates** or change automatic checks in **App settings → Updates &
support**. You can inspect local diagnostics before including them in a bug report.

Running from source is also possible and is documented in
[installing](docs/reference/installing.md), together with the native desktop
shell, the build requirements, and the system libraries Linux needs.

## What you need

**CartoVox is a desktop instrument.** Its complete generation, map
inspection, sculpting, writing, and export workflow is designed for a laptop or
desktop display with a keyboard and a precise pointer. The responsive mobile
layout is for reviewing a world and light navigation, not the primary authoring
workflow.

- **Operating system** — macOS 14 or later (Apple Silicon), Windows 10/11 x64, or an
  x86-64 Linux desktop with glibc 2.34 or newer (Ubuntu 22.04+, Debian 12+,
  Fedora 35+, RHEL/Rocky/AlmaLinux 9+, Arch).
- **Memory** — 8 GB minimum. Plates size themselves to the memory that is free:
  a full build with every publication plate peaks at about 11 GiB on a 48 GB Mac,
  where plates now come out at the full publication finish.
  Keep 16 GB for comfortable work.
- **Disk** — about 200 MB for the app on macOS and 860 MB on Linux, then
  500 MiB per finished world, more with a full plate set. The preflight tells
  you the exact estimate for your settings before it starts.
- **Everything else** — no account, no internet connection, no external service.
  Every script, style, and font is bundled with the application.

## What to expect

- **Fast previews, deliberate full builds.** Candidate previews are lightweight.
  Measured on 20 December 2026 on an Intel Core Ultra 9 275HX laptop (24 cores,
  30 GB memory, Ubuntu 26.04) from the starter brief, running from source with
  Python 3.14.8 while other work shared the machine. Without plates, a Sketch
  world took about 20–25 seconds. Quick and Full open a first map after about
  20–25 seconds and finish refining in the background after about 2¼ and
  4¼ minutes; built in one go, they took about 1¼ and 3–3½ minutes. On
  22 November 2026 an Apple M5 Pro MacBook Pro (18-core CPU, 48 GB memory,
  macOS 27.0.1) took about 15 seconds for Sketch, 30 for Quick and 80 for Full,
  and about 14 minutes for Full with all 12 publication plates and both
  lettering versions. The fallback climate solver took about 5 minutes
  20 seconds at Full on that Mac, and Create shows the timing for the solver
  the app uses.
  Windows has not been re-measured; earlier beta runs of the full plate set took
  50–55 minutes on a high-end Windows test machine against 20–25 on a Mac.
  Hardware, settings, thermals, and the selected plate count matter; these are
  one machine's figures, not estimates for yours.
  [Measure a fresh process and its peak memory](docs/PERFORMANCE.md) with the
  same brief and selected outputs. The progress panel reports the current phase and plate, then
  recalibrates its ETA from completed plate timings. Draft finish, selective
  world/continent/region sheets, and “stop after this plate” keep early review
  runs practical; deferred sheets can be rendered from saved data later.
- **Visible local-storage cost.** Before generation, the preflight reports the
  expected output range and available disk space for the selected grid, atlas
  finish, and sheet set, and the simulation's peak memory against what the
  machine has free. It learns from completed builds of the same shape on
  this machine; until then, the current reference bands are 120–240 MiB for
  Quick, 310–590 MiB for Full without illustrated plates, and 428–982 MiB for
  Full with every publication plate selected. CartoVox warns when the upper
  estimate reaches half the free space or leaves less than a 1 GiB reserve.
  If the disk's free space is unavailable, it warns above 500 MiB. Rebuildable
  2×–4× display caches have a separate 512 MiB per-world ceiling. Finished
  Studio projects live in `worlds/`, one-off CLI output defaults to `out/`, and
  both are ignored by Git.
- **Reproducible foundations.** A seed plus saved configuration reproduces the
  physical simulation. A committed project receives its own opaque `world_…`
  ID, so generating the same seed twice never overwrites the first project.
- **Generated lore is a proposal.** Geography and measurements are derived;
  social history, politics, and story hooks are explicitly non-canon until the
  author accepts or edits them.
- **More atlas readings.** The Map library includes ocean-only bathymetry,
  seafloor landforms, ocean crust ages, roughness, annual insolation, isotherms,
  closed drainage basins, mantle indicators and named peaks/water-site
  candidates. Species & varieties includes marine fauna, pests and medicinal
  plants; Weather year includes the modelled ITCZ belt. Further views cover
  saved annual evaporation, bioluminescence and biogeographic candidates,
  migration routes and author-controlled civilization/influence scenarios.
  Sculptor has physical Canyon/Mesa brushes and described dune biomes. See the
  [tester request coverage and limits](docs/tester-atlas-expansion.md).
- **Planet first, map second.** Simulation happens on a sphere and is displayed
  equirectangularly in 2D. East and west wrap, and the poles are real poles.
- **This is a worldbuilding model, not scientific forecasting.** The causal
  chain is physically motivated, but climate, erosion, oceans, and societies
  are intentionally simplified for creative use.

The Studio records small authoritative project files in `revisions/r####/`.
Raster maps are derived and rebuilt when needed. Deleting a world from the
Library moves it to `worlds/.trash/` instead of immediately destroying it.
Author lore overrides and locked name choices survive re-simulation.

## Example output

Every view below comes from the same generated world. The renderer changes; the
underlying geography does not.

| Physical relief | Illustrated atlas |
| --- | --- |
| ![Physical relief, rivers and lakes](docs/screenshots/world-relief.png) | ![Tolkien-inspired sepia atlas](docs/screenshots/world-tolkien.png) |

![The generated world projected onto four globes](docs/screenshots/world-globes.png)

### One illustrated geography, with and without names

These are durable 4800 × 2721 outputs from the same saved Anoren world. The
no-label plate is redrawn from the saved atlas source without re-running the
simulation: it removes place names and named legend/cartouche text while
retaining the illustrated geography and useful map furniture.

When creating a world, **Atlas lettering** can produce labeled sheets,
no-label sheets, or both versions from the same illustrated base. The choice
applies to world, continent, and regional sheets; names and lore are still
generated for the project. Saved worlds can add a missing variant later or
redraw labeled sheets after canon names change, without re-running the world
simulation.

| Named publication sheet | No-label painting base |
| --- | --- |
| ![Named illustrated world plate](docs/screenshots/world-atlas-named.jpg) | ![The same illustrated world plate without names](docs/screenshots/world-atlas-unlabelled.jpg) |

### Same simulated cells, sharper drawing

Both crops show the same geographic window at the same 1200 × 800 display
size. On the left, a 600 × 400 crop from the Original 1440 × 720 drawing is
enlarged; on the right, the corresponding 2400 × 1600 crop from the 5760 ×
2880 **4×** drawing is reduced to fit. Both use the same 1440 × 720 simulation
(about 26.6 km per cell): **4× smooths the drawing, but does not add simulation
detail.**

One other thing differs between the two, and it is not the resolution: the
faint 30° graticule on the left. When these crops were made, the Original
drawing had that grid ruled into it; no density draws it any more, so the map
and its exports carry a grid only when you turn on the Grid over the map. The
staircase along every coast on the left is the raster; the grid lines were
never a detail of the drawing, and not something 4× removed for you.

| Original drawing enlarged | 4× drawing at the same view |
| --- | --- |
| ![Original-resolution relief crop enlarged for inspection](docs/screenshots/relief-detail-original.jpg) | ![Four-times drawing-density relief crop at the same geographic extent](docs/screenshots/relief-detail-4x.jpg) |

## Why not just use a free generator?

Because a free generator gives you a shape, and CartoVox gives you a world you can
defend. The differences that matter, in the order they matter:

- **You describe the world; CartoVox searches for it.** Constraints you write down
  are scored and reported honestly. If you ask for three continents around a
  contested sea and the simulation produces two, CartoVox tells you the actual
  count rather than quietly returning the nearest thing.
- **The geography has a cause.** Plate motions build the ranges; the ranges cast
  the rain shadows; the rain shadows set the biomes; the rivers run downhill to
  real basins. Ask any cell why it is wet and it will tell you which mountain
  stopped the moisture.
- **Names, maps, and prose stay in step.** Rename a settlement once and the
  dossier, the routes, the Compendium, and the exports follow it. Maps that
  print names into the picture, such as the illustrated atlas plates, refresh
  automatically after saved name edits. Atlas shows a refresh action if drawing
  is stopped or fails, and your manuscript is never
  rewritten: Write lists every chapter that still uses the old name.
- **Your work is a file, not an account.** Worlds live on your disk in an open,
  documented layout, with an Obsidian-compatible vault, GeoJSON, SVG, OBJ/STL,
  and a full scientific archive you can read with NumPy.
- **No generative AI.** Every place, name, and event is derived from the
  simulation and the naming system. It is reproducible: the same seed and the
  same settings give you the same world, every time, in the same version of
  CartoVox. A different version, or running from source with other library
  versions, can draw the same world with small differences in the pictures.

## Known limits

CartoVox documents what it does **not** do, at length, in the application
itself. Before you build a story on a number, read
[known limits](docs/reference/known-limits.md) — it covers the deliberate
simplifications in climate, erosion, isostasy, soils, and society, and the
places where an older world will differ from a freshly generated one.

## Licence

**CartoVox is proprietary software.** It is not open source, and it is not
under the MIT Licence. Your use is governed by the
[End User License Agreement](EULA.md), which you accept on first launch.

In short:

- **Your worlds are yours.** Everything CartoVox generates for you — worlds, maps,
  atlases, gazetteers, chronicles, Compendium vaults, names, and manuscripts — belongs
  to you. You may publish, print, and **sell** them, including commercially, with
  no royalty and no attribution requirement.
- **The application is not yours to give away.** You may not copy, share,
  resell, redistribute, bundle, or run it as a service for other people.
- **Third-party components** remain under their own licences. See
  [third-party notices](THIRD-PARTY-NOTICES.md), which the EULA incorporates by
  reference and which ship in every installer.

The complete terms are in [EULA.md](EULA.md). It is readable at any time from
**App settings → Updates & support → Licence**, in the installed application
offline.

## Reference

| Document | What is in it |
| --- | --- |
| [manual](docs/reference/manual.md) | Every feature, in the order the simulation produces it |
| [first hour](docs/reference/first-hour.md) | Nine steps through the example world, each ending on something to look at |
| [thesis](docs/reference/thesis.md) | Writing a brief: what the reading understands, and where the numbers go |
| [installing](docs/reference/installing.md) | Source installs, the desktop shell, build requirements |
| [simulation](docs/reference/simulation.md) | Command line, import, planet and climate control, tuning, provenance |
| [outputs](docs/reference/outputs.md) | Files, names, lore editing, Obsidian, the manuscript, version control |
| [atlas](docs/reference/atlas.md) | Illustrated styles, typography, recipes, drawing an atlas later |
| [continents and regions](docs/reference/continents-and-regions.md) | Continent maps, region worlds, the Satellite look and Move island |
| [city builder](docs/reference/city-builder.md) | Opening and drawing a city, its districts, roads, walls and castles, styles and exports |
| [settings](docs/reference/settings.md) | Appearance, accessibility, themes, storage |
| [known limits](docs/reference/known-limits.md) | Everything that is approximated, and why |
| [licensing](docs/reference/licensing.md) | Maintainer reference: proprietary scope, third-party components, open items |
| [performance](docs/PERFORMANCE.md) | Measured build times and peak memory, with the method |
| [hydrology validation](docs/HYDROLOGY-VALIDATION.md) | River-network metrics against Earth-like bands |
| [ocean current validation](docs/OCEAN-CURRENT-VALIDATION.md) | How the current solver is checked |
| [moisture accounting](docs/MOISTURE-ACCOUNTING.md) | Where the rain comes from, and how the budget closes |
| [scientific change protocol](docs/SCIENTIFIC-CHANGE-PROTOCOL.md) | How a model change is proposed, measured, and accepted |
| [release readiness](docs/RELEASE-READINESS.md) | What is verified, and what is still open |
| [known issues](KNOWN-ISSUES.json) | The engineering ledger of open, accepted, and resolved items |

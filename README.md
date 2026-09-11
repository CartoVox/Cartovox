# Atlas Studio — Fantasy World Generator

A local, seed-based worldbuilding studio that searches for worlds matching an
author brief, simulates their physical geography, and turns the result into an
editable atlas, naming system, history, and writing workspace.

![Atlas Studio world workspace](docs/screenshots/dashboard-world.jpg)

## What it does

- Searches reproducible seeds against an author-facing **World Brief** instead
  of asking you to accept the first random landmass.
- Opens with a guided choice between generating a new world, importing an
  existing map, drawing one on a blank canvas, or building through deep time,
  then tailors the route to campaigning, climate study, illustration, artwork,
  or writing.
- Offers a blank-canvas world builder: an empty, east-west wrapping ocean with
  Land, Water, Raise, Lower, Smooth and Flatten brushes, undo, a seeded
  starting shape to sculpt, and save/reopen of the drawing. The drawing is
  handed to the import workshop for coastline confirmation. Coastline-only
  detections default to generated relief; sculpted drawings keep their heights.
  In both cases, its provenance is recorded as author-drawn, and every downstream system is
  simulated on it.
- Uses one local coastline reader for imported maps and drawing references.
  Pale oceans, dark silhouettes with lakes and sepia maps are distinguished
  from elevation maps; explicit heightmap readings retain their sea-level
  controls. Import traces use the detailed working mask, not the thumbnail.
  Auto trace offers **Fine / Balanced / Smooth** outlines and a minimum island
  area, reports removed features, and keeps your old outlines if a result
  exceeds safe editing limits (4,096 outlines or points per outline).
- Both coastline previews offer **Paint land**, **Paint water**, **Protect
  region**, and **Undo correction**. Painted changes survive another detection;
  protection freezes a connected region and its one-pixel coastal rim, shown
  in gold. **Reset corrections** releases protection and is itself undoable.
  These edits belong to the current reference and resolution; apply them
  before closing the editor or replacing the reference. The final drawing or
  traced import uses its existing save and recovery workflow.
- **Magnetic tracing** in the import editor and **Magnetic outlines** in Draw
  follow nearby reference-image edges between clicked anchors, including the
  closing segment. Use short anchor stretches around complicated coasts;
  drag freehand or switch magnetism off to override. The edge guide is bounded
  to 1,024 pixels on its longest side and falls back to a straight segment
  when no useful edge or bounded path is found.
- Automatically previews coastlines when a reference image is loaded in
  **Draw your world → Reference**. Colour maps, line drawings, light/dark
  masks and transparent backgrounds have separate readings. Review the green
  preview, use **Mark land / Mark water** and **Detect coastline** to correct
  ambiguous areas, then **Apply coastline** as one undoable change. Refine
  detection controls water tolerance, ink-gap closing and small-island cleanup;
  turn cleanup off when it removes real details. Existing elevations on
  detected land are preserved, and islands use a raster mask without the
  hand-drawn outline count limit. Processing stays local. Images up to 32 MB
  and 160 million pixels are accepted and inspected at up to four million
  pixels; the chosen canvas resolution limits final detail. Labels, political
  fills and decorative borders can still need correction; no reading can
  reliably distinguish every map convention without author review.
- Lets you draw rivers and write labels on that canvas. A drawn river is
  carved as a descending valley so the hydrology solver has a lowest path to
  follow, and the finished world reports how much of each drawn river it
  actually followed rather than forcing it. Labels (place, region, sea,
  mountains, river) return as an author-canon overlay layer on the world map,
  beside the drawn river lines, without pretending the simulation named them.
- Scores hard constraints, keeps structurally distinct candidates, and supports
  favourites, rejections, notes, comparisons, and controlled variations.
- Shows which author requirements search can measure before it runs. A thesis
  such as "Three continents surround a contested sea" offers an explicit
  **Apply check** action; it does not silently change the brief. Standalone
  continent counts in Must have, Prefer or Avoid count connected landmasses
  of at least 2 million km². Hard matches come before alternatives, misses
  state the actual count, and the saved World rechecks the final simulation.
  Small islands are excluded; coastlines can change between preview and
  simulation. Compound or unsupported requests remain for author review.
- Can use favourite and rejected map structures as an explicit, adjustable
  taste signal for later searches. Hard brief constraints remain authoritative,
  and written notes or rejection reasons never leave the browser.
- Simulates a spherical planet from tectonics through climate, currents,
  hydrology, biomes, settlement, realms, roads, and rule-based fantasy regions.
- Derives bedrock and explicit soil profiles from tectonic setting, crustal
  age, climate, slope, vegetation, drainage, river deposition, and volcanism;
  fertility, depth, rockiness, and drainage then affect farms and roads.
- Maps overlapping geological prospectivity for hydrocarbons, coal, iron,
  copper/base metals, precious metals, evaporites, strategic minerals, and
  geothermal energy. These provinces follow simulated basins, shields, arcs,
  rifts, climate, erosion, and burial history—not random resource sprinkles.
- Models configurable rotation and orbital periods, axial tilt, eccentricity
  and precession, stellar mass/luminosity and orbital distance, plus one
  dominant satellite's mass, distance, period, inclination, and tidal
  consequences. Authored year length remains possible, with Kepler mismatch
  shown rather than silently corrected.
- Reconstructs a bounded cold-phase glacial maximum, routes palaeo-ice flux,
  carves and deposits terrain before rivers run, and estimates the sub-grid
  shield-lake and kettle-pond density that a global map cannot resolve.
- Presents the result as an interactive globe, deep-zoom map, measured dossier,
  illustrated atlas, language-aware names, and an Obsidian-ready lore vault.
- Includes a Journey Laboratory that routes between named settlements using
  saved terrain, biomes, roads, realms, rivers, seasonal runoff, ocean currents,
  magical hazards, and geological resource provinces. Compare fast, safe,
  balanced, or trade-minded routes for walkers, riders, caravans, or sailing
  ships. Land journeys report elevation, roads, supplies, dry stretches,
  markets and tolls; ships instead report wind/current assistance, open-water
  legs, port intervals, sea hazards, cargo and potable-water capacity.
- Turns any regional lens into a parent-linked child map. It keeps stable world
  coordinates and inherited place identities while gaining its own notes,
  local pins, and hand-drawn routes.
- Provides a Campaign desk with multiple author profiles, spoiler-controlled
  player layers and lore, secret reveals, saved regions and journeys, plus a
  focused player presentation mode that hides the authoring interface.
- Separates geological **Deep Time** from a human-scale **Chronicle**. Chronicle
  can import the generated lore timeline, add authored eras and point/route/area
  events, retain persistent consequences, and play the changing historical map.
- Lets you click any map cell to query its elevation, plate and boundary,
  climate, water, biome, realm, settlement suitability, and fantasy intensity.
- Lets authors rename generated features from the selected cell, move or remove
  settlements, and place named settlements on land with at least 20% saved
  suitability. Canonical names propagate through maps, dossiers, Lore, routes,
  tongues, exports, and later revisions.
- Adds a dedicated landmarks-and-routes map with named settlements, ranked
  roads, sea lanes, forts, and distinct symbols for authored and generated
  places of power. Decision maps expose water security, growing windows,
  floodplain/story-asset exposure, sailing catchments, and border/trade
  components without presenting authoring proxies as forecasts.
- Classifies every map as a simulated field, deterministic derivative, proxy,
  heuristic, render-only detail, authored override, or reversible scenario;
  scale, limitations, sources, and a Provenance JSON export remain visible.
  The sea-level explorer previews bounded coastline deltas and spherical
  exposed/submerged area without changing canon or re-simulating the world.
- Explains surprising climates at a selected cell, traces the upwind moisture
  path, exposes seasonal fields, compares bounded climate changes, and writes a
  local review bundle for specialist inspection.
- Lets authors name and constrain nations before generation, direct selected
  cratons, plates, margins, motions, and hotspots, and then reports which
  tectonic intentions the finished simulation satisfied or compromised.
- Includes non-destructive Import and Erosion workshops: preview how an image
  will become terrain, or inspect the shared erosion kernel before explicitly
  accepting a full re-simulation.
- Exports layered, georeferenced Render Studio bundles from 1K through 16K,
  with optional local textures and explicit simulation-versus-drawing
  resolution metadata.
- Offers nine cartographic recipes, editable layer order, opacity, colors,
  line weights and label halos, plus contours, realm fills, settlement symbols,
  compass, scale and vignette. The Illustrated realm recipe paints land cover
  and places original hand-drawn mountains, hills, volcanoes, trees, dead
  trees, reeds and mist from the saved terrain, canopy, biomes and tectonics
  without changing any of them, with cracked ice, dunes and reef shallows. Save styles locally or share recipe JSON files;
  see [the Azgaar workflow comparison](docs/AZGAAR-COMPARISON.md) for the current
  feature mapping and remaining migration gaps.
- Classifies planetary regimes separately from continental geography and states
  which physical stages Atlas supports, approximates, or does not yet model.
- Scores a finished world's simulation health, explains unusual tectonic,
  climate, terrain, biome, river, and data-integrity signals, and jumps from a
  warning to the relevant map layer and cell. Suitable findings can prepare a
  conservative sculpt brush or focus an exact generation setting, but never
  alter the world until the author deliberately confirms a full re-simulation.
  The resulting revision records whether that specific repair resolved,
  improved, persisted, or worsened its source finding.
- Accepts an existing grayscale heightfield or a simple white-land/blue-water
  map as the foundation, then derives the downstream world systems from it.
- Uses Hydrology V2: Priority-Flood depression hierarchy, hybrid fill/breach
  conditioning, distributed D-infinity hillslope flow, one directed channel
  graph, and explicit lake water-balance nodes. Rivers stop at lake shores and
  resume only at a solved open-lake outlet; closed lakes retain their water.
- Routes four-season rainfall, snowmelt, glacier melt, infiltration, canopy
  interception, permafrost and groundwater baseflow. The resulting network
  distinguishes perennial, seasonal and ephemeral channels and derives
  Strahler order, discharge, bankfull dimensions, floodplain width, sediment,
  confinement and confined/wandering/meandering/braided/anastomosing form.
- Exports global maps in equirectangular or Web Mercator projection, including
  a high-contrast black-and-white style, a genuinely clean land-and-water base
  with no internal marks, and a separate simulated-realm territory map.
- Exports an allowlisted scientific bundle of numeric GeoTIFF rasters, world
  files, a custom spherical CRS, units, provenance, GeoJSON, and the lossless
  native NumPy archive for QGIS or downstream analysis.
- Preserves author decisions with stable world IDs, locked names, lore
  overrides, checkpoints, revisions, and recoverable deletion.
- Writes a **world recipe** beside every generated world: the seed, preset,
  every changed setting, the World Brief and thesis, described nations,
  tectonic intent, output options, and the imported or drawn foundation map.
  One Save keeps the whole Create sheet as a named recipe, one Export writes
  it as a file, one Import reads that file (or an older settings-only file),
  and a saved world can be replicated with one click. Imports are
  re-validated with the same rules as live input, and an embedded map is
  confirmed again before it is simulated.
- Reads the World thesis as you write it: landforms, climates and ways of
  life it names are checked against the structured brief, each with a
  one-click Apply, alongside a worked example thesis for every silhouette.

## Quick start

Requires **Python 3.10+**. The application runs locally and does not require an
account, API key, database, or external service. The dashboard makes no
network request at all: every script, style and font it uses is bundled with
the application. Its local Inter, Newsreader, and Cinzel variable fonts ship
with their SIL OFL 1.1 license texts; `web/vendor/fonts/README.md` records the
exact files, sources, hashes, and installer checks.

**Atlas Studio is a desktop instrument.** Its complete generation, map
inspection, sculpting, writing, and export workflow is designed for a laptop or
desktop display with a keyboard and precise pointer. The responsive mobile
layout is for reviewing a world and light navigation, not the primary authoring
workflow.

### Tester builds

Published Apple Silicon macOS, Windows, and Linux x64 builds appear
on the project's [public beta Releases page](https://github.com/harsit14/FantasyMapGenerator-Beta/releases).
Each release states its supported operating systems and processor architecture.
Intel (`x64`) macOS is not a supported release target.
Early technical-alpha builds may be unsigned and trigger an unknown-developer
warning; do not download Atlas Studio installers from mirrors or third-party
links. The app stores generated worlds locally and never includes them in its
privacy-conscious diagnostics archive.

Linux releases provide a Debian/Ubuntu `.deb` and, when published, a portable
`glibc2.28` x86-64 archive for Slackware 15.0 and other non-Debian glibc
distributions. The portable build is extracted and run in place; it does not
replace the system glibc or install files under `/usr`. Run its included
`check-runtime.sh` before launch to identify any missing X11/XCB graphics
libraries.

Controlled beta installers ask for a unique Atlas access key on first launch.
The project owner sends one key to each invited tester. Verification is offline:
there is no account, telemetry, hardware fingerprint, or activation server, and
the key remains in the tester's local application-data folder. This is a cohort
gate for ordinary installer use, not DRM: an offline key can still be shared
and cannot be centrally revoked.

After installation, open **Generation options → Manual & app support** for the
five-minute guide, version and storage information, verified updates, and the
bug-report form. A useful generation report includes the seed, preset,
Preview/Quick/Full mode, any Advanced Settings overrides, and the exact
simulation-health finding. Inspect all screenshots and diagnostics before
posting them to a public issue.

### Run from source

```bash
git clone https://github.com/harsit14/FantasyMapGenerator.git
cd FantasyMapGenerator

python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
python3 -m pip install -r requirements.txt

python3 studio.py
```

Open the address printed in the terminal (by default **<http://127.0.0.1:8080>**).
It matches the IPv4 address where the local server listens.

### Native desktop development preview

The macOS/Windows/Linux shell is kept in `desktop/` and uses the same local simulator
and dashboard without opening a separate browser tab. To test the launcher from
a source checkout:

```bash
python3 -m pip install -r desktop/requirements.txt
python3 -m desktop.launcher
```

Closing the native window also shuts down its private localhost server. Atlas
prevents two app instances from editing the same library, retains dashboard
preferences in its own webview profile, and writes bounded diagnostic logs to
the local Atlas data folder. Source-only launcher state is contained in the
ignored `.atlas-studio/` directory. The packaged app will place generated worlds
under the operating system's per-user application-data directory; source runs
retain the ignored `worlds/` folder in this checkout.

On the first launch of each installed version, Atlas opens its built-in field
guide. It remains available from **Generation options → Manual & app support**.
The native support panel shows the exact app version, local world count and
worlds location; opens the worlds, logs or app-data folder without a terminal;
and can create a small diagnostics archive for a bug report. That archive never
contains generated worlds, maps, lore, briefs, shortlist notes or environment
variables. Absolute local paths are redacted from the included app logs, which
the tester can still inspect before sharing. Diagnostics include only aggregate
high-density display-cache counts and bytes—never world names, paths, fields,
or image content.

The desktop app checks the project's latest published GitHub Release at most
once every 24 hours and shows a dismissible notification when a newer version
exists. Checks send no world or author data. Atlas selects only the exact macOS,
Windows, or Linux installer produced by this project, downloads it into private app
storage, and requires the SHA-256 digest reported by GitHub's release metadata
to match. It verifies the file again before opening it. Installation remains an
explicit user action; Atlas never silently replaces its running executable.

Installer builds are repeatable and auditable from their recorded platform
inputs. PyInstaller is not a cross-compiler, so build the macOS DMG on macOS,
the Windows Setup executable on Windows, and the Debian package on Linux:

```bash
python3 -m venv desktop/.build/venv
source desktop/.build/venv/bin/activate  # Windows: desktop\.build\venv\Scripts\activate
python3 -m pip install -r desktop/build/requirements.txt
python3 desktop/build/build.py --installer
```

Finished installers land in `desktop/dist/installers/`; intermediate bundles
and build caches stay under ignored desktop-only directories. The GitHub Actions
workflow builds all four platform/architecture artifacts manually or from a
`v…` tag. The Linux build bundles Qt WebEngine and installs an Applications-menu
entry and icon through a normal `.deb`; generated worlds live under
`~/.local/share/atlas-studio/`. The current package targets x64 Debian/Ubuntu
desktops. These early installers are unsigned: signing, Apple notarization, and
clean-machine release testing remain required before presenting them as trusted
public builds.

The build requirements retain readable supported ranges for development while
`desktop/build/constraints-py312.txt` pins every direct release input reviewed
for CPython 3.12. Each frozen app embeds
`build-provenance/build-record.json` and `build-provenance/sbom.cdx.json`.
The record captures the source commit, deterministic source timestamp, exact
tool/runtime versions, resolved dependency closure, installed wheel-record
fingerprints, target platform, architecture, and expected artifact name. The
CycloneDX SBOM carries the same resolved closure and is digest-linked from the
record; every platform workflow verifies both files after installation or
extraction.

Dependabot proposes grouped Python-release and GitHub Actions updates weekly.
Those pull requests run the complete three-platform source matrix and browser
smoke job, and remain ordinary reviewable changes—release dependencies are
never updated silently. For an urgent security fix, update the affected pin in
the constraints file explicitly, explain the advisory and compatibility impact
in the change, run the full source matrix, rebuild all four artifacts, and
repeat their provenance and packaged-smoke checks before release. Do not bypass
that review path merely because an update is security-sensitive.

On a Debian or Ubuntu x64 machine, install the downloaded package with the
system software installer or from a terminal:

```bash
sudo apt install ./Atlas-Studio-0.8.1-Linux-x64.deb
```

The package manager supplies the small set of desktop libraries Qt needs. Atlas
itself includes Python, Qt WebEngine, the simulator, and dashboard; testers do
not need to install Python. Removing the package deliberately leaves locally
generated worlds and beta access state in the user's data folder.

The beta issuer's private key and tester roster live under the ignored
`.atlas-private/` directory. Only the public verification key is bundled. The
maintainer creates the issuer once and can then produce a unique-key CSV without
placing secrets or tester information in Git:

```bash
python3 -m desktop.beta_access.issuer init
python3 -m desktop.beta_access.issuer issue --count 50 --cohort reddit-50 \
  --prefix R50 --output .atlas-private/reddit-50.csv
```

Back up `.atlas-private/beta-private.pem` securely. Losing it prevents issuing
more keys for the existing build; exposing it lets anyone mint accepted keys.
Send each tester only their assigned CSV row's `key`, never the CSV or private
PEM. Offline keys cannot be centrally revoked and may be shared, so use an
online activation service instead if strict device limits become necessary.

The dashboard and API share one loopback-only origin. Atlas validates the local
Host and Origin and requires a random per-process token for every state-changing
request; it does not expose the world library as a network service.

The local release orchestrator is the normal publication path. It keeps
resumable state under ignored `desktop/dist/releases/v…/` directories while
using GitHub Releases as the shared handoff point between native build machines.
Install and authenticate the GitHub CLI once with
`gh auth login --hostname github.com`; the account needs release access to the
public beta repository, but the private source repository remains private.

Before packaging, the named source gate batches Python compilation, narrow
boundary lint/type checks, browser security hygiene and syntax checks,
critical-module test links, advisory complexity/size trends,
feature-preservation reporting, known-issue status, and either the focused or
complete test selection into one reviewable run:

```bash
python3 scripts/run_professionalization_gate.py
python3 scripts/run_professionalization_gate.py --full
```

The quality rules cover new service/release boundaries first and deliberately
do not mass-format legacy code. Complexity and module growth are advisory;
wildcard imports, bare exceptions, missing public-boundary annotations,
dynamic browser code execution, merge debris, and missing critical contract
tests fail the gate. Refresh the reviewed size baseline only after inspecting
the reported change:

```bash
python3 scripts/check_code_quality.py --write-baseline
```

Pass `--browser` only on a machine with the test browser installed; it enables
the real desktop and compact journeys in the same run. Reports are written
under the ignored `out/release-gate/` directory. `release.py start` uses the
full gate automatically, while CI retains a separate browser-smoke job so a UI
failure includes its screenshot, trace, DOM snapshot, and server log.

The full gate also runs the fixed six-seed structural calibration cohort against
the reviewed robust-range baseline. Scheduled and release cohorts expand the
same deliberately uncurated evidence set to 18 and 36 seeds. Every run writes
raw JSON, a Markdown summary, and a contact sheet containing ordinary, outlier,
and failed seeds. A material median drift exits non-zero until the change gives
an explicit explanation:

```bash
python3 calibrate.py --cohort fast \
  --baseline tests/fixtures/professionalization/calibration-fast-balanced.json
python3 calibrate.py --cohort standard --drift-note "Explain the model change"
```

Use `--write-baseline PATH` only for an explicitly reviewed model change; a
baseline records robust P10–P90 ranges and material tolerances, never exact
stochastic outputs.

Scientific changes also use ten small analytical worlds and reusable array,
seasonal-temperature, budget, downstream-graph, downhill-flow, route-
connectivity, and render-invariance checks. Inspect their documented exact,
qualitative, and numerical expectations—or validate a saved field archive—with:

```bash
python3 validate_science.py --references
python3 validate_science.py --archive /path/to/world_data.npz
```

Complete [the scientific change protocol](docs/SCIENTIFIC-CHANGE-PROTOCOL.md)
for every model-changing commit; it requires equations and units, references
or derivation, synthetic and ensemble evidence, performance/memory impact,
schema compatibility, UI/provenance wording, model-version reasoning, and a
rollback plan.

The [ocean-current validation packet](docs/OCEAN-CURRENT-VALIDATION.md) records
the matched cohort and native saved-world evidence for the circulation and SST
correction, including downstream biome changes and retained baseline drift.

To start a release, change `APP_VERSION` in `desktop/version.py`, add matching
notes at `.github/release-notes/vX.Y.Z.txt`, commit, create an annotated tag on
that commit, and push both `main` and the tag. From that exact clean, tagged
commit, run:

```bash
python3 release.py start
```

The in-app release reader bundles every `.github/release-notes/vX.Y.Z.txt`
file. Keep development notes in `.github/release-notes/unreleased.txt`; move
completed entries into the versioned notes and remove them from the upcoming
file when preparing a release. The reader labels this file as not released.
Published GitHub release bodies become available through **Check for newer
notes**, including to people still running an older version.

`start` verifies the version, notes, tag, clean/synchronized `main`, and full
test suite before creating or refreshing a pre-release draft in
`harsit14/FantasyMapGenerator-Beta`. It never publishes the draft. Use
`python3 release.py --dry-run start` to inspect the local commands first.

Each native build machine checks out the same private source tag. Build and
upload Apple Silicon macOS and Windows x64 directly:

```bash
# Apple Silicon macOS
python3 release.py build --upload

# Windows x64 (PowerShell or Command Prompt)
py release.py build --upload
```

On Linux x64, run `python3 release.py build --upload` in the pinned Debian build
environment for the `.deb`. Run `python3 release.py build --portable` inside the
pinned `manylinux_2_28_x86_64` container recipe used by
`.github/workflows/build-linux-portable.yml`, then run `python3 release.py upload`
from an authenticated host. Keeping the portable build inside that image is
what makes its glibc 2.28 claim meaningful. An installer built or transferred
outside the orchestrator can be added safely by exact filename:

```bash
python3 release.py stage /path/to/Atlas-Studio-X.Y.Z-Windows-Setup.exe --upload
```

At any point, `python3 release.py status` shows the local four-installer matrix
and the remote draft. Once macOS arm64, Windows x64, Debian x64, and portable
glibc 2.28 Linux x64 are uploaded, finish from any clean checkout containing the
same tag:

```bash
python3 release.py finalize
```

`finalize` downloads the draft installers, rejects missing or unexpected
assets, verifies their GitHub SHA-256 digests, creates and verifies
`SHA256SUMS.txt`, uploads it, publishes the release as the current pre-release,
then marks the preceding semantic version as superseded. Publication stops on
any mismatch. The in-app updater reads this public portal rather than private
branch files or short-lived Actions artifacts.

The desktop workflow is deliberately manual-dispatch only. It can provide an
additional clean-run validation when private-repository Actions capacity is
available, but it is not the release publication path and pushing a tag does not
invoke it.

The manually dispatched portable-Linux workflow builds inside the
`manylinux_2_28` container, rejects any ELF dependency that requires a newer
glibc, smoke-tests the Qt/XCB application, and can attach the resulting archive
plus a refreshed checksum manifest to an existing matching release.

First-time testers can open the **5-minute manual** from the Create dashboard;
the installed app opens it automatically once per version.
If a result looks wrong, the most useful report includes the seed, preset,
Quick/full mode, any Advanced Settings overrides, and a screenshot of the map
or simulation-health warning.
Bug reports and feature requests use the structured forms under
[public beta GitHub Issues](https://github.com/harsit14/FantasyMapGenerator-Beta/issues/new/choose).

The usual workflow is:

1. Describe the kind of world your story needs.
2. Find six strong, measurably different candidates.
3. Inspect, compare, favourite, reject, or vary promising structures.
4. Choose **Generate this world** to commit a candidate as a durable project.
5. Explore its globe and layers, sculpt terrain with directional ranges,
   basins, plateaus, and detail brushes, lock names, edit canon, create
   checkpoints, plan journeys, build regional and campaign maps, author a
   historical chronicle, and export maps or lore material.

In the World workspace, leave the editor on **View** and click the 2D map to
open the cell inspector. It reads the saved numerical grid, not the colour
under the cursor, so changing cartographic style does not change the answer.
Scientific views with categorical keys are interactive: use **All** or
**None**, select individual rainfall bands, biomes, soils, bedrock types,
resource prospects, realms, watersheds, stream orders, river permanence
classes, or lake regimes, and toggle rivers, lakes, and the 30 degree grid. The
filtered PNG and globe are rebuilt from saved numeric fields; the original
simulation is never modified. The cell inspector exposes the same hydrologic
fields, including seasonal flow, snowmelt, groundwater, lake depth/outlet,
channel form and bankfull dimensions. Worlds created before those fields were
saved continue to show their static maps until they are re-simulated.

**World → Terrain & geology → Geological survey** combines muted bedrock
colors, unit contacts, letter codes, and filterable saved tectonic boundaries.
It works with existing worlds that contain bedrock data and supports the usual
projection, drawing-density, inspector, and PNG download controls. Its legend
describes broad parent-material provinces; these are not surveyed faults or
dated stratigraphic formations. See [the geological survey guide](docs/geological-survey.md).

Use **World → 3D terrain** to explore a saved world as a **smooth landscape**,
**spherical planet**, or **voxel model**. Natural terrain colors blend biomes,
rock and snow; biome, elevation, realm, temperature and rainfall layers remain
available. Adjust relief smoothing, surface finish, soft shadows, sun direction,
water opacity and seafloor relief. The planet has an optional atmospheric rim;
voxels offer four height steps and subtle block edges.

Drag or use arrow keys to orbit, and scroll or use +/− to zoom. Right-drag or
Shift-drag pans landscapes and rotates planets. Touch supports orbit and pinch.
Top/north-pole, low-angle, perspective and orthographic cameras offer different
views. Click terrain (or press Enter over the canvas center) to inspect its saved
cell, then **Explore selected region** for closer detail, including across the
date line. Planet regions open as landscapes. **Save PNG** exports the camera view.

Landscapes, planets and voxels all offer 384, 512, 768, 1,024, 1,536 and 2,048
detail presets. Switching views keeps the selected detail. The default remains
256; the higher presets let powerful machines display more of the saved terrain.
Voxel meshes use indexed faces and compact normals and colors to halve their
large-mesh buffer memory. Samples travel as one packed binary body (about 40 MB
at the largest preset) and stay resident in the meshing worker, so relief and
smoothing changes rebuild without reloading or copying the sample.
Views are bounded to 2,097,152 samples, with actual loaded dimensions, native
source limits and the approximate memory of the chosen preset shown beside the
detail control. Sampling never exceeds the saved
simulation resolution,
and lower detail can omit small features. Smoothing, height steps, polar caps
and exaggerated relief affect presentation only. The rectangular latitude–longitude
model is not a physical distance scale. The viewer runs offline with bundled
Three.js and a background meshing worker, requires WebGL and current saved terrain
fields, and does not edit or re-simulate the world. See [3D terrain architecture](docs/voxel-viewer.md)
for the data and rendering contracts.

Or open **Deep Time** first to generate or draw an initial supercontinent,
simulate its breakup and reassembly, scrub through the recorded eras, and
choose one era as the tectonic foundation for the normal finished-world build.

After generation, use **Travel** to compare route objectives and logistics,
**Campaign** to decide exactly what players may see, and **Chronicle** to turn
the generated lore timeline into an editable historical map. A World regional
lens can be promoted into a child map without losing the parent world's names
or longitude/latitude reference frame. Deep Time models geological history;
Chronicle records the much shorter history of peoples, borders and events.

Create begins with a plain choice between a generated world, an existing map,
or a deep-time foundation. The route changes visible defaults and next steps;
it does not remove the scientific maps or lock the author out of manual setup.

![First-run creation routes](docs/screenshots/dashboard-create.jpg)

The Write workspace keeps generated claims traceable to simulated evidence and
surfaces unanswered cultural or political decisions as prompts for the author,
not facts that the generator silently makes canon.

![Measured author questions in the Write workspace](docs/screenshots/dashboard-write.jpg)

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
graticule is drawn only at Original density, because a grid ruled at 1× line
weight reads as hairline noise once the sheet is four times larger. The
staircase along every coast on the left is the raster; the grid lines are a
deliberate omission on the right, not something 4× removed for you.

| Original drawing enlarged | 4× drawing at the same view |
| --- | --- |
| ![Original-resolution relief crop enlarged for inspection](docs/screenshots/relief-detail-original.jpg) | ![Four-times drawing-density relief crop at the same geographic extent](docs/screenshots/relief-detail-4x.jpg) |

## What to expect

- **Fast previews, deliberate full builds.** Candidate previews are lightweight;
  historical beta runs with every publication atlas plate took about
  20–25 minutes on a high-end Apple Silicon Mac and 50–55 minutes on a high-end
  Windows test machine. Hardware, settings, thermals, and the selected plate
  count matter; these historical figures are not current-release estimates.
  [Measure a fresh process and its peak memory](docs/PERFORMANCE.md) with the
  same brief and selected outputs. The progress panel reports the current phase and plate, then
  recalibrates its ETA from completed plate timings. Draft finish, selective
  world/continent/region sheets, and “stop after this plate” keep early review
  runs practical; deferred sheets can be rendered from saved data later.
- **Visible local-storage cost.** Before generation, the preflight reports the
  expected output range and available disk space for the selected grid, atlas
  finish, and sheet set. It learns from completed builds of the same shape on
  this machine; until then, the current reference bands are 45–100 MiB for
  Quick, 180–360 MiB for Full without illustrated plates, and 337–883 MiB for
  Full with every publication plate selected. Atlas warns above 500 MiB and
  when the upper estimate plus a 1 GiB safety reserve will not fit. Rebuildable
  2×–4× display caches have a separate 512 MiB per-world ceiling. Finished
  Studio projects live in `worlds/`, one-off CLI output defaults to `out/`, and
  both are ignored by Git.
- **Reproducible foundations.** A seed plus saved configuration reproduces the
  physical simulation. A committed project receives its own opaque `world_…`
  ID, so generating the same seed twice never overwrites the first project.
- **Generated lore is a proposal.** Geography and measurements are derived;
  social history, politics, and story hooks are explicitly non-canon until the
  author accepts or edits them.
- **Planet first, map second.** Simulation happens on a sphere and is displayed
  equirectangularly in 2D. East and west wrap, and the poles are real poles.
- **This is a worldbuilding model, not scientific forecasting.** The causal
  chain is physically motivated, but climate, erosion, oceans, and societies
  are intentionally simplified for creative use.

The Studio records small authoritative project files in `revisions/r####/`.
Raster maps are derived and rebuilt when needed. Deleting a world from the
Library moves it to `worlds/.trash/` instead of immediately destroying it.
Author lore overrides and locked name choices survive re-simulation.

---

### Command Line Generation

```bash
python3 generate.py
```

Everything — maps, the measured dossier `WORLDBOOK.md`, and the raw data — lands
in `out/` or the directory passed with `--out`. Studio-created projects live
under opaque IDs in `worlds/`. Runtime varies substantially by resolution,
enabled products, and hardware; use `--quick` while tuning a world.

```bash
python3 generate.py --quick               # half resolution, for iteration
python3 generate.py --seed 12345          # a completely different world
python3 generate.py --seed 12345 --out worlds/12345    # keep it separately
python3 generate.py --set n_cratons=16    # override any setting, repeatable
python3 generate.py --heightmap my-map.png --out out/imported-world
python3 generate.py --list-config         # all current settings, values and notes
python3 generate.py --mercator            # also export square Web Mercator maps
```

A plain run **overwrites** `out/`. Use `--out` to keep worlds side by side; the
dossier and data go in that folder too, so nothing leaks into the project root.

To shop for a seed before committing to a full run, `seedscan.py` runs tectonics
only (~6s per seed) and reports the geography:

```bash
python3 seedscan.py                       # scan the default seed list
python3 seedscan.py 1 2 3 4 5             # scan specific seeds
python3 seedscan.py --max-lat 55 1 2 3    # try a craton latitude limit too
```

It prints continent count and sizes, island count, how much land is polar, how
much is in the usable belt, and hemisphere balance. Pick one, then
`python3 generate.py --seed N`.

### Import an existing map or heightfield

Open **Advanced settings → Existing map** to upload a PNG, JPEG, or TIFF. Auto
mode understands two useful source types:

- a normal grayscale heightfield, where brightness maps continuously to
  elevation; or
- a basic white-land/blue-water map, where dark neutral border marks remain
  land instead of turning into accidental trenches. Because this source only
  defines a coastline, generated tectonic relief is rescaled inside its land
  and water masks so drainage still has meaningful slopes.

Use the Terrain Import settings to change the sea-level threshold, maximum land
height, ocean depth, curve, or force `terrain_image_mode` to `heightfield` or
`land-water`. The generated project keeps a local copy of the source and writes
`terrain_import.json` with its checksum, mapping, dimensions, realized land
fraction, and scientific scope. The plate layer remains available as a
diagnostic overlay for a true heightfield, while a land/water mask records that
tectonics supplied relief but did not supply the authored coastline. An import and a selected Deep Time era cannot
be used together because they are competing terrain foundations.

**Resize a traced map within the world.** In the coastline review, choose
**A region of a larger planet**, then adjust **Map width in the world** from
5% to 90%. A smaller width makes the world larger around the imported map;
it does not add image detail. The placement preview accounts for latitude and
reports imported land as a percentage of the planet, separately from land
within the source image. Choose generated continents and oceans or **Ocean
only** for the surroundings. Purple in the preview means terrain that has not
been generated yet, whose additional land is not included in that percentage.

For detected drawings, **Generate mountains, valleys and sea depths** keeps
the coastline and supplies relief with coastal slopes and shelves. **Keep my
elevations** preserves a sculpted drawing's heights. Regional completion joins
the map to its surroundings through an exterior transition while protecting
the imported cells. Placement, surroundings, and the chosen interpretation
travel with saved recipes; drawing annotations follow the resized map.
Small features remain limited by the selected simulation resolution. Earlier
worlds need regeneration to receive these terrain changes.

The CLI also accepts a two-dimensional `.npy` array whose values are elevations
in metres. Imported files and completed worlds stay under ignored output
folders and are not added to Git.

**What your map doesn't say.** A silhouette carries a coastline and nothing
else; a painted biome map adds where the forests and deserts are but not how
high its mountains stand. Below the interpreted coastline the workshop lists
the questions the map leaves open and offers worded answers: where the
borrowed relief should gather (along the coasts, deep inland, low and
rolling), how high the peaks reach, whether the land is young and rugged or
old and worn, how deep the seas are, how wet and how warm the world is, and,
when the map carries classes, how closely the climate should follow its
colours. Every answer is an ordinary Advanced setting (`terrain_relief_placement`,
`terrain_land_max_m`, `terrain_range_height_m`, `terrain_height_gamma`,
`terrain_ocean_depth_m`, `global_mean_precip_mm`, `atmospheric_greenhouse_c`,
`terrain_class_steer`), so it shows on the sheet, travels in recipes and can
be tuned by hand; an unanswered question keeps the preset, which is what keeps
older imports reproducible. The questions asked depend on the map: a numeric
grid is not asked how high it is, and painted mountains are not asked where to
rise. The answers are recorded in `terrain_import_recipe.json` and shown under
**How this world was built**.

### Planet and climate control

Advanced settings expose radius, gravity, rotation, day/year length, axial
tilt, orbital eccentricity and phase, star luminosity and distance, land share,
tides, atmospheric pressure, an explicit greenhouse temperature forcing, and
ocean salinity. Water share is the remainder after the land target.

Ice is emergent by default (`target_ice_fraction = -1`). Setting a value from
0 to 0.98 asks the climate solver to tune global cover; the resulting dossier
records the temperature adjustment that was required. Pressure and greenhouse
controls are compact response parameters, not radiative-transfer chemistry,
and the generated provenance says so directly.

### Experimental geological history

The normal Studio and `generate.py` use the stable snapshot tectonics model by
default. Its Euler rotations are organized around a few long, mostly oceanic
primary spreading contacts: plates move broadly away from those ridges, can
rotate around them, and meet again at convergent leading edges. This produces
a correlated present-day solution without pretending to reconstruct its past.
The opt-in **Deep Time** workspace evolves persistent plates and
continental terranes before the familiar world pipeline begins. In Studio you
can paint the initial supercontinent, run the cycle, scrub across every saved
era, keep an era as the foundation, and choose **Generate a finished world
from it**. All history experiments remain local under the ignored `worlds/`
workspace.

The same workflow is available from the command line:

```bash
python3 evolve.py --seed 60613 --out out/my-cycle
python3 evolve.py --duration-myr 500 --step-myr 5 --snapshot-myr 25
python3 evolve.py --star-luminosity 0.85 --orbital-distance 0.92
python3 evolve.py --initial-mask my-supercontinent.png --select-age 240
python3 generate.py --set geologic_foundation_path=out/my-cycle/selected_foundation.json
```

An initial mask may be any black-and-white image: white is continental crust
and black is ocean. Without one, the simulator constructs a single connected,
multi-lobed supercontinent. Each time step transports crust with its plate,
creates ocean floor only at spreading centres, accumulates continental-rift
progress, ages and subducts oceanic crust, thickens colliding continents, welds
sutured plate groups, erodes unsupported relief, and recomputes a lightweight
geological climate proxy. When Milankovitch forcing is enabled, every recorded
era also stores the axial tilt, eccentricity, climatic-precession phase, and
stellar flux that drove its climate. Selecting that era carries the exact
orbital state into the finished high-resolution world.

The output contains:

- `history.json` — configuration, event ledger, metrics, and every available era;
- `history_data.npz` — plate, terrane, crust, relief, event, and climate fields;
- `frames/` — inspectable maps of the recorded eras;
- `selected_foundation.json` and `.npz` — the era nearest `--select-age`.

When an era is promoted, the high-resolution generator preserves its evolved
plate inventory, welded plate groups, continental terranes, crust age,
thickness, rift progress, motions, relief inheritance, and selected geological
age. It then runs the full-resolution boundary response, climate, currents,
rivers, biomes, settlements, realms, names, lore, and map exports. The finished
project receives its own `geologic_foundation.json` and `.npz`, so it no longer
depends on the original experiment folder.

This is a finite-area tectonic history model, not a claim of full mantle
dynamics. It makes breakup, spreading, subduction, collision, suturing,
erosion, and crustal continuity inspectable and reproducible; mantle convection
and paleoclimate remain simplified. Its Milankovitch cycles are deterministic
quasiperiodic forcing rather than an N-body integration. Authors who do not
choose Deep Time keep the established snapshot generator and can set a fixed
orbit in Planet settings.

To audit the generator instead of selecting a lucky result, scan an untouched
batch into a contact sheet, structured report, and recurring-tendency summary:

```bash
python3 worldaudit.py --count 12
python3 worldaudit.py 101 202 303 404 --preset archipelago
```

Audit products stay local under `out/audit/` by default. The report includes
the unfiltered preset-match rate, so merely passing hard safety checks cannot
hide worlds that missed a softer silhouette target.

Requires numpy, pillow and matplotlib. No other dependencies.

---

#### Opt-in ice, isostasy, and sea-level feedbacks

Deep Time runs default to the established model. **Feedback model → Ice,
isostasy & sea level (v1)** adds, once per time step, glacial loading where
the annual-mean climate is below the ice threshold, Airy isostatic depression
and rebound, an ice-volume sea-level fall, the exposed-shelf coastline that
follows, and a linear albedo cooling. The selected era's elevation is then
saved relative to that era's sea level, so the world pipeline inherits the
ice-age coastline. Every history records which model ran and its assumptions;
it is not mantle physics or celestial mechanics. See
`docs/DEEP-TIME-FEEDBACKS.md`.

## Why the map is rectangular

The world is simulated **on a sphere** and drawn equirectangular: it wraps
east–west, and the poles are real poles. That is not a stylistic choice.
Tectonic plates rotate about Euler poles correlated around primary spreading
systems, winds deflect by Coriolis about a rotation axis, and ocean gyres need
enclosed basins with a western boundary.
A flat disc has none of those, so on a disc none of the geography below could
be derived — it would have to be drawn by hand and asserted.

`out/03_globes.png` renders the same world as four orthographic globes, so you
can check that it reads as a planet and not just as a rectangle.

## The causal chain

Each stage is derived from the one above it. Change something early and
everything downstream moves with it.

```
plate mosaic + cratons
        ↓  relative motion across each boundary
mountains, trenches, rifts, arcs, island chains, seafloor age
        ↓  sea level solved for the target land fraction
                    ↓
star luminosity + distance + eccentric orbit + axial tilt
        ↓  inverse-square flux + Kepler residence time + seasons
insolation → temperature (with ice-albedo)
        ↓  pressure belts + thermal lows over land
      WINDS → wind-stress curl → OCEAN GYRES → SST anomalies
        ↓  moisture picked up over warm sea, carried, dropped where air rises
   PRECIPITATION (orographic, convergent, convective; suppressed where air sinks)
        ↓
GLACIAL HISTORY (cold-phase extent → ice flux → erosion, till, lake districts)
        ↓
Priority-Flood basins → seasonal D-infinity runoff → LAKE NODES + RIVER GRAPH
        ↓                         ↓ open outlet / closed retention
stream order + channel form + floodplains → stream-power erosion
        ↓  moon + star tide potential, shelves and coastal funnels
TIDAL RANGE → INTERTIDAL HABITAT + PORT SUITABILITY
        ↓
BIOMES (Köppen) → BEDROCK + SOIL PROFILES → RESOURCE PROSPECTIVITY
                                                     ↓
                                          SETTLEMENT SUITABILITY
                                                ↓
                                     civilisation hearths + roads
```

## What comes out

| file | what it is |
|---|---|
| `01_relief.png` | the main sheet: hypsometric relief, hillshade, rivers, lakes |
| `02_biomes.png` | biomes with canopy density and rivers |
| `03_globes.png` | four orthographic globes |
| `04_tectonics.png` | plate mosaic, boundary types, plate motion |
| `05_biome_key.png` | biome map with a full legend |
| `06`–`10` | temperature, precipitation, seasonal range, aridity, drainage |
| `11_ocean_currents.png` | gyres and the SST anomaly they carry |
| `12_civilisation.png` | settlement suitability, cradles (★), secondary centres (○) |
| `13`–`14` | four-season temperature and precipitation panels |
| `15_winds_*.png` | pressure and prevailing winds, one per season |
| `16_tidal_range.png` | typical coastal tidal range from astronomical forcing and shelf/funnel amplification |
| `17_soils.png` | categorical terrestrial soils over relief, rivers, and lakes |
| Dashboard `Bedrock` view | filterable bedrock classes reconstructed from `world_data.npz` |
| `18_glacial_legacy.png` | maximum reconstructed cold-phase ice influence |
| `19_resources.png` | strongest geological resource province, shaded by prospectivity |
| Dashboard `Watersheds`, `River hierarchy`, `River permanence`, `Lake regimes` | filterable Hydrology V2 graph fields reconstructed from `world_data.npz` |
| `16_atlas_world.png` | illustrated hand-drawn style, whole world (`--atlas`) |
| `17_atlas_region.png` | illustrated regional map (`--atlas-region`) |
| `world_data.npz` | every field as a numpy array, for your own tooling |
| `world_summary.json` | all measurements as structured data |
| `hydrology_graph.json` | depression hierarchy, outlet-defined basins, lake water balances, and the directed reach graph |
| `simulation_health.json` | scored, evidence-backed checks with locations, revision-to-revision changes, and honest model limits |
| `scientific_data_bundle.zip` | numeric GeoTIFFs with TFW/PRJ georeferencing, data dictionary, provenance, GeoJSON, and native NPZ; created from Studio's Export menu |
| `exports/terrain.stl`, `exports/terrain.obj` | terrain surface downloads; also available from Draw your world in v0.8.2 |
| `project_backup.atlas` | complete round-trip project backup containing simulation fields, ordinary rendered products, revisions, lore, campaigns, Chronicle, and regional author state; rebuildable high-density display caches are excluded; import from World Library |
| `terrain_import.json` | source checksum, height mapping and causal scope for imported terrain |
| `tectonic_provenance.json` | plate Euler poles, primary ridge anchors, motion alignment, boundary response, and measured coastal-relief signals; identifies either the default snapshot model or the selected deep-time era |
| `orbital_forcing.json` | exact orbit, seasonal distance/flux samples, atmosphere/ice response, tidal statistics, and model limitations |
| `projections/mercator/` | square Web Mercator relief and biome exports (`--mercator`) |

GeoJSON land outlines and STL/OBJ terrain can also be imported through Create and saved from Draw your world. See the [terrain interchange guide](docs/terrain-interchange.md) for supported geometry, units, resolutions, and complete `.atlas` backups.

Load the raw data with:

```python
import numpy as np
d = np.load("out/world_data.npz")
elev, biome, precip = d["elevation"], d["biome_id"], d["precip_annual"]
```

## Names

`world/names.py` generates toponyms per **language family**, not from one global
pool. Six families; each hearth speaks one, and hearths within ~4,200 km of each
other tend to share a stock — a daughter speech keeps its parent's dictionary
and picks up loanwords from a third family, so neighbours sound related without
sounding identical, and a continent away sounds foreign. Names are deterministic
from the world seed plus the feature's own identity, so they never move between
runs and the map and the dossier always agree.

**Names mean things.** A family is a dictionary, not a bag of phonemes: a few
dozen morphemes, each with a gloss and a set of semantic domains (`khaz` —
stone-born — `stone, land`). Every kind of feature declares the domains it is
about, one morpheme in each name is drawn from that pool, and a candidate whose
roots say nothing about the thing being named is thrown away and drawn again.
So a glacier is built from words for ice and a desert from words for sand, sun
and thirst — and because a compound's head is where the classifying word goes,
the anchor usually sits there: `Jokulfell` is a bare mountain of the glacier.

A stem that already says what the thing is does not also take the generic term:
`duin` means running water, so the river is **The Duin**, not the Duin River.

Because the derivation is real, it is printed. Section 10 of the worldbook and
`Tongues.md` in the codex vault list every name with its roots, what it
therefore means, how to say it, and what a neighbouring people's mouth does to
it. A name is also refused if it collides with somewhere a reader has heard of —
`stan` + `ford` is Stanford, `kawa` + `saki` is Kawasaki — or if one root has
already headed three places, which is the difference between a language and a
generator.

Continents, oceans, enclosed waters, ranges, rivers, lakes, deserts, cities,
realms and places of power all get named; border rivers are named twice, once
in each bank's tongue. Places of power take an older, harsher tongue than
whoever lives near them now.

`name_registry.json` gives every label a stable feature ID, generated form,
pronunciation, gloss, alternatives, lock status, and reader-confusion audit.
`name_choices.json` stores accepted names independently of terrain, so a
re-simulation cannot silently rename an accepted realm. World Brief controls
also enforce the requested syllable ceiling and apostrophe policy during the
draw rather than merely filtering the finished list.

## Editing lore without re-simulating

Generated lore is deterministic, which is what keeps the map, dossier and vault
consistent — but your edits must survive regeneration. Every world folder can
carry a `lore_overrides.json` (next to the terrain `overrides.json`). The forge
generates fresh each run, then the override layer is applied on top: renames,
ruler replacements, timeline events, story hooks and your private notes. Renames
rewrite every cross-reference — allies, rivals, trade routes, codex links — so
a renamed kingdom is renamed everywhere.

```bash
python3 lore_edit.py rename world_60613_balanced world "Vaelmoor"
python3 lore_edit.py rename world_60613_balanced realm "Empire of Kigo" "Empire of Ash"
python3 lore_edit.py rename world_60613_balanced city C3 "The Spire"
python3 lore_edit.py set world_60613_balanced realm C2 '{"ruler": {"name": "Queen Elara"}}'
python3 lore_edit.py event world_60613_balanced "Mythic Dawn" "Year 5" "The first event."
python3 lore_edit.py hook world_60613_balanced "The Glass Fleet" "Adventure" "Glass sails off the coast."
python3 lore_edit.py note world_60613_balanced first_note my_note.md
python3 lore_edit.py show world_60613_balanced
```

Each command re-applies immediately to `world_lore.json` and the Obsidian vault
— no simulation needed. Re-generate or re-simulate the world later and the same
edits come back, because they live beside the terrain edits. The studio exposes
the same layer at `GET/PATCH /api/worlds/<id>/lore_overrides`.

### The Obsidian vault

`codex/` inside every world folder is a ready-to-open Obsidian vault. Generated
pages live under `codex/_generated/`; rebuilding deletes only that folder, so
notes placed elsewhere in the vault survive:
overview, timeline, religions, trade, story hooks, one page per realm, culture,
place of power — and one **city page per settlement**, so every
`[[Capital]]` link resolves to a page you can write. `Novel_Series_Bible.md` states the canon
rules and premise; `novels/_template/` is a per-book plan/characters/beats
scaffold. Structured canon should live in `lore_overrides.json`; free-form
author pages can live anywhere outside `codex/_generated/`.

### Writing the book in the studio

The Write workspace has a **Manuscript** tab. A book is a folder under
`codex/novels/<Book>/` with one Markdown file per chapter and a small
`manuscript.json` that records order, status, word targets, synopsis, point of
view, setting, labels and private notes, so a chapter
written in the studio is at once an Obsidian page, part of the vault zip, and a
page in the Scrivener and Ellipsus transfers. The editor autosaves after a
pause, on blur, and on Ctrl/Cmd+S; every save first copies the previous text
into `.history/` beside the chapter (the newest fifty copies are kept), and a
save based on a stale copy is refused with both texts shown rather than
overwriting either. Unsaved text is also mirrored in the browser and offered
back when the chapter reopens. Chapter changes and exports wait for the latest
writing to save; a failed save keeps the chapter open for recovery. Named H2/H3 scenes form a clickable chapter
outline, and the live session count shows progress since the chapter opened.
Moving a chapter or book to the trash places it under
`codex/novels/.trash/`; the manuscript Trash panel can restore it, and Atlas
never empties that trash automatically. The studio exposes the same
layer at `GET/PATCH /api/worlds/<id>/manuscript` and
`GET /api/worlds/<id>/manuscript/chapter`; whole-book search is
`GET /api/worlds/<id>/manuscript/search`. Manuscript writes never touch a
world field.

Use **Place text** for paragraph alignment, block indentation and page breaks;
inserted maps have editable captions, width and placement. **Style** includes
custom headers and footers, page numbering and cover design. A chosen book
cover or cover map can also represent the world in Library and world menus.
See the [manuscript layout and cover guide](docs/manuscript-design.md).

The manuscript's **World** panel is a gazetteer of everything the world
generated. Search any settlement, realm, culture, tongue, continent, natural
region, mountain range, desert, biome, river, lake, sea or place of power, or
click a `[[link]]` in the chapter, and the panel assembles a writer's dossier
from the saved simulation: where it is and what it is like, the name's roots,
meaning, pronunciation and the names it nearly had, the climate and a
season-by-season table of temperature, rain, daylight and wind (with the local
season named south of the equator), the river at its door and how it floods,
soils, crops, ore and groundwater, the people who hold it and their government,
the sky and calendar (day, year, month, moon, tides), nearby settlements with
distances, roads, sea lanes and travel days by foot, horse, caravan or ship,
the landmarks within reach, and the story hooks, open author questions, faiths,
trade and timeline events the lore attaches to that name. A sensory palette
("on the page") turns the measurements into prompts for what a character would
see, hear, smell and feel. Every fact carries its status: measured by the
simulation, derived from measured fields, a generated suggestion, author
canon, or a writing prompt. The dossier can be inserted as a link, pinned to
the chapter's private notes as Markdown, copied, or shown on the map; the vault
page and realm handbook render beneath it. The same data is served at
`GET /api/worlds/<id>/gazetteer` (index and `?q=` search, `?resolve=<name>`)
and `GET /api/worlds/<id>/gazetteer/entry?id=<kind:feature>`; both are
read-only and never touch a world file. The same gazetteer is a section of
the **Codex** tab, where a `[[link]]` to any settlement, river, range or sea
opens its dossier, and the map's cell inspector offers a "Read the dossier"
button for the settlement, realm, natural region and biome at the clicked
cell. From the Codex, "Write with it" carries a dossier over to the
manuscript panel.

The editor itself is ProseMirror, vendored as one file
(`web/vendor/atlas-editor.min.js`, rebuilt from `tools/atlas-editor/`), with a
Markdown schema that keeps `[[wiki links]]` intact. Type `[[` and a name to
link any vault page — realms, cities, cultures, places of power, natural
regions, your own notes, other chapters — and click a link to read that page
in the **World** panel beside the chapter without leaving the manuscript.
The panel lists world pages already mentioned in the chapter and can insert a
selected page as a link at the caret. **Find** searches prose and chapter
planning cards across the open book and can replace exact text in the open
chapter. The chapter rail has its own icon-only disclosure. **Import writing**
accepts PDF, docx, RTF, OPML, Markdown and plain text. PDF and multi-heading
documents are split into ordered editable chapters, including prologue,
epilogue and front matter, while the original upload is preserved inside the
world. Manuscript imports create one editable chapter set, without a duplicate
Codex article; existing author pages remain intact. Ambiguous lines after a
chapter heading stay in the prose. If the manuscript is empty, the filename
becomes the new book title.
PDFs need selectable text; scan-only files must be OCRed first. A PDF's
running headers, footers and page numbers are dropped, lines are joined back
into paragraphs across page breaks with end-of-line hyphens mended, and short
capitalised lines such as journal or letter headings become headings.
Bold, italic, headings, quotes, lists and scene breaks have buttons and the
usual shortcuts; `# `, `> `, `- ` and `---` convert as you type. If the
editor bundle fails to load, the plain text editor takes over.

The toolbar's **Style** button opens editor zoom and the book settings: author
and subtitle, font, headings, size, line height, text width, paragraph style
(blank line, first-line indent, or both), page margins, running header, footer,
page size and chapter numbering. Zoom is a local writing-view preference; the
book settings drive the editor, reading typography and formatted output.
**Read** flows through the whole book with its title and chapter headings.
**Print / PDF** lets the browser paginate the full text at the selected size
and margins; browsers supporting page-margin boxes also print the chosen
running headers and page numbers. Long paragraphs can continue across pages.
**Insert map…** places a whole-world sheet, plate or city plan in the chapter.
**Checks** reports missing vault links and unavailable map references, with
chapter word-target progress shown separately from reference problems. **Export book…** writes the book in chapter
order as a Word document with a running header and page numbers, a single
Markdown file, or a Scrivener package, under `renders/manuscript/`.

### Version control

The repository tracks code while generated worlds (`worlds/`, `out/`) are
normally ignored. The Studio manifests and revision folders are the project
history for local worlds; `worlds/index.json` is only a cache and can be rebuilt
from manifests and summaries.

### Realm handbooks

Every generation also compiles a **realm handbook per nation** into
`handbooks/` (packaged as `realm_handbooks.zip`): government and ruler, the
capital's measured geography, the realm's biome mix and its named rivers,
ranges, deserts and places of power (each assigned by which realm's
territory actually holds it), allies and disputes, trade touching the
capital, and every timeline event and story hook that names the realm — plus
a writing checklist. The studio downloads them from the Dossier tab.

### Continuity diffing

Every generation and re-simulation stores measurement snapshots for continuity
diffing. The revision system separately captures config, override, canon,
brief, and naming files. After a sculpt you can see exactly what moved:

```bash
python3 world_diff.py world_60613_balanced             # diff vs the last differing snapshot
python3 world_diff.py world_60613_balanced --snapshots # list stored snapshots
python3 world_diff.py world_60613_balanced --baseline 2
```

The report is measured, not invented: planet stats, landmass areas, hearth
movement in km, realm territory shares, and any name that changed. The
studio appends the same diff to the re-simulation log, so the consequence
of an edit is visible the moment it finishes.

### The Lore Editor in the studio

The Dossier tab carries a **Lore Editor** panel: rename the world or any
realm, city, place of power, culture, religion, continent or ocean; edit a
realm's motto and ruler; append timeline events, story hooks and private
notes; or paste raw JSON. Every save goes through the override layer, so it
survives regeneration — the same edits the `lore_edit.py` CLI writes.
Renames are applied simultaneously at name boundaries, so extending a name
such as `Maunguta` to `Maunguta QA` is idempotent rather than becoming
`Maunguta QA QA`. Lore, handbooks, the worldbook, GeoJSON, SVG and the vector
bundle are refreshed together; raster labels are explicitly marked for a later
map refresh.

## The illustrated atlas

`world/render.py` draws the world the way a satellite sees it. `world/atlas.py`
draws it the way a cartographer would — painted base, inked coastlines, and
terrain built from stamped symbols.

```bash
python3 generate.py --atlas                          # whole world, illustrated
python3 generate.py --atlas-region 18,62,-88,-22     # LAT0,LAT1,LON0,LON1
```

The dashboard adds a practical production workflow around those commands. Pick
**Draft** or **Publication** finish, include only world, continent, or regional
sheets, and choose how densely minor villages should be labelled. During the
atlas phase, **Stop after this plate** finishes the active image cleanly and
stores the remaining plate definitions. Open the saved world's Atlas tab and
choose **Render remaining plates** to finish them from `world_data.npz` and the
saved atlas source without re-running geology, climate, hydrology, or lore.

**It draws at three scales, not one.** `km_per_px` decides the language:

| scale | about | draws |
|---|---|---|
| world | > 12 km/px | painted biomes, inked coast, great rivers, city **dots**, continent and ocean names. No trees, no individual peaks. |
| continent | 4–12 km/px | ridge-aligned peaks, forest as a mass with a decorated edge, realm tints, named rivers |
| region | < 4 km/px | the full stamp language, interior forest included, third-tier towns, ports and the keeps that hold the passes |

One language at every scale is the mistake that makes a naive atlas look wrong:
at 38,000 km across, a mountain glyph stands for a thousand kilometres of rock
and a city symbol covers a province.

Mountains are placed along the **ridgeline** — elevation above its own local
mean — with big peaks on the crest, smaller on the shoulders, hills in a
foothill belt, and the valleys left empty. Forests are drawn as a filled mass
with a stippled wash and one irregular row of trees along the edge. Sampling is
blue-noise, not a jittered lattice. Volcanoes sit on the real arc and subduction
seams from `tectonics.py`.

Nothing in this renderer invents geography. Peaks are placed along the orogenic
belts and capped with snow above the local snowline, trees follow canopy density
and switch between conifer, broadleaf and palm by biome, dunes follow the ergs,
volcanoes sit on the young volcanic highlands, and rivers are drawn from the
traced channel paths with width from real discharge. Deltas are drawn only where
`hydrology.py` reports one — a large river arriving with almost no gradient onto
a shelf shallow enough to build on — and the fan is distributaries over water
that already exists, never new ground. The illustration is a costume over
physics that was already solved.

### Coast and sea

Everything drawn near the shore is measured from one field: an approximate
signed distance to the shoreline, **in output pixels**. That is what lets a line
be specified as "1.7 px" and hold its weight from a whole-planet sheet to a
single river valley. Thresholding the upsampled land mask instead — which is
what this used to do — made the coastline as wide as one grid cell happened to
be, so a world sheet got a hairline and a regional sheet got a twenty-pixel
smear of ink.

On top of it: a crisp inked shore, a narrow pale halo inside it, concentric
offshore hachures, a stroke at the shelf break, engraved isobaths, and a faint
portolan rhumb web anchored on the deepest water in frame. The enclosed waters
carry their own names — inland seas, gulfs, bays and straits, found by closing
the coastline at 760 km and classified from each body's area and its length
against its mean width, so a strait is called a strait because it measures like
one. All of it is switchable:

```bash
python3 generate.py --atlas --set atlas_coast_hachures=0 --set atlas_sea_rhumbs=false
python3 generate.py --atlas --set palette=parchment      # the older muted ramp
```

### Type

Four sizes and three treatments, applied consistently, because on a published
map the type *is* the hierarchy: water always italic, political always tracked
caps, physical always small caps (synthesised — initials full size, the rest
uppercase at three-quarters). Names for linear features are set glyph by glyph
along the arc length of the feature's own centreline, so a river name follows
the channel round a bend instead of being a straight box pretending to.

Every name is placed against a hard neat line, its own feature mask, and a
measurement of how busy the ground under it is. Anything that cannot satisfy all
three is dropped and reported to stdout:

```
labels 03-fyrnfau.png: 24 set, 6 dropped, 0 clipped, 0 overlapping, 0 off their feature
  dropped: rangex1, riverx2, townx3
```

### Seven styles, seven cartographers

`world/styles.py` renders the same world as seven traditions, not seven filters:
ink-on-parchment with drawn profile ranges; a working nautical chart with rhumb
webs, wind roses and soundings and a deliberately blank interior; a modern
hypsometric atlas with graticule and elevation key; a clean coastline-only base
for colouring or editing; a separate realm map whose polities grow from
civilisation centres by travel cost; a printable black-and-white sheet with
sparse working ink; and a grimdark sheet where red is spent only on the
burning, blighted, and supernaturally dangerous ground—not political borders.

The dashboard also offers six **cartographer reading desks**: curated sets for
royal surveying, blue-water navigation, field naturalism, court history,
monastic copying, and forbidden lore. A desk only lists views that actually
exist for the current build and keeps unavailable recommendations visibly
labelled, so an older or atlas-free world never pretends to contain missing
work.

### Explore the world without opening its output folder

The main map can overlay capitals, settlements, ports, places of power, author
story pins, and mountain passes. Selecting a marker opens its generated lore,
realm or culture context, story hooks, and any author canon attached to the
same stable feature identity. Filters are remembered locally and do not change
the simulation.

Use **Regional lens** to click anywhere on the world—or choose a named atlas
region—and receive a wrap-aware high-density crop plus measured elevation,
temperature, rainfall, dominant biome, realm, resources, water features, and
nearby lore. Four regional layers and several journey-scale radii are available,
including across the antimeridian. Existing saved worlds gain both tools when
reopened; regeneration is not required.

High-density saved-field rendering is limited to absolute multiples of the
saved simulation grid: **1x, 2x, 3x, or 4x**. Continuous fields use bicubic
interpolation; categorical fields use nearest-neighbour; eligible two-class
boundaries are interpolated and thresholded. These higher-pixel-density
drawings reduce blur, but they do not increase simulation resolution or create
features below one saved cell. ML super-resolution is intentionally out of
scope.

The local read-only endpoint
`/api/worlds/{world_id}/scaled-map?view=relief&scale=3` serves these drawings
for relief, biomes, eligible scalar climate/water fields, and filterable soils,
bedrock, resources, realms, and hydrology views. One server-side registry
declares each view's required fields and every field's continuous,
categorical, binary-boundary, or derived semantics. Captioned analytical,
seasonal, composite, illustrated, and projection sheets remain Original-only
unless they can be cleanly rerendered from numerical fields. The endpoint
rejects unsupported views and scales, reuses a dependency-keyed PNG cache, and
returns an ETag so the dashboard can revalidate without downloading an
unchanged map.

Map-catalog schema 8 attaches a `resolution` capability to every view. Eligible
saved-field views advertise the supported scales, endpoint, current drawing
size, saved simulation size, kilometres per cell from Render Studio's honesty
calculation, and the plain-language limit shown by the persistent dashboard
badge. Scaled PNGs carry the same drawing-versus-simulation statement in their
text metadata. Static, composite, illustrated, projection, imported,
unavailable, and vector products explicitly report why a raster-density
selector does or does not apply; the vector sheet remains the
unlimited-sharpness option for linework.

The `@2x`, `@3x`, `@4x`, and dynamic density PNGs are rebuildable display
caches, published atomically and invalidated by simulation/config dependencies.
Each world has a 512 MiB least-recently-used cleanup budget. These files and
their metadata sidecars are left out of `.atlas` project backups, discarded
before a world enters Trash, and rebuilt on demand after restore. Durable 1x
projection sources and ordinary exported products remain in the project.

Deep Time histories include play/pause, four playback speeds, looping, a clear
era counter, and a concise narration of each era's dominant events. Playback is
an inspection tool only: an era still becomes a finished world only when the
author explicitly promotes it.

### Moisture provenance and ridge systems

Two descriptive maps read straight from saved fields. **Moisture provenance**
shows, for each cell, the share of annual rain that came from ocean
evaporation, from land evapotranspiration recycling, and the unresolved share
no tracer explains — the last is the map's own uncertainty layer. **Mountain
ridge systems** shows the crest, relief, height, and plate-boundary evidence
behind each range and the thinned centerlines that make ranges read as
continuous systems; the atlas places its peaks and range names along those
centerlines. Neither map edits terrain or rainfall; worlds saved before these
fields existed need one re-simulation.

## The impossible layer

`world/fantasy.py` adds what physics never will — but places it by rule, so the
magic still has a *reason*:

| kind | wants |
|---|---|
| Blighted waste | good, settled country — spreads downwind from its origin |
| Ashlands | downwind of an active volcanic highland |
| Firelands | directly on young volcanic rock |
| Fungal forest | hot, wet, flat, badly drained, closed canopy |
| Silverwood | deep old forest, far from any hearth |
| Frostbound reach | ground already below freezing |
| Glass waste | the floor of an existing desert |
| Floating isles | above broken, uplifted crust |
| Drowned ruins | the shallow shelf, on land the sea took |
| The Maelstrom | deep water, far from any shore |

Blight and ash are stretched along the prevailing wind and their centres pushed
downwind, so they lie the way something airborne actually falls. Leylines link
the sites as a minimum spanning tree — every site connected, no redundant
crossings. Every region is listed in the dossier with its cause.

Turn it all off with `--set fantasy_enabled=false`, or drop one kind with
`--set theme_ocean=false`.

Roads and realms come from `world/settlement.py`. Routes take the cheapest
ground rather than the straight line — paying for slope, altitude, marsh and
river crossings — so they hug valleys and find passes. Realms grow outward from
each hearth by that same travel cost, which puts the frontiers on the ranges and
the straits.

## Tuning it

Every low-level simulation value is in `world/config.py`, grouped
in the order the simulation uses them, each with a note. Nothing is hidden
inside a module. Change them in the file, or from the command line without
editing anything:

```bash
python3 generate.py --list-config
python3 generate.py --set axial_tilt_deg=35 --set n_cratons=18 --set relief_scale=1.6
```

`--set` reads each field's declared type, and an unknown name suggests near
matches rather than failing silently.

Common levers:

| you want | change |
|---|---|
| no continents on the poles | lower `craton_max_latitude_deg` (58 now; 90 = off) |
| more, smaller continents | raise `n_cratons`, lower `craton_radius_km` |
| one supercontinent | `n_assemblies = 2`, `lone_craton_chance = 0.1` |
| more coastline and islands | raise `craton_warp`, `n_microcontinents` |
| a wetter world | raise `global_mean_precip_mm` or `evaporation_rate` |
| harsher seasons | raise `axial_tilt_deg` |
| a hotter or colder star system | `star_luminosity_solar`, `orbital_distance_au` |
| unequal seasonal lengths and strengths | `orbital_eccentricity`, `periapsis_phase_deg` |
| stronger or weaker tides | `moon_mass_lunar`, `moon_distance_km`, `tidal_amplification` |
| tighter wind belts | lower `day_length_hours` (stronger Coriolis) |
| bigger deserts | raise `hadley_edge_deg`, raise `subsidence_suppression` |
| higher mountains | raise `max_orogeny_m`, `summit_soft_ceiling_m` |
| more or fewer primary spreading systems | `primary_ridge_count` |
| looser or stronger shared plate motion | `plate_motion_coherence`, `plate_motion_twist` |
| longer / rounder inland basins | `interior_basin_aspect_min`, `interior_basin_aspect_max`, `interior_basin_lobes` |
| an ice age | drop `equator_sst_c` and `polar_sst_c` by 6–8 °C |
| more rivers drawn | lower `river_threshold_km2` |
| more perennial rivers | raise `groundwater_baseflow_fraction` or lower `river_perennial_min_fraction` |
| more snowmelt-dominated rivers | raise `glacier_melt_mm_yr` or `snowmelt_factor_mm_c_day` |
| more braided channels | raise `sediment_supply_scale` or lower `channel_braiding_threshold` |
| more mature meanders | raise `landscape_erosional_age_myr`, `channel_meander_scale` |
| more / fewer lakes | `lake_min_depth_m`, `lake_min_drainage_km2` |
| more closed saline lakes | raise `lake_evaporation_scale`, `lake_seepage_mm_yr` |
| rougher / cleaner illustrated lake shores | `atlas_lake_shore_detail` |
| stronger / weaker ice-age terrain legacy | `glacial_history_strength`, `glacial_max_cooling_c`, `glacial_lake_density` |
| smoother or rawer terrain | `erosion_passes`, `erosion_strength` |
| wider continental shelves | raise `shelf_outer_km` |
| broader or steeper coastal transitions | `coastal_transition_km`, `coastal_rise_m_per_km`, `active_margin_rise_m_per_km` |
| continents split at map edge | `center_continents` (on by default) |
| no graticule or titles | `draw_graticule=false`, `draw_titles=false` |
| different hearths | `n_cradles`, `n_secondary`, `cradle_min_separation_km` |

## How this world was built

Every saved world records the full resolved configuration it was built with —
336 fields. Almost none of them were chosen by anyone, so the World tab does
not list them. **How this world was built**, a disclosure in the world panel,
shows the short answer instead:

- the **seed** and the **preset**;
- the **grid**, and whether it was reduced from that preset's full resolution;
- whether the world was built on an imported heightfield, a Tectonic Director
  intent, or a saved geological history;
- and the settings that **differ from the preset** — usually a handful of rows,
  each showing the value and what the preset had asked for.

Two deliberate omissions. Filesystem paths are not reported: `out_dir` differs
from the default on every run and is bookkeeping, not design. And the grid is
described as an observation rather than a recovered choice — the record stores
the resolution a Quick run produced, not the fact that Quick was chosen, so
claiming the latter would be a guess dressed as provenance.

The panel also answers the question it sits next to: whether the illustrated
atlas can still be made.

**Reseed this world** sits at the bottom of the same panel. It builds a new
world beside the current one from exactly the same inputs under another seed.
For a world built on an imported or drawn map the prepared foundation, its
class raster and its confirmed interpretation travel straight from the world
folder, so the coastline is not confirmed a second time. Three scopes say
which seed moves: *everything the seed decides* changes the relief borrowed
inside a coastline mask, any generated land beyond a placed map, climate
detail, rivers, hearths, names and lore; *the story only* sets `story_seed`
and redraws places of power, names, realms and lore on identical land; *the
land only* moves the world seed while the story seed holds. The new world
records where it came from (`lineage.json`, and a line in its build record),
and the source world is never written to. `story_seed` is a plain setting
(-1 follows the world seed) and can also be set by hand on the Advanced sheet
or from the CLI with `--set story_seed=777`.

### Creating the illustrated atlas later

A world built without the illustrated atlas can usually still grow one. The
plates are drawn from the saved fields and plate framing, so **terrain,
climate, rivers, settlements, names and lore are not re-run** — only the sheets
are drawn.

Look for **Create publication atlas** in the World tab, or open World → Atlas,
where the same action appears alongside the plate browser with a draft-quality
alternative.

Three situations, and the panel distinguishes them:

| State | What you see |
|---|---|
| Plates already drawn | How many |
| No plates, atlas source saved | A pointer to **Create publication atlas** |
| No plates, no atlas source | That re-simulating once with the atlas enabled is what creates them |

The last case covers worlds imported or built outside Atlas Studio, and worlds
predating deferred-atlas sources. Atlas refuses those before starting a job
rather than reporting a rebuild that could never work.

### Validating a saved world

`python validate_science.py --world worlds/<id>` checks the numerical
archive, the moisture budget (source rasters must reproduce annual rainfall;
older worlds report the legacy ocean-fetch method), the river reach graph
(acyclic, known basin terminals, lake outlets that agree with openness), the
road and sea-lane network among major settlements, and the hydrology metrics
in `docs/HYDROLOGY-VALIDATION.md`. `python calibrate.py --worlds --cohort
fast` generates six compact worlds and records climate, hydrology, ecology,
society, health, runtime, memory, and artifact-size distributions against a
reviewed baseline; the full source gate runs it.

## Recipes

Advanced Settings has 288 inputs. A **recipe** is a name for a combination you
arrived at: the preset you started from, plus the settings you changed on top
of it. Recipes are listed under *Your recipes* in Advanced Settings, right
below Save, Export and Import, and in the **World shape** list beside the
built-in presets. A row in that list loads the recipe onto the sheet.

- **Save as recipe** — beside Advanced Settings' Generate button. Names what is
  currently on the sheet.
- **Export recipe / Import from file** — a recipe is a small JSON file.
  Importing previews it and asks before anything is applied; choosing a file
  never changes the sheet on its own.
- **Build another like this** — in the World tab's *How this world was built*
  panel. Loads that world's preset and settings into Create. The **seed is not
  copied**, so you get a different world built the same way.
- **Last generated** — written automatically at the start of every run that
  carried custom settings, so you never have to predict that you will want
  them. Generating opens the new world, and opening a world loads its own
  configuration into the sheet; without this, the settings behind a
  disappointing world were gone by the time you decided to change one. It uses
  a reserved slot that does not count against your 24 and is never evicted by
  a recipe you named. Each run replaces it, so save one under your own name to
  keep it.

Changing the world shape rebuilds the sheet from that preset, which discards
everything you changed. It now says so first — *"Discard 3 changed
settings?"* — and stays quiet when there is nothing to lose or when that exact
sheet is already saved as a recipe.

When a run finishes, the completion panel names the recipe it saved and offers
**Adjust these settings**, which loads it and opens Advanced Settings — the
whole round trip from "not what I wanted" back to the sheet in one click.

The sheet itself now survives a reload. What you have changed is kept as you
change it and restored on the next load, including which entry the World shape
picker was on, so a refresh or a crash no longer puts you back at preset
defaults. The **Advanced settings** button on Create carries the count, so a
restored sheet is never invisible from the page where you press Generate.

A recipe stores the *overrides*, not the resolved configuration. Saving all 336
fields would be a snapshot that stops matching the moment a preset is updated;
saving the handful you changed keeps working.

Up to 24 recipes, 64 KB per imported file. Only real setting names survive an
import, so a file containing paths, prototype keys or anything that is not a
setting is refused with a note saying what was ignored. Recipes live in this
browser or installation and are **not** cleared by *Reset all app settings* —
half an hour of tuning is authored work, not a display preference. Export is
how you move one to another machine.

Note that "Clear overrides" now asks before discarding, and says how many
settings you are about to lose. The button previously beside it, *Load from
preset*, has gone: it loaded nothing, and did exactly what Clear overrides
already did.

## App settings

The gear beside **Help & learn**, or `Ctrl`/`⌘` `,`. It changes how Atlas
Studio looks and behaves on this computer, and nothing else: **Appearance**,
**Accessibility**, **Workspace & layout**, **Creation defaults**, **Data &
privacy**, **Updates & support**, and **Release notes**. Changes apply
immediately; there is no Save button that could disagree with what is on screen.

### Three kinds of memory, kept apart

Atlas remembers things in three different senses, and the settings surface only
touches the first two.

| What | Where it lives | Does *Reset all app settings* clear it? |
|---|---|---|
| Theme, text size, density, motion, startup destination, update checks | This browser or installation | Yes |
| Hidden layout regions, collapsed panels, remembered sections, generation defaults, the creation guide | This browser or installation | Yes |
| Seed, physical settings, climate, tectonics, lore, canon, revisions, briefs, unsaved sculpt edits | Saved with the world | **No** |

The reset confirmation names what it clears. Your worlds, maps, lore,
revisions, drafts and project backups all survive it — including an unsaved
sculpt edit or a brief you were part-way through.

Preferences are local to one browser or one installed copy. There is no
account and no synchronisation, so they do not follow you to another machine.
Exporting a theme is the only way to carry anything across, and it carries only
that theme.

### Themes change chrome, never output

Maps, illustrated plates, vector and scientific exports, PNG products and
project backups are drawn from the world. Nothing that produces them can see
the theme: no Python module reads an appearance preference, and the settings
surface makes exactly one network request — `GET /api/app-info` — with no body.
This was measured rather than assumed: a generated world's 121 files hash
byte-for-byte identical across theme, text-size and density changes.

Panels that float over a map — the cell inspector, Regional Lens, Climate Lab,
the Weather year, Erosion Lab, the map HUD — keep a dark backing in every
theme, because the thing they must stay readable against is the map, not the
interface.

### Built-in themes

- **Atlas Dark** — the original warm charcoal and brass.
- **Parchment Light** — warm paper, deliberately not a white inversion. The
  accent goes dark so it reads on paper, and shadows and lines are warm and
  shallow.
- **Follow system** — resolves to one of the two and re-resolves live. The
  choice is stored, not the result, so following the system stays following it.

Every text colour in both themes clears WCAG AA (4.5:1) against every surface
it can sit on. This is computed in the test suite rather than recorded as a
number, so it cannot quietly stop being true.

### Custom themes are colours, not stylesheets

A custom theme is a small JSON file of named colours:

```json
{
  "schemaVersion": 1,
  "name": "My Atlas Theme",
  "base": "dark",
  "tokens": { "--bg": "#131417", "--ink": "#eceef2", "--accent": "#d8b163" }
}
```

Every value must be a six- or eight-digit hex colour, and each is applied
individually as a CSS custom property. A `url()`, a `var()` reference, a
gradient, a selector, a property name, a script string and a `javascript:` URL
are none of them that shape, so they are all refused by the same rule rather
than by a blocklist. A theme cannot add styles, fonts, images or links, cannot
reach the file system, and cannot alter a world or anything you export.

Other limits worth knowing:

- Up to **12** saved themes, **64 KB** per imported file.
- Colours you leave out inherit from the base theme you declared.
- Names Atlas does not recognise are ignored and reported, not silently kept.
- Map backings cannot be themed even by naming them correctly.
- An imported id never overwrites a theme you already have.
- **Contrast is checked before a theme can be applied.** Eight critical text
  pairs must clear 4.5:1, and a theme that fails is refused with the pair and
  the ratio named — "Body text on the app background is 1.01:1. It needs
  4.5:1." A weak focus ring warns without blocking.
- Choosing a file previews it as a draft. Nothing is saved until you apply it,
  and the dashboard keeps the theme you already had until then.
- Deleting the theme in use returns you to Atlas Dark.
- An unreadable or corrupt saved theme is dropped on load rather than applied.

Exporting writes the schema version, name, base and colours. No paths, no
worlds, no other preferences, no tester identity.

### Storage and display cache

**Data & privacy → Storage and display cache** measures where Atlas keeps
bytes on this computer: simulation fields and saved maps, author content,
atlas plates, the rebuildable display cache, exports and renders, revisions,
project backups, and the trash. Only the display cache — scaled sheets,
derived style images, generated Codex pages, job checkpoints, and render
previews — can be removed here, and only after a preview lists every file.
Simulated fields, saved maps, and anything you wrote are never classified as
cache. A retention preference bounds the cache by size and age; Atlas trims it
automatically at most once an hour, and views rebuild their cache the next
time they open. Project backups leave the display cache out unless you ask
for it, because it is rebuilt after import.

### Updates and support

Atlas checks published GitHub Releases at most once a day at startup. That
check can be turned off in **Updates & support**; **Check now** keeps working
either way, so turning it off stops Atlas reaching the network on its own
without taking away your ability to ask.

**About** shows the running version and build mode. In the installed app it
also shows platform, architecture, folders and tester id from the native
bridge; in an ordinary browser tab it shows name, version and mode from a small
read-only endpoint, so the version is answerable either way. **Copy app info**
copies name, version, build mode and platform for a bug report — never paths,
keys, environment variables, world names or anything you have written.

**Release notes** opens the history inside App settings, starting at the
running version. Choose a version or use **Older** / **Newer** to read its
changes. Bundled notes work offline in both the browser and installed app;
upcoming work is explicitly marked as not released. **Check for newer notes**
contacts the public GitHub release portal only when clicked, then saves the
published history locally for later offline reading. A failed refresh keeps
the saved notes available.

Diagnostics bundles are assembled in Python from build and system information
plus redacted logs. App settings and custom themes live in browser storage and
are never read when a bundle is built, so no theme can end up in a support
archive.

## Modules

| file | responsibility |
|---|---|
| `world/sphere.py` | spherical grid, 3D noise, jump-flood distance, smoothing |
| `world/tectonics.py` | plates, cratons, boundary classification, relief, sea level |
| `world/geologic_history.py` | opt-in persistent crust, plate evolution, geological events and era snapshots |
| `world/orbit.py` | stellar flux, eccentric orbits, seasons, and Milankovitch-style forcing |
| `world/climate.py` | insolation, temperature, pressure, winds, currents, rainfall |
| `world/hydrography.py` | Priority-Flood conditioning, depression hierarchy, and lake-node records |
| `world/hydrology.py` | seasonal runoff, D-infinity routing, lake balance, channel graph, morphology, erosion |
| `world/hydrology_export.py` | portable basin, lake, and directed-reach graph manifest |
| `world/tides.py` | lunar/stellar equilibrium tides, coastal amplification and intertidal area |
| `world/biomes.py` | Köppen classification and canopy density |
| `world/glaciation.py` | cold-phase ice extent, flow, erosion, till and sub-grid lake density |
| `world/surface.py` | tectonic bedrock, soil classes, depth, fertility, drainage and rockiness |
| `world/resources.py` | basin-, shield-, arc- and climate-driven resource prospectivity |
| `world/civilization.py` | settlement scoring and hearth selection |
| `world/settlement.py` | least-cost roads and travel-cost realms |
| `world/fantasy.py` | magical regions and leylines, placed by rule |
| `world/names.py` | language families and toponymy |
| `world/naming.py` | stable name choices, alternatives and confusion audit |
| `world/brief.py` | author-facing intent schema and compiler |
| `world/search.py` | constraint-scored, diversity-aware candidate search |
| `world/metrics.py` | topology contracts, shape distance and story affordances |
| `world/manifest.py` | atomic project identity and restorable revisions |
| `world/project_backup.py` | safe complete-project `.atlas` backup and collision-free import |
| `world/labels.py` | type placement: neat line, feature masks, curved setting |
| `world/styles.py` | seven cartographic traditions rendered from the same world |
| `world/projection.py` | spherical Web Mercator reprojection and export bundles |
| `world/tectonic_provenance.py` | inspectable plate motion, boundary and relief evidence |
| `world/audit.py` | multi-seed distributions, repetition flags and contact sheets |
| `world/render.py` | satellite-style map rendering |
| `world/atlas.py` | illustrated hand-drawn atlas rendering (stage orchestration, labels, apparatus) |
| `world/atlas_stages.py` | atlas render stages with immutable inputs and per-stage timing/memory diagnostics |
| `world/ridge_skeleton.py` | evidence-backed mountain-range centerlines with provenance; never edits elevation |
| `world/moisture.py` | saved moisture-provenance tracers and budget closure |
| `world/hydrology_metrics.py` | river-network metrics measured before any retuning |
| `world/calibration.py` | fixed structural calibration cohorts and drift evidence |
| `world/calibration_world.py` | full saved-world collectors and compact-world cohorts |
| `world/scientific_validation.py` | saved-archive and saved-world invariants |
| `world/jobs.py` | background job registry, checkpoints, failure classes, memory-aware queueing |
| `world/storage.py` | storage breakdown, evictable display cache, retention policy |
| `world/brushes.py` | procedural painted sprite stamps |
| `world/analysis.py` | connected components and measurement |
| `world/lore.py` | the Lore Forge: cultures, realms, religion, trade, timeline, hooks |
| `world/codex.py` | Obsidian vault builder: realms, cities, novels, author notes |
| `world/lore_override.py` | author's lore-edit layer that survives regeneration |
| `world/progress.py` | weighted phase model behind the studio's progress bar and ETA |
| `worldbook.py` | writes WORLDBOOK.md |
| `lore_edit.py` | edit a world's lore from the command line, no re-simulation |
| `verify.py` | legibility, golden-image, determinism, history-independence and runtime checks |
| `devplate.py` | caches one simulation and re-renders plates from it |
| `worldaudit.py` | CLI for honest multi-seed tendency reports |
| `evolve.py` | CLI for generated or author-drawn supercontinent-cycle experiments |

## Known limits

Things that are approximated, in case you build lore that leans on them:

- **Desktop is the authoring target.** The responsive mobile layout preserves
  navigation and supports review, but generating, comparing, sculpting, writing,
  and publishing a world are designed for a laptop or desktop display.
- **Drawing density is not simulation detail.** Auto and 2×–4× make eligible
  saved-field maps hold up better while zooming, but they interpolate the same
  saved cells. Static illustrated, composite, seasonal, and projection sheets
  remain Original-only; use the vector sheet when linework must stay sharp at
  arbitrary scale.

- **Deep Time is opt-in and finite-area.** The default generator remains one
  kinematic snapshot. Its motion field is correlated around generated primary
  ridge systems and produces convergent leading edges, but it does not claim
  that today's continents were transported from an actual prior configuration.
  Deep Time transports persistent raster crust across
  persistent plates for hundreds of millions of years, but it does not solve
  mantle convection or reconstruct Earth's full thermochemical physics. Each
  full world writes `tectonic_provenance.json`, which identifies the model used
  and exposes its measured signals. Both models also repair sampled four-way
  plate crosses into nearby triple junctions and record the topology audit.
- **Four seasons, not twelve months.** Köppen thresholds that are defined
  per-month are applied per-season here, so climate boundaries are slightly
  coarser than a real classification would give. The dry-climate threshold's
  seasonality term uses Köppen's real 70% warm-half/cold-half rainfall test,
  with a half-year taken as the two warmest or two coldest seasons ranked per
  cell and weighted by orbital residence time. `world_config.json` records
  `biome_model_version` so a world states which classifier produced it;
  worlds generated before version 2 keep the biomes they were built with.
- **Orbital cycles are forcing, not celestial mechanics.** Fixed worlds use
  inverse-square stellar flux and Kepler residence-time weighting for their
  configured orbit. Deep Time combines the familiar obliquity, eccentricity,
  and climatic-precession bands as reproducible quasiperiodic terms; it does
  not integrate perturbations from a complete planetary system or let orbital
  parameters feed back into plate motion.
- **Tides are climatological, not a tide table.** The moon and star set an
  equilibrium range, then continental shelf and coastal-enclosure proxies
  amplify it. This is useful for macrotidal coasts, intertidal habitat, and
  port suitability, but it is not an hourly shallow-water simulation and does
  not resolve amphidromic systems, local harbour resonance, or multiple moons.
- **No thermohaline circulation.** Ocean currents are wind-driven only. There is
  no deep overturning, so no conveyor-belt heat transport.
- **Erosion runs two passes**, not to equilibrium. River valleys are real but
  young-looking; there is no long-term peneplanation. `--set erosion_passes=3`
  buys sharper divides for a few seconds.
- **Hydrology is regional, not computational fluid dynamics.** Hillslope flow
  is distributed along a continuous D-infinity bearing and channels are a
  directed graph with sub-cell geometry, lake nodes, seasonal discharge and
  morphology classes. Bankfull widths, braiding and meanders are physically
  constrained regional estimates; the model does not resolve individual bars,
  levee breaches, daily floods, groundwater aquifers in 3D, or water chemistry.
- **Soils are regional pedology, not laboratory horizons.** The model derives
  readable parent material and profile properties for worldbuilding and land-use
  decisions; it does not solve mineral chemistry, texture fractions, pH, or
  horizon-by-horizon transport. On snapshot worlds, crustal age is an explicit
  tectonic proxy. A selected Deep Time foundation supplies its simulated age.
- **Resources are prospects, not proven reserves.** A high value means the
  simulated setting can form and preserve that deposit family. The model does
  not drill wells, solve basin temperature through time, measure grade or
  tonnage, model economics, or guarantee discovery. Multiple resource fields
  can overlap; the categorical map shows only the strongest local family.
- **Glacial history is reconstructed, not integrated through every ice age.**
  A bounded cold-phase climate expands ice from polar and alpine accumulation,
  routes it over an ice surface, and applies flux-dependent erosion and retreat
  deposits before rivers run. The snapshot model does not solve time-stepped
  ice dynamics, isostatic rebound, ice-volume sea-level feedback, or climate
  feedback from the altered terrain. Optional Deep Time ice feedbacks add
  bounded ice-volume sea-level and isostatic responses; they are not a full
  ice-sheet dynamics model. Large carved basins can become resolved lakes; smaller
  tarns and kettle ponds are reported honestly as a sub-grid density field.
- **Land needs crust to stand on.** Sea level is solved by bisection to hit
  `target_land_fraction` whatever the cost, so asking for more land than there
  is continental crust does not fail — it drains the sea into the ocean basins
  until enough *seafloor* is exposed to make up the difference, and the result
  is a world whose median ground is above 2,000 m and whose biomes are
  two-fifths bare alpine rock. Continental crust is now raised to at least 1.35
  times the requested land (Earth's ratio, the surplus being shelf), and the
  run says so when it does.
- **Settings are bounded where a value would break the world**, not where it
  would merely make a strange one. A 54° tilt, an ocean planet, twice Earth's
  relief — all still reachable. What is bounded is the handful of values that
  make the simulation meaningless, cost memory quadratically, or are counts
  that cannot go negative; `world/config.py` lists them in `LIMITS`, the studio
  shows each range beside the field, and the API clamps anything that arrives
  outside it.
- **Every world records the config it was built from**, in `world_config.json`
  beside its plates, with the studio's overrides also kept in the library
  index. Without that a saved world cannot be reproduced or diagnosed: one
  world generated from the settings tab turned out to have inland canals
  through its continents, and because the settings were never written down,
  neither the shipped preset nor the commit before it rebuilt that coastline —
  there was no way to tell whether the code or the settings had produced it.
- **Rifts come in segments, not ditches.** A continental rift used to be cut at
  full depth along a boundary's entire length, so a 5,000 km rift became a
  5,000 km trench — and at a generous land fraction that trench floods end to
  end and saws the continent in half. East Africa is the shape copied instead:
  Albertine, Tanganyika, Malawi, each a few hundred kilometres, separated by
  structural highs the rift never broke through — and those highs are given
  real relief, not just a shallower trough, because a sill sitting at ambient
  elevation floods along with the rest and the chain is only broken on paper.
  Measured at full resolution over ten worlds, including settings pushed to
  their allowed extremes: zero continent-splitting channels, worst aspect ratio
  around 7 (the Red Sea is 6.3), and the count of large enclosed inland seas
  essentially unchanged. The canals die; the seas live.
- **Continents are shaped, not just crinkled.** Craton arms reach out from
  their nucleus, a long-wavelength warp pulls gulfs into the coast, and a few
  discrete intracratonic basin systems sag deep enough that some of them drown
  — the Hudson Bay mechanism. Each system follows a random structural axis and
  joins several offset lobes, avoiding the large circular "drilled hole" seas
  produced by radial depressions. Each world also draws its own shaping
  strength from a lognormal, so most sit near the configured values and a rare
  one comes out far more lobed than the rest. Extremes are made *rare*, not
  impossible: the vast inland sea is the thing a world gets remembered for.
- **Lakes** are filled depressions, traced at their shoreline and judged as
  whole basins. The current lake-node model balances inflow against evaporation
  and seepage, solves lake level and reports overflow or closed-basin behavior.
  These are regional water balances, not daily lake forecasts. Depth is asked
  of the basin's deepest point, not of every cell: requiring the whole floor to
  be hundreds of metres down sounds conservative and is really a way of having
  no lakes at all — applied to Earth it rejects Victoria, Erie and Titicaca,
  and it left this generator with 21 lake cells on a planet. Ribbons are kept
  out by a width test instead, which is the question that was actually being
  asked: a lake has to survive a one-cell erosion, so it has an interior rather
  than being a flooded thalweg. Lake cover now runs near 1–3% of land against
  Earth's 1.8%.
- **Every substantial landmass gets a city.** Hearths are drawn by a global
  greedy over habitability, which is realistic — Afro-Eurasia really does hold
  most of Earth's ancient cradles — but a global greedy can also shut a
  continent out completely. One world put 76% of its cities on one landmass and
  left an 18-million-square-kilometre continent with no city, no realm and 100%
  wilderness, despite having better 95th-percentile farmland than the winner.
  Landmasses above `settled_landmass_min_km2` that came away with nothing are
  given one seat, and that seat sorts first for realm seeding, so the continent
  is ruled rather than merely dotted. Islands below the threshold stay wild.
- **Reproducibility is checked two ways, because one is not enough.** The same
  seed in two separate processes must give byte-identical plates
  (`verify.py --determinism`), *and* a seed must render identically whether or
  not the process drew a different world first (`verify.py --isolation`). The
  second exists because the first cannot catch a cache that leaks state between
  worlds — both of its runs have the same history. That is not hypothetical: the
  glyph cache keyed a letter's rotation to 1.5° while drawing it at the exact
  angle, so eight of twelve plates changed depending on what had been rendered
  before them.
- **Atlas labels are placed, not typeset.** Placement is greedy in priority
  order — ocean, continent, realm, range, river, city, place of power — against
  a hard neat line, a per-feature subject mask and a contrast measurement of the
  ground under the type. It is checked rather than assumed: `verify.py --labels`
  asserts zero clipped names, zero label-on-label overlaps and zero names off
  their own feature on every plate of every seed it renders. What it does *not*
  do is line-break a long name, stack a name over two lines, or reflow a page:
  when a name will not fit at any rung of its shrink ladder it is dropped and
  reported, which is honest but is not what a typesetter would have done.
  Because dropping is safe, continent sheets offer the third settlement tier
  too and let the placer take what fits — a continent plate went from about
  twenty labels to a hundred and fifty without a single overlap. The key names
  the *places* it keys, not their terrain classes: the world already generates
  "The Ash Waste of Zaumsa", and printing "Ashlands" instead threw away the
  most evocative words on the sheet.
- **Stamps are procedural, not hand-painted.** They are shaded, textured and
  varied, but an artist drawing each symbol by hand still beats them on
  silhouette character.
- **Mountains read as massifs, not as chains.** Peaks follow the ridgeline of
  the elevation field, and at two erosion passes that field is still blobbier
  than a real cordillera. A range comes out as a dense clump of overlapping
  peaks rather than the single linear spine a published map draws.
- **Coastline detail below one cell is invented.** The simulation resolves the
  shore to about one grid cell; `atlas_coast_detail` adds a sub-cell crinkle
  within that tolerance so the line behaves the way a coast does instead of
  like the bilinear interpolation of a square grid. Set it to 0 for a shoreline
  that claims nothing the physics did not compute.
- **Coastal gradation is resolved, not assumed.** After tectonic uplift, the
  first inland and offshore cells are constrained to continuous elevation
  envelopes. Passive margins retain a broad shelf and plain; subduction margins
  keep a narrow shelf and a steeper Andean rise, while still showing at least a
  sliver of intermediate ground between deep water and high mountains.
- **Narrow land near the waterline is broken into chains.** Where the sea
  stands close to the crest of a ridge the shoreline is a level set near a
  maximum, and that is a sliver — which the smooth relief field renders as a
  single unbroken blade. Real ridges at the waterline are not blades: the
  Aleutians are fourteen islands over 1,900 km. So detail is added back exactly
  where the map is pretending — on land that is both narrow and low — and more
  of it near the poles, where an equirectangular sheet stretches east-west by
  1/cos(latitude) and the grid leaves that much extra longitude resolution
  unused. Continent count and largest-continent area are unchanged by it; what
  rises is the island count, which is the point.
- **A long thin landmass is usually the projection, not the terrain.** The
  blade that prompted this — 2,353 by 396 km of ice at 74°S — has a true aspect
  ratio of 5.9, which is Italy. At that latitude the sheet draws it 3.6 times
  too wide, so it reads at about 21. Judging a shape by how it looks on an
  equirectangular plate will mislead you every time near the poles; measure it
  on the sphere.
- **Publication cost depends on the selected outputs.** Historical beta measurements range from roughly
  20–25 minutes on a high-end Apple Silicon Mac to 50–55 minutes on a high-end
  Windows machine at 1440×720 with the whole publication plate set, most of it
  in the atlas. The plates are the deliverable, so the renderer spends on them:
  4,200–4,800 px sheets supersampled three times over. `verify.py --perf`
  reports the time rather than failing on it.
  Those runs do not establish the bottleneck on today's build or hardware.
  Measure phase times and process peak memory with the [benchmark harness](docs/PERFORMANCE.md);
  distinguish a Full simulation, one publication plate, and the whole plate
  set. See `atlas_supersample` in `world/config.py` and the renderer's memory
  preflight when a plate looks too big for the machine.
- **Illustrated-plate type is a fallback, not a choice.** Faces drawn onto
  map plates are searched for in `assets/fonts/` first, then the licensed
  Cinzel and Newsreader faces bundled for the dashboard, then the host's
  library and Matplotlib fallbacks. Every plate has lettering wherever Atlas runs. Drop EB
  Garamond or IM Fell into `assets/fonts/` and every plate picks them up; see
  the README there. Nothing is committed to the plate folder, because
  choosing illustrated-map lettering is the author's call.

- **Ridge centerlines are evidence, not geology.** They are thinned from
  crest, relief, height, and boundary proximity, and their provenance classes
  are heuristics; they never change elevation.
- **Moisture provenance is a solver diagnostic.** Source shares follow the
  climatological moisture-proxy solver; a high unresolved share is a
  numerical-transport signal, not proof of impossible geography. Measured
  land recycling sits at the low edge of broad Earth-like ranges and is
  recorded rather than retuned (`docs/MOISTURE-ACCOUNTING.md`).
- **River networks are measured, and channel initiation was corrected.**
  Hydrology model version 3 decides where a channel is on the single-receiver
  channel tree, only where flow has converged, and keeps every channel
  continuous to its mouth; that removed the sheets, parallel fans, and broken
  trunks of version 2. Two bifurcation ratios are reported: the pooled mean,
  which independent coastal basins inflate, and the per-basin Horton median,
  which reads about 2.8 against Earth's 3–5 band because version 3 grows
  fewer low-order side tributaries per trunk. Both count Strahler streams,
  not reaches, and both are recorded, not tuned; the packet is in
  `docs/HYDROLOGY-VALIDATION.md`. Worlds built under version 2 keep it.

## It doesn't have to obey Earth

Earth's numbers are the starting point, not a ceiling. The physics stays
self-consistent when you push past them — that's the point of deriving the world
rather than drawing it. Some recipes:

```bash
# Towering, young, violent planet — huge ranges, volcanic island arcs everywhere
python3 generate.py --set relief_scale=2.0 --set volcanism=1.8 --set n_hotspots=18

# Extreme tilt: past ~54 deg the poles receive more annual sunlight than the
# equator, so the climate bands invert — tropical poles, a frozen middle.
# Raise the craton limit too, or all your land sits in the new frozen zone.
python3 generate.py --set axial_tilt_deg=62 --set craton_max_latitude_deg=90

# A fast-spinning world: strong Coriolis, tight wind belts, many small storms
python3 generate.py --set day_length_hours=11

# Archipelago world — no continents, hundreds of islands
python3 generate.py --set n_cratons=30 --set craton_radius_km=520 \
                    --set target_land_fraction=0.18 --set n_microcontinents=25

# Drowned world: shallow seas everywhere, land only on the high ground
python3 generate.py --set target_land_fraction=0.10

# Pangaea: one supercontinent with a brutal dry interior
python3 generate.py --set n_assemblies=1 --set lone_craton_chance=0.0 \
                    --set craton_max_latitude_deg=90

# Ice age
python3 generate.py --set equator_sst_c=21 --set polar_sst_c=-24 \
                    --set ice_albedo_cooling_c=10

# Hot, wet greenhouse world — no ice anywhere, jungle to high latitudes
python3 generate.py --set polar_sst_c=8 --set equator_sst_c=34 \
                    --set global_mean_precip_mm=1900 --set ice_albedo_cooling_c=0
```

The one hard constraint is the sphere itself. Tectonics, Coriolis and ocean
gyres all need a rotating globe; past that, the numbers are yours.

## License

Atlas Studio is available under the [MIT License](LICENSE). Generated worlds,
maps, lore, and other author-created output remain the user's own material.

# CartoVox frontend architecture

CartoVox's frontend must run unchanged from the local Python HTTP server
and from the desktop package. It therefore has no runtime bundler or framework
bootstrap step.

## Supported module contract

New shared and domain modules use the same dual-loading wrapper as
`units.js`, `create-workflow.js`, and `formatting.js`:

- a classic `<script src>` publishes one frozen, namespaced `CartoVox*` browser
  global;
- the same factory is exported through CommonJS for DOM-free Node tests;
- dependencies load before consumers in `index.html`;
- pure modules do not read the DOM, storage, location, or network;
- controllers receive state, elements, and effects explicitly where practical;
- temporary globals and controller-level wrapper functions may preserve the
  current public surface during extraction, and are removed only with explicit
  preservation evidence.

Small helpers every domain wants -- the busy-state wrapper around
`AtlasInteractionState.track`, confirm-then-act, the app-state reader, blob
downloads, `clamp` -- live once in `shared-helpers.js` (`AtlasHelpers`), which
each page loads before its users. Text escaping belongs to `formatting.js`.
Reach for these rather than pasting a local copy.

The dashboard pages (`index.html`, `scene-studio.html`, `scene-player.html`)
load classic scripts only. The city builder is the one exception: the
`cartovox-city-*.js` and `cartovox-settlement-*.js` families, the `city-*.js`
page modules and the `city-worker.js` and `city-tile-worker.js` workers are
native ES modules. They load only on `city-builder.html` (one
`<script type="module">` after that page's classic scripts), in its workers,
and in the World map's city tiles (`city-map-tiles.js`, a worker of its own),
and talk to the classic side through the page globals those classic scripts
publish. `settlement-worker.js` stays as the engine tests' harness. Do not import them from a dashboard page, and do not add ES
modules elsewhere: a second loading lifecycle on the main pages would bring
different local-file and package behavior. A future build system can replace
this contract only as an intentional compatibility change.

## Startup recovery

The source server advertises its bound numeric address; browser journeys use
that address too, matching the desktop shell's IPv4 loopback URL. Do not replace
it with `localhost` while the server only listens on IPv4. On macOS, Chromium
can try `::1` and select a client port equal to the server's ephemeral port. The
socket then connects to itself and receives its own HTTP request, producing
`ERR_INVALID_HTTP_RESPONSE` without reaching CartoVox. The captured socket chain
and a separate no-listener reproduction were kept in the development
workspace at the time (`out/astra-startup-2026-09-05/`, not part of the checkout).

The inline guard in `index.html` runs before external scripts, independently of
the dashboard's controllers and stylesheets. A failed script, incomplete vendor
library, or uncaught initialization error opens a native modal with a Reload
action. The browser keeps the partially initialized dashboard inert. Reload
does not reset browser storage or mutate saved projects. The guard keeps browser
errors available to diagnostics; it does not retry downloads automatically or
fetch substitute code.

`app.js` emits `atlas:ready` after its initialization and draft restoration
finish. The guard then removes its error listeners: later operation failures
belong to their domain's recovery UI. This signal does not promise that every
optional API request or generated output succeeded.

For transport faults that a Playwright trace cannot explain, opt into Chromium
network logging with `ATLAS_E2E_NET_LOG=/absolute/path/netlog.json` when running
the browser suite. The browser writes the log on close, using its default
capture mode. Use the isolated test library and retain the log alongside the
failure trace; a clean rerun alone does not establish an intermittent fix.

`storage-manager.js` follows the same contract: it owns the Storage and
display-cache disclosure inside App settings, receives `request` and
`formatting` explicitly, and exposes `init`/`dispose`.

`persistent-undo.js` keeps undo histories between sessions in IndexedDB
(`cartovox-undo`: a `records` store for the steps and an `index` store for
their descriptions), one record per editor and document, keyed
`render-studio:<world|scene>:<id>:<document>`, `manuscript:<world>:<book>:<chapter>`,
`world-canvas:draft` and `deep-time:crust`. Each
record names the base its newest step leads to (a map document's revision,
the hash of a chapter's text or a draft) and `take(key, base)` hands it back
only for that base; any other base removes it and answers `stale`, which the
editor reports as a quiet notice. Records are trimmed by steps and bytes
(oldest first, shared parts counted once), the store by total bytes (least
recently kept first). Surfaces are kept as typed-array deltas
(`encodeChain`), Render Studio steps as the command history's structurally
shared snapshots, and a chapter as a replayable ProseMirror step log
(`manuscript-undo.js`). The Sculptor keeps its steps with its pending edits
in `fantasymap.pendingEdits.<world>`, guarded by the applied revision.

## Domain lifecycle contract

A stateful domain should own a single lifecycle object:

- `init(context)` attaches its listeners once and accepts its dependencies;
- `render(model)` updates only DOM owned by that domain;
- `dispose()` removes listeners, timers, observers, and in-flight work;
- repeated `init` calls must be idempotent or dispose the previous instance;
- DOM IDs, custom-event names, storage keys, routes, and compatibility bridge
  names stayed stable through the 0.8.0 decomposition and remain so.

Each extraction lands separately from scientific or product behavior changes.
Focused module tests, the preservation manifest, live browser journeys, and the
full suite establish that a move did not remove a capability.

## Canonical name saves

`GET /api/worlds/{id}` includes `names_revision`; `GET .../names` includes
the same token as `revision`, with the registry and choices. Both
`PATCH .../names` and `PATCH .../names/batch` must echo the token held when
the editor read its source, including for meaning-only edits. Success returns
the next `revision`; missing tokens return 400 and stale tokens return 409
without writing names, lore, revisions or derived outputs. Check and write
run under the existing HTTP project document lock.

`world/naming.py` binds the token to the choices, registry, lore overrides,
generated-name baseline and numerical archive's file identity/change stamps.
This avoids reading the entire numerical archive on each request. No saved
token file or legacy-world migration is needed. Atlas-only manifest revisions
do not change it; replacing/restoring the simulation invalidates the open
editor's source. The token is a local optimistic concurrency check, not an
archive integrity receipt.

The Naming studio captures world and revision before opening its dialog.
On conflict it refreshes the visible names and keeps the typed draft in app
memory, keyed by world/entity. Bulk renaming keeps its source revision while
rows are pending, chains successful chunk revisions, and retains unsaved rows
on failure. It displays the refreshed names before a user can explicitly
apply again; it never silently retries an overwrite. Bulk draft maps are
separate for each world. These pending inputs last for the open app session;
only successful saves enter durable world data and backups.

## Author search checks

`world-brief.js` renders the server's `search_contract` and applies thesis cues
only on an author action. `world/story_contract.py` owns the bounded continent
parser and the shared area threshold. `world/metrics.py` compiles the same rule
specifications for pre-search disclosure and measured candidate checks; an
unsupported request has no pass/fail value. Search snapshots unapplied cues on
each candidate, and both the server shortlist and the default client sort put
hard matches first. `candidate-results.js` owns the actual/expected result
labels and their visual status. `world/manager.py` rechecks continent counts
from the saved summary; `world-dashboard.js` displays any final mismatch beside
the saved thesis. A successful structural preview does not certify the final
simulation or unmeasured story details.

## Saved-cell applicability

`world/cell_inspector.py` owns the surface domain in cell response version 16.
`surface.kind` is water for both lakes and ocean; `surface.water_body` distinguishes
them. The saved land mask still includes lake beds and dry salt pans. Soil and
canopy arrays may contain ground values beneath lakes, so the query masks
terrestrial surface readings over water without changing the saved fields.
Bedrock, crust and geological prospectivity remain available as underlying
geology. `world/why_here.py` builds its linked evidence from this scoped response.

`hydrology.tidal_scope` distinguishes ocean, coastal land, inland land, unresolved
lake tides and unavailable mask evidence. Coastal land uses the same eight-cell
shoreline neighbourhood as the tides model, including the seam and poles.
`web/cell-inspector.js` renders the applicable `tidal_range_m` estimate; the
coastal raster's zero outside its coastal band must not replace an ocean value.
Null means no applicable recorded measurement, while a saved zero remains zero.
The UI states why lake and inland tides are absent and preserves the distinction
between regional estimates and a local tide table.

## Manuscript

`web/manuscript.js` owns the Manuscript tab under the same lifecycle contract
as Chronicle: `create(context)` receives the document, state, transport,
storage and dialog helpers explicitly; `init` is idempotent and `dispose`
removes every listener and timer. The controller holds one `view`: the text in
the textarea, the last text the server acknowledged, and that copy's version.
`world/manuscript.py` is the only writer of `codex/novels/`; it never reads a
world field, and `tests/test_manuscript.py` hashes every other file in a world
across a full editing session to prove it.

Saving is the trust boundary. A keystroke mirrors the text into
`localStorage` under `cartovox.manuscriptDraft.v1:<world>/<book>/<chapter>`
and arms a 1.5 s autosave; blur, tab changes (`flushManuscript` from
`workspace-navigation.js`), `visibilitychange` and Ctrl/Cmd+S flush at once.
A save carries the version it was based on; HTTP 409 opens the conflict
notice with both word counts, makes the textarea read-only, and leaves the
draft in place until the author keeps theirs or takes the saved copy. A
failed save keeps the draft and reports the server's message in the status
note, which carries `role="status"` so `ui-hints.js` leaves it visible.
One pending save promise drains edits received during a request. Chapter
changes, structural commands and exports await it and stop on failure.
Draft cleanup uses the captured world/chapter and acknowledged text. Exports
use an attachment navigation after saving, avoiding an asynchronous popup.

Chapter planning data is schema-versioned in `manuscript.json`, separate from
exported prose. `set_details` saves synopsis, point of view, setting, labels
and private notes; headings remain in Markdown and form the scene navigator.
The manuscript listing includes structured trash metadata so `restore_trash`
can put a chapter back at its former position without overwriting a live file.
`GET /manuscript/search` performs bounded literal search across prose and the
planning card, returning one excerpt per matching chapter.
The existing `POST /writing/import` accepts an optional manuscript book and
chapter title. It decodes the source once, preserves the original upload,
and adds an ordered editable chapter batch. Only Compendium imports create a
separate author-page conversion; manuscript imports do not duplicate it. PDF imports use `pypdf`, reject encrypted or scan-only
files with specific copy, remove repeated page furniture and detect common
chapter, prologue, epilogue and multi-H1 boundaries before the manuscript
manifest is replaced once. Capitalization alone never moves a prose line
into the chapter title.

The writing surface is `AtlasEditorKit`, a single classic-script bundle at
`web/vendor/atlas-editor.min.js` built by `tools/atlas-editor/build.mjs` from
ProseMirror and prosemirror-markdown, following the `three.min.js` precedent
rather than introducing a bundler. Its schema adds an atomic inline
`wikilink` node so `[[Page]]` and `[[path|alias]]` survive the Markdown round
trip. `manuscript.js` wraps the kit behind a small surface object (`getText`,
`setText`, `setReadOnly`, `acceptLink`, `command`) and falls back to the
textarea surface when the kit is absent, so every save path is shared. The
completion menu is a ProseMirror plugin registered before the keymaps so it
owns Enter, Tab and the arrows; targets come from `GET /manuscript/links`.
The world panel fetches a page through the world file route and renders it
with the Compendium browser's sanitiser, never with `innerHTML` of raw Markdown.

Book style lives in `manuscript.json` and is applied as CSS variables
(`--ms-font`, `--ms-heading-font`, `--ms-size`, `--ms-line`, `--ms-measure`)
on the manuscript surface; every rule that sets the prose face reads those
variables, and a rule later in the stylesheet must not restate the font. The
read view renders continuous chapters without measuring or clipping blocks.
Printing clones the complete book into a temporary body-level root, waits for
fonts and images, and uses named CSS pages for size, margins, running headers
and page counters. The browser owns fragmentation; page-margin furniture
requires browser support. `afterprint` removes the root. A failed chapter
load disables printing rather than silently omitting its text. Word export
uses the selected fonts and line spacing, with STYLEREF chapter headers. Figures are the
one place the manuscript builds an `<img>`: its `src` is only ever the world
file route for a path that matches the same pattern the server enforces.

Manuscript checks validate explicit links and available figure files. Word
targets remain progress information; prose capitalization does not imply a
continuity issue.

The World panel is backed by `world/gazetteer.py`, a read-only service that
indexes every named thing in a saved world (`build_gazetteer_index`, cached
on the saved files' stamps) and assembles one dossier per id
(`build_gazetteer_entry`). Ids are `kind:feature` and follow the name
registry (`cities:C1`, `realms:C3`, `ranges:M1`, `lands:phys_0035`,
`biomes:12`, `tongues:khorash`, `world:world`). A dossier is a list of
sections whose facts carry a status (`measured`, `derived`, `suggestion`,
`authored`, `prompt`) plus typed blocks the panel renders itself: seasons,
senses, neighbours with travel estimates, landmarks, related entries, lexicon,
figures, pages, caveats and a `brief_markdown` for pinning or copying. Point
readings reuse `world/cell_inspector.py`; seasonal fields are read at their
own resolution. `manuscript.js` searches the index beside the vault link
targets (`searchWorld`, folding vault pages that name a gazetteer entry),
resolves a `[[link]]` to its dossier first (`gazetteerIdFor`) and otherwise
shows the page alone, and renders dossiers with the escaped-HTML helpers only.
The routes are `GET /api/worlds/{id}/gazetteer` (index, `q`/`kind`/`group`
search, `resolve`) and `GET /api/worlds/{id}/gazetteer/entry?id=`; both are
governed as `world.gazetteer` and `tests/test_gazetteer.py` hashes the world
folder around every read.

`web/gazetteer.js` (`AtlasGazetteer`) is the shared front of that service
and loads before `manuscript.js` and `codex-browser.js`. Its pure part
(`searchWorld`, `gazetteerIdFor`, `renderers`, `figureUrl`) takes every
dependency as an argument; the manuscript panel calls it with its own escaper
and figure policy. Its `create` owns the Compendium tab's Gazetteer view under the
domain lifecycle contract: it renders into the Compendium content area only while
`state.activeCodexView === 'gazetteer'`, delegates one click and one input
listener, honours the Compendium search box, and hands a dossier to the manuscript
panel ("Write with it"). `codex-browser.js` asks it to prime the index when a
world renders and routes a `[[link]]` to the gazetteer when no realm, culture
or place-of-power page owns that name; capitals therefore open their own
dossier rather than the realm page. `cell-inspector.js` lists a "Read the
dossier" button per name at the cell (settlement, realm, natural region,
biome) when a host supplies `openGazetteer`; app.js routes all of these
through `gazetteerDomain.show(id)`, which opens the Compendium tab on that entry.
The manuscript panel can also show the world reference with no chapter open,
the same way it shows the trash.


## 3D terrain

`voxels.js` owns the modal saved-world terrain viewer; `app.js` supplies the
active world and closes it when the world changes. `voxel-geometry.js` exports
the shared sampling, validation, colors and voxel mesher; `terrain-geometry.js`
adds continuous landscape and closed spherical meshes. Both expose pure
CommonJS-compatible functions used by `voxel-worker.js`. `terrain-materials.js`
owns physical materials, surface grain and the planetary atmosphere. GPU resources and pending work belong to the viewer
and are released on close; the worker receives only a bounded saved-cell
sample, decoded from the route's packed binary body, and keeps it between
builds. See [the 3D terrain contracts](../docs/voxel-viewer.md).

## Composed domains: the manuscript editor

`manuscript.js` is a thin controller composed from ten classic scripts
(`manuscript-text.js`, `-store.js`, `-surface.js`, `-binder.js`, `-world.js`,
`-panels.js`, `-read.js`, `-insights.js`, `-scenes.js`, `-tools.js`, `-split.js`), each following
the dual-loading contract above. `prose-analysis.js` (the pure measuring engine, also loaded by
`prose-analysis-worker.js` through `importScripts`) and `manuscript-charts.js`
(SVG string builders) sit beneath them and read nothing from the DOM.
The controller owns the shared state (`view`, `linkMenu`, `editor`, `ids`) and
one `hub` object; every part's `create(ctx)` registers its functions on the
hub and calls its neighbours through local aliases (`const flush = (...a) =>
hub.flush(...a)`), so a part never imports another part and load order only
matters for the pure `manuscript-text.js`. Parts expose `bind*()` for their
listeners (registered through the controller's `listen`, so `dispose()` still
removes everything) and `dispose*()` for their timers. The public controller
surface and every DOM id are unchanged by the split; storage keys are declared
in the module that writes them so `tests/test_app_settings.py` can resolve
them per file. The backend mirrors this as the `world/manuscript/` package
(`base`, `figures`, `metrics`, `storage`, `books`, `links`, `export`, `scenes`,
`scene_context`, `scene_map`, `characters`), with `world/manuscript/__init__.py`
re-exporting the previous module surface. `scene_context` composes facts from
the gazetteer, calendar, weather and travel helpers and never writes.

A second chapter can be open beside the first, and both are written in
(`manuscript-split.js`). The controller owns two panes, `main` (the page)
and `beside`; each holds a slot — the chapter, its text, the acknowledged
copy and version, its save state and conflict — and its own mounted
surface. `view` reads its chapter fields through accessors onto the active
pane's slot, so every tool, the status line, the chapter list and the Plan
panel follow the pane with focus without knowing there are two; the store's
save loop, drafts, autosave timer and 409 answer take the slot they act on
and default to the active one, so the pane beside saves exactly as the page
does, and `flush()` covers both. A text change carries its pane, because a
drop into the inactive pane changes that chapter before the focus that
follows makes it active. The same chapter is never open twice: opening a
chapter the other pane holds activates that pane, and each pane's picker
omits the other's chapter. A pasted or dropped scene marker whose id the
receiving chapter already uses is renumbered as it arrives
(`transformPasted`; `renumberDuplicateScenes` for the textarea), and a drag
that lands in the other pane deletes the dragged text from its source. The
split is remembered per world under `cartovox.manuscriptBeside.v1:` (the
other pane's chapter, and `active: 'beside'` when the right-hand pane was
the one being written in) and restored after the remembered chapter opens,
each chapter on its own side and the same pane active; it closes with the
book. Each pane's lenses read its own chapter: the active pane the worker's
measurement, the pane beside one taken once per text it holds. In
the write shell the pane beside sits in the desk before the page, so the
status line still follows the page and the desk's grid places it right.

## Interface languages

`interface-language.js` reads `appearance.language` through App Settings. Only
explicit `data-i18n` text and `data-i18n-attrs` accessible labels, titles and
placeholders are translated; values, editable content, manuscript/reader roots,
code and `data-i18n-ignore` subtrees are preserved. Messages use inert text nodes
and attributes. Lazy local catalogues validate placeholder parity and bounds;
generation tokens discard superseded requests. Dynamic controls retain English
keys across language switches and busy-label restoration.

Edit `tools/localisation/messages.tsv`, then run
`python3 tools/update_interface_languages.py`; `--check` verifies reproducibility.
`--mark` is an explicit, reviewed source migration for known literal messages.
Review its diff and run JavaScript syntax checks before committing; it must not
mark interpolated authored content. Localization metadata is excluded from
public control identity, so translating a label cannot change action dispatch.

## Optional machine GPU setting

`memory-allowance.js` also owns the GPU selector in Creation defaults.
`/api/performance` persists `gpu_backend` in the machine record while preserving
the atlas memory allowance; unsupported Metal selections are refused. Session
overrides disable that choice with a visible explanation. Source fields and
browser preference ownership are unchanged. `world/gpu_acceleration.py` keeps
CPU as default, bounds per-shape measured decisions and calls the optional
Metal bridge only for checked finite large fields. Native device availability
is distinct from actually selecting or passing a GPU kernel.

Each spherical grid captures its processor choice at construction; changing
machine preferences cannot switch a running model halfway through its solver.
New generation/render grids read the current machine record, including after
a data-location change.

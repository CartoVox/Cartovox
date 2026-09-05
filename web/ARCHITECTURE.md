# Atlas Studio frontend architecture

Atlas Studio's frontend must run unchanged from the local Python HTTP server
and from the desktop package. It therefore has no runtime bundler or framework
bootstrap step.

## Supported module contract

New shared and domain modules use the same dual-loading wrapper as
`units.js`, `create-workflow.js`, and `formatting.js`:

- a classic `<script src>` publishes one frozen, namespaced `Atlas*` browser
  global;
- the same factory is exported through CommonJS for DOM-free Node tests;
- dependencies load before consumers in `index.html`;
- pure modules do not read the DOM, storage, location, or network;
- controllers receive state, elements, and effects explicitly where practical;
- temporary globals and controller-level wrapper functions may preserve the
  current public surface during extraction, and are removed only with explicit
  preservation evidence.

ES modules are not mixed into this phase: doing so would introduce a second
loading lifecycle and different local-file/package behavior. A future build
system can replace this contract only as an intentional compatibility change.

## Startup recovery

The source server advertises its bound numeric address; browser journeys use
that address too, matching the desktop shell's IPv4 loopback URL. Do not replace
it with `localhost` while the server only listens on IPv4. On macOS, Chromium
can try `::1` and select a client port equal to the server's ephemeral port. The
socket then connects to itself and receives its own HTTP request, producing
`ERR_INVALID_HTTP_RESPONSE` without reaching Atlas. The captured socket chain
and a separate no-listener reproduction are retained under
`out/astra-startup-2026-09-05/`.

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

## Domain lifecycle contract

A stateful domain should own a single lifecycle object:

- `init(context)` attaches its listeners once and accepts its dependencies;
- `render(model)` updates only DOM owned by that domain;
- `dispose()` removes listeners, timers, observers, and in-flight work;
- repeated `init` calls must be idempotent or dispose the previous instance;
- DOM IDs, custom-event names, storage keys, routes, and compatibility bridge
  names remain stable during the Phase 5 decomposition.

Each extraction lands separately from scientific or product behavior changes.
Focused module tests, the preservation manifest, live browser journeys, and the
full suite establish that a move did not remove a capability.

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

"""The contract decisions a generator cannot make. Hand-written; never generated.

`scripts/update_contracts.py` reads this file and writes the JSON manifests
beside it. Everything here is judgement: which container is a panel and what
home it gives the controls inside it, the few controls whose home the markup
cannot show, which trigger summons each mode, and -- for anything that leaves
a manifest -- what it became or why it went.

Workflow (also in the generator's docstring):

1. Change the app.
2. ``python3 scripts/update_contracts.py``
3. If it reports ``needs_decision``, decide here -- declare the panel the new
   control lives in, give the control a home, or record a retirement or a
   rename with its reason -- and run it again.
4. Review ``git diff tests/contracts/`` and commit it with the change.

Homes, as the reachability tests define them:

    PERSISTENT    always on screen, no click needed
    MODE:<name>   inside a summoned surface, reachable from a named trigger
    NESTED:<id>   revealed by another control already classified

A panel's home applies to every control inside it, nearest panel first; a
per-control entry in ``controls`` beats any panel. A panel is named ``#id``,
``.class``, or ``#parent-id > tag`` (for a disclosure's <summary>, which has
neither). ``"NESTED"`` on its own means NESTED:<that panel's own id>. Prefer
declaring the panel a new surface lives in over listing its controls one by
one: the next control added to it then needs no decision at all.

A branch that added lines to the old hand tables (HOME, BRIEF, DEEP_TIME,
COMPARE in the test files) is translated by keeping the new test files in
the merge, then running ``python3 scripts/update_contracts.py --from-legacy
<a commit of that branch that still has them>``: it prints, as lines to
paste here, the decisions those tables made that inference does not.
"""

from __future__ import annotations

# 1.0.2 realm dashboards: two read-only routes are added. GET realm-dashboard
# (a realm's people, ages and classes, grain and army, trade ledger and
# dialects as JSON, world/realm_dashboard.py) and GET realm-dashboard/file
# (the dashboard or one part of it as SVG, PNG or PDF, or Markdown). Nothing
# is renamed or removed.

# 1.0.2 food webs and cuisine sheets: four routes are added. GET food-web
# (one biome's species and who eats whom, the world's biomes and the species
# that could be brought in; ``extra`` draws one arrival in), GET
# food-web/cascade (an estimate of what follows if a species vanished or
# arrived; nothing is saved), PATCH food-web (the author's own links, cut
# assumed links and roles, kept in food_web.json; they never move a range)
# and GET foodways/file (a realm's or a town's cuisine and material-culture
# sheet as Markdown or PDF, world/foodways.py). Nothing is renamed or removed.

# Delta V16 large map downloads (owner's disc report): one read-only route is
# added, GET large-map/latest, the newest finished export of a continent,
# region or the whole world still kept, so the Large map panel offers its
# file however it was left. The dock's finished large map is a Download
# (job card outputs.large_map). Nothing is renamed or removed.

# Delta V16 lore saves: PATCH lore_overrides, PATCH names, PATCH names/batch
# and the lexicon's respell answer with `lore_changes` ({set, removed}: the
# lore sections the save changed, world/manager.py lore_changes) in place
# of the whole lore (8 MB at Quick), and no longer echo the name registry,
# which no client read from them (they reread the world). No route is added,
# renamed or removed.
#
# The world record's summary.name_registry keeps its audit and leaves its
# records out (0.9 MB at Sketch), saying so with `name_registry_deferred`;
# the naming pages and the rename and meaning flows read them from the
# existing GET names (web/shared-helpers.js nameRegistry).
#
# GET /api/geologic-history/<id> also answers `supercontinents`: every
# supercontinent of the cycle, named, with the eras it gathered the land in
# and broke apart (world/geologic_history_eras.py cycle_supercontinents),
# for the cycle's story. No route is added, renamed or removed.

# Delta V16 lore saved on close: one route is added, PATCH
# lore_overrides/merge. A closing desktop window or a page going away sends
# Describe everything's waiting edits as a patch, and the server merges them
# into the overrides it holds (no revision named) and saves as PATCH
# lore_overrides does. Nothing is renamed or removed.

# Delta V16 world record: GET /api/worlds/<id> stops sending its lore twice
# (summary.lore is gone; `lore` stays) and the summary sections no client
# reads (world/manager.py RECORD_OMITS_SUMMARY); summary.simulation_health
# is the record's `simulation_health` when no report file holds one. The
# lore's markets and trade wait for one read-only route added here, GET
# lore-detail (world/manager.py DEFERRED_LORE), named in the record's
# `lore_deferred`; the Compendium's trade pages and the market editor ask
# for it. A Quick world's record went from 12.7 MB to 3.0 MB. No route is
# renamed or removed.

# Delta V14 polyhedral turn and whole-world large map: the World map's View
# menu gains #map-polyhedral-turn-select (Pole up / Fewest cuts, shown only
# in the Polyhedral projection; PATCH presentation takes `polyhedral_turn`).
# A turned icosahedron is the projection id `icosahedron-turn-…`, which the
# tile, picture and overlay routes accept like any other projection.
# Export › Vector and print gains #btn-dl-large-map, which opens the large
# map panel for the whole world; GET large-map/plan and POST large-map/export
# take `scope=world` / subject kind `world`. No route is added or removed.

# Delta V14 polyhedral map: the World map, the projection chips and the atlas
# plates gain the icosahedron (projection id `icosahedron`); the projection
# chip #btn-dl-icosahedron sits beside Cahill and Waterman. Export › Vector
# and print gains #btn-dl-polyhedral-map, which opens #polyhedral-map-modal
# (a modal like the vector map's: its controls take the export mode's home).
# One read-only route is added: GET /export/polyhedral writes the sheet as
# PNG, SVG or PDF (world/polyhedral_map.py). Nothing is renamed or removed.

# Delta V9 lore revision: GET lore_overrides answers the overrides' revision
# (a hash of the saved file) and GET nations and GET nation-brief answer the
# revision their saves name. PATCH lore_overrides, PATCH nation-colour and
# POST nation-brief now require the revision they read: a stale one is
# answered 409 with the current document and nothing is written, a missing
# one 400. No route is added, renamed or removed; the lore PATCH moved into
# web/shared-helpers.js, which every lore editor saves through. The Lore
# editor gains #le-reload-latest inside #le-conflict, shown only after a save
# that could not be put on top of a newer one; it takes the editor's home.

# Delta V9 River line tool: the Sculptor's Story tools gain a River line
# button (data-tool="river-line") beside Road, and its settings
# (#editor-river-line-name, #editor-river-line-keep) sit in the Sculptor's
# control grid like the Road tool's, so they take the Sculptor's mode home.
# Two read-only routes are added: POST /river-line-check reads a drawn line
# against the saved drainage basins (and builds the valley keep when asked),
# GET /river-lines returns the lines' rows of the last build's hydrology
# report (world/river_lines.py). A line is stored as world/river_inclusion.py
# already stores one; nothing is renamed or removed.
# Moving a course: #editor-river-line-replace (Replace the old course) joins
# the River line settings in the same grid, so it takes the Sculptor's mode
# home; it shows only when the check offers an old course. POST
# /river-line-check answers an optional `course` (the stretch a line would
# replace); the route is unchanged and nothing is renamed or removed.
# Branches: #editor-river-line-mode (Draw a river line / Add a branch /
# Remove a branch) joins the River line settings in the same grid, so it
# takes the Sculptor's mode home. One read-only route is added: POST
# /river-branch-check reads the branch a click would take away off the saved
# world (world/river_branches.py); nothing is written. POST /river-line-check
# gains an optional `branch` flag that answers `join`. Nothing is renamed.

# Delta V9 hex map pins: #hexcrawl-pins and #hexcrawl-pin-names join the
# existing illustrated-hex-map toggles inside #hexcrawl-illustrated in the
# hexcrawl setup, so they take that dialog's home. The existing
# /export/hexcrawl and /export/vtt-map routes gain optional pins, pin_names and
# (for a child map's hexes) project query values; nothing is renamed or removed.
# The players' copy: #hexcrawl-players joins the same toggles, and the same
# two routes gain an optional players query value (default off, so every
# existing request paints what it painted). A child map's pin rows gain a
# Players checkbox (data-regional-pin-visible) saving the pin's existing
# player_visible through the existing save_pin action; nothing is renamed.

# 1.0 polish 2B: one read-only route is added, POST /api/search/pace, which
# times one candidate card on this machine and names the workers each search
# depth is admitted (world/preview.py search_pace); Create's search-depth
# labels are worked out from it. The suggestions dialog described below was
# retired with the same change (see RETIRED).

# Delta V8 placed climates: the two existing search buttons (Describe's Search
# candidates and the Candidates step's search) ask about the reading's
# suggestions not yet applied in #search-suggestions-modal
# (web/search-suggestions.js). Its close, "Search without them" and "Apply N
# suggestions and search" exist only inside that dialog, which modal-focus.js
# traps and closes on Escape. No existing control, route or payload identity
# changes; cards and /api/preview gain zone_* metrics and placed-climate checks
# in the existing check shape (CHECK_SCHEMA_VERSION 1).

# Scene tree transfers retain their existing controls and endpoints. Both
# controls reflect navigation, hierarchy and transfer ownership, so an early
# action waits for the operation instead of silently ignoring a visible click.
# Projection, style and shallows keep their existing controls and PATCH route.
# Their shared presentation operation holds existing map drawing through the
# refreshed catalogue and sheet, releasing its own hold on failure/departure.

# Referenced Delta V6 roadmap sections preserve existing public homes:
# D-2 Merak input uses Create's existing import-file/review/build controls.
# P-4 progress is opt-in on the existing search/variation endpoints; early
# cards keep candidate selection/comparison homes and partial status is explicit.
# C-17 architecture styles use existing artwork and feature-style choices.
# C-24 contextual scripts use existing caption controls, retaining logical text.
# C-29 deferred looks retain existing map identities and drawing destinations.
# Regeneration confirms no manifest changes are required for these additions.

# E-04: Build owns the Memory profile selector. Preflight offers the same
# bounded Quick/deferred profile on 8 GB machines. A profile change reuses
# existing output controls; choosing another output returns to Standard.
# Published measurements distinguish simulation/server RSS from a sampled
# source browser tree; no native 8 GB or frozen cross-platform pass is implied.

# E-03 retired for V7 at the user's request: remove the bundled starter pack,
# gallery and adoption endpoints. Previously saved copies remain ordinary worlds.

# E-02: each source owns an Export animation disclosure in its existing
# Deep Time playback, Weather Year or Chronicle surface. Options/Stop/downloads
# inherit those homes. The global POST creates a derived artifact job; GET
# only serves a verified local file. One session key remembers the latest
# job per source control so export recovery never opens a synthetic world.
# E-01: Plotlines is an Outline view, reached from the existing Book tools.
# Its filters remain nested inside Outline; scene tags live in the Chapter
# panel. New controls inherit those homes. Existing scene navigation and
# place dossiers are reused; Chronicle dates validate the actual branch/range.
# D-07: WCAG audits use the real surfaces without rule waivers. The Create
# chooser makes pending actions inert; disclosure help belongs on the summary
# itself, and missing Compendium targets become readable missing values.
# Existing public identities and destinations are retained.
# D-02: CSS layers and feature-owned composition preserve all controls and
# routes. Hidden/collapse guards and fixed World dock order are behavioural;
# no new public identities or options are introduced by the style split.
# D-05: bounded input-stamped read caches return isolated copies. Scene checks
# reuse parsed segments; Travel shares its captured dated state, and PDF guards
# reuse one source proof while still rejecting changes. Public payloads stay.
# D-04: shared graph search preserves Travel/scenario adapters and endpoint
# payloads. Orbital insolation already shares A-10's implementation.
# D-03: canonical/stat helpers replace local consumer stamps. Coverage
# fingerprint generation advances internally; existing reports become stale
# once, while routes and response fields retain their existing identities.
# D-01: ordered first-use Create/World/Deep Time/Write/Render assets and shared
# Three.js retain existing control identities. Asynchronous initialization,
# retry, mount arguments and primary/child navigation preserve their owners.
# Map, Markdown, settings and draft/recipe orchestration stay shared core.
# C-09: five hidden Write toolbar duplicates retire through the current
# ledger. The single panel disclosure and its seven tabs preserve reachability;
# removed listeners/IDs and hiding rules need no compatibility shim.
# C-08: Lenses opens directly from Write's status line. Keyboard help is
# in Chapter tools and opens with ? outside fields/prose; menu actions name
# their keys. Saved passages/Unresolved details replace jargon headings.
# Existing controls, input values and disclosure identities are retained.
# C-07: Atlas collections and search placeholders adapt to narrow widths;
# existing tabs, actions and homes remain unchanged.
# C-06: category tabs name completeness for every group; visible fractions
# appear only when maps are missing. Tab identities and behavior remain.
# C-05: decoded-picture retention follows the web view memory hint, with
# a conservative unknown-memory budget; oversized holders are not retained.
# Image URLs, catalog payloads and controls remain unchanged.
# C-04: Scene-start destination controls each have one explicit label.
# The two scene mode selectors use manuscript-text SCENE_TRAVEL_OPTIONS
# at controller binding; saved keys and control homes remain unchanged.
# C-03: Write owns its labelled panel disclosure in write-workspace.css;
# comfortable/compact sizing and narrow Panel text are now effective.
# Control identity, accessible name and home stay unchanged.
# C-02: Library reattaches to version_update jobs from the existing
# /api/generate/active route; Stop also cancels restored queued jobs.
# No new API identity or control home.
# C-01: Library percentages render outside the phase-only live announcer.
# Existing actions and control homes remain unchanged.
# Delta V11 audit: a queued build's window gains #btn-generation-queue-show
# (Show it), inside #generation-queue, which takes the build window's home.
# Generate status, generate active and candidate-search polls answer a
# queued job's ``queue`` ({waited, behind}); no route is added or renamed.
# Delta V11 audit: Create's Build step gains #create-world-name (Name this
# world), sent as the existing /api/generate ``name``; it takes Build's home.
# Library cards, the Continue hero and the World overview gain rendered
# data-ui-action="rename-world" buttons, saving through the existing PATCH
# lore_overrides (renames.world). No route is added or renamed.

PERSISTENT = "PERSISTENT"

# Delta V6 review A-01: regenerate the public surface to include the six
# existing drafting controls introduced before this review. The continuity
# cache fix changes no UI identity or API shape; these additions repair the
# stale inventory, and their current markup still determines their homes.
# A-02: canonical freshness excludes atlas rendering/binding bookkeeping.
# Endpoint and control identities stay unchanged; cached image revisions now
# track canonical summary content rather than every summary-file rewrite.
# A-03: historical area coordinates preserve an explicit +180 endpoint;
# full-width and polar regions now rasterize without collapsing at the seam.
# The event payload shape and controls are unchanged.
# A-04: scenario origins snap within two coarse cells without changing
# passability. An unreachable origin uses the existing 400/error response
# instead of publishing an empty map; no new endpoint or control identity.
# A-08: the drafting list and prose navigation share the nonempty marker
# rule, including escaped brackets; the backend follows the same rule.
# Existing placeholder controls and response shapes remain unchanged.
# A-09: Chapter tools closes its nested lens disclosure on dismissal.
# Existing controls remain reachable; manuscript and travel payload shapes
# stay unchanged while coverage, note anchors and local railway data are fixed.
# A-10: derived seafloor/landmark descriptions name computed depth, local
# relief, desert aridity and routed gradient. Exact orbital geometry changes
# future simulations intentionally; existing saved fields stay read-only.
# A-11: concurrent manuscript publication uses the existing conflict response;
# atlas stamps merge under the revision lock. Refinement generations remain
# derived caches and are pruned only after their metadata is published.
# A-12: view revisions include every traced saved input; app versions already
# invalidate installed caches, and source runs additionally identify renderer
# code. Existing routes and control identities remain unchanged.


# ---------------------------------------------------------------------------
# World (#tab-studio) -- tests/test_world_surface_reachability.py
# ---------------------------------------------------------------------------

WORLD = {
    "panels": {
        # --- always on screen ------------------------------------------------
        ".map-head": PERSISTENT,
        "#untried-tools": PERSISTENT,
        ".zoom-controls": PERSISTENT,
        "#map-resolution-badge": PERSISTENT,
        # map-dock.js moves every child of the HUD's view group except the
        # export menu into the View menu at boot, and every HUD tool button
        # except Measure and fullscreen into the Tools menu.
        ".map-hud-view": "MODE:view",
        # Map aids reveals these existing lettering controls on request.
        "#map-lettering-controls": "NESTED:btn-map-lettering",
        ".dropdown-container": PERSISTENT,
        "#export-dropdown-menu": "MODE:export",
        "#map-hud-tools": "MODE:tools",
        "#generated-map-library": "MODE:library",
        # World overview opens from the task rail; located-point cleanup is
        # offered beside the map readout only while a highlight is present.
        "#world-context-panel": "NESTED:world-task-rail",
        "#world-rebuild-settings": "NESTED",
        "#map-focus-status": "NESTED:map-viewport",
        # The provisional picture of this world while it is rebuilt
        # (generation-jobs.js): shown by the build, not by a control.
        "#map-build-preview": "NESTED:map-viewport",
        # --- the two workbenches -----------------------------------------------
        "#editor-toolbar": "MODE:sculpt",
        "#render-studio": "MODE:render",
        # Render Studio's larger preview, opened by its Larger preview button.
        "#render-preview-stage": "NESTED:btn-render-preview-large",
        # --- docked tools, each opened by its button in the Tools menu -------
        "#climate-lab-panel": "NESTED:btn-climate-lab",
        "#deposits-panel": "NESTED:btn-deposits",
        "#director-audit-panel": "NESTED:btn-director-audit",
        "#erosion-lab-panel": "NESTED:btn-erosion-lab",
        # What the sea did to the coasts (coast-lab.js); its try sliders,
        # legend, counts and cross-section are drawn by script.
        "#coast-lab-panel": "NESTED:btn-coast-lab",
        # The Slope Detail Curve (slope-detail-curve.js), on a flat world or
        # single ringworld: its curve is a canvas and its choices are filled
        # from the world's profile; the rebuild is a job.
        "#slope-detail-panel": "NESTED:btn-slope-detail",
        # An eruption, impact, quake or rising sea played over the world
        # (cataclysm-lab.js); its controls and reading are drawn by script.
        "#cataclysm-lab-panel": "NESTED:btn-cataclysm-lab",
        # A ruined or recovering home (home-fate.js). The coasts stay; the
        # copy is a costed job, and the epoch slider is the recovering map.
        "#home-fate-panel": "NESTED:btn-ruin-home",
        "#lore-overlay-panel": "NESTED:btn-lore-overlay",
        "#lore-feature-card": "NESTED:btn-lore-overlay",
        "#map-measure-panel": "NESTED:btn-map-measure",
        "#planet-advisor-panel": "NESTED:btn-planet-advisor",
        # Every nation of the world (nations.js); its list and forms are
        # drawn by script, its close is markup.
        "#nations-panel": "NESTED:btn-nations",
        # The author's own regions and their edits to the natural ones
        # (regions-panel.js); its list and forms are drawn by script, its
        # close is markup.
        "#regions-panel": "NESTED:btn-regions",
        # A world's records and statistics (world-facts.js); its tabs,
        # tables and downloads are drawn by script, its close is markup.
        "#world-facts-panel": "NESTED:btn-world-facts",
        # Every continent as its own map (continent-maps.js); its cards are
        # drawn by script, its close is markup.
        "#continents-panel": "NESTED:btn-continents",
        "#region-explorer": "NESTED:btn-region-lens",
        "#weather-year-panel": "NESTED:btn-weather-year",
        # Clicking the map opens the inspector; the preview flow from Create
        # lands on the map too.
        # The Underworld editor (underworld-editor.js): shown on the Underworld
        # map view; the Sculptor hint points back to it while it is hidden.
        "#underworld-editor": "NESTED:map-viewport",
        "#underworld-sculpt-hint": "NESTED:map-viewport",
        "#cell-inspector": "NESTED:map-viewport",
        "#keyboard-map-control": "NESTED:map-viewport",
        "#candidate-preview-context": "NESTED:map-viewport",
        "#world-planet": "NESTED:globe-panel",
        # A flat world's card (flat-world-map.js), in the planet card's place
        # while a flat world is open: shown by the world, not by a control.
        "#flat-world-card": "NESTED:map-viewport",
        # A ring system's picker and default 3D System view (flat-world-map.js,
        # ring-system-view.js): shown only for multi-ring systems.
        "#ring-system-picker": "NESTED:map-viewport",
        "#ring-system-view": "NESTED:map-viewport",
        "#ring-reading": "NESTED:map-viewport",
        # --- disclosures inside the workbenches --------------------------------
        # The Sculptor's summary stopped being its handle when it became a
        # panel; the head's button opens it, and its summary holds the way
        # out (and the way to clear the map while keeping the tool).
        "#editor-toolbar > summary": "NESTED:btn-open-sculptor",
        "#rebuild-drafts-panel": "NESTED",
        "#sculpt-quick-look": "NESTED",
        "#detail-sections-panel": "NESTED",
        "#render-group-controls": "NESTED",
        "#render-group-move-controls": "NESTED",
        "#render-object-style-controls": "NESTED",
        "#render-style-preview-controls": "NESTED:render-object-style-controls",
        "#render-reference-controls": "NESTED",
        "#render-reference-alignment": "NESTED:render-reference-controls",
        "#render-kit-panel": "NESTED",
    },
    "controls": {
        "keyboard-map-control": PERSISTENT,
        # Composed into Map appearance's aids grid by world-workspace.js.
        "btn-map-lettering": "MODE:view",
        # The two menus map-dock.js composes at boot; they have no markup.
        "map-view-menu": PERSISTENT,
        "map-tools-menu": PERSISTENT,
        # The workbenches themselves: each is the panel its own button opens.
        "editor-toolbar": "MODE:sculpt",
        "render-studio": "MODE:render",
        # The first view in the library is the one the map opens on.
        "layer:relief": PERSISTENT,
        # Carried over from the hand table, where these were placed by their
        # job rather than their markup. The markup puts the deposits toggle
        # among the HUD tools; the World shell offers it as a way of viewing
        # the map.
        "btn-deposits": "MODE:view",
        # The library's "Original" and "Original PNG" links, and the key
        # drawn under that PNG, are downloads: placed with the export menu.
        "btn-open-current-map": "MODE:export",
        "btn-download-current-map": "MODE:export",
        "map-download-key": "MODE:export",
        # "Open Render Studio" sits in the export menu's prose about atlas
        # sheets; the hand table counted it with the map's view controls.
        "capability-task:render_studio": "MODE:view",
        # The inspector opens from a map click, but this button only shows
        # once Report map has armed the inspector for a report.
        "btn-report-this-place": "NESTED:btn-report-map",
    },
    #: Every mode must be summonable from a control that is itself
    #: PERSISTENT.
    "mode_triggers": {
        "MODE:view": "map-view-menu",
        "MODE:tools": "map-tools-menu",
        "MODE:library": "btn-toggle-map-library",
        "MODE:sculpt": "btn-open-sculptor",
        "MODE:render": "btn-open-render",
        "MODE:export": "btn-export-dropdown",
    },
    #: What NESTED may hang from besides another classified control.
    # world-workspace.js builds the always-visible overview/layers rail.
    "nested_roots": ("map-viewport", "globe-panel", "world-task-rail"),
}


# ---------------------------------------------------------------------------
# Create (#tab-explorer, #tab-history, #tab-compare)
# -- tests/test_create_surface_reachability.py
# ---------------------------------------------------------------------------

CREATE = {
    "panels": {
        # --- Brief: the route chooser, before anything is resolved -----------
        # Its own choices are rendered from the server catalog and held by
        # their own test; only the foot's two buttons are markup.
        "#create-start": "MODE:start",
        # --- the header: route segments, the step bar, the route's name -------
        # On screen whenever Create has resolved a route.
        "#create-contract": PERSISTENT,
        # --- one stage per step (Delta V5 Create flow, track 1) ---------------
        # Step 1 · Describe: the brief, its reading, and the search beneath.
        "#create-stage-describe": "MODE:brief",
        # Step 3 · Build: the chosen world preview, seed, statistics and
        # neighbouring candidates beside output choices and estimates.
        # Imported maps and known seeds use this same final screen.
        "#create-stage-build": "MODE:build",
        "#candidate-strait-dialog": "NESTED:btn-inspect-candidate-strait",
        "#composer-options": "NESTED",
        # --- the brief itself, its sections and their groups ---------------
        ".brief-panel": "MODE:brief",
        # Delta V5 Create reimagined (2026-10-02): the brief is seven
        # sections, one on screen at a time, each opened from its name in
        # the index beside it (Story is the one a first visit opens on).
        "#brief-section-story": "NESTED:brief-tab-story",
        "#brief-section-planet": "NESTED:brief-tab-planet",
        "#brief-section-land": "NESTED:brief-tab-land",
        "#brief-section-peoples": "NESTED:brief-tab-peoples",
        "#brief-section-tongues": "NESTED:brief-tab-tongues",
        "#brief-section-tectonics": "NESTED:brief-tab-tectonics",
        "#brief-section-limits": "NESTED:brief-tab-limits",
        # Advanced settings in Describe (2026-10-02): the whole settings
        # sheet is the brief's eighth section, opened from its index entry
        # under Limits; while it is open "Your world so far" is what the
        # settings do (preview map, what changed, the build's cost).
        "#brief-section-advanced": "NESTED:brief-tab-advanced",
        "#advanced-consequence": "NESTED:brief-tab-advanced",
        # The Import/Draw path's two doors and the map review, which the
        # shell composes into that path's first two steps at boot.
        "#create-doors-source": "MODE:own",
        "#brief-group-land": "NESTED",
        "#brief-group-climate": "NESTED",
        "#brief-group-peoples": "NESTED",
        "#brief-group-languages": "NESTED",
        "#nation-brief-panel": "NESTED",
        # The tectonic director, embedded in the brief until it moves to
        # Deep Time (docs/redesign/create-redesign-plan.md, step 3).
        "#director-panel": "NESTED",
        # The first-world card (until a world of the author's own exists),
        # the farming hearths option and the planet tuning stand in their
        # sections (Story, Peoples, Planet) and come with them; the
        # celestial designer is the Planet section's twelfth tile.
        "#celestial-designer": "NESTED",
        # --- the candidates and the shortlist --------------------------------
        # Step 2 · Candidates. The search that fills it sits under the brief
        # in step 1, so it is the Describe stage's (MODE:brief).
        ".candidate-stage": "MODE:candidates",
        # Build opens directly for a known seed; this card returns to search.
        "#create-seed-path": "MODE:build",
        # The rail of step 2 (Delta V5 Create flow, track 2): search depth,
        # Search again, the variations, the shortlist filters and Compare
        # stand beside the grid whenever there are results.
        "#candidate-controls": "MODE:candidates",
        # Compare: two to six candidates side by side, opened over the grid
        # from the rail's Compare (N); it replaced the Compare tab.
        "#candidate-compare": "NESTED:btn-open-compare",
        # Variation controls (Create review, 22 October 2026): what nearby
        # variations may change, opened over the grid from the rail like
        # Compare. Its rows are built from GET /api/variation-controls.
        "#candidate-variation-panel": "NESTED:btn-variation-controls",
        # Import/Draw's Candidates (Delta V12): the versions of the world a
        # confirmed map could become, step 6 of that path, opened from its
        # step bar; its comparison opens over the grid like Generate's.
        "#create-stage-choices": "MODE:choices",
        "#import-choices-compare": "NESTED:btn-import-choices-compare",
        # A region (Delta V13, R2): its own sheet of three stages, on screen
        # while the route is a region (region-create.js).
        "#create-region": "MODE:region",
        # --- Deep Time --------------------------------------------------------
        ".history-controls": PERSISTENT,
        "#history-editor-closed": PERSISTENT,
        ".history-saved-field": PERSISTENT,
        "#history-empty": "MODE:mask",
        "#history-result": "MODE:playback",
    },
    "controls": {},
    #: Every mode must be summonable from something that is itself always on
    #: screen, or from a control reached from one.
    "mode_triggers": {
        "MODE:start": "create-route-change",
        # The step bar opens each step's stage; a step ahead of the work is
        # inert until the work reaches it (create-workspace.js).
        "MODE:brief": "create-step-describe",
        "MODE:candidates": "create-step-candidates",
        "MODE:build": "create-step-build",
        "MODE:mask": "history-mask-canvas",
        "MODE:playback": "btn-run-history",
        # The strip's Import/Draw segment (built by create-workspace.js) and
        # the route chooser behind Change both open the doors.
        "MODE:own": "create-route-change",
        "MODE:choices": "create-step-choices",
        # The strip's A region segment and the route chooser behind Change.
        "MODE:region": "create-route-change",
    },
}


# ---------------------------------------------------------------------------
# Departures: what left a manifest, and why
# ---------------------------------------------------------------------------

#: identity -> (what it became, why). The new identity must exist. One record
#: covers every manifest: a bare World/Create id and its public-surface
#: `id:<id>` are the same control. Renaming the visible label of a control
#: with no id changes its identity (`label:<tag>:<text>`), so it lands here.
RENAMED: dict[str, tuple[str, str]] = {
    "label:summary:Tasks in CartoVox 1.0.2": (
        "label:summary:Tasks in CartoVox",
        "The Help sheet's heading named an old release; it names none now."),
    "label:summary:Apply profile": (
        "label:summary:Apply setup", "The launch menu previews setup changes before applying a profile."),
    "data:input:data-sketch-opacity=": (
        "data:input:data-sketch-opacity=;data-tip=Fade the sketch without changing the map underneath.",
        "Explain that the opacity control affects the sketch layer alone."),
    "label:summary:Maps by question A short list for each thing you might ask": (
        "label:summary:Help me choose", "The question groups now switch places with All layers."),
    "data:button:data-export-format=btn-dl-atlas-pdf": (
        "btn-dl-atlas-pdf", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-engine-pack": (
        "btn-dl-engine-pack", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-fgu-module": (
        "btn-dl-fgu-module", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-foundry-module": (
        "btn-dl-foundry-module", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-gpkg": (
        "btn-dl-gpkg", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-hexcrawl": (
        "btn-dl-hexcrawl", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-large-map": (
        "btn-dl-large-map", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-layer-zip": (
        "btn-dl-layer-zip", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-owlbear-pack": (
        "btn-dl-owlbear-pack", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-planet-turntable": (
        "btn-dl-planet-turntable", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-project-backup": (
        "btn-dl-project-backup", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-rebuild-map": (
        "btn-dl-rebuild-map", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-roll20-pack": (
        "btn-dl-roll20-pack", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-sea-chart": (
        "btn-dl-sea-chart", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-seasonal-plates": (
        "btn-dl-seasonal-plates", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-world-bible": (
        "btn-dl-world-bible", "The export sheet builds this shortcut from the matching format at runtime."),
    "data:button:data-export-format=btn-dl-world-website": (
        "btn-dl-world-website", "The export sheet builds this shortcut from the matching format at runtime."),
    "label:summary:Profile": (
        "label:summary:Apply setup", "Distinguish applying a profile from the separate profile management action."),
    "data:button:data-open-app-settings-section=appearance;data-title-action=settings": (
        "data:button:data-title-action=settings", "Start now groups App settings with startup, sounds and profiles."),
    "data:button:data-open-manual=;data-title-action=help": (
        "data:button:data-title-action=help", "Help and guides opens a chooser including the manual, tours and support."),
    "label:summary:Start from a world…": (
        "label:summary:Age my world",
        "1.1.5 bug hunt: Deep Time's Age my world fold is named for the feature; a label never ends in an ellipsis.",
    ),
    "label:summary:Export animation|occurrence:5": (
        "label:summary:Export video / GIF",
        "Deep Time names its playback exporter for the video and GIF outputs and places it beside Play.",
    ),
    'label:button:Apply species rules': ('label:button:Save species',
        'The wildlife editor names its action for editing, adding a species or applying the ecosystem setting.'),
    'data:button:data-close-tour=;data-panel-close=': ('id:title-welcome-close', "1.0 polish 2A (18 November 2026): the welcome's close moved with the welcome onto the title screen and carries an id."),
    'name:input:flat_height_km': ('id:flat-world-flat-height-km', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    'name:input:flat_season_swing': ('id:flat-world-flat-season-swing', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    'name:input:flat_sun_height_km': ('id:flat-world-flat-sun-height-km', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    'name:input:flat_sun_reach': ('id:flat-world-flat-sun-reach', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    'name:input:flat_width_km': ('id:flat-world-flat-width-km', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    'name:input:flat_wind_turn_deg': ('id:flat-world-flat-wind-turn-deg', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    'name:input:seed': ('id:flat-world-seed', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    'name:input:target_land_fraction': ('id:flat-world-target-land-fraction', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    'name:select:detail': ('id:flat-world-detail', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    'name:select:flat_edge': ('id:flat-world-flat-edge', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    'name:select:flat_outline': ('id:flat-world-flat-outline', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    'name:select:flat_sun': ('id:flat-world-flat-sun', "Flat worlds P2 (17 November 2026): the flat-world sheet's fields carry ids, so the contracts hold every one of them, not only its menus."),
    "solar_constant": (
        "stellar_irradiance_wm2",
        "Delta V16 real numbers: the solar constant is entered on Earth's scale, where Earth's "
        "measured 1361 W/m2 builds the climate the old default 1395 did; a new name so a saved "
        "1395 is never read as 2.5% more sunlight."),
    "periapsis_phase_deg": (
        "longitude_of_periapsis_deg",
        "Delta V16 real numbers: the closest approach is the longitude of perihelion astronomy "
        "tables give (Earth 102.9, from the northern spring equinox), not degrees after northern "
        "midwinter (Earth 13); a new name so an old phase is never misread."),
    "cartovox.mapRealDetailAuto": (
        "cartovox.mapSharpen",
        "Delta V15 zoom that keeps going: the real-detail card's Automatically switch became "
        "View, Sharpen as I zoom (web/map-sharpen.js), on by default, which lays finer ground "
        "over the view without opening the HD region."),
    "data:button:data-atlas-lettering=named": (
        "id:atlas-lettering-named",
        "Delta V16 polish: the atlas plate's Labeled / No labels buttons got ids, so each says why it waits instead of the stock disabled sentence."),
    "data:button:data-atlas-lettering=unlabelled": (
        "id:atlas-lettering-unlabelled",
        "Delta V16 polish: the atlas plate's Labeled / No labels buttons got ids, so each says why it waits instead of the stock disabled sentence."),
    "00-world.png": (
        "00-world.webp",
        "Delta V9 saves atlas plates as lossless WebP (owner, 15 October 2026): the same pixels at about a quarter less disk."),
    "00-world-unlabelled.png": (
        "00-world-unlabelled.webp",
        "Delta V9 saves atlas plates as lossless WebP (owner, 15 October 2026): the same pixels at about a quarter less disk."),
    "data:button:data-side-tab=trash": (
        "id:manuscript-trash-open",
        "V7 consolidates the sidebar shortcut and visible Trash tab into one control with its count."),
    "label:summary:Event views · timeline, Gantt & calendar": (
        "label:summary:Event views · timeline, Gantt, calendar & lifelines",
        "UI audit 2.8 (26 November 2026): the fold names the Lifelines view it holds; Multi-track timeline and Design calendars moved up to the Chronicle's bar.",
    ),
    "world.dynamic_maps:DYNAMIC_MAP_SCHEMA_VERSION": (
        "world.dynamic_map_types:DYNAMIC_MAP_SCHEMA_VERSION",
        "D-02 moves the shared dynamic-map schema constant to its focused type owner without changing its version"),
    'label:summary:Artwork snapping behavior': (
        'label:summary:Artwork snapping behaviour',
        'UI audit 4.6 (26 November 2026): British spelling in the interface; the same disclosure.'),
    'label:summary:Dated map state changes': (
        'label:summary:Map changes by date',
        'Delta V6 C-08: clearer wording for the same dated-change disclosure.'),
    "btn-advanced-settings": (
        "brief-tab-advanced",
        "Advanced settings in Describe (2026-10-02): the step head's link opened "
        "a separate workspace where the author could not see what the settings "
        "did. Advanced is the brief's eighth section now, opened from its entry "
        "under Limits, whose word says how many settings differ from the preset."),
    # The same control in the v0.7.6 baseline's public surface.
    "id:btn-advanced-settings": (
        "id:brief-tab-advanced",
        "Advanced settings in Describe: see btn-advanced-settings."),
    "cartovox.openSettingsGroups": (
        "cartovox.advancedGroup.v1",
        "Advanced settings in Describe: the sheet shows one group at a time "
        "beside the list of groups, so it remembers the group on screen rather "
        "than which folds were open."),
    "cartovox.createBriefFolds.v1": (
        "cartovox.createBriefSection.v1",
        "Delta V5 Create reimagined (2026-10-02): the brief's five folds became "
        "seven sections shown one at a time from an index, so what is "
        "remembered is the section on screen, not which folds were open."),
    "label:summary:Cost Working out how long it takes and how much space it needs… Details": (
        "label:summary:Run details",
        "Delta V5 Create flow, track 3 (2026-10-02): the same fold "
        "(#create-cost-details) on the Build sheet. Its summary no longer "
        "repeats the cost: each choice under What to make carries its own "
        "time and memory, and the fold keeps the measured breakdown."),
    "data:button:data-tab=compare;data-workspace=create": (
        "id:btn-open-compare",
        "Delta V5 Create flow, track 2 (2026-10-02): Compare stopped being a "
        "Create tab. The same two-to-six comparison opens over step 2's grid "
        "from the rail's Compare (N), which carries the tab's count."),
    "shortlist-tray-compare": (
        "btn-open-compare",
        "Delta V5 Create flow, track 2: the floating tray that listed the "
        "compared candidates and opened the Compare tab went; the cards' own "
        "Compare toggles show who is in, and the rail's Compare (N) opens the "
        "comparison over the grid."),
    "data:button:data-open-tab=explorer|occurrence:1": (
        "id:btn-candidates-back",
        "Delta V5 Create flow, track 2: the Compare tab's Back to Create. The "
        "comparison is a view of step 2 now, and ← Back to the grid returns "
        "from it."),
    "data:button:data-open-tab=explorer|occurrence:2": (
        "data:button:data-open-tab=explorer",
        "Delta V5 Create flow, track 2: the World preview's Back to shortlist "
        "is the same button; with the Compare tab's twin gone it is the only "
        "one, so it lost its occurrence number."),
    "label:summary:Nations, cultures and tongues none yet — describe your empires here": (
        "label:summary:Realm roster none yet",
        "Delta V5 explanation cut (2026-10-02): the summary's empty count "
        "says \"none yet\"; the heading already names where empires go. "
        "Delta V7 named the panel the Realm roster."),
    "label:summary:Nations, cultures and tongues none yet": (
        "label:summary:Realm roster none yet",
        "Delta V7 naming round (2026-10-11): four things were called a "
        "brief. The World Brief keeps the word; the people canon saved as "
        "nation_brief.json is the Realm roster everywhere the author reads "
        "it (this panel, the dashboard findings, the Realm tool, recipes). "
        "Same panel (#nation-brief-panel), same realms and verdicts; its "
        "tongues have their own Tongues section."),
    "label:a:cartovox.org|occurrence:1": (
        "label:a:cartovox.org",
        "Delta V5 (explanations cut, 2026-10-02): the manual's closing "
        "paragraph repeated the support links in prose; the one cartovox.org "
        "link left is the Support section's button."),
    "label:textarea:World thesis": (
        "id:brief-thesis",
        "Delta V5 (design audit, 2026-10-02): the brief's first field is "
        "labelled in author language, \"Your world in a few sentences\". "
        "\"World brief\" was the audit's suggestion, but the panel around the "
        "field is already the World brief; the id, the routes and the "
        "thesis-reading machinery keep their names."),
    "GET /api/worlds/{world_id}/file/01_relief.png": (
        "GET /api/worlds/{world_id}/card-picture",
        "Library thumbnails moved from the relief sheet to the biome sheet in Delta V5 "
        "(06570f62). Since 1.0.2 the card-picture route supplies the Library thumbnail."),
    "data:button:data-tool=valley": (
        "data:button:data-tool=paint-sea",
        "v0.9.2 live sculpting: Carve strait was a single round brush; "
        "painting sea through the land is what it was for."),
    "data:button:data-tool=ocean": (
        "data:button:data-tool=lower",
        "v0.9.2 live sculpting: Deep water was a single round brush; "
        "lowering only the sea floor is what it was for."),
    "id:sculpt-preview-current": (
        "id:sculpt-view-change",
        "The server-rendered preview pair became the live view switch: the "
        "change over the map."),
    "id:sculpt-preview-result": (
        "id:sculpt-view-terrain",
        "The server-rendered preview pair became the live view switch: the "
        "terrain itself."),
    "id:sculpt-preview-toggle": (
        "id:sculpt-view-off",
        "The live view switch's map-alone choice is what unticking \"Show "
        "footprints and terrain preview\" gave."),
    "label:summary:Nations and cultures none described": (
        "label:summary:Realm roster none yet",
        "v0.8.0: the panel also holds the author's tongues. Delta V5's "
        "explanation cut shortened its empty count to \"none yet\". "
        "Delta V7 named the panel the Realm roster."),
    "data:button:data-open-tab=explorer|occurrence:3": (
        "data:button:data-create-choice=generate;data-open-tab=explorer",
        "v0.8.0: the Library's Generate card also answers the route's first "
        "question, so it is not asked again on arrival."),
    "id:header-quick": (
        "id:header-tier-quick",
        "v0.8.4: a third simulation tier arrived below Quick and a checkbox "
        "cannot hold three answers; the Quick switch became a radio group."),
    "name:input:gen-quick": (
        "name:select:gen-tier",
        "v0.8.4: the settings mirror of the Quick switch became the tier "
        "select; the choice itself is unchanged."),
    "label:a:Report a bug or suggest a feature on GitHub": (
        "label:a:Join the Discord",
        "v0.8.4: beta support is the Discord server and nothing else; GitHub "
        "Issues is no longer read. Delta V5 cut the manual's inline Discord "
        "link, so the rename lands on the Support section's Join the Discord."),
    "realm_max_cost": (
        "realm_reach_km",
        "v0.8.5: a realm's ceiling in travel-cost units was a different "
        "distance on every grid and never bound; the same control now states "
        "how far a capital's writ runs, in kilometres."),
    "data:button:data-capability-task=import_map": (
        "id:terrain-heightfield-file",
        "v0.8.5: the route bar's link to the existing-map door on the "
        "settings sheet; the door itself lives on the Create sheet now."),
    "id:btn-desktop-check-update": (
        "id:btn-desktop-updates-discord",
        "v0.8.5: the Updates row no longer polls a dead GitHub release feed; "
        "its one action now looks on the Discord server that distributes "
        "every build."),
    "label:summary:Add or edit an event": (
        "id:chronicle-edit-focus-event",
        "Delta V5 (design audit, 2026-10-02): the Chronicle reads first; the "
        "event editor is no longer a fold under the era form but the Event "
        "side of Edit, opened by selecting an event or by this switch."),
    # Delta V5 panel contract: every title-row close carries
    # `data-panel-close`, which modal-focus.js presses on Escape and
    # tests/test_panel_contract.py checks. Same buttons, one more attribute.
    "data:button:data-app-settings-close=": (
        "data:button:data-app-settings-close=;data-panel-close=",
        "Delta V5 panel contract: App settings' x is marked as its panel close."),
    "data:button:data-cancel-text-input=|occurrence:1": (
        "data:button:data-cancel-text-input=;data-panel-close=",
        "Delta V5 panel contract: the question dialog's title-row x is marked "
        "as its panel close; the foot's Cancel keeps the bare identity."),
    "data:button:data-cancel-text-input=|occurrence:2": (
        "data:button:data-cancel-text-input=",
        "Delta V5 panel contract: once the title-row x carries data-panel-close "
        "the foot's Cancel is the only bare one, so it loses its occurrence."),
    "data:button:data-close-manual=|occurrence:1": (
        "data:button:data-close-manual=;data-panel-close=",
        "Delta V5 panel contract: the manual's title-row x is marked as its "
        "panel close; the foot's Close keeps the bare identity."),
    "data:button:data-close-manual=|occurrence:2": (
        "data:button:data-close-manual=",
        "Delta V5 panel contract: once the title-row x carries data-panel-close "
        "the manual's foot Close is the only bare one."),
    "data:button:data-close-tour=": (
        "id:title-welcome-close",
        "Delta V5 panel contract: the welcome's x is marked as its panel close; "
        "1.0 polish 2A moved it onto the title screen's welcome card with an id."),
    "data:button:data-name-meaning-close=": (
        "data:button:data-name-meaning-close=;data-panel-close=",
        "Delta V5 panel contract: Name by meaning's x is marked as its panel "
        "close and named for what it closes."),
    "data:button:data-theme-picker-close=": (
        "data:button:data-panel-close=;data-theme-picker-close=",
        "Delta V5 panel contract: the colour picker's x is marked as its panel close."),
    "name:input:import-region-level|occurrence:1": (
        "id:import-region-level-standard",
        "Delta V13: the region import's level radios (483a85f34) had no id, so "
        "Create's contract could not hold them; each now carries one."),
    "name:input:import-region-level|occurrence:2": (
        "id:import-region-level-high",
        "Delta V13: see name:input:import-region-level|occurrence:1."),
    "name:input:import-region-level|occurrence:3": (
        "id:import-region-level-ultra",
        "Delta V13: see name:input:import-region-level|occurrence:1."),
    "map-refine-region": (
        "btn-map-hd",
        "UI audit 1.1 (26 November 2026): Map appearance showed Detail preview twice, "
        "a text link under Sharpen as I zoom and the Map aids cell, which it only "
        "clicked. The Map aids cell is the one way in."),
}

#: identity -> why it was retired rather than replaced. Identities that were
#: in the v0.7.6 baseline belong in RETIRED_SINCE_BASELINE in
#: scripts/build_feature_surface.py instead (the release gate counts them);
#: both are honoured everywhere.
RETIRED: dict[str, str] = {
    "id:library-open-tabletop": "The Library bar had the studios twice (owner, 20 Dec); the Studios menu now opens each studio, starts new work and lists recent work. The tabletop's own entry is built inside that menu (library.js studios()).",
    "label:a:City builder": "The Library bar had the studios twice (owner, 20 Dec); the Studios menu now opens each studio, starts new work and lists recent work.",
    "label:a:Scene Studio": "The Library bar had the studios twice (owner, 20 Dec); the Studios menu now opens each studio, starts new work and lists recent work.",
    "label:a:Scenes and encounter maps": "This Library link became Scene maps and settlements, then Scene Studio, and left the bar with the other studio links on 20 December 2026; the Studios menu opens Scene Studio.",
    "label:a:Scene maps and settlements": "UI audit 4.2 renamed this Library link to Scene Studio; it left the bar with the other studio links on 20 December 2026, and the Studios menu opens Scene Studio.",
    "id:tour-focus": "Four interest boxes replace the list of eleven combinations. Clearing all shows everything.",
    **{f"name:input:tour-tools-shown|occurrence:{n}":
       "Essentials and Everything now live under How many tools in Workspace settings."
       for n in (1, 2)},
    **{f"name:input:workspace-focus|occurrence:{n}":
       "Any pair can now be selected directly using the four workspace interest boxes."
       for n in range(5, 12)},
    "name:input:title-screen|occurrence:1": "Start screen is now one of four choices in When CartoVox opens.",
    "name:input:title-screen|occurrence:2": "Choosing Library, Create or Resume bypasses the start screen.",
    "data:button:data-title-action=example": "Phase 2 removes the dedicated Example world offer. Discover provides curated starts and existing saves remain in Library.",
    'GET /api/worlds/{world_id}/planet-terrain3d': "TS1: the title screen no longer zooms into Explore in 3D; the planet terrain3d payload served only that descent.",
    "data:a:data-view=charts": "1.2 navigation consolidation (UF20, 2026-12-09): World charts, World facts and the Physical dossier are one World reference page in Write, with a contents list to each section; the separate charts page is gone and the merged page is essential.",
    "data:a:data-view=descriptions": (
        "1.2 names and canon: Describe everything is the Names and descriptions "
        "sheet (data-view=renames). The old view id still opens that sheet, on the kind the door asked for."
    ),
    "geojson-features": "The select became a named group with direct All, Just rivers and Just outline export actions.",
    'GET /api/worlds/{world_id}/file/02_biomes.png': "1.0.2: the Library cards, the Continue band and the world menu show the world's one card picture (GET /api/worlds/{world_id}/card-picture); the biomes sheet is only the stand-in while it is first drawn.",
    'id:discover-shelf': "1.0.2 Discover polish: the Browse menu became a row of shelf tabs (data-discover-shelf), all in sight.",
    'set_window_title': "1.0.1: the window title bar always reads 'CartoVox' with no world name, section, build progress or version appended; build progress stays inside the app.",
    'POST /api/usage': "1.0 keeps work and diagnostics on the computer. The anonymous reporting route was removed.",
    'reset_usage_report_id': "1.0 removed the anonymous reporting identifier.",
    'set_usage_report': "1.0 removed the anonymous reporting preference.",
    'usage_report_settings': "1.0 removed the anonymous reporting settings.",
    'data:button:data-usage-consent=not_now|occurrence:1': '1.3.1 open source: the opt-in anonymous usage reports were removed; CartoVox sends nothing about you.',
    'data:button:data-usage-consent=not_now|occurrence:2': '1.3.1 open source: the opt-in anonymous usage reports were removed; CartoVox sends nothing about you.',
    'data:button:data-usage-consent=show': '1.3.1 open source: the opt-in anonymous usage reports were removed; CartoVox sends nothing about you.',
    'data:button:data-usage-consent=yes': '1.3.1 open source: the opt-in anonymous usage reports were removed; CartoVox sends nothing about you.',
    'id:btn-settings-usage-report-delete': '1.3.1 open source: the opt-in anonymous usage reports were removed; CartoVox sends nothing about you.',
    'id:btn-settings-usage-report-reset': '1.3.1 open source: the opt-in anonymous usage reports were removed; CartoVox sends nothing about you.',
    'id:settings-usage-report-on': '1.3.1 open source: the opt-in anonymous usage reports were removed; CartoVox sends nothing about you.',
    'label:summary:The next report, exactly as it will be sent': '1.3.1 open source: the opt-in anonymous usage reports were removed; CartoVox sends nothing about you.',
    'GET /api/usage-report': '1.3.1 open source: the opt-in anonymous usage reports were removed; CartoVox sends nothing about you.',
    'POST /api/usage-report': '1.3.1 open source: the opt-in anonymous usage reports were removed; CartoVox sends nothing about you.',
    'POST /api/usage-report/events': '1.3.1 open source: the opt-in anonymous usage reports were removed; CartoVox sends nothing about you.',
    'label:a:Scenes and encounter maps': "1.3.1 Library: Scene Studio opens from the Library's one way into the studios; the separate link is gone.",
    'label:a:Scene maps and settlements': "1.3.1 Library: Scene Studio opens from the Library's one way into the studios; the separate link is gone.",
    'licence_signature': "1.3.1 open source: there is no licence to accept or sign.",
    'licence_acceptance': "1.3.1 open source: CartoVox is free software under the GNU AGPL; there is no licence to accept, so Settings shows no acceptance.",
    'GET /api/worlds/{world_id}/places/{path}/city': "City Builder opens the authoritative document directly and requests the site when it is absent. The place summary route remains for dossier and map readers.",
    'id:tour-back': "1.0 polish 2A (18 November 2026): the six-panel welcome modal became one card on the title screen; it has no panels to step through, and its three ways on and its close are always in view.",
    'id:tour-next': "1.0 polish 2A (18 November 2026): the six-panel welcome modal became one card on the title screen; it has no panels to step through, and its three ways on and its close are always in view.",
    'id:tour-skip': "1.0 polish 2A (18 November 2026): the six-panel welcome modal became one card on the title screen; it has no panels to step through, and its three ways on and its close are always in view.",
    'id:btn-apply-suggestions-search': "1.0 polish 2B (18 November 2026): the description's words apply as they are typed (world-brief.js liveApply) and the search waits for the reading (web/search-suggestions.js), so the 'Apply these suggestions first?' dialog and its three buttons are gone; there is nothing left to ask before a search.",
    'id:btn-search-suggestions-close': "1.0 polish 2B (18 November 2026): the description's words apply as they are typed (world-brief.js liveApply) and the search waits for the reading (web/search-suggestions.js), so the 'Apply these suggestions first?' dialog and its three buttons are gone; there is nothing left to ask before a search.",
    'id:btn-search-without-suggestions': "1.0 polish 2B (18 November 2026): the description's words apply as they are typed (world-brief.js liveApply) and the search waits for the reading (web/search-suggestions.js), so the 'Apply these suggestions first?' dialog and its three buttons are gone; there is nothing left to ask before a search.",
    'GET /api/flat-world/map': "Flat worlds P2 (17 November 2026): a flat world is built into the Library and opens on the World map, whose map list shows its maps; Create's sheet no longer keeps a scratch folder of the last eight builds or shows their maps itself.",
    'data:button:data-flat-map=biomes': "Flat worlds P2 (17 November 2026): a flat world is built into the Library and opens on the World map, whose map list shows its maps; Create's sheet no longer keeps a scratch folder of the last eight builds or shows their maps itself.",
    'data:button:data-flat-map=plates': "Flat worlds P2 (17 November 2026): a flat world is built into the Library and opens on the World map, whose map list shows its maps; Create's sheet no longer keeps a scratch folder of the last eight builds or shows their maps itself.",
    'data:button:data-flat-map=rain': "Flat worlds P2 (17 November 2026): a flat world is built into the Library and opens on the World map, whose map list shows its maps; Create's sheet no longer keeps a scratch folder of the last eight builds or shows their maps itself.",
    'data:button:data-flat-map=relief': "Flat worlds P2 (17 November 2026): a flat world is built into the Library and opens on the World map, whose map list shows its maps; Create's sheet no longer keeps a scratch folder of the last eight builds or shows their maps itself.",
    'data:button:data-flat-map=sunlight': "Flat worlds P2 (17 November 2026): a flat world is built into the Library and opens on the World map, whose map list shows its maps; Create's sheet no longer keeps a scratch folder of the last eight builds or shows their maps itself.",
    'data:button:data-flat-map=temperature': "Flat worlds P2 (17 November 2026): a flat world is built into the Library and opens on the World map, whose map list shows its maps; Create's sheet no longer keeps a scratch folder of the last eight builds or shows their maps itself.",
    'data:button:data-flat-map=winds': "Flat worlds P2 (17 November 2026): a flat world is built into the Library and opens on the World map, whose map list shows its maps; Create's sheet no longer keeps a scratch folder of the last eight builds or shows their maps itself.",
    # One comparison on the World map (Delta V16): Compare with opens Split view.
    'map-compare-close': "Delta V16 fresh-eyes pass: the Maps list's Compare with had its own divider beside Split view's on the same World map; it now opens Split view on the chosen map, whose divider, Split/Stack and close button do the job.",
    'map-compare-split': "Delta V16 fresh-eyes pass: the Maps list's Compare with had its own divider beside Split view's on the same World map; it now opens Split view on the chosen map, whose divider, Split/Stack and close button do the job.",
    'id:map-compare-close': "Delta V16 fresh-eyes pass: the Maps list's Compare with had its own divider beside Split view's on the same World map; it now opens Split view on the chosen map, whose divider, Split/Stack and close button do the job.",
    'id:map-compare-split': "Delta V16 fresh-eyes pass: the Maps list's Compare with had its own divider beside Split view's on the same World map; it now opens Split view on the chosen map, whose divider, Split/Stack and close button do the job.",
    # The Create review (22 October 2026) removed variation setups and dimension
    # sets, built the dimension rows from the server, and folded the rail's
    # variation folds into one view.
    'candidate-dimension-basins-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-basins-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-coastal_plains-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-coastal_plains-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-coasts-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-coasts-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-cratons-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-cratons-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-lowland_coasts-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-lowland_coasts-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-mountains-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-mountains-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-ocean_roughness-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-ocean_roughness-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-options': "Create review (22 October 2026): the rail's nested variation folds became one Variation controls view over the grid (#candidate-variation-panel), opened by #btn-variation-controls.",
    'candidate-dimension-outline-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-outline-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-ranges-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-ranges-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-relief-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-relief-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-rift_flooding-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-rift_flooding-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-rift_relief-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-rift_relief-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-seafloor-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-seafloor-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-sets': 'Create review (22 October 2026): dimension sets are removed; each dimension is chosen on its own in Variation controls.',
    'candidate-dimension-shelves-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-shelves-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-volcanic_islands-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-volcanic_islands-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-waterline-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-dimension-waterline-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-extra-dimension-options': "Create review (22 October 2026): the rail's nested variation folds became one Variation controls view over the grid (#candidate-variation-panel), opened by #btn-variation-controls.",
    'candidate-saved-setups': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-conflicts': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-delete': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-discard': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-export-all': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-export-selected': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-file': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-import': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-import-details': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-inspect': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-load': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-load-parts': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-name': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-part-amount': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-part-axes': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-part-results': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-part-sampling': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-part-tuning': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-part-zero': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-parts-all': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-parts-clear': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-review': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-save': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-select': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-transfer': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-undo': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-undo-load': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-setup-update': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'candidate-terrain-dimensions': "Create review (22 October 2026): the rail's nested variation folds became one Variation controls view over the grid (#candidate-variation-panel), opened by #btn-variation-controls.",
    'candidate-variation-amount-options': "Create review (22 October 2026): the rail's nested variation folds became one Variation controls view over the grid (#candidate-variation-panel), opened by #btn-variation-controls.",
    'candidate-variation-apply-set': 'Create review (22 October 2026): dimension sets are removed; each dimension is chosen on its own in Variation controls.',
    'candidate-variation-basins': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-coastal_plains': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-coasts': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-cratons': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-dimension-set': 'Create review (22 October 2026): dimension sets are removed; each dimension is chosen on its own in Variation controls.',
    'candidate-variation-lowland_coasts': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-mountains': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-ocean_roughness': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-options': "Create review (22 October 2026): the rail's nested variation folds became one Variation controls view over the grid (#candidate-variation-panel), opened by #btn-variation-controls.",
    'candidate-variation-outline': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-ranges': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-relief': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-rift_flooding': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-rift_relief': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-seafloor': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-shelves': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-volcanic_islands': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'candidate-variation-waterline': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-basins-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-basins-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-coastal_plains-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-coastal_plains-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-coasts-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-coasts-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-cratons-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-cratons-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-lowland_coasts-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-lowland_coasts-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-mountains-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-mountains-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-ocean_roughness-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-ocean_roughness-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-outline-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-outline-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-ranges-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-ranges-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-relief-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-relief-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-rift_flooding-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-rift_flooding-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-rift_relief-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-rift_relief-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-seafloor-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-seafloor-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-shelves-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-shelves-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-volcanic_islands-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-volcanic_islands-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-waterline-direction': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-dimension-waterline-strength': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-setup-conflicts': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-delete': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-discard': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-export-all': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-export-selected': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-file': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-import': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-import-details': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-load': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-name': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-part-amount': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-part-axes': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-part-results': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-part-sampling': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-part-tuning': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-part-zero': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-parts-all': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-parts-clear': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-review': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-save': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-select': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-undo': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-undo-load': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-setup-update': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'id:candidate-variation-apply-set': 'Create review (22 October 2026): dimension sets are removed; each dimension is chosen on its own in Variation controls.',
    'id:candidate-variation-basins': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-coastal_plains': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-coasts': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-cratons': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-dimension-set': 'Create review (22 October 2026): dimension sets are removed; each dimension is chosen on its own in Variation controls.',
    'id:candidate-variation-lowland_coasts': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-mountains': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-ocean_roughness': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-outline': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-ranges': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-relief': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-rift_flooding': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-rift_relief': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-seafloor': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-shelves': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-volcanic_islands': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'id:candidate-variation-waterline': "Create review (22 October 2026): the dimension rows are built from the studio's own list (GET /api/variation-controls) when Variation controls first opens; the same ids are made there, with strength and direction beside each chosen dimension.",
    'label:summary:Dimension sets': 'Create review (22 October 2026): dimension sets are removed; each dimension is chosen on its own in Variation controls.',
    'label:summary:Inspect selected setup': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'label:summary:More terrain dimensions': "Create review (22 October 2026): the rail's nested variation folds became one Variation controls view over the grid (#candidate-variation-panel), opened by #btn-variation-controls.",
    'label:summary:Parts to load': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'label:summary:Saved variation setups': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'label:summary:Share and import setups': 'Create review (22 October 2026): named and shared variation setups, partial loads and their undo are removed. The Candidates step remembers the last variation choices, and a world recipe carries them.',
    'label:summary:Tune individual dimensions': "Create review (22 October 2026): the rail's nested variation folds became one Variation controls view over the grid (#candidate-variation-panel), opened by #btn-variation-controls.",
    'label:summary:Tune more terrain dimensions': "Create review (22 October 2026): the rail's nested variation folds became one Variation controls view over the grid (#candidate-variation-panel), opened by #btn-variation-controls.",
    'label:summary:Variation amount basis': "Create review (22 October 2026): the rail's nested variation folds became one Variation controls view over the grid (#candidate-variation-panel), opened by #btn-variation-controls.",
    'label:summary:Variation controls': "Create review (22 October 2026): the rail's nested variation folds became one Variation controls view over the grid (#candidate-variation-panel), opened by #btn-variation-controls.",
    "btn-view-save-picture": "Owner request (16 October 2026): Save this view is removed from Map appearance -- \"we have multiple options to save already\". The Export menu's projection chips mark and save the map as it is on screen; the vector map carries the grid and the turn.",
    "id:btn-view-save-picture": "Owner request (16 October 2026): Save this view is removed from Map appearance -- \"we have multiple options to save already\". The Export menu's projection chips mark and save the map as it is on screen; the vector map carries the grid and the turn.",
    "btn-dl-this-view":"Owner request (Delta V9): the Export menu's copy of Save this view is removed so the menu fits without scrolling; Save this view stays in the View menu (btn-view-save-picture).",
    "id:btn-dl-this-view": "Owner request (Delta V9): the Export menu's copy of Save this view is removed so the menu fits without scrolling; Save this view stays in the View menu (btn-view-save-picture).",
    "btn-settings-generate": "User-requested V7 consolidation: Advanced edits settings; step 3 Build owns world generation and validation.",
    "id:btn-settings-generate": "User-requested V7 consolidation: Advanced edits settings; step 3 Build owns world generation and validation.",
    "btn-create-seed-shortcut": "The Describe footer is removed; step 3 Build opens directly to enter a seed.",
    "id:btn-create-seed-shortcut": "The Describe footer is removed; step 3 Build opens directly to enter a seed.",
    "advanced-brief-tools": "Reset and Search candidates remain visible together in the Describe header, including Advanced.",
    "label:summary:Brief tools": "Reset and Search candidates remain visible together in the Describe header, including Advanced.",
    "btn-search-again": "Candidates now owns btn-roll-batch for both first and repeat searches.",
    "id:btn-search-again": "Candidates now owns btn-roll-batch for both first and repeat searches.",
    **{name: (
        "User-requested V7 Create consolidation: settings remain in "
        "Describe/Advanced, output choices and review are in Build, "
        "and Deep Time is in the top tab bar.")
       for name in (
           "btn-open-checklist", "btn-close-checklist", "btn-checklist-mode",
           "btn-expert-mode", "btn-create-deep-time",
           "id:btn-close-checklist", "id:btn-create-deep-time",
           "checklist-shortcut:seed", "checklist-shortcut:shape", "checklist-shortcut:variations",
           "data:button:data-checklist-shortcut=seed",
       )},
    "id:btn-brief-review-checks": (
        "User-requested Create footer cleanup (2026-10-11): search checks "
        "remain in the right-side world panel; failed readings offer Retry there."),
    "id:btn-create-back-choose": "The merged Build step uses btn-create-back-build to return to Candidates or Describe.",
    "id:btn-create-to-build": "Choose and Build share one final step; Generate is beside the preview.",
    "id:create-step-choose": "Merged into step 3 Build, with the chosen world preview and build controls together.",
    "id:make-close": (
        "Make is a primary workspace at the author's request; leave through "
        "the workspace rail instead of closing a modal."),
    "data:button:data-starter-refresh=": "User-requested V7 removal of the bundled starter-world gallery; no catalog remains to refresh.",
    "label:summary:Explore an offline starter world": (
        "User-requested V7 removal (2026-10-07): retire the bundled example "
        "gallery and its 227 MiB of starter assets; existing saved copies remain ordinary projects."),
    "GET /api/starter-worlds": "User-requested V7 removal of the bundled starter-world gallery and catalog.",
    "GET /api/starter-worlds/preview": "User-requested V7 removal of bundled starter-world previews.",
    "POST /api/starter-worlds/open": "User-requested V7 removal of new starter adoption; existing library copies remain usable.",
    # These controls arrived after v0.7.6, so the baseline ledger cannot
    # claim them. Record their replacements in the current-surface ledger.
    "id:manuscript-plan-toggle": "C-09: Chapter panel tab; write-panel-toggle opens it",
    "id:manuscript-draft-toggle": "C-09: Draft panel tab; write-panel-toggle opens it",
    "id:manuscript-side-toggle": "C-09: World panel tab; write-panel-toggle opens it",
    "id:manuscript-search-toggle": "C-09: Find panel tab; write-panel-toggle opens it",
    "id:manuscript-style-toggle": "C-09: Style panel tab; write-panel-toggle opens it",
    "btn-settings-view-import": (
        "Advanced settings in Describe (2026-10-02): the switch between the map "
        "review and the settings sheet had nothing left to switch. The review is "
        "the Import/Draw path's Confirm coastline step and the sheet is "
        "Describe's Advanced section."),
    "btn-settings-view-settings": (
        "Advanced settings in Describe: see btn-settings-view-import."),
    "create-output-details": (
        "Delta V5 Create flow, track 3 (2026-10-02): the Output fold restated "
        "what the build makes. On the Build sheet that is one choice, What to "
        "make (create-make-sketch/quick/full/atlas), with the sheet's Makes "
        "line under it; the fold's longer note moved to Run details."),
    "label:summary:Output A saved world you can rebuild exactly Details": (
        "Delta V5 Create flow, track 3: the Output fold's summary; see "
        "create-output-details. What to make is the choice it described."),
    "btn-toggle-shortlist-filters": (
        "Delta V5 Create flow, track 2 (2026-10-02): the shortlist filters, "
        "sort and taste influence stand in step 2's rail beside the grid, so "
        "the button that unfolded them has nothing left to fold."),
    "label:a:cartovox.org|occurrence:2": (
        "Delta V5 (explanations cut, 2026-10-02): the manual linked "
        "cartovox.org twice; the prose copy under Limits went with the "
        "paragraph that repeated the Support section."),
    "label:a:the CartoVox Discord": (
        "Delta V5 (explanations cut, 2026-10-02): an inline Discord link in "
        "the manual's Limits prose; Join the Discord in the Support section "
        "is the same invite."),
    "cartovox.createStripFolded.v1": (
        "Delta V5 Create flow (2026-10-02): the strip's second line -- shape, "
        "seed, inputs, output, cost -- left the header for the steps it "
        "belongs to (shape to Describe, seed to Choose, the rest to Build), "
        "so there is no readout line left to fold. The step on screen is "
        "remembered instead, in cartovox.createStep.v1."),
    "cartovox.hintSessions.v1": (
        "Delta V5: explanations no longer fold after five launches. Under "
        "Auto a note folds once its own control has been used, read from the "
        "untried-tools record (cartovox.untriedTools.v1, `used`), so the "
        "launch count has no reader left. Pre-1.0: nothing migrates."),
    "cartovox.worldMapFocused": (
        "Delta V5: Focus and Fullscreen merged into one dock button (a "
        "tester: \"can be merged and made one\"). Focus is fullscreen now, "
        "and a browser only grants fullscreen to a click, so focus cannot be "
        "restored on load and the remembered preference has no reader."),
    "history-drawing-help": (
        "Delta V5 explanation cut (2026-10-02): the Deep Time editor's \"How "
        "the drawing tools work\" essay restated its own tools. What each tool "
        "does that its name cannot say is now that tool's tooltip."),
    "name:input:explanations|occurrence:3": (
        "Delta V5: Explanations has two answers, On hover (the default) and "
        "Always show. The third radio (\"until you have used the control\") "
        "went with the familiarity scheme: a user asked for explanations on "
        "hover rather than standing text."),
    "id:btn-climate-adjust": (
        "UF21 (2026-12-09): the tester could not see why Tools had both "
        "Climate and Climate Lab. The whole-planet rain and warmth sliders, "
        "the disc rings and the region button now sit in the one Climate "
        "place, opened by #btn-climate-lab (relabelled Climate), so their "
        "old Tools tile is gone."),
    "id:btn-close-climate-adjust": (
        "UF21 (2026-12-09): the merged Climate place has one close button, "
        "#btn-close-climate-lab; the old panel's close went with its panel."),
    "id:btn-tool-sheet": (
        "Owner (2026-12-20): the World strip's Tool sheet copied the dock's "
        "Tools menu, which already lists every map tool by task; the strip "
        "keeps Submaps and the Tools menu is the one list."),
    "map-list-all": (
        "Map layers window (owner, 20 Dec): the All, Favourites and Recent buttons crowded the maps"
        " out of view. Favourites became a category tab beside the others (map-catalog.js favouritesTab); the maps opened lately stay under Help me choose."),
    "id:map-list-all": (
        "Map layers window (owner, 20 Dec): the All, Favourites and Recent buttons crowded the maps"
        " out of view. Favourites became a category tab beside the others (map-catalog.js favouritesTab); the maps opened lately stay under Help me choose."),
    "map-list-favourites": (
        "Map layers window (owner, 20 Dec): the All, Favourites and Recent buttons crowded the maps"
        " out of view. Favourites became a category tab beside the others (map-catalog.js favouritesTab); the maps opened lately stay under Help me choose."),
    "id:map-list-favourites": (
        "Map layers window (owner, 20 Dec): the All, Favourites and Recent buttons crowded the maps"
        " out of view. Favourites became a category tab beside the others (map-catalog.js favouritesTab); the maps opened lately stay under Help me choose."),
    "map-list-recent": (
        "Map layers window (owner, 20 Dec): the All, Favourites and Recent buttons crowded the maps"
        " out of view. Favourites became a category tab beside the others (map-catalog.js favouritesTab); the maps opened lately stay under Help me choose."),
    "id:map-list-recent": (
        "Map layers window (owner, 20 Dec): the All, Favourites and Recent buttons crowded the maps"
        " out of view. Favourites became a category tab beside the others (map-catalog.js favouritesTab); the maps opened lately stay under Help me choose."),
    "map-all-layers": (
        "Map layers window (owner, 20 Dec): Help me choose is a folded section below the list, so t"
        "he All layers switch that left it has nothing to leave."),
    "id:map-all-layers": (
        "Map layers window (owner, 20 Dec): Help me choose is a folded section below the list, so t"
        "he All layers switch that left it has nothing to leave."),
}


#: Visible relabels whose identity did not change, so RENAMED cannot hold
#: them: the control keeps its id (or is built by a script and never was in
#: a manifest), and only its words moved. identity -> (old label, new label,
#: why). tests/test_world_surface_reachability.py checks every entry has a
#: reason and that the new label is really what the app says.
RELABELLED: dict[str, tuple[str, str, str]] = {
    "btn-keep-current-terrain": (
        "Keep current terrain for rebuilds", "Keep terrain only",
        "V11: preservation actions now live in Rebuild settings; shorten the label and keep its consequences in hover help and confirmation."),
    "btn-keep-current-world": (
        "Keep rivers, settlements and lore for rebuilds", "Keep world features",
        "V11: pair the two preservation commands in Rebuild settings; list retained records in hover help and confirmation."),
    "btn-dl-rebuild-map": (
        "Rebuild map (saved terrain and edits)", "Rebuild map",
        "V11: move the download beside backup files; describe preserved data on hover."),
    "btn-roll-batch": (
        "Find 6 strong matches", "Find 12 strong matches",
        "Delta V5 Create flow, track 2 (2026-10-02): twelve fills every row "
        "at two, three, four or six across; every seed tried is drawn on the "
        "way, so twelve costs no more search time than six."),
    "btn-roll-similar": (
        "Find 24 more worlds", "Find 24 variations",
        "Delta V9 (2026-10-13): true neighbours now keep the parent's seed "
        "and plate layout, perturb bounded coast/relief settings and rank "
        "by distance from the parent. Every card carries explicit settings "
        "and a separate choice identity through preview and build."),
    "btn-create-to-choose": (
        "Choose →", "Next: Build →",
        "Delta V5 Create flow, track 2: step 2's one brass button. It names "
        "the chosen world (Next: Build with World C →) and stays in place, "
        "disabled with its reason, until a card is chosen."),
    "candidate-taste-influence": (
        "Taste influence", "Taste",
        "Delta V5 Create, the whole-screen round (2026-10-02): the control "
        "moved into step 2's head row beside Depth and Search again, the "
        "search it steers; its tip still says what it does."),
    "storage-backups-include-cache": (
        "Include display cache in project backups (larger files; the cache "
        "is otherwise rebuilt after import)",
        "Include display cache in project backups",
        "Delta V5 (explanations cut, 2026-10-02): the bracket explained a "
        "cache; the label wrapped to three lines in App settings."),
    "world-task:world": (
        "World", "World overview",
        "Delta V5 (design audit, 2026-10-02): the World/Maps pill sat under a "
        "section called World and beside a tab called Map, so \"World\" and "
        "\"Maps\" named nothing apart. The drawer is the world's identity and "
        "findings: an overview."),
    "world-task:maps": (
        "Maps", "Map layers",
        "Delta V5 (design audit): the drawer chooses which generated sheet the "
        "map shows. \"Maps\" beside the Map tab and the Atlas tab read as a "
        "third map; Map layers says it changes the picture, not the world."),
    "map-view-menu": (
        "View", "Map appearance",
        "Delta V5 (design audit): the dock's View menu was already titled Map "
        "appearance inside; the trigger now says it (\"Appearance\" at 1200px "
        "and narrower, where the scale key needs the room)."),
    "data-world-edit-map": (
        "Edit map", "Sculpt terrain",
        "Delta V5 (design audit): \"Edit map\" read as editing anything on the "
        "map, beside Render Studio's artwork. The button opens the Sculptor, "
        "whose own header already said Sculpt terrain (\"Sculpt\" at 1200px "
        "and narrower)."),
    "btn-open-sculptor": (
        "Sculpt", "Sculpt terrain",
        "Delta V5 (design audit): the button carries the Sculptor's own "
        "header name. Since the tester round it is the dock button itself "
        "(no second Sculpt tile in the Tools menu)."),
    "btn-region-lens": (
        "Regional lens", "Area preview",
        "YT13: The World tool previews an area. The same button on a continent "
        "or region map says Zoom to a spot and zooms there."),
    "btn-saved-child-maps": (
        "Child maps", "Working maps",
        "Delta V16 fresh-eyes walkthrough: five closer maps (and Create's region) read alike. Each now has its own name and a line saying what sets it apart, in its tip and under its Tools tile; the manual's \"Which closer map do I want?\" compares them. Ids and routes are unchanged."),
    "btn-promote-region-project": (
        "Open as child map", "Open as working map",
        "Delta V16 fresh-eyes walkthrough: five closer maps (and Create's region) read alike. Each now has its own name and a line saying what sets it apart, in its tip and under its Tools tile; the manual's \"Which closer map do I want?\" compares them. Ids and routes are unchanged."),
    "region-project-save": (
        "Save child map", "Save working map",
        "Delta V16 fresh-eyes walkthrough: five closer maps (and Create's region) read alike. Each now has its own name and a line saying what sets it apart, in its tip and under its Tools tile; the manual's \"Which closer map do I want?\" compares them. Ids and routes are unchanged."),
    "region-project-delete": (
        "Delete child map", "Delete working map",
        "Delta V16 fresh-eyes walkthrough: five closer maps (and Create's region) read alike. Each now has its own name and a line saying what sets it apart, in its tip and under its Tools tile; the manual's \"Which closer map do I want?\" compares them. Ids and routes are unchanged."),
    "btn-map-hd": (
        "HD region", "Detail preview",
        "Delta V16 fresh-eyes walkthrough: five closer maps (and Create's region) read alike. Each now has its own name and a line saying what sets it apart, in its tip and under its Tools tile; the manual's \"Which closer map do I want?\" compares them. Ids and routes are unchanged."),
    "btn-atlas-rectangle": (
        "Atlas rectangle", "Atlas plate frame",
        "Delta V16 fresh-eyes walkthrough: five closer maps (and Create's region) read alike. Each now has its own name and a line saying what sets it apart, in its tip and under its Tools tile; the manual's \"Which closer map do I want?\" compares them. Ids and routes are unchanged."),
    "world-canvas-hd": (
        "HD region", "Sculpt finer",
        "Delta V16 fresh-eyes walkthrough: five closer maps (and Create's region) read alike. Each now has its own name and a line saying what sets it apart, in its tip and under its Tools tile; the manual's \"Which closer map do I want?\" compares them. Ids and routes are unchanged."),
    "create-segment:region": (
        "A region", "Region world",
        "Delta V16 fresh-eyes walkthrough: five closer maps (and Create's region) read alike. Each now has its own name and a line saying what sets it apart, in its tip and under its Tools tile; the manual's \"Which closer map do I want?\" compares them. Ids and routes are unchanged."),
    "data-create-choice:region": (
        "A region of my own", "A region as its own world",
        "Delta V16 fresh-eyes walkthrough: five closer maps (and Create's region) read alike. Each now has its own name and a line saying what sets it apart, in its tip and under its Tools tile; the manual's \"Which closer map do I want?\" compares them. Ids and routes are unchanged."),
    "tab:region-project": (
        "Regional project", "Working maps",
        "Delta V16 fresh-eyes walkthrough: five closer maps (and Create's region) read alike. Each now has its own name and a line saying what sets it apart, in its tip and under its Tools tile; the manual's \"Which closer map do I want?\" compares them. Ids and routes are unchanged."),
    "sculpt-tool:weather": (
        "Weather", "Wear",
        "Delta V16 fresh-eyes walkthrough: the Sculptor's weathering brush "
        "and the Tools menu's weather year were both \"Weather\". The brush "
        "keeps data-tool=\"weather\" and key E; \"weathering\" still finds "
        "it in the palette. The blank canvas's whole-coast action follows."),
    "btn-focus-map": (
        "Focus map", "Focus",
        "Delta V5: Focus and the World map's Fullscreen were two dock "
        "buttons doing nearly the same thing; Focus now puts the panels away "
        "and takes the map fullscreen, and reads Exit focus while on. The "
        "accessible name stays Focus map."),
    "btn-open-render": (
        "Render", "Render Studio",
        "Delta V7 tester feedback: restore the discoverable Render Studio "
        "name on its entrance. Edit artwork remains a search alias and "
        "the tooltip explains colours and oblique terrain views."),
    "world-tool-group:1": (
        "Change the world", "Inspect",
        "Delta V5 (design audit): the Tools menu is grouped by task -- "
        "Inspect, Geography, Simulation, Artwork -- instead of by "
        "consequence; what each tool changes is now said by the tool."),
    "world-tool-group:2": (
        "Look closer", "Geography",
        "Delta V5 (design audit): see world-tool-group:1."),
    "world-tool-group:3": (
        "Simulate, check and draw", "Simulation",
        "Delta V5 (design audit): see world-tool-group:1; drawing moved to "
        "its own group, Artwork."),
    "heightfield-drop": (
        "Choose an image, GeoTIFF, terrain grid, GeoJSON, shapefile, Azgaar "
        ".json, STL or OBJ — or drop one here", "Choose a map file",
        "Delta V5 (cut the explanations): the Import door's button wrapped "
        "onto two lines listing formats; the list is its hover now. No text "
        "cut off (2026-10-02): no trailing ellipsis, which read as cut."),
    "btn-import-mosaic": (
        "Combine several map files…", "Combine several files",
        "Delta V5 (cut the explanations): a quiet link under the Import "
        "door's one action, short enough to sit beside Resume tracing; "
        "without the trailing ellipsis, which read as cut off."),
    "data-open-tracing-drafts": (
        "Resume tracing or load a draft file", "Resume tracing",
        "Delta V5 (cut the explanations): the dialog it opens offers both; "
        "the link only has to name the common one, with no trailing "
        "ellipsis (it read as cut off)."),
    "btn-dl-vector-map": (
        "Vector map…", "Vector map",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "btn-dl-atlas-pdf": (
        "Bound atlas…", "Bound atlas",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "btn-dl-hexcrawl": (
        "Hexcrawl or hex map…", "Hexcrawl or hex map",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "btn-dl-print-stl": (
        "Printable terrain or globe…", "Printable terrain or globe",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "chronicle-context-run": (
        "Run history…", "Run history",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "data-theme-action:import": (
        "Import…", "Import",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "data-theme-picker-system": (
        "System picker…", "System picker",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "data-settings-layout:open": (
        "Open Layout…", "Open Layout",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "btn-paint-clear": (
        "Clear this layer's painting…", "Clear this layer's painting",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "manuscript-link-edit": (
        "Link…", "Link",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "manuscript-replace-book": (
        "Replace in whole book…", "Replace in whole book",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "import-names-add": (
        "Add a missed name…", "Add a missed name",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "manuscript-export": (
        "Export book…", "Export book",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "manuscript-figure": (
        "Insert map…", "Insert map",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "manuscript-history": (
        "Earlier copies…", "Earlier copies",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "region-preset": (
        "Choose on map…", "Choose on map",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "render-showcase-focus": (
        "Choose the main area…", "Choose the main area",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "render-scene-canvas:custom": (
        "Other proportions…", "Other proportions",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "lore-merge-all": (
        "Merge every exact match…", "Merge every exact match",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "lore-import-bring": (
        "Import lore…", "Import lore",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "codex-describe-all": (
        "Describe every realm…", "Describe every realm",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "codex-give-to": (
        "Give to another ${escapeHtml(kind)}…", "Give to another {kind}",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "import-read-names": (
        "Read the names on this map…", "Read the names on this map",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "btn-region-lens:armed": (
        "Choose centre…", "Area preview",
        "YT13 (77bd43b35): armed, the button keeps the tool's name (Area "
        "preview, or Zoom to a spot on a continent or region map); its "
        "pressed state, the Tools trigger and the map's hint line (Click the "
        "map to preview an area) say it is waiting for a click."),
    "btn-climate-explain:armed": (
        "Choose climate cell…", "Choose climate cell",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "btn-add-hotspot:armed": (
        "Choose its place…", "Choose its place",
        "No text cut off (user, 2026-10-02): a trailing ellipsis on a label "
        "read as words that had been cut off; the label opens the same "
        "dialog without it."),
    "brief-wetness:arid": (
        "Arid — deserts common", "Arid",
        "No text cut off (user, 2026-10-02): the chosen option was wider "
        "than its select and showed cut off; the part after the dash "
        "explained the obvious."),
    "brief-wetness:varied": (
        "Varied — Earth-like", "Earth-like",
        "No text cut off (user, 2026-10-02): the chosen option was wider "
        "than its select and showed cut off; the part after the dash "
        "explained the obvious."),
    "brief-wetness:lush": (
        "Lush — few deserts", "Lush",
        "No text cut off (user, 2026-10-02): the chosen option was wider "
        "than its select and showed cut off; the part after the dash "
        "explained the obvious."),
    "brief-rivers:few": (
        "A few dominant rivers", "A few dominant",
        "No text cut off (user, 2026-10-02): the chosen option was wider "
        "than its select and showed cut off; the part after the dash "
        "explained the obvious."),
    "brief-forests:natural": (
        "As the climate grows them", "As climate allows",
        "No text cut off (user, 2026-10-02): the chosen option was wider "
        "than its select and showed cut off; the part after the dash "
        "explained the obvious."),
    "history-tectonic-tempo:gentle": (
        "Gentle · slower drift", "Gentle",
        "No text cut off (user, 2026-10-02): the chosen option was wider "
        "than its select and showed cut off; the part after the dash "
        "explained the obvious."),
    "history-tectonic-tempo:measured": (
        "Measured · Earthlike", "Earthlike",
        "No text cut off (user, 2026-10-02): the chosen option was wider "
        "than its select and showed cut off; the part after the dash "
        "explained the obvious."),
    "history-tectonic-tempo:restless": (
        "Restless · faster change", "Restless",
        "No text cut off (user, 2026-10-02): the chosen option was wider "
        "than its select and showed cut off; the part after the dash "
        "explained the obvious."),
    "name-meaning-title": (
        "A name that means…", "A new name",
        "No text cut off (user, 2026-10-02): a title trailing off into an "
        "ellipsis read as cut off; the eyebrow already says Name by meaning."),
    "chronicle-initialize": (
        "Initialize from Lore timeline", "Begin from the world’s history",
        "1.0 polish 5A (19 November 2026): a new world's Chronicle opens on the "
        "history drafted from its lore, kept with Keep this history; this button "
        "is offered only on an empty Chronicle, in plain words instead of jargon."),
    "chronicle-empty-initialize": (
        "Initialize from Lore", "Begin from the world’s history",
        "1.0 polish 5A (19 November 2026): plain words for beginning from the "
        "lore's history, shown only when the lore has one to begin from."),
    "chronicle-empty-add-era": (
        "Add first authored era", "Write the first era",
        "1.0 polish 5A (19 November 2026): the Chronicle's first page offers its "
        "three beginnings in plain words."),
    "chronicle-sync": (
        "Refresh Lore events", "Bring in lore events",
        "UF4 (8 December 2026): History and Chronicle share edits immediately. "
        "This action imports additional events from the world’s lore."),
    "collection-discover": (
        "Discover a world: use a fresh random seed and receive one collectible edition draw.",
        "Surprise me: build from a new random seed instead, and add its card to your collection.",
        "1.0 round 2, item 50, and round 3, item 58 (19 November 2026): the Build "
        "step's checkbox describes replacing the chosen seed and adding the "
        "resulting card to the collection."),
    "chronicle-cumulative": (
        "Persistent consequences", "Show lasting events from earlier eras",
        "1.0 round 2, item 52 (19 November 2026): the Chronicle switch says what "
        "it shows rather than naming the model's persistent-consequence flag."),
    "btn-regions": (
        "Regions", "Names and boundaries",
        "UI audit 1.9 (26 November 2026): Regions named three things on the World "
        "map; the Geography tool says it edits them, beside Text and symbols' "
        "Region names."),
    "map-names-regions": (
        "Regions", "Region names",
        "UI audit 1.9 (26 November 2026): the lettering switch shows the regions' "
        "names, and no longer shares its word with the Geography tool."),
    "btn-turn-world": (
        "Turn world", "Turn view",
        "UI audit 1.3 (26 November 2026): the drag turns the view for a look and "
        "Fit puts it back; Map appearance's Central meridian is the saved cut "
        "that pictures and exports use. Two different things, now named so."),
}

# D-06: the saved-world GET registry delegates to map, climate, manuscript and
# reference read modules. Parsing, route identities, response shapes and side
# effects are preserved; callers import each helper from its owning module.
# D-06 jobs: generation, update and atlas runners keep the same JobLaunch
# specifications, status semantics and route identities under explicit owners.
# D-06 dynamic maps: catalogue controls, painters and resampling now have
# explicit owners. View IDs, schema, parameter defaults and rendering stay
# unchanged; cache source hashing automatically includes the new modules.
# D-06 refinement: parent reads/publication stay in the coordinator; calculation
# and drawing owners preserve all thresholds, field contracts and HTTP reads.
# D-06 geosites: family calculations, declarations and names have explicit
# owners; assembled records, filters, source fields and transport stay the same.
# D-06 Travel: inputs, physical routing, settings and narrative readings have
# explicit owners; journey replies and dated-state reuse stay unchanged.
# D-06 canvas: numerical and per-editor UI owners load before the composition
# root. Public exports, DOM/ARIA contracts and the import handoff stay unchanged;
# the history module now owns the persisted draft key.
# D-06 app: workspace composition receives explicit per-app services and
# callbacks; initial state/DOM collection and boot handlers have separate owners.
# Public entry points, editor bridge, request routes and DOM contracts are unchanged.

# D-01 passive refresh: unopened lab-status queries remain synchronous false,
# and empty region refresh does not request World tools. Initialized controllers
# retain their real status/render methods; public DOM/API/bridge contracts stay unchanged.

# B-01 integration: compact World instruments use the shared bounded absolute
# sheet, above the planet panel and below open HUD menus. Canon authoring and
# data-view rules belong to the components cascade layer. Map detail waits for
# the current raster to settle before swapping a ready preload; cancellation
# releases both waiting listeners. DOM identities and API payloads are unchanged.
# B-01 follow-up: enlarged Weather keeps its fixed-window presentation. Canvas
# history-clear subscriptions follow initialization/disposal and app-scope Clear;
# deleting one world's history cannot clear an unrelated blank-canvas draft.
# B-01 contrast: busy regions retain normal text opacity, including reduced
# motion; ARIA busy states, progress cursors, spinners and activity bar remain.
# B-01 isometric: releasing the sticky canvas height budget is workspace layout,
# so its two overrides share the workspaces layer with the base scene column.
# B-01 replacement: automatic map drawing pauses while a kept world changes
# Library identity, resumes only after the restored world opens, and releases
# even after failure. Nested pauses and disposal cannot leave duplicate redraws.
# B-01 tile freshness: version 3 follows canonical summary content and renderer
# identity. Canon edits pause drawing until the new catalog is ready, while
# a world switch cannot send the old world's atlas-label redraw to the new one.
# B-01 final integration: canon trees use themed surface/focus colours. Trees,
# flags and saved-data views use shared spacing and the 620px compact breakpoint;
# disclosure homes, DOM identities and API payloads remain unchanged.
# B-01 Compendium: text inputs in the floating canon editor occupy their own
# row so adjacent Suggest/Save actions cannot compress names on laptops. The
# existing editor disclosure remains their home; Charts is the 23rd nav route.
# B-01 Chronicle: Escape from dated event views resolves the selected event ID
# within that view. Primary read-list and dated-view controls keep the same
# semantic action and payload; return focus stays with the actual opener.

# B-01 writing restoration: revisiting the loaded workspace does not advance
# the chapter request sequence. Split position and active pane restore through
# the existing saved preferences; DOM identities and API payloads are unchanged.

# B-01 whole labels: the starting-crust button reads Preparing outline while
# loading; its separate live status retains progress detail. DOM/API unchanged.

# B-01 raster readiness: resolution refresh can precede the map catalogue.
# Tile copy requires a real view and drawing; the existing unavailable-copy
# state covers that interval. DOM identities and API payloads are unchanged.

# A-02 rebuild freshness: version 4 signatures share canonical summary identity
# and exclude derived style receipts, map-frame measurements and atlas bookkeeping.
# Explicit simulation inputs override exclusions. Recorded signatures retain their
# original version semantics; public draft/identity/reference payloads are unchanged.

# B-01 rebuild replacement: the existing editor bridge owns drawing pause/reload.
# Immediate and queued in-place handovers cancel old tiles before the file swap
# and resume after the new catalogue loads; queued polling survives disclosure
# closure and releases its pause on completion, failure or a world switch.
# Existing draft actions, DOM homes and HTTP payloads remain unchanged.

# B-01 reload recovery: the runner cancels its pending status GET on navigation
# or disposal while the backend job remains durable. Blocked navigation retries
# with a fresh signal; genuine connection failures retain their retry message.
# Existing job controls, identities and HTTP payloads remain unchanged.

# B-01 pending artwork: the shared drawing badge reads saving changes without
# a trailing ellipsis. Its separate live save status keeps progress detail.
# Existing scope sources, controls and DOM homes are unchanged.

# B-01 rebuild review: the dynamic Realms rebuild cost/consequence opts out of
# explanation folding, like other cost readouts. Its existing form home stays
# unchanged; the actual folding regression verifies shipped generated markup.

# B-01 ordinary rebuilds: the existing editor bridge exposes holdWorldDrawing
# for Realms/roads/founding/Sculptor mutation POSTs. The runner owns independent
# holds until a fresh catalogue loads, including reload recovery. Building state
# lasts through the handover; derived atlas/PDF/artwork jobs keep drawing usable.
# Terminal failure/cancellation, disposal or a world switch releases the holds.
# Existing controls, public HTTP payloads and numerical inputs remain unchanged.

# Regions from an imported or drawn map (V13): Import/Draw's placement page offers
# "A region at its true size" with its size and latitude; the Candidates step
# shows a region's versions (detail, count, Find versions, Build this region,
# web/region-import.js) in place of whole-planet cards. The region-world
# candidates and build routes take the confirmed map, a drawing digest and a
# version; their other payloads are unchanged.

# One map shell, round two (V16): Render Studio on a continent, region or disc
# map draws that map's own sheet in the Large map panel. One read-only route is
# added: POST /large-map/preview draws the export's choices 1,024 pixels long as
# a PNG and writes nothing. The export's body may name a map look (style) for
# the picture alone and a disc's round sheet (round); its other payloads are
# unchanged.

# Paper globe gores (1.0.2): Export › Vector and print gains #btn-dl-globe-gores,
# which opens #globe-gores-modal (a modal like the polyhedral map's: its
# controls take the export mode's home). Two read-only routes are added:
# GET /export/globe-gores writes 12 or 24 polyconic gores with glue tabs, cut
# and fold lines as a PDF or SVG (world/globe_gores.py), and GET
# /export/globe-gores/plan answers the finished globe's diameter and sheet
# count for the paper chosen. Nothing is renamed or removed.

# Schematic network map (1.0.2): Export › Vector and print gains
# #btn-dl-schematic-map, which opens #schematic-map-modal (a modal like the
# paper globe gores': its controls take the export mode's home). Two
# read-only routes are added: GET /export/schematic-map writes the world's
# roads, railways and sea lanes (or the trade they carry, or the ley lines)
# as an octilinear transit diagram in SVG or PDF (world/schematic_map.py),
# and GET /export/schematic-map/plan answers its station, interchange and
# line counts and the landmasses the Area list offers. Nothing is renamed or
# removed.

# Canals and dams (1.0.2): the Sculptor's Road tool Kind list gains a
# Waterworks group (Canal, Dam), kept as drawn routes are (domain settlement,
# action draw, feature_type canal or dam). One read-only route is added:
# GET /api/worlds/{id}/waterworks answers what the last build made of each
# canal (the sea lanes through it, the distance it saves) and each dam (its
# reservoir, the places under the water, the river's monthly flow below it)
# from canals.json and dams.json (world/canals.py, world/dams.py). Nothing is
# renamed or removed.

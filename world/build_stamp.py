"""Which CartoVox build made a world, and whether this one rebuilds it alike.

A rebuild -- every Sculptor apply, every Edit map change, every settings
rebuild -- does not start from the saved ground. It re-simulates the planet
from the world's seed and settings and replays the author's saved edits onto
what comes out (world/override.py). Rebuilt by the generator that made it, a
world gets its own ground back. Rebuilt by one that places land differently,
the same seed makes different continents and the edits land on those: Delta
V3's high-latitude change (tectonics ``ease_latitude``) sank about a quarter
of a Delta V2 world's land that way, with nothing on screen saying why.

So every world records the build that last finished it -- ``made_with`` in
``world_config.json``, written by :func:`world.config.write_world_config`
on every new world and every rebuild -- and the app says so, before an edit
is applied, when the running generator differs.

The stamp is provenance, not configuration: ``load_saved_config`` skips it,
and the stage checkpoints key on the configuration's fields (and on the code
in their own fingerprint; an installed build's saved ground on the ground's
epoch, :func:`ground_epoch`), so writing it invalidates nothing.
"""
from __future__ import annotations

import os
from typing import Any, Callable, Dict, Mapping, Optional

from .ui_text import Text

#: The generation of the physical and ecological generator. Bump it whenever
#: the same seed and settings stop producing the same ground, climate or
#: ecological interpretation -- a
#: change to plates, erosion, ice, climate or water that moves land, coast,
#: height, rain or temperature for an unchanged world. Changes that only
#: touch names, lore, settlements, drawing or exports do not bump it.
#:
#: Worlds saved before builds stamped themselves carry no epoch at all, which
#: reads as "made by an earlier generator" -- so no value here can ever match
#: one of them.
#:
#: 1 -- Delta V4 (0.9.5), the first build to stamp its worlds.
#: 2 -- Delta V5 (0.9.6): interior basins (and shaped Sculptor brushes) are
#:      laid out in true ground distances, so a basin near a pole keeps its
#:      ellipse instead of bending along its parallel; every basin moves a
#:      little, polar ones a lot.
#: 3 -- Delta V7: finished-terrain climate reconciliation and numeric import
#:      source-datum normalization change the physical generation contract.
#: 4 -- Delta V7: automatic escape cuts remain descending through lower
#:      pockets and later fills cannot close an accepted escape.
#: 5 -- Delta V7: bounded alternate escapes can repair obstructions where the
#:      original flood-parent route fails, while preserving accepted paths.
#: 6 -- Delta V7: remaining depressions enter the basin water budget even if
#:      their ground had been eligible for a repair that was not completed.
#: 7 -- Delta V7: ground-driven processes use delivered terrain slopes instead
#:      of imaginary filled routing-potential slopes.
#: 8 -- Delta V7: erosion catchments follow actual ground to true pits, without
#:      filled-surface escapes. The Erosion Lab uses the same routing basis.
#: 9 -- Delta V7: lake direct inputs use rain and shared modeled snowmelt on
#:      their actual water footprint, instead of unpartitioned basin-mean rain.
#: 10 -- Delta V7: lakes settle hollow by hollow (fill, spill, merge) and dry
#:       land routes on actual ground; no 1 cm minimum pools or uphill rivers.
#: 11 -- Delta V7: moisture advection and mixing conserve spherical column
#:       amounts locally, including source tracers and rainfall smoothing.
#: 12 -- Delta V8: placed desert and dry climates aim under Köppen's dryness
#:       line where they lie and are pulled toward it in ratio, so a desert
#:       on a cool or wet continent is a desert; a placed desert never adds
#:       rain. Worlds without one are unchanged.
#: 13 -- Delta V9: open grassland climates distinguish prairie and montane
#:       hosts, and broad seasonal river/delta plains distinguish flooded
#:       grassland potential. Ecology and settlement suitability may change.
#: 14 -- Delta V9: sealed built ground supplies liquid to existing drain/culvert
#:       routes with no infiltration; its native hollows stay dry. Rebuilding
#:       built worlds may change downstream water, ecology and settlements.
#: 15 -- Delta V9: language families follow the land: each shore or far-apart
#:       region with people grows its own (two to six by default), a
#:       continent with no founding hearth speaks its own tongue, and the
#:       peoples' names there change on a rebuild that does not keep them.
#: 22 -- Delta V9: water the world ocean does not reach and smaller than an
#:       inland sea is land holding a lake (world/sea_basins.py), so it has
#:       no ocean tide; enclosed inland seas tide by their own span.
GENERATOR_EPOCH = 258

#: The key in ``world_config.json`` that holds the stamp.
STAMP_FIELD = "made_with"

#: What the generator changed, in the author's words, keyed by the epoch a
#: world must be older than to lack it. Updating a world to this build
#: (world/version_update.py) lists the rows its stamp is older than, so an
#: author reads what may move before pressing the button. A world without a
#: stamp counts as epoch 0: it was made before Delta V4, and its rows start
#: at Delta V3, the oldest change still worth naming.
#:
#: Bump GENERATOR_EPOCH and add a row here together; a change that leaves the
#: World map's ground as it was also joins :data:`GROUND_KEEPING_EPOCHS`.
GENERATOR_CHANGES = (
    (1, "Delta V3",
     "Continents sit nearer the poles and polar summers are warmer, "
     "so coastlines move."),
    (2, "Delta V5",
     "Inland basins keep their true shape, so lowlands near the poles "
     "can change noticeably."),
    (3, "Delta V7",
     "Climate uses finished terrain. Numeric imports use their source waterline; "
     "legacy nonzero-datum saves need authored-terrain migration before rebuilding."),
    (4, "Delta V7",
     "Automatic drainage cuts stay descending through lower pockets and remain open; "
     "local terrain and its reconciled climate may change."),
    (5, "Delta V7",
     "Drainage can use bounded alternate escapes when the first route fails; "
     "local ground and reconciled climate may change."),
    (6, "Delta V7",
     "Unrepaired depressions retain basin water budgets; local lakes, rivers, "
     "erosion and their downstream ecology or settlements may change."),
    (7, "Delta V7",
     "Ground slopes drive erosion, infiltration, wetlands, geology and settlement placement; "
     "rebuilding may change local terrain, water and ecology."),
    (8, "Delta V7",
     "Erosion catchments follow actual ground to pits; rebuilding may change valleys, floodplains, ecology and settlement placement."),
    (9, "Delta V7",
     "Lakes receive rain and modeled snowmelt over their actual water footprint; rebuilding may change lakes, downstream rivers and ecology."),
    (10, "Delta V7",
     "Lakes settle hollow by hollow and rivers run downhill; rebuilding may remove tiny lakes and move rivers and ecology."),
    (11, "Delta V7",
     "Moisture transport conserves column amounts locally; rebuilding may change rainfall, lakes, rivers, biomes and settlement placement."),
    (12, "Delta V8",
     "Placed deserts and dry country come out drier on cool continents; rebuilding may change rainfall, rivers and biomes there."),
    (13, "Delta V9",
     "Open grasslands distinguish tall and short prairie, montane grassland and seasonal flooded-grassland potential; rebuilding may change ecology and settlement suitability."),
    (14, "Delta V9",
     "Built ground drains its rain and melt; hollows mostly under it stay dry. "
     "Rebuilding may change rivers and lakes downstream."),
    (15, "Delta V9",
     "Language families follow the land, so a far continent speaks its own; "
     "rebuilding may change which family names its places."),
    (16, "Delta V9",
     "Inland basins sit where the candidate card put them, so rebuilding may "
     "move gulfs and inland seas."),
    (17, "Delta V9",
     "Placed cold countries freeze their winters even near the equator, and "
     "never warm colder ground."),
    (18, "Delta V9",
     "Distances to coasts, boundaries and water are now exact, so rebuilt "
     "worlds differ in local detail."),
    (19, "Delta V9",
     "Built ground loses a tenth of its rain to evaporation and leaks; rivers "
     "pass under towns in culverts."),
    (20, "Delta V9",
     "Twin Hemispheres keeps each continent's arms shorter, so its two great "
     "lands no longer weld or sprawl."),
    (21, "Delta V9",
     "Drainage area follows the river channels and lakes, so catchments add "
     "up; towns, soils and names shift."),
    (22, "Delta V9",
     "Small enclosed waters become lakes without ocean tides, and inland seas "
     "tide on their own; rebuilding may change nearby coasts."),
    (23, "Delta V9",
     "Big rivers build deltas out into the sea, sized by their load and "
     "shelf, with routed distributaries."),
    (24, "Delta V9",
     "Deep Time collisions push crust sideways as far as the collision front "
     "is wide, up to fifteen degrees."),
    (25, "Delta V9",
     "Oases, springs and flooding rivers water fields; towns favour water "
     "they can draw on all year."),
    (26, "Delta V9",
     "Ice age worlds are a glacial maximum: lower seas, wider ice sheets, "
     "polar-amplified cold, drier steppe."),
    (27, "Delta V9",
     "Cold, dry open country is cold steppe by Köppen's lines, and small "
     "towns settle at desert oases."),
    (28, "Delta V9",
     "Rain falls within about nine days of evaporating, as on Earth, so more "
     "inland rain comes from land."),
    (29, "Delta V9",
     "Mountain belts no longer stand as plateaus above 5 km; summits stay "
     "high, as on Earth."),
    (30, "Delta V9",
     "Rivers braid where floods, gradient and sediment load demand it; maps "
     "draw their gravel bars."),
    (31, "Delta V9",
     "River discharge and lakes follow the drawn channels; water only grows "
     "downstream except through lake losses."),
    (32, "Delta V9",
     "Placers, waterfalls and town drain reports follow the drawn river "
     "channels instead of the dispersed flow."),
    (33, "Delta V9",
     "Rain by latitude follows Earth: dry subtropical belts under sinking "
     "air, wet storm tracks in the westerlies."),
    (34, "Delta V9",
     "Lake overflow at a delta's head follows the delta's channels; towns "
     "name a river beginning just above them."),
    (35, "Delta V9",
     "Upwelling cools the equatorial cold tongues and eastern-boundary coasts; "
     "the ITCZ peak falls toward Earth's."),
    (36, "Delta V9",
     "Biogeographic realms: wild species keep to realms they reached; farming "
     "spreads within realms first."),
    (37, "Delta V9",
     "Deserts gain wind-driven sand seas with typed, oriented dunes; desert "
     "regions may be renamed as ergs."),
    (38, "Delta V9",
     "Continents gain broad 1–2 km uplands and swells; less land above 2 km, "
     "nearer Earth's height curve."),
    (39, "Delta V9",
     "Deep Time eras are ice ages or greenhouses; worlds kept in an ice age "
     "start glacial."),
    (40, "Delta V9",
     "Surface winds take Earth's speeds: seven-metre trades, stronger winter "
     "westerlies, slower winds over land."),
    (41, "Delta V9",
     "Deep Time plates are driven by a low-degree mantle; plumes come and go, "
     "and their flood basalts reach built worlds."),
    (42, "Delta V9",
     "Rivers leaving coastal lakes can build deltas; lakes sharing a flat "
     "crest settle instead of draining storage."),
    (43, "Delta V9",
     "Lakes upstream trap their rivers' sediment, so deltas below lakes build "
     "smaller or not at all."),
    (44, "Delta V9",
     "Moisture solves stop once the air settles; the final climate starts "
     "from the first pass's air."),
    (45, "Delta V9",
     "Lakes at one level that share a crest settle with their rivers instead "
     "of drawing water from storage."),
    (46, "Delta V9",
     "River lines cut valleys; drawn and imported rivers become editable river "
     "lines."),
    (47, "Delta V9",
     "Ice sheets stand above the ground as Nye domes; the air over them is "
     "measured at their surface."),
    (48, "Delta V9",
     "Deltas take Galloway's form from river, wave and tide sediment flux; "
     "tide-dominated mouths stay open funnels."),
    (49, "Delta V9",
     "Deep Time carbon dioxide settles where silicate weathering balances "
     "volcanic degassing."),
    (50, "Delta V9",
     "Subtropical highs stay near 30°; the sea evaporates into its surface "
     "air; storms mix moisture poleward."),
    (51, "Delta V9",
     "Dune types read from wandering winds' sand roses; sand thickness, dune "
     "heights and coastal dune belts added."),
    (52, "Delta V9",
     "Final rivers are routed from the climate and heights the world saves, so "
     "rebuilding part of a world reproduces them."),
    (53, "Delta V9",
     "Flashy rivers braid more and steady ones less; rivers have sand or "
     "gravel beds."),
    (54, "Delta V9",
     "Soil water carries rain between seasons; summer drought decides "
     "Mediterranean woodland, canopy cover and where peat forms."),
    (55, "Delta V9",
     "Built ground on a delta keeps it; a lake draining into a town runs under "
     "it in a culvert."),
    (56, "Delta V9",
     "Sea ice stops the sea evaporating; storms rain past the subpolar trough; "
     "cold summers evaporate; the ITCZ lags over sea."),
    (57, "Delta V9",
     "Rivers run on the soil-water balance: Earth-like runoff ratios, drier "
     "deserts, spring floods on frozen ground."),
    (58, "Delta V9",
     "Rulers, deposits and places of power draw their own seeds, so a local "
     "rebuild leaves far realms' lore as written."),
    (59, "Delta V9",
     "Placed deserts and dry country are steered in full across their zone; "
     "drawn climate regions ease in over 100 km."),
    (60, "Delta V9",
     "Easterly waves and tropical cyclones rain on the tropical margins; cold "
     "fronts trail into the subtropics."),
    (61, "Delta V9",
     "River reaches are sized by their own flow, not the confluence below; "
     "tributary channels, floodplains, braids and beds change."),
    (62, "Delta V9",
     "River bends are seeded by where each river runs, so a local rebuild "
     "leaves far rivers' drawings as they were."),
    (63, "Delta V10",
     "Guided plates: author's land is continental crust, collisions raise "
     "ranges, continental contacts lean convergent; dry overflowing hollows "
     "keep inflow timing."),
    (64, "Delta V10",
     "Rivers cut their valleys with calibrated, implicit stream power; Deep "
     "Time degassing swings within Earth's range."),
    (65, "Delta V10",
     "Worlds record their ice-sheet area; tributaries meeting above a town "
     "share one culvert record."),
    (66, "Delta V10",
     "Ocean gyres run poleward in western boundary currents; summer subtropical "
     "highs weaken; easterly waves stay outside the ITCZ."),
    (67, "Delta V11",
     "New worlds take their name from their whole recipe, and two worlds never "
     "share a name."),
    (68, "Delta V11",
     "Glaciers that reached the sea cut fjords, so cold mountain coasts come "
     "out notched by deep inlets."),
    (69, "Delta V11",
     "Long sunken basins form where continents slide apart; hollows below sea "
     "level cut off from the ocean are shallower."),
    (70, "Delta V11",
     "Waves now wear coasts into bays between rocky headlands; imported and "
     "drawn coasts stay as drawn."),
    (71, "Delta V11",
     "Big rivers' valleys drown into long sea inlets, and river mouths with "
     "big tides open into wide estuaries."),
    (72, "Delta V11",
     "The sea builds barrier islands and lagoons, sand spits, coral reefs and "
     "atolls; imported and drawn coasts stay as drawn."),
    (73, "Delta V11",
     "A world keeps the mountain ranges and land bridges its candidate card "
     "showed; ranges, coasts and rivers may move."),
    (74, "Delta V11",
     "Tiny islands join a nearby region instead of forming their own; "
     "“metal-rich mountains” in a brief follow colliding plates."),
    (75, "Delta V11",
     "Rivers on an imported map run down to the coast in their own valleys; "
     "river guides add lakes and basins."),
    (76, "Delta V11",
     "Small islands off a nation's coast join it; nations you add get sliders "
     "for strength, sea reach and natural borders."),
    (77, "Delta V11",
     "Worlds with a set number of continents no longer show pale ghost "
     "coastlines out at sea."),
    (78, "Delta V11",
     "Changing a natural region no longer renames other places; every river "
     "with a drowned mouth now has a name."),
    (79, "Delta V11",
     "A desert you place is no longer all sand: its hills and wetter edge "
     "carry steppe and grassland."),
    (80, "Delta V11",
     "The world health report reads river shapes correctly where rivers share "
     "a mouth."),
    (81, "Delta V11",
     "Each natural region's name comes from its own ground, so a changed "
     "region leaves the others' names alone."),
    (82, "Delta V11",
     "Deserts gain oases fed by water from wetter ages, in low ground and "
     "below steep slopes; desert towns gather there."),
    (83, "Delta V11",
     "Mountains beside deep-sea trenches rise only on continents, volcanic "
     "islands at sea; rivers on imported coastlines reach the sea."),
    (84, "Delta V11",
     "Straits, fjords and inlets on an imported coastline map stay water "
     "unless they read as drawn rivers."),
    (85, "Delta V12",
     "Ocean trenches are narrow troughs where one plate dives under another; "
     "trench depth 0 leaves no trenches."),
    (86, "Delta V12",
     "Land evaporates what its soil does, dry ground rains less; tropical "
     "highlands, lowland rainforests and monsoon margins get rain."),
    (87, "Delta V12",
     "Lakes evaporate by air, sun and wind; overflowing humid basins cut their "
     "outlets and drain; dry basins keep closed lakes."),
    (88, "Delta V12",
     "Summer weakens the subtropical highs under the continents' heat lows, "
     "not over the oceans: steadier trades and summer westerlies."),
    (89, "Delta V12",
     "Stalled continental rifts are chains of 60 km half-grabens with "
     "transfer-zone sills; rift lakes shrink to Earth's size."),
    (90, "Delta V12",
     "Story pins and described regions are landmarks unless marked magic; "
     "their words appear once; rebuilds keep pin names."),
    (91, "Delta V12",
     "A whole rebuild keeps each saved settlement unless its ground changed: "
     "a site 5% better is needed to move it."),
    (92, "Delta V12",
     "City plans are drawn at true size, about a kilometre across, with rivers "
     "where the map draws them."),
    (93, "Delta V12",
     "Built islands: no reef, barrier, spit or cay is saved on the sea beside "
     "a built island's wall."),
    (94, "Delta V13",
     "Worlds save which landmass each cell belongs to and each continent's "
     "bounds, ready for continent maps."),
    (95, "Delta V13",
     "Channels and lake overflow courses swing on even ground and flats instead "
     "of following grid lines; drained-lake outlet channels wander."),
    (96, "Delta V13",
     "Rivers on the shore enter the sea directly; drawn rivers end at the coast "
     "and bend through diagonal steps."),
    (97, "Delta V13",
     "Rivers cross lakes the map hides, end in closed lakes it paints, and lose "
     "the cell-by-cell zigzag."),
    (98, "Delta V13",
     "Erosion cuts valleys along the rivers' wandering courses; channels swing "
     "further on shorter bends, so fewer run straight."),
    (99, "Delta V13",
     "Channels swing near the poles and on Sketch worlds; outlet channels across "
     "drained lakes wander; shore overflows enter the sea."),
    (100, "Delta V13",
     "Rivers meander as their slope and size set and bend across open plains; "
     "big lowland rivers wind most."),
    (101, "Delta V13",
     "Interior uplands rise around shallow inland seas too; only the ocean and "
     "deep, large seas edge them with coastal plains."),
    (102, "Delta V13",
     "Strokes painted on continent and region maps keep their full height on the world "
     "map; its erosion leaves them."),
    (103, "Delta V14",
     "Imported coastlines stand on rolling ground everywhere, so rivers wander; "
     "rebuilding imported worlds may change heights, rivers and lakes."),
    (104, "Delta V14",
     "Resource maps add uranium, lithium, rare earths, bauxite, phosphate, diamonds and "
     "offshore oil and gas; towns stay put."),
    (105, "Delta V14",
     "Lithium and rare earths show on the resource map at their richest ground; "
     "phosphate keeps to the coldest coasts."),
    (106, "Delta V14",
     "Described regions' mountains and hills are built by the plates as real ranges; "
     "other ranges stay."),
    (107, "Delta V15",
     "A year's length sets how wide the seasons swing; precession moves the closest "
     "approach to the star."),
    (108, "Delta V15",
     "Tongues stress their names by eight rules, with optional accent marks; Greek-led tongues stress the third-to-last syllable."),
    (109, "Delta V15",
     "A world can be a flat disc with an Edge; a region map keeps its land's biomes on every tile."),
    (110, "Delta V15",
     "Mountain lakes keep to their own ground on continent and region maps; a disc's hub reads cleanly."),
    (111, "Delta V15",
     "Coastal cells share their height correction: no lone pits or towers kilometres tall on region, continent and disc maps."),
    (112, "Delta V15",
     "Finer maps' sea floors stay within 300 m of the deepest world cell around them; dry hollows no longer pit."),
    (113, "Delta V15",
     "Erosion rate now wears hillslopes as well as cutting rivers; worlds with erosion other than 1 build differently."),
    (114, "Delta V15",
     "Eccentric exomoons raise Io-like tidal volcanoes; exomoon tilts follow the orbit's node precession through the precession year."),
    (115, "Delta V15",
     "Lakes that fill to one level and meet across ground at that height are one lake with one outflow."),
    (116, "Delta V15",
     "Moisture rides the lower air's wind, so trades reach deep continental interiors; low winds turn along ranges they cannot climb."),
    (117, "Delta V15",
     "Air sinking off a range dries its lee, and moist air climbing a slope rains on it: rain shadows sharpen."),
    (118, "Delta V15",
     "Air sinking into a range's lee falls from the ridges, not the mean ground: rain shadows behind rugged ranges deepen."),
    (119, "Delta V15",
     "Storms rain harder on windward slopes, and no slope rains more than its air holds."),
    (120, "Delta V16",
     "Rivers crossing a lake the map hides follow the lake and the ground below its outlet."),
    (121, "Delta V16",
     "A moved island takes its rocks, deposits, kept ground, walls and roads with it."),
    (122, "Delta V16",
     "A disc's hub draws like the rest of it: smoothed coasts and ranges, round small lakes and salt flats."),
    (123, "Delta V16",
     "Deep Time on a moon follows its giant host: tidal heat and volcanoes, host light, eclipses, slow day, tilt."),
    (124, "Delta V16",
     "Storm tracks rain out more slowly and their storms reach the poles: wetter high latitudes, a broader storm belt."),
    (125, "Delta V16",
     "Rainforest evaporates at its measured rate, so deep jungle keeps more of its rain for its rivers."),
    (126, "Delta V16",
     "A region map's great rivers lie along the World map's drawn courses."),
    (127, "Delta V16",
     "A stroke inside a region changes only a window round it; ridges are read without the stroke's folds."),
    (128, "Delta V16",
     "Landmasses that circle the world move by a shift; islands moved on region or continent maps keep their own rocks."),
    (129, "Delta V16",
     "Local rebuilds hold the ice calibration and wear ice-worn edits again; redrawn realms keep their province seats."),
    (130, "Delta V16",
     "Continent maps hold the World map's drawn river courses, so their great rivers lie where the World map draws them."),
    (131, "Delta V16",
     "Continent and region rivers cross lowlands and filled hollows down their own floors, not in parallel diagonals."),
    (132, "Delta V16",
     "Ocean gyres feel the weather's gusts: western boundary currents no longer weaken at 30–35°, carrying more warmth poleward."),
    (133, "Delta V16",
     "Summer subtropical highs sink on their eastern flanks and rise on their western: wetter east coasts, drier west coasts."),
    (134, "Delta V16",
     "Towns stand on their river's bank or shore inside their cell; provinces and lore distances follow."),
    (135, "Delta V16",
     "Dune fields run on downwind by Holocene dune speeds until water, plants or rough ground stop them."),
    (136, "Delta V16",
     "A tide-swept mouth with no room for sandbanks stays an estuary instead of building a delta."),
    (137, "Delta V16",
     "River reaches record their own bed grain from their flood stress, fining downstream."),
    (138, "Delta V16",
     "Extra planetarium moons raise the tides of the next build; worlds without them are unchanged."),
    (139, "Delta V16",
     "Lakes that never settled fill the hollows beside their level ground first; every other world is unchanged."),
    (140, "Delta V16",
     "Low plains a metre above the sea rise gently into the ground round them on continents and regions."),
    (141, "Delta V16",
     "A region's finest step routes its own ground and draws small streams from a threshold scaled to its cells."),
    (142, "Delta V16",
     "Flats draining along a sea or lake shore gather to a few outlets on continents, regions and sharpened views."),
    (143, "Delta V16",
     "Streams on continent and region maps wander and join on even slopes instead of running down the grid."),
    (144, "Delta V16",
     "A region's finer maps carry the rivers above them along bends, not straight diagonals."),
    (145, "Delta V16",
     "Low gentle coasts gather their water into a few streams before the sea."),
    (146, "Delta V16",
     "Division levels named in the plural (Kin-lands, Lands) are no longer pluralised twice."),
    (147, "Delta V16",
     "Region finest streams hold ponds or fill the hollows they cross, never cut trenches, and never cross."),
    (148, "Delta V16",
     "Finer continent and region detail draws its own coastline across coarser cells; islands and straits are kept."),
    (149, "Delta V16",
     "Generated lore rounds its approximate figures and names five market goods, counting the rest."),
    (150, "Delta V16",
     "Moved islands carry their dry ground below sea level with them, and can be picked up there."),
    (151, "Delta V16",
     "Region and continent finer steps carve valleys along carried rivers, so fewer trenches cut through ridges."),
    (152, "Delta V16",
     "Drawn river courses: tributaries beside their trunk join where they meet it; three-way confluences are staggered."),
    (153, "Delta V16",
     "Major names are redrawn when they look like a more important one."),
    (154, "Delta V16",
     "Generated vault pages open with Obsidian properties: type, tags, realm, culture, aliases and map location."),
    (155, "Delta V16",
     "Imported maps whose land is one colour read as plain land; smooth greyscale heightmaps are read as heights."),
    (156, "Delta V16",
     "Worlds built from a Deep Time era open their lore with the named supercontinents of their history."),
    (157, "Delta V16",
     "Each high range's summit is named in its tongue after every other name; no other name changes."),
    (158, "Delta V16",
     "Deep Time worlds offer their history's supercontinent names as suggestions for their continents."),
    (159, "Delta V16",
     "Imported parchment maps keep their inked rivers and drawn peaks and forests; summit names join the name registry."),
    (160, "Delta V16",
     "Authored tongues are always spoken; clusters stay sayable; daughter tongues and native loanwords; y and wh said rightly."),
    (161, "Delta V16",
     "Temperature maps centre on freezing; aridity maps are keyed 0 to 2 with the arid line in the middle."),
    (162, "Delta V16",
     "Finer region and continent steps move cell means with their redrawn coast; procedural biomes follow finer ground."),
    (163, "Delta V16",
     "Plates, resources and geological survey recoloured for colour-blind readers; look-alike biome and vegetation swatches told apart."),
    (164, "Delta V16",
     "Towns get populations from their farmland and markets; roads form loops, share their ground, and rank by traffic."),
    (165, "Delta V16",
     "Deep Time worlds inherit their history's ore belts, old-sea limestone and continent names; default generation is unchanged."),
    (166, "Delta V16",
     "Deep Time worlds offer ocean names and measured supercontinent dates; a moon's plumes and tilt follow its drifting orbit."),
    (167, "Delta V16",
     "A moved island set down on a region's finer step stands at its new place instead of sinking."),
    (168, "Delta V16",
     "A moved region island's old site lowers the coarser steps by its own change, never raising them."),
    (169, "Delta V16",
     "Atlas plates set a long town name on two lines instead of dropping it."),
    (170, "Delta V16",
     "Western boundary currents carry their warmth through the gyre's warm layer: warmer Gulf Streams, colder eastern coasts."),
    (171, "Delta V16",
     "Cool-season storms form over warm currents and rain on subtropical east coasts: wet winters and springs at 25–35°."),
    (172, "Delta V16",
     "Deep Time follows each world's own tilt, eccentricity, wobble and tilt swing; tilts past 90° stay turned over."),
    (173, "Delta V16",
     "Planets tilted past 90° wobble the other way: worlds with a set wobble and year move their closest approach."),
    (174, "Delta V16",
     "Described or placed volcanic areas are volcanic ground; only fire or magic words make them Firelands."),
    (175, "Delta V16",
     "Windward slopes rain where the air climbs, held back only by broad descent: wetter coastal ranges in the westerlies."),
    (176, "Delta V16",
     "Formerly glaciated ground still owes its isostatic rebound; Deep Time ocean plates hold their own shares of the ocean."),
    (177, "Delta V16",
     "Soil water settles cell by cell, rock permeability follows continental crust, places of power lose antipodal ghosts."),
    (178, "Delta V16",
     "Ice caps now start where the warmest season stays below 0 °C, Köppen's ice-cap line, on lowlands too."),
    (179, "Delta V16",
     "Worlds tilted past 24.5° share their warmth by their own sunlight: steep tilts no longer freeze over."),
    (180, "Delta V16",
     "Real orbital numbers build real weather: Earth's 1361 W/m² and 102.9° perihelion, and cyclones follow each climate's own warmth."),
    (181, "CartoVox 1.0",
     "Winter fronts reach 400 km past their storms: subtropical seas get more rain, the storm belts a little less."),
    (182, "CartoVox 1.0",
     "Towns grow where roads meet or cross a river, on the World map itself, not only in the city builder."),
    (183, "CartoVox 1.0",
     "The sea's seasons are Earth's: milder sea winters, cooler sea summers, a little more rain at 10-20°."),
    (184, "CartoVox 1.0",
     "Ocean currents follow coasts, and finer rivers keep continuous valley floors and clearer tributary joins."),
    (185, "CartoVox 1.0",
     "Ocean gyres carry heat between water cells and turn offshore before their poleward end."),
    (186, "CartoVox 1.0",
     "Ocean currents retain coast-following flow and offshore separation, with heat transport restored to its measured warm-layer response."),
    (187, "CartoVox 1.0",
     "Lakes and watersheds keep their identities across distant edits; changing kept terrain rebuilds safely from its saved heights."),
    (188, "CartoVox 1.0",
     "Flat worlds: climate solved month by month from their sun, with spinning winds, basin currents and Köppen classes."),
    (189, "CartoVox 1.0",
     "Flat worlds: lakes only where hollows outlast their rivers' mud, rivers with seasons and snowmelt, currents round islands."),
    (190, "CartoVox 1.0",
     "Flat worlds gain soils, rock, mineral resources, forest cover, wild crops and groundwater, measured straight across the sheet."),
    (191, "CartoVox 1.0",
     "Flat worlds gain their peoples: towns, realms, roads, sea lanes, names and lore, kept through rebuilds."),
    (192, "CartoVox 1.0",
     "Flat worlds gain natural regions, wild-life realms and author-drawn peoples; provinces, markets and cultures measured on the sheet."),
    (193, "CartoVox 1.0",
     "Rebuilt regions draw relief from nearby ground, and realm arms gain descriptions in five more languages."),
    (194, "CartoVox 1.0",
     "On wrapping flat worlds, landmasses, roads, sea lanes and realms join across both pairs of edges."),
    (195, "CartoVox 1.0",
     "Rivers flow around paved ground, and storm drains discharge at the surrounding banks."),
    (196, "CartoVox 1.0",
     "Drawn and imported coasts keep their confirmed shape when a picture is resized."),
    (197, "CartoVox 1.0",
     "Winter storms form over the warm currents off the east coasts: the subtropical seas there get much more rain."),
    (198, "CartoVox 1.0",
     "Every wide ocean carries an overturning current: warm water up its western side, colder water back down its eastern side."),
    (199, "CartoVox 1.0",
     "The storm track runs poleward across each ocean: eastern subtropical seas drier, western ones wetter, as on Earth."),
    (200, "CartoVox 1.0",
     "City plans can grow across two riverbanks or climb hillsides in terraces."),
    (201, "CartoVox 1.0",
     "Edits rebuilt locally leave deltas, sandbars and reefs far from the edit as they were, and cut lake outlets once."),
    (202, "CartoVox 1.0",
     "Continental distances and mountain relief now use the same rounding across platforms."),
    (203, "CartoVox 1.0",
     "Market towns keep their halls and high-street plots, and walls follow both riverbanks more closely."),
    (204, "CartoVox 1.0",
     "The drafted history's era notes are written in plain words."),
    (205, "CartoVox 1.0",
     "Edits rebuilt locally work out lakes and erosion in the edited basins alone, so they finish sooner."),
    (206, "CartoVox 1.0",
     "Detailed maps keep river valleys continuous across their edges, and tributaries meet the main river at clearer angles."),
    (207, "CartoVox 1.0",
     "Mountain ranges leave drier valleys in their lee, even where the air climbs a lower ridge."),
    (208, "CartoVox 1.0",
     "Moved islands keep their authored river lines and cuts across the date line."),
    (209, "CartoVox 1.0",
     "Tributaries that meet at a very shallow angle can turn within their existing junction without climbing nearby ground."),
    (210, "CartoVox 1.0",
     "Sculpt can move landmasses that wind around the world several times, including both ends."),
    (211, "CartoVox 1.0",
     "Negative precession years now follow the correct orbital direction, so rebuilding can shift dated seasons, sunlight and climate."),
    (212, "CartoVox 1.0",
     "Deep lowland interiors receive more ocean moisture as the vapour-bearing winds turn a little less across pressure lines."),
    (213, "CartoVox 1.0.2",
     "Continent and region maps hold stamped crater-lake bowls and show tepuis, tower karst, mesas, inselbergs and badlands in their ground."),
    (214, "CartoVox 1.0.2",
     "Continent and region maps carve the world's canyons as gorges and draw World-map stamps at full detail."),
    (215, "CartoVox 1.0.2",
     "Tidally locked worlds get a solved eyeball climate: storm under the star, superrotating jet, night-side ice."),
    (216, "CartoVox 1.1.2",
     "Rings get 50 km rim walls, cold winds draining off them, and wall tops cooling only to the tropopause."),
    (217, "CartoVox 1.1.2",
     "Sheets with cells under a kilometre, such as habitat cylinders, lift rain only over relief that wide, ending row-by-row stripes."),
    (218, "CartoVox 1.1.2",
     "Lakes near a coast no longer carry the sea's tide, so ponds lose their metres of tidal range."),
    (219, "CartoVox 1.1.2",
     "Frozen or boiling planets rain almost nothing, and no temperature falls below absolute zero."),
    (220, "CartoVox 1.1.2",
     "Rivers now run to the shores of the lakes they enter and leave, instead of stopping short."),
    (221, "CartoVox 1.1.2",
     "Lakes that drain straight into a river junction now show their short outflow to it."),
    (222, "CartoVox 1.1.2",
     "Doughnut planets and wrapping flat worlds now join landmasses, seas and regions across their top and bottom edges."),
    (223, "CartoVox 1.1.2",
     "Doughnut planets' tubes take their level, flattened egg shape; spins, gravity, sunlight and maps follow."),
    (224, "CartoVox 1.1.2",
     "Lakes draining into a river partway along now show their short outflow on every map."),
    (225, "CartoVox 1.2",
     "Rivers near the poles now run truly downhill and wander as they do at lower latitudes."),
    (226, "CartoVox 1.2",
     "Real Earth's narrow straits stay open: the Strait of Georgia and Puget Sound are sea, not lakes below sea level."),
    (227, "CartoVox 1.2",
     "Land warms and cools a few weeks behind the sun, so spring is colder than autumn, as on Earth."),
    (228, "CartoVox 1.2",
     "Climate near the poles no longer streaks east–west: rain, heat and moisture spread as far in every direction."),
    (229, "CartoVox 1.2",
     "Edits rebuilt locally near a lake outlet no longer drown a river valley a whole rebuild keeps as land."),
    (230, "CartoVox 1.2",
     "Ice sheets rise smoothly without seams across them, and Observed Earth's ice sheets cover the land surveyed as ice."),
    (231, "CartoVox 1.2",
     "Cold continents get deep winters under their inversions, and frozen bays and enclosed seas no longer warm their shores."),
    (232, "CartoVox 1.2",
     "More of Real Earth's big rivers carry their real names, among them the Congo, Nile, Ob, Lena and Volga."),
    (233, "CartoVox 1.2",
     "Summer heat lows over the subtropical deserts stay shallow, so the Sahara and central Australia lose their invented summer rain."),
    (234, "CartoVox 1.2",
     "River mouths sit where the drawn river ends, and a river running into a lake ends in that lake."),
    (235, "CartoVox 1.2",
     "No towns on ice or never-thawing ground, warm high plains are not alpine, and open oceans are not called straits."),
    (236, "CartoVox 1.2",
     "Seas that never thaw are drawn as ice on the relief and biome maps."),
    (237, "CartoVox 1.2",
     "Real Earth lakes narrower than a map cell stay rivers, ending cell-sized lakes peppering British Columbia."),
    (238, "CartoVox 1.2",
     "A never-thawing sea's edge follows the ocean's warmth, meanders with its eddies and loosens into drift ice."),
    (239, "CartoVox 1.2",
     "Real Earth has no real cities: measured urban areas take the natural land cover around them."),
    (240, "CartoVox 1.2",
     "Lakes: Real Earth's lake country keeps its basins; generated ranges lose cell-sized pits finer than their relief."),
    (241, "CartoVox 1.2",
     "Ocean trenches keep their full depth, and a rebuilt saved world or ground kept as supplied keeps its single-cell peaks."),
    (242, "CartoVox 1.2",
     "Real Earth lakes whose river runs on into a smaller lake hold their water: Dubawnt, Peipsi and Mistassini fill again."),
    (243, "CartoVox 1.3",
     "Rivers on flat valleys and wide floodplains meander, braid and leave oxbows; steep terrain keeps its courses."),
    (244, "CartoVox 1.3",
     "Lowland globe and disc rivers carve and follow wider meandering valleys scaled to the cell; steep ground stays unchanged."),
    (245, "CartoVox 1.3",
     "Lake overflow over a flat saddle drops into the hollow it reaches, not a farther contact of that merged basin."),
    (246, "CartoVox 1.3",
     "Warm ocean overturning enters deep open subpolar seas (Norwegian, Barents), warming windward coasts; Norway stays ice-free to ~70°N, Bergen oceanic."),
    (247, "CartoVox 1.3",
     "Storms occlude deep inland; subtropical plateaus and dry heat lows keep subsiding, inland summers moderate, and Mediterranean climates hold."),
    (248, "CartoVox 1.3",
     "Heated continents and warm tropical oceans draw cross-equatorial monsoon inflow and deep convection; Oman, Arabia and Thar stay dry."),
    (249, "CartoVox 1.3",
     "Deep monsoon convection stays inside the Hadley edge; inland occlusion restores Great Lakes rain without weakening monsoons or deserts."),
    (250, "CartoVox 1.3.1",
     "Faster builds: the first rough climate is solved more briefly, so rivers and coasts may shift slightly."),
    (251, "CartoVox 1.3.1",
     "Large worlds move moisture on a smaller grid. Rain follows detailed terrain. Rivers and lakes may shift."),
    (252, "CartoVox 1.3.1",
     "Faster builds: lake and river passes run compiled; maps are unchanged, canopy differs only in its last digit."),
    (253, "CartoVox 1.3.1",
     "The climate settles faster by measuring one repeating storm cycle. Rain, rivers and lakes may shift slightly."),
    (254, "CartoVox 1.3.1",
     "Imported height files without depths get a sea floor, and imported towns that share a cell are all founded."),
    (255, "CartoVox 1.3.1",
     "Imported maps keep every river and lake you drew, and their mountains stay whole."),
    (256, "CartoVox 1.3.1",
     "On region maps, bogs follow the ground and tundra grows no trees; Real Earth's regions keep only Earth's own lakes."),
    (258, "CartoVox 1.3.1",
     "Rectangles and shapes described on a new world are sized by its own planet; regions you described before keep their size."),
)

#: The epochs whose change left the World map's ground as it was: its
#: terrain, climate, ice, water, biomes, resources, natural regions and
#: aquifers, everything the saved ground (``terrain.ckpt``,
#: world/stage_checkpoint.py) holds. Changes to continent and region maps,
#: towns, names and lore belong here. When in doubt, leave an epoch out: an
#: installed build reads saved ground another build made only when no epoch
#: outside this set lies between them (:func:`ground_epoch`), so an update
#: keeps a world's local rebuilds unless it changed how the ground is made.
GROUND_KEEPING_EPOCHS = frozenset({
    126, 130, 131,  # continent and region rivers
    134,  # town sites inside their cells
    140, 141, 142, 143, 144, 145, 147, 148,  # continent and region water and coasts
    146, 149,  # division names, lore figures
    151,  # region and continent finer-step valleys
    153, 154,  # look-alike names, vault properties
    156,  # Deep Time worlds' lore
    157,  # summit names
    158,  # Deep Time continent name suggestions
    160,  # tongues: authored tongues spoken, sayable clusters, daughters
    161,  # temperature and aridity plate keys
    162,  # finer region and continent coasts move cell means
    163,  # colour-blind-safe class colours
    164,  # town populations and road network
    166,  # Deep Time names and moon history
    167, 168,  # region island moves
    169,  # two-line town names on plates
    172,  # Deep Time follows the world's own orbit
    173,  # turned-over planets wobble the other way (orbit only)
    182,  # towns grow at their crossroads
    194,  # flat-world torus networks and realms
    200,  # city sheets and their street plans
    201,  # local rebuilds keep the far coast, one outlet pass (whole rebuilds unchanged)
    203,  # interactive city markets and riverside walls
    205,  # local rebuilds settle and wear the edited basins on a crop (whole rebuilds unchanged)
    206,  # river drawings and valley floors on finer maps leave the whole-world ground unchanged
    209,  # river course artwork keeps the whole-world terrain and drainage inputs
    213,  # continent and region landform relief, held stamp bowls
    214,  # continent and region canyons, World-map stamps at full detail
    229,  # local rebuilds drown before the second outlet pass (whole rebuilds unchanged)
    232,  # Real Earth river names by basin
    234,  # river mouths where the drawn line ends (summary only)
    251,  # compiled hydrology planes (canopy's last float bit only)
    256,  # region maps' bogs, and Real Earth regions' lakes
    258,  # described regions say their planet; one without it builds as before
})


def ground_epoch(epoch: Optional[int] = None) -> int:
    """The newest epoch up to ``epoch`` (this build's) that changed the World map's ground."""
    epoch = GENERATOR_EPOCH if epoch is None else epoch
    return max((since for since in range(1, int(epoch) + 1)
                if since not in GROUND_KEEPING_EPOCHS), default=0)


#: The generation of everything an installed build makes from a simulated
#: world and keeps between rebuilds: the peoples, towns, names, lore, river
#: courses, sea lanes and the published maps and plates
#: (world/stage_checkpoint.py ``_story_code_fingerprint``). Every update
#: changed the executable whose bytes keyed them, so the first rename after
#: each update ran civilisation again and every name draft, river course
#: and sea lane was made afresh. An installed build keys them on this
#: instead, beside :data:`GENERATOR_EPOCH` and the release line.
#:
#: Bump it in a patch release whose change makes the same simulated world
#: come out with other peoples, names, lore, river or sea-lane drawings or
#: published products. It does not need a bump when GENERATOR_EPOCH moves
#: (every generator epoch counts as a story change) or in a new release line
#: (1.3 -> 1.4: each counts as a story change too). A forgotten bump in a
#: patch keeps last patch's derived story until the next whole rebuild.
STORY_EPOCH = 1


def release_line(version: Optional[str] = None) -> str:
    """The app's release line, ``"1.3"`` for 1.3, 1.3.1 and 1.3.12.

    Cache keys of an installed build hold the line, not the version: a patch
    keeps them unless it bumps the epoch that covers them, a new line never
    does. A version that is not dotted numbers (a source checkout's) is its
    own line."""
    if version is None:
        import world
        version = str(world.__version__)
    parts = str(version).split(".")
    if len(parts) >= 2 and all(part.isdigit() for part in parts[:2]):
        return ".".join(parts[:2])
    return str(version)


def story_epoch() -> str:
    """The story's identity for an installed build's derived caches: this
    build's generator epoch, its story epoch and its release line."""
    return f"{GENERATOR_EPOCH}.{STORY_EPOCH}@{release_line()}"


def epoch_of(saved_config: Any) -> int:
    """The generator epoch a saved config was made with; 0 when unstamped."""
    stamp = read_stamp(saved_config)
    return 0 if stamp is None else int(stamp["generator_epoch"])


def made_with_label(saved_config: Any) -> str:
    """The build that made a world, as the Library names it."""
    stamp = read_stamp(saved_config)
    if stamp is None:
        return "an earlier build"
    return stamp["release"] or stamp["app_version"] or "an earlier build"


def needs_update(saved_config: Any) -> bool:
    """Whether this build's generator is newer than the one that made it.

    Only an older (or missing) stamp qualifies: a world made by a later
    build would go backwards, and one made by this generator would come out
    the same.
    """
    return epoch_of(saved_config) < GENERATOR_EPOCH


def _shape(saved: Mapping[str, Any]) -> str:
    return str(saved.get("world_shape") or "globe")


def _edge(saved: Mapping[str, Any]) -> str:
    return str(saved.get("flat_edge") or "sea") if _shape(saved) == "flat" else ""


#: Epochs whose change reaches only one kind of world, with the test a saved
#: config must pass for its update plan to list it: an invented globe was
#: told "Real Earth's narrow straits stay open" (QA116S). An epoch not named
#: here is listed for every world.
CHANGE_KINDS: Dict[int, Callable[[Mapping[str, Any]], bool]] = {
    122: lambda saved: _shape(saved) == "disc",
    **{epoch: (lambda saved: _shape(saved) == "flat") for epoch in (188, 189, 190, 191, 192)},
    194: lambda saved: _edge(saved) in ("wrap", "torus"),
    216: lambda saved: _edge(saved) == "ring",
    222: lambda saved: _edge(saved) in ("wrap", "torus"),
    223: lambda saved: _edge(saved) == "torus",
    226: lambda saved: bool(saved.get("real_earth")),
    232: lambda saved: saved.get("real_earth") == "named",
    237: lambda saved: bool(saved.get("real_earth")),
    242: lambda saved: bool(saved.get("real_earth")),
    239: lambda saved: saved.get("real_earth") == "observed",
}


#: Epochs whose note names one kind of world beside what every world gets:
#: the test a saved config must pass for the whole note, and the part every
#: other world is told. A 229 invented world's plan read "Observed Earth's
#: ice sheets cover the land surveyed as ice" (QA116S).
CHANGE_TEXT_ELSEWHERE: Dict[int, tuple] = {
    230: (lambda saved: saved.get("real_earth") == "observed",
          "Ice sheets rise smoothly without seams across them."),
    240: (lambda saved: bool(saved.get("real_earth")),
          "Lakes: mountain ranges lose cell-sized pits finer than their relief."),
    256: (lambda saved: bool(saved.get("real_earth")),
          "On region maps, bogs follow the ground and tundra grows no trees."),
}


def changes_since(saved_config: Any) -> list:
    """The generator changes a world made with ``saved_config`` lacks:
    those since its epoch, less the ones for another kind of world, each
    said as it applies to this one."""
    epoch = epoch_of(saved_config)
    saved = saved_config if isinstance(saved_config, Mapping) else {}

    def said(since, text):
        applies, elsewhere = CHANGE_TEXT_ELSEWHERE.get(since, (None, text))
        return text if applies is None or applies(saved) else elsewhere

    return [{"release": release, "text": said(since, text)}
            for since, release, text in GENERATOR_CHANGES
            if since > epoch and since <= GENERATOR_EPOCH
            and CHANGE_KINDS.get(since, lambda _saved: True)(saved)]


def _identity() -> tuple[str, str]:
    try:
        from desktop.version import APP_VERSION, RELEASE_NAME
    except ImportError:  # a world package used on its own
        return "source checkout", "this build"
    return str(APP_VERSION), str(RELEASE_NAME)


def current_stamp() -> Dict[str, Any]:
    """The stamp this build writes into every world it finishes."""
    version, release = _identity()
    return {"app_version": version, "release": release,
            "generator_epoch": GENERATOR_EPOCH}


def read_stamp(saved_config: Any) -> Optional[Dict[str, Any]]:
    """The stamp a saved config carries, or None when it has none."""
    if not isinstance(saved_config, Mapping):
        return None
    stamp = saved_config.get(STAMP_FIELD)
    if not isinstance(stamp, Mapping):
        return None
    try:
        epoch = int(stamp.get("generator_epoch"))
    except (TypeError, ValueError):
        return None
    return {"app_version": str(stamp.get("app_version") or ""),
            "release": str(stamp.get("release") or ""),
            "generator_epoch": epoch}


def generator_notice(saved_config: Any) -> Optional[Dict[str, Any]]:
    """What to tell an author before this build rebuilds the world.

    None when the world was last finished by this generator. Otherwise a
    ``title`` and ``detail`` ready to show, with ``status`` saying why:
    ``missing`` (saved before worlds were stamped), ``older`` or ``newer``.
    """
    stamp = read_stamp(saved_config)
    _version, running = _identity()
    if stamp is not None and stamp["generator_epoch"] == GENERATOR_EPOCH:
        return None
    if stamp is None:
        status, title = "missing", Text("Made with an earlier CartoVox build")
    else:
        status = "older" if stamp["generator_epoch"] < GENERATOR_EPOCH else "newer"
        made = stamp["release"] or stamp["app_version"]
        if not made:
            title = Text("Made with an earlier CartoVox build") if status == "older" \
                else Text("Made with a later CartoVox build")
        elif made == running:
            title = (Text("Made with an earlier {made} build", made=made) if status == "older"
                     else Text("Made with a later {made} build", made=made))
        else:
            title = Text("Made with {made}", made=made)
    if status == "newer":
        detail = Text(
            "Rebuilding with {running} re-simulates the planet with an older "
            "generator than the one that made it, so terrain, water or climate "
            "may change, and your edits will be replayed onto the new ground. "
            "Mark areas with Preserve to keep them as they are, or build a "
            "comparison draft first: it rebuilds a copy and leaves this world "
            "as it is.", running=running)
    else:
        detail = Text(
            "Rebuilding with {running} re-simulates the planet with the newer "
            "generator, so terrain, water or climate may change, and your edits "
            "will be replayed onto the new ground. Mark areas with Preserve to "
            "keep them as they are, or build a comparison draft first: it "
            "rebuilds a copy and leaves this world as it is.", running=running)
    return {
        "status": status,
        "made_with": stamp,
        "running": current_stamp(),
        "title": title,
        "detail": detail,
        # The two sentences in the reader's language (world/ui_text.py).
        "i18n": {"title": title.message(), "detail": detail.message()},
    }


def world_generator_notice(world_dir: str) -> Optional[Dict[str, Any]]:
    """:func:`generator_notice` for a saved world's folder."""
    from .manifest import read_json
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return generator_notice(saved)


def log_line(notice: Optional[Mapping[str, Any]]) -> str:
    """One build-log line for a rebuild across generators, or ""."""
    if not notice:
        return ""
    _version, running = _identity()
    return (f"{notice['title']}: {running} re-simulates it with a different "
            "generator, so terrain, water or climate may change and the "
            "saved edits are replayed onto the new ground")

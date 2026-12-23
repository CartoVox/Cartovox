# The moisture transport kernel

Optional compiled kernel for `world/moisture_transport.py`, loaded at run time
by `world/transport_kernel.py`. It exists so a Full-resolution build keeps its
numbers while its climate seasons actually run on the machine's cores.

## Why

A Full 1440x720 season spends most of its wall clock in one operator:
`projected_sampler` -> `apply`, which runs `ceil(max outgoing Courant)` explicit
substeps of

```python
mass = np.bincount(receiver, weights=volume * q[donor], minlength=n)
q    = keep * q + mass / area
```

At 1440x720 that is **78 substeps** over **779,502 carrier cells** and
**1,617,302 oriented edges**, for four tracers and 260 moisture iterations, in
every season. The NumPy form scatters 1.6M doubles at random addresses per
substep and `np.bincount` holds the interpreter lock, so four season workers
take turns instead of running side by side: measured **1.71x** for four workers
against one.

## What it does

`cvx_substeps_packed_threads` performs the same recurrence with each cell's
*incoming* edges in one contiguous run, which turns the scattered
read-modify-write into a forward stream. `starts[]`, the reordered `donor[]` and
the reordered `volume[]` are built once per projected flow
(`world/transport_kernel.receiver_groups`), not per substep, and a **stable** sort
keeps equal-receiver edges in their original relative order so each cell's bin
is still summed in the order `np.bincount` sums it.

The kernel reads `source` and writes `target` as separate planes: a cell's
incoming donors may already have been updated earlier in the same sweep, so
every cell must read the substep's starting humidity.

## Measured

Real 1440x720 projected flow, real model winds, one complete `apply`:

| | reference NumPy | kernel |
|---|---:|---:|
| one apply (78 substeps) | 379.7 ms | **126.3 ms (3.01x)** |
| 4 applies in flight | 1.94x | 2.23x |
| 8 applies in flight | 2.22x | 2.95x |

**Exactness: bit-identical.** `np.array_equal` is true, `max|diff| = 0.0`, and
every diagnostic in `apply.diagnostics` is unchanged. The whole `Climate.run()`
produces every field, every seasonal plane and every moisture diagnostic
identical to the reference path.

The season as a whole gains less than the operator does, because a season also
spends time in fixed costs outside the transport: a proxy budget measured
**1.47x** for a complete `Climate.run()` with four workers, where the transport
dominates less than it does at the shipped 260 iterations.

## The entry points

All of them are required at load: a library built from older source is not
used at all, and the run takes the NumPy path.

- `cvx_substeps_packed_threads` carries up to eight tracers through up to
  `PASS_STEPS` substeps of one flow. The tracers are packed cell by cell, so
  each donor's tracers arrive in one cache line and every edge is read once for
  all of them; each tracer keeps exactly the single-tracer arithmetic.
- `cvx_gather_packed_threads` and `cvx_scatter_packed_threads` are the
  sampler's move between the grid and the carrier,
  `np.bincount(cells, weights=field * area) / carrier_area` and `q[cells]`. The
  grid cells of each carrier cell are summed in ascending order
  (`transport_kernel.gather_layout`), which is `np.bincount`'s order.
- `cvx_exchange_offset_threads` is one offset of `exchange_mix`, the symmetric
  pair exchange the eddy mixing, grid smoothing and land-recycling spread run on
  every moisture step, for up to eight fields at once. Its grid-only planes (the
  conductances and the retained share) are built once per grid in NumPy; the
  kernel adds the incoming terms in the NumPy expression's own order, leading
  zero included, so it is bit for bit the NumPy result.

## Threads (November 2026)

Every entry point writes each output cell from read-only inputs alone, so a
call splits its cells (or grid rows) into contiguous bands, one per thread, and
each cell is computed by the same instructions in the same order whatever the
count: one thread and many give the same bytes, and nothing is ever reduced
across threads. Threads are pthreads on macOS and Linux and Win32 threads on
Windows (no OpenMP, which Apple's clang does not ship). They live for one call
only, so Cancel, which the caller checks between calls, stops a solve as
promptly as before; a thread that cannot be started has its band run on the
calling thread, which only costs time. Each started thread first takes the
calling thread's floating-point environment (`fegetenv`/`fesetenv`): macOS
pthreads and Win32 threads start from the default one, so with flush-to-zero
set in the caller (a library built with fast-math sets it) a four-band probe
had one band flush subnormals and three keep them.

How many threads a call uses is `transport_kernel.threads()`:
`ATLAS_TRANSPORT_THREADS` if set, else what the run handed the season worker
(`transport_kernel.thread_scope`), else
`generation_performance.kernel_threads`: the machine's cores shared between
the seasons in flight, at most `MAX_KERNEL_THREADS` (8). A Low memory run, and
any run held to one season at a time, keeps the kernel on one thread.

A substep pass carries several substeps over each band. One substep only moves
anything `reach` cells along the carrier (the largest |donor - receiver|, one
grid row), so substep *s* of a pass is computed on the band widened by
(passes left) x reach; the widened cells are computed again by the neighbouring
band from the same inputs, and only the band itself is written out. Inside the
pass the substeps run as a wavefront a few hundred cells apart, so what each
reads was written moments earlier and is still in cache. This is what makes the
threads pay off with four seasons in flight, when one substep a call would wait
on memory instead of arithmetic.

### Measured (4 November 2026)

Seed 20260914 on the M5 Pro (18 cores), each build in a fresh process, back to
back against main's kernel, four seasons in flight:

| | main | one kernel thread | threaded (4 a season) |
|---|---:|---:|---:|
| Full `climate` phase | 45.9 s | 33.9 s | **25.7 s (1.79x)** |
| Full final climate solve | 28.3 s | 22.1 s | **17.9 s (1.58x)** |
| Full build, world ready | 169.1 s | 151.9 s | **142.5 s** |
| Quick `climate` phase | 6.5 s | 6.5 s | **4.7 s** |

One Full advection of four tracers (42 substeps), four seasons at once: the
October kernel 0.33 s, packed tracers 0.17 s, with four threads each and the
in-cache passes about 0.05 to 0.08 s depending on the machine's other load.
Every one of the 284 Full and 291 Quick output fingerprints (every saved array
and every image) is identical between main and the threaded kernel at 1, 4 and
16 threads.

Sampling the season threads of a Full build, the kernel's substeps were 70% of
their time and its exchange mixing 12% before; after, 32% and 12%. What is
left of a season is NumPy outside the kernel, on one core per season: the
evaporation, rain and recycling arithmetic and the area-weighted totals every
moisture step takes, and building each wind's carrier flow. The work before the
seasons (currents, pressure, winds) is untouched. That is why the climate
phases gain less than the kernel does; the next step would be moving that
per-step arithmetic into the kernel too.

## The exactness boundary

An earlier kernel that accumulated by *donor* grouping was 2.4x but differed
from `np.bincount` by 1-2 ULP per bin (max 4.4e-16), because NumPy's internal
accumulation order is not reproducible outside NumPy. That variant was
discarded. Grouping by receiver and sorting stably makes the reference's order
reproducible, which is why this kernel is exact rather than merely close.

The remaining boundary: exactness holds for the edge orders `projected_sampler`
produces and the shapes the kernel covers (`MIN_CELLS` in
`world/transport_kernel.py`: every committed tier, Sketch's 48,698 carrier cells
and up; smaller preview grids take the NumPy path).
It is verified by `tests/test_moisture_transport_kernel.py` and the end-to-end
comparison in the batch record.

## River-course walks (November 2026)

The same library carries three routines for `world/river_course.py`, loaded by
`world/river_kernel.py`: `cvx_river_climbs` (`_climbing_walk`, every cell
interior a polyline crosses, and where it climbs into a cell not crossed
before), `cvx_river_climbing_cells` (`_climbing_cells`, the course sampled
every `step` cells) and `cvx_river_room` (`_room_within`). Drawing a world's
rivers asks these questions tens of thousands of times on short arrays, and the
Python and small NumPy calls were about half of a Quick world's river courses.

Each routine is its Python function line for line: the same double arithmetic
in the same order, Python's floor and modulo, `math.ulp`, the same sample
times and the same first-occurrence rule, so every visited cell and every climb
is the Python's. Their answers are discrete (indices and cells), and the
course drawn from them is byte-identical: the courses of a Sketch and a Quick
world hash the same, and every saved field and file of both worlds is
unchanged (docs/scientific-evidence/river-walk-kernel-2026-11-07/).

`cvx_river_version` must equal `world/river_kernel.VERSION`; a library without
the routines (built from older source) keeps the moisture kernel working and
the walks run in Python. `ATLAS_RIVER_KERNEL=0` forces the Python walks.
`transport_kernel.self_check()` also walks a fixed set of courses both ways
(`river_kernel.self_check`), so a build only bundles a library whose walks
match. `tests/test_river_kernel.py` compares them on random terrain and courses
(legs, long courses, the seam, the poles, long strides). They run on the
calling thread and keep no state between calls. On Linux the compile links
`-lm` for `nextafter`.

River version 2 (Delta V16, speed round five) adds the courses' arithmetic
loops: `cvx_river_catmull` (`_catmull_rom`'s knots and blends, from the
extended points the Python builds), `cvx_river_floodplain` (`_floodplain`),
`cvx_river_meander` (`_meandered`'s trials: the course laid, each leg spread
evenly with `np.interp`, walked, and the shares halved) and `cvx_river_let_out`
(`_let_out`'s trials, splines and straight legs included). The
transcendental steps (the meanders' curve, `arctan2` and `unwrap`, the
convolutions) stay in NumPy and are handed in. `np.interp`'s
`slope * (x - xp[j]) + fp[j]` is one rounding or two depending on how NumPy
itself was compiled (fused on this Mac's arm64 wheel, built by clang, whose
default contracts; two roundings in the manylinux x86-64 wheel, checked on 11
November 2026, which GCC builds as ISO C without contraction);
`river_kernel.interp_fused` asks NumPy at points where the two differ and the
kernel rounds the same way (the fused form with `fma()`, from the same C
runtime as Python's `math.fma`), or leaves the trials to NumPy when NumPy
answers neither way. Windows needs no rule of its own: whatever its wheel's
compiler chose, the question is put to it at startup. The trials take
a copy of the shares, so a refused call falls back from the start.

## Floods, noise and smoothing (Delta V16, November 2026)

Two more loaders read the same library, each with its own version number
(`cvx_flood_version`, `cvx_grid_version`) so a library built from older
source keeps everything else working and the new work runs in Python or NumPy:

- `world/flood_kernel.py` carries the water routing's land-cell sweeps:
  `cvx_priority_flood` (`hydrography._priority_flood_core`'s heap flood from
  the coast), `cvx_hierarchy` / `cvx_hierarchy_free` (the union-find sweep of
  `depression_hierarchy.build_hierarchy`, with CPython's `math.fsum` and
  NumPy's pairwise sum where the Python takes them) and `cvx_native_flats`
  (`native_drainage`'s walk across equal-height plateaus) and, since the
  Sculpt stroke work of December 2026, `cvx_nearest_seed`: which seed each
  cell is nearest by travel, for `biogeography._flood`,
  `history_ground._flood` and `provinces._flood` (the step lengths are
  Python's `math.hypot`, handed in). Every heap key is
  unique, so the order cells leave the heap is heapq's whatever its layout.
  `ATLAS_FLOOD_KERNEL=0` forces the Python.
- `world/grid_kernel.py` carries the sphere grid's whole-plane work:
  `cvx_noise_threads` (`Noise3D._sample` and the octave sums of `fbm` and
  `ridged`, with the octave constants worked out by the Python),
  `cvx_smooth_threads` (`Grid._smooth_cpu`'s passes, the poles turned half
  the planet as `roll_y` turns them), `cvx_along_wind_threads`
  (`Climate._along_wind`, with the clamped cosine of latitude handed in so no
  libm call is involved), `cvx_bilinear_threads` (the advection sampler's
  four-corner gather), `cvx_area_total` (`Climate._area_total`, the
  products summed in NumPy's pairwise order) and, since version 2,
  `cvx_distance_envelope` (`sphere.jump_flood_distance`'s second pass: the
  per-column envelope sweep and its `searchsorted` reading, the cosines,
  sines and tangents NumPy's, handed in) and, since the Sculpt stroke work of
  December 2026, `cvx_smoothstep` (`sphere.smoothstep`'s ramp of a float64
  plane between two plain edges). `ATLAS_GRID_KERNEL=0` forces
  NumPy. NumPy's pairwise sum (blocks of 128, eight accumulators) is
  reproduced, not called, so `grid_kernel.sums_agree()` compares the two on
  runs of many lengths once per process and leaves the sums to NumPy if they
  ever differ.

Each routine is its Python or NumPy expression term by term in the same order
(no FMA, see the build flags), and the inputs it would read differently
(non-finite values, coordinates past int32, other dtypes) are left to the
reference path. Every saved field and file of a Quick and a Full world is
byte-identical with and without them (docs/PERFORMANCE.md, "Delta V16 kernels").
`transport_kernel.self_check()` runs both modules' checks, and
`tests/test_flood_kernel.py` and `tests/test_grid_kernel.py` compare them on
random terrain, odd widths, one-row grids, signed zeros and the threaded split.

## The moisture step (Delta V16, second round)

`world/rain_kernel.py` (`cvx_rain_version`) carries the elementwise chain of
`Climate.precipitation`'s steps between its transports: `cvx_rain_lift` (the
sea's evaporation, the iced cells' uptake, the lifts and the exponent of the
slope condensation), `cvx_rain_fall` (the rain from the air and each tracer,
the ground's running rain and the land's unmixed return), `cvx_rain_return`
(the mixed return into the air) and `cvx_rain_sum` (Python's `sum()` of the
tracers), each with the area totals the budget takes. The `exp` between the
first two stays NumPy's: no libm stands in for it. np.maximum, np.minimum and
np.clip keep NumPy's NaN propagation. Every plane is page-aligned, so the
loops that touch a dozen planes work in blocks, staging rows in a padded local
buffer: one pass over twenty planes at the same offset evicted its own cache
lines on every cell and ran ten times slower than NumPy. `ATLAS_RAIN_KERNEL=0`
forces NumPy; `tests/test_rain_kernel.py` compares a build's two climate
solves (the second warm-started and fed the soil's store) both ways.

## The decision maps' searches (Delta V16, second round)

`world/route_kernel.py` (`cvx_route_version`) carries the two Dijkstra
searches of `world/decision_routing.py`: `cvx_route_spread` (`spread_proxy`)
and `cvx_route_sailing` (`sailing_cost_surface`, the maritime map's sailing
cost, wind and current from a port, either way). The router's step order,
seam and corner rules and distances are the Python's; Python's `min`/`max`
are written out; the bearings come from a table filled by calling
`TravelGrid.bearing` itself (a step's bearing depends on its two rows and on
the difference of its columns' longitudes, a few dozen values), so neither
libm nor CPython's `math.hypot` is reproduced. Every heap key is unique, so
cells leave the heap in heapq's order. Fields that are not float64 (the
Python would read them in float32) take the Python. `ATLAS_ROUTE_KERNEL=0`
forces the Python; `tests/test_route_kernel.py` compares both ways.

Since Delta V16's third round (route version 2) it also carries
`cvx_route_astar`, the A* search of `NativeRouter._search`
(`world/transport_routing.py`) that lays a build's roads, sea lanes and pass
bypasses. Its heap entries are (bound, travelled, cell), ordered as heapq
orders those tuples; the estimate is the Python's haversine written out, with
libm's `sqrt` and `asin`, the functions CPython's `math` module calls. A
search with an edge multiplier stays in Python.

## Labels and the name screen (Delta V16, third round)

Flood version 2 adds `cvx_label4`, the stack fill of
`analysis._label_components` that numbers a mask's four-connected pieces
(landmasses, ranges, lakes, deserts): starts in flat order, cells listed and
their areas added in pop order, neighbours pushed south, north, east, west,
longitude wrapping and latitude not. A separate family, `cvx_names_version`
(`world/name_kernel.py`, `ATLAS_NAME_KERNEL=0` forces NumPy), carries
`cvx_names_screen`, the name forge's look-alike screen
(`naming._SimilarityScreen.candidates`): the letter-count bound on the edit
distance and the double budget `floor((1 - t) * longest + 1e-9) + 1`, so the
same names pass. `tests/test_flood_kernel.py` and `tests/test_name_kernel.py`
compare both ways; both are in the library's self-check.

## Ground readings (CartoVox 1.0, November 2026)

A family of its own, `cvx_ground_version` (`world/ground_kernel.py`,
`ATLAS_GROUND_KERNEL=0` forces NumPy), for the ground stages' loops that a
build profile of seed 20260914 still found in NumPy:

- `cvx_ground_nearest_columns` and `cvx_ground_seed_dot`:
  `sphere.jump_flood_distance`'s first pass (each seed row's nearest seed
  column, by the running maximum west and minimum east, wrapped by a width
  where a side has none, `east - c < c - west` choosing east) and, after the
  envelope, every cell's seed and its dot product with it. The cosines before
  and the arccos after stay in NumPy.
- `cvx_ground_bilinear` and `cvx_ground_carry`: `dune_fields._bilinear` (float32
  fields widened to double first, as NumPy promotes them) and the whole of
  `dune_fields.carry`'s downwind steps, two planes ping-ponged in the library.
  The carry refuses a source with a sign bit set, so `np.maximum`'s ties
  between zeros never arise.
- `cvx_ground_water_bodies` and `cvx_ground_min_roots`: the connected bodies of
  `sea_basins.water_components` and the coasts' `_roots`. The NumPy hooks each
  root to the smaller root beside it until no edge joins two roots, which ends
  with every node pointing at the smallest node of its body; union-find with
  the smaller root kept ends in the same place in any order. Bodies are
  numbered by root, as `np.unique` numbers them.
- `cvx_ground_layers` and `cvx_ground_by_level`: the drainage forest's Kahn
  peeling, one round a layer (`surface_flow.split_drainage`, `forest_layers`).
  A cell's level is the round it entered the frontier in, whatever order a
  round is visited in; the layers are the cells of each level ascending, which
  is how `np.unique` leaves a frontier.
- `cvx_ground_biome_smooth`: `biomes.smooth_biome_boundaries`' passes on a
  globe's own grid, the eight neighbours read from the surface topology's
  table (argmax's first maximum on a tie).

**The einsum rounding.** `np.einsum("ijk,ijk->ij")` of two unit vectors is not
`(p0 + p1) + p2`: NumPy sums its contiguous products in SIMD lanes, and with
fused multiply-add where it was built with it. On this Mac's arm64 wheel it is
`fma(x2, y2, x0*y0) + x1*y1` (two lanes, the third product fused onto the
first); an x86-64 wheel with AVX2 sums `(p0 + p1) + p2`, and two lanes without
fused multiply-add `(p0 + p2) + p1`. The kernel carries all three and
`ground_kernel.einsum_mode` asks NumPy once a process, on random and gathered
vectors in the call's own layout; a NumPy that agrees with none of them keeps
the dot products (only those) in NumPy. Windows needs no rule of its own: the
question is put to its wheel at startup, as `river_kernel.interp_fused` puts
its own.

`tests/test_ground_kernel.py` compares every routine with NumPy on random
inputs and continent-shaped masks at several grids, odd widths and the poles
included; `ground_kernel.self_check` is part of the library's self-check, so a
build bundles only a library whose ground readings match.

## Atlas plates (CartoVox 1.0.2)

A family of its own, `cvx_plate_version` (`world/plate_kernel.py`,
`ATLAS_PLATE_KERNEL=0` forces NumPy), for the illustrated plates' raster
loops, which a sampled Quick build with its publication world plate found
were most of the plate's time (the simulation itself was already compiled
everywhere it is heavy):

- `cvx_plate_tint` and `cvx_plate_over`: `Canvas.tint_rows` and
  `Canvas.over_rows` (world/atlas_stages.py), the flat colours and RGBA
  layers blended into the float32 canvas, without the NumPy's three colour
  planes of temporaries. The mask is read as float32, float64 (rounded as
  `astype` rounds) or bool, broadcast or reversed by its strides.
- `cvx_plate_box_pass`: one axis of `atlas._box`, the padded running sum
  added one float after another as `np.cumsum` adds it, then the window's
  difference divided by its width.
- `cvx_plate_distance`: `labels.squared_distance_to`, the two-pass
  distance transform the label placer and every interior point read (a
  build's labels too), a column at a time with the NumPy's integer and
  double arithmetic.
- `cvx_plate_rays`: the ray steps of `relief_depth.cast_shadow` and
  `sky_view` (Render Studio's relief depth, a scene's height cues and the
  map light's sky term), the window's edges held.

Each is the NumPy expression in float32 (or float64) term by term, every
operation rounded to its type in the written order, so every pixel and
every distance is NumPy's (`tests/test_plate_kernel.py`, at one, three and
eight threads). One choice is NumPy's own: whether `np.clip` keeps a mask's
`-0.0`. It reaches a pixel only where the canvas holds `-0.0`, which no
plate's paint does, so the self-check holds the masks to it and not the
canvas. Left in NumPy and Pillow: the resamplings (Pillow's), the realm
frontiers' gradient and `np.hypot`, and the hillshade's arctangents and
cosines, which no libm reproduces bit for bit on every platform.

Measured on the M5 Pro (seed 822666382, Quick, the publication world plate
2400 x 1200 at supersample 3, redrawn from the saved world in a fresh
process): **35.4 s with `ATLAS_PLATE_KERNEL=0`, 18.8 s compiled**, the same
bytes. Base paint 0.89 -> 0.30 s, coast and sea 1.94 -> 0.69 s, realms 19.4
-> 8.8 s, finishing (the labels' distance transforms) 4.4 -> 1.3 s. On
whole planes: twelve tints of a 7200 x 1536 band 0.46 -> 0.04 s, a box
blur 0.11 -> 0.008 s, a full-quality relief depth of 4096 x 2048 3.0 -> 0.39
s. A Quick build with a Draft world plate saves every field, file and
archive member byte for byte as main does (1,660 entries; only timings,
paths and the caches' code stamps differ).

## Continent and region tiles (CartoVox 1.0.2)

A family of its own, `cvx_tile_version` (`world/tile_kernel.py`,
`ATLAS_TILE_KERNEL=0` forces NumPy and Python), for the tile builders of
continents, regions and disc worlds (world/continent_terrain.py
`tile_ground`, world/region_steps.py `run_nested_tile`). The globe's own
build is already compiled wherever it is heavy: a Sketch build's simulation
phases take 3.9 s of its 11.4 s, and its erosion and water routing (the
`hydrology` phase) 0.6 s, already in the flood family. A region's tiles were
not. One worker building a Sketch world's 300 km region (two simulated tiles
and sixteen procedural ones) spent 28% of its time keeping every parent
cell's mean by room, 16% laying river corridors, 9% in the crop's bilinear
reads, 8% in the plane's noise and 5% in the water's upstream sweeps:

- `cvx_tile_room_exponent`, `cvx_tile_room_out` and `cvx_tile_room_mean`:
  `regional_refinement_geometry.conserve_by_room`'s `mean(value(t))`, which
  its six smooth passes and sixty bisection steps take over every cell of
  the tile. The two exponentials of the room's ease (`_room_after`,
  `_above_floor`) stay NumPy's: the wrapper calls `np.exp` between the
  passes, into fresh planes as the reference does, so no libm stands in for
  it. Each block's values are summed in cell order, as `np.bincount` sums
  them.
- `cvx_tile_closeness`: `regional_refinement_hydrology._segment_closeness`
  for every link of every course in turn. Its distance is libm's `hypot`,
  which is what `np.hypot` calls; `tile_kernel.hypot_agrees` compares the
  library's `cvx_tile_hypots` with `np.hypot` once a process and leaves the
  corridors to NumPy if they ever differ. (CPython's `math.hypot` is its own
  algorithm and is not the same function.)
- `cvx_tile_bilinear` and `cvx_tile_bilinear_apart`:
  `continent_tiles.WorldCrop.bilinear`, point by point or a row and a column
  at a time.
- `cvx_tile_fbm_octave`: one octave of `continent_tiles.coordinate_fbm`'s
  blend; the lattice's normal numbers (a logarithm and a cosine) stay
  NumPy's.
- `cvx_tile_accumulate_kept`: `continent_hydrology.accumulate_many`'s
  clamped sweep; its plain sweep and `regional_refinement_hydrology.accumulate`
  take the flood family's `cvx_accumulate`.

Signed zeros are where NumPy is least settled (NumPy 2.5's `np.clip` keeps a
`-0.0` against a `+0.0` bound, and `np.maximum` and `np.minimum` order the
two zeros on arm64), so each routine either cannot meet one or refuses it:
a corridor's weights must be finite without a sign bit, a crop read's
coordinates may not be `-0.0`, and the room's `min(side * t, 0)` only feeds
an exponential, where either zero is 1. Non-finite inputs and coordinate
types the Python would compute in other than double arithmetic (a float32
course point) are refused too, and the reference runs.

Measured on the M5 Pro (18 cores), seed 822666382's Sketch world, each run
a fresh process, main (996e32233) against this source:

| | main | compiled |
|---|---:|---:|
| 300 km region at Standard, one worker (2 simulated + 16 procedural tiles) | 58.4 s | **32.9 s** |
| of which the tiles' ground (`tile_ground`) | 35.9 s | 14.3 s |
| means by room (`conserve_by_room`) | 16.6 s | 6.7 s |
| river corridors (`corridor_depth`) | 9.3 s | 0.7 s |
| crop reads (`WorldCrop.bilinear`) | 5.3 s | 0.2 s |
| plane noise (`coordinate_fbm`) | 4.9 s | 1.8 s |
| upstream sweeps (`accumulate`, `accumulate_many`) | 2.8 s | 0.06 s |
| Continent 1 at Standard (6 tiles on 6 workers), whole job | 21.1 s | **15.5 s** |
| of which the tiles' ground, geology and climate | 8.4 s | 4.7 s |

Every one of the region's 2,255 saved tile arrays is byte-identical between
main, the compiled path and `ATLAS_TILE_KERNEL=0` (60.99 s, main's time),
and the continent's 689 between main and the compiled path; the build
records differ only in their timings. A Sketch and a Quick globe build
(17.5 and 32.7 s on main) do not reach these loops and take the same time;
every saved array and decoded map of both is unchanged (343 of 357 and 340
of 354 fingerprints; the rest are the stage caches' code stamps, which hash
the source). What is left of a procedural tile is spread thin: the carried
rivers' own streams and hollows (`region_steps.carry_water`), the channel
wander's cosines and the plane's lattice draws.

The moisture kernel already carries every transport solve: the globe's
seasons (a disc world's hidden globe among them) and a local rebuild's
climate window (world/climate_window.py). A continent or region tile reads
the world's moisture and moves it about inside each world cell
(world/continent_climate.py) without solving transport again, and a flat
sheet's climate (world/flat_climate.py) is an implicit BiCGSTAB solve of
its own, not this transport.

Tiles are built one to a worker process on every core, so these run on the
calling thread. `tests/test_tile_kernel.py` holds each to NumPy on random
inputs, edges and the refusals, and `tile_kernel.self_check` is part of the
library's self-check, so a build bundles only a library whose tiles match.
A library from older source lacks `cvx_tile_version` and fails the
self-check: the Windows DLL must be built again.

## Build

`desktop/build/build.py` compiles it for the build host before freezing, into
`desktop/.build/transport-kernel/`, after deleting whatever an earlier build left
there; `desktop/build/cartovox.spec` bundles only that file, at
`native/atlas_transport/`. Each library must pass `transport_kernel.self_check()`
in a fresh interpreter (it loads, exports its entry points and reproduces the
NumPy reference) before it is bundled.

The kernel is optional everywhere. A host with no compiler, a compile that fails
or a library that fails its check is announced in a banner and the build goes
on without it: the app is the same, only slower. The build record's
`transport_kernel` entry says whether the kernel is bundled and, if not, why;
`scripts/verify_installer.py` holds the installed tree to that record, and the
packaged smoke requires an app that carries the kernel to log that it loaded it.
Each build logs `climate transport: ...` once, saying whether the kernel moved
that world's moisture.

For a source checkout, build it where a source run looks for it:

```sh
python desktop/build/build.py --transport-kernel
```

That runs the same commands as a release build:

```sh
cc -O3 -fPIC -dynamiclib -ffp-contract=off -mmacosx-version-min=14.0 -o libcartovox_transport.dylib atlas_transport.c   # macOS
cc -O3 -fPIC -shared -pthread -ffp-contract=off -o libcartovox_transport.so atlas_transport.c -lm   # Linux
```

On Windows it does not call `cl` from PATH, which an ordinary PowerShell does not
have. It finds Visual Studio the way `pip install native/atlas_alloc` does
(setuptools' vswhere/vcvarsall discovery), compiles with `/O2 /fp:precise`, and
keeps the object file, import library and `.exp` in a temporary folder so the
checkout stays clean. The source marks every entry point `CVX_EXPORT`
(`__declspec(dllexport)` on Windows): without it the DLL exports nothing and
cannot be used.

By hand on Windows, from a **Developer PowerShell for VS 2022** (or after
`vcvarsall.bat x64`) in this folder, the same compile is:

```bat
cl /nologo /c /O2 /fp:precise /W3 /Fo%TEMP%\atlas_transport.obj atlas_transport.c
link /nologo /DLL /OUT:cartovox_transport.dll /IMPLIB:%TEMP%\cartovox_transport.lib %TEMP%\atlas_transport.obj
```

then check it from the checkout root with
`python -m pytest -q tests/test_moisture_transport_kernel.py tests/test_ground_kernel.py tests/test_plate_kernel.py tests/test_tile_kernel.py` and
`python -c "from world.transport_kernel import self_check; print(self_check())"`,
which must print `'ok': True, ... 'threads': 4`. The threads are Win32 threads
from `kernel32`, which every DLL links, so no extra library or flag is needed.
Do not add `/arch:AVX2` or `/fp:fast`: AVX2 brings FMA instructions the
compiler may contract into, and `/fp:fast` reorders sums. The source is plain
C99 with `<windows.h>` (lean, `NOMINMAX`) on Windows and `<pthread.h>`
elsewhere: no VLAs, no `long`, no `M_PI`, no GCC builtins, `__attribute__`
only under `__GNUC__`, `restrict` spelled `__restrict` for MSVC. `<windows.h>`
defines `near` and `far` as empty macros, which once made two kernels' `near`
variables syntax errors on Windows only; the source undefines them.
`tests/test_desktop_build.py` compiles it with `-std=c11 -Wall -Wextra
-Wpedantic -Wvla -Wconversion -Werror` on the gate's host, and its `_WIN32`
branch against a `<windows.h>` stub carrying those macros, and holds every
entry point a wrapper calls to a `CVX_EXPORT`. On 11 November 2026 the
manylinux_2_34 build image (GCC 14.2.1, glibc 2.34) compiled it warning-free
and the kernel tests passed there against the Linux NumPy 2.5.4 wheel (135
tests). It has not yet been compiled by MSVC itself: run the kernel tests on
the Windows host after building (`docs/python-upgrade-2026-10-15.md`, the
Windows steps). **Since the ground readings (CartoVox 1.0) the Windows DLL must
be built again:** a `cartovox_transport.dll` from older source lacks
`cvx_ground_version`, so it fails the self-check and a build would ship without
the kernel; a source run would keep the older routines and read the ground in
NumPy. The same holds for the plate passes (1.0.2): a library without
`cvx_plate_version` fails the self-check.

`-ffp-contract=off` (MSVC: `/fp:precise`) is required: contraction introduces
FMA rounding the reference does not have. The source also says so itself
(`#pragma STDC FP_CONTRACT OFF` for clang, `#pragma GCC optimize` for GCC,
`#pragma fp_contract(off)` for MSVC, whose `/fp:precise` contracted before
Visual Studio 2022), so a hand build without the flag compiles to the same
code; and it refuses to compile for x87 (32-bit x86 without SSE2), whose
intermediates are wider than double. On macOS the build passes
`desktop/version.py`'s `MACOS_MINIMUM_VERSION` as `-mmacosx-version-min`;
without it the library declares the build host's own macOS as its floor and
`verify_frozen_macos_floor` fails the bundle.

### Tectonic math (ground ABI 2)

The plate builder uses a fused three-component dot product, clipped arc cosine
and radius multiplication for its craton and volcanic distances. Exponential
and hyperbolic tangent fields use the same binary64 operations on every build.
The array fallback in `world/tectonic_math.py` mirrors the coefficients, range
reductions and operation order. Distances accept signed row and column strides
so a counted continent can sample its grid directly. This version requires a
fresh native library. The deterministic signature and accuracy checks live in
`tests/test_tectonic_math.py`.

## Hydrology's planes (PERF-S7, CartoVox 1.3.1)

`atlas_hydrology.c` is a second source file of the same library (the build
compiles both into one `cartovox_transport`), kept apart so the climate work
in `atlas_transport.c` and the hydrology never edit the same lines.
`world/hydro_kernel.py` loads it (`cvx_hydro_version`, now 3) and keeps the
NumPy as the fallback, call by call; `ATLAS_HYDRO_KERNEL=0` turns it off.

- `cvx_hydro_valley_width`: `channel_wander.valley_width_field`, one walk per
  land cell that stops at the first wall, instead of eight whole-plane passes
  of eight steps. Comparisons only: exactly the NumPy's widths.
- `cvx_hydro_waves`: `channel_wander.wander_at`'s plane waves and erf, for
  planes of 2,048 points or more (a river line's few hundred stay in NumPy).
  Within 1e-13 of the NumPy (the C library's `cos`).
- `cvx_hydro_soil_bucket`: `soil_water.bucket`'s saturated year, one cell at a
  time. A cell's year depends only on its own water, demand and store, so each
  cell stops when it settles instead of running until the slowest cell in the
  world does. Same years per cell; aet, surplus and store within 1e-12 mm.

- `cvx_hydro_headings` (S7b): `surface_topology.heading_sectors`, the
  downhill heading as a fractional neighbour index, for planes of 2,048 cells
  or more. atan2, a floored mod and a clip in the NumPy's order: exactly the
  NumPy's numbers.

- `cvx_hydro_snow_reflection` (S7c): `snow_reflection.seasonal_reflection`,
  each season's mean white cover over the snow store's straight-line year.
  Only `+ - * /` and comparisons in the NumPy's order, with NumPy's tie rules
  for `clip`, `minimum` and `maximum`: exactly the NumPy's numbers, signed
  zeros included. Anything the NumPy refuses (negative or non-finite stores)
  is refused, and the NumPy raises its own error. 0.33 s to 0.01 s at Full.
- `cvx_hydro_descent` (S7c): `depression_hierarchy.native_drainage`'s
  steepest strictly lower neighbour, the first on a tie as `np.argmax` takes
  it. Exactly the NumPy's receivers.

All six split their rows or cells over `generation_performance.kernel_threads`
(the S3 core budget); every band writes only its own cells, so the thread count
never changes a number. Each lake settle reads all three, and a build settles
the lakes several times.

### Checking the Windows kernel on a Linux host

With `mingw-w64` and `wine` installed (`sudo apt install mingw-w64 wine64`),
run from the checkout root:

```sh
python3 scripts/check_windows_kernel.py
```

It builds the Linux `.so` with the ordinary build flags and cross-compiles
`cartovox_transport.dll` with `x86_64-w64-mingw32-gcc` (`-O3 -shared
-ffp-contract=off -static-libgcc`, mirroring MSVC's `/fp:precise`), compiles
`native/atlas_transport/tests/windows_kernel_harness.c` for both hosts, and
runs it under Wine at 1, 2, 4 and 8 threads. Every thread count must match one
thread bit for bit. The Linux and Windows outputs are compared on the same
inputs: pure-arithmetic transport, gather, scatter, exchange, valley widths
and soil years exactly, `weather` within 1e-12, `hydro_waves` and
`hydro_headings` within 1e-12, and the soil bucket planes within 1e-9
(absolute and relative). The script exits non-zero on any failure and removes
its temporary workspace. `tests/test_windows_kernel_check.py` runs the same
script when both tools are on `PATH` and skips otherwise.

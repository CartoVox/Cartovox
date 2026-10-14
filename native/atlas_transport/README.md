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

`cvx_substep_by_receiver` performs the same recurrence with each cell's
*incoming* edges in one contiguous run, which turns the scattered
read-modify-write into a forward stream. `starts[]`, the reordered `donor[]` and
the reordered `volume[]` are built once per projected flow
(`world/transport_kernel.receiver_groups`), not per substep, and a **stable** sort
keeps equal-receiver edges in their original relative order so each cell's bin
is still summed in the order `np.bincount` sums it.

The kernel reads `source` and writes `target` as separate planes: a cell's
incoming donors may already have been updated earlier in the same sweep, so
every cell must read the substep's starting humidity. The caller swaps the two
planes between substeps.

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

## Build

`desktop/build/build.py` compiles it for the build host before freezing, and
`desktop/build/cartovox.spec` bundles it at `native/atlas_transport/`. The
kernel is optional everywhere: a host with no compiler, a platform without a
build, or any failure inside a call falls back to the unchanged NumPy path, so
it can only ever cost speed.

```sh
cc -O3 -fPIC -dynamiclib -ffp-contract=off -mmacosx-version-min=14.0 -o libcartovox_transport.dylib atlas_transport.c   # macOS
cc -O3 -fPIC -shared    -ffp-contract=off -o libcartovox_transport.so  atlas_transport.c      # Linux
cl /O2 /LD /fp:precise   atlas_transport.c /Fe:cartovox_transport.dll                          # Windows
```

`-ffp-contract=off` (MSVC: `/fp:precise`) is required: contraction introduces
FMA rounding the reference does not have. On macOS the build passes
`desktop/version.py`'s `MACOS_MINIMUM_VERSION` as `-mmacosx-version-min`;
without it the library declares the build host's own macOS as its floor and
`verify_frozen_macos_floor` fails the bundle.

/* CartoVox conservative moisture transport kernels.
 *
 * The reference implementation is world/moisture_transport.py
 * (projected_sampler -> apply). Every routine here must reproduce its
 * arithmetic exactly, in the same order:
 *
 *     mass = np.bincount(receiver, weights=volume * q[donor], minlength=n)
 *     q    = keep * q + mass / area
 *
 * np.bincount sums each bin's weighted entries sequentially in edge-index
 * order, so each bin's sum is accumulated here the same way. Building with
 * ffp-contract=off (MSVC: /fp:precise) keeps the compiler from introducing
 * FMA rounding.
 *
 * The layout the kernel expects is built once per projected flow rather than
 * per substep, by world/moisture_transport.py:
 *   starts[cell], starts[cell+1]   the cell's *incoming* edge range
 *   donor[]      the cell each incoming edge starts at (grouped by receiver)
 *   volume[]     km^2 of carrier advanced along the edge in one substep
 *   keep[]       fraction of the cell's moisture retained in one substep
 *   area[]       cell area, km^2
 *
 * Grouping by receiver makes each cell's contribution one sequential run: the
 * scattered read-modify-write that np.bincount performs once per edge becomes
 * a forward stream.
 *
 * Indices are int64_t, never `long`: NumPy hands the kernel int64 arrays, and
 * `long` is 32 bits on Windows, where it would read every index wrongly.
 *
 * Threads. Every substep writes each cell from the substep's starting values
 * alone, so a call splits its cells (or grid rows) into contiguous bands, one
 * per thread, and every cell is computed by exactly the same instructions in
 * exactly the same order as with one thread: the result is bit for bit the
 * same for any thread count. Nothing is reduced across threads. The threads
 * live only for the duration of one call, so a cancellation the caller checks
 * between calls stops a solve as promptly as it ever did. Threads are pthreads
 * on macOS and Linux and Win32 threads on Windows; a thread that cannot be
 * started has its band run on the calling thread instead, which changes
 * nothing but the time.
 */
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32)
#include <windows.h>
#else
#include <pthread.h>
#endif

/* The entry points world/transport_kernel.py looks up by name. MSVC
 * exports nothing from a DLL unless told to, and a library without them
 * cannot be used at all. */
#if defined(_WIN32)
#define CVX_EXPORT __declspec(dllexport)
#else
#define CVX_EXPORT __attribute__((visibility("default")))
#endif

/* The most threads one call will split into, whatever it is asked for. */
#define CVX_MAX_THREADS 64

/* Fewer cells than this per band and a thread costs more than it saves. */
#define CVX_MIN_BAND_CELLS 8192

/* The most tracers one call carries. */
#define CVX_MAX_TRACERS 8

/* Cells per step of a band's wavefront (see cvx_block_band). */
#define CVX_WAVE_CELLS 256

/* 1 when the translation unit was built with OpenMP. */
CVX_EXPORT int cvx_transport_parallel(void) {
#ifdef _OPENMP
    return 1;
#else
    return 0;
#endif
}

/* The most threads one call of this library will use. */
CVX_EXPORT int cvx_transport_max_threads(void) {
    return CVX_MAX_THREADS;
}

/* The most tracers one call carries. */
CVX_EXPORT int cvx_transport_max_tracers(void) {
    return CVX_MAX_TRACERS;
}

/* ------------------------------------------------------------------ */
/* Bands: one contiguous range of cells or rows per thread.            */

/* A band's work. Returns 0, or nonzero when it could not run. */
typedef int (*cvx_body)(const void *args, int64_t begin, int64_t end);

typedef struct {
    cvx_body body;
    const void *args;
    int64_t begin;
    int64_t end;
    int status;
} cvx_band;

#if defined(_WIN32)
static DWORD WINAPI cvx_band_main(LPVOID data) {
    cvx_band *band = (cvx_band *)data;
    band->status = band->body(band->args, band->begin, band->end);
    return 0;
}
#else
static void *cvx_band_main(void *data) {
    cvx_band *band = (cvx_band *)data;
    band->status = band->body(band->args, band->begin, band->end);
    return NULL;
}
#endif

/* Run body(args, begin, end) over [0, count) in at most `threads` bands of
 * at least `min_band` items each; the caller runs the first band itself.
 * Returns the first nonzero band status, or 0. */
static int cvx_run_bands(cvx_body body, const void *args, int64_t count,
                         int threads, int64_t min_band) {
    cvx_band bands[CVX_MAX_THREADS];
#if defined(_WIN32)
    HANDLE handles[CVX_MAX_THREADS];
#else
    pthread_t handles[CVX_MAX_THREADS];
#endif
    int started[CVX_MAX_THREADS];
    int64_t n = threads;
    int64_t t;
    int status = 0;
    if (n > CVX_MAX_THREADS) n = CVX_MAX_THREADS;
    if (min_band < 1) min_band = 1;
    if (n > count / min_band) n = count / min_band;
    if (n <= 1) {
        return count > 0 ? body(args, 0, count) : 0;
    }
    for (t = 0; t < n; ++t) {
        bands[t].body = body;
        bands[t].args = args;
        bands[t].begin = count * t / n;
        bands[t].end = count * (t + 1) / n;
        bands[t].status = 0;
        started[t] = 0;
    }
    for (t = 1; t < n; ++t) {
#if defined(_WIN32)
        handles[t] = CreateThread(NULL, 0, cvx_band_main, &bands[t], 0, NULL);
        started[t] = handles[t] != NULL;
#else
        started[t] = pthread_create(&handles[t], NULL, cvx_band_main, &bands[t]) == 0;
#endif
    }
    bands[0].status = body(args, bands[0].begin, bands[0].end);
    for (t = 1; t < n; ++t) {
        if (started[t]) {
#if defined(_WIN32)
            WaitForSingleObject(handles[t], INFINITE);
            CloseHandle(handles[t]);
#else
            pthread_join(handles[t], NULL);
#endif
        } else {
            bands[t].status = body(args, bands[t].begin, bands[t].end);
        }
    }
    for (t = 0; t < n; ++t) {
        if (bands[t].status != 0 && status == 0) status = bands[t].status;
    }
    return status;
}

/* ------------------------------------------------------------------ */
/* Tracers carried by one flow.                                        */

typedef struct {
    const int64_t *donor;
    const double *volume;
    const double *keep;
    const double *area;
    const int64_t *starts;
    const double *source;
    double *target;
    int64_t cells;
    int64_t tracers;
    int64_t steps;
    int64_t reach;
} cvx_flow_args;

/* One substep for cells [first, last) and `k` tracers. The planes are
 * packed cell-major (tracer t of cell c at [c * k + t]); `from` holds cell
 * `from_base` at its start and `to` cell `to_base`, so a band can step a
 * private window of the carrier. Each tracer's arithmetic is the reference
 * recurrence term for term: its own accumulator, from 0.0, adds
 * volume * donor in edge order, then `keep * q + acc / area`. Inlined with a
 * constant `k` for the common counts, so the accumulators stay in registers. */
static inline void cvx_step_cells(const cvx_flow_args *a, const double *from,
                                  int64_t from_base, double *to, int64_t to_base,
                                  int64_t first, int64_t last, const int64_t k) {
    for (int64_t c = first; c < last; ++c) {
        const int64_t begin = a->starts[c];
        const int64_t end = a->starts[c + 1];
        double acc[CVX_MAX_TRACERS];
        for (int64_t t = 0; t < k; ++t) acc[t] = 0.0;
        for (int64_t i = begin; i < end; ++i) {
            const double *donor = from + (a->donor[i] - from_base) * k;
            const double moved = a->volume[i];
            for (int64_t t = 0; t < k; ++t) acc[t] += moved * donor[t];
        }
        const double kept = a->keep[c];
        const double cell_area = a->area[c];
        const double *own = from + (c - from_base) * k;
        double *out = to + (c - to_base) * k;
        for (int64_t t = 0; t < k; ++t) out[t] = kept * own[t] + acc[t] / cell_area;
    }
}

static void cvx_step(const cvx_flow_args *a, const double *from, int64_t from_base,
                     double *to, int64_t to_base, int64_t first, int64_t last) {
    switch (a->tracers) {
    case 1: cvx_step_cells(a, from, from_base, to, to_base, first, last, 1); break;
    case 2: cvx_step_cells(a, from, from_base, to, to_base, first, last, 2); break;
    case 3: cvx_step_cells(a, from, from_base, to, to_base, first, last, 3); break;
    case 4: cvx_step_cells(a, from, from_base, to, to_base, first, last, 4); break;
    default:
        cvx_step_cells(a, from, from_base, to, to_base, first, last, a->tracers);
        break;
    }
}

/* `steps` substeps for the band [b0, b1), from the shared `source` to the
 * shared `target`.
 *
 * One substep a call would read every edge, volume and cell term from memory
 * once per substep, and with four seasons in flight that traffic, not the
 * arithmetic, is what a substep waits on. So a band carries several substeps
 * per pass. A cell's next value needs only cells within `reach` of it (the
 * largest |donor - receiver| of any edge), so substep s of the pass is computed
 * on the band widened by (steps - s) * reach on each side: those extra cells
 * are computed again by the neighbouring band too, from the same inputs by the
 * same instructions, so both copies are identical, and only [b0, b1) of the
 * last substep is written to `target`. Within the pass the substeps run as a
 * wavefront, substep s one `lag` behind substep s - 1, so every value a cell
 * reads was finished moments earlier and is still in cache; two private
 * planes suffice, because a substep only overwrites what the one behind it has
 * finished reading.
 *
 * Returns 0, or 2 when the private planes could not be allocated. */
static int cvx_block_band(const void *data, int64_t b0, int64_t b1) {
    const cvx_flow_args *a = (const cvx_flow_args *)data;
    const int64_t steps = a->steps;
    const int64_t reach = a->reach;
    const int64_t n = a->cells;
    const int64_t k = a->tracers;
    if (steps == 1) {
        cvx_step(a, a->source, 0, a->target, 0, b0, b1);
        return 0;
    }
    const int64_t lo = b0 - (steps - 1) * reach > 0 ? b0 - (steps - 1) * reach : 0;
    const int64_t hi = b1 + (steps - 1) * reach < n ? b1 + (steps - 1) * reach : n;
    const int64_t span = hi - lo;
    double *scratch = (double *)malloc((size_t)(2 * span * k) * sizeof(double));
    if (scratch == NULL) return 2;
    double *planes[2];
    planes[0] = scratch;
    planes[1] = scratch + span * k;
    const int64_t chunk = CVX_WAVE_CELLS;
    const int64_t lag = (reach + chunk - 1) / chunk;
    const int64_t chunks = (span + chunk - 1) / chunk;
    for (int64_t j = 0; j < chunks + (steps - 1) * lag; ++j) {
        for (int64_t s = 1; s <= steps; ++s) {
            const int64_t at = j - (s - 1) * lag;
            if (at < 0 || at >= chunks) continue;
            int64_t first = lo + at * chunk;
            int64_t last = first + chunk < hi ? first + chunk : hi;
            const int64_t widen = (steps - s) * reach;
            if (first < b0 - widen) first = b0 - widen;
            if (last > b1 + widen) last = b1 + widen;
            if (first >= last) continue;
            const double *from = s == 1 ? a->source : planes[(s - 2) % 2];
            const int64_t from_base = s == 1 ? 0 : lo;
            double *to = s == steps ? a->target : planes[(s - 1) % 2];
            const int64_t to_base = s == steps ? 0 : lo;
            cvx_step(a, from, from_base, to, to_base, first, last);
        }
    }
    free(scratch);
    return 0;
}

/* `steps` substeps of the recurrence for `tracers` tracers carried by one
 * flow, from `source` to `target` (never the same array: every cell must read
 * the substep's starting humidity, exactly as np.bincount accumulates every
 * edge before `q` is reassigned).
 *
 * The planes are packed cell-major: tracer t of cell c is at
 * [c * tracers + t], so the gather from each donor reads every tracer in one
 * cache line. `reach` is the largest |donor - receiver| of any edge; it must
 * be exact or larger. `threads` bands the cells.
 *
 * Returns 0; 1 when the arguments are out of range; 2 when memory ran out
 * (`target` is then incomplete and the caller must take its own path). */
CVX_EXPORT int cvx_substeps_packed_threads(
        const int64_t *donor, const double *volume, const double *keep,
        const double *area, const int64_t *starts, const double *source,
        double *target, int64_t cells, int64_t tracers, int64_t steps,
        int64_t reach, int threads) {
    cvx_flow_args args;
    if (tracers < 1 || tracers > CVX_MAX_TRACERS || steps < 1 || reach < 0
            || cells < 0) {
        return 1;
    }
    args.donor = donor;
    args.volume = volume;
    args.keep = keep;
    args.area = area;
    args.starts = starts;
    args.source = source;
    args.target = target;
    args.cells = cells;
    args.tracers = tracers;
    args.steps = steps;
    args.reach = reach;
    return cvx_run_bands(cvx_block_band, &args, cells, threads, CVX_MIN_BAND_CELLS);
}

/* ------------------------------------------------------------------ */
/* Between the grid and the carrier.                                   */

typedef struct {
    const double *const *fields;
    const double *grid_area;
    const int64_t *order;
    const int64_t *members;
    const double *area;
    double *packed;
    int64_t tracers;
} cvx_gather_args;

static int cvx_gather_band(const void *data, int64_t first, int64_t last) {
    const cvx_gather_args *a = (const cvx_gather_args *)data;
    const int64_t k = a->tracers;
    for (int64_t c = first; c < last; ++c) {
        const int64_t begin = a->members[c];
        const int64_t end = a->members[c + 1];
        for (int64_t t = 0; t < k; ++t) {
            const double *field = a->fields[t];
            double acc = 0.0;
            for (int64_t i = begin; i < end; ++i) {
                const int64_t g = a->order[i];
                const double weight = field[g] * a->grid_area[g];
                acc += weight;
            }
            a->packed[c * k + t] = acc / a->area[c];
        }
    }
    return 0;
}

/* The carrier's humidity from `tracers` grid planes, packed cell-major:
 *
 *     q = np.bincount(cells, weights=field * grid_area, minlength=n) / area
 *
 * `order[members[c]:members[c+1]]` are the grid cells of carrier cell c in
 * ascending order, so each sum runs in exactly np.bincount's order; each
 * weight is the product, rounded, before it is added. `threads` bands the
 * carrier cells. Returns 0, or 1 when the arguments are out of range. */
CVX_EXPORT int cvx_gather_packed_threads(const double *const *fields,
                                         const double *grid_area,
                                         const int64_t *order,
                                         const int64_t *members,
                                         const double *area, double *packed,
                                         int64_t carriers, int64_t tracers,
                                         int threads) {
    cvx_gather_args args;
    if (tracers < 1 || tracers > CVX_MAX_TRACERS || carriers < 0) return 1;
    args.fields = fields;
    args.grid_area = grid_area;
    args.order = order;
    args.members = members;
    args.area = area;
    args.packed = packed;
    args.tracers = tracers;
    return cvx_run_bands(cvx_gather_band, &args, carriers, threads,
                         CVX_MIN_BAND_CELLS);
}

typedef struct {
    const double *packed;
    const int64_t *cells;
    double *const *outs;
    int64_t tracers;
} cvx_scatter_args;

static int cvx_scatter_band(const void *data, int64_t first, int64_t last) {
    const cvx_scatter_args *a = (const cvx_scatter_args *)data;
    const int64_t k = a->tracers;
    for (int64_t t = 0; t < k; ++t) {
        double *out = a->outs[t];
        for (int64_t g = first; g < last; ++g) {
            out[g] = a->packed[a->cells[g] * k + t];
        }
    }
    return 0;
}

/* Each grid cell takes its carrier cell's value, `q[cells]`, for each of
 * `tracers` packed tracers. `threads` bands the grid cells. */
CVX_EXPORT int cvx_scatter_packed_threads(const double *packed,
                                          const int64_t *cells,
                                          double *const *outs, int64_t grid_cells,
                                          int64_t tracers, int threads) {
    cvx_scatter_args args;
    if (tracers < 1 || tracers > CVX_MAX_TRACERS || grid_cells < 0) return 1;
    args.packed = packed;
    args.cells = cells;
    args.outs = outs;
    args.tracers = tracers;
    return cvx_run_bands(cvx_scatter_band, &args, grid_cells, threads,
                         CVX_MIN_BAND_CELLS);
}

/* ------------------------------------------------------------------ */
/* Symmetric pair exchange on the grid.                                */

typedef struct {
    const double *const *sources;
    double *const *targets;
    int64_t tracers;
    const double *cx;
    const double *cy;
    const double *retain;
    const double *area;
    int64_t h;
    int64_t w;
    int64_t o;
} cvx_exchange_args;

static int cvx_exchange_band(const void *data, int64_t first, int64_t last) {
    const cvx_exchange_args *a = (const cvx_exchange_args *)data;
    const int64_t h = a->h;
    const int64_t w = a->w;
    const int64_t o = a->o;
    const double *cy = a->cy;
    const int64_t ox = ((o % w) + w) % w;
    for (int64_t j = first; j < last; ++j) {
        const double *crow = a->cx + j * w;
        const int has_south = cy != NULL && j + o < h;
        const int has_north = cy != NULL && j - o >= 0;
        for (int64_t i = 0; i < w; ++i) {
            int64_t east = i + ox;
            if (east >= w) east -= w;
            int64_t west = i - ox;
            if (west < 0) west += w;
            const int64_t k = j * w + i;
            for (int64_t t = 0; t < a->tracers; ++t) {
                const double *source = a->sources[t];
                const double *row = source + j * w;
                double east_in = crow[i] * row[east];
                double west_in = crow[west] * row[west];
                double incoming = 0.0 + (east_in + west_in);
                if (has_south) {
                    incoming = incoming + cy[j * w + i] * source[(j + o) * w + i];
                }
                if (has_north) {
                    incoming = incoming + cy[(j - o) * w + i] * source[(j - o) * w + i];
                }
                a->targets[t][k] = source[k] * a->retain[k] + incoming / a->area[k];
            }
        }
    }
    return 0;
}

/* One offset of world/moisture_transport.py `exchange_mix`, on an h x w
 * row-major grid that wraps in longitude and is closed at the poles:
 *
 *     incoming = 0 + (cx * out[j, i+o] + cx[j, i-o] * out[j, i-o])
 *     incoming[:-o] += cy * out[o:];  incoming[o:] += cy * out[:-o]
 *     target   = out * retain + incoming / area
 *
 * `cx[j, i]` is the conductance of the link from (j, i) to (j, i+o), `cy[j]`
 * row (j, i)'s to (j+o, i) (absent, NULL, when o >= h), and `retain` is
 * 1 - outgoing / area, which depends only on the grid and is built once in
 * NumPy. The terms are added in exactly the order the NumPy expression adds
 * them, including the leading zero, so the result is bit for bit the same.
 *
 * `tracers` fields (`sources[t]` to `targets[t]`, never the same array) are
 * mixed in one pass, reading the grid's conductances once for all of them;
 * each field's arithmetic is the single-field form's exactly. `threads` bands
 * the rows. Returns 0, or 1 when the arguments are out of range. */
CVX_EXPORT int cvx_exchange_offset_threads(const double *const *sources,
                                           double *const *targets, int64_t tracers,
                                           const double *cx, const double *cy,
                                           const double *retain, const double *area,
                                           int64_t h, int64_t w, int64_t o,
                                           int threads) {
    cvx_exchange_args args;
    int64_t min_rows;
    if (tracers < 1 || tracers > CVX_MAX_TRACERS || h < 0 || w < 1) return 1;
    args.sources = sources;
    args.targets = targets;
    args.tracers = tracers;
    args.cx = cx;
    args.cy = cy;
    args.retain = retain;
    args.area = area;
    args.h = h;
    args.w = w;
    args.o = o;
    min_rows = (CVX_MIN_BAND_CELLS + w - 1) / w;
    return cvx_run_bands(cvx_exchange_band, &args, h, threads, min_rows);
}

/* ------------------------------------------------------------------ */
/* River courses: the climbing walks of world/river_course.py.         */
/* ------------------------------------------------------------------ */

/* The river-course search asks, thousands of times a world, whether a
 * drawn polyline climbs into a cell it has not crossed before. Its Python
 * forms are `_climbing_walk` (exact: every cell interior each segment
 * crosses) and `_climbing_cells` (the course sampled every `step` cells).
 * The two routines below are those functions line for line: the same
 * double arithmetic in the same order (no FMA, see the build flags),
 * Python's floor and modulo, and math.ulp, so every cell visited and every
 * climb found is the one the Python finds. They keep no state between
 * calls and run on the calling thread. world/river_kernel.py loads them;
 * `cvx_river_version` lets it refuse a library built from other source. */

#define CVX_RIVER_VERSION 1

CVX_EXPORT int cvx_river_version(void) {
    return CVX_RIVER_VERSION;
}

/* A set of flat cell indices (all >= 0), open addressing; -1 is empty. */
typedef struct {
    int64_t *keys;
    int64_t mask;
    int64_t used;
} cvx_cellset;

static int cvx_set_init(cvx_cellset *set, int64_t expected) {
    int64_t size = 64;
    while (size < 2 * expected) size *= 2;
    set->keys = (int64_t *)malloc((size_t)size * sizeof(int64_t));
    if (!set->keys) return 1;
    memset(set->keys, 0xff, (size_t)size * sizeof(int64_t));
    set->mask = size - 1;
    set->used = 0;
    return 0;
}

static int64_t cvx_set_slot(const cvx_cellset *set, int64_t key) {
    uint64_t mixed = (uint64_t)key * 0x9E3779B97F4A7C15ULL;
    int64_t slot = (int64_t)(mixed >> 24) & set->mask;
    while (set->keys[slot] != -1 && set->keys[slot] != key) slot = (slot + 1) & set->mask;
    return slot;
}

static int cvx_set_has(const cvx_cellset *set, int64_t key) {
    return set->keys[cvx_set_slot(set, key)] == key;
}

/* 1 when added, 0 when already present, -1 when out of memory. */
static int cvx_set_add(cvx_cellset *set, int64_t key) {
    int64_t slot = cvx_set_slot(set, key);
    if (set->keys[slot] == key) return 0;
    set->keys[slot] = key;
    set->used += 1;
    if (2 * set->used > set->mask) {
        int64_t old_size = set->mask + 1, i;
        int64_t *old = set->keys;
        if (cvx_set_init(set, old_size)) {
            set->keys = old;
            return -1;
        }
        for (i = 0; i < old_size; ++i) {
            if (old[i] != -1) {
                set->keys[cvx_set_slot(set, old[i])] = old[i];
                set->used += 1;
            }
        }
        free(old);
    }
    return 1;
}

/* Python's math.ulp for a finite x. */
static double cvx_ulp(double x) {
    double next;
    x = fabs(x);
    next = nextafter(x, INFINITY);
    if (isinf(next)) return x - nextafter(x, -INFINITY);
    return next - x;
}

/* Python's math.floor(v) % w for a finite v and w > 0. */
static int64_t cvx_column(double v, int64_t w) {
    int64_t c = (int64_t)floor(v) % w;
    return c < 0 ? c + w : c;
}

/* min(h - 1, max(0, math.floor(v))). */
static int64_t cvx_row(double v, int64_t h) {
    double r = floor(v);
    if (r < 0.0) return 0;
    if (r > (double)(h - 1)) return h - 1;
    return (int64_t)r;
}

static int cvx_compare_doubles(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

typedef struct {
    const float *z;
    const uint8_t *ground;
    const uint8_t *wet;
    cvx_cellset crossed;
    int64_t previous;  /* -1 before the first cell */
    int64_t *out_index;
    int64_t *out_cell;
    int64_t cap;
    int64_t found;
    int failed;
} cvx_walk;

/* `climbs(current)` of _climbing_walk: whether stepping onto `cell` climbs;
 * the walk then stands on it. */
static int cvx_walk_step(cvx_walk *walk, int64_t cell) {
    int64_t previous = walk->previous;
    int rising = 0;
    if (previous >= 0) {
        rising = !cvx_set_has(&walk->crossed, cell)
                 && walk->ground[previous] && walk->ground[cell]
                 && !walk->wet[previous] && !walk->wet[cell]
                 && (double)walk->z[cell] - (double)walk->z[previous] > .001;
        if (cvx_set_add(&walk->crossed, previous) < 0) walk->failed = 1;
    }
    walk->previous = cell;
    return rising;
}

static void cvx_walk_found(cvx_walk *walk, int64_t index) {
    if (walk->found < walk->cap) {
        walk->out_index[walk->found] = index;
        walk->out_cell[walk->found] = walk->previous;
    }
    walk->found += 1;
}

/* _climbing_walk over `n` (x, y) points: each segment index and flat cell
 * where the course climbs into a cell not crossed before, in order. Writes
 * at most `cap` of them and returns how many there are (with `first_only`,
 * it stops at the first): -1 for a non-finite point or a bad grid, -2 when
 * memory runs out. */
CVX_EXPORT int64_t cvx_river_climbs(const double *points, int64_t n,
                                    const float *z, const uint8_t *ground,
                                    const uint8_t *wet, int64_t h, int64_t w,
                                    int first_only, int64_t *out_index,
                                    int64_t *out_cell, int64_t cap) {
    double *xs, *ys, *times = NULL;
    double half = (double)w / 2.0, top = (double)h;
    int64_t i, j, index, times_cap = 0;
    cvx_walk walk;
    if (n < 0 || h < 1 || w < 1) return -1;
    for (i = 0; i < 2 * n; ++i) {
        if (!isfinite(points[i])) return -1;
    }
    if (n == 0) return 0;
    xs = (double *)malloc((size_t)(2 * n) * sizeof(double));
    if (!xs) return -2;
    ys = xs + n;
    for (i = 0; i < n; ++i) {
        xs[i] = points[2 * i];
        ys[i] = points[2 * i + 1];
    }
    /* Accept wrapped saved geometry as well as the unwrapped live spline:
     * every later point is shifted once per jump, as the Python does. */
    for (i = 1; i < n; ++i) {
        double dx = xs[i] - xs[i - 1];
        if (dx > half) {
            for (j = i; j < n; ++j) xs[j] -= (double)w;
        } else if (dx < -half) {
            for (j = i; j < n; ++j) xs[j] += (double)w;
        }
    }
    walk.z = z;
    walk.ground = ground;
    walk.wet = wet;
    walk.previous = -1;
    walk.out_index = out_index;
    walk.out_cell = out_cell;
    walk.cap = cap;
    walk.found = 0;
    walk.failed = 0;
    if (cvx_set_init(&walk.crossed, 2 * n)) {
        free(xs);
        return -2;
    }
#define CVX_CELL(x, y) (cvx_row((y), h) * w + cvx_column((x), w))
#define CVX_DONE() (walk.failed || (first_only && walk.found))
    if (cvx_walk_step(&walk, CVX_CELL(xs[0], ys[0]))) cvx_walk_found(&walk, 0);
    for (index = 0; index + 1 < n && !CVX_DONE(); ++index) {
        double ax = xs[index], ay = ys[index], bx = xs[index + 1], by = ys[index + 1];
        double dx, dy, scale, reach, tolerance, last;
        int64_t count = 2, need = 2, k, axis;
        /* A segment on a pole is one physical point, not a trip through
         * the neighbouring latitude row. */
        if (ay == by && (ay == 0.0 || ay == top)) continue;
        dx = bx - ax;
        dy = by - ay;
        /* Room for 0, 1 and every boundary either axis crosses. */
        for (axis = 0; axis < 2; ++axis) {
            double start = axis ? ay : ax, stop = axis ? by : bx;
            double low = start < stop ? start : stop, high = start < stop ? stop : start;
            int64_t span = (int64_t)ceil(high) - ((int64_t)floor(low) + 1);
            if (span > 0) need += span;
        }
        if (need > times_cap) {
            double *grown = (double *)realloc(times, (size_t)need * sizeof(double));
            if (!grown) {
                walk.failed = 1;
                break;
            }
            times = grown;
            times_cap = need;
        }
        times[0] = 0.0;
        times[1] = 1.0;
        for (axis = 0; axis < 2; ++axis) {
            double start = axis ? ay : ax, stop = axis ? by : bx, step = axis ? dy : dx;
            double low, high;
            int64_t boundary, end;
            if (fabs(step) < 1e-14) continue;
            low = start < stop ? start : stop;
            high = start < stop ? stop : start;
            end = (int64_t)ceil(high);
            for (boundary = (int64_t)floor(low) + 1; boundary < end; ++boundary) {
                double t = ((double)boundary - start) / step;
                if (0 < t && t < 1) times[count++] = t;
            }
        }
        if (count <= 16) {
            for (k = 1; k < count; ++k) {
                double value = times[k];
                int64_t m = k - 1;
                while (m >= 0 && times[m] > value) {
                    times[m + 1] = times[m];
                    --m;
                }
                times[m + 1] = value;
            }
        } else {
            qsort(times, (size_t)count, sizeof(double), cvx_compare_doubles);
        }
        /* Coalesce only floating-point corner slivers within coordinate
         * ULPs: max(1., |ax|, |ay|, |bx|, |by|) and max(|dx|, |dy|, 1e-14). */
        scale = 1.0;
        if (fabs(ax) > scale) scale = fabs(ax);
        if (fabs(ay) > scale) scale = fabs(ay);
        if (fabs(bx) > scale) scale = fabs(bx);
        if (fabs(by) > scale) scale = fabs(by);
        reach = fabs(dx);
        if (fabs(dy) > reach) reach = fabs(dy);
        if (1e-14 > reach) reach = 1e-14;
        tolerance = 4 * cvx_ulp(scale) / reach;
        last = times[0];
        for (k = 1; k < count && !CVX_DONE(); ++k) {
            double middle;
            if (!(times[k] - last > tolerance)) continue;
            middle = (last + times[k]) / 2;
            last = times[k];
            if (cvx_walk_step(&walk, CVX_CELL(ax + dx * middle, ay + dy * middle)))
                cvx_walk_found(&walk, index);
        }
    }
    if (!CVX_DONE() && cvx_walk_step(&walk, CVX_CELL(xs[n - 1], ys[n - 1])))
        cvx_walk_found(&walk, n >= 2 ? n - 2 : 0);
#undef CVX_DONE
#undef CVX_CELL
    free(walk.crossed.keys);
    free(times);
    free(xs);
    return walk.failed ? -2 : walk.found;
}

/* _climbing_cells over `n` >= 2 points: the course sampled every `step`
 * cells, and each segment and flat cell where it climbs into a cell it has
 * not been in before, in order. Writes at most `cap` and returns how many
 * there are: -1 for a non-finite point, fewer than two points or a bad
 * grid, -2 when memory runs out. */
CVX_EXPORT int64_t cvx_river_climbing_cells(const double *points, int64_t n,
                                            const float *z, const uint8_t *ground,
                                            const uint8_t *wet, int64_t h, int64_t w,
                                            double step, int64_t *out_segment,
                                            int64_t *out_cell, int64_t cap) {
    cvx_cellset seen;
    int64_t segment, k, found = 0, previous = -1;
    if (n < 2 || h < 1 || w < 1) return -1;
    for (k = 0; k < 2 * n; ++k) {
        if (!isfinite(points[k])) return -1;
    }
    if (cvx_set_init(&seen, 4 * n)) return -2;
    /* Every sample, then the last point (as the last segment's). */
    for (segment = 0; segment < n; ++segment) {
        double ax = points[2 * segment], ay = points[2 * segment + 1];
        double dx = 0.0, dy = 0.0;
        int64_t count = 1, at = segment;
        if (segment + 1 < n) {
            double length;
            dx = points[2 * segment + 2] - ax;
            dy = points[2 * segment + 3] - ay;
            length = sqrt(dx * dx + dy * dy);
            count = (int64_t)ceil(length / step);
            if (count < 1) count = 1;
        } else {
            at = n - 2;
        }
        for (k = 0; k < count; ++k) {
            double t = (double)k / (double)count;
            double x = segment + 1 < n ? ax + dx * t : ax;
            double y = segment + 1 < n ? ay + dy * t : ay;
            int64_t cell = cvx_row(y, h) * w + cvx_column(x, w);
            int fresh;
            if (cell == previous) continue;
            fresh = cvx_set_add(&seen, cell);
            if (fresh < 0) {
                free(seen.keys);
                return -2;
            }
            if (fresh && previous >= 0 && ground[cell] && ground[previous]
                    && !wet[cell] && !wet[previous]
                    && (double)z[cell] - (double)z[previous] > .001) {
                if (found < cap) {
                    out_segment[found] = at;
                    out_cell[found] = cell;
                }
                found += 1;
            }
            previous = cell;
        }
    }
    free(seen.keys);
    return found;
}

/* _room_within: for each of `n` points, the largest of the ascending
 * `steps` (all of them before it too) by which the point moved along
 * `side` times its normal stays in `cells` (flat indices, sorted and
 * unique, at least one), else 0. The move is points + normal * (side * t),
 * the cell `_cells_under`'s. Returns 0, or 1 for a non-finite input or a
 * bad grid. */
CVX_EXPORT int cvx_river_room(const double *points, const double *normal,
                              const double *side, int64_t n, const int64_t *cells,
                              int64_t count, const double *steps, int64_t taken,
                              int64_t h, int64_t w, double *room) {
    int64_t i, k;
    if (h < 1 || w < 1 || count < 1) return 1;
    for (i = 0; i < 2 * n; ++i) {
        if (!isfinite(points[i]) || !isfinite(normal[i])) return 1;
    }
    for (i = 0; i < n; ++i) {
        if (!isfinite(side[i])) return 1;
    }
    for (k = 0; k < taken; ++k) {
        if (!isfinite(steps[k])) return 1;
    }
    for (i = 0; i < n; ++i) {
        double best = 0.0;
        for (k = 0; k < taken; ++k) {
            double shift = side[i] * steps[k];
            double x = points[2 * i] + normal[2 * i] * shift;
            double y = points[2 * i + 1] + normal[2 * i + 1] * shift;
            int64_t cell = cvx_row(y, h) * w + cvx_column(x, w);
            int64_t low = 0, high = count;
            /* np.searchsorted (left) then the equality test. */
            while (low < high) {
                int64_t middle = low + (high - low) / 2;
                if (cells[middle] < cell) low = middle + 1;
                else high = middle;
            }
            if (low >= count || cells[low] != cell) break;
            best = steps[k];
        }
        room[i] = best;
    }
    return 0;
}

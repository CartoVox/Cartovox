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
 * `long` is 32 bits on Windows, where it would read every index wrongly. A
 * flow's own `starts[]` and `donor[]` are int32_t (CVX_FLOW_INDEX_BYTES): four
 * seasons hold six flows each, and a carrier never has 2^31 edges.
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
 * nothing but the time. Each started thread takes the calling thread's
 * floating-point environment first: POSIX threads inherit it but Win32
 * threads start from the default, and a library that set flush-to-zero in
 * the caller would otherwise round the bands differently.
 */
#include <fenv.h>
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32)
/* Only the thread calls are wanted, and without these <windows.h> also
 * defines min and max as macros. */
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
/* <windows.h> defines `near` and `far` as empty macros (16-bit pointer
 * qualifiers), which turns a variable called `near` into a syntax error. */
#undef near
#undef far
#else
#include <pthread.h>
#endif

/* No contraction, whatever the command line says. The build passes
 * -ffp-contract=off (MSVC: /fp:precise), but a hand build without it
 * contracts on arm64 (GCC's default is "fast", clang's "on"), and MSVC
 * before Visual Studio 2022 contracted under /fp:precise too. The explicit
 * fma() calls of the river kernel are unaffected. */
#if defined(__clang__)
#pragma STDC FP_CONTRACT OFF
#elif defined(__GNUC__)
#pragma GCC optimize("fp-contract=off")
#elif defined(_MSC_VER)
#pragma fp_contract(off)
#endif

/* Every double operation must round to double as NumPy's do. x87 code
 * (32-bit x86 without SSE2) keeps intermediates wider, so such a build is
 * refused and the app takes its NumPy path. */
#if defined(__FLT_EVAL_METHOD__) && (__FLT_EVAL_METHOD__ == 1 || __FLT_EVAL_METHOD__ == 2)
#error "the kernel needs double arithmetic evaluated in double (SSE2 or better)"
#endif
#if defined(_M_IX86) && (!defined(_M_IX86_FP) || _M_IX86_FP < 2)
#error "the kernel needs /arch:SSE2 or better on 32-bit x86"
#endif

/* The entry points world/transport_kernel.py looks up by name. MSVC
 * exports nothing from a DLL unless told to, and a library without them
 * cannot be used at all. */
#if defined(_WIN32)
#define CVX_EXPORT __declspec(dllexport)
#elif defined(__GNUC__)
#define CVX_EXPORT __attribute__((visibility("default")))
#else
#define CVX_EXPORT
#endif

/* A plane a loop writes that nothing else it reads overlaps. */
#if defined(_MSC_VER)
#define CVX_RESTRICT __restrict
#else
#define CVX_RESTRICT restrict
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

/* The width of a flow's `starts[]` and `donor[]` entries, in bytes. The
 * Python side refuses a library that reads them at any other width. */
#define CVX_FLOW_INDEX_BYTES 4
CVX_EXPORT int cvx_transport_flow_index_bytes(void) {
    return CVX_FLOW_INDEX_BYTES;
}

/* ------------------------------------------------------------------ */
/* Bands: contiguous ranges of cells or rows, shared out between threads.  */

/* A band's work. Returns 0, or nonzero when it could not run. */
typedef int (*cvx_body)(const void *args, int64_t begin, int64_t end);

/* Bands per thread a call is cut into. Threads take the next band as they
 * finish one. The cut is exactly the one a call split over `threads * split`
 * threads would make, so every value is the same for any split (the band
 * comment above). The default is one band per thread: on 5 Dec 2026, Full
 * builds on a Core Ultra 9 275HX (8 performance + 16 efficiency cores) took a
 * median 196 s at 1 and 220 s at 4, and an M5 Pro was ~3% slower at 4 too.
 * Smaller bands cost more in cache and handoffs than they won back from the
 * slow cores. ATLAS_TRANSPORT_SPLIT sets it, for measuring. */
#define CVX_MAX_BAND_SPLIT 16
static int cvx_band_split = 1;

CVX_EXPORT void cvx_set_band_split(int split) {
    cvx_band_split = split < 1 ? 1 : (split > CVX_MAX_BAND_SPLIT ? CVX_MAX_BAND_SPLIT : split);
}

CVX_EXPORT int cvx_get_band_split(void) {
    return cvx_band_split;
}

typedef struct {
    cvx_body body;
    const void *args;
    int64_t count;
    int64_t bands;
    volatile int64_t next;   /* the next band not yet taken */
    int *status;             /* one per band */
    const fenv_t *env;       /* the calling thread's */
} cvx_bands;

static int64_t cvx_take_band(volatile int64_t *next) {
#if defined(_WIN32)
    return (int64_t)InterlockedIncrement64((volatile LONG64 *)next) - 1;
#else
    return __atomic_fetch_add(next, 1, __ATOMIC_RELAXED);
#endif
}

static void cvx_work_bands(cvx_bands *work) {
    for (;;) {
        const int64_t b = cvx_take_band(&work->next);
        if (b >= work->bands) return;
        work->status[b] = work->body(work->args, work->count * b / work->bands,
                                     work->count * (b + 1) / work->bands);
    }
}

#if defined(_WIN32)
static DWORD WINAPI cvx_band_main(LPVOID data) {
    cvx_bands *work = (cvx_bands *)data;
    fesetenv(work->env);
    cvx_work_bands(work);
    return 0;
}
#else
static void *cvx_band_main(void *data) {
    cvx_bands *work = (cvx_bands *)data;
    fesetenv(work->env);
    cvx_work_bands(work);
    return NULL;
}
#endif

/* Run body(args, begin, end) over [0, count) on at most `threads` threads,
 * in bands of at least `min_band` items each; the caller works too. A thread
 * that cannot be started leaves its bands to the others, which changes
 * nothing but the time. Returns the nonzero status of the first band (in
 * order) that had one, or 0. */
static int cvx_run_bands(cvx_body body, const void *args, int64_t count,
                         int threads, int64_t min_band) {
    int status_of[CVX_MAX_THREADS * CVX_MAX_BAND_SPLIT];
#if defined(_WIN32)
    HANDLE handles[CVX_MAX_THREADS];
#else
    pthread_t handles[CVX_MAX_THREADS];
#endif
    int started[CVX_MAX_THREADS];
    cvx_bands work;
    fenv_t env;
    int64_t n = threads;
    int64_t bands;
    int64_t t;
    if (n > CVX_MAX_THREADS) n = CVX_MAX_THREADS;
    if (min_band < 1) min_band = 1;
    if (n > count / min_band) n = count / min_band;
    if (n <= 1) {
        return count > 0 ? body(args, 0, count) : 0;
    }
    bands = n * cvx_band_split;
    if (bands > count / min_band) bands = count / min_band;
    fegetenv(&env);
    work.body = body;
    work.args = args;
    work.count = count;
    work.bands = bands;
    work.next = 0;
    work.status = status_of;
    work.env = &env;
    for (t = 0; t < bands; ++t) status_of[t] = 0;
    for (t = 1; t < n; ++t) {
#if defined(_WIN32)
        handles[t] = CreateThread(NULL, 0, cvx_band_main, &work, 0, NULL);
        started[t] = handles[t] != NULL;
#else
        started[t] = pthread_create(&handles[t], NULL, cvx_band_main, &work) == 0;
#endif
    }
    cvx_work_bands(&work);
    for (t = 1; t < n; ++t) {
        if (started[t]) {
#if defined(_WIN32)
            WaitForSingleObject(handles[t], INFINITE);
            CloseHandle(handles[t]);
#else
            pthread_join(handles[t], NULL);
#endif
        }
    }
    for (t = 0; t < bands; ++t) {
        if (status_of[t] != 0) return status_of[t];
    }
    return 0;
}

/* ------------------------------------------------------------------ */
/* Tracers carried by one flow.                                        */

typedef struct {
    const int32_t *donor;
    const double *volume;
    const double *keep;
    const double *area;
    const int32_t *starts;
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
        const int32_t *donor, const double *volume, const double *keep,
        const double *area, const int32_t *starts, const double *source,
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

/* One row's cells [i0, i1) of one field, where the eastern neighbour is
 * `de` cells along and the western one `dw` (both constant on a span that
 * does not cross the seam). Split by which rows border it, so each loop is
 * a straight stream the compiler can widen; every cell adds the same terms
 * in the same order as the per-cell form. */
static inline void cvx_exchange_span(int64_t i0, int64_t i1, int64_t de, int64_t dw,
                                     const double *crow, const double *row,
                                     const double *south, const double *cys,
                                     const double *north, const double *cyn,
                                     const double *rrow, const double *arow,
                                     double *CVX_RESTRICT out) {
    int64_t i;
    if (south != NULL && north != NULL) {
        for (i = i0; i < i1; ++i) {
            double incoming = 0.0 + (crow[i] * row[i + de] + crow[i + dw] * row[i + dw]);
            incoming = incoming + cys[i] * south[i];
            incoming = incoming + cyn[i] * north[i];
            out[i] = row[i] * rrow[i] + incoming / arow[i];
        }
    } else if (south != NULL) {
        for (i = i0; i < i1; ++i) {
            double incoming = 0.0 + (crow[i] * row[i + de] + crow[i + dw] * row[i + dw]);
            incoming = incoming + cys[i] * south[i];
            out[i] = row[i] * rrow[i] + incoming / arow[i];
        }
    } else if (north != NULL) {
        for (i = i0; i < i1; ++i) {
            double incoming = 0.0 + (crow[i] * row[i + de] + crow[i + dw] * row[i + dw]);
            incoming = incoming + cyn[i] * north[i];
            out[i] = row[i] * rrow[i] + incoming / arow[i];
        }
    } else {
        for (i = i0; i < i1; ++i) {
            double incoming = 0.0 + (crow[i] * row[i + de] + crow[i + dw] * row[i + dw]);
            out[i] = row[i] * rrow[i] + incoming / arow[i];
        }
    }
}

static int cvx_exchange_band(const void *data, int64_t first, int64_t last) {
    const cvx_exchange_args *a = (const cvx_exchange_args *)data;
    const int64_t h = a->h;
    const int64_t w = a->w;
    const int64_t o = a->o;
    const double *cy = a->cy;
    const int64_t ox = ((o % w) + w) % w;
    /* The row splits where the western neighbour stops wrapping (ox) and
     * the eastern starts (w - ox); between them neither does. */
    int64_t cuts[4];
    int64_t spans = 0, s;
    cuts[spans++] = 0;
    if (ox > 0 && ox < w) cuts[spans++] = ox < w - ox ? ox : w - ox;
    if (ox > 0 && ox < w && w - ox != ox) cuts[spans++] = ox < w - ox ? w - ox : ox;
    cuts[spans] = w;
    for (int64_t j = first; j < last; ++j) {
        const double *crow = a->cx + j * w;
        const double *rrow = a->retain + j * w;
        const double *arow = a->area + j * w;
        const int has_south = cy != NULL && j + o < h;
        const int has_north = cy != NULL && j - o >= 0;
        const double *cys = has_south ? cy + j * w : NULL;
        const double *cyn = has_north ? cy + (j - o) * w : NULL;
        for (int64_t t = 0; t < a->tracers; ++t) {
            const double *row = a->sources[t] + j * w;
            double *out = a->targets[t] + j * w;
            const double *south = has_south ? row + o * w : NULL;
            const double *north = has_north ? row - o * w : NULL;
            for (s = 0; s < spans; ++s) {
                int64_t i0 = cuts[s], i1 = cuts[s + 1];
                /* The span's first cell decides both offsets for all of it. */
                int64_t east = i0 + ox >= w ? -(w - ox) : ox;
                int64_t west = i0 - ox < 0 ? w - ox : -ox;
                if (i0 >= i1) continue;
                cvx_exchange_span(i0, i1, east, west, crow, row, south, cys, north, cyn,
                                  rrow, arow, out);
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

#define CVX_RIVER_VERSION 2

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

/* The courses' arithmetic loops (river version 2): the centripetal
 * Catmull-Rom spline, the floodplain beside a reach, a meandering reach's
 * trials (`_meandered`) and a river's swing let out (`_let_out`), each the
 * Python's NumPy steps element by element, in the same order (no FMA, see
 * the build flags). The transcendental steps (the meanders' own curve, the
 * line's heading, its smoothing) stay in NumPy and are handed in. NumPy's
 * np.interp may or may not fuse its multiply-add, depending on how NumPy
 * itself was compiled; world/river_kernel.py asks NumPy which, and `fused`
 * says so. */

/* np.maximum(x, floor) for a double: x when it is NaN. */
static double cvx_at_least(double x, double floor_value) {
    return (x >= floor_value || isnan(x)) ? x : floor_value;
}

/* np.interp(x, xp, fp) at one point, xp non-decreasing, n >= 1. */
static double cvx_interp_at(double x, const double *xp, const double *fp, int64_t n, int fused) {
    int64_t low = 0, high = n, j;
    double slope, value;
    if (isnan(x)) return x;
    if (x > xp[n - 1]) return fp[n - 1];
    if (x < xp[0]) return fp[0];
    /* The last xp at or below x, as NumPy's guided search finds it. */
    while (low < high) {
        int64_t middle = low + ((high - low) >> 1);
        if (x >= xp[middle]) low = middle + 1;
        else high = middle;
    }
    j = low - 1;
    if (j == n - 1 || xp[j] == x) return fp[j];
    slope = (fp[j + 1] - fp[j]) / (xp[j + 1] - xp[j]);
    value = fused ? fma(slope, x - xp[j], fp[j]) : slope * (x - xp[j]) + fp[j];
    if (isnan(value)) {
        value = fused ? fma(slope, x - xp[j + 1], fp[j + 1]) : slope * (x - xp[j + 1]) + fp[j + 1];
        if (isnan(value) && fp[j] == fp[j + 1]) value = fp[j];
    }
    return value;
}

static int cvx_finite(const double *values, int64_t count) {
    int64_t i;
    for (i = 0; i < count; ++i) {
        if (!isfinite(values[i])) return 0;
    }
    return 1;
}

static void cvx_catmull_core(const double *extended, int64_t n, int64_t samples,
                             const double *u, double *out) {
    int64_t s, k, axis;
    out[0] = extended[2];
    out[1] = extended[3];
    for (s = 0; s + 1 < n; ++s) {
        const double *p0 = extended + 2 * s, *p1 = p0 + 2, *p2 = p0 + 4, *p3 = p0 + 6;
        double d[3], t0, t1, t2, t3;
        for (k = 0; k < 3; ++k) {
            double dx = p0[2 * k + 2] - p0[2 * k], dy = p0[2 * k + 3] - p0[2 * k + 1];
            d[k] = sqrt(cvx_at_least(sqrt(dx * dx + dy * dy), 1e-9));
        }
        t0 = 0.0;
        t1 = t0 + d[0];
        t2 = t1 + d[1];
        t3 = t2 + d[2];
        for (k = 0; k < samples; ++k) {
            double t = t1 + (t2 - t1) * u[k];
            double w01 = (t - t0) / cvx_at_least(t1 - t0, 1e-9);
            double w12 = (t - t1) / cvx_at_least(t2 - t1, 1e-9);
            double w23 = (t - t2) / cvx_at_least(t3 - t2, 1e-9);
            double v02 = (t - t0) / cvx_at_least(t2 - t0, 1e-9);
            double v13 = (t - t1) / cvx_at_least(t3 - t1, 1e-9);
            double *row = out + 2 * (1 + s * samples + k);
            for (axis = 0; axis < 2; ++axis) {
                double a1 = p0[axis] * (1.0 - w01) + p1[axis] * w01;
                double a2 = p1[axis] * (1.0 - w12) + p2[axis] * w12;
                double a3 = p2[axis] * (1.0 - w23) + p3[axis] * w23;
                double b1 = a1 * (1.0 - v02) + a2 * v02;
                double b2 = a2 * (1.0 - v13) + a3 * v13;
                row[axis] = b1 * (1.0 - w12) + b2 * w12;
            }
        }
    }
}

/* `_catmull_rom` of `n` >= 2 points given their `extended` run (n + 2
 * points: the end tangents' points added, as the Python adds them) and
 * u = linspace(0, 1, samples + 1)[1:]: 1 + (n - 1) * samples points into
 * `out`. Returns 0, or 1 for a non-finite input. */
CVX_EXPORT int cvx_river_catmull(const double *extended, int64_t n, int64_t samples,
                                 const double *u, double *out) {
    if (n < 2 || samples < 1) return 1;
    if (!cvx_finite(extended, 2 * (n + 2)) || !cvx_finite(u, samples)) return 1;
    cvx_catmull_core(extended, n, samples, u, out);
    return 0;
}

static int cvx_compare_cells(const void *a, const void *b) {
    int64_t x = *(const int64_t *)a, y = *(const int64_t *)b;
    return (x > y) - (x < y);
}

/* `_floodplain`: the dry neighbours of `cells` (flat, in the grid) no
 * higher than the cell beside them, sorted and unique, into `out` (room for
 * 8 n). Returns how many, or -1 for a cell off the grid. */
CVX_EXPORT int64_t cvx_river_floodplain(const int64_t *cells, int64_t n, const float *z,
                                        const uint8_t *ground, const uint8_t *wet,
                                        const uint8_t *blocked, int64_t h, int64_t w,
                                        int64_t *out) {
    int64_t i, count = 0, kept = 0;
    int dy, dx;
    if (h < 1 || w < 1) return -1;
    for (i = 0; i < n; ++i) {
        if (cells[i] < 0 || cells[i] >= h * w) return -1;
    }
    for (dy = -1; dy <= 1; ++dy) {
        for (dx = -1; dx <= 1; ++dx) {
            if (dy == 0 && dx == 0) continue;
            for (i = 0; i < n; ++i) {
                int64_t row = cells[i] / w, col = cells[i] % w, near_row = row + dy, near_col, near;
                if (near_row < 0 || near_row >= h) continue;
                near_col = (col + dx) % w;
                if (near_col < 0) near_col += w;
                near = near_row * w + near_col;
                if (ground[near] && !wet[near] && z[near] <= z[cells[i]]
                        && !(blocked && blocked[near]))
                    out[count++] = near;
            }
        }
    }
    if (count > 1) qsort(out, (size_t)count, sizeof(int64_t), cvx_compare_cells);
    for (i = 0; i < count; ++i) {
        if (i == 0 || out[i] != out[kept - 1]) out[kept++] = out[i];
    }
    return kept;
}

/* The climbs `cvx_river_climbs` (exact) or `cvx_river_climbing_cells`
 * (sampled every 0.02 cell) finds on a course, into buffers grown as
 * needed. Returns how many, or the walk's -1 / -2. */
static int64_t cvx_course_climbs(const double *points, int64_t n, const float *z,
                                 const uint8_t *ground, const uint8_t *wet, int64_t h, int64_t w,
                                 int exact, int64_t **index, int64_t **cell, int64_t *cap) {
    for (;;) {
        int64_t found = exact
            ? cvx_river_climbs(points, n, z, ground, wet, h, w, 0, *index, *cell, *cap)
            : cvx_river_climbing_cells(points, n, z, ground, wet, h, w, 0.02, *index, *cell, *cap);
        int64_t *grown_index, *grown_cell;
        if (found < 0 || found <= *cap) return found;
        grown_index = (int64_t *)realloc(*index, (size_t)found * sizeof(int64_t));
        if (!grown_index) return -2;
        *index = grown_index;
        grown_cell = (int64_t *)realloc(*cell, (size_t)found * sizeof(int64_t));
        if (!grown_cell) return -2;
        *cell = grown_cell;
        *cap = found;
    }
}

static int cvx_cellset_of(cvx_cellset *set, const int64_t *cells, int64_t count) {
    int64_t i;
    if (cvx_set_init(set, count + 1)) return 1;
    for (i = 0; i < count; ++i) {
        if (cells[i] < 0 || cvx_set_add(set, cells[i]) < 0) return 1;
    }
    return 0;
}

typedef struct {
    int64_t legs, samples, fine, per_leg;
    const uint8_t *blocked, *dry;
    const float *z;
    const uint8_t *ground, *wet;
    cvx_cellset already;
    int64_t h, w;
    int64_t *index, *cell, cap;
    uint8_t *bad;
} cvx_meander;

/* `crossing` of `_meandered`: flags the legs of `trial` whose meanders
 * cross water the course did not, or climb into a cell it did not. */
static int cvx_meander_crossing(cvx_meander *m, const double *trial, int64_t n, int exact) {
    int64_t i, found;
    memset(m->bad, 0, (size_t)m->legs);
    if (m->blocked) {
        for (i = 0; i < n; ++i) {
            int64_t cell = cvx_row(trial[2 * i + 1], m->h) * m->w + cvx_column(trial[2 * i], m->w);
            int64_t leg = i / m->samples;
            if (m->blocked[cell] && m->dry[i]) m->bad[leg < m->legs - 1 ? leg : m->legs - 1] = 1;
        }
    }
    if (m->z) {
        found = cvx_course_climbs(trial, n, m->z, m->ground, m->wet, m->h, m->w, exact,
                                  &m->index, &m->cell, &m->cap);
        if (found < 0) return (int)found;
        for (i = 0; i < found; ++i) {
            int64_t leg = m->index[i] / m->samples;
            if (!cvx_set_has(&m->already, m->cell[i])) m->bad[leg < m->legs - 1 ? leg : m->legs - 1] = 1;
        }
    }
    return 0;
}

/* Keeps the flagged legs with meanders left at either end; whether any. */
static int cvx_meander_keep(cvx_meander *m, const double *share) {
    int64_t i;
    int any = 0;
    for (i = 0; i < m->legs; ++i) {
        m->bad[i] = m->bad[i] && (share[i] > 0.0 || share[i + 1] > 0.0);
        any |= m->bad[i];
    }
    return any;
}

/* `_meandered`'s trials: from shares of the meanders at each routed cell
 * (`share`, legs + 1, changed in place), the course laid on the fine line
 * `base` (legs * samples * fine + 1 points) with its `normal` and `offset`,
 * each leg spread evenly to `samples` points (`even`, linspace(0, 1,
 * samples + 1)); `t` is linspace(0, 1, samples * fine + 1). `points` is the
 * drawn line (legs * samples + 1 points), `dry` where it is not on
 * `blocked`, `already` the cells it climbs into. A NULL `blocked` or `z`
 * leaves that test out. Returns 0 with the course taken in `out` (as
 * `points`), 1 when no trial is taken, -1 for an input it refuses, -2 when
 * memory runs out. */
CVX_EXPORT int cvx_river_meander(const double *base, const double *normal, const double *offset,
                                 int64_t nbase, const double *points, int64_t npoints,
                                 int64_t legs, int64_t samples, int64_t fine, double *share,
                                 const double *t, const double *even, const uint8_t *blocked,
                                 const uint8_t *dry, const float *z, const uint8_t *ground,
                                 const uint8_t *wet, const int64_t *already, int64_t nalready,
                                 int64_t h, int64_t w, int fused, double *out) {
    cvx_meander m;
    double *profile = NULL, *course = NULL, *along = NULL, *leg_x = NULL, *leg_y = NULL;
    int64_t round, rounds, i, k, per_leg;
    int exact = 0, result = 1, status;
    if (legs < 1 || samples < 1 || fine < 1 || h < 1 || w < 1) return -1;
    per_leg = samples * fine;
    if (nbase != legs * per_leg + 1 || npoints != legs * samples + 1) return -1;
    if (!cvx_finite(base, 2 * nbase) || !cvx_finite(normal, 2 * nbase)
            || !cvx_finite(offset, nbase) || !cvx_finite(points, 2 * npoints)
            || !cvx_finite(share, legs + 1) || !cvx_finite(t, per_leg + 1)
            || !cvx_finite(even, samples + 1))
        return -1;
    memset(&m, 0, sizeof(m));
    m.legs = legs;
    m.samples = samples;
    m.fine = fine;
    m.per_leg = per_leg;
    m.blocked = blocked;
    m.dry = dry;
    m.z = z;
    m.ground = ground;
    m.wet = wet;
    m.h = h;
    m.w = w;
    m.cap = npoints + 16;
    profile = (double *)malloc((size_t)nbase * sizeof(double));
    course = (double *)malloc((size_t)(2 * nbase) * sizeof(double));
    along = (double *)malloc((size_t)(3 * (per_leg + 1)) * sizeof(double));
    m.index = (int64_t *)malloc((size_t)m.cap * sizeof(int64_t));
    m.cell = (int64_t *)malloc((size_t)m.cap * sizeof(int64_t));
    m.bad = (uint8_t *)malloc((size_t)legs);
    if (!profile || !course || !along || !m.index || !m.cell || !m.bad
            || cvx_cellset_of(&m.already, already, nalready)) {
        result = -2;
        goto done;
    }
    leg_x = along + per_leg + 1;
    leg_y = leg_x + per_leg + 1;
    rounds = 4 * legs + 8;
    for (round = 0; round < rounds; ++round) {
        for (i = 0; i < legs; ++i) {
            double step = share[i + 1] - share[i];
            for (k = 0; k < per_leg; ++k) profile[i * per_leg + k] = share[i] + step * t[k];
        }
        profile[legs * per_leg] = share[legs];
        /* `laid`: the course, then each leg spread evenly along it. */
        for (k = 0; k < nbase; ++k) {
            double shift = offset[k] * profile[k];
            course[2 * k] = base[2 * k] + normal[2 * k] * shift;
            course[2 * k + 1] = base[2 * k + 1] + normal[2 * k + 1] * shift;
        }
        out[0] = course[0];
        out[1] = course[1];
        for (i = 0; i < legs; ++i) {
            const double *leg = course + 2 * i * per_leg;
            double *row = out + 2 * (1 + i * samples);
            if (share[i] == 0.0 && share[i + 1] == 0.0) {
                memcpy(row, points + 2 * (i * samples + 1), (size_t)(2 * samples) * sizeof(double));
                continue;
            }
            along[0] = 0.0;
            leg_x[0] = leg[0];
            leg_y[0] = leg[1];
            for (k = 1; k <= per_leg; ++k) {
                double dx = leg[2 * k] - leg[2 * k - 2], dy = leg[2 * k + 1] - leg[2 * k - 1];
                along[k] = along[k - 1] + sqrt(dx * dx + dy * dy);
                leg_x[k] = leg[2 * k];
                leg_y[k] = leg[2 * k + 1];
            }
            if (along[per_leg] <= 0.0) {
                for (k = 1; k <= samples; ++k) {
                    row[2 * (k - 1)] = leg[2 * k * fine];
                    row[2 * (k - 1) + 1] = leg[2 * k * fine + 1];
                }
                continue;
            }
            for (k = 1; k <= samples; ++k) {
                double want = even[k] * along[per_leg];
                row[2 * (k - 1)] = cvx_interp_at(want, along, leg_x, per_leg + 1, fused);
                row[2 * (k - 1) + 1] = cvx_interp_at(want, along, leg_y, per_leg + 1, fused);
            }
        }
        status = cvx_meander_crossing(&m, out, npoints, exact);
        if (status < 0) {
            result = status;
            goto done;
        }
        if (!cvx_meander_keep(&m, share)) {
            if (exact) {
                result = 0;
                goto done;
            }
            /* What the quick walk settled on, walked exactly. */
            exact = 1;
            status = cvx_meander_crossing(&m, out, npoints, 1);
            if (status < 0) {
                result = status;
                goto done;
            }
            if (!cvx_meander_keep(&m, share)) {
                result = 0;
                goto done;
            }
        }
        for (i = 0; i < legs; ++i) {
            int64_t end;
            if (!m.bad[i]) continue;
            for (end = i; end <= i + 1; ++end)
                share[end] = share[end] > 0.25 ? share[end] * 0.5 : 0.0;
        }
    }
done:
    free(m.already.keys);
    free(m.bad);
    free(m.cell);
    free(m.index);
    free(along);
    free(course);
    free(profile);
    return result;
}

/* `stretches` of `_let_out` on one drawn line (`dense`, (n - 1) * fine + 1
 * points): flags the stretches it wets or climbs on. */
static int cvx_let_out_flags(const double *dense, int64_t count, int64_t n, int64_t fine,
                             const uint8_t *blocked, const float *z, const uint8_t *ground,
                             const uint8_t *wet, const cvx_cellset *inside, int64_t h, int64_t w,
                             int exact, int64_t **index, int64_t **cell, int64_t *cap,
                             uint8_t *bad) {
    int64_t i, found;
    if (blocked) {
        for (i = 0; i + fine < count; ++i) {
            int64_t at = cvx_row(dense[2 * i + 1], h) * w + cvx_column(dense[2 * i], w);
            if (blocked[at]) bad[i / fine] = 1;
        }
    }
    if (z) {
        found = cvx_course_climbs(dense, count, z, ground, wet, h, w, exact, index, cell, cap);
        if (found < 0) return (int)found;
        for (i = 0; i < found; ++i) {
            int64_t stretch = (*index)[i] / fine;
            if (!cvx_set_has(inside, (*cell)[i])) bad[stretch < n - 2 ? stretch : n - 2] = 1;
        }
    }
    return 0;
}

/* `_let_out`'s shares: how much of `beyond` (a swing off each of `n` >= 2
 * `anchors`) a river may take, each cell's share halved and then dropped
 * where a stretch of the line through the swung anchors (as a spline, `u`
 * = linspace(0, 1, fine + 1)[1:], and straight, `t` = linspace(0, 1, fine
 * + 1)[:-1]) wets or climbs into a cell outside `inside`. A NULL `blocked`
 * or `z` leaves that test out. Returns 0 with the shares in `share`, 1 when
 * none is taken, -1 for an input it refuses, -2 when memory runs out. */
CVX_EXPORT int cvx_river_let_out(const double *anchors, const double *beyond, int64_t n,
                                 int64_t fine, const double *u, const double *t,
                                 const uint8_t *blocked, const float *z, const uint8_t *ground,
                                 const uint8_t *wet, const int64_t *inside, int64_t ninside,
                                 int64_t h, int64_t w, double *share) {
    cvx_cellset held;
    double *trial = NULL, *extended = NULL, *spline = NULL, *straight = NULL;
    int64_t *index = NULL, *cell = NULL, cap, count, round, rounds, i, k;
    uint8_t *bad = NULL;
    int exact = 0, result = 1, status, any, pass;
    if (n < 2 || fine < 1 || h < 1 || w < 1) return -1;
    if (!cvx_finite(anchors, 2 * n) || !cvx_finite(beyond, 2 * n) || !cvx_finite(u, fine)
            || !cvx_finite(t, fine))
        return -1;
    memset(&held, 0, sizeof(held));
    count = (n - 1) * fine + 1;
    cap = count + 16;
    trial = (double *)malloc((size_t)(2 * n) * sizeof(double));
    extended = (double *)malloc((size_t)(2 * (n + 2)) * sizeof(double));
    spline = (double *)malloc((size_t)(4 * count) * sizeof(double));
    index = (int64_t *)malloc((size_t)cap * sizeof(int64_t));
    cell = (int64_t *)malloc((size_t)cap * sizeof(int64_t));
    bad = (uint8_t *)malloc((size_t)(n - 1));
    if (!trial || !extended || !spline || !index || !cell || !bad
            || cvx_cellset_of(&held, inside, ninside)) {
        result = -2;
        goto done;
    }
    straight = spline + 2 * count;
    for (i = 0; i < n; ++i) share[i] = 1.0;
    rounds = 4 * n + 8;
    for (round = 0; round < rounds; ++round) {
        for (i = 0; i < 2 * n; ++i) trial[i] = anchors[i] + beyond[i] * share[i / 2];
        /* `lines`: the spline through the trial anchors, and the straight legs. */
        for (k = 0; k < 2; ++k) {
            extended[k] = trial[k] - (trial[2 + k] - trial[k]);
            extended[2 * (n + 1) + k] = trial[2 * (n - 1) + k]
                                        + (trial[2 * (n - 1) + k] - trial[2 * (n - 2) + k]);
        }
        memcpy(extended + 2, trial, (size_t)(2 * n) * sizeof(double));
        cvx_catmull_core(extended, n, fine, u, spline);
        for (i = 0; i + 1 < n; ++i) {
            for (k = 0; k < fine; ++k) {
                double *row = straight + 2 * (i * fine + k);
                row[0] = trial[2 * i] + (trial[2 * i + 2] - trial[2 * i]) * t[k];
                row[1] = trial[2 * i + 1] + (trial[2 * i + 3] - trial[2 * i + 1]) * t[k];
            }
        }
        straight[2 * (count - 1)] = trial[2 * (n - 1)];
        straight[2 * (count - 1) + 1] = trial[2 * (n - 1) + 1];
        for (pass = 0; pass < 2; ++pass) {
            int walked = pass ? 1 : exact;
            memset(bad, 0, (size_t)(n - 1));
            status = cvx_let_out_flags(spline, count, n, fine, blocked, z, ground, wet, &held,
                                       h, w, walked, &index, &cell, &cap, bad);
            if (status >= 0)
                status = cvx_let_out_flags(straight, count, n, fine, blocked, z, ground, wet,
                                           &held, h, w, walked, &index, &cell, &cap, bad);
            if (status < 0) {
                result = status;
                goto done;
            }
            any = 0;
            for (i = 0; i + 1 < n; ++i) {
                bad[i] = bad[i] && (share[i] > 0.0 || share[i + 1] > 0.0);
                any |= bad[i];
            }
            /* What the quick walk settled on, walked exactly. */
            if (any || exact) break;
            exact = 1;
        }
        if (!any) {
            result = 0;
            goto done;
        }
        for (i = 0; i + 1 < n; ++i) {
            int64_t end;
            if (!bad[i]) continue;
            for (end = i; end <= i + 1; ++end)
                share[end] = share[end] > 0.25 ? share[end] * 0.5 : 0.0;
        }
    }
done:
    free(held.keys);
    free(bad);
    free(cell);
    free(index);
    free(spline);
    free(extended);
    free(trial);
    return result;
}

/* ------------------------------------------------------------------ */
/* Noise: sphere.Noise3D's gradient noise and its fractal sums.       */
/* ------------------------------------------------------------------ */

/* world/sphere.py's Noise3D._sample, fbm and ridged, point by point: the
 * same floor and int32 hashing, the same fade, gradient and interpolation
 * products and sums in the same order (no FMA, see the build flags), so
 * every value is the one NumPy computes. The octave constants (frequency,
 * offset, amplitude) are worked out by the Python and handed in, so they
 * are its own doubles. Points are independent, so a call splits into bands
 * of points and the result is the same for any thread count.
 * world/grid_kernel.py loads them; tests/test_grid_kernel.py compares. */

#define CVX_GRID_VERSION 2

CVX_EXPORT int cvx_grid_version(void) {
    return CVX_GRID_VERSION;
}

static const double cvx_grad3[12][3] = {
    {1, 1, 0}, {-1, 1, 0}, {1, -1, 0}, {-1, -1, 0},
    {1, 0, 1}, {-1, 0, 1}, {1, 0, -1}, {-1, 0, -1},
    {0, 1, 1}, {0, -1, 1}, {0, 1, -1}, {0, -1, -1},
};

static double cvx_fade(double t) {
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0);
}

/* One corner's gradient dotted with the offset to it. */
static double cvx_corner(const int32_t *gradient_of, int32_t hashed, double dx, double dy, double dz) {
    const double *g = cvx_grad3[gradient_of[hashed & 511]];
    return g[0] * dx + g[1] * dy + g[2] * dz;
}

static double cvx_noise_at(const int32_t *p, const int32_t *gradient_of,
                           double x, double y, double z) {
    int32_t xi = (int32_t)floor(x), yi = (int32_t)floor(y), zi = (int32_t)floor(z);
    double xf = x - (double)xi, yf = y - (double)yi, zf = z - (double)zi;
    double u = cvx_fade(xf), v = cvx_fade(yf), w = cvx_fade(zf);
    int32_t px0 = p[xi & 255], px1 = p[(xi + 1) & 255];
    int32_t ya = yi & 255, yb = (yi + 1) & 255;
    int32_t p00 = p[(px0 + ya) & 511], p10 = p[(px1 + ya) & 511];
    int32_t p01 = p[(px0 + yb) & 511], p11 = p[(px1 + yb) & 511];
    int32_t za = zi & 255, zb = (zi + 1) & 255;
    double xf1 = xf - 1.0, yf1 = yf - 1.0, zf1 = zf - 1.0;
    double n000 = cvx_corner(gradient_of, p00 + za, xf, yf, zf);
    double n100 = cvx_corner(gradient_of, p10 + za, xf1, yf, zf);
    double n010 = cvx_corner(gradient_of, p01 + za, xf, yf1, zf);
    double n110 = cvx_corner(gradient_of, p11 + za, xf1, yf1, zf);
    double n001 = cvx_corner(gradient_of, p00 + zb, xf, yf, zf1);
    double n101 = cvx_corner(gradient_of, p10 + zb, xf1, yf, zf1);
    double n011 = cvx_corner(gradient_of, p01 + zb, xf, yf1, zf1);
    double n111 = cvx_corner(gradient_of, p11 + zb, xf1, yf1, zf1);
    double x00 = n000 + u * (n100 - n000);
    double x10 = n010 + u * (n110 - n010);
    double x01 = n001 + u * (n101 - n001);
    double x11 = n011 + u * (n111 - n011);
    double y0 = x00 + v * (x10 - x00);
    double y1 = x01 + v * (x11 - x01);
    return (y0 + w * (y1 - y0)) * 1.4;
}

typedef struct {
    const double *x;
    const double *y;
    const double *z;
    int64_t stride;          /* doubles between one point's x and the next */
    const int32_t *perm;     /* 512 entries */
    int32_t gradient_of[512];
    int64_t octaves;         /* 0: one plain sample, no octave constants */
    const double *frequency; /* per octave */
    const double *shift;     /* per octave, added after the frequency */
    const double *amplitude; /* per octave */
    int ridged;
    double *out;
} cvx_noise_args;

static int cvx_noise_band(const void *data, int64_t begin, int64_t end) {
    const cvx_noise_args *a = (const cvx_noise_args *)data;
    int64_t i, o;
    for (i = begin; i < end; ++i) {
        double x = a->x[i * a->stride], y = a->y[i * a->stride], z = a->z[i * a->stride];
        double total;
        if (a->octaves == 0) {
            a->out[i] = cvx_noise_at(a->perm, a->gradient_of, x, y, z);
            continue;
        }
        /* total = np.zeros(...); total += amp * sample(xyz * f + shift) */
        total = 0.0;
        for (o = 0; o < a->octaves; ++o) {
            double f = a->frequency[o], add = a->shift[o];
            double s = cvx_noise_at(a->perm, a->gradient_of,
                                    x * f + add, y * f + add, z * f + add);
            if (a->ridged) {
                double n = 1.0 - fabs(s);
                total += a->amplitude[o] * (n * n);
            } else {
                total += a->amplitude[o] * s;
            }
        }
        a->out[i] = total;
    }
    return 0;
}

/* Noise3D._sample at `count` points (octaves 0), or the fbm / ridged sum
 * before its normalisation (octaves > 0, ridged 0 or 1). `x`, `y`, `z`
 * point at the first point's coordinates and step `stride` doubles. The
 * caller has checked every coordinate the octaves reach is finite and well
 * inside int32. Returns 0. */
CVX_EXPORT int cvx_noise_threads(const double *x, const double *y, const double *z,
                                 int64_t stride, int64_t count, const int32_t *perm,
                                 int64_t octaves, const double *frequency,
                                 const double *shift, const double *amplitude,
                                 int ridged, double *out, int threads) {
    cvx_noise_args args;
    int k;
    args.x = x;
    args.y = y;
    args.z = z;
    args.stride = stride;
    args.perm = perm;
    for (k = 0; k < 512; ++k) args.gradient_of[k] = perm[k] % 12;
    args.octaves = octaves;
    args.frequency = frequency;
    args.shift = shift;
    args.amplitude = amplitude;
    args.ridged = ridged;
    args.out = out;
    return cvx_run_bands(cvx_noise_band, &args, count, threads, CVX_MIN_BAND_CELLS);
}

/* ------------------------------------------------------------------ */
/* Smoothing: sphere.Grid._smooth_cpu's diffusive passes.             */
/* ------------------------------------------------------------------ */

/* One pass of world/sphere.py's Grid._smooth_cpu for each cell, from its
 * eight neighbours across the seam and over the poles (a pole row's
 * northern or southern neighbour is the same row turned half the planet),
 * with the NumPy pass's operations in the NumPy pass's order:
 *
 *     card = (((n + e) + s) + w) * 0.175
 *     diag = (((ne + se) + sw) + nw) * 0.075
 *     out  = out * keep + (card + diag) * weight
 *
 * so every pass is bit for bit the NumPy one. Rows are independent within
 * a pass, so a pass splits into bands of rows; passes run one after the
 * other. Loaded with the noise by world/grid_kernel.py. */

typedef struct {
    const double *source;
    double *target;
    int64_t h;
    int64_t w;
    int64_t half;
    double keep;
    double weight;
} cvx_smooth_args;

/* The row north (step -1) or south (+1) of `y`, and how far its columns
 * are turned: a pole row's neighbour is itself turned by half. */
static const double *cvx_smooth_row(const cvx_smooth_args *a, int64_t y, int step, int64_t *turn) {
    int64_t other = y + step;
    if (other < 0 || other >= a->h) {
        *turn = a->half;
        return a->source + y * a->w;
    }
    *turn = 0;
    return a->source + other * a->w;
}

/* A neighbour row read at column c: `turn` is 0 for an ordinary row and the
 * grid's half width for a pole row's own row turned, where np.roll(row,
 * half)[c] is row[(c - half) mod w]. */
static double cvx_smooth_at(const double *row, int64_t turn, int64_t c, int64_t w) {
    if (turn == 0) return row[c];
    return row[((c - turn % w) % w + w) % w];
}

static int cvx_smooth_band(const void *data, int64_t begin, int64_t end) {
    const cvx_smooth_args *a = (const cvx_smooth_args *)data;
    int64_t y, x, w = a->w;
    for (y = begin; y < end; ++y) {
        int64_t nturn, sturn;
        const double *north = cvx_smooth_row(a, y, -1, &nturn);
        const double *south = cvx_smooth_row(a, y, 1, &sturn);
        const double *here = a->source + y * w;
        double *out = a->target + y * w;
        if (nturn == 0 && sturn == 0 && w > 2) {
            /* An ordinary row: the seam columns apart, no wrapping. */
            for (x = 0; x < w; ++x) {
                int64_t east = x + 1 == w ? 0 : x + 1;
                int64_t west = x == 0 ? w - 1 : x - 1;
                double card = (((north[x] + here[east]) + south[x]) + here[west]) * 0.175;
                double diag = (((north[east] + south[east]) + south[west]) + north[west]) * 0.075;
                out[x] = here[x] * a->keep + (card + diag) * a->weight;
            }
            continue;
        }
        for (x = 0; x < w; ++x) {
            int64_t east = x + 1 == w ? 0 : x + 1;
            int64_t west = x == 0 ? w - 1 : x - 1;
            double n = cvx_smooth_at(north, nturn, x, w), s = cvx_smooth_at(south, sturn, x, w);
            double ne = cvx_smooth_at(north, nturn, east, w), nw = cvx_smooth_at(north, nturn, west, w);
            double se = cvx_smooth_at(south, sturn, east, w), sw = cvx_smooth_at(south, sturn, west, w);
            double card = (((n + here[east]) + s) + here[west]) * 0.175;
            double diag = (((ne + se) + sw) + nw) * 0.075;
            out[x] = here[x] * a->keep + (card + diag) * a->weight;
        }
    }
    return 0;
}

/* `passes` passes of Grid._smooth_cpu over an h x w plane. `plane` holds
 * the field on entry and the result on return; `scratch` is a second plane
 * of the same size. `half` is the grid's w // 2. Returns 0, or 1 for a
 * shape it does not take. */
CVX_EXPORT int cvx_smooth_threads(double *plane, double *scratch, int64_t h, int64_t w,
                                  int64_t half, int64_t passes, double keep, double weight,
                                  int threads) {
    cvx_smooth_args args;
    int64_t pass;
    double *from = plane, *to = scratch;
    if (h < 1 || w < 1 || passes < 0) return 1;
    args.h = h;
    args.w = w;
    args.half = half;
    args.keep = keep;
    args.weight = weight;
    for (pass = 0; pass < passes; ++pass) {
        double *swap;
        args.source = from;
        args.target = to;
        cvx_run_bands(cvx_smooth_band, &args, h, threads, CVX_MIN_BAND_CELLS / w + 1);
        swap = from;
        from = to;
        to = swap;
    }
    if (from != plane) memcpy(plane, from, (size_t)(h * w) * sizeof(double));
    return 0;
}

/* ------------------------------------------------------------------ */
/* Along the wind: climate.Climate._along_wind's bilinear look-ahead.  */
/* ------------------------------------------------------------------ */

/* A field read `step` (radians of arc) along each cell's heading, between
 * the four cells round the point it reaches: world/climate.py's
 * Climate._along_wind with its NumPy expressions in their order, the
 * cosine of latitude (clamped) handed in by the caller so no libm call
 * stands between the two. Loaded with the noise by world/grid_kernel.py. */

typedef struct {
    const double *field;
    const double *lat;
    const double *lon;
    const double *across;   /* np.maximum(np.cos(lat), 0.1) */
    const double *east;
    const double *north;
    double step;
    double half_pi;
    double pi;
    double two_pi;
    int64_t h;
    int64_t w;
    double *out;
} cvx_along_args;

static inline double cvx_read_ahead(const cvx_along_args *a, int64_t i, double step) {
    double top = (double)(a->h - 1), rows = (double)a->h, cols = (double)a->w;
    double lat = a->lat[i] + step * a->north[i];
    double lon = a->lon[i] + step * a->east[i] / a->across[i];
    double y = (a->half_pi - lat) / a->pi * rows - 0.5;
    double x = (lon + a->pi) / a->two_pi * cols - 0.5;
    double row, col, fy, fx;
    int64_t r, b, c, right;
    /* np.clip(y, 0.0, h - 1.0) */
    if (y < 0.0) y = 0.0;
    if (y > top) y = top;
    row = floor(y);
    col = floor(x);
    fy = y - row;
    fx = x - col;
    r = (int64_t)row;
    b = r + 1 < a->h - 1 ? r + 1 : a->h - 1;
    c = (int64_t)col % a->w;
    if (c < 0) c += a->w;
    right = (c + 1) % a->w;
    return (a->field[r * a->w + c] * (1.0 - fx) + a->field[r * a->w + right] * fx) * (1.0 - fy)
              + (a->field[b * a->w + c] * (1.0 - fx) + a->field[b * a->w + right] * fx) * fy;
}

static int cvx_along_band(const void *data, int64_t begin, int64_t end) {
    const cvx_along_args *a = (const cvx_along_args *)data;
    for (int64_t i = begin; i < end; ++i) {
        a->out[i] = cvx_read_ahead(a, i, a->step);
    }
    return 0;
}

/* Returns 0. The caller has checked every input is finite and h x w. */
CVX_EXPORT int cvx_along_wind_threads(const double *field, const double *lat, const double *lon,
                                      const double *across, const double *east,
                                      const double *north, double step, double half_pi,
                                      double pi, double two_pi, int64_t h, int64_t w,
                                      double *out, int threads) {
    cvx_along_args args;
    args.field = field;
    args.lat = lat;
    args.lon = lon;
    args.across = across;
    args.east = east;
    args.north = north;
    args.step = step;
    args.half_pi = half_pi;
    args.pi = pi;
    args.two_pi = two_pi;
    args.h = h;
    args.w = w;
    args.out = out;
    return cvx_run_bands(cvx_along_band, &args, h * w, threads, CVX_MIN_BAND_CELLS);
}

/* ------------------------------------------------------------------ */
/* Bilinear gathers: climate.Climate._advection_sampler's sample().     */
/* ------------------------------------------------------------------ */

/* The four corners of each traced point, weighted as the NumPy form
 * weights them, term by term and in its order:
 *
 *     acc = f[i00] * gx * gy
 *     acc = acc + f[i01] * fx * gy
 *     acc = acc + f[i10] * gx * fy
 *     acc = acc + f[i11] * fx * fy
 *
 * Points are independent, so a call splits into bands. Loaded with the
 * noise by world/grid_kernel.py, which checks the indices once per flow. */

typedef struct {
    const double *field;
    const int64_t *i00, *i01, *i10, *i11;
    const double *fx, *gx, *fy, *gy;
    double *out;
} cvx_bilinear_args;

static int cvx_bilinear_band(const void *data, int64_t begin, int64_t end) {
    const cvx_bilinear_args *a = (const cvx_bilinear_args *)data;
    int64_t i;
    for (i = begin; i < end; ++i) {
        double acc = a->field[a->i00[i]] * a->gx[i] * a->gy[i];
        acc = acc + a->field[a->i01[i]] * a->fx[i] * a->gy[i];
        acc = acc + a->field[a->i10[i]] * a->gx[i] * a->fy[i];
        acc = acc + a->field[a->i11[i]] * a->fx[i] * a->fy[i];
        a->out[i] = acc;
    }
    return 0;
}

/* Returns 0. The caller has checked every index is inside `field`. */
CVX_EXPORT int cvx_bilinear_threads(const double *field, const int64_t *i00, const int64_t *i01,
                                    const int64_t *i10, const int64_t *i11, const double *fx,
                                    const double *gx, const double *fy, const double *gy,
                                    double *out, int64_t count, int threads) {
    cvx_bilinear_args args;
    args.field = field;
    args.i00 = i00;
    args.i01 = i01;
    args.i10 = i10;
    args.i11 = i11;
    args.fx = fx;
    args.gx = gx;
    args.fy = fy;
    args.gy = gy;
    args.out = out;
    return cvx_run_bands(cvx_bilinear_band, &args, count, threads, CVX_MIN_BAND_CELLS);
}

/* ------------------------------------------------------------------ */
/* The sphere's distance transform: pass 2's envelope per column.     */
/* ------------------------------------------------------------------ */

/* sphere.jump_flood_distance's second pass for columns [begin, end): the
 * upper envelope over the n seed rows of a cos p + b sin p, built in one
 * sweep per column as the NumPy builds it for all columns at once, then
 * read at every latitude as np.searchsorted(start[1:top+1], tan_up,
 * side='right') reads it (with NumPy's ordering of NaN). `a` is
 * column-major (a[c * n + q]); the cosines, sines and tangents are NumPy's,
 * handed in, so only the quotients and comparisons happen here. Writes the
 * winning row index for latitude i of column c to best[c * h + i]. */

typedef struct {
    const double *a;
    const double *b;
    const double *tan_up;
    int64_t n;
    int64_t h;
    int64_t *best;
} cvx_envelope_args;

/* NumPy's float `<` for sorting and searching: NaN after everything. */
static inline int cvx_np_less(double x, double y) {
    return x < y || (y != y && x == x);
}

static int cvx_envelope_band(const void *data, int64_t begin, int64_t end) {
    const cvx_envelope_args *g = (const cvx_envelope_args *)data;
    const int64_t n = g->n, h = g->h;
    int64_t *row_at = (int64_t *)malloc((size_t)(n > 0 ? n : 1) * sizeof(int64_t));
    double *start = (double *)malloc((size_t)(n > 0 ? n : 1) * sizeof(double));
    int64_t c, q, i;
    if (row_at == NULL || start == NULL) {
        free(row_at);
        free(start);
        return 2;
    }
    for (c = begin; c < end; ++c) {
        const double *a = g->a + c * n;
        int64_t top = 0;
        row_at[0] = 0;
        start[0] = -INFINITY;
        for (q = 1; q < n; ++q) {
            const double aq = a[q];
            int64_t k = row_at[top];
            double cross = (a[k] - aq) / (g->b[q] - g->b[k]);
            while (cross <= start[top]) {
                top -= 1;
                k = row_at[top];
                cross = (a[k] - aq) / (g->b[q] - g->b[k]);
            }
            top += 1;
            row_at[top] = q;
            start[top] = cross;
        }
        for (i = 0; i < h; ++i) {
            /* The first of start[1..top] the latitude is below. */
            const double key = g->tan_up[i];
            int64_t lo = 0, hi = top;
            while (lo < hi) {
                int64_t mid = lo + (hi - lo) / 2;
                if (cvx_np_less(key, start[mid + 1])) hi = mid; else lo = mid + 1;
            }
            g->best[c * h + i] = row_at[lo];
        }
    }
    free(row_at);
    free(start);
    return 0;
}

/* Returns 0, or 2 when memory ran out. */
CVX_EXPORT int cvx_distance_envelope(const double *a, const double *b, const double *tan_up,
                                     int64_t n, int64_t w, int64_t h, int64_t *best,
                                     int threads) {
    cvx_envelope_args args;
    args.a = a;
    args.b = b;
    args.tan_up = tan_up;
    args.n = n;
    args.h = h;
    args.best = best;
    return cvx_run_bands(cvx_envelope_band, &args, w, threads, 16);
}

/* ------------------------------------------------------------------ */
/* Sums: NumPy's pairwise summation, and the climate's area totals.   */
/* ------------------------------------------------------------------ */

/* NumPy's pairwise summation of a contiguous float64 run, as np.sum does
 * it (numpy/_core/src/umath/loops_utils.h.src, PW_BLOCKSIZE 128). */
static double cvx_pairwise_sum(const double *a, int64_t n) {
    if (n < 8) {
        double res = 0.0;
        int64_t i;
        for (i = 0; i < n; ++i) res += a[i];
        return res;
    }
    if (n <= 128) {
        double r[8], res;
        int64_t i, j;
        for (j = 0; j < 8; ++j) r[j] = a[j];
        for (i = 8; i < n - (n % 8); i += 8) {
            for (j = 0; j < 8; ++j) r[j] += a[i + j];
        }
        res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        for (; i < n; ++i) res += a[i];
        return res;
    }
    {
        int64_t n2 = n / 2;
        n2 -= n2 % 8;
        return cvx_pairwise_sum(a, n2) + cvx_pairwise_sum(a + n2, n - n2);
    }
}

/* np.sum of a run: the reduction starts from the identity, 0.0. */
static double cvx_numpy_sum(const double *a, int64_t n) {
    return 0.0 + cvx_pairwise_sum(a, n);
}

/* np.sum of a contiguous float64 run (cvx_numpy_sum), for the loaders'
 * check that this machine's NumPy sums in the order the sweeps assume. */
CVX_EXPORT double cvx_numpy_sum_check(const double *a, int64_t n) {
    return cvx_numpy_sum(a, n);
}

/* cvx_pairwise_sum of the products field[i] * area[i], without the plane. */
static double cvx_pairwise_products(const double *f, const double *a, int64_t n) {
    if (n < 8) {
        double res = 0.0;
        int64_t i;
        for (i = 0; i < n; ++i) res += f[i] * a[i];
        return res;
    }
    if (n <= 128) {
        double r[8], res;
        int64_t i, j;
        for (j = 0; j < 8; ++j) r[j] = f[j] * a[j];
        for (i = 8; i < n - (n % 8); i += 8) {
            for (j = 0; j < 8; ++j) r[j] += f[i + j] * a[i + j];
        }
        res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        for (; i < n; ++i) res += f[i] * a[i];
        return res;
    }
    {
        int64_t n2 = n / 2;
        n2 -= n2 % 8;
        return cvx_pairwise_products(f, a, n2) + cvx_pairwise_products(f + n2, a + n2, n - n2);
    }
}

/* sphere.smoothstep of a float64 plane: t = clip((x - edge0) / denom, 0, 1),
 * t * t * (3 - 2 t), each step rounded as NumPy rounds it. A NaN stays one.
 * GCC clamps two values at once only where told no comparison traps, which
 * moves no rounding. */
#if defined(__GNUC__) && !defined(__clang__)
__attribute__((optimize("no-trapping-math")))
#endif
CVX_EXPORT void cvx_smoothstep(const double *x, double edge0, double denom,
                               double *out, int64_t n) {
    for (int64_t i = 0; i < n; i++) {
        double t = (x[i] - edge0) / denom;
        t = t < 0.0 ? 0.0 : t;
        t = t > 1.0 ? 1.0 : t;
        out[i] = t * t * (3.0 - 2.0 * t);
    }
}

/* climate.Climate._area_total: np.sum(field * area) of two contiguous
 * float64 planes, the products summed pairwise as NumPy sums their array.
 * Loaded with the noise by world/grid_kernel.py. */
CVX_EXPORT double cvx_area_total(const double *field, const double *area, int64_t n) {
    return 0.0 + cvx_pairwise_products(field, area, n);
}

/* ------------------------------------------------------------------ */
/* Rain: the elementwise chain of one moisture-solve step.            */
/* ------------------------------------------------------------------ */

/* Climate.precipitation's step loop (world/climate.py) between its
 * transports: the sea's evaporation, the lifts and the rain they wring out
 * of every tracer, and the land's return. NumPy spends a whole-plane pass
 * and a temporary on every operator; here each cell runs the expressions
 * term by term, in the same order, in one pass. np.maximum, np.minimum and
 * np.clip keep NumPy's NaN propagation. The one transcendental, the slope
 * condensation's exp, stays NumPy's: cvx_rain_lift stops before it and
 * cvx_rain_fall starts after it, so no libm stands in for NumPy's. The
 * totals are cvx_area_total of the planes written. world/rain_kernel.py
 * loads them; tests/test_rain_kernel.py compares both ways. They keep no
 * state and run on the calling thread (the seasons are already solved side
 * by side). `cvx_rain_version` lets the loader refuse other source. */

#define CVX_RAIN_VERSION 1

CVX_EXPORT int cvx_rain_version(void) {
    return CVX_RAIN_VERSION;
}

/* np.maximum / np.minimum of two float64: a NaN on either side wins. */
static inline double cvx_np_max(double a, double b) {
    return (a >= b || a != a) ? a : b;
}

static inline double cvx_np_min(double a, double b) {
    return (a <= b || a != a) ? a : b;
}

/* np.clip(x, lo, hi): minimum(maximum(x, lo), hi). */
static inline double cvx_np_clip(double x, double lo, double hi) {
    return cvx_np_min(cvx_np_max(x, lo), hi);
}

/* Cells a block of the step loops below works through at a time. Every
 * plane is a fresh allocation the system page-aligns, so the same cell of
 * a dozen planes falls in one set of the first-level cache; a loop reading
 * and writing them all together evicts its own lines on every cell (more
 * than ten times slower, measured). Each block therefore runs as a few
 * short loops over at most six planes, carrying what the next loop needs
 * in small local buffers, and every cell still runs its expressions in the
 * order written. */
#define CVX_RAIN_BLOCK 512

/* Cells cvx_rain_fall, which touches the most planes, stages at a time,
 * and its rows' stride: a line more, so no two rows share a set. */
#define CVX_RAIN_STAGE 128
#define CVX_RAIN_ROW (CVX_RAIN_STAGE + 8)

/* The sea's evaporation and the lifts, up to the exp:
 *
 *     evap = rate * maximum(qsat_sea - q, 0) * sea_uptake
 *     evap.flat[iced] += maximum(ice_qsat - q.flat[iced], 0) * ice_rate
 *     q_out = q + evap;  ocean += evap;  evaporated += evap
 *     lift = base_lift + maximum(q_out - qsat_cap, 0) * 0.30
 *     saturation = clip(q_out / front_capacity, 0, 1)
 *     lift = (lift + storm_lift * saturation) * keep_ground
 *     dry_out = 1 - clip(lift, 0, 0.9)
 *     exponent_out = -slope_lift * keep_ground * saturation
 *
 * `keep_ground` is the plane `ground_keep`, or the scalar `keep_scalar`
 * when NULL. `iced` must be ascending. Returns the area total of evap. */
typedef struct {
    const double *q, *qsat_sea, *sea_uptake;
    double rate;
    const int64_t *iced;
    int64_t iced_count;
    const double *ice_qsat, *ice_rate, *base_lift, *qsat_cap, *front_capacity;
    const double *storm_lift, *slope_lift, *keep_ground;
    double keep_scalar;
    double *evap, *q_out, *ocean, *evaporated, *dry_out, *exponent_out;
} cvx_rain_lift_args;

static int cvx_rain_lift_band(const void *data, int64_t first, int64_t last) {
    const cvx_rain_lift_args *a = (const cvx_rain_lift_args *)data;
    double moist[CVX_RAIN_BLOCK], saturation[CVX_RAIN_BLOCK], keep[CVX_RAIN_BLOCK];
    double *evap = a->evap;
    const double *q = a->q;
    int64_t begin, i, k = 0, top = a->iced_count;
    /* The band's first iced cell: the list is ascending. */
    while (k < top) {
        int64_t mid = k + (top - k) / 2;
        if (a->iced[mid] < first) k = mid + 1; else top = mid;
    }
    for (begin = first; begin < last; begin += CVX_RAIN_BLOCK) {
        int64_t end = begin + CVX_RAIN_BLOCK < last ? begin + CVX_RAIN_BLOCK : last;
        int64_t m = end - begin, j;
        for (i = begin; i < end; ++i) {
            evap[i] = a->rate * cvx_np_max(a->qsat_sea[i] - q[i], 0.0) * a->sea_uptake[i];
        }
        for (; k < a->iced_count && a->iced[k] < end; ++k) {
            i = a->iced[k];
            evap[i] = evap[i] + cvx_np_max(a->ice_qsat[k] - q[i], 0.0) * a->ice_rate[k];
        }
        for (j = 0; j < m; ++j) {
            double e = evap[begin + j];
            moist[j] = q[begin + j] + e;
            a->q_out[begin + j] = moist[j];
            a->ocean[begin + j] = a->ocean[begin + j] + e;
            a->evaporated[begin + j] = a->evaporated[begin + j] + e;
        }
        for (j = 0; j < m; ++j) {
            keep[j] = a->keep_ground != NULL ? a->keep_ground[begin + j] : a->keep_scalar;
        }
        for (j = 0; j < m; ++j) {
            double lift = a->base_lift[begin + j]
                + cvx_np_max(moist[j] - a->qsat_cap[begin + j], 0.0) * 0.30;
            saturation[j] = cvx_np_clip(moist[j] / a->front_capacity[begin + j], 0.0, 1.0);
            lift = lift + a->storm_lift[begin + j] * saturation[j];
            lift = lift * keep[j];
            a->dry_out[begin + j] = 1.0 - cvx_np_clip(lift, 0.0, 0.9);
        }
        for (j = 0; j < m; ++j) {
            a->exponent_out[begin + j] = -a->slope_lift[begin + j] * keep[j] * saturation[j];
        }
    }
    return 0;
}

CVX_EXPORT double cvx_rain_lift(int64_t n, const double *q, const double *qsat_sea,
                                const double *sea_uptake, double rate,
                                const int64_t *iced, int64_t iced_count,
                                const double *ice_qsat, const double *ice_rate,
                                const double *base_lift, const double *qsat_cap,
                                const double *front_capacity, const double *storm_lift,
                                const double *slope_lift, const double *keep_ground,
                                double keep_scalar, const double *area,
                                double *evap, double *q_out, double *ocean,
                                double *evaporated, double *dry_out, double *exponent_out,
                                int threads) {
    cvx_rain_lift_args args;
    args.q = q;
    args.qsat_sea = qsat_sea;
    args.sea_uptake = sea_uptake;
    args.rate = rate;
    args.iced = iced;
    args.iced_count = iced_count;
    args.ice_qsat = ice_qsat;
    args.ice_rate = ice_rate;
    args.base_lift = base_lift;
    args.qsat_cap = qsat_cap;
    args.front_capacity = front_capacity;
    args.storm_lift = storm_lift;
    args.slope_lift = slope_lift;
    args.keep_ground = keep_ground;
    args.keep_scalar = keep_scalar;
    args.evap = evap;
    args.q_out = q_out;
    args.ocean = ocean;
    args.evaporated = evaporated;
    args.dry_out = dry_out;
    args.exponent_out = exponent_out;
    cvx_run_bands(cvx_rain_lift_band, &args, n, threads, CVX_MIN_BAND_CELLS);
    return 0.0 + cvx_pairwise_products(evap, area, n);
}

/* The rain, after NumPy's exp of cvx_rain_lift's exponent (`kept`):
 *
 *     rain_fraction = 1 - dry * kept
 *     p = q * rain_fraction
 *     for every tracer: source_precip += tracer * rain_fraction
 *                       tracer *= 1 - rain_fraction
 *     q_out = q - p;  precip += p
 *     ground_rain = ground_rain + p   (0.0 + p when `ground_fresh`)
 *     returned = p * land_recycle (+ land_store when not NULL)
 *     transpired += returned
 *
 * `tracers` and `sources` hold `count` plane pointers each. Writes p and
 * returned, and returns the area total of p. */
typedef struct {
    const double *q, *dry, *kept;
    int64_t count;
    double *const *tracers;
    double *const *sources;
    double *precip, *ground_rain;
    int ground_fresh;
    const double *land_recycle, *land_store;
    double *transpired, *p_out, *q_out, *returned_out;
} cvx_rain_fall_args;

static int cvx_rain_fall_band(const void *data, int64_t first, int64_t last) {
    const cvx_rain_fall_args *A = (const cvx_rain_fall_args *)data;
    /* Staging rows, one per plane, a cache line apart in the sets. */
    double stage[(6 + 2 * CVX_MAX_TRACERS) * CVX_RAIN_ROW];
    double *f = stage, *r = stage + CVX_RAIN_ROW, *a = stage + 2 * CVX_RAIN_ROW;
    double *b = stage + 3 * CVX_RAIN_ROW, *c = stage + 4 * CVX_RAIN_ROW;
    double *d = stage + 5 * CVX_RAIN_ROW, *t0 = stage + 6 * CVX_RAIN_ROW;
    int64_t begin, k;
    for (begin = first; begin < last; begin += CVX_RAIN_STAGE) {
        int64_t m = begin + CVX_RAIN_STAGE < last ? CVX_RAIN_STAGE : last - begin, j;
        size_t bytes = (size_t)m * sizeof(double);
        memcpy(a, A->q + begin, bytes);
        memcpy(b, A->dry + begin, bytes);
        memcpy(c, A->kept + begin, bytes);
        for (j = 0; j < m; ++j) {
            f[j] = 1.0 - b[j] * c[j];
            r[j] = a[j] * f[j];
            a[j] = a[j] - r[j];
        }
        memcpy(A->p_out + begin, r, bytes);
        memcpy(A->q_out + begin, a, bytes);
        for (k = 0; k < A->count; ++k) {
            double *air = t0 + 2 * k * CVX_RAIN_ROW, *fell = air + CVX_RAIN_ROW;
            memcpy(air, A->tracers[k] + begin, bytes);
            memcpy(fell, A->sources[k] + begin, bytes);
            for (j = 0; j < m; ++j) {
                fell[j] = fell[j] + air[j] * f[j];
                air[j] = air[j] * (1.0 - f[j]);
            }
            memcpy(A->tracers[k] + begin, air, bytes);
            memcpy(A->sources[k] + begin, fell, bytes);
        }
        memcpy(a, A->precip + begin, bytes);
        memcpy(b, A->ground_rain + begin, bytes);
        for (j = 0; j < m; ++j) {
            a[j] = a[j] + r[j];
            b[j] = A->ground_fresh ? 0.0 + r[j] : b[j] + r[j];
        }
        memcpy(A->precip + begin, a, bytes);
        memcpy(A->ground_rain + begin, b, bytes);
        memcpy(a, A->land_recycle + begin, bytes);
        if (A->land_store != NULL) memcpy(d, A->land_store + begin, bytes);
        memcpy(b, A->transpired + begin, bytes);
        for (j = 0; j < m; ++j) {
            double returned = r[j] * a[j];
            if (A->land_store != NULL) returned = returned + d[j];
            c[j] = returned;
            b[j] = b[j] + returned;
        }
        memcpy(A->returned_out + begin, c, bytes);
        memcpy(A->transpired + begin, b, bytes);
    }
    return 0;
}

CVX_EXPORT double cvx_rain_fall(int64_t n, const double *q, const double *dry,
                                const double *kept, int64_t count, double *const *tracers,
                                double *const *sources, double *precip, double *ground_rain,
                                int ground_fresh, const double *land_recycle,
                                const double *land_store, double *transpired,
                                const double *area, double *p_out, double *q_out,
                                double *returned_out, int threads) {
    cvx_rain_fall_args args;
    if (count > CVX_MAX_TRACERS) return NAN;
    args.q = q;
    args.dry = dry;
    args.kept = kept;
    args.count = count;
    args.tracers = tracers;
    args.sources = sources;
    args.precip = precip;
    args.ground_rain = ground_rain;
    args.ground_fresh = ground_fresh;
    args.land_recycle = land_recycle;
    args.land_store = land_store;
    args.transpired = transpired;
    args.p_out = p_out;
    args.q_out = q_out;
    args.returned_out = returned_out;
    cvx_run_bands(cvx_rain_fall_band, &args, n, threads, CVX_MIN_BAND_CELLS);
    return 0.0 + cvx_pairwise_products(p_out, area, n);
}

/* The land's mixed return into the air: q_out = q + returned and
 * recycled += returned. Writes the area totals of returned and of q_out
 * to totals[0] and totals[1]. */
CVX_EXPORT void cvx_rain_return(int64_t n, const double *q, const double *returned,
                                double *recycled, const double *area, double *q_out,
                                double *totals) {
    int64_t i;
    for (i = 0; i < n; ++i) {
        q_out[i] = q[i] + returned[i];
        recycled[i] = recycled[i] + returned[i];
    }
    totals[0] = 0.0 + cvx_pairwise_products(returned, area, n);
    totals[1] = 0.0 + cvx_pairwise_products(q_out, area, n);
}

/* Python's sum() of `count` planes, ((0 + a) + b) + ..., into `out`, and
 * its area total. */
CVX_EXPORT double cvx_rain_sum(int64_t n, int64_t count, const double *const *planes,
                               const double *area, double *out) {
    int64_t i, k;
    for (i = 0; i < n; ++i) {
        double s = 0.0 + planes[0][i];
        for (k = 1; k < count; ++k) s = s + planes[k][i];
        out[i] = s;
    }
    return 0.0 + cvx_pairwise_products(out, area, n);
}

/* np.any of a float64 run: 1 at its first nonzero (NaN included). */
CVX_EXPORT int cvx_rain_any(const double *a, int64_t n) {
    int64_t i;
    for (i = 0; i < n; ++i) {
        if (a[i] != 0.0) return 1;
    }
    return 0;
}

/* ------------------------------------------------------------------ */
/* Floods: the land-cell sweeps of the water routing.                 */
/* ------------------------------------------------------------------ */

/* Several steps of a build visit every land cell once, in Python, in an
 * order a heap or a height sort decides. The routines below are those loops
 * line for line, with the Python as the reference and the fallback
 * (world/flood_kernel.py loads them; tests/test_flood_kernel.py compares
 * both ways). Every key a heap orders by is unique, so the order cells
 * leave it is the one Python's heapq gives whatever the heap's layout.
 * They keep no state between calls and run on the calling thread.
 * `cvx_flood_version` lets the loader refuse a library built from other
 * source. */

#define CVX_FLOOD_VERSION 2

CVX_EXPORT int cvx_flood_version(void) {
    return CVX_FLOOD_VERSION;
}

/* A min-heap of (level, cell), ordered as Python orders the tuples: by
 * level, and by cell between equal levels (-0.0 equals 0.0). */
typedef struct {
    double level;
    int64_t cell;
} cvx_flood_entry;

static int cvx_flood_before(const cvx_flood_entry *a, const cvx_flood_entry *b) {
    if (a->level < b->level) return 1;
    if (a->level == b->level) return a->cell < b->cell;
    return 0;
}

static void cvx_flood_push(cvx_flood_entry *heap, int64_t *size, double level, int64_t cell) {
    int64_t at = (*size)++;
    cvx_flood_entry item;
    item.level = level;
    item.cell = cell;
    while (at > 0) {
        int64_t parent = (at - 1) / 2;
        if (!cvx_flood_before(&item, &heap[parent])) break;
        heap[at] = heap[parent];
        at = parent;
    }
    heap[at] = item;
}

static cvx_flood_entry cvx_flood_pop(cvx_flood_entry *heap, int64_t *size) {
    cvx_flood_entry top = heap[0];
    cvx_flood_entry last = heap[--(*size)];
    int64_t at = 0, n = *size;
    for (;;) {
        int64_t child = 2 * at + 1;
        if (child >= n) break;
        if (child + 1 < n && cvx_flood_before(&heap[child + 1], &heap[child])) child += 1;
        if (!cvx_flood_before(&heap[child], &last)) break;
        heap[at] = heap[child];
        at = child;
    }
    if (n > 0) heap[at] = last;
    return top;
}

/* hydrography._priority_flood_core's flood from the coast. `adjacent` is
 * `degree` neighbours per cell, cell by cell; `blocked` one byte per cell,
 * set for the coast and the sea; `raised` the heights on entry, the filled
 * levels on return; `parents` and `distance` as the Python keeps them. The
 * seeds are the coast cells and their heights. Returns 0, or 1 when it
 * cannot allocate its heap (nothing is written then). */
CVX_EXPORT int cvx_priority_flood(const int64_t *adjacent, int64_t degree,
                                  const double *heights, int64_t count,
                                  uint8_t *blocked, double *raised,
                                  int64_t *parents, int64_t *distance,
                                  const int64_t *seeds, int64_t seed_count) {
    cvx_flood_entry *heap;
    int64_t size = 0, i, k;
    /* Every cell enters at most once. */
    heap = (cvx_flood_entry *)malloc((size_t)(count + seed_count + 1) * sizeof(cvx_flood_entry));
    if (!heap) return 1;
    for (i = 0; i < seed_count; ++i) {
        cvx_flood_push(heap, &size, heights[seeds[i]], seeds[i]);
    }
    while (size > 0) {
        cvx_flood_entry here = cvx_flood_pop(heap, &size);
        const int64_t *around = adjacent + here.cell * degree;
        for (k = 0; k < degree; ++k) {
            int64_t neighbour = around[k];
            double ground, next_level;
            if (blocked[neighbour]) continue;
            blocked[neighbour] = 1;
            ground = heights[neighbour];
            /* Python's max(ground, level): ground unless level is greater. */
            next_level = here.level > ground ? here.level : ground;
            raised[neighbour] = next_level;
            parents[neighbour] = here.cell;
            distance[neighbour] = fabs(next_level - here.level) <= 1e-12
                ? distance[here.cell] + 1 : 0;
            cvx_flood_push(heap, &size, next_level, neighbour);
        }
    }
    free(heap);
    return 0;
}

/* Which seed each cell of an `h` by `w` plane is nearest by travel: the
 * search of biogeography._flood, history_ground._flood and
 * provinces._flood, whose steps differ only in what is handed in.
 * `open` is one byte a cell; `group` a label a step may not leave, or NULL;
 * `moves` the `degree` (rows, columns) steps, in the Python's order, and
 * `lengths` their lengths from each row (h * degree: Python's math.hypot,
 * worked out there, for a libm's may differ in the last bit). A step costs
 * its length times the cost of the cell it enters, or with `mean` times the
 * two cells' sum (the half is in the lengths), times its seed's `weight`
 * when there are any, and `river_step` more where it enters `river` from
 * dry ground. `owner` and `reach` return each cell's seed (-1 for none) and
 * its distance. A cell's distances only fall, so the (distance, cell) keys
 * in the heap are unique and leave it as heapq gives them. Returns 0, or 1
 * when it cannot hold its heap. */
CVX_EXPORT int cvx_nearest_seed(int64_t h, int64_t w, const uint8_t *open,
                                const int64_t *group, const double *cost, int mean,
                                const uint8_t *river, double river_step,
                                const int64_t *moves, int64_t degree,
                                const double *lengths, int wraps,
                                const int64_t *seeds, const int64_t *names,
                                int64_t seed_count, const double *weight,
                                double *reach, int64_t *owner) {
    cvx_flood_entry *heap;
    int64_t count = h * w, room = count / 2 + seed_count + degree + 1, size = 0, i, k;
    heap = (cvx_flood_entry *)malloc((size_t)room * sizeof(cvx_flood_entry));
    if (!heap) return 1;
    for (i = 0; i < count; ++i) {
        reach[i] = HUGE_VAL;
        owner[i] = -1;
    }
    for (i = 0; i < seed_count; ++i) {
        reach[seeds[i]] = 0.0;
        owner[seeds[i]] = names[i];
        cvx_flood_push(heap, &size, 0.0, seeds[i]);
    }
    while (size > 0) {
        cvx_flood_entry here = cvx_flood_pop(heap, &size);
        int64_t from = here.cell, row = from / w, column = from % w, seed = owner[from];
        if (here.level > reach[from]) continue;
        if (size + degree > room) {
            cvx_flood_entry *more;
            room = 2 * room + degree;
            more = (cvx_flood_entry *)realloc(heap, (size_t)room * sizeof(cvx_flood_entry));
            if (!more) {
                free(heap);
                return 1;
            }
            heap = more;
        }
        for (k = 0; k < degree; ++k) {
            int64_t to_row = row + moves[2 * k], to_column = column + moves[2 * k + 1], to;
            double step;
            if (to_row < 0 || to_row >= h) continue;
            if (to_column < 0 || to_column >= w) {
                if (!wraps) continue;
                to_column = (to_column % w + w) % w;
            }
            to = to_row * w + to_column;
            if (!open[to] || (group && group[to] != group[from])) continue;
            step = lengths[row * degree + k] * (mean ? cost[from] + cost[to] : cost[to]);
            if (weight) step *= weight[seed];
            if (river && river[to] && !river[from]) step += river_step;
            step = here.level + step;
            if (step < reach[to]) {
                reach[to] = step;
                owner[to] = seed;
                cvx_flood_push(heap, &size, step, to);
            }
        }
    }
    free(heap);
    return 0;
}

/* regional_refinement_hydrology.priority_flood's flood of a bounded patch.
 * Its heap orders (level, counter, cell) tuples: equal levels leave in the
 * order they entered, so here an entry carries the count it entered at. */
typedef struct {
    double level;
    int64_t counter;
    int64_t cell;
} cvx_patch_entry;

static int cvx_patch_before(const cvx_patch_entry *a, const cvx_patch_entry *b) {
    if (a->level < b->level) return 1;
    if (a->level == b->level) return a->counter < b->counter;
    return 0;
}

static void cvx_patch_push(cvx_patch_entry *heap, int64_t *size, cvx_patch_entry item) {
    int64_t at = (*size)++;
    while (at > 0) {
        int64_t parent = (at - 1) / 2;
        if (!cvx_patch_before(&item, &heap[parent])) break;
        heap[at] = heap[parent];
        at = parent;
    }
    heap[at] = item;
}

static cvx_patch_entry cvx_patch_pop(cvx_patch_entry *heap, int64_t *size) {
    cvx_patch_entry top = heap[0];
    cvx_patch_entry last = heap[--(*size)];
    int64_t at = 0, n = *size;
    for (;;) {
        int64_t child = 2 * at + 1;
        if (child >= n) break;
        if (child + 1 < n && cvx_patch_before(&heap[child + 1], &heap[child])) child += 1;
        if (!cvx_patch_before(&heap[child], &last)) break;
        heap[at] = heap[child];
        at = child;
    }
    if (n > 0) heap[at] = last;
    return top;
}

/* The patch's padded cells (a ring of closed cells round it): `level` the
 * heights, `closed` one byte a cell (set for every cell not land), `filled`
 * the heights on entry and the filled levels on return, `parent` -1 on
 * entry and each cell's flood parent on return, `order` the cells in the
 * order they left the heap (`*taken` of them). `offsets` are the `degree`
 * moves to a neighbour; `seeds` the land cells that drain out, in the order
 * they enter. Land no seed reaches drains to its own lowest cell (the first
 * lowest, in cell order), as the Python's argmin takes it. Returns 0, or 1
 * when it cannot allocate its heap (nothing is written then). */
CVX_EXPORT int cvx_patch_flood(const double *level, int64_t count, uint8_t *closed,
                               double *filled, int64_t *parent, int64_t *order,
                               int64_t *taken, const int64_t *offsets, int64_t degree,
                               const int64_t *seeds, int64_t seed_count) {
    cvx_patch_entry *heap;
    int64_t size = 0, counter = 0, done = 0, i, k, scan = 0;
    heap = (cvx_patch_entry *)malloc((size_t)(count + 1) * sizeof(cvx_patch_entry));
    if (!heap) return 1;
    for (i = 0; i < seed_count; ++i) {
        cvx_patch_entry item;
        closed[seeds[i]] = 1;
        item.level = level[seeds[i]];
        item.counter = counter++;
        item.cell = seeds[i];
        cvx_patch_push(heap, &size, item);
    }
    for (;;) {
        int64_t best = -1;
        while (size > 0) {
            cvx_patch_entry here = cvx_patch_pop(heap, &size);
            order[done++] = here.cell;
            for (k = 0; k < degree; ++k) {
                int64_t other = here.cell + offsets[k];
                cvx_patch_entry item;
                double value;
                if (closed[other]) continue;
                closed[other] = 1;
                value = level[other];
                if (value < here.level) value = here.level;
                filled[other] = value;
                parent[other] = here.cell;
                item.level = value;
                item.counter = counter++;
                item.cell = other;
                cvx_patch_push(heap, &size, item);
            }
        }
        /* Every cell before `scan` is closed: a closed cell never opens. */
        while (scan < count && closed[scan]) ++scan;
        for (i = scan; i < count; ++i) {
            if (!closed[i] && (best < 0 || level[i] < level[best])) best = i;
        }
        if (best < 0) break;
        {
            cvx_patch_entry item;
            closed[best] = 1;
            item.level = level[best];
            item.counter = counter++;
            item.cell = best;
            cvx_patch_push(heap, &size, item);
        }
    }
    *taken = done;
    free(heap);
    return 0;
}

/* downscale.fill_depressions's surface, flooded once rather than relaxed
 * pass by pass: an `h` by `w` patch of `elevation`, `drains` one byte a
 * cell (the sea and the rim, which keep their heights), `rise` each cell's
 * least step above the neighbour it drains to. A cell's level is
 * max(elevation, lowest edge neighbour's level + rise), its four edge
 * neighbours only, nothing beyond the patch: the fixed point the
 * Planchon-Darboux passes settle to, by the same double arithmetic, each
 * cell set once from the first neighbour to leave the heap (the lowest).
 * Cells no drain reaches keep their elevation. Returns 0, or 1 when it
 * cannot allocate its heap (nothing is written then). */
CVX_EXPORT int cvx_fill_rise(const double *elevation, const uint8_t *drains,
                             const double *rise, int64_t h, int64_t w, double *filled) {
    cvx_flood_entry *heap;
    uint8_t *done;
    int64_t count = h * w, size = 0, i, k;
    const int64_t step_row[4] = {-1, 1, 0, 0};
    const int64_t step_col[4] = {0, 0, -1, 1};
    heap = (cvx_flood_entry *)malloc((size_t)(count + 1) * sizeof(cvx_flood_entry));
    done = (uint8_t *)calloc((size_t)(count + 1), 1);
    if (!heap || !done) {
        free(heap);
        free(done);
        return 1;
    }
    for (i = 0; i < count; ++i) {
        filled[i] = elevation[i];
        if (drains[i]) {
            done[i] = 1;
            cvx_flood_push(heap, &size, elevation[i], i);
        }
    }
    while (size > 0) {
        cvx_flood_entry here = cvx_flood_pop(heap, &size);
        int64_t row = here.cell / w, col = here.cell % w;
        for (k = 0; k < 4; ++k) {
            int64_t r = row + step_row[k], c = col + step_col[k], other;
            double lowered, value;
            if (r < 0 || r >= h || c < 0 || c >= w) continue;
            other = r * w + c;
            if (done[other]) continue;
            done[other] = 1;
            lowered = here.level + rise[other];
            /* NumPy's maximum(elevation, lowered). */
            value = elevation[other] >= lowered ? elevation[other] : lowered;
            filled[other] = value;
            cvx_flood_push(heap, &size, value, other);
        }
    }
    free(done);
    free(heap);
    return 0;
}

/* downscale.accumulate_flow's sweep: each of `count` cells in `order` hands
 * its water to its receiver (none where it is below zero), the same double
 * additions in the same order as the Python loop. `order` and `receiver`
 * are checked to lie on the patch by the caller. */
CVX_EXPORT void cvx_accumulate(const int64_t *order, int64_t count, const int64_t *receiver,
                               double *accumulation) {
    int64_t i;
    for (i = 0; i < count; ++i) {
        int64_t cell = order[i], target = receiver[cell];
        if (target >= 0) accumulation[target] += accumulation[cell];
    }
}

/* depression_hierarchy.build_hierarchy's sweep: land enters in increasing
 * height, plateau by plateau; union-find tracks the flooded components and
 * a merge forest keeps each one's identity before it joins another. The
 * routine below is the Python sweep step for step: the same plateau walk,
 * the same contacts and their order, Python's math.fsum (CPython's own
 * algorithm) and NumPy's pairwise sum where the Python takes them, so
 * every record and every junction is the Python's. */

/* CPython's math.fsum for finite summands whose partial sums stay finite
 * (Modules/mathmodule.c). `partials` has room for `count` values. Returns
 * 0, or 1 when a value or a partial sum is not finite (the caller then
 * leaves the whole call to the Python, which raises as it always did). */
static int cvx_fsum(const double *values, int64_t count, double *partials, double *sum) {
    int64_t n = 0, i, j, k;
    double x, y, t, hi, yr, lo = 0.0;
    for (k = 0; k < count; ++k) {
        x = values[k];
        if (!isfinite(x)) return 1;
        for (i = j = 0; j < n; ++j) {
            y = partials[j];
            if (fabs(x) < fabs(y)) {
                t = x;
                x = y;
                y = t;
            }
            hi = x + y;
            yr = hi - x;
            lo = y - yr;
            if (lo != 0.0) partials[i++] = lo;
            x = hi;
        }
        n = i;
        if (x != 0.0) {
            if (!isfinite(x)) return 1;
            partials[n++] = x;
        }
    }
    hi = 0.0;
    if (n > 0) {
        hi = partials[--n];
        while (n > 0) {
            x = hi;
            y = partials[--n];
            hi = x + y;
            yr = hi - x;
            lo = y - yr;
            if (lo != 0.0) break;
        }
        if (n > 0 && ((lo < 0.0 && partials[n - 1] < 0.0) ||
                      (lo > 0.0 && partials[n - 1] > 0.0))) {
            y = lo * 2.0;
            x = hi + y;
            yr = x - hi;
            if (y == yr) hi = x;
        }
    }
    *sum = hi;
    return 0;
}

/* A growable int64 or double list. */
typedef struct { int64_t *v; int64_t n, cap; } cvx_ints;
typedef struct { double *v; int64_t n, cap; } cvx_doubles;

static int cvx_ints_push(cvx_ints *list, int64_t value) {
    if (list->n == list->cap) {
        int64_t cap = list->cap ? 2 * list->cap : 256;
        int64_t *grown = (int64_t *)realloc(list->v, (size_t)cap * sizeof(int64_t));
        if (!grown) return 1;
        list->v = grown;
        list->cap = cap;
    }
    list->v[list->n++] = value;
    return 0;
}

static int cvx_doubles_push(cvx_doubles *list, double value) {
    if (list->n == list->cap) {
        int64_t cap = list->cap ? 2 * list->cap : 256;
        double *grown = (double *)realloc(list->v, (size_t)cap * sizeof(double));
        if (!grown) return 1;
        list->v = grown;
        list->cap = cap;
    }
    list->v[list->n++] = value;
    return 0;
}

/* What the sweep found, for world/flood_kernel.py to read and free.
 * Records are node ids 1..records (index id - 1). A spill or capacity of
 * None is NaN with its `closed` flag 0. Children and junction contacts are
 * runs: record r's children are child[child_start[r] .. child_start[r+1]),
 * junction j's contacts are contact rows [contact_start[j] ..
 * contact_start[j+1]), each (node, inside cell, plateau cell). */
typedef struct {
    int64_t records;
    int64_t *parent, *pit, *spill_from, *spill_to, *junction, *closed, *child_start;
    double *birth, *spill, *area, *capacity;
    int64_t children;
    int64_t *child;
    int64_t junctions;
    double *level;
    int64_t *contact_start;
    int64_t contacts;
    int64_t *contact;  /* 3 per row */
} cvx_hierarchy_result;

/* world/analysis.py's `_label_components`: the four-connected components
 * of `inside` (h * w, longitude wrapping, latitude not), filled by a stack
 * exactly as the Python fills them: starts in flat order, each popped cell
 * listed and its area added in pop order, its south, north, east and west
 * neighbours labelled as they are pushed. `labels` (h * w, -1 outside) is
 * filled; `cells` takes every inside cell, component after component, in
 * the order the Python lists them; `starts` (components + 1) and `areas`
 * (components) take each component's run and area; `stack` is scratch of
 * at least the inside cells' count. Returns the number of components. */
CVX_EXPORT int64_t cvx_label4(int64_t h, int64_t w, const uint8_t *inside,
                              const double *cell_area, int32_t *labels, int64_t *cells,
                              int64_t *starts, double *areas, int64_t *stack) {
    int64_t n = h * w, start, listed = 0, current = 0;
    for (start = 0; start < n; ++start) labels[start] = -1;
    for (start = 0; start < n; ++start) {
        int64_t top = 0;
        double area = 0.0;
        if (!inside[start] || labels[start] != -1) continue;
        stack[top++] = start;
        labels[start] = (int32_t)current;
        starts[current] = listed;
        while (top > 0) {
            int64_t index = stack[--top], y = index / w, x = index % w, k;
            int64_t ys[4], xs[4];
            cells[listed++] = index;
            area += cell_area[index];
            ys[0] = y + 1; xs[0] = x;
            ys[1] = y - 1; xs[1] = x;
            ys[2] = y;     xs[2] = (x + 1) % w;
            ys[3] = y;     xs[3] = (x - 1 + w) % w;
            for (k = 0; k < 4; ++k) {
                int64_t other;
                if (ys[k] < 0 || ys[k] >= h) continue;
                other = ys[k] * w + xs[k];
                if (inside[other] && labels[other] == -1) {
                    labels[other] = (int32_t)current;
                    stack[top++] = other;
                }
            }
        }
        areas[current] = area;
        ++current;
    }
    starts[current] = listed;
    return current;
}

CVX_EXPORT void cvx_hierarchy_free(cvx_hierarchy_result *result) {
    if (!result) return;
    free(result->parent);
    free(result->pit);
    free(result->spill_from);
    free(result->spill_to);
    free(result->junction);
    free(result->closed);
    free(result->child_start);
    free(result->birth);
    free(result->spill);
    free(result->area);
    free(result->capacity);
    free(result->child);
    free(result->level);
    free(result->contact_start);
    free(result->contact);
    free(result);
}

typedef struct {
    cvx_ints parent, pit, spill_from, spill_to, junction, closed, child_start, child;
    cvx_doubles birth, spill, area, capacity;
    cvx_doubles level;
    cvx_ints contact_start, contact;
} cvx_forest;

static void cvx_forest_free(cvx_forest *f) {
    free(f->parent.v);
    free(f->pit.v);
    free(f->spill_from.v);
    free(f->spill_to.v);
    free(f->junction.v);
    free(f->closed.v);
    free(f->child_start.v);
    free(f->child.v);
    free(f->birth.v);
    free(f->spill.v);
    free(f->area.v);
    free(f->capacity.v);
    free(f->level.v);
    free(f->contact_start.v);
    free(f->contact.v);
    memset(f, 0, sizeof(*f));
}

static int64_t cvx_root(int64_t *union_of, int64_t cell) {
    while (union_of[cell] != cell) {
        union_of[cell] = union_of[union_of[cell]];
        cell = union_of[cell];
    }
    return cell;
}

static int cvx_compare_int64(const void *a, const void *b) {
    int64_t x = *(const int64_t *)a, y = *(const int64_t *)b;
    return (x > y) - (x < y);
}

/* One plateau's contacts: the component each touches, and the least
 * (inside cell, plateau cell) edge to it. */
typedef struct {
    int64_t component;
    int64_t inside;
    int64_t cell;
} cvx_contact;

static int cvx_compare_contact(const void *a, const void *b) {
    return cvx_compare_int64(&((const cvx_contact *)a)->component,
                             &((const cvx_contact *)b)->component);
}

/* The sweep. `order` is the land cells in increasing height (a stable
 * sort), `union_of` each cell's union parent (the sea already joined to its
 * first cell), `active` the sea, `owned`, `tree`, `component_area` and
 * `component_moment` zero; all of them are left as the Python leaves its
 * own. Returns 0 with *out set, 1 when out of memory, 2 for a value it
 * leaves to the Python (a non-finite sum, or negative storage, which the
 * Python raises on); nothing is kept then. */
CVX_EXPORT int cvx_hierarchy(const int64_t *adjacent, int64_t degree, const double *heights,
                             const double *cell_area, const uint8_t *is_land, int64_t count,
                             const int64_t *order, int64_t order_count, uint8_t *active,
                             int64_t *union_of, int64_t *tree, double *component_area,
                             double *component_moment, int64_t *owned,
                             cvx_hierarchy_result **out) {
    cvx_forest f;
    int64_t *plateau = NULL, *slot = NULL;
    cvx_contact *contacts = NULL;
    double *gathered = NULL, *moments = NULL, *summands = NULL, *partials = NULL;
    int64_t summand_cap = 0;
    int64_t s, k;
    int status = 0;
    cvx_hierarchy_result *result = NULL;
    memset(&f, 0, sizeof(f));
    *out = NULL;
    plateau = (int64_t *)malloc((size_t)(count + 1) * sizeof(int64_t));
    slot = (int64_t *)malloc((size_t)(count + 1) * sizeof(int64_t));
    contacts = (cvx_contact *)malloc((size_t)(count + 1) * sizeof(cvx_contact));
    gathered = (double *)malloc((size_t)(count + 1) * sizeof(double));
    moments = (double *)malloc((size_t)(count + 1) * sizeof(double));
    if (!plateau || !slot || !contacts || !gathered || !moments) {
        status = 1;
        goto done;
    }
    for (k = 0; k < count; ++k) slot[k] = -1;
    if (cvx_ints_push(&f.child_start, 0) || cvx_ints_push(&f.contact_start, 0)) {
        status = 1;
        goto done;
    }
    for (s = 0; s < order_count; ++s) {
        int64_t start = order[s], size = 1, at, found = 0, c, node_id, child_count = 0;
        int64_t first_child, drains = 0, representative;
        double level = heights[start], total_area = 0.0, total_moment = 0.0;
        if (active[start]) continue;
        plateau[0] = start;
        active[start] = 1;
        for (at = 0; at < size; ++at) {
            int64_t cell = plateau[at];
            const int64_t *around = adjacent + cell * degree;
            for (k = 0; k < degree; ++k) {
                int64_t near = around[k];
                if (is_land[near] && heights[near] == level) {
                    if (!active[near]) {
                        active[near] = 1;
                        plateau[size++] = near;
                    }
                } else if (active[near]) {
                    int64_t component = cvx_root(union_of, near);
                    /* contacts[component] = min((near, cell), contacts.get(...)) */
                    if (slot[component] < 0) {
                        slot[component] = found;
                        contacts[found].component = component;
                        contacts[found].inside = near;
                        contacts[found].cell = cell;
                        found += 1;
                    } else {
                        cvx_contact *held = &contacts[slot[component]];
                        if (near < held->inside || (near == held->inside && cell < held->cell)) {
                            held->inside = near;
                            held->cell = cell;
                        }
                    }
                }
            }
        }
        for (c = 0; c < found; ++c) slot[contacts[c].component] = -1;
        /* components = sorted(contacts): distinct, so by component alone. */
        qsort(contacts, (size_t)found, sizeof(cvx_contact), cvx_compare_contact);
        /* children = tuple(sorted(tree[c] for c in components if tree[c])) */
        first_child = f.child.n;
        for (c = 0; c < found; ++c) {
            int64_t node = tree[contacts[c].component];
            if (node) {
                if (cvx_ints_push(&f.child, node)) { status = 1; goto done; }
                child_count += 1;
            } else {
                drains = 1;
            }
        }
        qsort(f.child.v + first_child, (size_t)child_count, sizeof(int64_t), cvx_compare_int64);
        if (drains) {
            node_id = 0;
            f.child.n = first_child;
        } else if (child_count == 1) {
            node_id = f.child.v[first_child];
            f.child.n = first_child;
        } else {
            int64_t pit;
            node_id = f.parent.n + 1;
            if (child_count) {
                /* min(children's pits, key=(height, cell)) */
                pit = f.pit.v[f.child.v[first_child] - 1];
                for (c = first_child + 1; c < f.child.n; ++c) {
                    int64_t other = f.pit.v[f.child.v[c] - 1];
                    if (heights[other] < heights[pit] || (heights[other] == heights[pit] && other < pit)) pit = other;
                }
            } else {
                pit = plateau[0];
                for (at = 1; at < size; ++at) if (plateau[at] < pit) pit = plateau[at];
            }
            if (cvx_ints_push(&f.parent, -1) || cvx_ints_push(&f.pit, pit)
                    || cvx_doubles_push(&f.birth, level) || cvx_doubles_push(&f.spill, NAN)
                    || cvx_ints_push(&f.spill_from, -1) || cvx_ints_push(&f.spill_to, -1)
                    || cvx_doubles_push(&f.area, 0.0) || cvx_doubles_push(&f.capacity, NAN)
                    || cvx_ints_push(&f.junction, -1) || cvx_ints_push(&f.closed, 0)
                    || cvx_ints_push(&f.child_start, f.child.n)) {
                status = 1;
                goto done;
            }
        }
        if (drains || child_count > 1) {
            int64_t junction = f.level.n;
            if (cvx_doubles_push(&f.level, level)) { status = 1; goto done; }
            for (c = 0; c < found; ++c) {
                if (cvx_ints_push(&f.contact, tree[contacts[c].component])
                        || cvx_ints_push(&f.contact, contacts[c].inside)
                        || cvx_ints_push(&f.contact, contacts[c].cell)) {
                    status = 1;
                    goto done;
                }
            }
            if (cvx_ints_push(&f.contact_start, f.contact.n / 3)) { status = 1; goto done; }
            for (c = 0; c < found; ++c) {
                int64_t component = contacts[c].component, closing = tree[component], r;
                double rise, capacity, pair[2], scratch[2];
                if (!closing) continue;
                r = closing - 1;
                /* close(): fsum(((level - birth) * area, -moment)) */
                rise = (level - f.birth.v[r]) * component_area[component];
                pair[0] = rise;
                pair[1] = -component_moment[component];
                if (cvx_fsum(pair, 2, scratch, &capacity)) { status = 2; goto done; }
                if (capacity < -1e-10 * (fabs(rise) > 1.0 ? fabs(rise) : 1.0)) { status = 2; goto done; }
                f.parent.v[r] = node_id;
                f.spill.v[r] = level;
                f.spill_from.v[r] = contacts[c].inside;
                f.spill_to.v[r] = contacts[c].cell;
                f.area.v[r] = component_area[component];
                f.capacity.v[r] = capacity > 0.0 ? capacity : 0.0;
                f.junction.v[r] = junction;
                f.closed.v[r] = 1;
            }
        }
        /* The representative: the sea's, else the largest (the first of
         * equal ones), else the plateau's first cell. */
        if (drains) {
            representative = start;
            for (c = 0; c < found; ++c) {
                if (tree[contacts[c].component] == 0) {
                    representative = contacts[c].component;
                    break;
                }
            }
        } else if (found) {
            representative = contacts[0].component;
            for (c = 1; c < found; ++c) {
                if (component_area[contacts[c].component] > component_area[representative]) {
                    representative = contacts[c].component;
                }
            }
        } else {
            representative = start;
        }
        if (node_id) {
            double birth = f.birth.v[node_id - 1], own_area, own_moment, sum;
            if (size == 1) {
                /* A NumPy sum of one value adds it to zero. */
                own_area = 0.0 + cell_area[start];
                own_moment = 0.0 + cell_area[start] * (heights[start] - birth);
            } else {
                for (at = 0; at < size; ++at) {
                    gathered[at] = cell_area[plateau[at]];
                    moments[at] = cell_area[plateau[at]] * (heights[plateau[at]] - birth);
                }
                own_area = cvx_numpy_sum(gathered, size);
                own_moment = cvx_numpy_sum(moments, size);
            }
            if (found + 1 > summand_cap) {
                double *grown;
                summand_cap = 2 * (found + 1);
                grown = (double *)realloc(summands, (size_t)summand_cap * sizeof(double));
                if (!grown) { status = 1; goto done; }
                summands = grown;
                grown = (double *)realloc(partials, (size_t)summand_cap * sizeof(double));
                if (!grown) { status = 1; goto done; }
                partials = grown;
            }
            summands[0] = own_area;
            for (c = 0; c < found; ++c) summands[c + 1] = component_area[contacts[c].component];
            if (cvx_fsum(summands, found + 1, partials, &sum)) { status = 2; goto done; }
            total_area = sum;
            summands[0] = own_moment;
            for (c = 0; c < found; ++c) {
                int64_t component = contacts[c].component;
                summands[c + 1] = component_moment[component]
                    + (f.birth.v[tree[component] - 1] - birth) * component_area[component];
            }
            if (cvx_fsum(summands, found + 1, partials, &sum)) { status = 2; goto done; }
            total_moment = sum;
        }
        for (c = 0; c < found; ++c) union_of[contacts[c].component] = representative;
        for (at = 0; at < size; ++at) {
            union_of[plateau[at]] = representative;
            owned[plateau[at]] = node_id;
        }
        tree[representative] = node_id;
        component_area[representative] = total_area;
        component_moment[representative] = total_moment;
    }
    result = (cvx_hierarchy_result *)calloc(1, sizeof(cvx_hierarchy_result));
    if (!result) { status = 1; goto done; }
    result->records = f.parent.n;
    result->parent = f.parent.v;
    result->pit = f.pit.v;
    result->spill_from = f.spill_from.v;
    result->spill_to = f.spill_to.v;
    result->junction = f.junction.v;
    result->closed = f.closed.v;
    result->child_start = f.child_start.v;
    result->birth = f.birth.v;
    result->spill = f.spill.v;
    result->area = f.area.v;
    result->capacity = f.capacity.v;
    result->children = f.child.n;
    result->child = f.child.v;
    result->junctions = f.level.n;
    result->level = f.level.v;
    result->contact_start = f.contact_start.v;
    result->contacts = f.contact.n / 3;
    result->contact = f.contact.v;
    memset(&f, 0, sizeof(f));
    *out = result;
done:
    cvx_forest_free(&f);
    free(plateau);
    free(slot);
    free(contacts);
    free(gathered);
    free(moments);
    free(summands);
    free(partials);
    return status;
}

/* depression_hierarchy.native_drainage's walk across true flats: each
 * plateau of equal-height land is gathered from its first cell, its exits
 * (cells that already descend, then equal-height sea neighbours) found, and
 * the plateau routed outward from them breadth first, as the Python does it.
 * `seen` is one byte per cell, set for every cell that is not a flat land
 * cell; `receiver` and `distance` are updated in place. Returns 0, or 1
 * when out of memory (nothing is guaranteed written then; the caller
 * starts the Python walk from its own copies). */
CVX_EXPORT int cvx_native_flats(const int64_t *adjacent, int64_t degree, const double *height,
                                const uint8_t *land, const uint8_t *flat_land, uint8_t *seen,
                                int64_t *receiver, int64_t *distance, int64_t count) {
    int64_t *plateau = (int64_t *)malloc((size_t)(count + 1) * sizeof(int64_t));
    int64_t *queue = (int64_t *)malloc((size_t)(count + 1) * sizeof(int64_t));
    int64_t *stamp = (int64_t *)malloc((size_t)(count + 1) * sizeof(int64_t));
    int64_t start, k, mark = 0;
    if (!plateau || !queue || !stamp) {
        free(plateau);
        free(queue);
        free(stamp);
        return 1;
    }
    for (k = 0; k < count; ++k) stamp[k] = -1;
    for (start = 0; start < count; ++start) {
        int64_t size = 1, at, exits = 0, length, cell;
        double level;
        if (!flat_land[start] || seen[start]) continue;
        level = height[start];
        plateau[0] = start;
        seen[start] = 1;
        for (at = 0; at < size; ++at) {
            const int64_t *around = adjacent + plateau[at] * degree;
            for (k = 0; k < degree; ++k) {
                int64_t near = around[k];
                if (!seen[near] && height[near] == level) {
                    seen[near] = 1;
                    plateau[size++] = near;
                }
            }
        }
        /* exits: the cells that already descend, then the cells with an
         * equal-height sea neighbour (the lowest index of them); sorted. */
        for (at = 0; at < size; ++at) {
            if (receiver[plateau[at]] >= 0) queue[exits++] = plateau[at];
        }
        for (at = 0; at < size; ++at) {
            int64_t lowest = -1;
            const int64_t *around;
            cell = plateau[at];
            if (receiver[cell] >= 0) continue;
            around = adjacent + cell * degree;
            for (k = 0; k < degree; ++k) {
                int64_t near = around[k];
                if (!land[near] && height[near] == height[cell] && (lowest < 0 || near < lowest)) lowest = near;
            }
            if (lowest >= 0) {
                receiver[cell] = lowest;
                queue[exits++] = cell;
            }
        }
        if (exits) {
            qsort(queue, (size_t)exits, sizeof(int64_t), cvx_compare_int64);
        } else {
            queue[0] = plateau[0];
            for (at = 1; at < size; ++at) if (plateau[at] < queue[0]) queue[0] = plateau[at];
            exits = 1;
        }
        mark += 1;
        for (at = 0; at < exits; ++at) stamp[queue[at]] = mark;
        length = exits;
        for (at = 0; at < length; ++at) {
            const int64_t *around;
            cell = queue[at];
            around = adjacent + cell * degree;
            for (k = 0; k < degree; ++k) {
                int64_t near = around[k];
                if (land[near] && height[near] == level && stamp[near] != mark) {
                    stamp[near] = mark;
                    queue[length++] = near;
                    receiver[near] = cell;
                    distance[near] = distance[cell] + 1;
                }
            }
        }
    }
    free(plateau);
    free(queue);
    free(stamp);
    return 0;
}


/* ------------------------------------------------------------------ */
/* Routes: the decision maps' searches over native cells.             */
/* ------------------------------------------------------------------ */

/* world/decision_routing.py's `spread_proxy` and `sailing_cost_surface`
 * are Dijkstra searches in Python over a NativeRouter's cells
 * (world/transport_routing.py): a heap of (score, cell), each popped cell
 * relaxing its eight neighbours. The routines below are those loops line
 * for line in double arithmetic: the router's step order, seam and corner
 * rules, its distances handed in; Python's min/max; and the bearings of
 * `TravelGrid.bearing` handed in as a table the Python fills by calling
 * it, so no libm or CPython hypot is reproduced here. Every heap key
 * (score, cell) is unique, so cells leave the heap in heapq's order
 * whatever its layout. world/route_kernel.py loads them;
 * tests/test_route_kernel.py compares both ways. They keep no state and
 * run on the calling thread. `cvx_route_version` lets the loader refuse a
 * library built from other source. */

#define CVX_ROUTE_VERSION 2

CVX_EXPORT int cvx_route_version(void) {
    return CVX_ROUTE_VERSION;
}

typedef struct {
    double score;
    int64_t cell;
} cvx_route_entry;

typedef struct {
    cvx_route_entry *items;
    int64_t size;
    int64_t capacity;
} cvx_route_heap;

static int cvx_route_before(const cvx_route_entry *a, const cvx_route_entry *b) {
    return a->score < b->score || (a->score == b->score && a->cell < b->cell);
}

static int cvx_route_push(cvx_route_heap *heap, double score, int64_t cell) {
    int64_t at;
    if (heap->size == heap->capacity) {
        int64_t grown = heap->capacity ? heap->capacity * 2 : 1024;
        cvx_route_entry *items = (cvx_route_entry *)realloc(
            heap->items, (size_t)grown * sizeof(cvx_route_entry));
        if (items == NULL) return 2;
        heap->items = items;
        heap->capacity = grown;
    }
    at = heap->size++;
    heap->items[at].score = score;
    heap->items[at].cell = cell;
    while (at > 0) {
        int64_t parent = (at - 1) / 2;
        cvx_route_entry swap;
        if (!cvx_route_before(&heap->items[at], &heap->items[parent])) break;
        swap = heap->items[at];
        heap->items[at] = heap->items[parent];
        heap->items[parent] = swap;
        at = parent;
    }
    return 0;
}

static cvx_route_entry cvx_route_pop(cvx_route_heap *heap) {
    cvx_route_entry top = heap->items[0];
    int64_t at = 0;
    heap->items[0] = heap->items[--heap->size];
    for (;;) {
        int64_t left = 2 * at + 1, right = left + 1, least = at;
        cvx_route_entry swap;
        if (left < heap->size && cvx_route_before(&heap->items[left], &heap->items[least])) least = left;
        if (right < heap->size && cvx_route_before(&heap->items[right], &heap->items[least])) least = right;
        if (least == at) break;
        swap = heap->items[at];
        heap->items[at] = heap->items[least];
        heap->items[least] = swap;
        at = least;
    }
    return top;
}

/* NativeRouter.neighbours of (row, col): up to eight (cell, km, dr, dc),
 * in STEPS order. `links` is diagonal_links or NULL. Returns the count. */
static const int cvx_route_steps[8][2] = {
    {-1, 0}, {1, 0}, {0, -1}, {0, 1}, {-1, -1}, {-1, 1}, {1, -1}, {1, 1}};

static int cvx_route_neighbours(int64_t row, int64_t col, int64_t h, int64_t w,
                                const uint8_t *mask, const uint8_t *links, double vertical,
                                const double *horizontal, const double *diagonal,
                                int64_t *cells, double *km, int *drs, int *dcs) {
    int s, n = 0;
    for (s = 0; s < 8; ++s) {
        int dr = cvx_route_steps[s][0], dc = cvx_route_steps[s][1];
        int64_t rr = row + dr, cc = ((col + dc) % w + w) % w;
        if (rr < 0 || rr >= h || !mask[rr * w + cc]) continue;
        if (dr && dc) {
            int explicit_link = links != NULL && links[row * w + col] && links[rr * w + cc];
            if (!explicit_link && (!mask[row * w + cc] || !mask[rr * w + col])) continue;
            km[n] = diagonal[row < rr ? row : rr];
        } else {
            km[n] = dr ? vertical : horizontal[row];
        }
        cells[n] = rr * w + cc;
        drs[n] = dr;
        dcs[n] = dc;
        ++n;
    }
    return n;
}

/* spread_proxy's search: from the seeds already in `distance` (their
 * scores, -log of their strength, in `seed_cells` order), each step costs
 * km / decay_km and nothing past `limit` is kept. Returns 0, or 2 when
 * memory ran out (`distance` is then incomplete). */
CVX_EXPORT int cvx_route_spread(int64_t h, int64_t w, const uint8_t *mask, const uint8_t *links,
                                double vertical, const double *horizontal,
                                const double *diagonal, const int64_t *seed_cells,
                                int64_t seeds, double decay_km, double limit,
                                double *distance) {
    cvx_route_heap heap = {NULL, 0, 0};
    int64_t i;
    int status = 0;
    for (i = 0; i < seeds && status == 0; ++i) {
        status = cvx_route_push(&heap, distance[seed_cells[i]], seed_cells[i]);
    }
    while (status == 0 && heap.size > 0) {
        cvx_route_entry top = cvx_route_pop(&heap);
        int64_t cells[8];
        double km[8];
        int drs[8], dcs[8], n, k;
        if (top.score != distance[top.cell]) continue;
        n = cvx_route_neighbours(top.cell / w, top.cell % w, h, w, mask, links, vertical,
                                 horizontal, diagonal, cells, km, drs, dcs);
        for (k = 0; k < n; ++k) {
            double candidate = top.score + km[k] / decay_km;
            if (candidate <= limit && candidate < distance[cells[k]]) {
                distance[cells[k]] = candidate;
                status = cvx_route_push(&heap, candidate, cells[k]);
                if (status) break;
            }
        }
    }
    free(heap.items);
    return status;
}

/* Python's min(hi, max(lo, ...)) as written: max(lo, min(hi, x)). */
static inline double cvx_route_clamp(double lo, double hi, double x) {
    double m = x < hi ? x : hi;
    return m > lo ? m : lo;
}

/* sailing_cost_surface's search from `starts` (score 0, ascending). The
 * bearing of a step from (r, c) to (r + dr, c + dc) is
 * (east, north)[(r * 3 + dr + 1) * kinds + bearing_kind[c * 3 + dc + 1]];
 * `inbound` reads each step from the neighbour to the cell, as the Python
 * swaps them. The four planes start at inf, inf, 0, 0 and are filled as
 * the Python fills them. Returns 0, or 2 when memory ran out. */
CVX_EXPORT int cvx_route_sailing(int64_t h, int64_t w, const uint8_t *mask, const uint8_t *links,
                                 double vertical, const double *horizontal,
                                 const double *diagonal, const double *cost,
                                 const double *wind_u, const double *wind_v,
                                 const double *current_u, const double *current_v,
                                 const double *east, const double *north,
                                 const int32_t *bearing_kind, int64_t kinds,
                                 double current_scale, int inbound,
                                 const int64_t *starts, int64_t start_count,
                                 double *distance, double *physical,
                                 double *wind_total, double *current_total) {
    cvx_route_heap heap = {NULL, 0, 0};
    int64_t i;
    int status = 0;
    for (i = 0; i < start_count && status == 0; ++i) {
        distance[starts[i]] = physical[starts[i]] = 0.0;
        status = cvx_route_push(&heap, 0.0, starts[i]);
    }
    while (status == 0 && heap.size > 0) {
        cvx_route_entry top = cvx_route_pop(&heap);
        int64_t cells[8], row, col;
        double km[8];
        int drs[8], dcs[8], n, k;
        if (top.score != distance[top.cell]) continue;
        row = top.cell / w;
        col = top.cell % w;
        n = cvx_route_neighbours(row, col, h, w, mask, links, vertical, horizontal, diagonal,
                                 cells, km, drs, dcs);
        for (k = 0; k < n; ++k) {
            int64_t other = cells[k], left = inbound ? other : top.cell;
            int64_t right = inbound ? top.cell : other;
            int64_t start_row = inbound ? other / w : row;
            int64_t start_col = inbound ? other % w : col;
            int dr = inbound ? -drs[k] : drs[k], dc = inbound ? -dcs[k] : dcs[k];
            int64_t at = (start_row * 3 + dr + 1) * kinds + bearing_kind[start_col * 3 + dc + 1];
            double e = east[at], nn = north[at];
            double wind = cvx_route_clamp(-1.0, 1.0,
                (0.5 * (wind_u[left] + wind_u[right]) * e
                 + 0.5 * (wind_v[left] + wind_v[right]) * nn) / 12.0);
            double current = cvx_route_clamp(-1.0, 1.0,
                (0.5 * (current_u[left] + current_u[right]) * e
                 + 0.5 * (current_v[left] + current_v[right]) * nn) / current_scale);
            double factor = cvx_route_clamp(0.55, 1.75, 1.0 - 0.28 * wind - 0.22 * current);
            double candidate = top.score + km[k] * 0.5 * (cost[left] + cost[right]) * factor;
            if (candidate < distance[other]) {
                distance[other] = candidate;
                physical[other] = physical[top.cell] + km[k];
                wind_total[other] = wind_total[top.cell] + wind * km[k];
                current_total[other] = current_total[top.cell] + current * km[k];
                status = cvx_route_push(&heap, candidate, other);
                if (status) break;
            }
        }
    }
    free(heap.items);
    return status;
}

/* world/transport_routing.py's `NativeRouter._search`: the A* search of a
 * road, sea lane or pass bypass between two cells, without an edge
 * multiplier. The heap holds (bound, travelled, cell) as heapq's tuples
 * do and is ordered by all three, so cells leave it in heapq's order; a
 * cell's best distance and its predecessor stand in for the Python's
 * dicts (`seen` says a cell has an entry, so nothing is filled first).
 * The estimate is the Python's `heuristic` written out: the haversine term
 * from the planes it hands in, `min(1., max(0., a))`, and libm's sqrt and
 * asin, which are what CPython's math module calls. `bounded` gives
 * `max_cost`. On success `path` holds the cells from the goal back to the
 * start and `path_length` their count. Returns 0 when found, 1 when there
 * is no route (or none within `max_cost`), 2 when memory ran out. */
typedef struct {
    double bound;
    double travelled;
    int64_t cell;
} cvx_astar_entry;

typedef struct {
    cvx_astar_entry *items;
    int64_t size;
    int64_t capacity;
} cvx_astar_heap;

static int cvx_astar_before(const cvx_astar_entry *a, const cvx_astar_entry *b) {
    if (a->bound != b->bound) return a->bound < b->bound;
    if (a->travelled != b->travelled) return a->travelled < b->travelled;
    return a->cell < b->cell;
}

static int cvx_astar_push(cvx_astar_heap *heap, double bound, double travelled, int64_t cell) {
    int64_t at;
    if (heap->size == heap->capacity) {
        int64_t grown = heap->capacity ? heap->capacity * 2 : 1024;
        cvx_astar_entry *items = (cvx_astar_entry *)realloc(
            heap->items, (size_t)grown * sizeof(cvx_astar_entry));
        if (items == NULL) return 2;
        heap->items = items;
        heap->capacity = grown;
    }
    at = heap->size++;
    heap->items[at].bound = bound;
    heap->items[at].travelled = travelled;
    heap->items[at].cell = cell;
    while (at > 0) {
        int64_t parent = (at - 1) / 2;
        cvx_astar_entry swap;
        if (!cvx_astar_before(&heap->items[at], &heap->items[parent])) break;
        swap = heap->items[at];
        heap->items[at] = heap->items[parent];
        heap->items[parent] = swap;
        at = parent;
    }
    return 0;
}

static cvx_astar_entry cvx_astar_pop(cvx_astar_heap *heap) {
    cvx_astar_entry top = heap->items[0];
    int64_t at = 0;
    heap->items[0] = heap->items[--heap->size];
    for (;;) {
        int64_t left = 2 * at + 1, right = left + 1, least = at;
        cvx_astar_entry swap;
        if (left < heap->size && cvx_astar_before(&heap->items[left], &heap->items[least])) least = left;
        if (right < heap->size && cvx_astar_before(&heap->items[right], &heap->items[least])) least = right;
        if (least == at) break;
        swap = heap->items[at];
        heap->items[at] = heap->items[least];
        heap->items[least] = swap;
        at = least;
    }
    return top;
}

static inline double cvx_astar_estimate(int64_t row, int64_t col, int64_t w, int64_t goal_col,
                                        const double *lat_term, const double *cos_term,
                                        const double *sin_lon, double minimum, double radius) {
    double a = lat_term[row] + cos_term[row] * sin_lon[((col - goal_col) % w + w) % w];
    double lo = a > 0.0 ? a : 0.0;          /* max(0., a) */
    double clipped = lo < 1.0 ? lo : 1.0;   /* min(1., ...) */
    return minimum * 2.0 * radius * asin(sqrt(clipped));
}

CVX_EXPORT int cvx_route_astar(int64_t h, int64_t w, const uint8_t *mask, const uint8_t *links,
                               double vertical, const double *horizontal,
                               const double *diagonal, const double *cost,
                               const double *lat_term, const double *cos_term,
                               const double *sin_lon, double minimum, double radius,
                               int64_t source, int64_t target, int bounded, double max_cost,
                               int64_t *path, int64_t *path_length) {
    int64_t n = h * w, goal_col = target % w;
    cvx_astar_heap heap = {NULL, 0, 0};
    uint8_t *seen = (uint8_t *)calloc((size_t)n, 1);
    double *distance = (double *)malloc((size_t)n * sizeof(double));
    int64_t *previous = (int64_t *)malloc((size_t)n * sizeof(int64_t));
    int status = 1;
    *path_length = 0;
    if (seen == NULL || distance == NULL || previous == NULL) {
        status = 2;
        goto done;
    }
    seen[source] = 1;
    distance[source] = 0.0;
    if (cvx_astar_push(&heap, cvx_astar_estimate(source / w, source % w, w, goal_col, lat_term,
                                                 cos_term, sin_lon, minimum, radius),
                       0.0, source)) {
        status = 2;
        goto done;
    }
    while (heap.size > 0) {
        cvx_astar_entry top = cvx_astar_pop(&heap);
        int64_t cells[8], row, col;
        double km[8];
        int drs[8], dcs[8], count, k;
        if (bounded && top.bound > max_cost) break;
        if (top.travelled != distance[top.cell]) continue;
        if (top.cell == target) {
            int64_t cell = target, length = 0;
            path[length++] = cell;
            while (cell != source) {
                cell = previous[cell];
                path[length++] = cell;
            }
            *path_length = length;
            status = 0;
            break;
        }
        row = top.cell / w;
        col = top.cell % w;
        count = cvx_route_neighbours(row, col, h, w, mask, links, vertical, horizontal, diagonal,
                                     cells, km, drs, dcs);
        for (k = 0; k < count; ++k) {
            int64_t other = cells[k];
            double proposed = top.travelled + km[k] * 0.5 * (cost[top.cell] + cost[other]) * 1.0;
            /* proposed < distance.get(other, math.inf) */
            if (proposed < (seen[other] ? distance[other] : INFINITY)) {
                seen[other] = 1;
                distance[other] = proposed;
                previous[other] = top.cell;
                if (cvx_astar_push(&heap, proposed + cvx_astar_estimate(
                                       other / w, other % w, w, goal_col, lat_term, cos_term,
                                       sin_lon, minimum, radius),
                                   proposed, other)) {
                    status = 2;
                    goto done;
                }
            }
        }
    }
done:
    free(heap.items);
    free(seen);
    free(distance);
    free(previous);
    return status;
}

/* ------------------------------------------------------------------ */
/* Names: the look-alike screen of world/naming.py.                   */
/* ------------------------------------------------------------------ */

/* `_SimilarityScreen.candidates`: of the names `start` to `stop`, those a
 * name of phonetic length `length` and letter counts `counts` (26) could
 * pass `similar_at_least` against at `threshold`. Edit distance is at
 * least the letters one word has that the other lacks, counted both ways;
 * a name whose bound exceeds the distance it may have is skipped. The
 * budget is NumPy's `floor((1.0 - threshold) * longest + 1e-9)` as int64,
 * plus one, in the same double operations. `names_counts` is (names, 26)
 * int32; the indices that pass go to `out` in order. Returns their count.
 * world/name_kernel.py loads it; `cvx_names_version` lets the loader
 * refuse a library built from other source. */

#define CVX_NAMES_VERSION 1

CVX_EXPORT int cvx_names_version(void) {
    return CVX_NAMES_VERSION;
}

CVX_EXPORT int64_t cvx_names_screen(const int32_t *lengths, const int32_t *names_counts,
                                    int64_t start, int64_t stop, int32_t length,
                                    const int32_t *counts, double threshold, int64_t *out) {
    int64_t i, found = 0;
    double share = 1.0 - threshold;
    for (i = start; i < stop; ++i) {
        const int32_t *row = names_counts + i * 26;
        int32_t longest = lengths[i] > length ? lengths[i] : length;
        int64_t budget, more = 0, fewer = 0;
        int k;
        if (longest < 1) longest = 1;
        budget = (int64_t)floor(share * (double)longest + 1e-9) + 1;
        for (k = 0; k < 26; ++k) {
            int32_t d = counts[k] - row[k];
            if (d > 0) more += d;
            else fewer -= d;
        }
        if ((more > fewer ? more : fewer) <= budget) out[found++] = i;
    }
    return found;
}

/* ------------------------------------------------------------------ */
/* Ground readings (CartoVox 1.0): the sphere's distance transform's   */
/* first pass and nearest-seed dot products, the dunes' bilinear       */
/* reads and downwind carry, connected water bodies and the drainage   */
/* forest's layers.                                                    */
/* ------------------------------------------------------------------ */

/* world/ground_kernel.py loads these; `cvx_ground_version` lets the
 * loader refuse a library built from other source. Each routine is its
 * NumPy original's arithmetic in its order (comparisons, floors, floor
 * modulo, products and sums one rounding each), or integer bookkeeping
 * whose answer does not depend on the order it is done in. The
 * transcendental steps (cos, arccos, atan2) stay in NumPy. */

#define CVX_GROUND_VERSION 2

CVX_EXPORT int cvx_ground_version(void) {
    return CVX_GROUND_VERSION;
}

/* NumPy's `%` on int64: the result takes the divisor's sign. */
static inline int64_t cvx_floor_mod(int64_t a, int64_t w) {
    int64_t m = a % w;
    return m < 0 ? m + w : m;
}

/* np.clip(x, 0.0, 1.0) of a finite double: minimum(maximum(x, 0), 1),
 * where both of NumPy's forms (scalar and NEON) give +0 for -0. */
static inline double cvx_unit_clip(double x) {
    double y = x > 0.0 ? x : 0.0;
    return y < 1.0 ? y : 1.0;
}

/* --- sphere.jump_flood_distance, pass 1 ---------------------------- */

/* For each of n seed rows (w bytes each, at least one nonzero), the
 * nearest seed column of every column, longitude wrapping, and how many
 * columns away it is: the NumPy's running maximum (west) and minimum
 * (east), wrapped by a width when the row has none on that side, and
 * `east - c < c - west` choosing east. */

typedef struct {
    const uint8_t *held;
    int64_t w;
    int64_t *near_col;
    int64_t *gap;
} cvx_columns_args;

static int cvx_columns_band(const void *data, int64_t begin, int64_t end) {
    const cvx_columns_args *g = (const cvx_columns_args *)data;
    const int64_t w = g->w;
    int64_t r, c;
    for (r = begin; r < end; ++r) {
        const uint8_t *row = g->held + r * w;
        int64_t *near_col = g->near_col + r * w;
        int64_t *gap = g->gap + r * w;
        int64_t first = -1, last = -1, west, east;
        for (c = 0; c < w; ++c) {
            if (row[c]) {
                if (first < 0) first = c;
                last = c;
            }
        }
        if (first < 0) return 1;
        /* East first, right to left, kept in gap[] for the second sweep. */
        east = first + w;
        for (c = w - 1; c >= 0; --c) {
            if (row[c]) east = c;
            gap[c] = east;
        }
        west = last - w;
        for (c = 0; c < w; ++c) {
            int64_t e;
            if (row[c]) west = c;
            e = gap[c];
            if (e - c < c - west) {
                near_col[c] = cvx_floor_mod(e, w);
                gap[c] = e - c;
            } else {
                near_col[c] = cvx_floor_mod(west, w);
                gap[c] = c - west;
            }
        }
    }
    return 0;
}

/* Returns 0, or 1 when a row holds no seed. */
CVX_EXPORT int cvx_ground_nearest_columns(const uint8_t *held, int64_t n, int64_t w,
                                          int64_t *near_col, int64_t *gap, int threads) {
    cvx_columns_args args;
    if (w < 1) return 1;
    args.held = held;
    args.w = w;
    args.near_col = near_col;
    args.gap = gap;
    return cvx_run_bands(cvx_columns_band, &args, n, threads, 1 + CVX_MIN_BAND_CELLS / w);
}

/* --- sphere.jump_flood_distance, the seeds and their dot products --- */

/* best is the envelope's (w, h) winning seed row per column and reversed
 * latitude; the cell (i, c) takes best[c * h + h - 1 - i], as best.T[::-1]
 * reads it, and its seed is rows[b] * w + near_col[b * w + c]. Its dot
 * product with the seed is np.einsum("ijk,ijk->ij") of the two unit
 * vectors, whose rounding depends on how NumPy itself was built:
 *   mode 0: (p0 + p1) + p2
 *   mode 1: (p0 + p2) + p1             (two lanes, no fused multiply-add)
 *   mode 2: fma(x2, y2, p0) + p1       (two lanes with fused multiply-add)
 * world/ground_kernel.einsum_mode asks NumPy which, once a process. */

typedef struct {
    const int64_t *best;
    const int64_t *rows;
    const int64_t *near_col;
    const double *xyz;
    int64_t h, w;
    int mode;
    int64_t *seed;
    double *dot;
} cvx_seed_args;

static inline double cvx_dot3(const double *x, const double *y, int mode) {
    if (mode == 2) return fma(x[2], y[2], x[0] * y[0]) + x[1] * y[1];
    if (mode == 1) return (x[0] * y[0] + x[2] * y[2]) + x[1] * y[1];
    return (x[0] * y[0] + x[1] * y[1]) + x[2] * y[2];
}

static int cvx_seed_band(const void *data, int64_t begin, int64_t end) {
    const cvx_seed_args *g = (const cvx_seed_args *)data;
    const int64_t h = g->h, w = g->w;
    int64_t i, c;
    for (i = begin; i < end; ++i) {
        for (c = 0; c < w; ++c) {
            const int64_t cell = i * w + c;
            const int64_t b = g->best[c * h + (h - 1 - i)];
            const int64_t s = g->rows[b] * w + g->near_col[b * w + c];
            g->seed[cell] = s;
            g->dot[cell] = cvx_dot3(g->xyz + 3 * cell, g->xyz + 3 * s, g->mode);
        }
    }
    return 0;
}

/* Returns 0. The caller has checked every row index and column. */
CVX_EXPORT int cvx_ground_seed_dot(const int64_t *best, const int64_t *rows,
                                   const int64_t *near_col, const double *xyz, int64_t h,
                                   int64_t w, int mode, int64_t *seed, double *dot,
                                   int threads) {
    cvx_seed_args args;
    args.best = best;
    args.rows = rows;
    args.near_col = near_col;
    args.xyz = xyz;
    args.h = h;
    args.w = w;
    args.mode = mode;
    args.seed = seed;
    args.dot = dot;
    return cvx_run_bands(cvx_seed_band, &args, h, threads, 1 + CVX_MIN_BAND_CELLS / (w > 0 ? w : 1));
}

/* Probe for einsum_mode: the three roundings of one dot product. */
CVX_EXPORT double cvx_ground_dot3(const double *x, const double *y, int mode) {
    return cvx_dot3(x, y, mode);
}

/* --- dune_fields._bilinear and carry -------------------------------- */

/* The field at fractional (rows, cols): latitude clamps, longitude
 * wraps, as dune_fields._bilinear computes it:
 *   r0 = clip(floor(row), 0, h-1), r1 = min(r0+1, h-1), fr = clip(row-r0, 0, 1)
 *   c0 = floor(col), fc = col - c0, c0 %= w, c1 = (c0+1) % w
 *   top    = f[r0,c0] * (1-fc) + f[r0,c1] * fc
 *   bottom = f[r1,c0] * (1-fc) + f[r1,c1] * fc
 *   out    = top * (1-fr) + bottom * fr
 * A float32 field is widened to double first, as NumPy promotes it. */

typedef struct {
    const void *field;
    int f32;
    int64_t h, w;
    const double *rows;
    const double *cols;
    double *out;
} cvx_dune_read_args;

static inline double cvx_field_at(const void *field, int f32, int64_t i) {
    return f32 ? (double)((const float *)field)[i] : ((const double *)field)[i];
}

static inline double cvx_dune_bilinear(const void *field, int f32, int64_t h, int64_t w,
                                       double row, double col) {
    int64_t r0 = (int64_t)floor(row), r1, c0, c1;
    double fr, fc, top, bottom;
    if (r0 < 0) r0 = 0;
    if (r0 > h - 1) r0 = h - 1;
    r1 = r0 + 1 < h - 1 ? r0 + 1 : h - 1;
    fr = cvx_unit_clip(row - (double)r0);
    c0 = (int64_t)floor(col);
    fc = col - (double)c0;
    c0 = cvx_floor_mod(c0, w);
    c1 = cvx_floor_mod(c0 + 1, w);
    top = cvx_field_at(field, f32, r0 * w + c0) * (1.0 - fc)
          + cvx_field_at(field, f32, r0 * w + c1) * fc;
    bottom = cvx_field_at(field, f32, r1 * w + c0) * (1.0 - fc)
             + cvx_field_at(field, f32, r1 * w + c1) * fc;
    return top * (1.0 - fr) + bottom * fr;
}

static int cvx_dune_read_band(const void *data, int64_t begin, int64_t end) {
    const cvx_dune_read_args *g = (const cvx_dune_read_args *)data;
    int64_t i;
    for (i = begin; i < end; ++i) {
        g->out[i] = cvx_dune_bilinear(g->field, g->f32, g->h, g->w, g->rows[i], g->cols[i]);
    }
    return 0;
}

/* Returns 0. The caller has checked rows and cols are finite and small. */
CVX_EXPORT int cvx_ground_bilinear(const void *field, int f32, int64_t h, int64_t w,
                                   const double *rows, const double *cols, int64_t count,
                                   double *out, int threads) {
    cvx_dune_read_args args;
    if (h < 1 || w < 1) return 1;
    args.field = field;
    args.f32 = f32;
    args.h = h;
    args.w = w;
    args.rows = rows;
    args.cols = cols;
    args.out = out;
    return cvx_run_bands(cvx_dune_read_band, &args, count, threads, CVX_MIN_BAND_CELLS);
}

/* One step of dune_fields.carry over the whole grid:
 *   arrived = keep * bilinear(carried, rows, cols); arrived[still] = 0
 *   next    = where(passable, maximum(source, arrived), source)
 * Every value is finite and without a sign bit (the caller checks the
 * source), so maximum's ties and NaNs never arise. */

typedef struct {
    const double *source;
    const uint8_t *passable;
    const uint8_t *still;
    const double *rows;
    const double *cols;
    double keep;
    int64_t h, w;
    const double *carried;
    double *next;
} cvx_carry_args;

static int cvx_carry_band(const void *data, int64_t begin, int64_t end) {
    const cvx_carry_args *g = (const cvx_carry_args *)data;
    int64_t i;
    for (i = begin; i < end; ++i) {
        const double s = g->source[i];
        double arrived;
        if (!g->passable[i]) {
            g->next[i] = s;
            continue;
        }
        arrived = g->still[i] ? 0.0
                  : g->keep * cvx_dune_bilinear(g->carried, 0, g->h, g->w, g->rows[i], g->cols[i]);
        g->next[i] = s >= arrived ? s : arrived;
    }
    return 0;
}

/* `steps` steps from carried = source; the result is left in out.
 * scratch is a second plane of h * w. Returns 0. */
CVX_EXPORT int cvx_ground_carry(const double *source, const uint8_t *passable,
                                const uint8_t *still, const double *rows, const double *cols,
                                double keep, int64_t h, int64_t w, int64_t steps,
                                double *out, double *scratch, int threads) {
    cvx_carry_args args;
    const int64_t count = h * w;
    double *planes[2];
    int64_t s;
    int status = 0;
    if (h < 1 || w < 1) return 1;
    /* Ping-pong so that the last step writes `out`. */
    planes[0] = (steps % 2 == 0) ? out : scratch;
    planes[1] = (steps % 2 == 0) ? scratch : out;
    memcpy(planes[0], source, (size_t)count * sizeof(double));
    args.source = source;
    args.passable = passable;
    args.still = still;
    args.rows = rows;
    args.cols = cols;
    args.keep = keep;
    args.h = h;
    args.w = w;
    for (s = 0; s < steps && status == 0; ++s) {
        args.carried = planes[s % 2];
        args.next = planes[(s + 1) % 2];
        status = cvx_run_bands(cvx_carry_band, &args, count, threads, CVX_MIN_BAND_CELLS);
    }
    return status;
}

/* --- connected bodies: the smallest cell of each as its root -------- */

static inline int64_t cvx_find_root(int64_t *parent, int64_t x) {
    while (parent[x] != x) {
        parent[x] = parent[parent[x]];
        x = parent[x];
    }
    return x;
}

static inline void cvx_join(int64_t *parent, int64_t a, int64_t b) {
    a = cvx_find_root(parent, a);
    b = cvx_find_root(parent, b);
    if (a < b) parent[b] = a;
    else if (b < a) parent[a] = b;
}

/* coastal_erosion._roots: parent[i] for i in [0, n) is the smallest node
 * joined to i by the m edges u[k]--v[k], which is where the NumPy's
 * hook-to-the-smaller-root and shortcut rounds end. Returns 0, or 1 for
 * an edge outside [0, n). */
CVX_EXPORT int cvx_ground_min_roots(int64_t n, const int64_t *u, const int64_t *v, int64_t m,
                                    int64_t *parent) {
    int64_t i;
    for (i = 0; i < m; ++i) {
        if (u[i] < 0 || u[i] >= n || v[i] < 0 || v[i] >= n) return 1;
    }
    for (i = 0; i < n; ++i) parent[i] = i;
    for (i = 0; i < m; ++i) cvx_join(parent, u[i], v[i]);
    for (i = 0; i < n; ++i) parent[i] = cvx_find_root(parent, i);
    return 0;
}

/* sea_basins.water_components' bodies: `adjacent` is the (degree, n)
 * neighbour table, `water` one byte a cell. Each water cell is joined to
 * every water neighbour, so a body's root is its smallest cell. Bodies are
 * numbered by root, ascending (np.unique's order); inverse[j] is the body
 * of the j-th water cell in ascending order and first[k] the position of
 * body k's root among the water cells (np.unique's return_index). Returns
 * the number of bodies, or -1 for a neighbour outside [0, n) or memory. */
CVX_EXPORT int64_t cvx_ground_water_bodies(const int64_t *adjacent, int64_t degree, int64_t n,
                                           const uint8_t *water, int64_t *inverse,
                                           int64_t *first) {
    int64_t *parent = (int64_t *)malloc((size_t)(n > 0 ? n : 1) * sizeof(int64_t));
    int64_t cell, k, j = 0, bodies = 0;
    if (parent == NULL) return -1;
    for (cell = 0; cell < n; ++cell) parent[cell] = cell;
    for (cell = 0; cell < n; ++cell) {
        if (!water[cell]) continue;
        for (k = 0; k < degree; ++k) {
            const int64_t other = adjacent[k * n + cell];
            if (other < 0 || other >= n) {
                free(parent);
                return -1;
            }
            if (other > cell && water[other]) cvx_join(parent, cell, other);
        }
    }
    for (cell = 0; cell < n; ++cell) parent[cell] = cvx_find_root(parent, cell);
    /* A root precedes the rest of its body, so its number is set first;
     * parent[] of a root is then reused to hold its body's number (every
     * other cell's parent[] is already its root). */
    for (cell = 0; cell < n; ++cell) {
        int64_t root;
        if (!water[cell]) continue;
        root = parent[cell];
        if (root == cell) {
            first[bodies] = j;
            inverse[j] = bodies;
            parent[cell] = -1 - bodies;
            bodies += 1;
        } else {
            inverse[j] = -1 - parent[root];
        }
        j += 1;
    }
    free(parent);
    return bodies;
}

/* --- the drainage forest's layers (surface_flow) -------------------- */

/* Kahn's peeling, one round a layer, as surface_flow.split_drainage and
 * forest_layers do it: `receivers` is `planes` rows of n cells (-1: none),
 * the starting frontier is handed in, and a cell's level is the round in
 * which it was in the frontier (cells never in it keep level 0). The
 * level of a cell does not depend on the order a round is visited in.
 * Returns how many cells were in a frontier, or -1 for a receiver
 * outside [0, n) or memory. */
CVX_EXPORT int64_t cvx_ground_layers(int64_t n, const int64_t *receivers, int64_t planes,
                                     const int64_t *frontier, int64_t count, int64_t *level) {
    int64_t *indegree = (int64_t *)calloc((size_t)(n > 0 ? n : 1), sizeof(int64_t));
    int64_t *queue = (int64_t *)malloc((size_t)(n > 0 ? n : 1) * sizeof(int64_t));
    int64_t i, p, head = 0, tail = 0, depth = 0, seen = 0;
    if (indegree == NULL || queue == NULL) {
        free(indegree);
        free(queue);
        return -1;
    }
    for (p = 0; p < planes; ++p) {
        for (i = 0; i < n; ++i) {
            const int64_t t = receivers[p * n + i];
            if (t >= n) {
                free(indegree);
                free(queue);
                return -1;
            }
            if (t >= 0) indegree[t] += 1;
        }
    }
    if (n > 0) memset(level, 0, (size_t)n * sizeof(int64_t));
    for (i = 0; i < count && tail < n; ++i) queue[tail++] = frontier[i];
    while (head < tail) {
        const int64_t round_end = tail;
        for (; head < round_end; ++head) {
            const int64_t cell = queue[head];
            level[cell] = depth;
            seen += 1;
            for (p = 0; p < planes; ++p) {
                const int64_t t = receivers[p * n + cell];
                if (t >= 0 && --indegree[t] == 0 && tail < n) queue[tail++] = t;
            }
        }
        depth += 1;
    }
    free(indegree);
    free(queue);
    return seen;
}

/* cells[np.argsort(level[cells], kind="stable")] by counting: `levels` is
 * one more than the largest level, starts[] gets levels + 1 entries (each
 * level's first position, then m). Returns 0, or 1 for a level outside
 * [0, levels) or memory. */
CVX_EXPORT int cvx_ground_by_level(const int64_t *cells, int64_t m, const int64_t *level,
                                   int64_t levels, int64_t *out, int64_t *starts) {
    int64_t *next = (int64_t *)calloc((size_t)(levels > 0 ? levels : 1), sizeof(int64_t));
    int64_t i, k;
    if (next == NULL) return 1;
    for (i = 0; i < m; ++i) {
        const int64_t l = level[cells[i]];
        if (l < 0 || l >= levels) {
            free(next);
            return 1;
        }
        next[l] += 1;
    }
    starts[0] = 0;
    for (k = 0; k < levels; ++k) {
        starts[k + 1] = starts[k] + next[k];
        next[k] = starts[k];
    }
    for (i = 0; i < m; ++i) out[next[level[cells[i]]]++] = cells[i];
    free(next);
    return 0;
}

/* --- biomes.smooth_biome_boundaries, one pass ----------------------- */

/* A cell of `mutable` changes when at most one of its eight neighbours
 * (`adjacent`, the grid's N, NE, E, SE, S, SW, W, NW) agrees with it and
 * the land biome most of them hold (the first such on a tie, as argmax
 * picks) is held by at least three. With `polar`, a biome whose side[b]
 * is 1 counts only at polar cells and one whose side[b] is 2 only at the
 * others; side 0 counts everywhere. Writes the pass into `next`. */

#define CVX_MAX_BIOMES 256

typedef struct {
    const int64_t *adjacent;
    int64_t n;
    const int16_t *now;
    int16_t *next;
    const uint8_t *mutable_;
    const uint8_t *polar;
    int64_t first, last;
    const uint8_t *side;
} cvx_biome_args;

static int cvx_biome_band(const void *data, int64_t begin, int64_t end) {
    const cvx_biome_args *g = (const cvx_biome_args *)data;
    const int64_t n = g->n, first = g->first, span = g->last - g->first;
    int counts[CVX_MAX_BIOMES];
    int64_t i, k, b;
    for (i = begin; i < end; ++i) {
        const int16_t own = g->now[i];
        int agreement = 0, best = 0;
        int64_t winner = 0;
        g->next[i] = own;
        if (!g->mutable_[i]) continue;
        for (b = 0; b < span; ++b) counts[b] = 0;
        for (k = 0; k < 8; ++k) {
            const int16_t value = g->now[g->adjacent[k * n + i]];
            if (value == own) agreement += 1;
            if (value >= first && value < g->last) counts[value - first] += 1;
        }
        if (agreement > 1) continue;
        for (b = 0; b < span; ++b) {
            int count = counts[b];
            if (g->polar != NULL) {
                const uint8_t side = g->side[b];
                if ((side == 1 && !g->polar[i]) || (side == 2 && g->polar[i])) count = 0;
            }
            if (count > best) {
                best = count;
                winner = b;
            }
        }
        if (best >= 3) g->next[i] = (int16_t)(winner + first);
    }
    return 0;
}

/* Up to `passes` passes over `out` in place (scratch: a second plane of n),
 * stopping after a pass that changes nothing. Returns 0, or 1 when the
 * biomes are more than the kernel counts. The caller has checked every
 * neighbour index is in [0, n). */
CVX_EXPORT int cvx_ground_biome_smooth(const int64_t *adjacent, int64_t n, int16_t *out,
                                       int16_t *scratch, const uint8_t *mutable_,
                                       const uint8_t *polar, int64_t first, int64_t last,
                                       const uint8_t *side, int64_t passes, int threads) {
    cvx_biome_args args;
    int64_t p;
    if (last - first > CVX_MAX_BIOMES || last < first) return 1;
    args.adjacent = adjacent;
    args.n = n;
    args.mutable_ = mutable_;
    args.polar = polar;
    args.first = first;
    args.last = last;
    args.side = side;
    for (p = 0; p < passes; ++p) {
        args.now = out;
        args.next = scratch;
        cvx_run_bands(cvx_biome_band, &args, n, threads, CVX_MIN_BAND_CELLS);
        if (memcmp(out, scratch, (size_t)n * sizeof(int16_t)) == 0) break;
        memcpy(out, scratch, (size_t)n * sizeof(int16_t));
    }
    return 0;
}

/* --- climate._east_coast_storms' two sweeps round the ring ---------- */

/* Each row on its own (the NumPy takes whole columns, but a column's value
 * reads only its own row): first, 2w times, column c = (-k * step) mod w
 * takes max(warm[c], warm[c + step] * up[row]); then, from the warmth as it
 * was before (`source`, a copy), 2w times, column c = (k * step) mod w
 * takes max(source[c], source[c - step] * down[row]) over the sea and 0
 * elsewhere. Every value is finite and without a sign bit (the caller
 * checks), so maximum's ties never depend on which operand it returns. */

typedef struct {
    double *warm;
    double *source;
    const double *up;
    const double *down;
    const uint8_t *ocean;
    int64_t w;
    int64_t step;
} cvx_storm_args;

static int cvx_storm_band(const void *data, int64_t begin, int64_t end) {
    const cvx_storm_args *g = (const cvx_storm_args *)data;
    const int64_t w = g->w, step = g->step;
    int64_t r, k;
    for (r = begin; r < end; ++r) {
        double *warm = g->warm + r * w;
        double *source = g->source + r * w;
        const uint8_t *ocean = g->ocean + r * w;
        const double up = g->up[r], down = g->down[r];
        for (k = 0; k < 2 * w; ++k) {
            const int64_t c = cvx_floor_mod(-k * step, w);
            const double a = warm[c], b = warm[cvx_floor_mod(c + step, w)] * up;
            warm[c] = a >= b ? a : b;
        }
        for (k = 0; k < 2 * w; ++k) {
            const int64_t c = cvx_floor_mod(k * step, w);
            const double a = source[c], b = source[cvx_floor_mod(c - step, w)] * down;
            source[c] = ocean[c] ? (a >= b ? a : b) : 0.0;
        }
    }
    return 0;
}

/* In place on warm and source (h rows of w). Returns 0. */
CVX_EXPORT int cvx_ground_storm_sweeps(double *warm, double *source, const double *up,
                                       const double *down, const uint8_t *ocean, int64_t h,
                                       int64_t w, int64_t step, int threads) {
    cvx_storm_args args;
    if (w < 1 || (step != 1 && step != -1)) return 1;
    args.warm = warm;
    args.source = source;
    args.up = up;
    args.down = down;
    args.ocean = ocean;
    args.w = w;
    args.step = step;
    return cvx_run_bands(cvx_storm_band, &args, h, threads, 1 + CVX_MIN_BAND_CELLS / w);
}

/* Portable binary64 elementary functions for tectonic fields. The asin
 * rational approximation and exp range reduction are from fdlibm.
 * Copyright (C) 1993 by Sun Microsystems, Inc. All rights reserved.
 * Permission to use, copy, modify, and distribute this software is freely
 * granted, provided that this notice is preserved.
 * Keep every intermediate rounded (see this library's FP build flags).
 * sqrt and ldexp are the binary square root and power-of-two scaling. */
static double cvx_acos_unit(double x) {
    const double pi = 3.141592653589793, half_pi = 1.5707963267948966;
    double a = fabs(x), z, p, q, r, s;
    if (a >= 1.0) return x < 0.0 ? pi : 0.0;
    z = a < 0.5 ? x*x : (1.0-a)*0.5;
    p = z*(0.166666666666666657415 + z*(-0.325565818622400915405 +
        z*(0.201212532134862925881 + z*(-0.0400555345006794114027 +
        z*(0.000791534994289814532176 + z*0.0000347933107596021167570)))));
    q = 1.0 + z*(-2.40339491173441421878 + z*(2.02094576023350569471 +
        z*(-0.688283971605453293030 + z*0.0770381505559019352791)));
    r = p/q;
    if (a < 0.5) return half_pi-(x-(6.123233995736766e-17-x*r));
    s = sqrt(z);
    r = 2.0*(s+s*r);
    return x < 0.0 ? pi-r : r;
}

static double cvx_exp64(double x) {
    double hi, lo, z, c, t;
    int k;
    if (isnan(x)) return x;
    if (x > 709.782712893384) return INFINITY;
    if (x < -745.1332191019411) return 0.0;
    k = (int)floor(x*1.4426950408889634 + 0.5);
    hi = x-k*0.6931471803691238;
    lo = k*1.9082149292705877e-10;
    z = hi-lo;
    t = z*z;
    c = z-t*(0.166666666666666019037 + t*(-0.00277777777770155933842 +
        t*(0.0000661375632143793436117 + t*(-0.00000165339022054652515390 +
        t*0.0000000413813679705723846040))));
    return ldexp(1.0-((lo-z*c/(2.0-c))-hi), k);
}

static double cvx_tanh64(double x) {
    double a = fabs(x), t, u;
    int i;
    if (a >= 20.0) return copysign(1.0, x);
    if (a <= 0.25) {
        /* expm1(2a) before it loses the small argument through subtraction. */
        t = 2.0*a;
        u = 1.0;
        for (i = 16; i >= 2; --i) u = 1.0+t*u/i;
        u = t*u;
        return copysign(u/(2.0+u), x);
    }
    u = cvx_exp64(-2.0*a);
    return copysign((1.0-u)/(1.0+u), x);
}

typedef struct {
    const double *x;
    double *out;
    int op;
} cvx_math_args;

static int cvx_math_band(const void *arg, int64_t begin, int64_t end) {
    const cvx_math_args *a = (const cvx_math_args *)arg;
    int64_t i;
    if (a->op == 0) {
        for (i = begin; i < end; ++i) a->out[i] = cvx_exp64(a->x[i]);
    } else {
        for (i = begin; i < end; ++i) a->out[i] = cvx_tanh64(a->x[i]);
    }
    return 0;
}

CVX_EXPORT int cvx_ground_math(const double *x, double *out, int64_t n, int op, int threads) {
    cvx_math_args args = {x, out, op};
    if (!x || !out || n < 0 || op < 0 || op > 1) return 1;
    return cvx_run_bands(cvx_math_band, &args, n, threads, CVX_MIN_BAND_CELLS);
}

typedef struct {
    const double *xyz, *centre;
    double *out, radius;
    int64_t width, row_stride, col_stride;
} cvx_craton_args;

static int cvx_craton_band(const void *arg, int64_t begin, int64_t end) {
    const cvx_craton_args *a = (const cvx_craton_args *)arg;
    int64_t row, col;
    for (row=begin; row<end; ++row) {
        for (col=0; col<a->width; ++col) {
            const double *p = a->xyz + row*a->row_stride + col*a->col_stride;
            double dot = (p[0]*a->centre[0] + p[1]*a->centre[1]) + p[2]*a->centre[2];
            a->out[row*a->width + col] = cvx_acos_unit(dot)*a->radius;
        }
    }
    return 0;
}

CVX_EXPORT int cvx_ground_craton_distance(const double *xyz, const double *centre, double *out,
        double radius, int64_t height, int64_t width, int64_t row_stride,
        int64_t col_stride, int threads) {
    cvx_craton_args args = {xyz, centre, out, radius, width, row_stride, col_stride};
    if (!xyz || !centre || !out || height <= 0 || width <= 0) return 1;
    return cvx_run_bands(cvx_craton_band, &args, height, threads, 1 + CVX_MIN_BAND_CELLS/width);
}

/* ------------------------------------------------------------------ */
/* Atlas plates' raster passes (world/plate_kernel.py)                 */
/*                                                                     */
/* The illustrated plates (world/atlas.py, world/atlas_stages.py) paint */
/* a float32 canvas three times the delivered sheet on each side, and   */
/* blur float32 planes of the same size. These are their per-pixel      */
/* loops, in float32 exactly as NumPy evaluates them: every operation   */
/* rounds to float (the evaluation-method check above refuses a build   */
/* that would widen them), in the order the NumPy expression writes it, */
/* and nothing is contracted, so every pixel is NumPy's to the bit.     */

#define CVX_PLATE_VERSION 1

CVX_EXPORT int cvx_plate_version(void) {
    return CVX_PLATE_VERSION;
}

/* np.clip of a float32 with float32 bounds: a NaN stays NaN, otherwise
 * minimum(maximum(x, lo), hi) as NumPy's clip loop takes them. */
static inline float cvx_clip_f32(float x, float lo, float hi) {
    if (x != x) return x;
    x = (x >= lo) ? x : lo;
    return (x <= hi) ? x : hi;
}

/* Pixels a tint works through at a time: the mask's share for a run of
 * them is staged in a local buffer, so the colour loop is one clean
 * stream over the canvas row. */
#define CVX_PLATE_RUN 1024

/* Canvas.tint_rows: a = clip(float32(mask) * scale, 0, 1), then each
 * channel part = part * (1 - a), part = part + colour * a. The mask is
 * float32 (kind 0), float64 (kind 1, rounded to float32 as astype rounds)
 * or bool (kind 2), read at row r, column x from
 * mask[r * row_stride + x * col_stride] (a stride of 0 repeats). */
typedef struct {
    float *rgb;
    const void *mask;
    int kind;
    int64_t width, row_stride, col_stride;
    float scale, colour[3];
} cvx_tint_args;

static int cvx_tint_band(const void *data, int64_t begin, int64_t end) {
    const cvx_tint_args *g = (const cvx_tint_args *)data;
    float share[CVX_PLATE_RUN];
    int64_t r, x0, x, n;
    for (r = begin; r < end; ++r) {
        float *row = g->rgb + r * g->width * 3;
        const int64_t base = r * g->row_stride;
        for (x0 = 0; x0 < g->width; x0 += CVX_PLATE_RUN) {
            n = g->width - x0 < CVX_PLATE_RUN ? g->width - x0 : CVX_PLATE_RUN;
            if (g->kind == 0) {
                const float *m = (const float *)g->mask + base + x0 * g->col_stride;
                for (x = 0; x < n; ++x) share[x] = m[x * g->col_stride];
            } else if (g->kind == 1) {
                const double *m = (const double *)g->mask + base + x0 * g->col_stride;
                for (x = 0; x < n; ++x) share[x] = (float)m[x * g->col_stride];
            } else {
                const uint8_t *m = (const uint8_t *)g->mask + base + x0 * g->col_stride;
                for (x = 0; x < n; ++x) share[x] = m[x * g->col_stride] ? 1.0f : 0.0f;
            }
            for (x = 0; x < n; ++x) share[x] = cvx_clip_f32(share[x] * g->scale, 0.0f, 1.0f);
            {
                float *p = row + 3 * x0;
                const float c0 = g->colour[0], c1 = g->colour[1], c2 = g->colour[2];
                for (x = 0; x < n; ++x) {
                    const float a = share[x];
                    const float keep = 1.0f - a;
                    p[3 * x] = p[3 * x] * keep;
                    p[3 * x] = p[3 * x] + c0 * a;
                    p[3 * x + 1] = p[3 * x + 1] * keep;
                    p[3 * x + 1] = p[3 * x + 1] + c1 * a;
                    p[3 * x + 2] = p[3 * x + 2] * keep;
                    p[3 * x + 2] = p[3 * x + 2] + c2 * a;
                }
            }
        }
    }
    return 0;
}

CVX_EXPORT int cvx_plate_tint(float *rgb, int64_t rows, int64_t width, const void *mask,
                              int kind, int64_t row_stride, int64_t col_stride, float scale,
                              const float *colour, int threads) {
    cvx_tint_args args;
    if (!rgb || !mask || !colour || rows < 0 || width < 0 || kind < 0 || kind > 2) return 1;
    args.rgb = rgb;
    args.mask = mask;
    args.kind = kind;
    args.width = width;
    args.row_stride = row_stride;
    args.col_stride = col_stride;
    args.scale = scale;
    args.colour[0] = colour[0];
    args.colour[1] = colour[1];
    args.colour[2] = colour[2];
    if (width == 0) return 0;
    return cvx_run_bands(cvx_tint_band, &args, rows, threads, 1 + CVX_MIN_BAND_CELLS / width);
}

/* Canvas.over_rows: a = float32(alpha) / 255, then each channel
 * part = part * (1 - a), part = part + float32(layer) * a. The layer is
 * RGBA bytes, a row every `row_stride` bytes, its pixels packed. */
typedef struct {
    float *rgb;
    const uint8_t *layer;
    int64_t width, row_stride;
} cvx_over_args;

static int cvx_over_band(const void *data, int64_t begin, int64_t end) {
    const cvx_over_args *g = (const cvx_over_args *)data;
    int64_t r, x;
    int c;
    for (r = begin; r < end; ++r) {
        float *p = g->rgb + r * g->width * 3;
        const uint8_t *l = g->layer + r * g->row_stride;
        for (x = 0; x < g->width; ++x) {
            const float a = (float)l[4 * x + 3] / 255.0f;
            const float keep = 1.0f - a;
            for (c = 0; c < 3; ++c) {
                p[3 * x + c] = p[3 * x + c] * keep;
                p[3 * x + c] = p[3 * x + c] + (float)l[4 * x + c] * a;
            }
        }
    }
    return 0;
}

CVX_EXPORT int cvx_plate_over(float *rgb, int64_t rows, int64_t width, const uint8_t *layer,
                              int64_t row_stride, int threads) {
    cvx_over_args args;
    if (!rgb || !layer || rows < 0 || width < 0) return 1;
    args.rgb = rgb;
    args.layer = layer;
    args.width = width;
    args.row_stride = row_stride;
    if (width == 0) return 0;
    return cvx_run_bands(cvx_over_band, &args, rows, threads, 1 + CVX_MIN_BAND_CELLS / width);
}

/* One axis of atlas._box: the line padded with a leading zero and its end
 * values k times each side, np.cumsum's running sum along it (one float
 * addition after another, from the zero), then out[j] = (c[j + win] -
 * c[j]) / win, win = 2k + 1. Axis 1 runs along rows, axis 0 down columns,
 * a block of CVX_BOX_COLUMNS columns at a time so the sums stream rows. */
#define CVX_BOX_COLUMNS 64

typedef struct {
    const float *src;
    float *dst;
    int64_t h, w, k;
} cvx_box_args;

static int cvx_box_rows_band(const void *data, int64_t begin, int64_t end) {
    const cvx_box_args *g = (const cvx_box_args *)data;
    const int64_t n = g->w, k = g->k, win = 2 * k + 1;
    const float divisor = (float)win;
    float *c = (float *)malloc((size_t)(n + 2 * k + 1) * sizeof(float));
    int64_t r, i;
    if (!c) return 1;
    for (r = begin; r < end; ++r) {
        const float *x = g->src + r * n;
        float *out = g->dst + r * n;
        float sum = 0.0f;
        c[0] = 0.0f;
        for (i = 1; i <= k; ++i) c[i] = sum = sum + x[0];
        for (i = 0; i < n; ++i) c[k + 1 + i] = sum = sum + x[i];
        for (i = k + 1 + n; i < n + 2 * k + 1; ++i) c[i] = sum = sum + x[n - 1];
        for (i = 0; i < n; ++i) out[i] = (c[i + win] - c[i]) / divisor;
    }
    free(c);
    return 0;
}

static int cvx_box_columns_band(const void *data, int64_t begin, int64_t end) {
    const cvx_box_args *g = (const cvx_box_args *)data;
    const int64_t n = g->h, w = g->w, k = g->k, win = 2 * k + 1, length = n + 2 * k + 1;
    const float divisor = (float)win;
    float *c = (float *)malloc((size_t)(length * CVX_BOX_COLUMNS) * sizeof(float));
    int64_t b, i, j;
    if (!c) return 1;
    for (b = begin; b < end; ++b) {
        const int64_t c0 = b * CVX_BOX_COLUMNS;
        const int64_t span = w - c0 < CVX_BOX_COLUMNS ? w - c0 : CVX_BOX_COLUMNS;
        float *line = c;
        for (j = 0; j < span; ++j) line[j] = 0.0f;
        for (i = 1; i < length; ++i) {
            /* Padded row i of the column block: row 0 for the first k,
             * then the rows themselves, then the last row k times. */
            const int64_t at = i <= k ? 0 : (i <= k + n ? i - k - 1 : n - 1);
            const float *x = g->src + at * w + c0;
            const float *above = c + (i - 1) * CVX_BOX_COLUMNS;
            line = c + i * CVX_BOX_COLUMNS;
            for (j = 0; j < span; ++j) line[j] = above[j] + x[j];
        }
        for (i = 0; i < n; ++i) {
            const float *high = c + (i + win) * CVX_BOX_COLUMNS;
            const float *low = c + i * CVX_BOX_COLUMNS;
            float *out = g->dst + i * w + c0;
            for (j = 0; j < span; ++j) out[j] = (high[j] - low[j]) / divisor;
        }
    }
    free(c);
    return 0;
}

CVX_EXPORT int cvx_plate_box_pass(const float *src, float *dst, int64_t h, int64_t w,
                                  int64_t k, int axis, int threads) {
    cvx_box_args args;
    if (!src || !dst || h <= 0 || w <= 0 || k < 1 || k >= (int64_t)1 << 22) return 1;
    args.src = src;
    args.dst = dst;
    args.h = h;
    args.w = w;
    args.k = k;
    if (axis == 1) {
        return cvx_run_bands(cvx_box_rows_band, &args, h, threads, 1 + CVX_MIN_BAND_CELLS / w);
    }
    if (axis == 0) {
        const int64_t blocks = (w + CVX_BOX_COLUMNS - 1) / CVX_BOX_COLUMNS;
        return cvx_run_bands(cvx_box_columns_band, &args, blocks, threads,
                             1 + CVX_MIN_BAND_CELLS / (CVX_BOX_COLUMNS * h));
    }
    return 1;
}

/* labels.squared_distance_to: Felzenszwalb and Huttenlocher's transform.
 * Pass 1, a row at a time: each cell's gap to the nearest seed west or
 * east in its row (inf where the row has none), squared. Pass 2, a column
 * at a time: the lower envelope of the parabolas (y - q)^2 + f[q] of the
 * rows with a finite f, built as the NumPy builds it for every column at
 * once (the crossing ((f[q] + q*q) - f[k]) - k*k) / (2 (q - k)) against the
 * envelope's top, popped while it is no later than the top's own start),
 * then read north to south. Integers meet doubles where the NumPy's int64
 * arrays meet its float64 ones, so every value is NumPy's. */
typedef struct {
    const uint8_t *seeds;
    double *f;
    double *out;
    int64_t h, w;
} cvx_distance_args;

static int cvx_distance_rows_band(const void *data, int64_t begin, int64_t end) {
    const cvx_distance_args *g = (const cvx_distance_args *)data;
    const int64_t w = g->w;
    int64_t r, c, west, east;
    for (r = begin; r < end; ++r) {
        const uint8_t *seed = g->seeds + r * w;
        double *f = g->f + r * w;
        west = -1;
        for (c = 0; c < w; ++c) {
            if (seed[c] && c > west) west = c;
            f[c] = west >= 0 ? (double)(c - west) : INFINITY;
        }
        east = w;
        for (c = w - 1; c >= 0; --c) {
            double gap;
            if (seed[c] && c < east) east = c;
            gap = east < w ? (double)(east - c) : INFINITY;
            gap = (f[c] <= gap) ? f[c] : gap;
            f[c] = gap * gap;
        }
    }
    return 0;
}

static int cvx_distance_columns_band(const void *data, int64_t begin, int64_t end) {
    const cvx_distance_args *g = (const cvx_distance_args *)data;
    const int64_t h = g->h, w = g->w;
    int64_t *v = (int64_t *)malloc((size_t)h * sizeof(int64_t));
    double *z = (double *)malloc((size_t)h * sizeof(double));
    int64_t c, q, y, top, at, k;
    if (!v || !z) {
        free(v);
        free(z);
        return 1;
    }
    for (c = begin; c < end; ++c) {
        const double *f = g->f + c;
        top = -1;
        for (q = 0; q < h; ++q) {
            const double fq = f[q * w];
            double lift, s;
            if (!(fq - fq == 0.0)) continue;  /* not finite */
            lift = fq + (double)(q * q);
            s = -INFINITY;
            while (top >= 0) {
                k = v[top];
                s = ((lift - f[k * w]) - (double)(k * k)) / (2.0 * (double)(q - k));
                if (!(s <= z[top])) break;
                top -= 1;
                s = -INFINITY;
            }
            top += 1;
            v[top] = q;
            z[top] = s;
        }
        if (top < 0) {
            for (y = 0; y < h; ++y) g->out[y * w + c] = INFINITY;
            continue;
        }
        at = 0;
        for (y = 0; y < h; ++y) {
            while (at < top && z[at + 1] <= (double)y) at += 1;
            k = v[at];
            g->out[y * w + c] = (double)((y - k) * (y - k)) + f[k * w];
        }
    }
    free(v);
    free(z);
    return 0;
}

CVX_EXPORT int cvx_plate_distance(const uint8_t *seeds, int64_t h, int64_t w, double *out,
                                  int threads) {
    cvx_distance_args args;
    int status;
    if (!seeds || !out || h <= 0 || w <= 0 || h > ((int64_t)1 << 26)) return 1;
    args.seeds = seeds;
    args.out = out;
    args.h = h;
    args.w = w;
    args.f = (double *)malloc((size_t)(h * w) * sizeof(double));
    if (!args.f) return 1;
    status = cvx_run_bands(cvx_distance_rows_band, &args, h, threads,
                           1 + CVX_MIN_BAND_CELLS / w);
    if (status == 0) {
        status = cvx_run_bands(cvx_distance_columns_band, &args, w, threads,
                               1 + CVX_MIN_BAND_CELLS / h);
    }
    free(args.f);
    return status;
}

/* relief_depth.cast_shadow's and sky_view's ray steps. Step n reads the
 * ground `offsets[2n], offsets[2n + 1]` pixels (x east, y down) ahead,
 * the window's edges held (relief_depth._shift); `per_step` is read at
 * per_step[y * row_stride + x * col_stride]. The shadow keeps
 * maximum(best, ahead - (surface + (per_step * n) * rise)); the horizon
 * maximum(best, (ahead - surface) / maximum(per_step * n, 1e-6)), n from 1,
 * with np.maximum's NaN rule. `best` starts at zero, as the NumPy's does. */
typedef struct {
    const double *surface;
    const double *per_step;
    const int64_t *offsets;
    double *best;
    int64_t h, w, row_stride, col_stride, steps;
    double rise;
    int horizon;
} cvx_ray_args;

static inline int64_t cvx_clamp_index(int64_t i, int64_t n) {
    return i < 0 ? 0 : (i >= n ? n - 1 : i);
}

static int cvx_ray_band(const void *data, int64_t begin, int64_t end) {
    const cvx_ray_args *g = (const cvx_ray_args *)data;
    const int64_t w = g->w;
    int64_t y, x, n;
    for (y = begin; y < end; ++y) {
        const double *here = g->surface + y * w;
        const double *step_km = g->per_step + y * g->row_stride;
        double *best = g->best + y * w;
        for (x = 0; x < w; ++x) best[x] = 0.0;
        for (n = 0; n < g->steps; ++n) {
            const int64_t ox = g->offsets[2 * n], oy = g->offsets[2 * n + 1];
            const double *ahead = g->surface + cvx_clamp_index(y + oy, g->h) * w;
            const double count = (double)(n + 1);
            if (g->horizon) {
                for (x = 0; x < w; ++x) {
                    const double distance = cvx_np_max(step_km[x * g->col_stride] * count, 1e-6);
                    const double rise = (ahead[cvx_clamp_index(x + ox, w)] - here[x]) / distance;
                    best[x] = cvx_np_max(best[x], rise);
                }
            } else {
                for (x = 0; x < w; ++x) {
                    const double ray = here[x] + (step_km[x * g->col_stride] * count) * g->rise;
                    best[x] = cvx_np_max(best[x], ahead[cvx_clamp_index(x + ox, w)] - ray);
                }
            }
        }
    }
    return 0;
}

CVX_EXPORT int cvx_plate_rays(const double *surface, int64_t h, int64_t w, const double *per_step,
                              int64_t row_stride, int64_t col_stride, double rise,
                              const int64_t *offsets, int64_t steps, int horizon, double *best,
                              int threads) {
    cvx_ray_args args;
    if (!surface || !per_step || !offsets || !best || h <= 0 || w <= 0 || steps < 0) return 1;
    args.surface = surface;
    args.per_step = per_step;
    args.offsets = offsets;
    args.best = best;
    args.h = h;
    args.w = w;
    args.row_stride = row_stride;
    args.col_stride = col_stride;
    args.steps = steps;
    args.rise = rise;
    args.horizon = horizon;
    return cvx_run_bands(cvx_ray_band, &args, h, threads, 1 + CVX_MIN_BAND_CELLS / w);
}

/* ======================================================================
 * Continent and region tiles (CartoVox 1.0.2): world/tile_kernel.py
 * ======================================================================
 *
 * A tile of a continent or a region (world/continent_terrain.py
 * tile_ground, world/region_steps.py) spends most of its time outside the
 * library in four places a profile of a Sketch world's 300 km region found:
 * keeping every parent cell's mean by room (regional_refinement_geometry
 * conserve_by_room's sixty bisection steps), the river corridors
 * (regional_refinement_hydrology._segment_closeness, once per link of every
 * course), the crop's bilinear reads (continent_tiles.WorldCrop.bilinear)
 * and the plane's noise (continent_tiles.coordinate_fbm). Each routine is
 * the NumPy expression term by term in the written order. The exponentials
 * of the room's ease stay NumPy's (the caller takes np.exp between the
 * passes below), so no libm stands in for them; the corridors' distance is
 * libm's hypot, which is what np.hypot calls, and tile_kernel asks NumPy
 * once a process whether the two agree.
 *
 * Tiles are built one to a worker process on every core, so these run on
 * the calling thread: threads inside a tile would only contend with the
 * other tiles' workers. */

#define CVX_TILE_VERSION 2

CVX_EXPORT int cvx_tile_version(void) {
    return CVX_TILE_VERSION;
}

/* Coordinates past this are refused (the Python's int(floor()) of them
 * stays exact and every product below stays an exact double). */
#define CVX_TILE_COORD_MAX 1.0e12

static int cvx_tile_sign_set(double v) {
    uint64_t bits;
    memcpy(&bits, &v, sizeof bits);
    return (int)(bits >> 63);
}

static int cvx_tile_coordinate_bad(double v) {
    return !(v == v) || v > CVX_TILE_COORD_MAX || v < -CVX_TILE_COORD_MAX;
}

/* np.clip(x, lo, hi) of a finite x, keeping x when it equals a bound (so a
 * -0.0 against lo = +0.0 stays -0.0, as NumPy 2's clip leaves it). Every
 * caller below is indifferent to that zero's sign; see each. */
static inline double cvx_tile_clip(double x, double lo, double hi) {
    return x < lo ? lo : (x > hi ? hi : x);
}

/* --- regional_refinement_hydrology._segment_closeness ---------------- */

/* For each of `count` segments (ay, ax, by, bx, weight; `pad` added to the
 * four coordinates when `padded`), out = np.maximum(out, weight * clip(1 -
 * distance / reach, 0, 1) ** 2) over the segment's box, as the Python lays
 * them one after another. Only finite coordinates and finite weights
 * without a sign bit are taken (else 1, nothing written), so every value is
 * at least +0 and np.maximum's ties never meet a signed zero. The
 * projection's clip may keep a -0.0 (t); t * v is then a zero added to a
 * coordinate, which changes nothing either sign. */
CVX_EXPORT int cvx_tile_closeness(double *out, int64_t h, int64_t w, const double *segments,
                                  int64_t count, double pad, int padded, double reach) {
    int64_t s;
    if (!out || h < 0 || w < 0 || count < 0 || (count > 0 && !segments)) return 1;
    if (!(reach > 0.0) || reach > CVX_TILE_COORD_MAX || cvx_tile_coordinate_bad(pad)) return 1;
    for (s = 0; s < count; ++s) {
        const double *g = segments + 5 * s;
        int k;
        for (k = 0; k < 4; ++k) {
            if (cvx_tile_coordinate_bad(g[k])) return 1;
        }
        if (!(g[4] >= 0.0) || g[4] > 1.0e300 || cvx_tile_sign_set(g[4])) return 1;
    }
    for (s = 0; s < count; ++s) {
        const double *g = segments + 5 * s;
        const double ay = padded ? g[0] + pad : g[0];
        const double ax = padded ? g[1] + pad : g[1];
        const double by = padded ? g[2] + pad : g[2];
        const double bx = padded ? g[3] + pad : g[3];
        const double weight = g[4];
        /* Python's min and max: the first unless the second is beyond it. */
        const double low_y = by < ay ? by : ay, high_y = by > ay ? by : ay;
        const double low_x = bx < ax ? bx : ax, high_x = bx > ax ? bx : ax;
        int64_t top = (int64_t)floor(low_y - reach);
        int64_t bottom = (int64_t)ceil(high_y + reach) + 1;
        int64_t left = (int64_t)floor(low_x - reach);
        int64_t right = (int64_t)ceil(high_x + reach) + 1;
        double vy, vx, length;
        int64_t r, c;
        if (top < 0) top = 0;
        if (bottom > h) bottom = h;
        if (left < 0) left = 0;
        if (right > w) right = w;
        if (top >= bottom || left >= right) continue;
        vy = by - ay;
        vx = bx - ax;
        length = vy * vy + vx * vx;
        for (r = top; r < bottom; ++r) {
            const double yy = (double)r + 0.5;
            double *row = out + r * w;
            for (c = left; c < right; ++c) {
                const double xx = (double)c + 0.5;
                double t = 0.0, near_y, near_x, distance, keep, value;
                if (!(length <= 0.0)) {
                    t = cvx_tile_clip(((yy - ay) * vy + (xx - ax) * vx) / length, 0.0, 1.0);
                }
                near_y = yy - (ay + t * vy);
                near_x = xx - (ax + t * vx);
                distance = hypot(near_y, near_x);
                keep = cvx_tile_clip(1.0 - distance / reach, 0.0, 1.0);
                value = weight * (keep * keep);
                if (!(row[c] >= value)) row[c] = value;
            }
        }
    }
    return 0;
}

/* The libm hypot the corridors take, at `count` pairs, for tile_kernel's
 * check that it is the one np.hypot calls. */
CVX_EXPORT int cvx_tile_hypots(const double *y, const double *x, int64_t count, double *out) {
    int64_t i;
    if (!y || !x || !out || count < 0) return 1;
    for (i = 0; i < count; ++i) out[i] = hypot(y[i], x[i]);
    return 0;
}

/* --- continent_tiles.WorldCrop.bilinear ------------------------------ */

/* One coordinate's corners and weight on an axis of `size` cells: y0 =
 * floor(f), t = clip(f - y0, 0, 1), and the far corner wrapped (`wrap`:
 * np.mod) or clipped with t zeroed where the two corners meet. A
 * non-finite, huge or -0.0 coordinate is refused (1). */
static int cvx_tile_axis(double f, int64_t size, int wrap, int64_t *near_index,
                         int64_t *far_index, double *weight) {
    int64_t a, b;
    double t;
    if (cvx_tile_coordinate_bad(f) || (f == 0.0 && cvx_tile_sign_set(f))) return 1;
    a = (int64_t)floor(f);
    t = cvx_tile_clip(f - (double)a, 0.0, 1.0);
    if (wrap) {
        b = cvx_floor_mod(a + 1, size);
        a = cvx_floor_mod(a, size);
    } else {
        b = a + 1 < 0 ? 0 : (a + 1 > size - 1 ? size - 1 : a + 1);
        a = a < 0 ? 0 : (a > size - 1 ? size - 1 : a);
        if (a == b) t = 0.0;
    }
    *near_index = a;
    *far_index = b;
    *weight = t;
    return 0;
}

static inline double cvx_tile_blend(const double *field, int64_t w, int64_t y0, int64_t y1,
                                    double ty, int64_t x0, int64_t x1, double tx) {
    const double top = field[y0 * w + x0] * (1 - tx) + field[y0 * w + x1] * tx;
    const double bottom = field[y1 * w + x0] * (1 - tx) + field[y1 * w + x1] * tx;
    return top * (1 - ty) + bottom * ty;
}

/* `count` points at (fy[i], fx[i]) of the h x w `field`. Rows repeat at the
 * edges; columns wrap when `full`. */
CVX_EXPORT int cvx_tile_bilinear(const double *field, int64_t h, int64_t w, const double *fy,
                                 const double *fx, int64_t count, int full, double *out) {
    int64_t i;
    if (!field || !fy || !fx || !out || h <= 0 || w <= 0 || count < 0) return 1;
    for (i = 0; i < count; ++i) {
        int64_t y0, y1, x0, x1;
        double ty, tx;
        if (cvx_tile_axis(fy[i], h, 0, &y0, &y1, &ty)) return 1;
        if (cvx_tile_axis(fx[i], w, full, &x0, &x1, &tx)) return 1;
        out[i] = cvx_tile_blend(field, w, y0, y1, ty, x0, x1, tx);
    }
    return 0;
}

/* The same read when every row holds one coordinate (fy[r]) and every
 * column one (fx[c]): `rows` x `cols` points, the corners and weights
 * worked out once a row and once a column, as the NumPy's np.ix_ form. */
CVX_EXPORT int cvx_tile_bilinear_apart(const double *field, int64_t h, int64_t w,
                                       const double *fy, int64_t rows, const double *fx,
                                       int64_t cols, int full, double *out) {
    int64_t r, c, *x0, *x1;
    double *tx;
    if (!field || !fy || !fx || !out || h <= 0 || w <= 0 || rows < 0 || cols < 0) return 1;
    if (cols == 0 || rows == 0) return 0;
    x0 = (int64_t *)malloc((size_t)cols * sizeof(int64_t));
    x1 = (int64_t *)malloc((size_t)cols * sizeof(int64_t));
    tx = (double *)malloc((size_t)cols * sizeof(double));
    if (!x0 || !x1 || !tx) {
        free(x0);
        free(x1);
        free(tx);
        return 1;
    }
    for (c = 0; c < cols; ++c) {
        if (cvx_tile_axis(fx[c], w, full, x0 + c, x1 + c, tx + c)) {
            free(x0);
            free(x1);
            free(tx);
            return 1;
        }
    }
    for (r = 0; r < rows; ++r) {
        int64_t y0, y1;
        double ty;
        double *row = out + r * cols;
        if (cvx_tile_axis(fy[r], h, 0, &y0, &y1, &ty)) {
            free(x0);
            free(x1);
            free(tx);
            return 1;
        }
        for (c = 0; c < cols; ++c) {
            row[c] = cvx_tile_blend(field, w, y0, y1, ty, x0[c], x1[c], tx[c]);
        }
    }
    free(x0);
    free(x1);
    free(tx);
    return 0;
}

/* --- continent_tiles.coordinate_fbm, one octave ----------------------- */

/* total += (top * (1 - fy) + bottom * fy) * amplitude, where top and
 * bottom blend the lattice `layer` (lh x lw) at rows a[r], a[r] + 1 and
 * columns b[c], b[c] + 1 by fx[c]: the octave's bilinear read, the
 * lattice's normal numbers (a logarithm and a cosine) drawn by NumPy. */
CVX_EXPORT int cvx_tile_fbm_octave(const double *layer, int64_t lh, int64_t lw,
                                   const int64_t *a, const double *fy, int64_t rows,
                                   const int64_t *b, const double *fx, int64_t cols,
                                   double amplitude, double *total) {
    int64_t r, c;
    if (!layer || !a || !fy || !b || !fx || !total || rows < 0 || cols < 0) return 1;
    for (r = 0; r < rows; ++r) {
        if (a[r] < 0 || a[r] + 1 >= lh) return 1;
    }
    for (c = 0; c < cols; ++c) {
        if (b[c] < 0 || b[c] + 1 >= lw) return 1;
    }
    for (r = 0; r < rows; ++r) {
        const double *upper = layer + a[r] * lw;
        const double *lower = upper + lw;
        const double down = fy[r];
        double *row = total + r * cols;
        for (c = 0; c < cols; ++c) {
            const double across = fx[c];
            const int64_t k = b[c];
            const double top = upper[k] * (1 - across) + upper[k + 1] * across;
            const double bottom = lower[k] * (1 - across) + lower[k + 1] * across;
            row[c] = row[c] + (top * (1 - down) + bottom * down) * amplitude;
        }
    }
    return 0;
}

/* --- the World map's tiles: noise and field reads ----------------------- */

/* floor(v) as an integer; the callers have checked v is well inside int64. */
static inline int64_t cvx_floor_int(double v) {
    int64_t i = (int64_t)v;
    return i - ((double)i > v);
}

/* The whole numbers floor(x) and floor(y) span, x = gx * x_scale +
 * skew * y + x_shift and y = gy * y_scale + y_shift, the coordinates of
 * cvx_tile_gradient (skew 0) and cvx_tile_triangle (skew -0.5):
 * span = least x, most x, least y, most y. 1 for a coordinate that is not
 * finite or is too large. */
CVX_EXPORT int cvx_tile_lattice_span(const double *gx, const double *gy, int64_t count,
                                     double x_scale, double x_shift, double y_scale,
                                     double y_shift, double skew, int64_t *span) {
    double x0 = 1e300, x1 = -1e300, y0 = 1e300, y1 = -1e300;
    int64_t i;
    if (!gx || !gy || !span || count <= 0) return 1;
    for (i = 0; i < count; ++i) {
        const double y = gy[i] * y_scale + y_shift;
        const double x = gx[i] * x_scale + skew * y + x_shift;
        if (!(fabs(x) < 1e15) || !(fabs(y) < 1e15)) return 1;
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
    }
    span[0] = cvx_floor_int(x0);
    span[1] = cvx_floor_int(x1);
    span[2] = cvx_floor_int(y0);
    span[3] = cvx_floor_int(y1);
    return 0;
}

/* relief_detail._octave: gradient noise on a square lattice whose cosines
 * and sines (`width` a row, from column u0 and row v0) NumPy has drawn. */
CVX_EXPORT int cvx_tile_gradient(const double *gx, const double *gy, int64_t count,
                                 double x_scale, double y_scale, const float *cosine,
                                 const float *sine, int64_t u0, int64_t v0, int64_t width,
                                 float *out) {
    int64_t i;
    if (!gx || !gy || !cosine || !sine || !out || count < 0) return 1;
    for (i = 0; i < count; ++i) {
        const double u = gx[i] * x_scale, v = gy[i] * y_scale;
        const int64_t iu = cvx_floor_int(u), iv = cvx_floor_int(v);
        const float fu = (float)(u - (double)iu), fv = (float)(v - (double)iv);
        const float gu = fu - 1.0f, gv = fv - 1.0f;
        const float su = fu * fu * fu * (fu * (fu * 6.0f - 15.0f) + 10.0f);
        const float sv = fv * fv * fv * (fv * (fv * 6.0f - 15.0f) + 10.0f);
        const int64_t at = (iv - v0) * width + (iu - u0), below = at + width;
        const float a = cosine[at] * fu + sine[at] * fv;
        const float b = cosine[at + 1] * gu + sine[at + 1] * fv;
        const float c = cosine[below] * fu + sine[below] * gv;
        const float d = cosine[below + 1] * gu + sine[below + 1] * gv;
        const float top = a + (b - a) * su, bottom = c + (d - c) * su;
        out[i] = top + (bottom - top) * sv;
    }
    return 0;
}

static inline float cvx_triangle_part(const float *cosine, const float *sine, int64_t at,
                                      int64_t width, float du, float dv, float a, float b,
                                      float tall) {
    const int64_t index = at + (int64_t)a + (int64_t)b * width;
    const float dx = du - a + 0.5f * (dv - b), dy = tall * (dv - b);
    float weight = 0.75f - dx * dx - dy * dy;
    if (!(weight > 0.0f)) return 0.0f * (dx * cosine[index] + dy * sine[index]);
    weight *= weight;
    return weight * weight * (dx * cosine[index] + dy * sine[index]);
}

/* relief_detail._land_octave: gradients weighted radially on triangles. */
CVX_EXPORT int cvx_tile_triangle(const double *gx, const double *gy, int64_t count,
                                 double x_scale, double x_shift, double y_scale, double y_shift,
                                 const float *cosine, const float *sine, int64_t left,
                                 int64_t top, int64_t width, float *out) {
    const float tall = (float)(sqrt(3.0) / 2.0);
    int64_t k;
    if (!gx || !gy || !cosine || !sine || !out || count < 0) return 1;
    for (k = 0; k < count; ++k) {
        const double v = gy[k] * y_scale + y_shift;
        const double u = gx[k] * x_scale - 0.5 * v + x_shift;
        const int64_t i = cvx_floor_int(u), j = cvx_floor_int(v);
        const float du = (float)(u - (double)i), dv = (float)(v - (double)j);
        const float upper = du + dv > 1.0f ? 1.0f : 0.0f;
        const int64_t at = (j - top) * width + i - left;
        const float a = cvx_triangle_part(cosine, sine, at, width, du, dv, 1.0f, 0.0f, tall);
        const float b = cvx_triangle_part(cosine, sine, at, width, du, dv, 0.0f, 1.0f, tall);
        const float c = cvx_triangle_part(cosine, sine, at, width, du, dv, upper, upper, tall);
        out[k] = 5.8f * (a + b + c);
    }
    return 0;
}

/* map_tiles._PointReader: a field (h x w; kind 0 float, 1 double, 2 byte)
 * read bilinearly at each point, columns round the world and rows held at
 * the poles; `bounded` holds the value between its four cells. A point
 * that is not a number reads as one; an infinite one is refused. */
CVX_EXPORT int cvx_tile_points(const void *field, int kind, int64_t h, int64_t w,
                               const double *sx, const double *sy, int64_t count, int bounded,
                               double *out) {
    const float *f32 = (const float *)field;
    const double *f64 = (const double *)field;
    const uint8_t *u8 = (const uint8_t *)field;
    int64_t i;
    if (!field || !sx || !sy || !out || h <= 0 || w <= 0 || count < 0 || kind < 0 || kind > 2)
        return 1;
    for (i = 0; i < count; ++i) {
        const double x = sx[i], y = sy[i];
        int64_t ix, iy, left, right, top, bottom;
        double fx, fy, a, b, c, d, value;
        if (!(fabs(x) < 1e15) || !(fabs(y) < 1e15)) {
            if (x != x || y != y) {
                out[i] = x + y;
                continue;
            }
            return 1;
        }
        ix = cvx_floor_int(x);
        iy = cvx_floor_int(y);
        fx = x - (double)ix;
        fy = y - (double)iy;
        left = ix;
        if (left < 0 || left >= w) {
            left %= w;
            if (left < 0) left += w;
        }
        right = left + 1 == w ? 0 : left + 1;
        top = (iy < 0 ? 0 : iy >= h ? h - 1 : iy) * w;
        bottom = (iy + 1 < 0 ? 0 : iy + 1 >= h ? h - 1 : iy + 1) * w;
        if (kind == 0) {
            a = f32[top + left], b = f32[top + right];
            c = f32[bottom + left], d = f32[bottom + right];
        } else if (kind == 1) {
            a = f64[top + left], b = f64[top + right];
            c = f64[bottom + left], d = f64[bottom + right];
        } else {
            a = u8[top + left], b = u8[top + right];
            c = u8[bottom + left], d = u8[bottom + right];
        }
        value = (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy;
        if (bounded) {
            const double low1 = a < b ? a : b, low2 = c < d ? c : d;
            const double high1 = a > b ? a : b, high2 = c > d ? c : d;
            const double low = low1 < low2 ? low1 : low2, high = high1 > high2 ? high1 : high2;
            if (value < low) value = low;
            if (value > high) value = high;
        }
        out[i] = value;
    }
    return 0;
}

/* --- regional_refinement_geometry.conserve_by_room -------------------- */

/* A correction's value at `count` cells, in three passes with NumPy's
 * np.exp between them (tile_kernel.RoomCells):
 *
 * 1. tt = t + base[owner] (or t itself without `base`); for each cell that
 *    reads the shrink of _room_after (bounded, not plain, and pressed
 *    toward its bound: side * tt < 0) its exponent min(side * tt, 0) /
 *    scale, packed in cell order; `*taken` says how many;
 * 2. with those exponents' exp, in the same order: moved = room * shrink
 *    toward the bound, room + side * tt away; out = start + tt (plain) or
 *    bound + side * moved; and, for each floored cell that reads the
 *    floor's ease (h = out - floor below `band`, _above_floor), its
 *    exponent (min(h, band) - band) / band, packed the same way;
 * 3. with that one's exp: a floored cell's out = floor + (h < band ? band
 *    * eased : h); value = free ? out : start; each block's mean, the
 *    values summed in cell order as np.bincount sums them and divided by
 *    max(cells, 1).
 *
 * The NumPy takes both exponentials at every cell and reads each where its
 * np.where picks it; an exponential of a value is the same wherever it
 * stands in the plane, so only the cells that read one are given it here.
 * Every input is finite (the wrapper holds them to that), so np.minimum's
 * NaN rule never applies, and min(side * tt, 0) is taken only below zero. */
CVX_EXPORT int cvx_tile_room_exponent(int64_t count, const double *t, const double *base,
                                      const int64_t *owner, int64_t blocks, const double *side,
                                      const double *scale, const uint8_t *plain, double *tt,
                                      double *exponent, int64_t *taken) {
    int64_t i, m = 0;
    if (!t || !side || !scale || !plain || !tt || !exponent || !taken || count < 0) return 1;
    if (base && !owner) return 1;
    for (i = 0; i < count; ++i) {
        double shift;
        if (base) {
            if (owner[i] < 0 || owner[i] >= blocks) return 1;
            tt[i] = t[i] + base[owner[i]];
        } else {
            tt[i] = t[i];
        }
        shift = side[i] * tt[i];
        if (!plain[i] && shift < 0.0) exponent[m++] = shift / scale[i];
    }
    *taken = m;
    return 0;
}

CVX_EXPORT int cvx_tile_room_out(int64_t count, const double *tt, const double *side,
                                 const double *room, const double *shrink, int64_t shrunk,
                                 const uint8_t *plain, const double *start, const double *bound,
                                 const uint8_t *floored, const double *floor_at, double band,
                                 double *out, double *exponent, int64_t *taken) {
    int64_t i, m = 0, k = 0;
    if (!tt || !side || !room || !shrink || !plain || !start || !bound || !out || !taken) return 1;
    if (floored && (!floor_at || !exponent)) return 1;
    for (i = 0; i < count; ++i) {
        double value;
        if (plain[i]) {
            value = start[i] + tt[i];
        } else {
            const double shift = side[i] * tt[i];
            double moved;
            if (shift < 0.0) {
                if (k >= shrunk) return 1;
                moved = room[i] * shrink[k++];
            } else {
                moved = room[i] + shift;
            }
            value = bound[i] + side[i] * moved;
        }
        out[i] = value;
        if (floored && floored[i]) {
            const double height = value - floor_at[i];
            if (height < band) exponent[m++] = (height - band) / band;
        }
    }
    *taken = m;
    return k == shrunk ? 0 : 1;
}

CVX_EXPORT int cvx_tile_room_mean(int64_t count, double *out, const uint8_t *floored,
                                  const double *floor_at, const double *eased, int64_t easings,
                                  double band, const uint8_t *free_cell, const double *start,
                                  const int64_t *owner, int64_t blocks, const double *cells,
                                  double *mean) {
    int64_t i, k, m = 0;
    if (!out || !free_cell || !start || !owner || !cells || !mean || blocks < 0) return 1;
    if (floored && (!floor_at || !eased)) return 1;
    for (i = 0; i < count; ++i) {
        if (owner[i] < 0 || owner[i] > blocks) return 1;
    }
    for (k = 0; k <= blocks; ++k) mean[k] = 0.0;
    for (i = 0; i < count; ++i) {
        double value = out[i];
        if (floored && floored[i]) {
            const double height = value - floor_at[i];
            if (height < band) {
                if (m >= easings) return 1;
                value = floor_at[i] + band * eased[m++];
            } else {
                value = floor_at[i] + height;
            }
        }
        value = free_cell[i] ? value : start[i];
        out[i] = value;
        mean[owner[i]] += value;
    }
    for (k = 0; k < blocks; ++k) {
        mean[k] = mean[k] / (cells[k] >= 1.0 ? cells[k] : 1.0);
    }
    return m == easings ? 0 : 1;
}

/* --- regional_refinement_hydrology.accumulate's clamped form ----------- */

/* continent_hydrology.accumulate_many for a clamped weight: each of `count`
 * cells in `order` hands its water to its receiver (none below zero) only
 * when it holds more than nothing. The plain form is cvx_accumulate. */
CVX_EXPORT void cvx_tile_accumulate_kept(const int64_t *order, int64_t count,
                                         const int64_t *receiver, double *accumulation) {
    int64_t i;
    for (i = 0; i < count; ++i) {
        const int64_t cell = order[i], target = receiver[cell];
        const double value = accumulation[cell];
        if (target >= 0 && value > 0.0) accumulation[target] += value;
    }
}

/* Whole-world moisture. Only the two live sources travel: humidity is
 * their sum. Windows and saves with unresolved water use the general
 * tracer API above. The carrier and mixing scratch are binary32, while
 * forcing, precipitation, source records and area totals stay binary64.
 * The caller owns all buffers. */
typedef struct { float sea, soil; } cvx_air;
typedef struct {
    int h, w, n, steps, reach;
    const int32_t *starts, *donor, *cells, *members;
    const float *fraction, *keep;
    double *const *p;
    cvx_air *a, *b, *c;
    const float *links;
    const double *spread;
    int offset;
    double *totals;
} cvx_weather;

/* The reduced grid combines adjacent cells within one row, all with
 * the same area, in raster order. */
static int cvx_collect_air(const void *data, int64_t first, int64_t last) {
    const cvx_weather *s = (const cvx_weather *)data;
    const double *sea = s->p[12], *soil = s->p[13];
    for (int64_t j = first; j < last; ++j) {
        int i = s->members[j], end = s->members[j+1];
        double x = sea[i], y = soil[i];
        for (int k = i+1; k < end; ++k) {
            x += sea[k];
            y += soil[k];
        }
        s->a[j].sea = (float)(x / (end-i));
        s->a[j].soil = (float)(y / (end-i));
    }
    return 0;
}

/* Cache wavefront as in cvx_block_band. Keep two private planes so the
 * substeps need no cross-thread barrier. No division in the inner loop. */
static int cvx_advect_air(const void *data, int64_t first, int64_t last) {
    const cvx_weather *s = (const cvx_weather *)data;
    const int64_t halo = (int64_t)(s->steps-1) * s->reach;
    const int64_t lo = first > halo ? first-halo : 0;
    const int64_t hi = last+halo < s->n ? last+halo : s->n;
    const int64_t chunk = CVX_WAVE_CELLS;
    const int64_t lag = (s->reach+chunk-1)/chunk;
    const int64_t blocks = (hi-lo+chunk-1)/chunk;
    cvx_air *scratch = (cvx_air *)malloc((size_t)(2*(hi-lo)) * sizeof(cvx_air));
    if (!scratch) return 2;
    for (int64_t b = 0; b < blocks+(s->steps-1)*lag; ++b) {
        for (int t = 0; t < s->steps; ++t) {
            const int64_t block = b - t*lag;
            if (block < 0 || block >= blocks) continue;
            const int64_t extra = (int64_t)(s->steps-1-t) * s->reach;
            int64_t begin = lo + block*chunk, end = begin+chunk;
            if (begin < first-extra) begin = first-extra;
            if (end > last+extra) end = last+extra;
            if (end > hi) end = hi;
            const cvx_air *src = t ? scratch + ((t-1)%2)*(hi-lo) : s->a;
            cvx_air *dst = t+1 == s->steps ? s->b : scratch + (t%2)*(hi-lo);
            const int base = t ? (int)lo : 0;
            const int out = t+1 == s->steps ? 0 : (int)lo;
            for (int j = (int)begin; j < end; ++j) {
                float x = s->keep[j]*src[j-base].sea;
                float y = s->keep[j]*src[j-base].soil;
                for (int e = s->starts[j]; e < s->starts[j+1]; ++e) {
                    const cvx_air a = src[s->donor[e]-base];
                    x += s->fraction[e]*a.sea;
                    y += s->fraction[e]*a.soil;
                }
                dst[j-out].sea = x;
                dst[j-out].soil = y;
            }
        }
    }
    free(scratch);
    return 0;
}

/* p[0:12] = area, sea saturation/uptake, ice saturation/uptake, base,
 * cap, front, storm, slope, recycling, store. p[12:] = air sources,
 * total rain, source rains, evaporation, transpiration, dry fraction,
 * accumulated ground rain, total humidity. */
static int cvx_condense_air(const void *data, int64_t first, int64_t last) {
    const cvx_weather *s = (const cvx_weather *)data;
    double *const *p = s->p;
    for (int64_t r = first; r < last; ++r) {
        double before = 0, moved = 0, evaporated = 0, fallen = 0, given = 0;
        const double area = p[0][r*s->w];
        for (int i = (int)r*s->w; i < (r+1)*s->w; ++i) {
            const cvx_air air = s->b[s->cells[i]];
            double q = (double)air.sea + air.soil;
            before += p[12][i] + p[13][i];
            moved += q;
            const double evap = p[2][i]*fmax(0, p[1][i]-q) + p[4][i]*fmax(0, p[3][i]-q);
            q += evap;
            const double wet = fmin(1, q / p[7][i]);
            const double dry = p[19] ? p[19][i] : 1.0;
            const double lift = (p[5][i] + .30*fmax(0, q-p[6][i]) + wet*p[8][i])*dry;
            const double frac = 1 - (1-fmin(.9, fmax(0, lift)))*exp(-p[9][i]*dry*wet);
            const double rain = frac*q;
            const double back = rain*p[10][i] + (p[11] ? p[11][i] : 0);
            p[14][i] += rain;
            p[15][i] += frac*(air.sea + evap);
            p[16][i] += frac*air.soil;
            p[17][i] += evap;
            p[18][i] += back;
            p[20][i] += rain;
            s->c[i].sea = (float)((air.sea + evap)*(1-frac));
            s->c[i].soil = (float)(air.soil*(1-frac));
            s->a[i].sea = (float)back;
            s->a[i].soil = 0;
            evaporated += evap;
            fallen += rain;
            given += back;
        }
        double *m = s->totals + r*7;
        m[0] = before*area; m[1] = moved*area; m[2] = evaporated*area;
        m[3] = fallen*area; m[4] = given*area;
    }
    return 0;
}

/* Pre-normalised east, west, south and north link coefficients. Taking
 * differences preserves constant planes, even in the polar rows. */
static int cvx_mix_air(const void *data, int64_t first, int64_t last) {
    const cvx_weather *s = (const cvx_weather *)data;
    const int w = s->w, o = s->offset;
    for (int r = (int)first; r < last; ++r) {
        const int up = r >= o ? -o*w : 0;
        const int down = r+o < s->h ? o*w : 0;
        for (int x = 0; x < w; ++x) {
            const int i = r*w+x;
            const float *v = s->links + 4*i;
            const cvx_air a = s->a[i], e = s->a[i+(x+o<w ? o : o-w)];
            const cvx_air b = s->a[i+(x<o ? w-o : -o)];
            const cvx_air u = s->a[i+up], d = s->a[i+down];
#define CVX_DIFFUSE(k) (a.k + (v[0]*(e.k-a.k) + v[1]*(b.k-a.k)) + (v[2]*(d.k-a.k) + v[3]*(u.k-a.k)))
            s->b[i].sea = CVX_DIFFUSE(sea);
            s->b[i].soil = CVX_DIFFUSE(soil);
#undef CVX_DIFFUSE
        }
    }
    return 0;
}

/* The discrete row heat kernel, kept to 14 neighbours each way. Broad
 * high-latitude kernels use three periodic running sums of the same
 * combined variance. Fractional end weights avoid jumps between rows. */
#define CVX_HEAT 16
static void cvx_blur_row(const cvx_air *in, cvx_air *out, int w, int radius, double edge) {
    double x = 0, y = 0;
    const double norm = 1.0/(2*radius+1+2*edge);
    for (int k = -radius; k <= radius; ++k) {
        const cvx_air a = in[k<0 ? k+w : k];
        x += a.sea; y += a.soil;
    }
    int l = w-radius-1, r = (radius+1)%w;
    for (int i = 0; i < w; ++i) {
        const cvx_air a = in[l], b = in[r];
        out[i].sea = (float)((x+edge*((double)a.sea+b.sea))*norm);
        out[i].soil = (float)((y+edge*((double)a.soil+b.soil))*norm);
        if (++l == w) l = 0;
        x += (double)b.sea-in[l].sea;
        y += (double)b.soil-in[l].soil;
        if (++r == w) r = 0;
    }
}

static int cvx_spread_air(const void *data, int64_t first, int64_t last) {
    const cvx_weather *s = (const cvx_weather *)data;
    const int w = s->w;
    for (int row = (int)first; row < last; ++row) {
        const int base = row*w;
        const double *k = s->spread + row*CVX_HEAT;
        cvx_air *in = s->a + base, *out = s->b + base;
        int radius = (int)k[0];
        if (radius < 0) {
            cvx_blur_row(in, out, w, -radius, k[1]);
            cvx_blur_row(out, in, w, -radius, k[1]);
            cvx_blur_row(in, out, w, -radius, k[1]);
        } else {
            for (int i = 0; i < w; ++i) {
                const cvx_air a = in[i];
                float x = a.sea, y = a.soil;
                for (int j = 1; j <= radius; ++j) {
                    const cvx_air l = in[i<j ? w+i-j : i-j];
                    const cvx_air r = in[i+j<w ? i+j : i+j-w];
                    x += (float)k[j]*((l.sea-a.sea)+(r.sea-a.sea));
                    y += (float)k[j]*((l.soil-a.soil)+(r.soil-a.soil));
                }
                out[i].sea = x;
                out[i].soil = y;
            }
        }
    }
    return 0;
}

static int cvx_air_total(const void *data, int64_t first, int64_t last) {
    const cvx_weather *s = (const cvx_weather *)data;
    for (int r = (int)first; r < last; ++r) {
        double q = 0;
        for (int i = r*s->w; i < (r+1)*s->w; ++i) {
            if (s->offset == -1) {
                s->a[i].soil = s->a[i].sea + s->c[i].soil;
                s->a[i].sea = s->c[i].sea;
            } else if (s->offset == -2) {
                q += (double)s->a[i].sea+s->a[i].soil;
            } else {
                s->p[12][i] = s->a[i].sea;
                s->p[13][i] = s->a[i].soil;
                q += (s->p[21][i] = s->p[12][i]+s->p[13][i]);
            }
        }
        if (s->offset != -1)
            s->totals[r*7 + (s->offset == -2 ? 5 : 6)] = q*s->p[0][r*s->w];
    }
    return 0;
}

/* Reuse the same workers for all passes of this step. Each owns one band
 * and a private cursor (a/b swaps). All see the previous pass before
 * reading their neighbours. The caller holds the gate while recruiting,
 * so a failed thread creation just reduces the final team size. */
typedef struct {
    cvx_weather initial;
    const float *const *mix;
    const int32_t *offsets;
    const double *spread;
} cvx_weather_passes;

typedef struct cvx_team {
    int (*run)(struct cvx_team *, int);
    const void *data;
    int size, waiting, phase, failure;
    fenv_t env;
#if defined(_WIN32)
    SRWLOCK lock;
    CONDITION_VARIABLE ready;
#else
    pthread_mutex_t lock;
    pthread_cond_t ready;
#endif
} cvx_team;

typedef struct { cvx_team *team; int index; } cvx_member;

#if defined(_WIN32)
#define CVX_ENTER(t) AcquireSRWLockExclusive(&(t)->lock)
#define CVX_LEAVE(t) ReleaseSRWLockExclusive(&(t)->lock)
#define CVX_WAKE(t) WakeAllConditionVariable(&(t)->ready)
#define CVX_WAIT(t) SleepConditionVariableSRW(&(t)->ready, &(t)->lock, INFINITE, 0)
#else
#define CVX_ENTER(t) pthread_mutex_lock(&(t)->lock)
#define CVX_LEAVE(t) pthread_mutex_unlock(&(t)->lock)
#define CVX_WAKE(t) pthread_cond_broadcast(&(t)->ready)
#define CVX_WAIT(t) pthread_cond_wait(&(t)->ready, &(t)->lock)
#endif

static int cvx_finish_pass(cvx_team *t, int status) {
    if (t->size == 1) return status;
    CVX_ENTER(t);
    const int phase = t->phase;
    if (status) t->failure = status;
    if (++t->waiting == t->size) {
        t->waiting = 0;
        ++t->phase;
        CVX_WAKE(t);
    } else {
        while (phase == t->phase) CVX_WAIT(t);
    }
    int result = t->failure;
    CVX_LEAVE(t);
    return result;
}

static int cvx_weather_work(cvx_team *t, int i) {
    const cvx_weather_passes *job = t->data;
    cvx_weather s = job->initial;
    int first = (int)((int64_t)s.n*i/t->size), last = (int)((int64_t)s.n*(i+1)/t->size);
    int top = s.h*i/t->size, bottom = s.h*(i+1)/t->size;
    cvx_collect_air(&s, first, last);
    cvx_finish_pass(t, 0);
    int status = cvx_finish_pass(t, cvx_advect_air(&s, first, last));
    if (status) return status; /* still only scratch, safe to fall back */
    cvx_condense_air(&s, top, bottom);
    cvx_finish_pass(t, 0);
    for (int j = 0; j < 8; ++j) {
        s.offset = job->offsets[j];
        s.links = job->mix[j];
        cvx_mix_air(&s, top, bottom);
        cvx_air *tmp = s.a; s.a = s.b; s.b = tmp;
        if (j == 2 || j == 6) {
            /* Spread reuses the previous input, so neighbours must be done
             * reading it. The following two passes touch local rows only. */
            cvx_finish_pass(t, 0);
            s.spread = job->spread + (j == 2 ? 0 : s.h*CVX_HEAT);
            cvx_spread_air(&s, top, bottom);
            tmp = s.a; s.a = s.b; s.b = tmp;
            s.offset = j == 2 ? -1 : -2;
            cvx_air_total(&s, top, bottom);
        }
        if (j < 7) cvx_finish_pass(t, 0);
    }
    return cvx_air_total(&s, top, bottom);
}

#if defined(_WIN32)
static DWORD WINAPI cvx_team_main(LPVOID data) {
#else
static void *cvx_team_main(void *data) {
#endif
    cvx_member *m = (cvx_member *)data;
    cvx_team *t = m->team;
    CVX_ENTER(t);
    CVX_LEAVE(t);
    fesetenv(&t->env);
    t->run(t, m->index);
    return 0;
}

static int cvx_run_team(int threads, int n, int (*run)(cvx_team *, int), const void *data) {
    cvx_team t = {0};
    t.run = run;
    t.data = data;
    t.size = 1;
    if (threads > CVX_MAX_THREADS) threads = CVX_MAX_THREADS;
    if (threads > n/CVX_MIN_BAND_CELLS) threads = n/CVX_MIN_BAND_CELLS;
    if (threads <= 1) return run(&t, 0);
    cvx_member crew[CVX_MAX_THREADS];
#if defined(_WIN32)
    HANDLE handles[CVX_MAX_THREADS];
    InitializeSRWLock(&t.lock);
    InitializeConditionVariable(&t.ready);
#else
    pthread_t handles[CVX_MAX_THREADS];
    if (pthread_mutex_init(&t.lock, NULL)) return run(&t, 0);
    if (pthread_cond_init(&t.ready, NULL)) {
        pthread_mutex_destroy(&t.lock);
        return run(&t, 0);
    }
#endif
    fegetenv(&t.env);
    CVX_ENTER(&t);
    while (t.size < threads) {
        int i = t.size;
        crew[i].team = &t;
        crew[i].index = i;
#if defined(_WIN32)
        handles[i] = CreateThread(NULL, 0, cvx_team_main, &crew[i], 0, NULL);
        if (!handles[i]) break;
#else
        if (pthread_create(&handles[i], NULL, cvx_team_main, &crew[i])) break;
#endif
        ++t.size;
    }
    CVX_LEAVE(&t);
    int status = run(&t, 0);
    for (int i = 1; i < t.size; ++i) {
#if defined(_WIN32)
        WaitForSingleObject(handles[i], INFINITE);
        CloseHandle(handles[i]);
#else
        pthread_join(handles[i], NULL);
#endif
    }
#if !defined(_WIN32)
    pthread_cond_destroy(&t.ready);
    pthread_mutex_destroy(&t.lock);
#endif
    return status;

}

CVX_EXPORT int cvx_weather_step_v1(
        int h, int w, int threads, int n, int steps, int reach,
        const int32_t *starts, const int32_t *donor, const int32_t *cells, const int32_t *members,
        const float *fraction, const float *keep, double *const *planes,
        cvx_air *scratch, const float *const *mix, const int32_t *offsets,
        const double *spread, double *totals) {
    if (w < 32 || h < 2 || n < 1 || steps < 1 || reach < 0) return 1;
    cvx_weather s = {h,w,n,steps,reach,starts,donor,cells,members,fraction,keep,
                     planes,scratch,scratch+h*w,scratch+2*h*w,NULL,NULL,0,totals};
    const cvx_weather_passes job = {s, mix, offsets, spread};
    return cvx_run_team(threads, n, cvx_weather_work, &job);
}

/* Keep the look-ahead samples in registers. Flat or descending terrain
 * contributes zero and needs neither exponential. */
typedef struct {
    cvx_along_args wind;
    const double *climb, *rotation, *km;
    int count;
    double radius, buoyancy, vapour;
} cvx_blocking;

static int cvx_blocking_band(const void *data, int64_t begin, int64_t end) {
    const cvx_blocking *s = (const cvx_blocking *)data;
    for (int64_t i = begin; i < end; ++i) {
        double blocked = 0;
        for (int j = 0; j < s->count; ++j) {
            const double km = s->km[j];
            const double rise = cvx_read_ahead(&s->wind, i, km/s->radius) - s->wind.field[i];
            if (rise <= s->climb[i]) continue;
            const double share = 1 - exp(-(rise-s->climb[i])/s->vapour);
            const double reach = s->buoyancy*rise/s->rotation[i];
            const double felt = exp(-km*1000/fmax(1, reach));
            if (share*felt > blocked) blocked = share*felt;
        }
        s->wind.out[i] = blocked;
    }
    return 0;
}

CVX_EXPORT int cvx_blocking_v1(int h, int w, int threads, const double *const *p,
                                const double *km, int count, double radius,
                                double buoyancy, double vapour, double pi, double *out) {
    cvx_blocking args = {
        {p[0],p[1],p[2],p[3],p[4],p[5],0,.5*pi,pi,2*pi,h,w,out},
        p[6],p[7],km,count,radius,buoyancy,vapour};
    return cvx_run_bands(cvx_blocking_band, &args, (int64_t)h*w, threads, CVX_MIN_BAND_CELLS);
}

/* The atmosphere uses the same pole-reflected cross at several spans.
 * Negative mixing selects smooth_km's five equal weights. Keep its
 * summation order distinct from the tracer's four-neighbour mean. */
static void cvx_mix_rows(const double *a, double *b, int top, int bottom,
                         int h, int w, int d, double mixing) {
    for (int r = top; r < bottom; ++r) {
        int north = r < d ? d-1-r : r-d;
        int south = r+d >= h ? 2*h-r-d-1 : r+d;
        int dn = r < d ? (w+1)/2 : 0;
        int ds = r+d >= h ? (w+1)/2 : 0;
        for (int x = 0; x < w; ++x) {
            int i = r*w+x;
            double sum = a[i+(x<d ? w-d : -d)];
            if (mixing < 0) sum = a[i]+sum;
            sum += a[i+(x+d>=w ? d-w : d)];
            sum += a[north*w+(x+dn>=w ? x+dn-w : x+dn)];
            sum += a[south*w+(x+ds>=w ? x+ds-w : x+ds)];
            b[i] = mixing < 0 ? sum/5 : a[i]*(1-mixing) + (sum*.25)*mixing;
        }
    }
}

typedef struct {
    int h, w, first;
    const double *field;
    double *a, *b;
} cvx_cascade;

static int cvx_cascade_work(cvx_team *team, int id) {
    const cvx_cascade *s = team->data;
    int top = s->h*id/team->size, bottom = s->h*(id+1)/team->size;
    const double *src = s->field;
    double *dst = s->a;
    for (int d = s->first; d; d /= 2) {
        cvx_mix_rows(src, dst, top, bottom, s->h, s->w, d, -1);
        if (d > 1) cvx_finish_pass(team, 0);
        src = dst;
        dst = dst == s->a ? s->b : s->a;
    }
    return 0;
}

CVX_EXPORT int cvx_cascade_v1(int h, int w, int threads, int first,
                              const double *field, double *a, double *b) {
    if (first < 1 || first >= h || first >= w || (int64_t)h*w > INT32_MAX) return 1;
    const cvx_cascade job = {h,w,first,field,a,b};
    return cvx_run_team(threads, h*w, cvx_cascade_work, &job);
}

/* Semi-Lagrangian surface transport. Winds/currents and boundary conditions
 * are fixed for a whole solve. Batch its iterations with the same workers
 * and buffers, returning the last step's worst residual in each row. */
typedef struct {
    int h, w, steps;
    cvx_bilinear_args advect;
    double *const *p;
    const int32_t *offsets; /* four dispersal distances for marine air, NULL for SST */
    double mixing, decay;
} cvx_surface;

static int cvx_surface_work(cvx_team *team, int id) {
    const cvx_surface *s = team->data;
    int h = s->h, w = s->w, top = h*id/team->size, bottom = h*(id+1)/team->size;
    double *state = s->p[0], *a = s->p[1], *b = s->p[2], *residual = s->p[3];
    const double *source = s->p[4], *wet = s->p[5];
    for (int step = 0; step < s->steps; ++step) {
        cvx_bilinear_band(&s->advect, top*w, bottom*w);
        if (s->offsets) {
            cvx_finish_pass(team, 0);
            for (int k = 0; k < 4; ++k) {
                const int d = s->offsets[k];
                cvx_mix_rows(a, b, top, bottom, h, w, d, s->mixing);
                cvx_finish_pass(team, 0);
                double *tmp = a; a = b; b = tmp;
            }
        } else {
            const double *sea = s->p[6], *restore = s->p[7], *normal = s->p[8];
            for (int i = top*w; i < bottom*w; ++i) {
                double t = sea[i] > .6 ? a[i]/sea[i] : state[i];
                a[i] = wet[i] != 0.0 ? (t + (source[i]-t)*restore[i]) - source[i] : 0;
            }
            cvx_finish_pass(team, 0);
            /* Reapply the coast between sweeps, so a one-cell isthmus
             * cannot transmit heat between two seas. */
            for (int k = 0; k < 2; ++k) {
                cvx_smooth_args pass = {a,b,h,w,w/2,.70,.30};
                cvx_smooth_band(&pass, top, bottom);
                for (int i = top*w; i < bottom*w; ++i)
                    b[i] = wet[i] != 0.0 ? b[i]/normal[i] : 0;
                cvx_finish_pass(team, 0);
                double *tmp = a; a = b; b = tmp;
            }
        }
        for (int r = top; r < bottom; ++r) {
            double largest = 0;
            for (int i = r*w; i < (r+1)*w; ++i) {
                const double next = s->offsets ? (wet[i] != 0.0 ? source[i] : a[i]*s->decay)
                                               : (wet[i] != 0.0 ? source[i]+a[i] : 0);
                if (step == s->steps-1) {
                    const double change = fabs(next-state[i]);
                    if (change > largest) largest = change;
                }
                state[i] = next;
            }
            if (step == s->steps-1) residual[r] = largest;
        }
        cvx_finish_pass(team, 0);
    }
    return 0;
}

CVX_EXPORT int cvx_surface_v1(int h, int w, int threads, int steps, const int64_t *const *c,
        const double *const *weights, double *const *p, const int32_t *offsets,
        double mixing, double decay) {
    if (h < 2 || w < 2 || (int64_t)h*w > INT32_MAX || steps < 1) return 1;
    if (offsets) for (int j = 0; j < 4; ++j)
        if (offsets[j] < 1 || offsets[j] >= h || offsets[j] >= w) return 1;
    const cvx_bilinear_args trace = {p[0],c[0],c[1],c[2],c[3],
                                    weights[0],weights[1],weights[2],weights[3],p[1]};
    const cvx_surface job = {h,w,steps,trace,p,offsets,mixing,decay};
    return cvx_run_team(threads, h*w, cvx_surface_work, &job);
}

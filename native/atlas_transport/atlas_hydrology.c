/* Hydrology's whole-plane loops, compiled (PERF-S7, CartoVox 1.3.1).
 *
 * A second translation unit of the transport library: desktop/build/build.py
 * compiles it beside atlas_transport.c into the one library every platform
 * already builds, checks and bundles, so nothing new is shipped. It is a file
 * of its own so the climate work in atlas_transport.c and the hydrology here
 * never edit the same lines. world/hydro_kernel.py loads these entry points
 * and keeps the NumPy reference as the fallback: without the library, with
 * one built from older source (cvx_hydro_version), or for any call it
 * refuses, the NumPy runs.
 *
 *   cvx_hydro_waves         world/channel_wander.wander_at: a sum of plane
 *                           waves on the sphere, spread evenly by erf
 *   cvx_hydro_valley_width  world/channel_wander.valley_width_field: the
 *                           valley floor's span along four axes, exactly
 *   cvx_hydro_soil_bucket   world/soil_water.bucket's saturated year
 *   cvx_hydro_headings      world/surface_topology.heading_sectors: the
 *                           downhill heading as a fractional neighbour
 *   cvx_hydro_snow_reflection  world/snow_reflection.seasonal_reflection:
 *                           each season's mean white cover, exactly
 *   cvx_hydro_descent       world/depression_hierarchy.native_drainage: the
 *                           steepest descending neighbour, exactly
 *
 * The valley widths are integers of comparisons and reproduce the NumPy
 * exactly. The waves call the C library's cos and exp, which differ from
 * NumPy's in the last bit or so; the field is read as a smooth relief, and
 * tests/test_hydro_kernel.py holds the two to 1e-12.
 */
#include <fenv.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#undef near
#undef far
#else
#include <pthread.h>
#endif

#if defined(_WIN32)
#define CVH_EXPORT __declspec(dllexport)
#elif defined(__GNUC__)
#define CVH_EXPORT __attribute__((visibility("default")))
#else
#define CVH_EXPORT
#endif

/* world/hydro_kernel.py VERSION: raise both together when an entry point's
 * arguments or meaning change. */
#define CVX_HYDRO_VERSION 3
#define CVH_MAX_THREADS 32
#define CVH_MAX_WAVES 64

CVH_EXPORT int cvx_hydro_version(void) { return CVX_HYDRO_VERSION; }

/* ------------------------------------------------------------------ */
/* Bands of rows or points on a few threads. Each band writes only its own
 * slice of the output, so the result never depends on the thread count. */

typedef void (*cvh_body)(const void *args, int64_t begin, int64_t end);

typedef struct {
    cvh_body body;
    const void *args;
    int64_t count;
    int64_t bands;
    volatile int64_t next;
    const fenv_t *env;
} cvh_work;

static int64_t cvh_take(volatile int64_t *next) {
#if defined(_WIN32)
    return (int64_t)InterlockedIncrement64((volatile LONG64 *)next) - 1;
#else
    return __atomic_fetch_add(next, 1, __ATOMIC_RELAXED);
#endif
}

static void cvh_drain(cvh_work *work) {
    for (;;) {
        const int64_t b = cvh_take(&work->next);
        if (b >= work->bands) return;
        work->body(work->args, work->count * b / work->bands,
                   work->count * (b + 1) / work->bands);
    }
}

#if defined(_WIN32)
static DWORD WINAPI cvh_main(LPVOID data) {
    cvh_work *work = (cvh_work *)data;
    fesetenv(work->env);
    cvh_drain(work);
    return 0;
}
#else
static void *cvh_main(void *data) {
    cvh_work *work = (cvh_work *)data;
    fesetenv(work->env);
    cvh_drain(work);
    return NULL;
}
#endif

static void cvh_run(cvh_body body, const void *args, int64_t count, int threads,
                    int64_t min_band) {
#if defined(_WIN32)
    HANDLE handles[CVH_MAX_THREADS];
#else
    pthread_t handles[CVH_MAX_THREADS];
#endif
    int started[CVH_MAX_THREADS];
    cvh_work work;
    fenv_t env;
    int64_t n = threads, t;
    if (n > CVH_MAX_THREADS) n = CVH_MAX_THREADS;
    if (min_band < 1) min_band = 1;
    if (n > count / min_band) n = count / min_band;
    if (n <= 1) {
        if (count > 0) body(args, 0, count);
        return;
    }
    fegetenv(&env);
    work.body = body;
    work.args = args;
    work.count = count;
    work.bands = n * 4 < count / min_band ? n * 4 : count / min_band;
    work.next = 0;
    work.env = &env;
    for (t = 1; t < n; ++t) {
#if defined(_WIN32)
        handles[t] = CreateThread(NULL, 0, cvh_main, &work, 0, NULL);
        started[t] = handles[t] != NULL;
#else
        started[t] = pthread_create(&handles[t], NULL, cvh_main, &work) == 0;
#endif
    }
    cvh_drain(&work);
    for (t = 1; t < n; ++t) {
        if (!started[t]) continue;
#if defined(_WIN32)
        WaitForSingleObject(handles[t], INFINITE);
        CloseHandle(handles[t]);
#else
        pthread_join(handles[t], NULL);
#endif
    }
}

/* ------------------------------------------------------------------ */
/* Plane waves: out[i] = erf(sum_k cos(p_i . d_k * scale_k + phase_k)
 * / norm / sqrt 2), erf as Abramowitz and Stegun 7.1.26, as
 * channel_wander._erf. */

typedef struct {
    const double *points;   /* (n, 3) */
    const double *wave;     /* (waves, 5): dx dy dz scale phase */
    int64_t waves;
    double norm;
    double *out;
} cvh_waves_args;

static double cvh_erf(double x) {
    const double sign = x > 0.0 ? 1.0 : (x < 0.0 ? -1.0 : 0.0);
    double t, poly;
    x = fabs(x);
    t = 1.0 / (1.0 + 0.3275911 * x);
    poly = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741
           + t * (-1.453152027 + t * 1.061405429))));
    return sign * (1.0 - poly * exp(-x * x));
}

static void cvh_waves_band(const void *data, int64_t begin, int64_t end) {
    const cvh_waves_args *a = (const cvh_waves_args *)data;
    const double root_half = sqrt(2.0);
    int64_t i, k;
    for (i = begin; i < end; ++i) {
        const double x = a->points[3 * i], y = a->points[3 * i + 1],
                     z = a->points[3 * i + 2];
        double total = 0.0;
        for (k = 0; k < a->waves; ++k) {
            const double *w = a->wave + 5 * k;
            total += cos((x * w[0] + y * w[1] + z * w[2]) * w[3] + w[4]);
        }
        a->out[i] = cvh_erf(total / a->norm / root_half);
    }
}

CVH_EXPORT int cvx_hydro_waves(const double *points, int64_t n, const double *wave,
                               int64_t waves, double norm, double *out, int threads) {
    cvh_waves_args a;
    if (n < 0 || waves < 1 || waves > CVH_MAX_WAVES || !(norm > 0.0)) return 1;
    a.points = points;
    a.wave = wave;
    a.waves = waves;
    a.norm = norm;
    a.out = out;
    cvh_run(cvh_waves_band, &a, n, threads, 4096);
    return 0;
}

/* ------------------------------------------------------------------ */
/* Valley widths. From each land cell, step along each of eight headings
 * while the cell there is land and stands within [-2 bank, +bank] of the
 * start; the span of an axis is 1 + both headings' steps, and the width the
 * second smallest of the four spans. Off the grid a wrapped axis wraps; an
 * unwrapped one reads the edge's height and no land, as NumPy's padding
 * does. */

typedef struct {
    const double *z;
    const uint8_t *land;
    int64_t h, w;
    double bank;
    int radius;
    int wraps_x, wraps_y;
    float *out;
} cvh_valley_args;

static int64_t cvh_wrap(int64_t v, int64_t n) {
    v %= n;
    return v < 0 ? v + n : v;
}

static int cvh_reach(const cvh_valley_args *a, int64_t r, int64_t c, int dy, int dx,
                     double top, double bottom) {
    int step;
    for (step = 1; step <= a->radius; ++step) {
        int64_t rr = r + (int64_t)dy * step, cc = c + (int64_t)dx * step;
        int inside = 1;
        double near_z;
        if (a->wraps_y) rr = cvh_wrap(rr, a->h);
        else if (rr < 0 || rr >= a->h) { inside = 0; rr = rr < 0 ? 0 : a->h - 1; }
        if (a->wraps_x) cc = cvh_wrap(cc, a->w);
        else if (cc < 0 || cc >= a->w) { inside = 0; cc = cc < 0 ? 0 : a->w - 1; }
        if (!inside || !a->land[rr * a->w + cc]) return step - 1;
        near_z = a->z[rr * a->w + cc];
        if (!(near_z <= top) || !(near_z >= bottom)) return step - 1;
    }
    return a->radius;
}

static void cvh_valley_band(const void *data, int64_t begin, int64_t end) {
    static const int axes[4][2] = {{1, 0}, {0, 1}, {1, 1}, {1, -1}};
    const cvh_valley_args *a = (const cvh_valley_args *)data;
    int64_t r, c;
    for (r = begin; r < end; ++r) {
        for (c = 0; c < a->w; ++c) {
            const int64_t i = r * a->w + c;
            float span[4], lo, second;
            double z, top, bottom;
            int k;
            if (!a->land[i]) { a->out[i] = 0.0f; continue; }
            z = a->z[i];
            top = z + a->bank;
            bottom = z - 2.0 * a->bank;
            for (k = 0; k < 4; ++k) {
                const int dy = axes[k][0], dx = axes[k][1];
                span[k] = 1.0f + (float)cvh_reach(a, r, c, dy, dx, top, bottom)
                          + (float)cvh_reach(a, r, c, -dy, -dx, top, bottom);
            }
            /* the second smallest of four */
            lo = span[0]; second = INFINITY;
            for (k = 1; k < 4; ++k) {
                if (span[k] < lo) { second = lo; lo = span[k]; }
                else if (span[k] < second) second = span[k];
            }
            a->out[i] = second;
        }
    }
}

CVH_EXPORT int cvx_hydro_valley_width(const double *z, const uint8_t *land, int64_t h,
                                      int64_t w, double bank, int radius, int wraps_x,
                                      int wraps_y, float *out, int threads) {
    cvh_valley_args a;
    if (h < 1 || w < 1 || radius < 1 || radius > 4096) return 1;
    a.z = z;
    a.land = land;
    a.h = h;
    a.w = w;
    a.bank = bank;
    a.radius = radius;
    a.wraps_x = wraps_x;
    a.wraps_y = wraps_y;
    a.out = out;
    cvh_run(cvh_valley_band, &a, h, threads, 16);
    return 0;
}

/* ------------------------------------------------------------------ */
/* The saturated soil bucket (world/soil_water.bucket with _saturated_steps),
 * one cell at a time. A cell's year depends on nothing but its own water,
 * demand, capacity and starting store: it runs years until its store
 * repeats to `settle` mm (or `max_years`), with Aitken's jump every second
 * year, and keeps the seasons of the year it settled in. The NumPy runs
 * every cell until the slowest settles but keeps each cell's settled year,
 * so the numbers are the same, cell by cell, to the C library's last bit. */

typedef struct {
    const double *liquid, *pet, *capacity, *start;   /* (S, N), (S, N), N, N */
    int64_t seasons, cells;
    int steps;
    double settle;
    int max_years;
    double *aet, *surplus, *held;                    /* (S, N) */
    int64_t *years;                                  /* N */
} cvh_bucket_args;

static double cvh_clip(double x, double lo, double hi) {
    /* np.clip: NaN stays NaN */
    if (x < lo) return lo;
    if (x > hi) return hi;
    return x;
}

static double cvh_maxd(double a, double b) {
    /* np.maximum: NaN wins */
    if (a != a) return a;
    if (b != b) return b;
    return a > b ? a : b;
}

static double cvh_bucket_step(double w, double e, double cap, double s, double *ran_off) {
    const double tiny = 1e-12;
    double kept, off;
    if (w > e) {
        const double gain = cvh_maxd(w - e, 0.0);
        const double level = cap * sqrt(gain / cvh_maxd(w, tiny));
        const double rate = sqrt(gain * w) / cap;
        const double ratio = s / cvh_maxd(level, tiny);
        double filled;
        if (ratio < 1.0) {
            const double r = ratio < 1.0 - 1e-15 ? ratio : 1.0 - 1e-15;
            filled = level * tanh(rate + atanh(r));
        } else {
            double inv = 1.0 / cvh_maxd(ratio, tiny);
            if (!(inv < 1.0 - 1e-15) && inv == inv) inv = 1.0 - 1e-15;
            filled = level / tanh(rate + atanh(inv));
        }
        kept = cvh_clip(filled, 0.0, cap);
        off = gain - (kept - s);
    } else {
        const double fall = cvh_maxd(e - w, 0.0) / cap;
        const double pull = w / (cap * cap);
        const int small = fall < 1e-9;
        const double safe = small ? 1.0 : fall;
        const double grow = small ? 1.0 : expm1(safe) / safe;
        const double shrink = small ? 1.0 : -expm1(-safe) / safe;
        const double rise = exp(fall);
        const double drawn = s / (rise + pull * s * grow);
        const double held = pull * s * shrink;
        const double given = fall * (pull > tiny ? log1p(held) / pull : s * shrink);
        kept = cvh_clip(drawn, 0.0, cap);
        off = s - kept - given;
    }
    *ran_off = cvh_clip(off, 0.0, w);
    return kept;
}

static void cvh_bucket_band(const void *data, int64_t begin, int64_t end) {
    const cvh_bucket_args *a = (const cvh_bucket_args *)data;
    const int64_t n = a->cells;
    int64_t i, k;
    for (i = begin; i < end; ++i) {
        const double cap = a->capacity[i];
        double store = a->start[i], previous = 0.0;
        int years = 0;
        for (;;) {
            const double start = store;
            ++years;
            for (k = 0; k < a->seasons; ++k) {
                const double w = a->liquid[k * n + i], e = a->pet[k * n + i];
                double spent = 0.0, spilled = 0.0, held = 0.0;
                int t;
                for (t = 0; t < a->steps; ++t) {
                    double ran_off;
                    const double after = cvh_bucket_step(w, e, cap, store, &ran_off);
                    spent += w + store - after - ran_off;
                    spilled += ran_off;
                    store = after;
                    held += store;
                }
                a->aet[k * n + i] = spent;
                a->surplus[k * n + i] = spilled;
                a->held[k * n + i] = held;
            }
            if (fabs(store - start) <= a->settle || years >= a->max_years) break;
            if (years % 2 == 0) {
                const double step_one = start - previous, step_two = store - start;
                const double bend = step_two - step_one;
                const double jump = fabs(bend) > 1e-9
                    ? start - step_one * step_two / bend : store;
                store = cvh_clip(isfinite(jump) ? jump : store, 0.0, cap);
            }
            previous = start;
        }
        a->years[i] = years;
    }
}

CVH_EXPORT int cvx_hydro_soil_bucket(const double *liquid, const double *pet,
                                     const double *capacity, const double *start,
                                     int64_t seasons, int64_t cells, int steps,
                                     double settle, int max_years, double *aet,
                                     double *surplus, double *held, int64_t *years,
                                     int threads) {
    cvh_bucket_args a;
    if (seasons < 1 || cells < 0 || steps < 1) return 1;
    a.liquid = liquid; a.pet = pet; a.capacity = capacity; a.start = start;
    a.seasons = seasons; a.cells = cells; a.steps = steps;
    a.settle = settle; a.max_years = max_years;
    a.aet = aet; a.surplus = surplus; a.held = held; a.years = years;
    cvh_run(cvh_bucket_band, &a, cells, threads, 1024);
    return 0;
}

/* ------------------------------------------------------------------ */
/* Downhill headings (world/surface_topology.heading_sectors), the NumPy's
 * expressions in its order: atan2, a floored mod and a clip, so the same C
 * library gives the same numbers. */

typedef struct {
    const double *de, *dn, *dlon, *dlat;
    double *out;
} cvh_heading_args;

static const double cvh_two_pi = 6.283185307179586;

static double cvh_mod(double x, double m) {
    /* np.mod on floats: the sign of the divisor */
    double r = fmod(x, m);
    if (r != 0.0) {
        if ((r < 0.0) != (m < 0.0)) r += m;
    } else {
        r = copysign(0.0, m);
    }
    return r;
}

static void cvh_heading_band(const void *data, int64_t begin, int64_t end) {
    static const int dx[8] = {0, 1, 1, 1, 0, -1, -1, -1};
    static const int dy[8] = {-1, -1, 0, 1, 1, 1, 0, -1};
    const cvh_heading_args *a = (const cvh_heading_args *)data;
    const double quarter = 3.141592653589793 / 4.0;
    int64_t i;
    for (i = begin; i < end; ++i) {
        const double de = a->de[i], dn = a->dn[i], dlon = a->dlon[i], dlat = a->dlat[i];
        const double cell = cvh_mod(atan2(-de / dlon, -dn / dlat), cvh_two_pi) / quarter;
        double floored, ground, start, finish, span, past, fraction, denominator;
        int first, second;
        if (!isfinite(cell)) { a->out[i] = NAN; continue; }
        floored = floor(cell);
        first = (int)((int64_t)floored % 8);
        if (first < 0) first += 8;
        second = (first + 1) % 8;
        ground = atan2(-de, -dn);
        start = atan2((double)dx[first] * dlon, (double)(-dy[first]) * dlat);
        finish = atan2((double)dx[second] * dlon, (double)(-dy[second]) * dlat);
        span = cvh_mod(finish - start, cvh_two_pi);
        past = cvh_mod(ground - start, cvh_two_pi);
        denominator = cvh_maxd(span, 1e-12);
        fraction = cvh_clip(past / denominator, 0.0, 1.0);
        a->out[i] = (double)first + fraction;
    }
}

CVH_EXPORT int cvx_hydro_headings(const double *de, const double *dn, const double *dlon,
                                  const double *dlat, int64_t n, double *out, int threads) {
    cvh_heading_args a;
    if (n < 0) return 1;
    a.de = de; a.dn = dn; a.dlon = dlon; a.dlat = dlat; a.out = out;
    cvh_run(cvh_heading_band, &a, n, threads, 8192);
    return 0;
}

/* ------------------------------------------------------------------ */
/* Seasonal snow reflection (world/snow_reflection.seasonal_reflection and
 * mean_reflection, PERF-S7c). Only + - * / and comparisons, in the NumPy's
 * order, so the numbers are the NumPy's to the bit, signed zeros included:
 * np.clip keeps x unless it is strictly outside, np.minimum and np.maximum
 * give their second argument on a tie. Any value the NumPy would refuse
 * (negative, not finite, an overflowing store) refuses the whole call, and
 * the NumPy then raises its own error. */

typedef struct {
    const double *snow, *capacity, *initial;
    int64_t seasons, cells;
    double root;            /* 2 * sqrt(3), as the NumPy forms it */
    double *out;
    volatile int bad;
} cvh_reflect_args;

static double cvh_min2(double a, double b) { return a < b ? a : b; }
static double cvh_max2(double a, double b) { return a > b ? a : b; }

static double cvh_cubic(double t) {
    t = cvh_clip(t, 0.0, 1.0);
    return t * t * (3.0 - 2.0 * t);
}

static double cvh_mean_reflection(double initial, double delta, double root) {
    const double u = (initial - 10.0) / 190.0, v = delta / 190.0;
    const double lower = v != 0.0 ? -u / v : 0.0;
    const double upper = v != 0.0 ? (1.0 - u) / v : 0.0;
    const double left = cvh_clip(cvh_min2(lower, upper), 0.0, 1.0);
    const double right = cvh_clip(cvh_max2(lower, upper), 0.0, 1.0);
    const double width = right - left;
    const double middle = u + v * (left + right) / 2.0;
    const double offset = v * width / root;
    const double transition = width * (cvh_cubic(middle - offset)
                                       + cvh_cubic(middle + offset)) / 2.0;
    const double full = v > 0.0 ? 1.0 - cvh_clip(upper, 0.0, 1.0) : cvh_clip(upper, 0.0, 1.0);
    if (v == 0.0) return cvh_cubic((initial - 10.0) / 190.0);
    return cvh_clip(transition + full, 0.0, 1.0);
}

static void cvh_reflect_band(const void *data, int64_t begin, int64_t end) {
    cvh_reflect_args *a = (cvh_reflect_args *)data;
    const int64_t n = a->cells;
    int64_t i, k;
    for (i = begin; i < end; ++i) {
        double state = a->initial[i];
        if (!isfinite(state) || state < 0.0) { a->bad = 1; return; }
        for (k = 0; k < a->seasons; ++k) {
            const double inflow = a->snow[k * n + i], potential = a->capacity[k * n + i];
            double delta, charged;
            if (!isfinite(inflow) || !isfinite(potential) || inflow < 0.0 || potential < 0.0) {
                a->bad = 1; return;
            }
            delta = inflow - potential;
            if (!isfinite(state) || !isfinite(delta) || !isfinite(state + delta)) {
                a->bad = 1; return;
            }
            a->out[k * n + i] = cvh_mean_reflection(state, delta, a->root);
            charged = state + inflow;
            if (!isfinite(charged)) { a->bad = 1; return; }
            state = charged - cvh_min2(charged, potential);
        }
    }
}

CVH_EXPORT int cvx_hydro_snow_reflection(const double *snow, const double *capacity,
                                         const double *initial, int64_t seasons,
                                         int64_t cells, double *out, int threads) {
    cvh_reflect_args a;
    if (seasons < 1 || cells < 0) return 1;
    a.snow = snow; a.capacity = capacity; a.initial = initial;
    a.seasons = seasons; a.cells = cells; a.out = out; a.bad = 0;
    a.root = 2.0 * sqrt(3.0);
    cvh_run(cvh_reflect_band, &a, cells, threads, 8192);
    return a.bad ? 2 : 0;
}

/* ------------------------------------------------------------------ */
/* The native drainage's descent (world/depression_hierarchy.native_drainage,
 * PERF-S7c): each land cell's receiver is the neighbour of greatest
 * drop / max(step, 1e-9) among those strictly lower, the first such on a
 * tie as np.argmax takes it; -1 where none is lower or off land. */

typedef struct {
    const int64_t *neighbours;  /* (degree, cells) */
    const double *height, *distance;  /* distance (degree, cells) */
    const uint8_t *land;
    int64_t degree, cells;
    int64_t *receiver;
} cvh_descent_args;

static void cvh_descent_band(const void *data, int64_t begin, int64_t end) {
    const cvh_descent_args *a = (const cvh_descent_args *)data;
    const int64_t n = a->cells;
    int64_t i, k;
    for (i = begin; i < end; ++i) {
        const double h = a->height[i];
        double best = -INFINITY;
        int64_t found = -1;
        if (a->land[i]) {
            for (k = 0; k < a->degree; ++k) {
                const int64_t j = a->neighbours[k * n + i];
                const double drop = h - a->height[j];
                if (drop > 0.0) {
                    const double d = a->distance[k * n + i];
                    const double slope = drop / (d > 1e-9 ? d : 1e-9);
                    if (slope > best) { best = slope; found = j; }
                }
            }
            if (!isfinite(best)) found = -1;
        }
        a->receiver[i] = found;
    }
}

CVH_EXPORT int cvx_hydro_descent(const int64_t *neighbours, int64_t degree, int64_t cells,
                                 const double *height, const double *distance,
                                 const uint8_t *land, int64_t *receiver, int threads) {
    cvh_descent_args a;
    int64_t i;
    if (degree < 1 || cells < 0) return 1;
    for (i = 0; i < degree * cells; ++i)
        if (neighbours[i] < 0 || neighbours[i] >= cells) return 1;
    a.neighbours = neighbours; a.height = height; a.distance = distance; a.land = land;
    a.degree = degree; a.cells = cells; a.receiver = receiver;
    cvh_run(cvh_descent_band, &a, cells, threads, 8192);
    return 0;
}

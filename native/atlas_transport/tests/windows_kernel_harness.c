#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <windows.h>
typedef HMODULE lib_handle;
static lib_handle load_lib(const char *path) { return LoadLibraryA(path); }
static void *sym(lib_handle lib, const char *name) { return (void *)GetProcAddress(lib, name); }
#else
#include <dlfcn.h>
typedef void *lib_handle;
static lib_handle load_lib(const char *path) { return dlopen(path, RTLD_NOW); }
static void *sym(lib_handle lib, const char *name) { return dlsym(lib, name); }
#endif

static int failures;
static const char *out_prefix = "out";

static void dump_bytes(const char *name, const void *data, size_t size) {
    char path[512];
    snprintf(path, sizeof path, "%s_%s.bin", out_prefix, name);
    FILE *stream = fopen(path, "wb");
    if (stream == NULL) {
        fprintf(stderr, "cannot write %s\n", path);
        failures++;
        return;
    }
    if (size > 0 && fwrite(data, 1, size, stream) != size) {
        fprintf(stderr, "short write %s\n", path);
        failures++;
    }
    fclose(stream);
}

#define CHECK(name, condition) do { \
    if (!(condition)) { printf("FAIL %s\n", name); failures++; } \
    else { printf("ok   %s\n", name); } \
} while (0)

static uint64_t rng_state;
static void seed_rng(uint64_t seed) { rng_state = seed ? seed : 1; }
static uint64_t next_u64(void) {
    rng_state = rng_state * 6364136223846793005ULL + 1442695040888963407ULL;
    return rng_state;
}
static double urand(void) {
    return (double)((next_u64() >> 11) & 0x1FFFFFFFFFFFFFULL) / 9007199254740992.0;
}
static int64_t clamp_i64(int64_t value, int64_t low, int64_t high) {
    return value < low ? low : (value > high ? high : value);
}

typedef int (*fn_substeps)(const int32_t *, const double *, const double *, const double *,
                           const int32_t *, const double *, double *, int64_t, int64_t,
                           int64_t, int64_t, int);
typedef int (*fn_gather)(const double *const *, const double *, const int64_t *,
                         const int64_t *, const double *, double *, int64_t, int64_t, int);
typedef int (*fn_scatter)(const double *, const int64_t *, double *const *, int64_t, int64_t, int);
typedef int (*fn_exchange)(const double *const *, double *const *, int64_t, const double *,
                           const double *, const double *, const double *, int64_t, int64_t,
                           int64_t, int);
typedef int (*fn_weather)(int, int, int, int, int, int, const int32_t *, const int32_t *,
                          const int32_t *, const int32_t *, const float *, const float *,
                          double *const *, void *, const float *const *, const int32_t *,
                          const double *, double *);
typedef int (*fn_hydro_version)(void);
typedef int (*fn_hydro_waves)(const double *, int64_t, const double *, int64_t, double, double *, int);
typedef int (*fn_hydro_valley)(const double *, const uint8_t *, int64_t, int64_t, double, int,
                               int, int, float *, int);
typedef int (*fn_hydro_soil)(const double *, const double *, const double *, const double *,
                             int64_t, int64_t, int, double, int, double *, double *, double *,
                             int64_t *, int);
typedef int (*fn_hydro_headings)(const double *, const double *, const double *, const double *,
                                 int64_t, double *, int);
typedef int (*fn_hydro_reflect)(const double *, const double *, const double *, int64_t,
                                int64_t, double *, int);
typedef int (*fn_hydro_descent)(const int64_t *, int64_t, int64_t, const double *,
                                const double *, const uint8_t *, int64_t *, int);

static void test_substeps(fn_substeps fn) {
    printf("-- substeps\n");
    enum { CELLS = 65536, TRACERS = 3, EDGES = CELLS * 3, STEPS = 5, REACH = 300 };
    int32_t *starts = calloc(CELLS + 1, sizeof *starts);
    int32_t *donor = calloc(EDGES, sizeof *donor);
    double *volume = calloc(EDGES, sizeof *volume);
    double *keep = calloc(CELLS, sizeof *keep);
    double *area = calloc(CELLS, sizeof *area);
    double *source = calloc((size_t)CELLS * TRACERS, sizeof *source);
    double *ref = calloc((size_t)CELLS * TRACERS, sizeof *ref);
    double *got = calloc((size_t)CELLS * TRACERS, sizeof *got);
    seed_rng(12345);
    for (int cell = 0; cell < CELLS; cell++) {
        starts[cell] = cell * 3;
        for (int edge = 0; edge < 3; edge++) {
            int32_t source_cell = (int32_t)clamp_i64(
                (int64_t)cell + (int64_t)((cell * 7 + edge * 101) % 601) - 300,
                0, CELLS - 1);
            donor[cell * 3 + edge] = source_cell;
            volume[cell * 3 + edge] = 0.01 + 0.2 * urand();
        }
        keep[cell] = 0.7 + 0.2 * urand();
        area[cell] = 1.0 + 0.5 * urand();
        for (int tracer = 0; tracer < TRACERS; tracer++)
            source[cell * TRACERS + tracer] = 0.05 + 0.5 * urand();
    }
    starts[CELLS] = EDGES;
    int ok = fn(donor, volume, keep, area, starts, source, ref, CELLS, TRACERS,
                STEPS, REACH, 1) == 0;
    const int counts[] = {2, 4, 8};
    for (int index = 0; index < 3; index++) {
        for (int repeat = 0; repeat < 2; repeat++) {
            memset(got, 0, (size_t)CELLS * TRACERS * sizeof *got);
            int status = fn(donor, volume, keep, area, starts, source, got, CELLS,
                            TRACERS, STEPS, REACH, counts[index]);
            if (status != 0 ||
                memcmp(ref, got, (size_t)CELLS * TRACERS * sizeof *got) != 0) {
                printf("substeps threads %d mismatch status %d\n", counts[index], status);
                ok = 0;
            }
        }
    }
    CHECK("substeps threads 1/2/4/8 identical", ok);
    dump_bytes("substeps", ref, (size_t)CELLS * TRACERS * sizeof *ref);
    free(starts);
    free(donor);
    free(volume);
    free(keep);
    free(area);
    free(source);
    free(ref);
    free(got);
}

static void test_gather_scatter(fn_gather gfn, fn_scatter sfn) {
    printf("-- gather/scatter\n");
    enum { CARRIERS = 65536, GRID = CARRIERS * 3, TRACERS = 3 };
    double *fields[TRACERS];
    double *grid_area = calloc(GRID, sizeof *grid_area);
    double *area = calloc(CARRIERS, sizeof *area);
    int64_t *order = calloc(GRID, sizeof *order);
    int64_t *members = calloc(CARRIERS + 1, sizeof *members);
    int64_t *cells = calloc(GRID, sizeof *cells);
    double *packed_ref = calloc((size_t)CARRIERS * TRACERS, sizeof *packed_ref);
    double *packed_got = calloc((size_t)CARRIERS * TRACERS, sizeof *packed_got);
    double *out_ref[TRACERS];
    double *out_got[TRACERS];
    seed_rng(54321);
    for (int tracer = 0; tracer < TRACERS; tracer++) {
        fields[tracer] = calloc(GRID, sizeof **fields);
        out_ref[tracer] = calloc(GRID, sizeof **out_ref);
        out_got[tracer] = calloc(GRID, sizeof **out_got);
    }
    for (int carrier = 0; carrier < CARRIERS; carrier++) {
        members[carrier] = (int64_t)carrier * 3;
        area[carrier] = 0.8 + 0.4 * urand();
    }
    members[CARRIERS] = GRID;
    for (int cell = 0; cell < GRID; cell++) {
        order[cell] = cell;
        cells[cell] = cell / 3;
        grid_area[cell] = 0.5 + urand();
        for (int tracer = 0; tracer < TRACERS; tracer++)
            fields[tracer][cell] = urand();
    }
    int ok = gfn((const double *const *)fields, grid_area, order, members, area,
                 packed_ref, CARRIERS, TRACERS, 1) == 0;
    const int counts[] = {2, 4, 8};
    for (int index = 0; index < 3; index++) {
        memset(packed_got, 0, (size_t)CARRIERS * TRACERS * sizeof *packed_got);
        int status = gfn((const double *const *)fields, grid_area, order, members, area,
                         packed_got, CARRIERS, TRACERS, counts[index]);
        if (status != 0 ||
            memcmp(packed_ref, packed_got,
                   (size_t)CARRIERS * TRACERS * sizeof *packed_ref) != 0) {
            printf("gather threads %d mismatch status %d\n", counts[index], status);
            ok = 0;
        }
    }
    CHECK("gather threads 1/2/4/8 identical", ok);
    dump_bytes("gather", packed_ref, (size_t)CARRIERS * TRACERS * sizeof *packed_ref);
    for (int tracer = 0; tracer < TRACERS; tracer++)
        memset(out_ref[tracer], 0, (size_t)GRID * sizeof *out_ref[tracer]);
    ok = sfn(packed_ref, cells, (double *const *)out_ref, GRID, TRACERS, 1) == 0;
    for (int index = 0; index < 3; index++) {
        for (int tracer = 0; tracer < TRACERS; tracer++)
            memset(out_got[tracer], 0, (size_t)GRID * sizeof *out_got[tracer]);
        int status = sfn(packed_ref, cells, (double *const *)out_got, GRID, TRACERS,
                         counts[index]);
        if (status != 0) {
            printf("scatter threads %d status %d\n", counts[index], status);
            ok = 0;
        }
        for (int tracer = 0; tracer < TRACERS; tracer++) {
            if (memcmp(out_ref[tracer], out_got[tracer],
                       (size_t)GRID * sizeof *out_ref[tracer]) != 0) {
                printf("scatter threads %d field %d mismatch\n", counts[index], tracer);
                ok = 0;
            }
        }
    }
    CHECK("scatter threads 1/2/4/8 identical", ok);
    dump_bytes("scatter0", out_ref[0], (size_t)GRID * sizeof *out_ref[0]);
    for (int tracer = 0; tracer < TRACERS; tracer++) {
        free(fields[tracer]);
        free(out_ref[tracer]);
        free(out_got[tracer]);
    }
    free(grid_area);
    free(area);
    free(order);
    free(members);
    free(cells);
    free(packed_ref);
    free(packed_got);
}

static void test_exchange(fn_exchange fn) {
    printf("-- exchange\n");
    enum { H = 64, W = 1024, CELLS = H * W, TRACERS = 2 };
    double *cx = calloc(CELLS, sizeof *cx);
    double *cy = calloc(CELLS, sizeof *cy);
    double *retain = calloc(CELLS, sizeof *retain);
    double *area = calloc(CELLS, sizeof *area);
    double *sources[TRACERS];
    double *ref[TRACERS];
    double *got[TRACERS];
    seed_rng(777);
    for (int cell = 0; cell < CELLS; cell++) {
        cx[cell] = 0.02 + 0.05 * urand();
        cy[cell] = 0.01 + 0.03 * urand();
        area[cell] = 1.0 + 0.2 * urand();
        retain[cell] = 0.8 + 0.1 * urand();
    }
    for (int tracer = 0; tracer < TRACERS; tracer++) {
        sources[tracer] = calloc(CELLS, sizeof **sources);
        ref[tracer] = calloc(CELLS, sizeof **ref);
        got[tracer] = calloc(CELLS, sizeof **got);
        for (int cell = 0; cell < CELLS; cell++)
            sources[tracer][cell] = urand() * 3.0;
    }
    int ok = fn((const double *const *)sources, ref, TRACERS, cx, cy, retain, area,
                H, W, 1, 1) == 0;
    const int counts[] = {2, 4, 8};
    for (int index = 0; index < 3; index++) {
        for (int tracer = 0; tracer < TRACERS; tracer++)
            memset(got[tracer], 0, (size_t)CELLS * sizeof *got[tracer]);
        int status = fn((const double *const *)sources, got, TRACERS, cx, cy, retain,
                        area, H, W, 1, counts[index]);
        if (status != 0) {
            printf("exchange threads %d status %d\n", counts[index], status);
            ok = 0;
        }
        for (int tracer = 0; tracer < TRACERS; tracer++) {
            if (memcmp(ref[tracer], got[tracer], (size_t)CELLS * sizeof *ref[tracer]) != 0) {
                printf("exchange threads %d field %d mismatch\n", counts[index], tracer);
                ok = 0;
            }
        }
    }
    CHECK("exchange threads 1/2/4/8 identical", ok);
    dump_bytes("exchange0", ref[0], (size_t)CELLS * sizeof *ref[0]);
    dump_bytes("exchange1", ref[1], (size_t)CELLS * sizeof *ref[1]);
    for (int tracer = 0; tracer < TRACERS; tracer++) {
        free(sources[tracer]);
        free(ref[tracer]);
        free(got[tracer]);
    }
    free(cx);
    free(cy);
    free(retain);
    free(area);
}

static int run_weather(fn_weather fn, int threads, double *out) {
    enum { H = 128, W = 512, CELLS = H * W, STEPS = 2, REACH = 1 };
    enum { NPLANES = 22, NLINKS = 8 };
    double *planes[NPLANES];
    float *scratch = calloc((size_t)3 * CELLS * 2, sizeof(float));
    float *links[NLINKS];
    float *fraction = calloc(CELLS, sizeof *fraction);
    float *keep = calloc(CELLS, sizeof *keep);
    int32_t *starts = calloc(CELLS + 1, sizeof *starts);
    int32_t *donor = calloc(CELLS, sizeof *donor);
    int32_t *cells = calloc(CELLS, sizeof *cells);
    int32_t *members = calloc(CELLS + 1, sizeof *members);
    int32_t offsets[NLINKS];
    double *spread = calloc((size_t)2 * H * 16, sizeof *spread);
    double *totals = calloc((size_t)H * 7, sizeof *totals);
    seed_rng(9001);
    for (int index = 0; index < NPLANES; index++)
        planes[index] = calloc(CELLS, sizeof(double));
    for (int index = 0; index < NLINKS; index++)
        links[index] = calloc((size_t)CELLS * 4, sizeof(float));
    for (int cell = 0; cell < CELLS; cell++) {
        starts[cell] = cell;
        donor[cell] = cell > 0 ? cell - 1 : cell;
        cells[cell] = cell;
        members[cell] = cell;
        fraction[cell] = 0.2f;
        keep[cell] = 0.8f;
    }
    starts[CELLS] = CELLS;
    members[CELLS] = CELLS;
    for (int row = 0; row < H; row++) {
        for (int block = 0; block < 2; block++) {
            double *kernel = spread + (size_t)block * H * 16 + (size_t)row * 16;
            kernel[0] = 1.0;
            kernel[1] = 0.1;
        }
    }
    for (int index = 0; index < NLINKS; index++) {
        offsets[index] = 1;
        for (int entry = 0; entry < CELLS * 4; entry++)
            links[index][entry] = 0.05f;
    }
    for (int cell = 0; cell < CELLS; cell++) {
        planes[0][cell] = 1.0;
        planes[1][cell] = 40.0;
        planes[2][cell] = 0.01;
        planes[3][cell] = 50.0;
        planes[4][cell] = 0.005;
        planes[5][cell] = 0.05;
        planes[6][cell] = 45.0;
        planes[7][cell] = 100.0;
        planes[8][cell] = 0.05;
        planes[9][cell] = 0.001;
        planes[10][cell] = 0.1;
        planes[11][cell] = 0.5;
        planes[12][cell] = 0.2 + 0.1 * urand();
        planes[13][cell] = 0.1 + 0.1 * urand();
    }
    planes[19] = NULL;
    int status = fn(H, W, threads, CELLS, STEPS, REACH, starts, donor, cells, members,
                    fraction, keep, planes, scratch, (const float *const *)links, offsets,
                    spread, totals);
    if (status == 0) {
        size_t offset = 0;
        for (int index = 12; index < NPLANES; index++) {
            if (index == 19) continue;
            memcpy(out + offset, planes[index], (size_t)CELLS * sizeof(double));
            offset += CELLS;
        }
        memcpy(out + offset, totals, (size_t)H * 7 * sizeof(double));
    }
    for (int index = 0; index < NPLANES; index++) free(planes[index]);
    for (int index = 0; index < NLINKS; index++) free(links[index]);
    free(scratch);
    free(fraction);
    free(keep);
    free(starts);
    free(donor);
    free(cells);
    free(members);
    free(spread);
    free(totals);
    return status;
}

static void test_weather(fn_weather fn) {
    printf("-- weather\n");
    enum { H = 128, W = 512, CELLS = H * W, OUT_D = 9 * CELLS };
    size_t out_count = (size_t)OUT_D + (size_t)H * 7;
    double *ref = calloc(out_count, sizeof *ref);
    double *got = calloc(out_count, sizeof *got);
    int status = run_weather(fn, 1, ref);
    CHECK("weather threads=1 status 0", status == 0);
    int ok = status == 0;
    const int counts[] = {2, 4, 8};
    for (int index = 0; index < 3; index++) {
        memset(got, 0, out_count * sizeof *got);
        status = run_weather(fn, counts[index], got);
        if (status != 0) {
            printf("weather threads %d status %d\n", counts[index], status);
            ok = 0;
        } else if (memcmp(ref, got, out_count * sizeof *ref) != 0) {
            double max_diff = 0;
            for (size_t entry = 0; entry < out_count; entry++) {
                double diff = fabs(ref[entry] - got[entry]);
                if (diff > max_diff) max_diff = diff;
            }
            printf("weather threads %d mismatch maxdiff %g\n", counts[index], max_diff);
            ok = 0;
        }
    }
    CHECK("weather threads 1/2/4/8 identical", ok);
    dump_bytes("weather", ref, out_count * sizeof *ref);
    free(ref);
    free(got);
}

static void test_hydro(fn_hydro_version vfn, fn_hydro_waves wfn, fn_hydro_valley vwfn,
                       fn_hydro_soil sbfn, fn_hydro_headings hdfn, fn_hydro_reflect rfn,
                       fn_hydro_descent dfn) {
    printf("-- hydro\n");
    int version = vfn();
    printf("hydro version %d\n", version);
    CHECK("hydro version 3", version == 3);
    const int counts[] = {2, 4, 8};

    {
        enum { N = 32768, WAVES = 5 };
        double *points = calloc((size_t)N * 3, sizeof(double));
        double *waves = calloc((size_t)WAVES * 5, sizeof(double));
        double *ref = calloc(N, sizeof(double));
        double *got = calloc(N, sizeof(double));
        seed_rng(4242);
        for (int index = 0; index < N; index++) {
            double x = urand() * 2 - 1;
            double y = urand() * 2 - 1;
            double z = urand() * 2 - 1;
            double norm = sqrt(x * x + y * y + z * z) + 1e-9;
            points[3 * index] = x / norm * 6371.0;
            points[3 * index + 1] = y / norm * 6371.0;
            points[3 * index + 2] = z / norm * 6371.0;
        }
        for (int wave = 0; wave < WAVES; wave++) {
            double x = urand() * 2 - 1;
            double y = urand() * 2 - 1;
            double z = urand() * 2 - 1;
            double norm = sqrt(x * x + y * y + z * z) + 1e-9;
            waves[5 * wave] = x / norm;
            waves[5 * wave + 1] = y / norm;
            waves[5 * wave + 2] = z / norm;
            waves[5 * wave + 3] = 0.001 + 0.01 * urand();
            waves[5 * wave + 4] = 6.283185307179586 * urand();
        }
        double norm = sqrt(WAVES / 2.0);
        int ok = wfn(points, N, waves, WAVES, norm, ref, 1) == 0;
        for (int index = 0; index < 3; index++) {
            memset(got, 0, N * sizeof *got);
            int status = wfn(points, N, waves, WAVES, norm, got, counts[index]);
            if (status != 0 || memcmp(ref, got, N * sizeof *ref) != 0) {
                printf("waves threads %d mismatch status %d\n", counts[index], status);
                ok = 0;
            }
        }
        CHECK("hydro waves threads 1/2/4/8 identical", ok);
        dump_bytes("hydro_waves", ref, N * sizeof *ref);
        free(points);
        free(waves);
        free(ref);
        free(got);
    }

    {
        enum { H = 128, W = 128, CELLS = H * W };
        double *z = calloc(CELLS, sizeof(double));
        uint8_t *land = calloc(CELLS, sizeof(uint8_t));
        float *ref = calloc(CELLS, sizeof(float));
        float *got = calloc(CELLS, sizeof(float));
        seed_rng(5151);
        for (int cell = 0; cell < CELLS; cell++) {
            z[cell] = (urand() * 2 - 1) * 500.0;
            land[cell] = urand() < 0.7;
        }
        z[5] = NAN;
        int ok = vwfn(z, land, H, W, 28.0, 8, 1, 0, ref, 1) == 0;
        for (int index = 0; index < 3; index++) {
            memset(got, 0, CELLS * sizeof *got);
            int status = vwfn(z, land, H, W, 28.0, 8, 1, 0, got, counts[index]);
            if (status != 0 || memcmp(ref, got, CELLS * sizeof *ref) != 0) {
                printf("valley threads %d mismatch status %d\n", counts[index], status);
                ok = 0;
            }
        }
        CHECK("hydro valley widths threads 1/2/4/8 identical", ok);
        dump_bytes("hydro_valley", ref, CELLS * sizeof *ref);
        free(z);
        free(land);
        free(ref);
        free(got);
    }

    {
        enum { SEASONS = 4, CELLS = 16384, STEPS = 8, MAX_YEARS = 120 };
        double *liquid = calloc((size_t)SEASONS * CELLS, sizeof(double));
        double *pet = calloc((size_t)SEASONS * CELLS, sizeof(double));
        double *capacity = calloc(CELLS, sizeof(double));
        double *start = calloc(CELLS, sizeof(double));
        double *aet_ref = calloc((size_t)SEASONS * CELLS, sizeof(double));
        double *sur_ref = calloc((size_t)SEASONS * CELLS, sizeof(double));
        double *held_ref = calloc((size_t)SEASONS * CELLS, sizeof(double));
        int64_t *years_ref = calloc(CELLS, sizeof(int64_t));
        double *aet = calloc((size_t)SEASONS * CELLS, sizeof(double));
        double *sur = calloc((size_t)SEASONS * CELLS, sizeof(double));
        double *held = calloc((size_t)SEASONS * CELLS, sizeof(double));
        int64_t *years = calloc(CELLS, sizeof(int64_t));
        seed_rng(6161);
        for (int cell = 0; cell < CELLS; cell++) {
            capacity[cell] = 50.0 + 250.0 * urand();
            start[cell] = capacity[cell] * urand();
        }
        for (int season = 0; season < SEASONS; season++) {
            for (int cell = 0; cell < CELLS; cell++) {
                liquid[season * CELLS + cell] =
                    (cell % (season + 3) == 0 ? 0.0 : 400.0 * urand());
                pet[season * CELLS + cell] = 400.0 * urand();
            }
        }
        int ok = sbfn(liquid, pet, capacity, start, SEASONS, CELLS, STEPS, 0.01,
                      MAX_YEARS, aet_ref, sur_ref, held_ref, years_ref, 1) == 0;
        for (int index = 0; index < 3; index++) {
            memset(aet, 0, (size_t)SEASONS * CELLS * sizeof(double));
            memset(sur, 0, (size_t)SEASONS * CELLS * sizeof(double));
            memset(held, 0, (size_t)SEASONS * CELLS * sizeof(double));
            memset(years, 0, CELLS * sizeof(int64_t));
            int status = sbfn(liquid, pet, capacity, start, SEASONS, CELLS, STEPS,
                              0.01, MAX_YEARS, aet, sur, held, years, counts[index]);
            if (status != 0
                || memcmp(aet_ref, aet, (size_t)SEASONS * CELLS * sizeof(double)) != 0
                || memcmp(sur_ref, sur, (size_t)SEASONS * CELLS * sizeof(double)) != 0
                || memcmp(held_ref, held, (size_t)SEASONS * CELLS * sizeof(double)) != 0
                || memcmp(years_ref, years, CELLS * sizeof(int64_t)) != 0) {
                printf("soil threads %d mismatch status %d\n", counts[index], status);
                ok = 0;
            }
        }
        CHECK("hydro soil bucket threads 1/2/4/8 identical", ok);
        dump_bytes("hydro_soil_aet", aet_ref, (size_t)SEASONS * CELLS * sizeof(double));
        dump_bytes("hydro_soil_sur", sur_ref, (size_t)SEASONS * CELLS * sizeof(double));
        dump_bytes("hydro_soil_held", held_ref, (size_t)SEASONS * CELLS * sizeof(double));
        dump_bytes("hydro_soil_years", years_ref, CELLS * sizeof(int64_t));
        free(liquid);
        free(pet);
        free(capacity);
        free(start);
        free(aet_ref);
        free(sur_ref);
        free(held_ref);
        free(years_ref);
        free(aet);
        free(sur);
        free(held);
        free(years);
    }

    {
        enum { N = 65536 };
        double *de = calloc(N, sizeof(double));
        double *dn = calloc(N, sizeof(double));
        double *dlon = calloc(N, sizeof(double));
        double *dlat = calloc(N, sizeof(double));
        double *ref = calloc(N, sizeof(double));
        double *got = calloc(N, sizeof(double));
        seed_rng(7171);
        for (int cell = 0; cell < N; cell++) {
            de[cell] = urand() * 2 - 1;
            dn[cell] = urand() * 2 - 1;
            dlon[cell] = 1.0 + 50.0 * urand();
            dlat[cell] = 1.0 + 50.0 * urand();
        }
        int ok = hdfn(de, dn, dlon, dlat, N, ref, 1) == 0;
        for (int index = 0; index < 3; index++) {
            memset(got, 0, N * sizeof *got);
            int status = hdfn(de, dn, dlon, dlat, N, got, counts[index]);
            if (status != 0 || memcmp(ref, got, N * sizeof *ref) != 0) {
                printf("headings threads %d mismatch status %d\n", counts[index], status);
                ok = 0;
            }
        }
        CHECK("hydro headings threads 1/2/4/8 identical", ok);
        dump_bytes("hydro_headings", ref, N * sizeof *ref);
        free(de);
        free(dn);
        free(dlon);
        free(dlat);
        free(ref);
        free(got);
    }

    {
        /* PERF-S7c: the snow year's mean reflection, seasons x cells. */
        enum { SEASONS = 4, N = 32768 };
        double *snow = calloc((size_t)SEASONS * N, sizeof(double));
        double *capacity = calloc((size_t)SEASONS * N, sizeof(double));
        double *initial = calloc(N, sizeof(double));
        double *ref = calloc((size_t)SEASONS * N, sizeof(double));
        double *got = calloc((size_t)SEASONS * N, sizeof(double));
        seed_rng(8181);
        for (int cell = 0; cell < N; cell++) {
            initial[cell] = urand() < 0.3 ? 0.0 : 400.0 * urand();
            for (int season = 0; season < SEASONS; season++) {
                snow[season * N + cell] = urand() < 0.2 ? 0.0 : 300.0 * urand();
                capacity[season * N + cell] = urand() < 0.2 ? 0.0 : 350.0 * urand();
            }
        }
        int ok = rfn(snow, capacity, initial, SEASONS, N, ref, 1) == 0;
        for (int index = 0; index < 3; index++) {
            memset(got, 0, (size_t)SEASONS * N * sizeof *got);
            int status = rfn(snow, capacity, initial, SEASONS, N, got, counts[index]);
            if (status != 0 || memcmp(ref, got, (size_t)SEASONS * N * sizeof *ref) != 0) {
                printf("snow reflection threads %d mismatch status %d\n", counts[index], status);
                ok = 0;
            }
        }
        CHECK("hydro snow reflection threads 1/2/4/8 identical", ok);
        dump_bytes("hydro_snow_reflection", ref, (size_t)SEASONS * N * sizeof *ref);
        free(snow);
        free(capacity);
        free(initial);
        free(ref);
        free(got);
    }

    {
        /* PERF-S7c: each land cell's steepest-descent receiver, or -1. */
        enum { DEGREE = 6, N = 65536 };
        int64_t *neighbours = calloc((size_t)DEGREE * N, sizeof(int64_t));
        double *distance = calloc((size_t)DEGREE * N, sizeof(double));
        double *height = calloc(N, sizeof(double));
        uint8_t *land = calloc(N, sizeof(uint8_t));
        int64_t *ref = calloc(N, sizeof(int64_t));
        int64_t *got = calloc(N, sizeof(int64_t));
        seed_rng(9191);
        for (int cell = 0; cell < N; cell++) {
            height[cell] = 3000.0 * urand() - 500.0;
            land[cell] = height[cell] > 0.0;
            for (int k = 0; k < DEGREE; k++) {
                neighbours[k * N + cell] = (int64_t)(urand() * N) % N;
                distance[k * N + cell] = 5.0 + 60.0 * urand();
            }
        }
        int ok = dfn(neighbours, DEGREE, N, height, distance, land, ref, 1) == 0;
        for (int index = 0; index < 3; index++) {
            memset(got, 0, N * sizeof *got);
            int status = dfn(neighbours, DEGREE, N, height, distance, land, got, counts[index]);
            if (status != 0 || memcmp(ref, got, N * sizeof *ref) != 0) {
                printf("descent threads %d mismatch status %d\n", counts[index], status);
                ok = 0;
            }
        }
        CHECK("hydro descent threads 1/2/4/8 identical", ok);
        dump_bytes("hydro_descent", ref, N * sizeof *ref);
        free(neighbours);
        free(distance);
        free(height);
        free(land);
        free(ref);
        free(got);
    }
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc < 3) {
        fprintf(stderr, "usage: %s LIB PREFIX\n", argv[0]);
        return 2;
    }
    out_prefix = argv[2];
    lib_handle lib = load_lib(argv[1]);
    if (lib == NULL) {
        fprintf(stderr, "cannot load %s\n", argv[1]);
        return 2;
    }
    fn_substeps substeps = (fn_substeps)sym(lib, "cvx_substeps_packed_threads");
    fn_gather gather = (fn_gather)sym(lib, "cvx_gather_packed_threads");
    fn_scatter scatter = (fn_scatter)sym(lib, "cvx_scatter_packed_threads");
    fn_exchange exchange = (fn_exchange)sym(lib, "cvx_exchange_offset_threads");
    fn_weather weather = (fn_weather)sym(lib, "cvx_weather_step_v1");
    fn_hydro_version hver = (fn_hydro_version)sym(lib, "cvx_hydro_version");
    fn_hydro_waves hwaves = (fn_hydro_waves)sym(lib, "cvx_hydro_waves");
    fn_hydro_valley hvalley = (fn_hydro_valley)sym(lib, "cvx_hydro_valley_width");
    fn_hydro_soil hsoil = (fn_hydro_soil)sym(lib, "cvx_hydro_soil_bucket");
    fn_hydro_headings hhead = (fn_hydro_headings)sym(lib, "cvx_hydro_headings");
    fn_hydro_reflect hreflect = (fn_hydro_reflect)sym(lib, "cvx_hydro_snow_reflection");
    fn_hydro_descent hdescent = (fn_hydro_descent)sym(lib, "cvx_hydro_descent");
    if (substeps == NULL || gather == NULL || scatter == NULL || exchange == NULL ||
        weather == NULL || hver == NULL || hwaves == NULL || hvalley == NULL ||
        hsoil == NULL || hhead == NULL || hreflect == NULL || hdescent == NULL) {
        fprintf(stderr, "missing exported symbol\n");
        return 2;
    }
    test_substeps(substeps);
    test_gather_scatter(gather, scatter);
    test_exchange(exchange);
    test_weather(weather);
    test_hydro(hver, hwaves, hvalley, hsoil, hhead, hreflect, hdescent);
    printf("FAILURES %d\n", failures);
    return failures ? 1 : 0;
}

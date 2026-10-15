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
 * ffp-contract=off keeps the compiler from introducing FMA rounding.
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
 * a forward stream. `source` and `target` are separate planes because a cell's
 * incoming donors may already have been updated earlier in the same sweep.
 *
 * Indices are int64_t, never `long`: NumPy hands the kernel int64 arrays, and
 * `long` is 32 bits on Windows, where it would read every index wrongly.
 */
#include <stddef.h>
#include <stdint.h>

/* The two entry points world/transport_kernel.py looks up by name. MSVC
 * exports nothing from a DLL unless told to, and a library without them
 * cannot be used at all. */
#if defined(_WIN32)
#define CVX_EXPORT __declspec(dllexport)
#else
#define CVX_EXPORT __attribute__((visibility("default")))
#endif

/* 1 when the translation unit was built with OpenMP. */
CVX_EXPORT int cvx_transport_parallel(void) {
#ifdef _OPENMP
    return 1;
#else
    return 0;
#endif
}

/* The same recurrence with the edges grouped by *receiver*: each cell's
 * incoming edges are contiguous, so its bin sum is one sequential run and the
 * gather from donor cells is sequential too.
 *
 * `source` is read and `target` written, never the same array: a cell's
 * incoming donors may themselves have been updated earlier in the loop, so
 * every cell must read the substep's starting humidity, exactly as
 * np.bincount accumulates every edge before `q` is reassigned. The caller
 * swaps the two planes between substeps.
 */
CVX_EXPORT void cvx_substep_by_receiver(const int64_t *donor, const double *volume,
                                        const double *keep, const double *area,
                                        const int64_t *starts, const double *source,
                                        double *target, int64_t cells) {
    for (int64_t c = 0; c < cells; ++c) {
        const int64_t begin = starts[c];
        const int64_t end = starts[c + 1];
        double acc = 0.0;
        for (int64_t i = begin; i < end; ++i) {
            acc += volume[i] * source[donor[i]];
        }
        target[c] = keep[c] * source[c] + acc / area[c];
    }
}

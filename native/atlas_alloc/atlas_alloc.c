/*
 * atlas_alloc: a NumPy data allocator that keeps large freed buffers.
 *
 * Large temporary allocations can incur repeated page faults on Windows.
 * The Windows benchmark measures the benefit rather than assuming that the
 * allocator accounts for the whole platform difference.
 *
 * This handler puts a small header in front of every block so it can be
 * recognised on free, and keeps freed blocks of at least ``min_block`` bytes
 * in a bounded free list.  A later request of a similar size is served from
 * that list, already mapped and already touched.  Values are never affected:
 * an allocator decides where an array lives, not what it holds.  ``calloc``
 * zeroes a reused block itself.
 *
 * The cache is bounded by bytes and by block count, and ``trim()`` empties it
 * so a memory reading taken before an atlas plate sees the real headroom.
 */

#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <pythread.h>

#define NPY_TARGET_VERSION NPY_1_22_API_VERSION
#define NPY_NO_DEPRECATED_API NPY_API_VERSION
#include <numpy/arrayobject.h>

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define ALIGNMENT 64
#define HEADER 32
#define MAGIC 0x41544c41534d454dULL /* "ATLASMEM" */
#define MAX_SLOTS 128

typedef struct {
    void *raw;
    size_t capacity;
    uint64_t magic;
    uint64_t reserved;
} block_header;

typedef struct {
    void *user;
    size_t capacity;
} cache_slot;

static struct {
    PyThread_type_lock lock;
    cache_slot slots[MAX_SLOTS];
    int count;
    int max_blocks;
    size_t cached_bytes;
    size_t max_bytes;
    size_t min_block;
    unsigned long long hits;
    unsigned long long misses;
    unsigned long long frees_cached;
    unsigned long long frees_released;
    unsigned long long reused_bytes;
    unsigned long long trims;
} cache;

static block_header *header_of(void *user)
{
    return (block_header *)((char *)user - HEADER);
}

static void trim_locked(void);

static void *fresh_block(size_t size, int zeroed)
{
    size_t total = size + HEADER + ALIGNMENT;
    char *raw;
    uintptr_t user;
    block_header *header;

    if (total < size) {
        return NULL;
    }
    raw = zeroed ? (char *)calloc(1, total) : (char *)malloc(total);
    if (raw == NULL) {
        /* A different-sized request must not fail while free memory is
         * trapped in our cache. Release cached blocks and retry once. */
        PyThread_acquire_lock(cache.lock, WAIT_LOCK);
        trim_locked();
        PyThread_release_lock(cache.lock);
        raw = zeroed ? (char *)calloc(1, total) : (char *)malloc(total);
        if (raw == NULL) return NULL;
    }
    user = ((uintptr_t)raw + HEADER + (ALIGNMENT - 1)) & ~(uintptr_t)(ALIGNMENT - 1);
    header = (block_header *)(user - HEADER);
    header->raw = raw;
    header->capacity = size;
    header->magic = MAGIC;
    header->reserved = 0;
    return (void *)user;
}

static void release_block(void *user)
{
    block_header *header = header_of(user);
    void *raw = header->raw;
    header->magic = 0;
    free(raw);
}

/* Lock held. Smallest cached block that fits without more than half waste. */
static void *take_cached(size_t size)
{
    int best = -1;
    size_t limit = size + (size >> 1);
    int i;
    void *user;

    for (i = 0; i < cache.count; i++) {
        size_t capacity = cache.slots[i].capacity;
        if (capacity >= size && capacity <= limit
                && (best < 0 || capacity < cache.slots[best].capacity)) {
            best = i;
        }
    }
    if (best < 0) {
        return NULL;
    }
    user = cache.slots[best].user;
    cache.cached_bytes -= cache.slots[best].capacity;
    cache.count -= 1;
    cache.slots[best] = cache.slots[cache.count];
    return user;
}

static void *cached_or_null(size_t size)
{
    void *user;
    PyThread_acquire_lock(cache.lock, WAIT_LOCK);
    if (size < cache.min_block || cache.max_bytes == 0) {
        PyThread_release_lock(cache.lock);
        return NULL;
    }
    user = take_cached(size);
    if (user != NULL) {
        cache.hits += 1;
        cache.reused_bytes += size;
    } else {
        cache.misses += 1;
    }
    PyThread_release_lock(cache.lock);
    return user;
}

static void *atlas_malloc(void *ctx, size_t size)
{
    void *user = cached_or_null(size);
    (void)ctx;
    if (user != NULL) {
        return user;
    }
    return fresh_block(size, 0);
}

static void *atlas_calloc(void *ctx, size_t nelem, size_t elsize)
{
    size_t size;
    void *user;
    (void)ctx;
    if (elsize != 0 && nelem > SIZE_MAX / elsize) {
        return NULL;
    }
    size = nelem * elsize;
    user = cached_or_null(size);
    if (user != NULL) {
        memset(user, 0, size);
        return user;
    }
    return fresh_block(size, 1);
}

static void atlas_free(void *ctx, void *ptr, size_t size)
{
    block_header *header;
    size_t capacity;
    (void)ctx;
    (void)size;
    if (ptr == NULL) {
        return;
    }
    header = header_of(ptr);
    if (header->magic != MAGIC) {
        /* NumPy frees through the handler that allocated, so this cannot be
         * one of ours gone wrong; leaking is the only safe answer. */
        return;
    }
    capacity = header->capacity;
    PyThread_acquire_lock(cache.lock, WAIT_LOCK);
    if (capacity >= cache.min_block && cache.max_bytes != 0) {
        if (cache.count < cache.max_blocks
                && cache.cached_bytes + capacity <= cache.max_bytes) {
            cache.slots[cache.count].user = ptr;
            cache.slots[cache.count].capacity = capacity;
            cache.count += 1;
            cache.cached_bytes += capacity;
            cache.frees_cached += 1;
            PyThread_release_lock(cache.lock);
            return;
        }
        cache.frees_released += 1;
    }
    PyThread_release_lock(cache.lock);
    release_block(ptr);
}

static void *atlas_realloc(void *ctx, void *ptr, size_t new_size)
{
    block_header *header;
    void *moved;
    if (ptr == NULL) {
        return atlas_malloc(ctx, new_size);
    }
    header = header_of(ptr);
    if (header->magic != MAGIC) {
        return NULL;
    }
    if (new_size <= header->capacity) {
        return ptr;
    }
    moved = atlas_malloc(ctx, new_size);
    if (moved == NULL) {
        return NULL;
    }
    memcpy(moved, ptr, header->capacity);
    atlas_free(ctx, ptr, header->capacity);
    return moved;
}

static PyDataMem_Handler handler = {
    "atlas_alloc_cache",
    1,
    {
        NULL,
        atlas_malloc,
        atlas_calloc,
        atlas_realloc,
        atlas_free,
    },
};

static void trim_locked(void)
{
    int i;
    for (i = 0; i < cache.count; i++) {
        release_block(cache.slots[i].user);
    }
    cache.count = 0;
    cache.cached_bytes = 0;
    cache.trims += 1;
}

static PyObject *py_configure(PyObject *self, PyObject *args, PyObject *kwargs)
{
    static char *keywords[] = {"max_bytes", "max_blocks", "min_block", NULL};
    unsigned long long max_bytes = (unsigned long long)cache.max_bytes;
    int max_blocks = cache.max_blocks;
    unsigned long long min_block = (unsigned long long)cache.min_block;
    (void)self;
    if (!PyArg_ParseTupleAndKeywords(args, kwargs, "|KiK", keywords,
                                     &max_bytes, &max_blocks, &min_block)) {
        return NULL;
    }
    if (max_blocks < 0 || max_blocks > MAX_SLOTS) {
        PyErr_Format(PyExc_ValueError, "max_blocks must be between 0 and %d",
                     MAX_SLOTS);
        return NULL;
    }
    PyThread_acquire_lock(cache.lock, WAIT_LOCK);
    trim_locked();
    cache.max_bytes = (size_t)max_bytes;
    cache.max_blocks = max_blocks;
    cache.min_block = (size_t)min_block;
    PyThread_release_lock(cache.lock);
    Py_RETURN_NONE;
}

static PyObject *py_install(PyObject *self, PyObject *args, PyObject *kwargs)
{
    PyObject *capsule;
    PyObject *previous;
    PyObject *configured;
    (void)self;
    configured = py_configure(self, args, kwargs);
    if (configured == NULL) {
        return NULL;
    }
    Py_DECREF(configured);
    capsule = PyCapsule_New(&handler, "mem_handler", NULL);
    if (capsule == NULL) {
        return NULL;
    }
    previous = PyDataMem_SetHandler(capsule);
    Py_DECREF(capsule);
    if (previous == NULL) {
        return NULL;
    }
    return previous;
}

static PyObject *py_restore(PyObject *self, PyObject *capsule)
{
    PyObject *previous;
    (void)self;
    if (!PyCapsule_IsValid(capsule, "mem_handler")) {
        PyErr_SetString(PyExc_ValueError, "expected a NumPy memory handler");
        return NULL;
    }
    previous = PyDataMem_SetHandler(capsule);
    if (previous == NULL) return NULL;
    Py_DECREF(previous);
    Py_RETURN_NONE;
}

static PyObject *py_uninstall(PyObject *self, PyObject *args)
{
    PyObject *previous;
    (void)self;
    (void)args;
    previous = PyDataMem_SetHandler(NULL);
    if (previous == NULL) {
        return NULL;
    }
    Py_DECREF(previous);
    PyThread_acquire_lock(cache.lock, WAIT_LOCK);
    trim_locked();
    PyThread_release_lock(cache.lock);
    Py_RETURN_NONE;
}

static PyObject *py_trim(PyObject *self, PyObject *args)
{
    (void)self;
    (void)args;
    PyThread_acquire_lock(cache.lock, WAIT_LOCK);
    trim_locked();
    PyThread_release_lock(cache.lock);
    Py_RETURN_NONE;
}

static PyObject *py_active(PyObject *self, PyObject *args)
{
    PyObject *current;
    void *pointer;
    (void)self;
    (void)args;
    current = PyDataMem_GetHandler();
    if (current == NULL) {
        return NULL;
    }
    pointer = PyCapsule_GetPointer(current, "mem_handler");
    Py_DECREF(current);
    if (pointer == NULL) {
        PyErr_Clear();
        Py_RETURN_FALSE;
    }
    if (pointer == (void *)&handler) {
        Py_RETURN_TRUE;
    }
    Py_RETURN_FALSE;
}

static PyObject *py_stats(PyObject *self, PyObject *args)
{
    PyObject *result;
    (void)self;
    (void)args;
    PyThread_acquire_lock(cache.lock, WAIT_LOCK);
    result = Py_BuildValue(
        "{s:K,s:K,s:K,s:K,s:K,s:K,s:i,s:K,s:K,s:i,s:K}",
        "hits", cache.hits,
        "misses", cache.misses,
        "frees_cached", cache.frees_cached,
        "frees_released", cache.frees_released,
        "reused_bytes", cache.reused_bytes,
        "trims", cache.trims,
        "cached_blocks", cache.count,
        "cached_bytes", (unsigned long long)cache.cached_bytes,
        "max_bytes", (unsigned long long)cache.max_bytes,
        "max_blocks", cache.max_blocks,
        "min_block", (unsigned long long)cache.min_block);
    PyThread_release_lock(cache.lock);
    return result;
}

static PyMethodDef methods[] = {
    {"install", (PyCFunction)(void (*)(void))py_install,
     METH_VARARGS | METH_KEYWORDS,
     "install(max_bytes=..., max_blocks=..., min_block=...): route NumPy's "
     "data allocations through the caching allocator."},
    {"restore", py_restore, METH_O, "Restore the handler returned by install."},
    {"uninstall", py_uninstall, METH_NOARGS,
     "Restore NumPy's default allocator and empty the cache."},
    {"configure", (PyCFunction)(void (*)(void))py_configure,
     METH_VARARGS | METH_KEYWORDS,
     "Change the cache limits; the cache is emptied first."},
    {"trim", py_trim, METH_NOARGS, "Free every cached block now."},
    {"active", py_active, METH_NOARGS,
     "Whether NumPy currently allocates through this handler."},
    {"stats", py_stats, METH_NOARGS, "Counters and current cache size."},
    {NULL, NULL, 0, NULL},
};

static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT,
    "atlas_alloc",
    "A NumPy data allocator that keeps large freed buffers for reuse.",
    -1,
    methods,
    NULL, NULL, NULL, NULL,
};

PyMODINIT_FUNC PyInit_atlas_alloc(void)
{
    import_array();
    if (cache.lock == NULL) {
        cache.lock = PyThread_allocate_lock();
        if (cache.lock == NULL) {
            PyErr_SetString(PyExc_RuntimeError, "could not allocate the cache lock");
            return NULL;
        }
        cache.max_blocks = 48;
        cache.min_block = (size_t)1 << 20;
        cache.max_bytes = 0;
    }
    return PyModule_Create(&module);
}

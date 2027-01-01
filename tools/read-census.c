/* read-census.c: counts a process's reads of pack indexes and packs, for
 * tools/serve-many-test.py (den#620). Loaded ahead of the C library (LD_PRELOAD
 * on Linux, DYLD_INSERT_LIBRARIES with an interpose table on macOS) into an
 * unchanged den. When the process ends, one line goes to the file named by
 * DEN_READ_LOG: "index CALLS BYTES pack CALLS BYTES". A file's kind is its
 * name's ending. A program the library never reached writes no line, so its
 * census cannot pass for one of no reads. Own code; no implementation's
 * source. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <limits.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>

static atomic_long calls[2], bytes[2];
static atomic_int told;

static int kind_of(int fd) {
    char path[PATH_MAX + 1] = "";
#if defined(__APPLE__)
    if (fcntl(fd, F_GETPATH, path) < 0) return -1;
#else
    char link[64];
    snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
    if (readlink(link, path, PATH_MAX) < 0) return -1;
#endif
    size_t n = strlen(path);
    if (n > 4 && strcmp(path + n - 4, ".idx") == 0) return 0;
    if (n > 5 && strcmp(path + n - 5, ".pack") == 0) return 1;
    return -1;
}

static void count(int fd, ssize_t got) {
    int kind = kind_of(fd);
    if (kind < 0) return;
    atomic_fetch_add(&calls[kind], 1);
    if (got > 0) atomic_fetch_add(&bytes[kind], (long)got);
}

static void tell(void) {
    const char *log = getenv("DEN_READ_LOG");
    if (!log || atomic_exchange(&told, 1)) return;
    char text[200];
    int n = snprintf(text, sizeof text, "index %ld %ld pack %ld %ld\n", atomic_load(&calls[0]),
                     atomic_load(&bytes[0]), atomic_load(&calls[1]), atomic_load(&bytes[1]));
    int out = open(log, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0644);
    if (out < 0) return;
    ssize_t ignored = write(out, text, (size_t)n);
    (void)ignored;
    close(out);
}

__attribute__((destructor)) static void last(void) {
    tell();
}

#if defined(__APPLE__)
static ssize_t census_read(int fd, void *to, size_t n) {
    ssize_t got = read(fd, to, n);
    count(fd, got);
    return got;
}

static ssize_t census_pread(int fd, void *to, size_t n, off_t at) {
    ssize_t got = pread(fd, to, n, at);
    count(fd, got);
    return got;
}

static void census_exit(int status) {
    tell();
    _exit(status);
}

#define INTERPOSE(mine, theirs)                                              \
    __attribute__((used)) static struct {                                   \
        const void *replacement, *replaced;                                 \
    } interpose_##theirs __attribute__((section("__DATA,__interpose"))) = { \
        (const void *)(unsigned long)&mine, (const void *)(unsigned long)&theirs}
INTERPOSE(census_read, read);
INTERPOSE(census_pread, pread);
INTERPOSE(census_exit, _exit);
#else
#include <dlfcn.h>

ssize_t read(int fd, void *to, size_t n) {
    static ssize_t (*next)(int, void *, size_t);
    if (!next) next = (ssize_t(*)(int, void *, size_t))dlsym(RTLD_NEXT, "read");
    ssize_t got = next(fd, to, n);
    count(fd, got);
    return got;
}

ssize_t pread(int fd, void *to, size_t n, off_t at) {
    static ssize_t (*next)(int, void *, size_t, off_t);
    if (!next) next = (ssize_t(*)(int, void *, size_t, off_t))dlsym(RTLD_NEXT, "pread");
    ssize_t got = next(fd, to, n, at);
    count(fd, got);
    return got;
}

ssize_t pread64(int fd, void *to, size_t n, off64_t at) {
    static ssize_t (*next)(int, void *, size_t, off64_t);
    if (!next) next = (ssize_t(*)(int, void *, size_t, off64_t))dlsym(RTLD_NEXT, "pread64");
    ssize_t got = next(fd, to, n, at);
    count(fd, got);
    return got;
}

void _exit(int status) {
    static void (*next)(int);
    tell();
    if (!next) next = (void (*)(int))dlsym(RTLD_NEXT, "_exit");
    next(status);
    __builtin_unreachable();
}
#endif

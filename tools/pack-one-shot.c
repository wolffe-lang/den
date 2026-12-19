/* Linux fixture only: label successful libc opens in the probe's marker stream.
 * No file contents or paths outside the generated pack directory are logged. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static __thread unsigned depth;

static void record_open(const char *path) {
    const char *name = strstr(path, ".git/objects/pack/pack-");
    if (!name) return;
    name += strlen(".git/objects/pack/");
    if (strchr(name, '/')) return;
    const char *suffix = strrchr(name, '.');
    if (!suffix || (strcmp(suffix, ".pack") && strcmp(suffix, ".idx"))) return;
    char line[100];
    int n = snprintf(line, sizeof line, "open %s\n", name);
    if (n < 1 || n >= (int)sizeof line || write(2, line, n) != n) _exit(87);
}

__attribute__((constructor)) static void loaded(void) {
    if (write(2, "census\n", 7) != 7) _exit(87);
}

#define CALL(fn, ...) do {                                                     \
    int saved = errno;                                                         \
    ++depth;                                                                   \
    __typeof__(&fn) next = (__typeof__(&fn))dlsym(RTLD_NEXT, #fn);              \
    if (!next) _exit(86);                                                      \
    mode_t mode = 0;                                                           \
    if ((flags & O_CREAT) || (flags & O_TMPFILE) == O_TMPFILE) {                \
        va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); \
    }                                                                          \
    errno = saved;                                                             \
    int fd = next(__VA_ARGS__, flags, mode);                                    \
    saved = errno;                                                             \
    if (fd >= 0 && depth == 1) record_open(path);                               \
    --depth;                                                                   \
    errno = saved;                                                             \
    return fd;                                                                 \
} while (0)

int open(const char *path, int flags, ...) { CALL(open, path); }
int open64(const char *path, int flags, ...) { CALL(open64, path); }
int openat(int dir, const char *path, int flags, ...) { CALL(openat, dir, path); }
int openat64(int dir, const char *path, int flags, ...) { CALL(openat64, dir, path); }

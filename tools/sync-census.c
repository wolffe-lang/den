/* sync-census.c: an LD_PRELOAD census (Linux; on macOS a library loaded with
 * DYLD_INSERT_LIBRARIES, whose calls it interposes) of a process tree's sync calls, for
 * tools/wire-gaps-test.py's clone-syncs row and tools/prune-seam-test.py's
 * prune-syncs row (Linux). Each fsync, fdatasync, sync_file_range, syncfs, sync
 * and msync made through the C library appends one line, "CALL PATH", to the
 * file named by DEN_SYNC_LOG (PATH is the descriptor's /proc/self/fd target),
 * and each process the library loads into appends "load EXE", so a census of a
 * program the library never reached cannot pass for one with no syncs. With
 * DEN_SYNC_REMOVALS set as well, each unlink, unlinkat and rmdir appends its
 * call and the absolute path it names, in the same order, so a row can tell
 * which removals a sync followed. On macOS PATH comes from F_GETPATH and
 * fcntl's F_FULLFSYNC and F_BARRIERFSYNC count as syncs too (the C library's
 * fsync there leaves data in the drive's cache). Own code; no
 * implementation's source. */
#if defined(__APPLE__)
#include <fcntl.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

extern int fdatasync(int);

#define INTERPOSE(mine, theirs)                                              \
    __attribute__((used)) static struct {                                   \
        const void *replacement, *replaced;                                 \
    } interpose_##theirs __attribute__((section("__DATA,__interpose"))) = { \
        (const void *)(unsigned long)&mine, (const void *)(unsigned long)&theirs}

static void line(const char *call, const char *path) {
    const char *log = getenv("DEN_SYNC_LOG");
    if (!log) return;
    char text[4400];
    int n = snprintf(text, sizeof text, "%s %s\n", call, path);
    if (n < 0) return;
    if (n >= (int)sizeof text) n = sizeof text - 1;
    int out = open(log, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0644);
    if (out < 0) return;
    ssize_t ignored = write(out, text, (size_t)n);
    (void)ignored;
    close(out);
}

static void note(const char *call, int fd) {
    char path[PATH_MAX] = "";
    if (fcntl(fd, F_GETPATH, path) < 0) path[0] = 0;
    line(call, path);
}

static void named(const char *call, int dir, const char *name) {
    char base[PATH_MAX] = "", path[2 * PATH_MAX + 2];
    if (!getenv("DEN_SYNC_REMOVALS")) return;
    if (name[0] == '/') {
        line(call, name);
        return;
    }
    if (dir == AT_FDCWD) {
        if (!getcwd(base, sizeof base)) base[0] = 0;
    } else if (fcntl(dir, F_GETPATH, base) < 0) {
        base[0] = 0;
    }
    snprintf(path, sizeof path, "%s/%s", base, name);
    line(call, path);
}

__attribute__((constructor)) static void loaded(void) {
    char path[PATH_MAX];
    uint32_t n = sizeof path;
    if (_NSGetExecutablePath(path, &n) != 0) path[0] = 0;
    line("load", path);
}

static int census_fsync(int fd) { note("fsync", fd); return fsync(fd); }
static int census_fdatasync(int fd) { note("fdatasync", fd); return fdatasync(fd); }
static void census_sync(void) { line("sync", ""); sync(); }
static int census_fcntl(int fd, int cmd, ...) {
    va_list ap;
    va_start(ap, cmd);
    void *arg = va_arg(ap, void *);
    va_end(ap);
    if (cmd == F_FULLFSYNC) note("fsync", fd);
    if (cmd == F_BARRIERFSYNC) note("fdatasync", fd);
    return fcntl(fd, cmd, arg);
}
static int census_unlink(const char *path) { named("unlink", AT_FDCWD, path); return unlink(path); }
static int census_unlinkat(int dir, const char *path, int flags) {
    named((flags & AT_REMOVEDIR) ? "rmdir" : "unlink", dir, path);
    return unlinkat(dir, path, flags);
}
static int census_rmdir(const char *path) { named("rmdir", AT_FDCWD, path); return rmdir(path); }

INTERPOSE(census_fsync, fsync);
INTERPOSE(census_fdatasync, fdatasync);
INTERPOSE(census_sync, sync);
INTERPOSE(census_fcntl, fcntl);
INTERPOSE(census_unlink, unlink);
INTERPOSE(census_unlinkat, unlinkat);
INTERPOSE(census_rmdir, rmdir);
#else
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>

static void line(const char *call, const char *path) {
    const char *log = getenv("DEN_SYNC_LOG");
    if (!log) return;
    char text[4400];
    int n = snprintf(text, sizeof text, "%s %s\n", call, path);
    if (n < 0) return;
    if (n >= (int)sizeof text) n = sizeof text - 1;
    int out = open(log, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0644);
    if (out < 0) return;
    ssize_t ignored = write(out, text, (size_t)n);
    (void)ignored;
    close(out);
}

static void note(const char *call, int fd) {
    char link[64], path[4096];
    snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
    ssize_t n = readlink(link, path, sizeof path - 1);
    path[n < 0 ? 0 : n] = 0;
    line(call, path);
}

__attribute__((constructor)) static void loaded(void) {
    char path[4096];
    ssize_t n = readlink("/proc/self/exe", path, sizeof path - 1);
    path[n < 0 ? 0 : n] = 0;
    line("load", path);
}

#define REAL(type, name, params) \
    static type(*real) params;   \
    if (!real) real = (type(*) params)dlsym(RTLD_NEXT, name)

int fsync(int fd) {
    REAL(int, "fsync", (int));
    note("fsync", fd);
    return real(fd);
}

int fdatasync(int fd) {
    REAL(int, "fdatasync", (int));
    note("fdatasync", fd);
    return real(fd);
}

int sync_file_range(int fd, off_t offset, off_t count, unsigned int flags) {
    REAL(int, "sync_file_range", (int, off_t, off_t, unsigned int));
    note("sync_file_range", fd);
    return real(fd, offset, count, flags);
}

int syncfs(int fd) {
    REAL(int, "syncfs", (int));
    note("syncfs", fd);
    return real(fd);
}

void sync(void) {
    REAL(void, "sync", (void));
    line("sync", "");
    real();
}

int msync(void *addr, size_t length, int flags) {
    REAL(int, "msync", (void *, size_t, int));
    line("msync", "");
    return real(addr, length, flags);
}

/* The absolute path of NAME taken relative to the directory descriptor DIR
 * (AT_FDCWD for the working directory), as the call names it. */
static void named(const char *call, int dir, const char *name) {
    char base[4096], path[8200];
    if (!getenv("DEN_SYNC_REMOVALS")) return;
    if (name[0] == '/') {
        line(call, name);
        return;
    }
    if (dir == AT_FDCWD) {
        if (!getcwd(base, sizeof base)) base[0] = 0;
    } else {
        char link[64];
        snprintf(link, sizeof link, "/proc/self/fd/%d", dir);
        ssize_t n = readlink(link, base, sizeof base - 1);
        base[n < 0 ? 0 : n] = 0;
    }
    snprintf(path, sizeof path, "%s/%s", base, name);
    line(call, path);
}

int unlink(const char *path) {
    REAL(int, "unlink", (const char *));
    named("unlink", AT_FDCWD, path);
    return real(path);
}

int unlinkat(int dir, const char *path, int flags) {
    REAL(int, "unlinkat", (int, const char *, int));
    named((flags & AT_REMOVEDIR) ? "rmdir" : "unlink", dir, path);
    return real(dir, path, flags);
}

int rmdir(const char *path) {
    REAL(int, "rmdir", (const char *));
    named("rmdir", AT_FDCWD, path);
    return real(path);
}
#endif

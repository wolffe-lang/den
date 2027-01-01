/* Log the first successful read of each opened loose object. The fixture
 * supplies a private log descriptor and makes HEAD's trees loose. Merely
 * testing that an object exists, e.g. for write-tree, does not count. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#ifndef __APPLE__
#include <dlfcn.h>
#endif

static int output = -1;
static char work[PATH_MAX];
__attribute__((constructor)) static void loaded(void) {
    const char *s = getenv("DEN_READ_FD");
    if (s) {
        output = atoi(s);
        if (getenv("DEN_READ_WORK") && !getcwd(work, sizeof work)) _exit(96);
        if (write(output, "loaded\n", 7) != 7) _exit(97);
    }
}

/* from is where the n bytes were read: a file's first read is the one at 0. */
static void first_read(int fd, ssize_t n, off_t from) {
    if (output < 0 || n <= 0 || from != 0) return;
    char path[PATH_MAX];
#ifdef __APPLE__
    if (fcntl(fd, F_GETPATH, path) < 0) return;
#else
    char link[64];
    snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
    ssize_t length = readlink(link, path, sizeof path - 1);
    if (length < 0) return;
    path[length] = 0;
#endif
    if (work[0]) {
        size_t len = strlen(work);
        if (strncmp(path, work, len) || path[len] != '/') return;
        const char *file = path + len + 1;
        if (!strcmp(file, ".git/index")) {
            /* Only the disposable unknown-time fixture supplies this marker.
             * The command has its index.lock and the index open. Hide the
             * name so its later lstat has no time; the fd still sees the
             * very same bytes. No fault injection in the command. */
            if (access(".git/observe-missing-time", F_OK) == 0) {
                if (access(".git/index.lock", F_OK) != 0 ||
                    rename(".git/index", ".git/held-by-census") ||
                    write(output, "unknown\n", 8) != 8) _exit(95);
            }
            return;
        }
        if (!strncmp(file, ".git/", 5)) return;
        size_t size = strlen(file);
        if (write(output, file, size) != (ssize_t)size || write(output, "\n", 1) != 1) _exit(98);
        return;
    }
    const char *name = strstr(path, "/.git/objects/");
    if (!name) return;
    name += strlen("/.git/objects/");
    if (strlen(name) != 41 || name[2] != '/') return;
    char line[41];
    memcpy(line, name, 2);
    memcpy(line + 2, name + 3, 38);
    line[40] = '\n';
    if (write(output, line, sizeof line) != sizeof line) _exit(98);
}

#ifdef __APPLE__
static ssize_t census(int fd, void *buf, size_t size) {
    ssize_t n = read(fd, buf, size);
#else
ssize_t read(int fd, void *buf, size_t size) {
    static ssize_t (*next)(int, void *, size_t);
    if (!next) next = dlsym(RTLD_NEXT, "read");
    ssize_t n = next(fd, buf, size);
#endif
    int saved = errno;
    first_read(fd, n, n > 0 ? lseek(fd, 0, SEEK_CUR) - n : -1);
    errno = saved;
    return n;
}

/* A read at a place of its own (pread) leaves the file's offset alone. */
#ifdef __APPLE__
static ssize_t census_at(int fd, void *buf, size_t size, off_t from) {
    ssize_t n = pread(fd, buf, size, from);
#else
static ssize_t census_at(const char *name, int fd, void *buf, size_t size, off_t from) {
    ssize_t (*next)(int, void *, size_t, off_t) = dlsym(RTLD_NEXT, name);
    ssize_t n = next(fd, buf, size, from);
#endif
    int saved = errno;
    first_read(fd, n, from);
    errno = saved;
    return n;
}
#ifdef __APPLE__
__attribute__((used)) static struct { const void *new_fn, *old_fn; }
    hooks[] __attribute__((section("__DATA,__interpose"))) = {{(void *)census, (void *)read},
                                                            {(void *)census_at, (void *)pread}};
#else
ssize_t pread(int fd, void *buf, size_t size, off_t from) { return census_at("pread", fd, buf, size, from); }
ssize_t pread64(int fd, void *buf, size_t size, off_t from) { return census_at("pread64", fd, buf, size, from); }
#endif

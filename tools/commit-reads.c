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
__attribute__((constructor)) static void loaded(void) {
    const char *s = getenv("DEN_READ_FD");
    if (s) {
        output = atoi(s);
        if (write(output, "loaded\n", 7) != 7) _exit(97);
    }
}

static void first_read(int fd, ssize_t n) {
    if (output < 0 || n <= 0 || lseek(fd, 0, SEEK_CUR) != n) return;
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
    first_read(fd, n);
    errno = saved;
    return n;
}
#ifdef __APPLE__
__attribute__((used)) static struct { const void *new_fn, *old_fn; }
    hook __attribute__((section("__DATA,__interpose"))) = {(void *)census, (void *)read};
#endif

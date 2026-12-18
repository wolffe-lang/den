/* publish-order.c: an LD_PRELOAD event log (Linux only) for
 * tools/durable-order-test.py. It records, in call order, the calls a row
 * needs to judge publication order: each sync, each open with write intent,
 * each rename, link, unlink, rmdir and mkdir, and each write to standard
 * output. In the shape of tools/sync-census.c; own code, no implementation's
 * source.
 *
 * Every line goes to the file named by DEN_ORDER_LOG, through raw system
 * calls (so logging never re-enters these wrappers), and starts with the
 * caller's process id:
 *   PID load EXE
 *   PID sync PATH rc=N          after fsync, fdatasync, sync_file_range or
 *                               syncfs returns (PATH: the descriptor's
 *                               /proc/self/fd target)
 *   PID sync-fail PATH          a sync refused by DEN_ORDER_FAIL, not made
 *   PID open PATH FLAGS         before an open with write intent; FLAGS is a
 *                               '+'-joined subset of write,creat,excl,trunc,
 *                               append
 *   PID rename FROM TO          before the call
 *   PID link FROM TO            before the call
 *   PID unlink PATH / rmdir PATH / mkdir PATH   before the call
 *   PID stdout N                before a write or writev of N bytes to fd 1
 *   PID hold PATH / release PATH   see DEN_ORDER_HOLD_LINK below
 * Paths are absolute: a relative name is joined to the working directory or
 * to its directory descriptor's target.
 *
 * DEN_ORDER_FAIL=PATH: a sync whose descriptor names exactly PATH is not made;
 * it returns -1 with errno EIO.
 *
 * DEN_ORDER_HOLD_LINK=PART: after the first successful link whose new name
 * contains PART and is not a temporary (no "/tmp_" in it), the process
 * writes that name to the file DEN_ORDER_HOLD_NOTE and then blocks until it
 * reads one byte from the FIFO DEN_ORDER_HOLD_GO. This holds a writer between
 * linking an object and syncing its directory, as another process may find
 * it. */
#undef _FORTIFY_SOURCE
#define _GNU_SOURCE
#if !defined(__linux__)
#error "publish-order.c is Linux only"
#endif
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <sys/uio.h>
#include <unistd.h>

static long raw_open(const char *path, int flags, int mode) {
    return syscall(SYS_openat, AT_FDCWD, path, flags, mode);
}

static void raw_write_all(int fd, const char *text, size_t n) {
    while (n > 0) {
        long w = syscall(SYS_write, fd, text, n);
        if (w <= 0) return;
        text += w;
        n -= (size_t)w;
    }
}

static void line(const char *text) {
    const char *log = getenv("DEN_ORDER_LOG");
    if (!log) return;
    int saved = errno;
    long fd = raw_open(log, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0644);
    if (fd >= 0) {
        raw_write_all((int)fd, text, strlen(text));
        syscall(SYS_close, fd);
    }
    errno = saved;
}

static void event(const char *call, const char *a, const char *b) {
    char text[8400];
    int n;
    if (b)
        n = snprintf(text, sizeof text, "%ld %s %s %s\n", (long)getpid(), call, a, b);
    else
        n = snprintf(text, sizeof text, "%ld %s %s\n", (long)getpid(), call, a);
    if (n < 0) return;
    if (n >= (int)sizeof text) {
        text[sizeof text - 2] = '\n';
        text[sizeof text - 1] = 0;
    }
    line(text);
}

static void fd_path(int fd, char *out, size_t size) {
    char link[64];
    snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
    ssize_t n = readlink(link, out, size - 1);
    out[n < 0 ? 0 : n] = 0;
}

/* The absolute path NAME names relative to DIR (AT_FDCWD: the working
 * directory). */
static void absolute(int dir, const char *name, char *out, size_t size) {
    char base[4096];
    if (!name) name = "";
    if (name[0] == '/') {
        snprintf(out, size, "%s", name);
        return;
    }
    if (dir == AT_FDCWD) {
        if (!getcwd(base, sizeof base)) base[0] = 0;
    } else {
        fd_path(dir, base, sizeof base);
    }
    snprintf(out, size, "%s/%s", base, name);
}

__attribute__((constructor)) static void loaded(void) {
    char path[4096];
    ssize_t n = readlink("/proc/self/exe", path, sizeof path - 1);
    path[n < 0 ? 0 : n] = 0;
    event("load", path, NULL);
}

#define REAL(type, name, params) \
    static type(*real) params;   \
    if (!real) real = (type(*) params)dlsym(RTLD_NEXT, name)

/* ---- syncs ---- */

static int refused(int fd, char *path, size_t size) {
    fd_path(fd, path, size);
    const char *fail = getenv("DEN_ORDER_FAIL");
    if (fail && strcmp(fail, path) == 0) {
        event("sync-fail", path, NULL);
        errno = EIO;
        return 1;
    }
    return 0;
}

static int synced(const char *path, int rc) {
    char status[32];
    int saved = errno;
    snprintf(status, sizeof status, "rc=%d", rc);
    event("sync", path, status);
    errno = saved;
    return rc;
}

int fsync(int fd) {
    REAL(int, "fsync", (int));
    char path[4096];
    if (refused(fd, path, sizeof path)) return -1;
    return synced(path, real(fd));
}

int fdatasync(int fd) {
    REAL(int, "fdatasync", (int));
    char path[4096];
    if (refused(fd, path, sizeof path)) return -1;
    return synced(path, real(fd));
}

int sync_file_range(int fd, off_t offset, off_t count, unsigned int flags) {
    REAL(int, "sync_file_range", (int, off_t, off_t, unsigned int));
    char path[4096];
    if (refused(fd, path, sizeof path)) return -1;
    return synced(path, real(fd, offset, count, flags));
}

int syncfs(int fd) {
    REAL(int, "syncfs", (int));
    char path[4096];
    if (refused(fd, path, sizeof path)) return -1;
    return synced(path, real(fd));
}

/* ---- opens with write intent ---- */

static void opened(int dir, const char *name, int flags) {
    int access = flags & O_ACCMODE;
    if (access == O_RDONLY && !(flags & (O_CREAT | O_TRUNC | O_APPEND))) return;
    char path[8200], words[64] = "";
    absolute(dir, name, path, sizeof path);
    if (access != O_RDONLY) strcat(words, "+write");
    if (flags & O_CREAT) strcat(words, "+creat");
    if (flags & O_EXCL) strcat(words, "+excl");
    if (flags & O_TRUNC) strcat(words, "+trunc");
    if (flags & O_APPEND) strcat(words, "+append");
    event("open", path, words[0] ? words + 1 : "none");
}

static int wants_mode(int flags) {
#ifdef O_TMPFILE
    if ((flags & O_TMPFILE) == O_TMPFILE) return 1;
#endif
    return (flags & O_CREAT) != 0;
}

int open(const char *path, int flags, ...) {
    REAL(int, "open", (const char *, int, ...));
    int mode = 0;
    if (wants_mode(flags)) {
        va_list ap;
        va_start(ap, flags);
        mode = va_arg(ap, int);
        va_end(ap);
    }
    opened(AT_FDCWD, path, flags);
    return real(path, flags, mode);
}

int open64(const char *path, int flags, ...) {
    REAL(int, "open64", (const char *, int, ...));
    int mode = 0;
    if (wants_mode(flags)) {
        va_list ap;
        va_start(ap, flags);
        mode = va_arg(ap, int);
        va_end(ap);
    }
    opened(AT_FDCWD, path, flags);
    return real(path, flags, mode);
}

int openat(int dir, const char *path, int flags, ...) {
    REAL(int, "openat", (int, const char *, int, ...));
    int mode = 0;
    if (wants_mode(flags)) {
        va_list ap;
        va_start(ap, flags);
        mode = va_arg(ap, int);
        va_end(ap);
    }
    opened(dir, path, flags);
    return real(dir, path, flags, mode);
}

int openat64(int dir, const char *path, int flags, ...) {
    REAL(int, "openat64", (int, const char *, int, ...));
    int mode = 0;
    if (wants_mode(flags)) {
        va_list ap;
        va_start(ap, flags);
        mode = va_arg(ap, int);
        va_end(ap);
    }
    opened(dir, path, flags);
    return real(dir, path, flags, mode);
}

int creat(const char *path, mode_t mode) {
    REAL(int, "creat", (const char *, mode_t));
    opened(AT_FDCWD, path, O_WRONLY | O_CREAT | O_TRUNC);
    return real(path, mode);
}

int creat64(const char *path, mode_t mode) {
    REAL(int, "creat64", (const char *, mode_t));
    opened(AT_FDCWD, path, O_WRONLY | O_CREAT | O_TRUNC);
    return real(path, mode);
}

/* The C library's checked forms, which a fortified caller reaches instead. */
int __open_2(const char *path, int flags) {
    REAL(int, "__open_2", (const char *, int));
    opened(AT_FDCWD, path, flags);
    return real(path, flags);
}

int __open64_2(const char *path, int flags) {
    REAL(int, "__open64_2", (const char *, int));
    opened(AT_FDCWD, path, flags);
    return real(path, flags);
}

int __openat_2(int dir, const char *path, int flags) {
    REAL(int, "__openat_2", (int, const char *, int));
    opened(dir, path, flags);
    return real(dir, path, flags);
}

int __openat64_2(int dir, const char *path, int flags) {
    REAL(int, "__openat64_2", (int, const char *, int));
    opened(dir, path, flags);
    return real(dir, path, flags);
}

/* ---- names ---- */

static void pair(const char *call, int from_dir, const char *from, int to_dir, const char *to) {
    char a[8200], b[8200];
    absolute(from_dir, from, a, sizeof a);
    absolute(to_dir, to, b, sizeof b);
    event(call, a, b);
}

static void single(const char *call, int dir, const char *name) {
    char a[8200];
    absolute(dir, name, a, sizeof a);
    event(call, a, NULL);
}

int rename(const char *from, const char *to) {
    REAL(int, "rename", (const char *, const char *));
    pair("rename", AT_FDCWD, from, AT_FDCWD, to);
    return real(from, to);
}

int renameat(int from_dir, const char *from, int to_dir, const char *to) {
    REAL(int, "renameat", (int, const char *, int, const char *));
    pair("rename", from_dir, from, to_dir, to);
    return real(from_dir, from, to_dir, to);
}

int renameat2(int from_dir, const char *from, int to_dir, const char *to, unsigned int flags) {
    REAL(int, "renameat2", (int, const char *, int, const char *, unsigned int));
    pair("rename", from_dir, from, to_dir, to);
    return real(from_dir, from, to_dir, to, flags);
}

static int held;

static void hold(const char *to) {
    const char *part = getenv("DEN_ORDER_HOLD_LINK");
    const char *note = getenv("DEN_ORDER_HOLD_NOTE");
    const char *go = getenv("DEN_ORDER_HOLD_GO");
    if (held || !part || !note || !go) return;
    if (!strstr(to, part) || strstr(to, "/tmp_")) return;
    held = 1;
    int saved = errno;
    event("hold", to, NULL);
    long fd = raw_open(note, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd >= 0) {
        raw_write_all((int)fd, to, strlen(to));
        raw_write_all((int)fd, "\n", 1);
        syscall(SYS_close, fd);
    }
    long in = raw_open(go, O_RDONLY | O_CLOEXEC, 0);
    if (in >= 0) {
        char byte;
        syscall(SYS_read, in, &byte, 1);
        syscall(SYS_close, in);
    }
    event("release", to, NULL);
    errno = saved;
}

int link(const char *from, const char *to) {
    REAL(int, "link", (const char *, const char *));
    char b[8200];
    pair("link", AT_FDCWD, from, AT_FDCWD, to);
    int rc = real(from, to);
    if (rc == 0) {
        absolute(AT_FDCWD, to, b, sizeof b);
        hold(b);
    }
    return rc;
}

int linkat(int from_dir, const char *from, int to_dir, const char *to, int flags) {
    REAL(int, "linkat", (int, const char *, int, const char *, int));
    char b[8200];
    pair("link", from_dir, from, to_dir, to);
    int rc = real(from_dir, from, to_dir, to, flags);
    if (rc == 0) {
        absolute(to_dir, to, b, sizeof b);
        hold(b);
    }
    return rc;
}

int unlink(const char *path) {
    REAL(int, "unlink", (const char *));
    single("unlink", AT_FDCWD, path);
    return real(path);
}

int unlinkat(int dir, const char *path, int flags) {
    REAL(int, "unlinkat", (int, const char *, int));
    single((flags & AT_REMOVEDIR) ? "rmdir" : "unlink", dir, path);
    return real(dir, path, flags);
}

int rmdir(const char *path) {
    REAL(int, "rmdir", (const char *));
    single("rmdir", AT_FDCWD, path);
    return real(path);
}

int mkdir(const char *path, mode_t mode) {
    REAL(int, "mkdir", (const char *, mode_t));
    single("mkdir", AT_FDCWD, path);
    return real(path, mode);
}

int mkdirat(int dir, const char *path, mode_t mode) {
    REAL(int, "mkdirat", (int, const char *, mode_t));
    single("mkdir", dir, path);
    return real(dir, path, mode);
}

/* ---- standard output, a command's acknowledgement ---- */

static void out(size_t n) {
    char count[32];
    snprintf(count, sizeof count, "%zu", n);
    event("stdout", count, NULL);
}

ssize_t write(int fd, const void *data, size_t n) {
    REAL(ssize_t, "write", (int, const void *, size_t));
    if (fd == 1) out(n);
    return real(fd, data, n);
}

ssize_t writev(int fd, const struct iovec *iov, int count) {
    REAL(ssize_t, "writev", (int, const struct iovec *, int));
    if (fd == 1) {
        size_t n = 0;
        for (int i = 0; i < count; i++) n += iov[i].iov_len;
        out(n);
    }
    return real(fd, iov, count);
}

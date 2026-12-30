/* status-window.c: what a status holds while it works, read from outside
 * (den#540). Preloaded (ld.so(8), LD_PRELOAD) into an unchanged den, it stands
 * before the C library's allocator, which every region chunk and every large
 * list of a wolf program comes from, and keeps the bytes that are live.
 *
 * The window is the status itself. It opens at the first realpath(3): den
 * resolves the directory it was started in before it looks for a repository. It
 * closes at the first write to standard output, when the result is made. The
 * loader, the shared libraries and the program's own start lie before it.
 *
 * When it closes, one line goes to the file STATUS_WINDOW_REPORT names:
 *   before=B peak=P held=H large=N start_faults=S window_faults=W
 * before: bytes live as it opens. peak and held: the most live inside it, and
 * those live as it closes, both less B. large: the most blocks of 64 KiB or
 * more live at once inside it, less those from before. The faults are the
 * process's minor ones up to the opening, and from there to the close.
 *
 * A block counts as malloc_usable_size(3) gives it. Linux and glibc. Own code;
 * no implementation's source. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <malloc.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <unistd.h>

#define LARGE 65536

extern void *__libc_malloc(size_t);
extern void *__libc_calloc(size_t, size_t);
extern void *__libc_realloc(void *, size_t);
extern void *__libc_memalign(size_t, size_t);
extern void __libc_free(void *);

static atomic_long live, most, large, most_large;
static atomic_int state; /* 0 before the window, 1 inside, 2 after */
static long before, before_large, start_faults;

static void raise_to(atomic_long *top, long now) {
    long seen = atomic_load(top);
    while (now > seen && !atomic_compare_exchange_weak(top, &seen, now)) { }
}

static void change(long bytes, long blocks) {
    long now = atomic_fetch_add(&live, bytes) + bytes, count = atomic_fetch_add(&large, blocks) + blocks;
    if (atomic_load(&state) != 1) return;
    raise_to(&most, now);
    raise_to(&most_large, count);
}

static void *took(void *p) {
    long n = p ? (long)malloc_usable_size(p) : 0;
    if (p) change(n, n >= LARGE);
    return p;
}

static void gave(void *p) {
    long n = p ? (long)malloc_usable_size(p) : 0;
    if (p) change(-n, -(n >= LARGE));
}

void *malloc(size_t n) { return took(__libc_malloc(n)); }
void *calloc(size_t n, size_t size) { return took(__libc_calloc(n, size)); }
void *memalign(size_t align, size_t n) { return took(__libc_memalign(align, n)); }
void *aligned_alloc(size_t align, size_t n) { return took(__libc_memalign(align, n)); }
void free(void *p) {
    gave(p);
    __libc_free(p);
}

/* The old block and the new one are not both counted: glibc may hold both for a
 * moment, or neither, as it likes. */
void *realloc(void *p, size_t n) {
    long old = p ? (long)malloc_usable_size(p) : 0;
    void *q = __libc_realloc(p, n);
    if (q || n == 0) {
        long now = q ? (long)malloc_usable_size(q) : 0;
        change(now - old, (now >= LARGE) - (old >= LARGE));
    }
    return q;
}

int posix_memalign(void **out, size_t align, size_t n) {
    void *p = __libc_memalign(align, n);
    if (!p) return ENOMEM;
    *out = took(p);
    return 0;
}

static long faults(void) {
    struct rusage use;
    return getrusage(RUSAGE_SELF, &use) ? -1 : use.ru_minflt;
}

static void opens(void) {
    int was = 0;
    long now = faults();
    if (!atomic_compare_exchange_strong(&state, &was, 1)) return;
    start_faults = now;
    before = atomic_load(&live);
    before_large = atomic_load(&large);
    raise_to(&most, before);
    raise_to(&most_large, before_large);
}

static void closes(int fd) {
    int was = 1;
    long now = faults();
    if (fd != 1 || !atomic_compare_exchange_strong(&state, &was, 2)) return;
    const char *path = getenv("STATUS_WINDOW_REPORT");
    char line[256];
    int kept = errno, n = snprintf(line, sizeof line,
        "before=%ld peak=%ld held=%ld large=%ld start_faults=%ld window_faults=%ld\n",
        before, atomic_load(&most) - before, atomic_load(&live) - before,
        atomic_load(&most_large) - before_large, start_faults, now - start_faults);
    int out = path ? open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644) : -1;
    if (out >= 0) {
        syscall(SYS_write, out, line, (size_t)n);
        close(out);
    }
    errno = kept;
}

char *realpath(const char *restrict path, char *restrict out) {
    static char *(*real)(const char *, char *);
    if (!real) real = (char *(*)(const char *, char *))dlsym(RTLD_NEXT, "realpath");
    opens();
    return real(path, out);
}

ssize_t write(int fd, const void *data, size_t n) {
    static ssize_t (*real)(int, const void *, size_t);
    if (!real) real = (ssize_t (*)(int, const void *, size_t))dlsym(RTLD_NEXT, "write");
    closes(fd);
    return real(fd, data, n);
}

ssize_t writev(int fd, const struct iovec *data, int n) {
    static ssize_t (*real)(int, const struct iovec *, int);
    if (!real) real = (ssize_t (*)(int, const struct iovec *, int))dlsym(RTLD_NEXT, "writev");
    closes(fd);
    return real(fd, data, n);
}

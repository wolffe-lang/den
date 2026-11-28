/* minimal-parent.c: start a command from a process that holds almost no
 * memory, wait for it, and report its own resource use (den#114). A child's
 * peak resident set (ru_maxrss) starts at its parent's, so a command started
 * straight from the Python runner reads at least the runner's own peak;
 * started from this process, it reads its own.
 *
 * Usage: minimal-parent [--evict] [--timeout SECONDS] REPORT COMMAND [ARG...]
 * The command inherits stdin, stdout and stderr. REPORT receives one line,
 * "STATUS MAXRSS_KIB USER_S SYSTEM_S WALL_S"; STATUS is the exit status, or
 * minus the signal number. With --timeout, a sixth field is 1 only when this
 * parent killed its own unreaped child at the deadline. Existing callers keep
 * the five-field report.
 *
 * With --evict, the command's own file (COMMAND, or the first match on PATH
 * when it holds no slash) is evicted from the page cache before the command
 * starts: fdatasync, then posix_fadvise(POSIX_FADV_DONTNEED). A peak counts the
 * file pages the kernel maps in, and it maps more of a file the cache holds,
 * so one binary read up to 1.2 MiB apart by its cache state alone (den#192).
 * REPORT.state then receives "evicted PATH RESIDENT/PAGES", the file's pages
 * still resident after the eviction (mincore), or "unsupported PATH" on a host
 * without posix_fadvise, or what kept it from evicting; the command runs
 * either way. Own code; no implementation's source. */
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t expired;

static void alarm_ready(int sig) {
    (void)sig;
    expired = 1;
}

static void child_ready(int sig) {
    (void)sig;
}

/* The file execvp would run for command: itself when it holds a slash, else
 * the first executable match on PATH. */
static int command_file(const char *command, char *out, size_t size) {
    if (strchr(command, '/')) {
        if (strlen(command) >= size) return -1;
        strcpy(out, command);
        return 0;
    }
    const char *path = getenv("PATH");
    if (!path) path = "/usr/bin:/bin";
    while (*path) {
        const char *colon = strchr(path, ':');
        size_t length = colon ? (size_t)(colon - path) : strlen(path);
        int written = length ? snprintf(out, size, "%.*s/%s", (int)length, path, command)
                             : snprintf(out, size, "./%s", command);
        if (written > 0 && (size_t)written < size && access(out, X_OK) == 0) return 0;
        if (!colon) break;
        path = colon + 1;
    }
    return -1;
}

/* Evict the command's file and write one line to REPORT.state: "evicted PATH
 * RESIDENT/PAGES", or "unsupported PATH" on a host without posix_fadvise, or
 * "missing COMMAND", "unreadable PATH" or "failed PATH" when it cannot be
 * done. The command runs either way, as it would without --evict; only a
 * REPORT.state that cannot be written stops this parent. */
static int evict(const char *report, const char *command) {
    char file[4096], state[4096];
    if (snprintf(state, sizeof state, "%s.state", report) >= (int)sizeof state) return 73;
    FILE *out = fopen(state, "w");
    if (!out) return 73;
    if (command_file(command, file, sizeof file) < 0 || access(file, R_OK) != 0) {
        fprintf(out, "missing %s\n", command);
        return fclose(out) == 0 ? 0 : 74;
    }
#ifdef POSIX_FADV_DONTNEED
    int fd = open(file, O_RDONLY);
    struct stat st;
    if (fd < 0 || fstat(fd, &st) < 0) {
        if (fd >= 0) close(fd);
        fprintf(out, "unreadable %s\n", file);
        return fclose(out) == 0 ? 0 : 74;
    }
    fdatasync(fd);
    int done = posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED) == 0;
    long page = sysconf(_SC_PAGESIZE);
    size_t pages = st.st_size > 0 ? (size_t)((st.st_size + page - 1) / page) : 0, resident = 0;
    if (done && pages) {
        void *map = mmap(NULL, (size_t)st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
        unsigned char *vec = map == MAP_FAILED ? NULL : malloc(pages);
        if (vec && mincore(map, (size_t)st.st_size, (void *)vec) == 0) {
            for (size_t i = 0; i < pages; i++) resident += vec[i] & 1;
        } else {
            done = 0;
        }
        free(vec);
        if (map != MAP_FAILED) munmap(map, (size_t)st.st_size);
    }
    close(fd);
    if (done)
        fprintf(out, "evicted %s %zu/%zu\n", file, resident, pages);
    else
        fprintf(out, "failed %s\n", file);
#else
    fprintf(out, "unsupported %s\n", file);
#endif
    return fclose(out) == 0 ? 0 : 74;
}

int main(int argc, char **argv) {
    int first = 1, evicting = 0;
    double timeout = 0;
    if (argc > first && strcmp(argv[first], "--evict") == 0) {
        evicting = 1;
        first++;
    }
    if (argc > first && strcmp(argv[first], "--timeout") == 0) {
        if (argc < first + 4) return 64;
        char *end;
        errno = 0;
        timeout = strtod(argv[first + 1], &end);
        if (errno || *end || !isfinite(timeout) || timeout <= 0 || timeout > 86400)
            return 64;
        first += 2;
    }
    if (argc < first + 2) return 64;
    if (evicting) {
        int failed = evict(argv[first], argv[first + 1]);
        if (failed) return failed;
    }

    sigset_t oldmask, waitmask;
    struct itimerval timer = {0};
    if (timeout > 0) {
        struct sigaction action = {0};
        sigemptyset(&action.sa_mask);
        action.sa_handler = alarm_ready;
        if (sigaction(SIGALRM, &action, NULL) < 0) return 71;
        action.sa_handler = child_ready;
        if (sigaction(SIGCHLD, &action, NULL) < 0) return 71;
        sigset_t blocked;
        sigemptyset(&blocked);
        sigaddset(&blocked, SIGALRM);
        sigaddset(&blocked, SIGCHLD);
        if (sigprocmask(SIG_BLOCK, &blocked, &oldmask) < 0) return 71;
        waitmask = oldmask;
        sigdelset(&waitmask, SIGALRM);
        sigdelset(&waitmask, SIGCHLD);
        timer.it_value.tv_sec = (time_t)timeout;
        timer.it_value.tv_usec = (suseconds_t)((timeout - timer.it_value.tv_sec) * 1e6);
        if (!timer.it_value.tv_sec && !timer.it_value.tv_usec)
            timer.it_value.tv_usec = 1;
    }

    struct timespec start, end;
    clock_gettime(CLOCK_MONOTONIC, &start);
    pid_t pid = fork();
    if (pid < 0) return 71;
    if (pid == 0) {
        if (timeout > 0 && sigprocmask(SIG_SETMASK, &oldmask, NULL) < 0) _exit(71);
        execvp(argv[first + 1], argv + first + 1);
        _exit(127);
    }
    int status = 0, timed_out = 0;
    struct rusage usage;
    if (timeout > 0) {
        if (setitimer(ITIMER_REAL, &timer, NULL) < 0) {
            kill(pid, SIGKILL);
            while (wait4(pid, &status, 0, &usage) < 0 && errno == EINTR) {}
            return 71;
        }
        for (;;) {
            /* Both notifications stay blocked between checking and sleeping,
             * so a child exit or a deadline cannot be missed. Only wait4 reaps
             * this child; a deadline can never signal a reused pid. */
            pid_t result = wait4(pid, &status, WNOHANG, &usage);
            if (result == pid) break;
            if (result < 0) {
                if (errno == EINTR) continue;
                return 71;
            }
            if (expired && !timed_out) {
                if (kill(pid, SIGKILL) < 0 && errno != ESRCH) return 71;
                timed_out = 1;
            }
            sigsuspend(&waitmask);
        }
        struct itimerval off = {0};
        if (setitimer(ITIMER_REAL, &off, NULL) < 0) return 71;
        if (sigprocmask(SIG_SETMASK, &oldmask, NULL) < 0) return 71;
    } else {
        pid_t result;
        do { result = wait4(pid, &status, 0, &usage); } while (result < 0 && errno == EINTR);
        if (result != pid) return 71;
    }
    clock_gettime(CLOCK_MONOTONIC, &end);
    long maxrss = usage.ru_maxrss;
#ifdef __APPLE__
    maxrss /= 1024; /* bytes there, KiB on Linux */
#endif
    int code = WIFEXITED(status) ? WEXITSTATUS(status) : -WTERMSIG(status);
    FILE *report = fopen(argv[first], "w");
    if (!report) return 73;
    fprintf(report, "%d %ld %.6f %.6f %.6f", code, maxrss,
            usage.ru_utime.tv_sec + usage.ru_utime.tv_usec / 1e6,
            usage.ru_stime.tv_sec + usage.ru_stime.tv_usec / 1e6,
            (end.tv_sec - start.tv_sec) + (end.tv_nsec - start.tv_nsec) / 1e9);
    if (timeout > 0) fprintf(report, " %d", timed_out);
    fputc('\n', report);
    return fclose(report) == 0 ? 0 : 74;
}

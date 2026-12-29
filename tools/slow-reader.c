/* Preloaded by tools/http-live-stall-test.py: den, and only den, sleeps
 * DEN_SLOW_READER_MS before each read of a socket, so a remote's bytes wait
 * in the kernel unread. Every other program it is loaded into is unchanged. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <time.h>

ssize_t recv(int fd, void *data, size_t size, int flags) {
    static ssize_t (*next)(int, void *, size_t, int);
    if (!next) *(void **)&next = dlsym(RTLD_NEXT, "recv");
    const char *text = getenv("DEN_SLOW_READER_MS");
    if (text && !strcmp(program_invocation_short_name, "den")) {
        long ms = strtol(text, NULL, 10);
        struct timespec left = {ms / 1000, ms % 1000 * 1000000};
        while (nanosleep(&left, &left) && errno == EINTR) {}
    }
    return next(fd, data, size, flags);
}

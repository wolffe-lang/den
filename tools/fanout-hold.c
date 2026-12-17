/* Linux fixture only. Hold a successful mkdir before the writer's next
 * instruction. No changes to the directory, errno or return value here. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int mkdir(const char *path, mode_t mode) {
    int (*next)(const char *, mode_t) = dlsym(RTLD_NEXT, "mkdir");
    if (!next) _exit(80);
    int rc = next(path, mode), saved = errno;
    const char *target = getenv("DEN_TEST_FANOUT");
    if (!rc && target && !strcmp(path, target)) {
        char reply;
        if (write(1, "M", 1) != 1 || read(0, &reply, 1) != 1 || reply != 'G') _exit(81);
    }
    errno = saved;
    return rc;
}

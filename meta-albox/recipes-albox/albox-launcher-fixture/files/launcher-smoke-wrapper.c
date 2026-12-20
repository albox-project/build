#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

extern char **environ;

#ifndef ALBOX_LAUNCHER_PATH
#define ALBOX_LAUNCHER_PATH "/usr/apps/com.albox.app.launcher/albox-launcher"
#endif

static int reject(const char *problem)
{
    fprintf(stderr, "launcher-smoke-wrapper: %s\n", problem);
    return 2;
}

static int path_has_symlink(const char *path)
{
    char prefix[PATH_MAX];
    const char *part = path + 1;
    size_t used = 1;

    prefix[0] = '/';
    while (*part) {
        const char *end = strchr(part, '/');
        size_t length = end ? (size_t)(end - part) : strlen(part);
        struct stat st;
        if (length == 0 || used + length + 1 >= sizeof(prefix)) {
            return 1;
        }
        memcpy(prefix + used, part, length);
        prefix[used + length] = '\0';
        if (lstat(prefix, &st) != 0 || S_ISLNK(st.st_mode)) {
            return 1;
        }
        if (end && !S_ISDIR(st.st_mode)) {
            return 1;
        }
        used += length;
        if (!end) {
            return 0;
        }
        prefix[used++] = '/';
        prefix[used] = '\0';
        part = end + 1;
    }
    return 1;
}

int main(int argc, char **argv)
{
    struct stat st;
    int logfd, type = 0;
    socklen_t length = sizeof(type);
    char *const child_argv[] = { (char *)ALBOX_LAUNCHER_PATH, NULL };

    if (argc != 2 || argv[1][0] != '/' || strchr(argv[1], '\n') || strchr(argv[1], '\t')) {
        return reject("expected exactly one absolute log path argument");
    }
    if (path_has_symlink(argv[1])) {
        return reject("log path has a symlink or is not normalized");
    }
    if (lstat(argv[1], &st) != 0 || !S_ISREG(st.st_mode)
            || (st.st_mode & 07777) != 0600 || st.st_uid != geteuid()) {
        return reject("log is not an owned 0600 regular file");
    }
    logfd = open(argv[1], O_WRONLY | O_APPEND | O_NOFOLLOW | O_CLOEXEC);
    if (logfd < 0) {
        return reject("cannot open owned log");
    }
    if (getsockopt(3, SOL_SOCKET, SO_TYPE, &type, &length) != 0 || type != SOCK_STREAM) {
        return reject("fd 3 is not the spawned stream socket");
    }
    if (fcntl(3, F_GETFD) & FD_CLOEXEC) {
        return reject("fd 3 is close-on-exec");
    }
    if (dup2(logfd, 1) < 0 || dup2(logfd, 2) < 0) {
        return reject("cannot redirect stdout/stderr");
    }
    close(logfd);
    if (setenv("WAYLAND_SOCKET", "3", 1) != 0
            || setenv("ALBOX_WAYLAND_SMOKE", "1", 1) != 0) {
        return reject("cannot set fixed environment");
    }
    execve(ALBOX_LAUNCHER_PATH, child_argv, environ);
    return reject("cannot exec real launcher");
}

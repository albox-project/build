#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/input.h>
#include <linux/uinput.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t g_stop = 0;

static void on_stop_signal(int sig)
{
    (void)sig;
    g_stop = 1;
}

static int reject(const char *problem)
{
    fprintf(stderr, "launcher-smoke-input: %s: %s\n", problem, strerror(errno));
    return 2;
}

static int reject_msg(const char *problem)
{
    fprintf(stderr, "launcher-smoke-input: %s\n", problem);
    return 2;
}

static uint64_t monotonic_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)(ts.tv_nsec / 1000000u);
}

static void sleep_50ms(void)
{
    struct timespec req = {0, 50 * 1000 * 1000};
    nanosleep(&req, NULL);
}

static int emit(int fd, int type, int code, int value)
{
    struct input_event event;
    memset(&event, 0, sizeof(event));
    event.type = (uint16_t)type;
    event.code = (uint16_t)code;
    event.value = value;
    return write(fd, &event, sizeof(event)) == (ssize_t)sizeof(event) ? 0 : -1;
}

static int key(int fd, int code, const char *label)
{
    if (emit(fd, EV_KEY, code, 1) != 0 || emit(fd, EV_SYN, SYN_REPORT, 0) != 0
            || emit(fd, EV_KEY, code, 0) != 0 || emit(fd, EV_SYN, SYN_REPORT, 0) != 0) {
        return -1;
    }
    printf("BOARD_INPUT_KEY key=%s source=uinput\n", label);
    fflush(stdout);
    return 0;
}

static int validate_cmd_dir(const char *path)
{
    char buf[PATH_MAX];
    struct stat st;
    size_t len;
    size_t i;

    if (!path || path[0] != '/') {
        return reject_msg("command dir must be an absolute path");
    }
    len = strlen(path);
    if (len >= sizeof(buf)) {
        return reject_msg("command dir path too long");
    }
    memcpy(buf, path, len + 1);
    while (len > 1 && buf[len - 1] == '/') {
        buf[--len] = '\0';
    }
    /* Walk each path component with lstat() to reject symlinks. */
    for (i = 1; i <= len; i++) {
        if (buf[i] == '/' || buf[i] == '\0') {
            char saved = buf[i];
            buf[i] = '\0';
            if (lstat(buf, &st) != 0) {
                return reject("cannot lstat command dir component");
            }
            if (S_ISLNK(st.st_mode)) {
                return reject_msg("command dir path must not contain symlinks");
            }
            buf[i] = saved;
        }
    }
    if (lstat(buf, &st) != 0) {
        return reject("cannot stat command dir");
    }
    if (!S_ISDIR(st.st_mode)) {
        return reject_msg("command dir is not a directory");
    }
    if (st.st_uid != geteuid()) {
        return reject_msg("command dir owner must match effective uid");
    }
    if ((st.st_mode & 07777) != 0700) {
        return reject_msg("command dir mode must be 0700");
    }
    return 0;
}

static int read_first_line(const char *path, char *out, size_t out_sz)
{
    FILE *f = fopen(path, "r");
    size_t n;
    if (!f) {
        return -1;
    }
    if (!fgets(out, (int)out_sz, f)) {
        fclose(f);
        return -1;
    }
    fclose(f);
    n = strlen(out);
    while (n > 0 && (out[n - 1] == '\n' || out[n - 1] == '\r')) {
        out[--n] = '\0';
    }
    return 0;
}

static int resolve_event_node(const char *sysname, char *event_name, size_t event_sz,
                              unsigned *minor_out)
{
    char dir_path[PATH_MAX];
    DIR *dir;
    struct dirent *ent;

    snprintf(dir_path, sizeof(dir_path), "/sys/devices/virtual/input/%s", sysname);
    dir = opendir(dir_path);
    if (!dir) {
        return -1;
    }
    while ((ent = readdir(dir)) != NULL) {
        if (strncmp(ent->d_name, "event", 5) != 0) {
            continue;
        }
        char dev_path[PATH_MAX];
        char line[64];
        unsigned maj = 0, min = 0;
        snprintf(dev_path, sizeof(dev_path), "%s/%s/dev", dir_path, ent->d_name);
        if (read_first_line(dev_path, line, sizeof(line)) == 0
                && sscanf(line, "%u:%u", &maj, &min) == 2 && maj == 13) {
            snprintf(event_name, event_sz, "%s", ent->d_name);
            *minor_out = min;
            closedir(dir);
            return 0;
        }
    }
    closedir(dir);
    return -1;
}

static int check_udev_db_file(const char *db_path, int *has_input, int *has_key, int *has_kbd)
{
    struct stat st;
    int fd;
    FILE *f;
    char line[256];

    *has_input = 0;
    *has_key = 0;
    *has_kbd = 0;
    if (lstat(db_path, &st) != 0 || !S_ISREG(st.st_mode)) {
        return -1;
    }
    fd = open(db_path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) {
        return -1;
    }
    f = fdopen(fd, "r");
    if (!f) {
        close(fd);
        return -1;
    }
    while (fgets(line, (int)sizeof(line), f)) {
        size_t n = strlen(line);
        while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r')) {
            line[--n] = '\0';
        }
        if (strcmp(line, "E:ID_INPUT=1") == 0) {
            *has_input = 1;
        } else if (strcmp(line, "E:ID_INPUT_KEY=1") == 0) {
            *has_key = 1;
        } else if (strcmp(line, "E:ID_INPUT_KEYBOARD=1") == 0) {
            *has_kbd = 1;
        }
    }
    fclose(f);
    return (*has_input && *has_key && *has_kbd) ? 0 : 1;
}

static int wait_udev_keyboard_db(const char *sysname, const char *event_name, unsigned minor)
{
    char db_path[PATH_MAX];
    char dev_path[PATH_MAX];
    char expected_dev[64];
    uint64_t deadline = monotonic_ms() + 5000u;
    int last_rc = -1;
    int has_input = 0, has_key = 0, has_kbd = 0;

    snprintf(db_path, sizeof(db_path), "/run/udev/data/c13:%u", minor);
    snprintf(dev_path, sizeof(dev_path), "/sys/devices/virtual/input/%s/%s/dev", sysname, event_name);
    snprintf(expected_dev, sizeof(expected_dev), "13:%u", minor);

    while (!g_stop && monotonic_ms() < deadline) {
        last_rc = check_udev_db_file(db_path, &has_input, &has_key, &has_kbd);
        if (last_rc == 0) {
            char cur_dev[64];
            if (read_first_line(dev_path, cur_dev, sizeof(cur_dev)) == 0
                    && strcmp(cur_dev, expected_dev) == 0) {
                return 0;
            }
            fprintf(stderr, "launcher-smoke-input: %s changed from %s\n", dev_path, expected_dev);
            return 2;
        }
        sleep_50ms();
    }
    if (last_rc < 0) {
        fprintf(stderr, "launcher-smoke-input: missing regular udev db file %s\n", db_path);
    } else {
        fprintf(stderr,
                "launcher-smoke-input: incomplete udev db %s (ID_INPUT=%d ID_INPUT_KEY=%d ID_INPUT_KEYBOARD=%d)\n",
                db_path, has_input, has_key, has_kbd);
    }
    return 2;
}

static int wait_step_file(const char *cmd_dir, const char *step, uint64_t deadline)
{
    char step_path[PATH_MAX];
    char quit_path[PATH_MAX];
    struct stat st;

    snprintf(step_path, sizeof(step_path), "%s/%s", cmd_dir, step);
    snprintf(quit_path, sizeof(quit_path), "%s/3-quit", cmd_dir);

    while (!g_stop && monotonic_ms() < deadline) {
        if (lstat(quit_path, &st) == 0) {
            if (!S_ISREG(st.st_mode)) {
                return reject_msg("3-quit must be a regular non-symlink file");
            }
            return 1;
        }
        if (lstat(step_path, &st) == 0) {
            if (!S_ISREG(st.st_mode)) {
                return reject_msg("step file must be a regular non-symlink file");
            }
            return 0;
        }
        sleep_50ms();
    }
    if (g_stop) {
        return 1;
    }
    return 124;
}

static int setup_uinput_device(int fd, int hold_mode)
{
    struct uinput_setup setup;

    if (ioctl(fd, UI_SET_EVBIT, EV_KEY) != 0 || ioctl(fd, UI_SET_EVBIT, EV_SYN) != 0
            || ioctl(fd, UI_SET_KEYBIT, KEY_RIGHT) != 0
            || ioctl(fd, UI_SET_KEYBIT, KEY_ENTER) != 0) {
        return -1;
    }
    if (hold_mode) {
        int code;
        for (code = 1; code <= 31; code++) {
            if (ioctl(fd, UI_SET_KEYBIT, code) != 0) {
                return -1;
            }
        }
    }
    memset(&setup, 0, sizeof(setup));
    setup.id.bustype = BUS_USB;
    setup.id.vendor = 0x1baf;
    setup.id.product = 0x0001;
    setup.id.version = 1;
    snprintf(setup.name, sizeof(setup.name), "albox-smoke-keys");
    if (ioctl(fd, UI_DEV_SETUP, &setup) != 0 || ioctl(fd, UI_DEV_CREATE) != 0) {
        return -1;
    }
    return 0;
}

static int run_hold_mode(const char *cmd_dir)
{
    int fd;
    int rc;
    char sysname[64];
    char event_name[32];
    unsigned minor = 0;
    struct sigaction sa;
    uint64_t deadline;

    if (validate_cmd_dir(cmd_dir) != 0) {
        return 2;
    }
    fd = open("/dev/uinput", O_WRONLY | O_CLOEXEC);
    if (fd < 0) {
        return reject("cannot open /dev/uinput");
    }
    if (setup_uinput_device(fd, 1) != 0) {
        close(fd);
        return reject("cannot create uinput device");
    }
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_stop_signal;
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);

    memset(sysname, 0, sizeof(sysname));
    if (ioctl(fd, UI_GET_SYSNAME(sizeof(sysname)), sysname) < 0 || sysname[0] == '\0') {
        ioctl(fd, UI_DEV_DESTROY);
        close(fd);
        return reject("cannot query uinput sysname");
    }
    if (resolve_event_node(sysname, event_name, sizeof(event_name), &minor) != 0) {
        /* Brief bounded wait for sysfs eventN creation. */
        uint64_t ev_deadline = monotonic_ms() + 2000u;
        int found = 0;
        while (!g_stop && monotonic_ms() < ev_deadline) {
            if (resolve_event_node(sysname, event_name, sizeof(event_name), &minor) == 0) {
                found = 1;
                break;
            }
            sleep_50ms();
        }
        if (!found) {
            ioctl(fd, UI_DEV_DESTROY);
            close(fd);
            fprintf(stderr, "launcher-smoke-input: event node missing for %s\n", sysname);
            return 2;
        }
    }
    if (wait_udev_keyboard_db(sysname, event_name, minor) != 0) {
        ioctl(fd, UI_DEV_DESTROY);
        close(fd);
        return 2;
    }
    printf("READY dev=%s minor=%u\n", event_name, minor);
    fflush(stdout);

    deadline = monotonic_ms() + 120000u;
    rc = wait_step_file(cmd_dir, "1-right", deadline);
    if (rc == 1) {
        ioctl(fd, UI_DEV_DESTROY);
        close(fd);
        return 0;
    }
    if (rc != 0) {
        ioctl(fd, UI_DEV_DESTROY);
        close(fd);
        return rc;
    }
    if (key(fd, KEY_RIGHT, "RIGHT") != 0) {
        ioctl(fd, UI_DEV_DESTROY);
        close(fd);
        return reject("cannot inject RIGHT key");
    }

    rc = wait_step_file(cmd_dir, "2-enter", deadline);
    if (rc == 1) {
        ioctl(fd, UI_DEV_DESTROY);
        close(fd);
        return 0;
    }
    if (rc != 0) {
        ioctl(fd, UI_DEV_DESTROY);
        close(fd);
        return rc;
    }
    if (key(fd, KEY_ENTER, "ENTER") != 0) {
        ioctl(fd, UI_DEV_DESTROY);
        close(fd);
        return reject("cannot inject ENTER key");
    }

    rc = wait_step_file(cmd_dir, "3-quit", deadline);
    ioctl(fd, UI_DEV_DESTROY);
    close(fd);
    if (rc == 1 || rc == 0) {
        return 0;
    }
    return rc;
}

int main(int argc, char **argv)
{
    int fd;

    if (argc == 1) {
        fd = open("/dev/uinput", O_WRONLY | O_CLOEXEC);
        if (fd < 0) {
            return reject("cannot open /dev/uinput");
        }
        if (setup_uinput_device(fd, 0) != 0) {
            close(fd);
            return reject("cannot create uinput device");
        }
        if (key(fd, KEY_RIGHT, "RIGHT") != 0 || key(fd, KEY_ENTER, "ENTER") != 0) {
            ioctl(fd, UI_DEV_DESTROY);
            close(fd);
            return reject("cannot inject key");
        }
        ioctl(fd, UI_DEV_DESTROY);
        close(fd);
        return 0;
    }
    if (argc == 3 && strcmp(argv[1], "--hold") == 0) {
        return run_hold_mode(argv[2]);
    }
    fprintf(stderr, "usage: launcher-smoke-input [--hold <abs_cmd_dir>]\n");
    return 2;
}

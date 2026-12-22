#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <ctype.h>
#include <poll.h>
#include <stdarg.h>
#include <strings.h>
#include <sys/ioctl.h>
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
    if (hold_mode == 2) {
        /* --serve: every vocabulary code, including raw key<N> (1..255). */
        int code;
        for (code = 1; code <= 255; code++) {
            if (ioctl(fd, UI_SET_KEYBIT, code) != 0) {
                return -1;
            }
        }
    } else if (hold_mode) {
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
    if (hold_mode == 2) {
        snprintf(setup.name, sizeof(setup.name), "albox-debug-keys");
    } else {
        snprintf(setup.name, sizeof(setup.name), "albox-smoke-keys");
    }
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

/* ---- --serve mode: standing debug key helper ------------------------- */

#ifndef KEYS_UINPUT_PATH
#define KEYS_UINPUT_PATH "/dev/uinput"
#endif
#ifndef KEYS_LOG_DIR
#define KEYS_LOG_DIR "/run/albox-debug"
#endif
#define KEYS_LOG_CAP 1048576u
#define KEYS_GAP_DEFAULT_MS 150u
#define KEYS_GAP_MAX_MS 2000u
#define KEYS_RAW_MAX 255

struct key_name {
    const char *name;
    int code;
};

static const struct key_name key_vocab[] = {
    {"Up", 103}, {"Down", 108}, {"Left", 105}, {"Right", 106},
    {"Enter", 28}, {"Ok", 28}, {"Back", 1}, {"Esc", 1},
    {"Home", 102}, {"Menu", 139}, {"M", 50},
};

struct keys_log {
    int fd;
    dev_t dev;
    ino_t ino;
    uint64_t bytes;
    int capped;
};

static struct keys_log g_klog = {-1, 0, 0, 0, 0};

static uid_t keys_log_dir_uid(void)
{
#ifdef KEYS_HOST_TEST
    return geteuid();
#else
    return 0;
#endif
}

static void klog_close(void)
{
    if (g_klog.fd >= 0) {
        close(g_klog.fd);
    }
    g_klog.fd = -1;
}

/* Open without O_CREAT; accept only an owner-checked 0600 single-link file in a
 * directory that group/other cannot write. Any failure is silent. */
static int klog_open(const char *path)
{
    struct stat st, dst;
    int fd = open(path, O_WRONLY | O_APPEND | O_NOFOLLOW | O_CLOEXEC);

    if (fd < 0) {
        return -1;
    }
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_uid != geteuid()
            || (st.st_mode & 0777) != 0600 || st.st_nlink != 1) {
        close(fd);
        return -1;
    }
    if (lstat(KEYS_LOG_DIR, &dst) != 0 || !S_ISDIR(dst.st_mode)
            || dst.st_uid != keys_log_dir_uid() || (dst.st_mode & (S_IWGRP | S_IWOTH)) != 0) {
        close(fd);
        return -1;
    }
    g_klog.fd = fd;
    g_klog.dev = st.st_dev;
    g_klog.ino = st.st_ino;
    g_klog.bytes = (uint64_t)st.st_size;
    g_klog.capped = 0;
    return 0;
}

static void klog(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

static void klog(const char *fmt, ...)
{
    char path[PATH_MAX];
    char line[384];
    struct stat st;
    va_list ap;
    int n;
    int m;

    snprintf(path, sizeof(path), "%s/keys.log", KEYS_LOG_DIR);
    if (lstat(path, &st) != 0 || !S_ISREG(st.st_mode)) {
        klog_close();
        return;
    }
    if (g_klog.fd >= 0 && (st.st_dev != g_klog.dev || st.st_ino != g_klog.ino)) {
        klog_close();
    }
    if (g_klog.fd < 0 && klog_open(path) != 0) {
        return;
    }
    if (g_klog.capped) {
        return;
    }
    va_start(ap, fmt);
    n = vsnprintf(line, sizeof(line) - 40, fmt, ap);
    va_end(ap);
    if (n < 0 || (size_t)n >= sizeof(line) - 40) {
        return;
    }
    m = snprintf(line + n, sizeof(line) - (size_t)n, " t_ms=%llu\n",
                 (unsigned long long)monotonic_ms());
    if (m < 0) {
        return;
    }
    n += m;
    if (g_klog.bytes + (uint64_t)n > KEYS_LOG_CAP) {
        /* the crossing line is dropped; one marker, then silence */
        n = snprintf(line, sizeof(line), "DEBUG_LOG_CAP file=keys cap=%u t_ms=%llu\n",
                     KEYS_LOG_CAP, (unsigned long long)monotonic_ms());
        if (n > 0 && write(g_klog.fd, line, (size_t)n) < 0) {
            klog_close();
        }
        g_klog.capped = 1;
        return;
    }
    if (write(g_klog.fd, line, (size_t)n) == (ssize_t)n) {
        g_klog.bytes += (uint64_t)n;
    } else {
        klog_close();
    }
}

static int lookup_key(const char *tok, int *code, char *label, size_t label_sz)
{
    size_t i;
    char *end;
    unsigned long raw;

    for (i = 0; i < sizeof(key_vocab) / sizeof(key_vocab[0]); i++) {
        if (strcasecmp(tok, key_vocab[i].name) == 0) {
            *code = key_vocab[i].code;
            snprintf(label, label_sz, "%s", key_vocab[i].name);
            return 0;
        }
    }
    if (strncasecmp(tok, "key", 3) == 0 && isdigit((unsigned char)tok[3])) {
        raw = strtoul(tok + 3, &end, 10);
        if (*end == '\0' && raw >= 1 && raw <= KEYS_RAW_MAX) {
            *code = (int)raw;
            snprintf(label, label_sz, "key%lu", raw);
            return 0;
        }
    }
    return -1;
}

static void log_bad_name(const char *tok)
{
    char clean[64];
    size_t i;

    for (i = 0; tok[i] != '\0' && i < sizeof(clean) - 1; i++) {
        clean[i] = isprint((unsigned char)tok[i]) ? tok[i] : '?';
    }
    clean[i] = '\0';
    klog("KEYS_BAD_NAME name=%s", clean);
}

static void sleep_ms(unsigned ms)
{
    struct timespec req;
    req.tv_sec = (time_t)(ms / 1000u);
    req.tv_nsec = (long)(ms % 1000u) * 1000000L;
    nanosleep(&req, NULL);
}

/* Returns 1 for the quit token, 0 otherwise. */
static int serve_token(int fd, const char *tok, int overflow, unsigned *gap, unsigned *seq)
{
    int code = 0;
    char label[32];

    if (overflow) {
        log_bad_name(tok);
        return 0;
    }
    if (strcasecmp(tok, "quit") == 0) {
        return 1;
    }
    if (strncasecmp(tok, "gap=", 4) == 0) {
        char *end;
        unsigned long ms;
        if (isdigit((unsigned char)tok[4])) {
            ms = strtoul(tok + 4, &end, 10);
            if (*end == '\0' && ms <= KEYS_GAP_MAX_MS) {
                *gap = (unsigned)ms;
                return 0;
            }
        }
        log_bad_name(tok);
        return 0;
    }
    if (lookup_key(tok, &code, label, sizeof(label)) != 0) {
        log_bad_name(tok);
        return 0;
    }
    *seq += 1;
    klog("KEYS_INJECT seq=%u key=%s code=%d state=press", *seq, label, code);
    if (emit(fd, EV_KEY, code, 1) != 0 || emit(fd, EV_SYN, SYN_REPORT, 0) != 0) {
        return 0;
    }
    klog("KEYS_INJECT seq=%u key=%s code=%d state=release", *seq, label, code);
    if (emit(fd, EV_KEY, code, 0) != 0 || emit(fd, EV_SYN, SYN_REPORT, 0) != 0) {
        return 0;
    }
    sleep_ms(*gap);
    return 0;
}

static void touch_ready(const char *dir)
{
    char path[PATH_MAX];
    int fd;

    if (snprintf(path, sizeof(path), "%s/ready", dir) >= (int)sizeof(path)) {
        return;
    }
    fd = open(path, O_WRONLY | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd >= 0) {
        close(fd);
    }
}

static int run_serve_mode(const char *fifo_path)
{
    char dir[PATH_MAX];
    char event_name[32];
    char sysname[64];
    unsigned minor = 0;
    struct stat st;
    struct sigaction sa;
    char buf[256];
    char tok[64];
    size_t tl = 0;
    int overflow = 0;
    unsigned gap = KEYS_GAP_DEFAULT_MS;
    unsigned seq = 0;
    int fifo_fd;
    int fd;
    char *slash;

    if (!fifo_path || fifo_path[0] != '/') {
        return reject_msg("fifo path must be an absolute path");
    }
    if (strlen(fifo_path) >= sizeof(dir)) {
        return reject_msg("fifo path too long");
    }
    snprintf(dir, sizeof(dir), "%s", fifo_path);
    slash = strrchr(dir, '/');
    if (slash == dir || slash[1] == '\0') {
        return reject_msg("fifo path needs a directory and a file name");
    }
    *slash = '\0';
    if (validate_cmd_dir(dir) != 0) {
        return 2;
    }
    fifo_fd = open(fifo_path, O_RDWR | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if (fifo_fd < 0) {
        return reject("cannot open fifo");
    }
    if (fstat(fifo_fd, &st) != 0 || !S_ISFIFO(st.st_mode) || st.st_uid != geteuid()) {
        close(fifo_fd);
        return reject_msg("fifo must be an owned fifo");
    }
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_stop_signal;
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);

    fd = open(KEYS_UINPUT_PATH, O_WRONLY | O_CLOEXEC);
    if (fd < 0) {
        close(fifo_fd);
        return reject("cannot open uinput");
    }
#ifdef KEYS_HOST_TEST
    (void)sysname;
    (void)minor;
    snprintf(event_name, sizeof(event_name), "event0");
#else
    if (setup_uinput_device(fd, 2) != 0) {
        close(fd);
        close(fifo_fd);
        return reject("cannot create uinput device");
    }
    memset(sysname, 0, sizeof(sysname));
    if (ioctl(fd, UI_GET_SYSNAME(sizeof(sysname)), sysname) < 0 || sysname[0] == '\0') {
        ioctl(fd, UI_DEV_DESTROY);
        close(fd);
        close(fifo_fd);
        return reject("cannot query uinput sysname");
    }
    if (resolve_event_node(sysname, event_name, sizeof(event_name), &minor) != 0) {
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
            close(fifo_fd);
            fprintf(stderr, "launcher-smoke-input: event node missing for %s\n", sysname);
            return 2;
        }
    }
    if (wait_udev_keyboard_db(sysname, event_name, minor) != 0) {
        ioctl(fd, UI_DEV_DESTROY);
        close(fd);
        close(fifo_fd);
        return 2;
    }
#endif
    klog("KEYS_READY dev=%s", event_name);
    touch_ready(dir);

    while (!g_stop) {
        struct pollfd p;
        ssize_t r;
        ssize_t i;
        int pr;

        p.fd = fifo_fd;
        p.events = POLLIN;
        p.revents = 0;
        pr = poll(&p, 1, 250);
        if (pr < 0) {
            if (errno == EINTR) {
                continue;
            }
            break;
        }
        if (pr == 0) {
            continue;
        }
        r = read(fifo_fd, buf, sizeof(buf));
        if (r < 0) {
            if (errno == EINTR || errno == EAGAIN) {
                continue;
            }
            break;
        }
        for (i = 0; i < r && !g_stop; i++) {
            if (isspace((unsigned char)buf[i])) {
                if (tl > 0 || overflow) {
                    tok[tl] = '\0';
                    tl = 0;
                    if (serve_token(fd, tok, overflow, &gap, &seq)) {
                        g_stop = 1;
                    }
                    overflow = 0;
                }
            } else if (tl < sizeof(tok) - 1) {
                tok[tl++] = buf[i];
            } else {
                overflow = 1;
            }
        }
    }
    ioctl(fd, UI_DEV_DESTROY);
    close(fd);
    close(fifo_fd);
    klog_close();
    return 0;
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
    if (argc == 3 && strcmp(argv[1], "--serve") == 0) {
        return run_serve_mode(argv[2]);
    }
    fprintf(stderr, "usage: launcher-smoke-input [--hold <abs_cmd_dir> | --serve <abs_fifo_path>]\n");
    return 2;
}

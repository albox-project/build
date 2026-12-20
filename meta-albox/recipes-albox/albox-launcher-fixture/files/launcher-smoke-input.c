#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <linux/uinput.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static int reject(const char *problem)
{
    fprintf(stderr, "launcher-smoke-input: %s: %s\n", problem, strerror(errno));
    return 2;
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
    return 0;
}

int main(void)
{
    struct uinput_setup setup;
    int fd = open("/dev/uinput", O_WRONLY | O_CLOEXEC);

    if (fd < 0) {
        return reject("cannot open /dev/uinput");
    }
    if (ioctl(fd, UI_SET_EVBIT, EV_KEY) != 0 || ioctl(fd, UI_SET_EVBIT, EV_SYN) != 0
            || ioctl(fd, UI_SET_KEYBIT, KEY_RIGHT) != 0
            || ioctl(fd, UI_SET_KEYBIT, KEY_ENTER) != 0) {
        close(fd);
        return reject("cannot configure uinput keys");
    }
    memset(&setup, 0, sizeof(setup));
    setup.id.bustype = BUS_USB;
    setup.id.vendor = 0x1baf;
    setup.id.product = 0x0001;
    setup.id.version = 1;
    snprintf(setup.name, sizeof(setup.name), "albox-smoke-keys");
    if (ioctl(fd, UI_DEV_SETUP, &setup) != 0 || ioctl(fd, UI_DEV_CREATE) != 0) {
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

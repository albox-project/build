// Asks the display to accept screen-size GPU buffers. Shows nothing on screen.
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
#define W(n, t) _IOWR('d', n, t)
struct bo {
    uint32_t size, flags, handle, pad;
    uint64_t offset;
};
struct prime {
    uint32_t handle, flags;
    int32_t fd;
};
struct fb2 {
    uint32_t id, w, h, fmt, flags, handles[4], pitches[4], offsets[4];
    uint64_t mod[4];
};
int main(int c, char **v) {
    int w = c > 1 ? atoi(v[1]) : 3440, h = c > 2 ? atoi(v[2]) : 1440, ok = 0;
    int g = open("/dev/dri/renderD128", O_RDWR), d = open("/dev/dri/card0", O_RDWR);
    if (g < 0 || d < 0) {
        perror("open");
        return 1;
    }
    for (int i = 0; i < 4; i++) {
        struct bo b = {.size = (w * h * 4 + 4095) & ~4095};
        if (ioctl(g, W(0x42, struct bo), &b)) {
            perror("gpu buffer");
            return 1;
        }
        struct prime p = {.handle = b.handle, .flags = O_CLOEXEC | O_RDWR};
        if (ioctl(g, W(0x2d, struct prime), &p)) {
            perror("export");
            return 1;
        }
        struct prime q = {.fd = p.fd};
        if (ioctl(d, W(0x2e, struct prime), &q)) {
            printf("buffer %d: import refused: %s\n", i, strerror(errno));
            continue;
        }
        struct fb2 f = {
            .w = w, .h = h, .fmt = 0x34325258, .handles = {q.handle}, .pitches = {w * 4}};
        if (ioctl(d, W(0xb8, struct fb2), &f)) {
            printf("buffer %d: framebuffer refused: %s\n", i, strerror(errno));
            continue;
        }
        printf("buffer %d: accepted\n", i);
        ok++;
    }
    printf("accepted %d of 4 at %dx%d\n", ok, w, h);
    return ok != 4;
}

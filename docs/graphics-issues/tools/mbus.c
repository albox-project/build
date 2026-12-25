/*
 * H618 only: reads the display and memory arbiter registers through /dev/mem.
 *
 *   mbus uf 10     count the frames in which the display ran out of pixels
 *   mbus dump      print the memory arbiter settings (port 1 GPU, port 16 display)
 *   mbus set 16 <cfg0> <cfg1>   change them until the next reboot
 *
 * "uf" expects 1510 lines per frame (3440x1440@100) and the picture on UI
 * channel 6. It clears the underflow flag; "dump" only reads. Run it only while
 * the display is on: a register block without a clock can hang the bus.
 */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
static int fd;
static volatile uint32_t *map(uint32_t a) {
    void *p = mmap(0, 0x1000, PROT_READ | PROT_WRITE, MAP_SHARED, fd, a);
    if (p == MAP_FAILED) {
        perror("mmap");
        exit(1);
    }
    return p;
}
static int64_t now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000ll + t.tv_nsec;
}
int main(int argc, char **argv) {
    setvbuf(stdout, 0, _IONBF, 0);
    if (argc < 2 || (fd = open("/dev/mem", O_RDWR | O_SYNC)) < 0)
        return 1;
    if (!strcmp(argv[1], "dump")) {
        volatile uint32_t *m = map(0x047fa000);
        static const int p[] = {0, 1, 2, 3, 4, 14, 16, 21, 26, 39};
        printf("tmr=%08x\n", m[0xc / 4]);
        printf("bwcr=%08x\n", m[0x200 / 4]);
        for (unsigned i = 0; i < 10; i++)
            printf("port%d %08x %08x\n", p[i], m[(0x210 + p[i] * 16) / 4],
                   m[(0x214 + p[i] * 16) / 4]);
    } else if (!strcmp(argv[1], "set") && argc == 5) {
        int p = atoi(argv[2]);
        if (p != 1 && p != 16)
            return 1;
        volatile uint32_t *m = map(0x047fa000) + (0x210 + p * 16) / 4;
        m[0] = strtoul(argv[3], 0, 16);
        m[1] = strtoul(argv[4], 0, 16);
        printf("port%d now %08x %08x\n", p, m[0], m[1]);
    } else if (!strcmp(argv[1], "uf")) {
        volatile uint32_t *d = map(0x06515000) + 0xfc / 4,
                          *a = map(0x01100000 + 0x1000 + 6 * 0x20000) + 4;
        int fr = 0, bad = 0, chg = 0, pl = -1, h[16] = {0}, seen = 0;
        uint32_t la = *a, k = *d & 0x2000;
        int64_t s = now(), e = s + atoi(argv[2]) * 1000000000ll;
        *d = k;
        while (now() < e) {
            uint32_t v = *d;
            int l = v & 0xfff;
            if ((v >> 30 & 1) && !seen) {
                seen = 1;
                h[l * 16 / 1511 & 15]++;
            }
            /* the line counter wrapped: a new frame starts */
            if (pl > 755 && l < pl - 300) {
                fr++;
                bad += seen;
                if (seen)
                    *d = k;
                seen = 0;
            }
            pl = l;
            uint32_t n = *a;
            if (n != la) {
                chg++;
                la = n;
            }
        }
        printf("frames=%d underflow frames=%d (%.1f%%) new pictures/s=%.1f by 1/16:", fr,
               bad, 100.0 * bad / (fr ? fr : 1), chg * 1e9 / (now() - s));
        for (int i = 0; i < 16; i++)
            printf(" %d", h[i]);
        puts("");
    }
    return 0;
}

#define _GNU_SOURCE
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#ifndef ALBOX_SMOKE_BUS
#define ALBOX_SMOKE_BUS "/run/albox/ipc-broker.sock"
#endif

#define FRAME_CAP 4096

static int reject(const char *problem)
{
    fprintf(stderr, "launcher-smoke-probe: %s\n", problem);
    return 2;
}

static int write_all(int fd, const void *data, size_t length)
{
    const unsigned char *bytes = data;
    while (length) {
        ssize_t written = write(fd, bytes, length);
        if (written <= 0) {
            return -1;
        }
        bytes += written;
        length -= (size_t)written;
    }
    return 0;
}

static int read_all(int fd, void *data, size_t length)
{
    unsigned char *bytes = data;
    while (length) {
        ssize_t got = read(fd, bytes, length);
        if (got <= 0) {
            return -1;
        }
        bytes += got;
        length -= (size_t)got;
    }
    return 0;
}

static int send_frame(int fd, const char *body)
{
    size_t length = strlen(body);
    uint32_t prefix = (uint32_t)length;
    unsigned char bytes[4];
    if (!length || length > FRAME_CAP) {
        return -1;
    }
    bytes[0] = (unsigned char)(prefix & 0xff);
    bytes[1] = (unsigned char)((prefix >> 8) & 0xff);
    bytes[2] = (unsigned char)((prefix >> 16) & 0xff);
    bytes[3] = (unsigned char)((prefix >> 24) & 0xff);
    return write_all(fd, bytes, sizeof(bytes)) || write_all(fd, body, length);
}

static int read_frame(int fd, char *body, size_t cap)
{
    unsigned char bytes[4];
    uint32_t length;
    if (read_all(fd, bytes, sizeof(bytes)) != 0) {
        return -1;
    }
    length = (uint32_t)bytes[0] | ((uint32_t)bytes[1] << 8)
             | ((uint32_t)bytes[2] << 16) | ((uint32_t)bytes[3] << 24);
    if (!length || length >= cap) {
        return -1;
    }
    if (read_all(fd, body, length) != 0) {
        return -1;
    }
    body[length] = '\0';
    return 0;
}

/* The rule of the dispatcher: a vendor app may use any reverse domain name. */
static int valid_id(const char *id)
{
    static const char allowed[] = "abcdefghijklmnopqrstuvwxyz0123456789._-";
    size_t length = strlen(id);

    return length && length <= 64 && strspn(id, allowed) == length && strspn(id, ".") != length;
}

int main(int argc, char **argv)
{
    char hello[FRAME_CAP], request[FRAME_CAP], body[FRAME_CAP];
    struct sockaddr_un address;
    const char *as_id = "root";
    const char *op;
    int argi = 1;
    int fd;

    if (argc >= 3 && !strcmp(argv[1], "--as")) {
        if (!valid_id(argv[2])) {
            return reject("invalid --as id");
        }
        as_id = argv[2];
        argi = 3;
    }
    if (argc <= argi) {
        return reject("usage: launcher-smoke-probe [--as ID] list|snapshot|stop ID|activate ID|launch ID");
    }
    op = argv[argi];
    if (!strcmp(op, "list") || !strcmp(op, "snapshot")) {
        if (argc != argi + 1) {
            return reject("list and snapshot take no argument");
        }
        snprintf(request, sizeof(request),
                 "{\"version\":{\"major\":1,\"minor\":1},\"id\":2,\"kind\":\"request\","
                 "\"op\":\"%s\",\"payload\":{},\"fd\":false,"
                 "\"to\":\"com.albox.system.dispatcher\"}", op);
    } else if (!strcmp(op, "stop") || !strcmp(op, "activate") || !strcmp(op, "launch")) {
        if (argc != argi + 2 || !valid_id(argv[argi + 1])) {
            return reject("stop, activate and launch need one valid app id");
        }
        snprintf(request, sizeof(request),
                 "{\"version\":{\"major\":1,\"minor\":1},\"id\":2,\"kind\":\"request\","
                 "\"op\":\"%s\",\"payload\":{\"id\":\"%s\"},\"fd\":false,"
                 "\"to\":\"com.albox.system.dispatcher\"}", op, argv[argi + 1]);
    } else {
        return reject("unknown operation");
    }

    snprintf(hello, sizeof(hello),
             "{\"version\":{\"major\":1,\"minor\":1},\"id\":1,\"kind\":\"request\","
             "\"op\":\"hello\",\"payload\":{\"id\":\"%s\"},\"fd\":false,"
             "\"to\":\"com.albox.system.ipc-broker\"}", as_id);

    memset(&address, 0, sizeof(address));
    address.sun_family = AF_UNIX;
    if (strlen(ALBOX_SMOKE_BUS) >= sizeof(address.sun_path)) {
        return reject("bus path too long");
    }
    strcpy(address.sun_path, ALBOX_SMOKE_BUS);
    fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0 || connect(fd, (struct sockaddr *)&address, sizeof(address)) != 0) {
        return reject("cannot connect to broker");
    }
    if (send_frame(fd, hello) != 0 || read_frame(fd, body, sizeof(body)) != 0) {
        close(fd);
        return reject("hello refused");
    }
    if (!strstr(body, "\"kind\":\"reply\"")) {
        fprintf(stderr, "%s\n", body);
        close(fd);
        return reject("hello refused");
    }
    if (send_frame(fd, request) != 0) {
        close(fd);
        return reject("dispatcher request failed");
    }
    for (;;) {
        if (read_frame(fd, body, sizeof(body)) != 0) {
            close(fd);
            return reject("dispatcher request failed");
        }
        if ((strstr(body, "\"kind\":\"reply\"") || strstr(body, "\"kind\":\"error\""))
                && strstr(body, "\"id\":2")) {
            break;
        }
    }
    close(fd);
    if (!strstr(body, "\"kind\":\"reply\"")) {
        fprintf(stderr, "%s\n", body);
        return reject("dispatcher refused request");
    }
    puts(body);
    return 0;
}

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

static int valid_id(const char *id)
{
    static const char prefix[] = "com.albox.app.";
    size_t length;
    if (strncmp(id, prefix, sizeof(prefix) - 1) != 0) {
        return 0;
    }
    id += sizeof(prefix) - 1;
    length = strlen(id);
    if (!length || length > 64 - sizeof(prefix) + 1) {
        return 0;
    }
    for (size_t i = 0; i < length; ++i) {
        if (!((id[i] >= 'a' && id[i] <= 'z') || (id[i] >= '0' && id[i] <= '9') || id[i] == '-')) {
            return 0;
        }
    }
    return 1;
}

int main(int argc, char **argv)
{
    static const char hello[] =
        "{\"version\":{\"major\":1,\"minor\":1},\"id\":1,\"kind\":\"request\","
        "\"op\":\"hello\",\"payload\":{\"id\":\"root\"},\"fd\":false,"
        "\"to\":\"com.albox.system.ipc-broker\"}";
    char request[FRAME_CAP], body[FRAME_CAP];
    struct sockaddr_un address;
    const char *op;
    int fd;

    if (argc < 2) {
        return reject("usage: launcher-smoke-probe list|snapshot|stop ID|activate ID");
    }
    op = argv[1];
    if (!strcmp(op, "list") || !strcmp(op, "snapshot")) {
        if (argc != 2) {
            return reject("list and snapshot take no argument");
        }
        snprintf(request, sizeof(request),
                 "{\"version\":{\"major\":1,\"minor\":1},\"id\":2,\"kind\":\"request\","
                 "\"op\":\"%s\",\"payload\":{},\"fd\":false,"
                 "\"to\":\"com.albox.system.dispatcher\"}", op);
    } else if (!strcmp(op, "stop") || !strcmp(op, "activate")) {
        if (argc != 3 || !valid_id(argv[2])) {
            return reject("stop and activate need one valid app id");
        }
        snprintf(request, sizeof(request),
                 "{\"version\":{\"major\":1,\"minor\":1},\"id\":2,\"kind\":\"request\","
                 "\"op\":\"%s\",\"payload\":{\"id\":\"%s\"},\"fd\":false,"
                 "\"to\":\"com.albox.system.dispatcher\"}", op, argv[2]);
    } else {
        return reject("unknown operation");
    }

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
    if (send_frame(fd, hello) != 0 || read_frame(fd, body, sizeof(body)) != 0
            || !strstr(body, "\"kind\":\"reply\"")) {
        close(fd);
        return reject("root hello refused");
    }
    if (send_frame(fd, request) != 0 || read_frame(fd, body, sizeof(body)) != 0) {
        close(fd);
        return reject("dispatcher request failed");
    }
    close(fd);
    if (!strstr(body, "\"kind\":\"reply\"")) {
        fprintf(stderr, "%s\n", body);
        return reject("dispatcher refused request");
    }
    puts(body);
    return 0;
}

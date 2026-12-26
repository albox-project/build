SUMMARY = "glmark2 as an Albox vendor app"
DESCRIPTION = "OpenGL ES 2.0 benchmark. The launcher starts it fullscreen, in a \
loop and with a performance overlay. It is not part of any image: build the \
ipk and add it to a box with albox-install."
HOMEPAGE = "https://github.com/glmark2/glmark2"
LICENSE = "GPL-3.0-or-later & SGI-1"
LIC_FILES_CHKSUM = "file://COPYING;md5=d32239bcb673463ab874e80d47fae504 \
                    file://COPYING.SGI;md5=7125c8894bd29eddfd44ede5ce3ab1e4"

SRC_URI = "git://github.com/glmark2/glmark2;protocol=https;branch=master \
           file://0001-main-run-fullscreen-and-forever-when-started-without.patch \
           file://app.toml \
           file://icon.svg"
SRCREV = "22c527cb0556f3a1ac4445aaa52cc532760928d5"
PV = "2023.01+git"
S = "${WORKDIR}/git"

DEPENDS = "jpeg libpng patchelf-native virtual/egl virtual/libgles2 wayland wayland-native wayland-protocols"

inherit meson pkgconfig features_check
REQUIRED_DISTRO_FEATURES = "opengl wayland"

# albox-install takes the package name as the app id, and refuses any file
# outside the app's own directory.
APP_DIR = "/opt/apps/${PN}"
PACKAGE_DEBUG_SPLIT_STYLE = "debug-file-directory"

EXTRA_OEMESON = "-Dflavors=wayland-glesv2 -Ddata-path=${APP_DIR}/data"

# No image has libjpeg, so the app brings its own, next to the program.
PRIVATE_LIBS = "libjpeg.so.62"
# The library comes stripped: its debug info is in libjpeg-dbg.
INSANE_SKIP:${PN} = "already-stripped"

do_install() {
    install -D -m 0755 ${B}/src/glmark2-es2-wayland ${D}${APP_DIR}/glmark2-es2-wayland
    install -m 0644 ${WORKDIR}/app.toml ${WORKDIR}/icon.svg ${D}${APP_DIR}/
    install -D -m 0755 ${STAGING_LIBDIR}/libjpeg.so.62 ${D}${APP_DIR}/libjpeg.so.62
    patchelf --set-rpath '$ORIGIN' ${D}${APP_DIR}/glmark2-es2-wayland
    for dir in models shaders textures; do
        install -d ${D}${APP_DIR}/data/$dir
        install -m 0644 ${S}/data/$dir/* ${D}${APP_DIR}/data/$dir/
    done
}

FILES:${PN} = "${APP_DIR}"

# glmark2 loads these at run time, so the build does not see them.
RDEPENDS:${PN} = "libegl-mesa libgles2-mesa"

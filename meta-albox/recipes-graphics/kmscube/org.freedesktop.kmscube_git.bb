SUMMARY = "kmscube as an Albox vendor app"
DESCRIPTION = "Spinning cube drawn with OpenGL ES. It is not part of any image: \
build the ipk and add it to a box with albox-install."
HOMEPAGE = "https://gitlab.freedesktop.org/mesa/kmscube"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://COPYING;md5=2a12bf7a66f5f663d75186bf01eb607b"

SRC_URI = "git://gitlab.freedesktop.org/mesa/kmscube;protocol=https;branch=master \
           file://0001-kmscube-add-a-Wayland-window-mode.patch \
           file://0002-kmscube-show-Mesa-s-performance-overlay-in-the-Wayla.patch \
           file://app.toml \
           file://icon.svg"
SRCREV = "f60e50e887d3c49e91ac9b06d8199b36152632fa"
PV = "0.0.1+git"
S = "${WORKDIR}/git"

DEPENDS = "libdrm virtual/egl virtual/libgbm virtual/libgles2 virtual/libgles3 wayland wayland-native wayland-protocols"

inherit meson pkgconfig features_check
REQUIRED_DISTRO_FEATURES = "opengl wayland"

EXTRA_OEMESON = "-Dgstreamer=disabled -Dwayland=enabled"
CFLAGS += "-DEGL_NO_X11=1"

# albox-install takes the package name as the app id, and refuses any file
# outside the app's own directory.
APP_DIR = "/opt/apps/${PN}"
PACKAGE_DEBUG_SPLIT_STYLE = "debug-file-directory"

do_install() {
    install -D -m 0755 ${B}/kmscube ${D}${APP_DIR}/kmscube
    install -m 0644 ${WORKDIR}/app.toml ${WORKDIR}/icon.svg ${D}${APP_DIR}/
}

FILES:${PN} = "${APP_DIR}"

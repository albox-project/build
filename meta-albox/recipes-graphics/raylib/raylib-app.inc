# A raylib example as an Albox vendor app. It is not part of any image: build
# the ipk and add it to a box with albox-install.
#
# The recipe sets RAYLIB_EXAMPLE, the example's path without ".c", and
# RAYLIB_RESOURCES, the files it loads, below the example's own directory.
HOMEPAGE = "https://www.raylib.com"
LICENSE = "Zlib"
LIC_FILES_CHKSUM = "file://LICENSE;md5=4f718fed396a1bda683c98481e5b57a8"

FILESEXTRAPATHS:prepend := "${THISDIR}/files:${THISDIR}/${PN}:"

SRC_URI = "git://github.com/raysan5/raylib;protocol=https;branch=master \
           file://0001-examples-turn-bunnymark-into-a-stress-test-for-a-TV.patch \
           file://0002-examples-turn-mandelbrot-into-a-stress-test-for-a-TV.patch \
           file://app.toml \
           file://icon.svg"
SRCREV = "02566453880e06bec97f5b8160fa6fe1e98397ca"
S = "${WORKDIR}/git"

DEPENDS = "libxkbcommon virtual/egl virtual/libgles2 wayland wayland-native"

inherit cmake pkgconfig features_check
REQUIRED_DISTRO_FEATURES = "opengl wayland"

EXTRA_OECMAKE = "-DPLATFORM=Desktop -DOPENGL_VERSION='ES 2.0' \
                 -DGLFW_BUILD_WAYLAND=ON -DGLFW_BUILD_X11=OFF \
                 -DUSE_EXTERNAL_GLFW=OFF -DBUILD_EXAMPLES=OFF \
                 -DBUILD_SHARED_LIBS=OFF -DCUSTOMIZE_BUILD=ON -DUSE_AUDIO=OFF"

APP_PROGRAM = "${@d.getVar('PN').split('.')[-1]}"

do_compile:append() {
    ${CC} ${CPPFLAGS} ${CFLAGS} -DPLATFORM_DESKTOP -DGRAPHICS_API_OPENGL_ES2 \
        -I${S}/src ${S}/examples/${RAYLIB_EXAMPLE}.c -o ${B}/${APP_PROGRAM} \
        ${LDFLAGS} ${B}/raylib/libraylib.a -lGLESv2 -lm -lpthread -ldl
}

# albox-install takes the package name as the app id, and refuses any file
# outside the app's own directory.
APP_DIR = "/opt/apps/${PN}"
PACKAGE_DEBUG_SPLIT_STYLE = "debug-file-directory"

do_install() {
    install -D -m 0755 ${B}/${APP_PROGRAM} ${D}${APP_DIR}/${APP_PROGRAM}
    install -m 0644 ${WORKDIR}/app.toml ${WORKDIR}/icon.svg ${D}${APP_DIR}/
    for file in ${RAYLIB_RESOURCES}; do
        install -D -m 0644 ${S}/examples/$(dirname ${RAYLIB_EXAMPLE})/$file ${D}${APP_DIR}/$file
    done
}

FILES:${PN} = "${APP_DIR}"

# GLFW loads these at run time, so the build does not see them. The version makes
# the build write the name that the package has on the box, libxkbcommon0:
# albox-install looks for that name.
RDEPENDS:${PN} = "libegl-mesa libxkbcommon (>= 1.0) wayland"

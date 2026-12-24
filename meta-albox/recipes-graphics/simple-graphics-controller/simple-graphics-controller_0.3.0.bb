SUMMARY = "Solovox display and input lease service"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://server/LICENSE;md5=a6028b38b434d00beb5fdbe6eb24504b"
SRC_URI = "git://github.com/sg-project/simple-graphics.git;protocol=https;branch=main \
           file://simple-graphics-controller.initd"
SRCREV = "ee2e6355b146ad18ecb3b7a9541d4e62b291f6be"

# The upstream standalone musl linker name is not the Yocto cross linker.
do_configure:append() {
    sed -i '/^\[target\.aarch64-unknown-linux-musl\]/,/^\[/{ /^linker = /d; }' ${S}/.cargo/config.toml
}
S = "${WORKDIR}/git"
CARGO_BUILD_FLAGS:append = " -p simple-graphics-controller"

inherit cargo cargo-update-recipe-crates openrc
OPENRC_SERVICES:${PN} = "simple-graphics-controller"
OPENRC_AUTO_ENABLE:${PN} = "enable"

require simple-graphics-controller-crates.inc

do_install:append() {
    openrc_install_initd ${WORKDIR}/simple-graphics-controller.initd
}

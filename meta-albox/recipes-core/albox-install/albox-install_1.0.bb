SUMMARY = "User-space .ipk package manager for Albox user apps"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://LICENSE;md5=01edcebaebf0388288bbee3bd28a2456"

SRC_URI = "git://github.com/albox-project/albox-install.git;protocol=https;branch=main \
           "
SRCREV = "5ef5117c067134dfa6005ca84d7be42388177307"
S = "${WORKDIR}/git"

inherit cargo cargo-update-recipe-crates

require albox-install-crates.inc

CARGO_BUILD_TARGET = "aarch64-unknown-linux-musl"
do_configure:prepend() {
	export CARGO_BUILD_TARGET="${CARGO_BUILD_TARGET}"
}

do_compile:append() {
	unset CARGO_BUILD_TARGET
	bbnote "Running albox-install regression tests"
	cargo test --offline --manifest-path ${S}/Cargo.toml
}

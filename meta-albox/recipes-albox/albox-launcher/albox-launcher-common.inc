# Shared by albox-launcher-sgc (SGC backend) and albox-launcher (Wayland backend): the Slint
# sg-project fork is fetched from git and wired in as a local path dependency.
SRC_URI += "git://github.com/sg-project/slint.git;protocol=https;nobranch=1;name=slint;destsuffix=slint"
SRCREV_slint = "6ad7b01768df168db6ae7d2ae76fcdae76db9200"

LICENSE = "CLOSED"

inherit cargo cargo-update-recipe-crates

do_configure:append() {
    sed -i \
        -e 's#slint = { git = "https://github.com/sg-project/slint", rev = "6ad7b01768df168db6ae7d2ae76fcdae76db9200",#slint = { path = "../slint/api/rs/slint",#' \
        -e 's#slint-build = { git = "https://github.com/sg-project/slint", rev = "6ad7b01768df168db6ae7d2ae76fcdae76db9200" }#slint-build = { path = "../slint/api/rs/build" }#' \
        ${S}/Cargo.toml
    sed -i '/^source = "git+https:\/\/github.com\/sg-project\/slint?/d' ${S}/Cargo.lock
}

python __anonymous() {
    postfuncs = (d.getVarFlag("do_configure", "postfuncs") or "").split()
    if "cargo_common_do_patch_paths" in postfuncs:
        postfuncs.remove("cargo_common_do_patch_paths")
    d.setVarFlag("do_configure", "postfuncs", " ".join(postfuncs))
}

do_install:append() {
    install -D -m 0644 ${S}/data/tiles.toml ${D}${datadir}/albox-launcher/tiles.toml
}

FILES:${PN} += "${datadir}/albox-launcher/tiles.toml"

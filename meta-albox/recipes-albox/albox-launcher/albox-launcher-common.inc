# Shared by albox-launcher-sgc (SGC backend) and albox-launcher (Wayland backend).
LICENSE = "CLOSED"

inherit cargo cargo-update-recipe-crates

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

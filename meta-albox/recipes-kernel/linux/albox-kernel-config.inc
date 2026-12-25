# Build a kernel .config from small fragments instead of one full defconfig.
#
# Require this after `inherit kernel`, then add the fragments of the SoC and
# the board to SRC_URI. Every .cfg there is used, in that order, and the last
# one to set a symbol wins. Kconfig defaults fill in the rest.
#
# Kconfig silently drops a symbol with an unmet dependency or an unknown name,
# so do_configure fails if the final .config differs from what was asked for.

FILESEXTRAPATHS:prepend := "${THISDIR}/cfg:"
SRC_URI += "file://albox-core.cfg"

ALBOX_KERNEL_FRAGMENTS = "${@' '.join(os.path.basename(u.split(';')[0]) for u in d.getVar('SRC_URI').split() if u.split(';')[0].endswith('.cfg'))}"

do_configure:prepend() {
	rm -f ${B}/.config
	for fragment in ${ALBOX_KERNEL_FRAGMENTS}; do
		cat ${WORKDIR}/$fragment >> ${B}/.config
	done
}

python albox_kernel_check_config() {
    import re

    def symbols(path):
        values = {}
        with open(path, encoding="utf-8") as stream:
            for line in stream:
                match = re.match(r"(CONFIG_\w+)=(.*)$|# (CONFIG_\w+) is not set$", line.strip())
                if match:
                    values[match.group(1) or match.group(3)] = match.group(2) or "n"
        return values

    wanted = {}
    for fragment in d.getVar("ALBOX_KERNEL_FRAGMENTS").split():
        for name, value in symbols(os.path.join(d.getVar("WORKDIR"), fragment)).items():
            wanted[name] = (value, fragment)
    final = symbols(os.path.join(d.getVar("B"), ".config"))
    wrong = ["%s: %s wants %s, the kernel has %s" % (name, fragment, value, final.get(name, "n"))
             for name, (value, fragment) in wanted.items() if final.get(name, "n") != value]
    if wrong:
        bb.fatal("Kernel config differs from the fragments:\n  " + "\n  ".join(wrong))
}
do_configure[postfuncs] += "albox_kernel_check_config"

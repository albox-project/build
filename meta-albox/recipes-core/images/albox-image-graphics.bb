SUMMARY = "Albox session Wayland development image"
LICENSE = "MIT"
require recipes-core/images/albox-image-essential.bb

ALBOX_BOOT_PROFILE = "dev"
# The board chooses it, and its WKS_FILE follows ALBOX_ROOTFS_FSTYPE.
ALBOX_ROOTFS_FSTYPE = "${ALBOX_GRAPHICS_ROOTFS_FSTYPE}"

IMAGE_INSTALL:append = " seatd wayland wayland-utils libinput libdrm libgbm mesa-megadriver libegl-mesa libgles2-mesa libxkbcommon xkeyboard-config ir-keytable ttf-dejavu-sans albox-dispatcher albox-compositor albox-launcher albox-launcher-smoke-tools albox-session-init albox-registry albox-install albox-syslog albox-clock"
# Libraries that many vendor apps need.
IMAGE_INSTALL:append = " jpeg"
# H.264 and friends with V4L2-Request hardware decode.
IMAGE_INSTALL:append = " ffmpeg"
# Bluetooth remotes and keyboards.
IMAGE_INSTALL:append = "${@' bluez5' if d.getVar('ALBOX_BLUETOOTH_SUPPORTED') == '1' else ''}"
inherit albox-spawn-table

# The milestone forbids privilege bits; recovery is root-only, so base account tools become root-only.
ALBOX_GRAPHICS_SUID_STRIP = "/bin/busybox.suid /bin/mount.util-linux /bin/su.shadow /bin/umount.util-linux /usr/bin/chage /usr/bin/chfn.shadow /usr/bin/chsh.shadow /usr/bin/expiry /usr/bin/gpasswd /usr/bin/newgidmap /usr/bin/newgrp.shadow /usr/bin/newuidmap /usr/bin/passwd.shadow"

albox_graphics_strip_privilege_bits() {
    for p in ${ALBOX_GRAPHICS_SUID_STRIP}; do
        f="${IMAGE_ROOTFS}$p"
        if [ -f "$f" ] && [ ! -L "$f" ]; then
            chmod ug-s "$f" || bbfatal "cannot strip $p"
        fi
    done
    left=$(find "${IMAGE_ROOTFS}" -xdev ! -type l -perm /6000 -print) || bbfatal "privilege scan failed"
    if [ -n "$left" ]; then
        bbfatal "setuid/setgid entries in session image: $left"
    fi
}
ROOTFS_POSTPROCESS_COMMAND:prepend = "albox_graphics_strip_privilege_bits; "


do_rootfs[depends] += "albox-registry-native:do_populate_sysroot"

albox_graphics_check_preferences() {
    albox-registry check --allow-nonroot-owner --apps-root "${IMAGE_ROOTFS}/usr/apps" "${IMAGE_ROOTFS}${sysconfdir}/albox-preference" || \
        bbfatal "preference declaration check failed"
}
ROOTFS_POSTPROCESS_COMMAND:append = " albox_graphics_generate_system_preference; albox_graphics_check_preferences; albox_graphics_check_identities; albox_graphics_check_ipc_policy; albox_graphics_check_broker_uid; "

# SGC belongs to albox-image-simple-graphics. It gets in here through
# `devtool build-image`, which adds the package of every workspace recipe.
albox_graphics_check_no_sgc() {
    found=$(sed -n '/^Package: .*sgc/p; /^Package: simple-graphics/p' "${IMAGE_ROOTFS}/var/lib/opkg/status") || bbfatal "cannot read the package status"
    found="$found$(find "${IMAGE_ROOTFS}/etc" -name '*simple-graphics*')"
    [ -z "$found" ] || bbfatal "SGC in the graphics image, build it with bitbake and not devtool build-image: $found"
}
ROOTFS_POSTPROCESS_COMMAND:append = " albox_graphics_check_no_sgc; "

ALBOX_BOOT_LAUNCHER_APP_ID ?= "com.albox.app.launcher"
do_rootfs[vardeps] += "ALBOX_BOOT_LAUNCHER_APP_ID"

albox_graphics_gate_tty1_getty() {
    inittab="${IMAGE_ROOTFS}${sysconfdir}/inittab"
    helper="${IMAGE_ROOTFS}${libexecdir}/albox/albox-tty1-getty"
    [ -f "$inittab" ] || bbfatal "missing inittab: $inittab"
    [ -x "$helper" ] || bbfatal "missing or non-executable tty1 getty gate: $helper"
    count=$(grep -Fxc 'tty1::respawn:/sbin/getty 38400 -' "$inittab" || true)
    [ "$count" -eq 1 ] || bbfatal "expected exactly one tty1 getty line in $inittab, found $count"
    sed -i "s|^tty1::respawn:/sbin/getty 38400 -$|::respawn:${libexecdir}/albox/albox-tty1-getty|" "$inittab" || \
        bbfatal "failed to rewrite tty1 getty line in $inittab"
}
ROOTFS_POSTPROCESS_COMMAND:append = " ${@'albox_graphics_gate_tty1_getty;' if d.getVar('ALBOX_BOOT_SPLASH_SUPPORTED') == '1' and d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo' else ''}"
do_rootfs[vardeps] += "ALBOX_BOOT_SPLASH_SUPPORTED"

python albox_graphics_generate_system_preference() {
    import os
    import re
    import tomllib

    root = d.getVar("IMAGE_ROOTFS")
    app_id = d.getVar("ALBOX_BOOT_LAUNCHER_APP_ID")
    if (not isinstance(app_id, str) or len(app_id.encode("utf-8")) > 64
            or not re.fullmatch(r"com\.albox\.app\.[a-z0-9-]+", app_id)):
        bb.fatal("invalid ALBOX_BOOT_LAUNCHER_APP_ID")
    manifest = os.path.join(root, "usr/apps", app_id, "app.toml")
    if (os.path.islink(os.path.dirname(manifest)) or not os.path.isfile(manifest)
            or os.path.islink(manifest)):
        bb.fatal("launcher app.toml is missing or a symlink: " + manifest)
    try:
        with open(manifest, "rb") as stream:
            declared_id = tomllib.load(stream).get("id")
    except (OSError, ValueError, UnicodeError) as error:
        bb.fatal("invalid launcher app.toml: " + str(error))
    if declared_id != app_id:
        bb.fatal("launcher app.toml id does not match ALBOX_BOOT_LAUNCHER_APP_ID")
    # Escape the value as a TOML basic string, including control characters.
    import json
    value = json.dumps(app_id, ensure_ascii=True)
    directory = os.path.join(root, d.getVar("sysconfdir").lstrip("/"), "albox-preference")
    os.makedirs(directory, exist_ok=True)
    with open(os.path.join(directory, "system.toml"), "w", encoding="utf-8") as stream:
        stream.write('["boot.launcher_app_id"]\n'
                     'type = "string"\n'
                     'default = ' + value + '\n'
                     'persistence = "persistent"\n'
                     'read = "private"\n'
                     'read_access = ["com.albox.system.dispatcher"]\n'
                     'write = []\n')
}

python albox_graphics_check_identities() {
    import glob
    import os
    import tomllib

    root = os.path.realpath(d.getVar("IMAGE_ROOTFS"))
    sysconfdir = d.getVar("sysconfdir").lstrip("/")
    identity_dir = os.path.join(root, sysconfdir, "albox-ipc-broker", "identity.d")
    passwd_uids = set()
    with open(os.path.join(root, sysconfdir, "passwd"), encoding="utf-8") as stream:
        for line in stream:
            parts = line.split(":")
            if len(parts) >= 3 and parts[2].isdigit():
                passwd_uids.add(int(parts[2]))
    broker_uid_path = os.path.join(root, sysconfdir, "albox-ipc-broker", "broker-uid")
    if not os.path.isfile(broker_uid_path) or os.path.islink(broker_uid_path):
        bb.fatal("missing or non-regular broker-uid file: " + broker_uid_path)
    try:
        with open(broker_uid_path, encoding="utf-8") as stream:
            raw_broker_uid = stream.read().strip()
    except OSError as error:
        bb.fatal("cannot read broker-uid: " + str(error))
    if not raw_broker_uid.isdigit():
        bb.fatal("invalid broker-uid value: " + repr(raw_broker_uid))
    broker_uid = int(raw_broker_uid)
    if broker_uid not in passwd_uids:
        bb.fatal("broker-uid not in image passwd: " + str(broker_uid))
    seen_uids = {broker_uid: "com.albox.system.ipc-broker"}
    for identity in sorted(glob.glob(os.path.join(identity_dir, "*.toml"))):
        try:
            with open(identity, "rb") as stream:
                declared = tomllib.load(stream)
        except (OSError, ValueError, UnicodeError) as error:
            bb.fatal("invalid broker identity: " + str(error))
        uid = declared.get("uid")
        if type(uid) is not int:
            bb.fatal("broker identity uid must be an integer: " + str(uid))
        if uid not in passwd_uids:
            bb.fatal("broker identity uid not in image passwd: " + str(uid))
        ident_label = declared.get("id") or identity
        if uid in seen_uids:
            bb.fatal(f"duplicate broker uid {uid} for {ident_label} and {seen_uids[uid]}")
        seen_uids[uid] = ident_label
        exe = declared.get("exe")
        if (not isinstance(exe, str) or not exe.startswith("/")
                or any(part in ("", ".", "..") for part in exe[1:].split("/"))):
            bb.fatal("invalid broker identity exe: " + str(exe))
        target = os.path.realpath(os.path.join(root, exe.lstrip("/")))
        if os.path.commonpath((root, target)) != root or not os.path.isfile(target) or not os.access(target, os.X_OK):
            bb.fatal("broker identity exe missing or non-executable: " + exe)
}

python albox_graphics_check_ipc_policy() {
    import glob
    import os
    import re
    import tomllib

    broker_id = "com.albox.system.ipc-broker"
    root = os.path.realpath(d.getVar("IMAGE_ROOTFS"))
    interface_dir = os.path.join(root, d.getVar("datadir").lstrip("/"), "albox-ipc", "interfaces")
    acl_dir = os.path.join(root, d.getVar("sysconfdir").lstrip("/"), "albox-ipc-broker", "acl.d")
    identity_dir = os.path.join(root, d.getVar("sysconfdir").lstrip("/"), "albox-ipc-broker", "identity.d")
    apps_dir = os.path.join(root, "usr", "apps")

    def load_toml(path, label):
        try:
            with open(path, "rb") as stream:
                return tomllib.load(stream)
        except (OSError, ValueError, UnicodeError) as error:
            bb.fatal(f"invalid {label} {path}: {error}")

    interface_files = sorted(glob.glob(os.path.join(interface_dir, "*.toml")))
    if not interface_files:
        bb.fatal("no IPC interface files found in " + interface_dir)
    interfaces = {}
    for path in interface_files:
        declared = load_toml(path, "IPC interface")
        service = declared.get("service")
        if not isinstance(service, str) or not service:
            bb.fatal("missing service in IPC interface: " + path)
        if service in interfaces:
            bb.fatal("duplicate IPC interface service: " + service)
        requests = declared.get("requests", {})
        events = declared.get("events", {})
        if not isinstance(requests, dict) or not isinstance(events, dict):
            bb.fatal("invalid requests/events in IPC interface: " + path)
        for op, req_spec in requests.items():
            if not isinstance(req_spec, dict):
                bb.fatal(f"invalid request spec for {service}.{op} in {path}")
            if "reply_fd" in req_spec and type(req_spec["reply_fd"]) is not bool:
                bb.fatal(f"reply_fd must be a bool for {service}.{op} in {path}")
        interfaces[service] = (set(requests.keys()), set(events.keys()))

    identity_ids = set()
    for path in sorted(glob.glob(os.path.join(identity_dir, "*.toml"))):
        declared = load_toml(path, "broker identity")
        ident_id = declared.get("id")
        if not isinstance(ident_id, str) or not ident_id:
            bb.fatal("missing id in broker identity: " + path)
        identity_ids.add(ident_id)

    acls = {}
    for path in sorted(glob.glob(os.path.join(acl_dir, "*.toml"))):
        declared = load_toml(path, "IPC ACL")
        service = declared.get("service")
        if not isinstance(service, str) or not service:
            bb.fatal("missing service in IPC ACL: " + path)
        if service == broker_id:
            bb.fatal("broker must not have an ACL file: " + path)
        if service in acls:
            bb.fatal("duplicate IPC ACL service: " + service)
        acls[service] = declared

    def check_pattern(pattern, ctx):
        if not isinstance(pattern, str):
            bb.fatal(f"invalid ACL pattern {pattern!r} in {ctx}")
        if pattern in ("any", "root", "com.albox.system.*", "com.albox.app.*"):
            return
        if len(pattern.encode("utf-8")) <= 64 and re.fullmatch(r"com\.albox\.system\.[a-z0-9-]+", pattern):
            if pattern == broker_id or pattern in identity_ids:
                return
            bb.fatal(f"ACL pattern references unknown system identity {pattern} in {ctx}")
        if len(pattern.encode("utf-8")) <= 64 and re.fullmatch(r"com\.albox\.app\.[a-z0-9-]+", pattern):
            manifest = os.path.join(apps_dir, pattern, "app.toml")
            if os.path.isfile(manifest):
                app = load_toml(manifest, "app manifest")
                if app.get("id") == pattern:
                    return
            bb.fatal(f"ACL pattern references unknown app {pattern} in {ctx}")
        bb.fatal(f"invalid ACL pattern {pattern!r} in {ctx}")

    for service, acl in acls.items():
        if service not in interfaces:
            bb.fatal(f"IPC ACL references unknown interface service: {service}")
        iface_reqs, iface_evts = interfaces[service]
        acl_reqs = acl.get("requests", {})
        acl_evts = acl.get("events", {})
        if not isinstance(acl_reqs, dict) or not isinstance(acl_evts, dict):
            bb.fatal(f"invalid requests/events in IPC ACL for {service}")
        for op, callers in acl_reqs.items():
            if op not in iface_reqs:
                bb.fatal(f"IPC ACL references unknown request op {op} for {service}")
            if not isinstance(callers, list):
                bb.fatal(f"IPC ACL request callers must be a list for {service}.{op}")
            for pattern in callers:
                check_pattern(pattern, f"{service}.requests.{op}")
        for op, rule in acl_evts.items():
            if op not in iface_evts:
                bb.fatal(f"IPC ACL references unknown event op {op} for {service}")
            if not isinstance(rule, dict) or not isinstance(rule.get("to"), list):
                bb.fatal(f"IPC ACL event rule must have list 'to' for {service}.{op}")
            for pattern in rule["to"]:
                check_pattern(pattern, f"{service}.events.{op}")

    for service, (iface_reqs, iface_evts) in interfaces.items():
        if service == broker_id:
            continue
        if service not in acls:
            bb.fatal(f"missing IPC ACL file for service: {service}")
        acl = acls[service]
        acl_reqs = set(acl.get("requests", {}).keys())
        acl_evts = set(acl.get("events", {}).keys())
        missing_reqs = sorted(iface_reqs - acl_reqs)
        missing_evts = sorted(iface_evts - acl_evts)
        if missing_reqs:
            bb.fatal(f"IPC ACL for {service} missing request ops: {missing_reqs}")
        if missing_evts:
            bb.fatal(f"IPC ACL for {service} missing event ops: {missing_evts}")
}

python albox_graphics_check_broker_uid() {
    import os
    import re
    import stat

    root = os.path.realpath(d.getVar("IMAGE_ROOTFS"))
    sysconfdir = d.getVar("sysconfdir").lstrip("/")
    libexecdir = d.getVar("libexecdir").lstrip("/")

    initd_path = os.path.join(root, sysconfdir, "init.d", "albox-ipc-broker")
    try:
        with open(initd_path, encoding="utf-8") as stream:
            initd_lines = stream.read().splitlines()
    except OSError as error:
        bb.fatal(f"cannot read {initd_path}: {error}")

    cmd_user = None
    for line in initd_lines:
        if line.startswith("command_user="):
            val = line.split("=", 1)[1].strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            cmd_user = val
            break
    if not cmd_user:
        bb.fatal("missing or empty command_user in albox-ipc-broker init script")

    match = re.fullmatch(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))", cmd_user)
    if match:
        var_name = match.group(1) or match.group(2)
        svc_sh_path = os.path.join(root, libexecdir, "albox", "albox-service.sh")
        try:
            with open(svc_sh_path, encoding="utf-8") as stream:
                svc_lines = stream.read().splitlines()
        except OSError as error:
            bb.fatal(f"cannot read {svc_sh_path}: {error}")
        resolved = None
        for line in svc_lines:
            if line.startswith(var_name + "="):
                val = line.split("=", 1)[1].strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                    val = val[1:-1]
                resolved = val
                break
        if not resolved:
            bb.fatal(f"cannot resolve {var_name} in albox-service.sh")
        cmd_user = resolved

    broker_user = cmd_user.split(":", 1)[0]
    if not broker_user:
        bb.fatal("empty broker user after stripping group")

    passwd_path = os.path.join(root, sysconfdir, "passwd")
    try:
        with open(passwd_path, encoding="utf-8") as stream:
            passwd_lines = stream.read().splitlines()
    except OSError as error:
        bb.fatal(f"cannot read {passwd_path}: {error}")

    uid_str = None
    for line in passwd_lines:
        parts = line.split(":")
        if len(parts) >= 3 and parts[0] == broker_user:
            uid_str = parts[2]
            break
    if uid_str is None or not re.fullmatch(r"[0-9]+", uid_str):
        bb.fatal(f"cannot resolve numeric UID for broker user {broker_user}")
    expected_uid = int(uid_str)

    broker_dir = os.path.join(root, sysconfdir, "albox-ipc-broker")
    if os.path.islink(broker_dir):
        bb.fatal("albox-ipc-broker directory must not be a symlink")
    broker_uid_path = os.path.join(broker_dir, "broker-uid")
    try:
        st = os.lstat(broker_uid_path)
    except OSError as error:
        bb.fatal(f"missing or unreadable broker-uid file: {error}")

    if not stat.S_ISREG(st.st_mode):
        bb.fatal("broker-uid must be a regular file")
    if stat.S_IMODE(st.st_mode) != 0o644:
        bb.fatal(f"broker-uid mode must be 0644, got {oct(stat.S_IMODE(st.st_mode))}")
    if st.st_uid != os.geteuid():
        bb.fatal(f"broker-uid owner must be {os.geteuid()}, got {st.st_uid}")

    try:
        with open(broker_uid_path, "rb") as stream:
            data = stream.read()
    except OSError as error:
        bb.fatal(f"cannot read broker-uid content: {error}")
    if not re.fullmatch(rb"[0-9]+\n?", data):
        bb.fatal(f"malformed broker-uid content: {data!r}")
    if int(data) != expected_uid:
        bb.fatal(f"broker-uid {int(data)} does not match expected {expected_uid}")
}

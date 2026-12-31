# Agent guide

This guide is the shared source of truth for coding agents in this repository.
Claude Code should follow it through [`CLAUDE.md`](CLAUDE.md). The human setup
and image overview is in [`README.md`](README.md).

## Workspace layout

- `meta-albox/` is the `albox` distribution and shared layer (priority 7,
  Scarthgap). It provides `albox-image-essential`, `albox-image-simple-graphics`, shared
  `dropbear` and `init-ifupdown` appends, and the
  `simple-graphics-controller` recipe. It also has the disk layouts, the overlay
  boot and the A/B update tools (`albox-upgrade`, `grow-data`,
  `albox-common-writer`) for the machines that include
  `conf/machine/include/albox-rootfs-layout.inc`. Its default build template is in
  `conf/templates/default/`.
- `meta-solovox/` is the Solovox Z8Pro BSP (priority 8; depends on `core`,
  `openembedded-layer`, and `albox`). It contains the `linux-solovox` 6.18 kernel,
  the prebuilt Ophub 6.18.53 kernel as a fallback,
  X98H U-Boot, Panfrost/KMSRO Mesa settings, WIC layout, hostname/fstab
  settings, and the `single` layout with its flash mode, applied to the
  albox-image-* images. `conf/machine/include/soc-allwinner-h618.inc`
  holds what every H618 board shares; `solovox-z8pro.conf` holds only what is
  particular to that board.
- `scripts/` contains `setup-layers.sh`, `yocto-docker.sh`, and
  `bitbake-mcp-init.sh`. `docker/Dockerfile` defines the Debian Bookworm host
  image `albox-yocto-host:scarthgap`.
- `poky/`, `meta-openembedded/`, `meta-raspberrypi/`, `meta-lts-mixins/`,
  `meta-clang/`, `meta-flutter/`, and `meta-openrc/` are git submodules: `.gitmodules` holds
  their URLs and the gitlinks hold the exact commits used by the build.
  `scripts/setup-layers.sh` only initializes/updates them; it has no pin table.
  The repository root is also the BitBake build directory: `conf/`,
  `downloads/`, `sstate-cache/`, `tmp/`, `cache/`, and `workspace/` live here
  and are ignored by git.
- Any sibling `alpine-build` repository is a separate workspace; do not modify
  it from this repository.

## Distro and build defaults

`meta-albox/conf/distro/albox.conf` defines Albox Linux 1.0, based on Poky, with
musl, IPK packages, `INIT_MANAGER = "openrc"`, and
`NO_RECOMMENDATIONS = "1"`. Yocto uses `PACKAGE_CLASSES = "package_ipk"` for
rootfs assembly; the target package manager is `opkg` with a populated status
database. The explicit `DISTRO_FEATURES` list is
`acl ext2 ipv4 ipv6 largefile multiarch opengl pcmcia usbgadget usbhost wayland bluetooth`;
it replaces Poky's defaults. Add a distro feature to that list when needed. The
distro removes `systemd` and `x11`.

Packages on the target are installed from `.ipk` archives with `opkg`. Use
packages built in this project; Alpine's main repositories can try to replace
Yocto's musl, BusyBox, or OpenSSL components and may leave the board unbootable.
HTTPS feeds require trusted certificates; the image includes `ca-certificates`.

The default template sets the weak defaults `MACHINE ??= "solovox-z8pro"` and
`DISTRO ??= "albox"`; it also enables `rm_work` through `INHERIT` in
`local.conf.sample`. Local build settings can override these defaults.

## Build workflow

Prefer the configured `bitbake-mcp` tools for recipe builds and devtool work.
The host configuration at `~/.config/bitbake-mcp.toml` points to this
repository's `scripts/bitbake-mcp-init.sh` and the repository root. Pass
`build_dir="<repo-root>"` (the absolute path of this checkout) explicitly to MCP tools, since an
already-running MCP server may have cached the old path. That script runs each
command in `albox-yocto-host:scarthgap`; its detached watchdog removes a
per-call container if the MCP client cancels the command. Use `job_wait` for a
detached job (typically commands taking over 50 seconds); do not retry a
`BUSY` response. Judge completion by `ok` and `exit_code`, and use the returned
digest/log to investigate failures. Never run `clean`, `cleansstate`, or
`cleanall` without explicit authorization.

For BitBake commands not exposed through MCP, start the manual container:

```sh
./scripts/setup-layers.sh
./scripts/yocto-docker.sh bash
set +u
TEMPLATECONF="$PWD/meta-albox/conf/templates/default" \
  source poky/oe-init-build-env .
set -u
```

This manual shell is appropriate for `bitbake-layers`, parse/dependency graph
inspection, environment inspection, and command-line machine overrides. Use
`MACHINE=raspberrypi5 bitbake ...` or `MACHINE=solovox-z8pro bitbake ...` to
switch boards without editing `local.conf`. `bitbake-mcp` uses the machine from
`conf/local.conf` because its Docker invocation does not pass `MACHINE`.
Keep board-specific recipes and overrides in the relevant BSP layer.

The host container ships `openssh-client` and mounts the host `~/.ssh`
read-only at `/home/builder/.ssh`; bitbake-mcp's `devtool_deploy_target` passes
`-c` (no host key checking) by default, so no known_hosts or agent socket is
needed. An interactive ssh from the manual shell cannot persist new host keys
(read-only mount, warning only) and deploys are unaffected because devtool uses
`UserKnownHostsFile=/dev/null`.

Useful non-building checks:

```sh
bitbake-layers show-layers
bitbake -p
MACHINE=solovox-z8pro bitbake -g albox-image-essential albox-image-simple-graphics
MACHINE=raspberrypi5 bitbake -g albox-image-essential albox-image-simple-graphics
```

Build an image through MCP with `bitbake_recipe(recipe="albox-image-simple-graphics")`
(or `albox-image-essential`). Never build an image with `devtool_build_image`: it
adds the package of every recipe in `workspace/`. Check output under
`tmp/deploy/images/<machine>/`. For Solovox graphics builds, the IPK
manifest names GBM `libgbm1` (renamed by `debian.bbclass`); expected graphics
packages also include `libegl-mesa`, `libgles2-mesa`, `mesa-megadriver`, and
`ttf-dejavu-sans`. Check repository changes with `git status --short`.

## Changing Albox component source

Change code in `albox-project` components (compositor, dispatcher, launcher and
the like) with `devtool modify <recipe>`, in `workspace/sources/<recipe>`. Do
not keep separate clones of those repositories. While a recipe is in the
workspace, `bitbake` builds it, and images, from that tree.

Keep it simple: do not bump `SRCREV`, `ALBOX_GIT_HASH` or the tests that repeat
them for each change. Update pins only when the human asks.

Until a change is pushed and pinned it exists only in `workspace/sources/`, so
commit it there and never delete that tree or run `devtool reset` and remove it
while it holds unpushed commits. devtool adds its own commit (`Add additional
submodule from SRC_URI`) to some trees; leave that commit out of a push. Pushes
need per-case permission.

## Vendor apps

A vendor app is never part of an image: the user installs it with
`albox-install`. The apps that ship in an image are first-party apps, and only
they have ids like `com.albox.app.<name>`. A vendor app uses the reverse domain
name of its vendor, for example `org.freedesktop.kmscube`. The tools do not
enforce this. Images contain no test apps: use an installed vendor app such as
kmscube, as the graphics smoke does.

The recipe is named after the app id and packages only `/opt/apps/<id>`: the
program (a binary, not a script) and an `app.toml` with `id`, `name`, `icon` and
`command`. `command` is a list: the full path of the program,
then its arguments. Prefer arguments to a patch. Its `[env]` table
of strings is the complete environment of the app: nothing else is set. A
Wayland app needs `WAYLAND_SOCKET = "3"`, the fd that holds its socket. The
values are literal, so write full paths below `/opt/apps/<id>`. Put variables
there, not in the code of the app. Do not inherit
`albox-app.bbclass`: it writes the older manifest, which the dispatcher refuses.

Build the ipk with `bitbake <id>`, copy it to the box and run
`albox-install install <file>`. The launcher shows the app at once.
`albox-install remove <id>` closes the app if it runs, then removes it. An app
draws in a Wayland window; the compositor holds the display.

The libraries of a vendor app:

- Link the app static if it can be. An app that draws cannot be fully static: it
  loads Mesa from the image.
- A library that only this app needs goes in `/opt/apps/<id>/lib`, never next to
  the program. Set `LD_LIBRARY_PATH` to that directory in `[env]`.
- A general library that many apps need, such as libjpeg, goes in the graphics
  image.

The stress tests `com.github.glmark2.glmark2`, `com.raylib.bunnymark` and
`com.raylib.mandelbrot`, and kmscube, show a performance overlay. It is
Mesa's, and `GALLIUM_HUD` in `[env]` turns it on.

## Submodule workflow

Clone with `git clone --recurse-submodules --shallow-submodules`, or clone and
run `./scripts/setup-layers.sh` once. The wrapper absorbs any standalone layer
clone in place, syncs the configured URLs and checks out the pinned gitlinks;
it does not re-download existing clones. Set local config
`git config status.submodulesummary true` to see submodule state in `git status`.

After `git switch` or `git merge --squash` changes a gitlink, run
`git submodule update --init --depth 1` (or `./scripts/setup-layers.sh`) before
building or checking `git status --short`. A stale submodule shows as
`M <layer>` until updated. `ignore = dirty` in `.gitmodules` keeps untracked
build output inside a layer out of the superproject status. Switching to a
branch predating T658 may need `git submodule deinit --all -f` first. To point a
layer at a fork, change its `url =` line in `.gitmodules`, run
`git submodule sync -- <layer>` (or the wrapper), then update that gitlink on the
branch.

## Known constraints and caveats

- The upstream Ophub URL for kernel `6.18.53.tar.gz` currently returns 404.
  This workspace has a SHA-256-verified copy in `downloads/6.18.53.tar.gz`
  and its `.done` metadata. Do not delete or tidy these downloads, including
  temporary files, or run `cleanall` on `linux-solovox-bsp`.
- `linux-solovox-bsp` is the fallback kernel: a monolithic recipe, not a
  kernel-class build. It packages the prebuilt kernel, DTBs and
  `/lib/modules/6.18.53-ophub` together. It provides the kernel virtual packages
  but does not produce `kernel-module-*` subpackages or support
  `KERNEL_MODULE_AUTOLOAD`.
- Both kernels install `/boot/Image` and `/boot/sun50i-h618-solovox-z8pro.dtb`,
  the names in the extlinux files. They must be regular files: `albox-upgrade`
  and `albox-duo-finalize.sh` refuse a symlink.
- The MBR disk ID is `ALBOX_DISK_ID` in the machine config (`abcd1234` for the
  Z8Pro). Files that need it say `@ALBOX_DISK_ID@` and their recipes inherit
  `albox-disk-id`; never write the ID itself in `meta-albox`. Do not change the
  ID of a released board: `albox-upgrade` refuses a disk with another ID.
- The `single` WIC layout and the `base-files` fstab must use the same rootfs
  UUID, `9f1c7a3e-5b21-4f8d-9a1c-7b2d4e6f8a90`.
- `simple-graphics-controller` is built from its pinned source and Cargo crate
  checksums using the pinned Scarthgap Rust layer in `meta-lts-mixins/`.
  It is included only in `albox-image-simple-graphics` for Solovox and started at
  boot by its OpenRC service; it is not in
  `albox-image-graphics` and not in the Raspberry Pi image.
- With `NO_RECOMMENDATIONS = "1"`, Raspberry Pi firmware packages are omitted.
  Accepting their license requires
  `LICENSE_FLAGS_ACCEPTED:append = " synaptics-killswitch"` in `local.conf`.

## Lessons learned (do not repeat these mistakes)

Each item is a defect or wrong turn that cost the human a flash or a reboot.
Rows: T-numbers in the board.

### Design rules
- **Common code lives once.** Put shared behavior in a common file (for example
  `meta-albox/recipes-core/images/albox-image-common.inc`) that platform and
  image recipes `require`. Never keep a copy on both sides. When making
  something common, edit both ends in the same row and add a test that fails if
  a copy returns. T636 (MP) and T638 (non-MP) each carried a copy of the boot
  cleanup, the copies drifted, and the non-MP copy removed the proc/sysfs
  mounts.
- **Shared images name no board.** Recipes in `meta-albox/recipes-core/images/`
  read capability variables (`ALBOX_OVERLAY_SUPPORTED`,
  `ALBOX_GRAPHICS_ROOTFS_FSTYPE`, `ALBOX_SGC_SUPPORTED`) that the machine config
  sets. Never add a machine override or a `MACHINE` check there. To add a board,
  follow "Add a board" in `README.md`.
- **Non-MP uses the same architecture as MP.** Same initramfs, read-only lower
  rootfs, writable overlay on the data partition, `/home` and `/root` from
  data, same lower-ID and upgrade flow. They differ only in configuration and
  service defaults (Dropbear on or off, root password, reset tooling defaults).
  No non-MP-only boot code and no interim persistence helpers. nftables is on
  in both.
- **Everything written after boot lives in the data overlay, not in the
  rootfs**, so a rootfs change keeps user data. Persistent identity (SSH host
  key) needs a stable data path because MP overlay uppers are keyed by the lower
  ID and go dormant when the rootfs changes.
  At boot `overlay_carry_identity` copies the machine ID and a root password
  that was set from the root that ran last. Every other change made by hand in
  `/etc` stays with its image.
- **Flash mode is still used for the single-rootfs layout.** `albox-upgrade`
  covers only the duo (A/B) layout, so flash-mode rows are not obsolete.
- **Two images, two flavours; do not mix them.** SGC packages
  (`simple-graphics-controller`, everything named `*sgc*`, the Flutter SGC
  runners) belong only in `albox-image-simple-graphics`. The Wayland stack
  (seatd, the Albox compositor, dispatcher, registry, launcher and session init)
  belongs only in `albox-image-graphics`. What works in only one image stays in
  that image. Simple graphics is not maintained for now, and was not tested with
  eudev.
- **Analyze first.** Every defect, reopen or fix goes analyst, then
  counter-analyst, then coder. The manager never sends a quick fix straight to
  the coder. Each quick fix this session introduced the next defect.

### Test hygiene
- **Only image-build verification tests belong in this repository.** Keep tests
  limited to image contents and layout, partitions and WIC geometry, artifact
  names and manifests, rootfs/overlay/boot-asset layout, recipe pins and build
  QA flags, package lists, build-time checks, upgrade artifact checks, OpenRC
  packaging/init-script contracts (`openrc_run.sh` covers image/boot/packaging
  scripts and `.initd` contracts, not daemon or application logic), and
  layer-setup tooling (`scripts/test_setup_layers.py`).
- **No application or service behavior tests in this repo.** Tests that exercise
  daemons, IPC/broker behavior, dispatcher/compositor/launcher simulations,
  uinput/helper logic, or `albox-install` relocation belong in the owning
  service repository (`albox-compositor`, `albox-dispatcher`, `albox-launcher`,
  `albox-ipc`, `albox-registry`, `albox-install`, `albox-flutter-plugins`).
  Yocto-owned tooling (`albox-common-writer`, `albox-upgrade`, `flash-mode`,
  `scripts/board-debug.sh`) has no separate service repository; verify it with
  image/WIC/artifact checks and on-board proofs (such as
  `scripts/on-board/smoke_graphics_z8.sh` or `albox-upgrade --test`), never with
  logic simulations or Python stub harnesses in this repo.
- **Reuse or modify before adding a test.** Before creating a new test file or
  case, check existing tests under the recipe,
  `meta-albox/recipes-core/images/tests/`, and `meta-solovox/tests/`; extend or
  modify the existing check instead of adding a parallel file. Never add
  privileged Docker or host `/dev/loop` tests.

### Boot and init
- **OpenRC runs the services** (`INIT_MANAGER = "openrc"`), on top of BusyBox
  init. `/etc/inittab` holds only OpenRC and the login prompts: no mounts and no
  daemons there. `ALBOX_RUNLEVEL_*` in the `openrc` append is the complete list
  of base services; every other service is enabled by its own package.
- **A new daemon is a new service**: `<name>.initd` in its recipe, `inherit
  openrc`, `OPENRC_SERVICES` and `OPENRC_AUTO_ENABLE`. Use
  `supervisor=supervise-daemon` for restarts and set `retry` with a KILL, because
  the default never kills a daemon that ignores TERM. Albox daemons source
  `albox-service.sh` and `need albox-ipc-broker`.
- **"Started" must mean ready.** OpenRC starts the services that `need` this one
  as soon as it returns, so wait for the socket in `start_post`.
- **Never `need net`.** A board without a cable or DHCP would lose the service.
- **Service output goes to syslog.** `albox-service.sh` does this for the Albox
  daemons; another supervised service sets `output_logger` and `error_logger`,
  and `use logger`. Read it on the board in `/run/log/messages` (root only, at
  most about 5 MiB with the older files). It is on the data partition, or in RAM
  when that is not mounted.
- **The board has no battery clock.** `albox-clock` starts at the last saved time
  or the image build time, then `ntpd` steps to the network time. So wall time
  can jump by weeks while services run: use monotonic time for timeouts.
- **Time zone:** the default is `DEFAULT_TIMEZONE` in `albox.conf`. On the board
  `albox-timezone Asia/Tokyo` changes it. The choice is on the data partition and
  is applied at boot, so it survives updates; a change made by hand in `/etc`
  does not.
- **Do not enable OpenRC's own `root` service.** It remounts every `fstab` entry
  and so turns the overlay root read-only; ours replaces it.
- **eudev manages `/dev`**; the rules are in `90-albox.rules`. libinput and the
  compositor learn about new devices only from udevd's messages. BusyBox `mdev`
  sends none, so use it only in the initramfs. On the root filesystem `mdev -s`
  would reset the modes of every device node.
- **`meta-openrc` appends are masked with `BBMASK`** in `albox.conf` where this
  layer has its own. Check the mask when you update that layer.
- **If `/sys` is not mounted, Mesa cannot read device info** and glmark2
  silently falls back to softpipe. Always check `mount | grep sysfs` before
  blaming the GPU driver.
- **Panfrost is a module (`CONFIG_DRM_PANFROST=m`)** and nothing loaded it at
  boot. udev loads the modules of the devices it finds; the
  `modules` service also reads `/etc/modules-load.d/`.
- **Hardware graphics proof means `GL_RENDERER: Mali-G31 (Panfrost)` and a
  score** (about 140 for `glmark2-es2-drm -b build`), never softpipe.
  `glmark2` is only in `albox-image-simple-graphics`. There
  `simple-graphics-controller` holds DRM master of `card0`, so stop it
  (`rc-service simple-graphics-controller stop`), run glmark2, start it again.
- **`albox-upgrade` rewrites only `LINUX`/`FDT`/`INITRD` lines that already
  exist in the target `extlinux` label.** MP images have an `INITRD` line, old
  non-MP images had none, so upgrading between them fails. This disappears once
  both images share the same boot chain (T640).
- **wic:** the duo layout needs `--no-fstab-update` so wic does not rewrite
  the fstab. Duo `fstab` must be slot-neutral: no `/rootfs-B`, one `LABEL=data`,
  one `LABEL=boot`.

### Shell scripts and services in images
- **This image's BusyBox has no `install` applet.** Do not use `install` in
  scripts that run on the target. Use `mkdir -p`, `chmod`, `umask`.
- **Never let a helper abort a service start.** A `start_pre` that returns
  non-zero stops the start: one missing command in it and SSH never comes up
  (`install: not found`). Key-path helpers always fall back (for example
  `/run/dropbear`) and the service still starts.
- **Tests must execute generated scripts**, under the image's BusyBox with a
  fake `/proc/mounts` and `/mnt/data`, for the present, missing and broken
  cases. A test that only greps the generated text missed this bug. For a
  service, use `meta-albox/recipes-init/openrc/tests/openrc_run.sh`.
- **The root filesystem is read-only**, so `/run` is a tmpfs: anything written
  to `/run` is regenerated every boot (this is why the Dropbear host key
  changed each boot).

### Firewall (nftables, T632)
- The rate-limited echo-request rules must come before
  `ct state established,related accept`: an ICMP echo with the same id is
  ESTABLISHED in conntrack and would bypass the limit.
- Keep `ct state invalid drop`, name the three ICMPv6 ND types, accept only
  DHCPv4/DHCPv6 replies, loopback and `tcp dport 22`.
- Load `nf_tables nft_ct nft_limit`, run `nft -c -f` before `nft -f`, start
  before networking. No `linenoise` recipe: use
  `PACKAGECONFIG:pn-nftables = "mini-gmp readline"`.

### Build, flash, proof

- **Never change boot files on a board by hand. No exceptions without the
  human's yes, asked for that exact change.** This covers everything under
  `/boot` (kernel, DTB, initramfs, slot selector, boot env, extlinux), a
  slot's root image and the raw boot device. Install only with a plain
  `albox-upgrade <url>`: no fake `reboot` on `PATH`, no file swapped before,
  during or after it, no kernel carried over from another image, no guard
  appended to an initramfs. Nothing on the board prevents any of this: root
  over SSH can write all of it. If an install is refused, or an image seems
  unsafe to boot unattended, stop, say so and let the human decide. A hand-made
  change leaves the slot unlike its image, and the next upgrade is refused.
- **Build with ONE `bitbake` invocation.** Two (`-f -c rootfs`, then the
  image) leave `/etc/albox-platform/build` older than the deploy stamp and confuse the
  reviewer and the human.
- **Flash straight from `tmp/deploy/images/solovox-z8pro/`.** The `.wic` and
  `.wic.bmap` symlinks point at the latest build. Do not stage copies of the
  image anywhere. Never write to the host system disk (for example `nvme0n1`).
- **A board proof is the manager's job.** Reviewer sandboxes cannot run the
  board ssh expect script. The coder must not claim "ran-goal" without staging
  and the checks it lists. The manager posts the on-board result as a row
  comment and the reviewer then closes the row.
- **Never run privileged docker tests that touch the host `/dev`** and never
  change `/dev` permissions: the human had to reboot three times after a
  container set `/dev` to mode 600 (T622, T623). Tests that need devices go
  through the sandboxed qemu path.
- **Update the board by OTA, without asking.** When a board check needs a new
  image, install it with `albox-upgrade` and reboot; the human has given
  standing permission for both. Wait until no other seat is using the board,
  because the reboot drops anything it runs from tmpfs. This covers the duo
  (A/B) layout only: writing a whole card still needs the human.
- **Do not guess a boot is clean.** The manager cannot see the serial console;
  ask the human to read the first lines of console output after each flash.
- **Guard every bmap flash with the actual block device.** Check `lsblk` with the
  card inserted to identify its device, then run
  `test -b /dev/<disk> && sudo bmaptool copy --bmap <image>.wic.bmap <image>.wic /dev/<disk>`;
  never write to the host system disk (for example `nvme0n1`). A typo or non-block target can make `bmaptool`
  silently create a regular file in `/dev`, finish in a fraction of a second,
  and leave the board on its old image. After flashing, verify `/etc/albox-platform/build`
  on the board. If `ls -l /dev/sd*` shows a disk-named entry beginning with `-`,
  it is a regular file and should be removed.
- **Inspect the deploy WIC before asking anyone to flash it.** Use `debugfs` to
  stat files that must be present or absent and read `/etc/albox-platform/build` from the
  WIC root filesystem, so the requested flash is tied to the intended build.
- **Treat `git diff --check` reports in patch files carefully.** Space-before-tab
  on unified-diff context lines in `.patch` or patch-like files can be a false
  positive because the leading space is part of the patch format.
- **Write image metadata during rootfs postprocessing.** Writing a file inside
  `do_image` can change a task input while BitBake reparses and cause basehash-
  change errors; generate such files in rootfs postprocessing instead.
- **Do not run the existing privileged QEMU/loop harnesses.** Their Docker
  containers are privileged and can touch host `/dev`; use the safe replacement
  tracked by T646.
- **Keep the shared checkout single-writer.** Only one coder or reviewer may
  work in the shared repository checkout at a time. The manager keeps the checkout
  on `main` whenever no row holds a task branch.

### Process (agentboard)
- Implementation turn cap: it counts per analyst turn. Branch
  `task-<id>-analyst-<n>-implement-<m>`: only `m` for the current `n` counts. A
  coder that counts old branches stops wrongly.
- An agent session that already finished a row ("completed, handed to
  reviewer") ignores a reopen of the same row. Start a fresh seat session for
  every reopen.
- Codex seats show an update dialog and a usage-limit stop; when Codex is out
  of quota fall back to agy (`gemini-4-hydrogen-low` coder,
  `gemini-4-neon-medium` reviewer). Roster: Codex analyst/counter-analyst Sol
  medium, Codex coder/reviewer Luna low.
- Watches fire on the manager's own comments and on a status the row already
  holds. Arm `wait` only for the states that mean something new.
- Pushes need per-case permission. Seats may fetch over ssh with the human's
  key but never push.
- Put all scratch work under `/scratch/<task-or-seat>/` (if configured on the host):
  worktrees, cloned or extracted trees, cargo target dirs (`CARGO_TARGET_DIR`),
  image or tarball scratch, logs and notes. This includes the board's scratch
  files: use `/scratch/agentboard/scratch/` where a seat skill says
  `/tmp/agentboard/scratch/`. Only if `/scratch` does not exist or is not
  writable, use `/tmp` and say so.
- Clean up throwaway worktrees and scratch trees when the task is done. A
  `git worktree add` under `/tmp` or the scratchpad, a cloned or extracted
  tree, a `target/` dir from a throwaway cargo build: remove it before the seat
  reports done, with `git worktree remove --force <path>` then
  `git worktree prune`, or `rm -rf` for plain scratch dirs. Check
  `git worktree list` is back to the main checkout. Full `/tmp` (tmpfs) has
  broken builds and ssh before; do not leave multi-GB trees behind. A
  reviewer or coder that cannot clean up says so in its report, with the path.

## Branches and pull requests

- Never push to `main` in this repository. Commit on a branch, push the branch
  and open a pull request against `main`. A GitHub ruleset rejects direct pushes
  for everyone, with no bypass; do not disable or work around it.
- This rule covers this repository only. The other Albox repositories accept
  direct pushes. The push permission rules above still apply everywhere.

## Git commit messages

- Use Conventional Commits: `type(scope): subject`, with `feat`, `fix`,
  `refactor`, `test`, `docs`, `build`, `ci` or `chore` as the type. The subject
  is imperative, lower case and short; the body says what changed and why.
- Never put a task or row id such as `T123` in a commit message (subject or
  body). Those ids belong to one developer's local agentboard; every other
  developer's checkout cannot resolve them. Describe the change in words.

# Black screen after a switch from 100 Hz to 60 Hz

| | |
| --- | --- |
| Seen | The screen stays black after a live switch from 3440x1440@100 to 3440x1440@60 |
| Cause | **Not found.** One guess below. |
| Fix | None. Going back to 100 Hz brought the picture back. |

This is an open issue. The file shows how to start on such a problem.

## What we saw

The compositor accepts a mode from its environment, `ALBOX_DRM_MODE=3440x1440@60`.
After a restart of the compositor with this setting:

- the monitor showed nothing,
- the kernel reported the mode, the connector and the page flips as normal,
- there was no error in the log.

It happened once, on kernel 6.18.53. We put the old mode back at once and did not
repeat it.

## How to guess the cause

"The kernel says it is fine" only means that the software state is fine. The
kernel can't see the picture. Go along the path and ask where it stops:

```text
compositor --> kernel mode setting --> pixel clock --> HDMI output --> cable --> monitor
   fine             reports fine            ?              ?                        ?
```

So the likely places are behind the kernel's own state: the pixel clock, the HDMI
settings, or the monitor.

**The guess:** HDMI needs a different signal above a pixel clock of 340 MHz
(*scrambling*, and a different clock ratio). The two modes are on different
sides of this limit:

| Mode | Pixel clock | Side |
| --- | --- | --- |
| 3440x1440@100 | 543.5 MHz | above 340 MHz |
| 3440x1440@60 | not noted | below 340 MHz |

If the box or the monitor keeps the old setting after the switch, the monitor
can't read the signal. **Nobody has tested this.**

## How to debug it

Tell the person at the screen first, and keep an SSH connection open so that you
can go back. Do one step at a time:

1. **Boot in the 60 Hz mode** instead of switching to it. If the picture is there,
   the mode works and the *switch* is broken.
2. **Turn the monitor off and on** (or unplug HDMI) while the screen is black. If
   the picture comes back, the monitor needed a new start of the link.
3. **Switch between two modes on the same side** of 340 MHz. If that works, and
   only crossing the limit fails, the guess gets much stronger.
4. **Try another monitor.** If it works there, compare what the monitors need.
5. Only then read the HDMI registers or the driver code.

Look at the state the kernel has at each step:

```sh
cat /sys/class/drm/card0-HDMI-A-1/status /sys/class/drm/card0-HDMI-A-1/enabled
cat /sys/class/drm/card0-HDMI-A-1/modes
dmesg | grep -iE "hdmi|sun4i|drm"
```

## What to remember

- Use step 1 for every "black after a switch": it separates the *mode* from the
  *change*.
- Do not use a mode switch as a test for something else. We did, to look for the
  cause of [the flicker](picture-slips-sideways.md), and lost the result.

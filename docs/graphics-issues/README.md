# Graphics performance issues

One file for each graphics performance issue we had on the TV box. They are
written for learning: what we saw, how to guess the cause, how to test the guess,
and which guesses were wrong.

Each file says what was **measured** and what is only a **guess**. Results belong
to the kernel, screen mode and image named there, so measure again before you
compare.

| Issue | In one line | State |
| --- | --- | --- |
| [Software rendering](software-rendering.md) | The launcher took 28 s per frame, because it could not open the GPU | Solved |
| [Frames wait for a timer](frames-wait-for-a-timer.md) | Choppy animation while the CPU was almost idle | Solved |
| [Launcher GPU cost](launcher-gpu-cost.md) | The GPU redrew a still background in each frame | Improved |
| [One long frame](one-long-frame.md) | Good average, but a visible hitch at the end of an animation | Solved |
| [The picture slips sideways](picture-slips-sideways.md) | The display ran out of pixels while the GPU was busy | Solved |
| [Compositor frame copy](compositor-frame-copy.md) | Every full-screen frame was copied once more. Without the copy, kmscube is 2.3 times as fast | Solved |
| [Slower with the display IOMMU](display-iommu-slowdown.md) | One device tree setting cost kmscube 5.6% of its speed | Improved |
| [Black screen after a mode switch](black-screen-after-mode-switch.md) | 100 Hz to 60 Hz gives no picture | Open |
| [Slower first frame](slower-first-frame.md) | 7.4 s against 5.9 s, maybe only noise | Open |

`albox-compositor` has a shorter list of its own problems in
[`docs/problems.md`](https://github.com/albox-project/albox-compositor/blob/main/docs/problems.md).

## The path of a frame

```text
app (CPU)  ->  GPU draws  ->  compositor (CPU)  ->  GPU copies  ->  display reads  ->  HDMI
```

A frame is late if *any* step is late. Debugging means to find which one. Don't
improve a step before you know that it is the slow one.

The time for one frame depends on the refresh rate: 16.7 ms at 60 Hz, 10 ms at
100 Hz. The app and the compositor share the GPU, so their GPU times add up.

## From the symptom to the first guess

| You see | Check first |
| --- | --- |
| Extremely slow, one CPU core at 100% | [Software rendering](software-rendering.md) |
| Choppy, CPU idle, GPU time small | [Waiting](frames-wait-for-a-timer.md): timers, events, vblank |
| Choppy, CPU idle, GPU time close to the frame time or above it | [GPU cost](launcher-gpu-cost.md) |
| Smooth, but with single hitches | The [longest frame](one-long-frame.md), not the average |
| Broken picture: shifted, torn, flickering | The [shape of the bad picture](picture-slips-sideways.md) |
| No picture, no error | The [mode and the HDMI link](black-screen-after-mode-switch.md) |
| A bit slower after a change | [Is it real?](display-iommu-slowdown.md) Repeat it |

## The checks, in order

### 1. Is the GPU used at all?

```sh
grep -oE 'panfrost_dri|swrast_dri|renderD128' /proc/<pid>/maps | sort | uniq -c
ls -l /dev/dri
```

`panfrost_dri` is good. `swrast_dri` means that the CPU draws. Newer Mesa versions
can use one shared library for all drivers. Then check the renderer name that the
program prints: `Mali-G31 (Panfrost)` is good, `softpipe` or `llvmpipe` is not.

### 2. Which step is slow?

The daemons write timing lines when debugging is on. See
[board-debug.md](../board-debug.md) for all of them.

```sh
export ALBOX_BOARD=<board>
scripts/board-debug.sh enable       # then wait more than 1 s
scripts/board-debug.sh clear
scripts/board-debug.sh keys "Menu"
scripts/board-debug.sh logs 'FRAME_STATS|PRESENT_STATS|PIPELINE_STATS'
scripts/board-debug.sh disable
```

These limits are for 60 Hz:

| In the log | Meaning |
| --- | --- |
| `sync` median above 10 ms | The GPU is the limit |
| `cb_commit` above 12 ms | The app is slow to answer. This can also be a wait for the GPU: compare `render_ms` |
| `commit_render` above 17 ms | The compositor starts late: a missed wake-up or an earlier flip |
| `queue_flip` above 17 ms | The frame was queued too late for the next refresh |
| About two flips for each commit | The same picture is shown twice |

`render_ms` is only the CPU time to *prepare* the drawing. It says nothing about
the GPU.

### 3. How much GPU time does each process use?

Panfrost counts it for each process. The counters are off by default:

```sh
P=$(find /sys/devices -name profiling | grep gpu)
echo 1 > "$P"
grep -hE 'drm-client-id|drm-engine' /proc/<pid>/fdinfo/*    # before
# run the animation here
grep -hE 'drm-client-id|drm-engine' /proc/<pid>/fdinfo/*    # after
echo 0 > "$P"
```

The values are nanoseconds. Subtract, then divide by the number of frames that
were drawn in that time. Count a client id that appears twice only once.

If two programs use the GPU at the same time, their times can overlap and include
waiting. Add them up: if the sum is more than the frame time, don't read them as the
cost of each program.

### 4. Is the display keeping up?

[`tools/mbus.c`](tools/mbus.c) counts the frames in which the display ran out of
pixels, and the real number of new pictures per second (H618 only):

```sh
aarch64-linux-gnu-gcc -static -O2 -o mbus tools/mbus.c   # any aarch64 compiler
scp mbus root@<board>:/tmp/
ssh root@<board> /tmp/mbus uf 10
```

### 5. Does anything run when nothing moves?

Read the CPU time of a process twice, more than a minute apart, so that the clock
on the screen changes at least once:

```sh
awk '{print $14 + $15}' /proc/<pid>/stat    # ticks, usually 100 per second
```

## Rules that saved us time, or would have

1. **Describe before you name.** "Tearing" was the wrong word for a shifted
   picture, and it cost us three useless patches.
2. **Write the guess as a test.** "If this is right, then changing X makes Y go
   away." If you can't name X and Y, it is not a guess yet.
3. **Do the cheapest test that can prove you wrong.** A `chmod` or a register
   write on the running box takes a minute. An image takes much longer.
4. **Change one thing at a time**, then change it back. The problem must return.
5. **Check that a counter can count.** We read "0 ms" from a counter that never
   had a sample, and believed it.
6. **Look at the longest frame and the mean**, not only the median.
7. **Repeat both sides.** One run before and one run after proves little.
8. **The next limit is behind the one you fix.** Timer, then GPU cost, then the
   long frame, then the copy: each fix showed the next.

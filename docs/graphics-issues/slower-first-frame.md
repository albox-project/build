# The first frame comes later with the new kernel

| | |
| --- | --- |
| Seen | The launcher's first picture took 7.4 s with kernel 6.18.71, and 5.9 s with 6.18.53 |
| Cause | **Not investigated.** It may be only noise. |
| Fix | None |

This file shows how to decide if a number is worth your time.

## Is it real?

There is **one run** for each kernel. An earlier test on the *old* kernel had three
runs of the same image:

```text
7.33 s    5.40 s    5.40 s
```

One image on one kernel already differs by almost 2 s. So 7.4 against 5.9 proves
nothing yet.

In that row the first run is the slow one. A likely reason is that files come from the
SD card in the first run, and from memory later. That is a guess. If it is right, you
must compare first runs with first runs.

## How to measure it

The graphics smoke test prints the time from the start of the compositor to the first
launcher picture. It takes over the screen while it runs
([how to run it](../../scripts/on-board/README-graphics-smoke.md)):

```text
FIRST_FRAME_DELTA ms=...
```

1. Take five runs on each kernel, each one right after a reboot.
2. Alternate the kernels, as in [the IOMMU test](display-iommu-slowdown.md).
3. Compare the lowest and the highest values too. If the ranges overlap a lot, stop
   here.

## If it is real: where does the time go?

Cut the start into parts and find the one that grew:

| Part | How to see it |
| --- | --- |
| Reading files | Run it twice without a reboot. If only the first run is slow, it is the SD card |
| Loading the GPU driver | `dmesg \| grep -i panfrost`: the time stamps |
| Compiling shaders, loading images | CPU time of the launcher in `/proc/<pid>/stat` |
| Drawing | GPU time per process, see the [start page](README.md#3-how-much-gpu-time-does-each-process-use) |

Check the renderer first. A very slow first frame was once
[software rendering](software-rendering.md), but that took more than 30 s.

## Also seen once

In the same test the kernel logged **one GPU fault** around the time when the
compositor was stopped. It did not come back in the second run. If you see it again,
save the full `dmesg` line and what was closing at that moment. One guess is that a
buffer is freed while the GPU still uses it. Nobody has checked this.

## What to remember

- One run is an observation, not a result.
- Know the normal spread before you compare two numbers.
- Write down small oddities with their date. The second time, they are a pattern.

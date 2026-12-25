# The compositor copies every full-screen frame

| | |
| --- | --- |
| Seen | Every frame costs about 7 ms of GPU time in the compositor, even if one app fills the screen |
| Cause | The display can't read the app's picture, so the compositor copies it. **Proven.** |
| Fix | Not finished. The display must show the app's buffer directly (*direct scanout*). |
| Measured on | Kernel 6.18.53, 1720x1440 at 60 Hz, December 23 |

## Background

A compositor puts several windows together into one picture. If one app covers the
whole screen, there is nothing to put together. The display could read the app's
buffer directly and save the copy.

## How to guess the cause

Look at the GPU time of *both* processes. The launcher needed 20 ms, and the
compositor another 7 ms. For a full-screen window the compositor has no real work,
so its time is the cost of the copy.

The cost grows with the number of pixels. 3440x1440 has twice as many as 1720x1440,
so about 14 ms is *expected* there. This was not measured. At 100 Hz a frame has only
10 ms.

## Why doesn't the display just read the buffer?

Three things must fit. Test them one by one:

| Condition | On this box | How we know |
| --- | --- | --- |
| The buffer is in one piece of memory | The GPU's buffers are scattered in small pages | **Measured:** 0 of 4 GPU buffers accepted, 4 of 4 buffers in one piece |
| The pixel layout is plain (*linear*) | Apps use blocks of 16x16 pixels | Measured: logged buffer format |
| The compositor offers the buffer to the display | The library refuses app buffers | Read in the code |

[`tools/scanout-import.c`](tools/scanout-import.c) does the first test. It makes four
buffers on the GPU and asks the display to accept them. It shows nothing on the
screen:

```sh
/tmp/scanout-import 3440 1440
```

## What we found so far

- **An IOMMU solves the first condition.** It is a translation table between a device
  and memory: scattered pages look like one piece. With it switched on for the
  display, 4 of 4 GPU buffers are accepted, with no page faults. But it had a side
  effect: [kmscube got 5.6% slower](display-iommu-slowdown.md).
- **"A linear layout makes drawing slower" was wrong.** The launcher needed
  19.94 / 19.90 / 19.91 ms (normal / linear / normal). Measuring the normal case
  *twice* shows that the box did not change in between.
- **Apps are not told the screen size.** Only the launcher is. A buffer with another
  size can't be shown directly, so this must be fixed first. Found in the code.

## What is left

The kernel setting, then the screen size for all apps, then the compositor change.
The expected gain is a calculation, not a measurement: 45-48 instead of 35 frames per
second for the drawer, 39-42 instead of 31 for the grid.

## What to remember

- Ask of each step: is this work needed at all? Removing it is better than making it
  faster.
- "Not supported" has a reason. Split it into conditions and test each one alone.
- Measure the unchanged case before *and* after the change.

# The compositor copies every full-screen frame

| | |
| --- | --- |
| Seen | Every frame costs about 7 ms of GPU time in the compositor, even if one app fills the screen |
| Cause | The display can't read the app's picture, so the compositor copies it. **Proven.** |
| Fix | The display shows the app's buffer directly (*direct scanout*). kmscube: **58.8 instead of 26 frames per second.** |
| Measured on | The cause: kernel 6.18.53, 1720x1440 at 60 Hz, December 23. The fix: kernel 6.18.71, 3440x1440 at 100 Hz, December 25 |

## Background

A compositor puts several windows together into one picture. If one app covers the
whole screen, there is nothing to put together. The display could read the app's
buffer directly and save the copy.

## How to guess the cause

Look at the GPU time of *both* processes. The launcher needed 20 ms, and the
compositor another 7 ms. For a full-screen window the compositor has no real work,
so its time is the cost of the copy.

The cost grows with the number of pixels. 3440x1440 has twice as many as 1720x1440,
so about 14 ms was *expected* there. Later we measured about 22 ms for each picture
with kmscube. That number can include waiting, because kmscube uses the GPU at the same
time. At 100 Hz a frame has only 10 ms.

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
  size can't be shown directly, so this had to be fixed first. Found in the code.

## The fix

1. **Kernel:** the display reads memory through the IOMMU, with
   [prefetch off](display-iommu-slowdown.md).
2. **Compositor:** it tells every app the screen size, and asks apps for a linear
   layout.
3. **Compositor:** if one app covers the screen and its buffer has the size and line
   length of the compositor's own buffers, the display gets that buffer. Every other
   buffer is still copied. At start, the compositor tests if the display accepts GPU
   buffers. If not, it copies everything, as before.

## Did it help?

To test only the compositor, we kept the kernel and the image, and exchanged one
program. New and old compositor took turns, 60 s for each run:

| Compositor | kmscube, frames per second | Shown without a copy | Frames with missing pixels |
| --- | --- | --- | --- |
| Old | 25.8, 26.0, 26.0 | none | 0 of 17981 |
| New | 58.8, 58.8, 58.9 | all | 0 of 17985 |

- **GPU time of the compositor:** 0 while kmscube runs. With the old one it was about
  22 ms for each picture.
- **Why more than the copy time?** One frame went from 38.5 to 17 ms, which is close to
  those 22 ms. The app and the copy had to share one GPU.
- **Switching** 20 times between two apps and the launcher gave no missing pixels.
  Each compositor restart gives one bad frame, with the old compositor too.

The launcher gained too. Three rounds each, image 20261225173513, 3 tiles:

| Mean time for each picture | Old | New |
| --- | --- | --- |
| Drawer opens and closes | 66 ms | 45 ms |
| Moving in the app grid | 60 ms | 39 ms |

The launcher itself needs about 44-48 ms of GPU time for each picture, so its
[own drawing](launcher-gpu-cost.md) is the next limit.

Not tested: video playback, HDMI unplug, other screen modes and runs of many hours.

## What to remember

- Ask of each step: is this work needed at all? Removing it is better than making it
  faster.
- "Not supported" has a reason. Split it into conditions and test each one alone.
- Measure the unchanged case before *and* after the change.

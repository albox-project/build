# kmscube is 5.6% slower with the display IOMMU

| | |
| --- | --- |
| Seen | kmscube draws 23.8 instead of 25.2 frames per second with one new device tree setting |
| Cause | Mostly the IOMMU's *prefetch* for the display. **Shown by switching it off and on.** A small part is not explained. |
| Fix | A kernel patch that switches this prefetch off, in [PR 15](https://github.com/albox-project/build/pull/15) . Built and booted on the box: kmscube runs at 26 frames per second with the frame copy, and at 58.8 [without it](compositor-frame-copy.md). |
| Measured on | Kernel 6.18.71, 3440x1440 at 100 Hz, December 25 |

## Background

The [frame copy](compositor-frame-copy.md) can only go away if the display reads
memory through the IOMMU. The setting itself worked: the display accepted all GPU
buffers, with no page faults and no [missing pixels](picture-slips-sideways.md) in
300 s. But the frame rate went down a little, and nothing should have become slower.

## First question: is it real?

The first comparison was one run without the setting and two with it. A difference of
5.6% can also come from heat, another clock speed or something in the background.

So we alternated, with a reboot between the rounds, and noted the temperature and the
GPU clock each time:

| Round | Setting | 5 runs of 60 s |
| --- | --- | --- |
| 1 | on | 23.8 |
| 2 | off | 25.2 |
| 3 | on | 23.8 |
| 4 | off | 25.2 |

Ten runs each, and no overlap. Temperature and clock were the same. **It is real.**

The order on, off, on, off matters. With "all off, then all on", a box that slowly
gets warm would look like a slower setting.

## The first guess

Turn the difference into time per frame:

```text
1000 / 25.2 = 39.7 ms        1000 / 23.8 = 42.0 ms        difference 2.3 ms per frame
```

Then ask: *what did the setting change, apart from what we wanted?* We wanted the
display to accept scattered memory. So we read how the kernel allocates memory for the
display:

- Without the IOMMU, a display buffer **must** be in one piece.
- With the IOMMU, the kernel **may** build it from single 4 KB pages.

The compositor's own buffers are display buffers too. So the GPU now writes its copy
into thousands of small pieces, and must look up many more addresses. That could make
the copy slower.

## The test that refuted it

Keep the IOMMU on, and patch the kernel to allocate these buffers in one piece again.
Before the test we wrote down what must happen if the guess is right: the speed goes
back to 25.2.

| | IOMMU off | IOMMU on | IOMMU on, buffers in one piece |
| --- | --- | --- | --- |
| Runs of 60 s | 10 | 10 | 5 |
| Frames per second, every run | 25.2 | 23.8 | **23.8** |
| `CmaFree` in `/proc/meminfo` | 201744 kB | 259824 kB | 202768 kB |

`CmaFree` shows that the patch did its job. Memory in one piece comes from there, and
the free amount went down again. So the test was valid, the buffers were in one piece,
and the speed did not change. **The guess was wrong.**

Without the `CmaFree` line we could not tell "the guess is wrong" from "the patch did
nothing". Always check that your change really happened.

## The next guess

A second measurement helped to choose it. `kmscube -O` draws without a window, so the
compositor has nothing to copy:

| kmscube without a window | Frames per second, 3 runs |
| --- | --- |
| IOMMU off | 64.00, 63.98, 63.96 |
| IOMMU on, buffers in one piece | 54.79, 54.78, 54.73 |

It is slower too, although the compositor's copy is gone. So the copy is probably not
the place to look. (The pair is not perfect: nobody measured the IOMMU with the
original kernel here.)

What is left? The display reads the screen from memory all the time, 100 times per
second, also when the picture does not change. With the IOMMU on, these reads need
address lookups. So the next suspect was the display's own reading.

## The test that found it

The IOMMU has a *prefetch*: it loads the next addresses before the display asks for
them. It can be switched for each device in one register (`0x070`, bit 0 for the
display), while the box is running. No new kernel is needed for this test.

| Frames per second | IOMMU off | IOMMU on | IOMMU on, display prefetch off |
| --- | --- | --- | --- |
| kmscube on the screen | 25.2 | 23.8 | **24.9, 25.0, 25.0** |
| kmscube without a window | 64.0 | 54.7 | 58.5 |

No run on the screen had a frame with missing pixels.

Read the table with care:

- **On the screen**, prefetch explains about 1.2 of the 1.4 lost frames per second.
- **Without a window**, it explains only about 40% of the loss. Something else costs
  time too, and we don't know what.
- **Why** prefetch costs time is still a guess: its extra memory reads take time from
  the GPU. Nobody measured these reads.

The runs with prefetch off used the test kernel with buffers in one piece. That patch
made no difference on the screen, as shown above.

## Can the IOMMU replace the priority bit?

The [display priority bit](picture-slips-sideways.md) costs much more speed than the
IOMMU: 33 against 25 frames per second. With the IOMMU on and the bit off, kmscube on
the screen ran at 33.3 and had no bad frame in 11987. That looks like a free gain.

So we tried harder cases, with the priority bit off:

| Case | Frames with missing pixels |
| --- | --- |
| No IOMMU, kmscube on the screen | 12.2% |
| IOMMU on, kmscube on the screen | 0 of 11987 |
| IOMMU on, kmscube without a window | 0 of 29967 |
| IOMMU on, the same while the launcher moves | **0.4%** |
| IOMMU on, prefetch off, the same while the launcher moves | **5.3%** |

**The answer is no.** The bit must stay on. With the bit on, prefetch off and the final
kernel, the launcher case had no bad frame in 17980 (3 runs of 60 s). Two good cases do not make a setting safe:
look for the case with the most load.

## The final kernel

The kernel with the prefetch patch, image 20261225164212, with the old compositor:
kmscube ran at 25.8, 26.0 and 26.0 frames per second in 3 runs of 60 s, without a bad
frame. Don't read this as "faster than without the IOMMU". The rest of the image
changed too, and nobody measured the new image without the IOMMU.

## A number that is easy to misread

The GPU time per process also changed:

| GPU time per frame | IOMMU off | IOMMU on |
| --- | --- | --- |
| kmscube | 39.3 ms | 41.6 ms |
| Compositor | 23.2 ms | 23.4 ms |

It looks as if only kmscube got slower. But 39.3 + 23.2 ms is more than the 39.7 ms that
one frame takes. The two times overlap, so they very likely include waiting for each
other. Don't read them as the cost of each program. Check that such numbers can add up
before you use them.

## What to remember

- First prove that a small difference exists. Then look for the cause.
- Alternate the two cases, and note temperature and clock speed.
- Write down what result would prove you wrong *before* you run the test.
- Check that the change you test is really active.
- Prefer a switch that you can turn on and off while the box runs. It is the fastest
  and clearest proof.
- Say how much of the problem your cause explains. "Most of it" is not "all of it".
- A clear "no" is a result. It cost one kernel build and removed a whole direction.

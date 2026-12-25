# kmscube is 5.6% slower with the display IOMMU

| | |
| --- | --- |
| Seen | kmscube draws 23.8 instead of 25.2 frames per second with one new device tree setting |
| Cause | **Not proven.** Suspected: the compositor's buffers are no longer in one piece of memory. |
| Fix | A kernel patch for the suspected cause, being tested in [PR 15](https://github.com/albox-project/build/pull/15). The setting is not in the image. |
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

## How to guess the cause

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
into thousands of small pieces, and must look up many more addresses.

This explains the direction of the change. It does not prove the cause.

## The test for the guess

Keep the IOMMU on, and tell the kernel to allocate these buffers in one piece again.
If the guess is right:

- the speed goes back to 25.2 with the IOMMU still on,
- `CmaFree` in `/proc/meminfo` drops again while kmscube is open, because memory in
  one piece comes from there,
- the extra time was in the compositor's GPU time, not in kmscube's.

If the speed stays at 23.8, the guess is wrong, and the lookup for each display read is
the next suspect.

## What to remember

- First prove that a small difference exists. Then look for the cause.
- Alternate the two cases, and note temperature and clock speed.
- Write down what result would prove you wrong *before* you run the test.
- A setting for one device can change how memory is allocated for others.

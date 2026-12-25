# The picture slips sideways

| | |
| --- | --- |
| Seen | kmscube flickers badly at 3440x1440, 100 Hz. The launcher at rest looks fine. |
| Cause | The display ran out of pixels, because the GPU took the memory bandwidth (underflow). **Proven.** |
| Fix | Give the display priority in the memory arbiter: [the kernel patch](../../meta-solovox/recipes-kernel/linux/linux-solovox/0001-drm-sun4i-give-the-H616-display-engine-priority-for-.patch) |
| Price | kmscube 33 to 25 frames per second, a moving launcher about 10% fewer |

## Background: the display can't wait

The GPU draws a picture into memory. The display engine reads it from memory
and sends it to the monitor, line by line, at a fixed speed. A small buffer
(FIFO) sits between the two:

```text
memory  -->  display engine  -->  FIFO  -->  TCON (timing)  -->  HDMI
   ^
   +-- the GPU and the CPU use the same memory
```

If the GPU gets its data late, it only becomes slower. If the display gets its
data late, the FIFO runs empty and the picture breaks. This is an *underflow*.

How much does the display need? Width x height x 4 bytes x refresh rate:

```text
3440 x 1440 x 4 x 100 = 1.98 GB/s, all the time, even for a still picture
```

A full-screen copy by the GPU reads and writes each pixel, so it costs about
40 MB per frame. The compositor does one such copy for each new picture.

## How to guess the cause from what you see

"Tearing" and "flicker" are words for several different problems. Look at the
*shape* of the bad picture first. Film the screen and step through the frames:

```sh
ffmpeg -i flicker.mp4 -t 6 -vf "fps=10,scale=640:-1,tile=5x12" -frames:v 1 stills.jpg
```

| The bad picture | Points to |
| --- | --- |
| Upper part from one frame, lower part from another. Both at the right place. | Tearing: the buffer changed in the middle of a refresh |
| Correct down to some line, everything below moved sideways and wrapped around the edge. The line is at another height each time. | **Underflow**: some pixels were missing, so all later ones come too early |
| An older frame shows for a moment | Buffer reuse or synchronisation |
| Whole screen black for a moment | Mode, cable or HDMI link |

A second question helps: *does it depend on load or on motion?* Tearing needs a
picture that changes. Underflow needs busy memory.

## What we tried, in order

1. **"The application or the compositor is wrong."** We stopped the compositor
   and ran kmscube directly on the display. It still flickered. That ruled out
   the compositor, and left the kernel driver or the hardware.
2. **"The refresh rate needs too much memory speed."** This was the right idea,
   but the test failed: switching live to 60 Hz gave a black screen
   ([another issue](black-screen-after-mode-switch.md)), so it told us nothing.
   We then dropped the idea too early.
3. **"The driver changes the buffer in the middle of a refresh."** A kernel trace
   showed that 399 of 399 address writes came while the picture was being sent.
   That looked like proof of tearing. We wrote three kernel patches to move the
   write into the pause between two refreshes. **The flicker stayed.**
4. **Look again.** The description "the cube is on the left, on the right, but
   mainly in the center" did not fit tearing, where parts of the picture stay in
   their place. A video showed the shifted lower part. That is the sign of
   underflow.
5. **Ask the hardware.** The TCON has an underflow flag. We cleared it with
   kmscube open, and it came back within 22 ms, 11 times out of 11. With the
   launcher it never came back.
6. **Change one thing at a time.** With kmscube open we changed the memory
   arbiter settings by hand and counted bad frames:

   | Setting | Result |
   | --- | --- |
   | Original | 10 to 15% bad frames |
   | Other bandwidth limits, or a lower GPU level | did not help |
   | Display priority bit set | **0 bad frames in 2995** |

   The person at the screen reported that the flicker stopped while this setting
   was active, without knowing which setting it was.

### Why guess 3 was wrong

The measurement was right. The *assumption* behind it was not: we assumed that
the display uses a new address immediately. One small test checked it: move the
address by 400 pixels, only while lines 700 to 1400 are sent, in nearly every
refresh. Nothing moved on the screen. So the display takes a new address only at
the start of a picture, and the three patches were not needed. This test takes
ten minutes. It should have come *before* the patches.

## How to debug it yourself

[`tools/mbus.c`](tools/mbus.c) reads the display registers of the H618. Build it
as a static aarch64 program, copy it to `/tmp` on the box and run it as root:

```sh
/tmp/mbus uf 10       # launcher at rest: the baseline
/tmp/mbus uf 10       # again with the application open
/tmp/mbus dump        # port 16 should start with 2000060f (priority bit set)
dmesg | grep -i "memory priority"
```

`underflow frames=0` means that the display kept up. Then look elsewhere.
`new pictures/s` is the real frame rate on the screen.

To see the old behaviour again, clear the priority bit. The value lasts until a
reboot:

```sh
/tmp/mbus set 16 2000060d 09600af0    # off: underflow comes back
/tmp/mbus set 16 2000060f 09600af0    # on
```

Our kernel has no debugfs and no kprobes, so `/sys/kernel/debug` and function
tracing are not available. Reading registers through `/dev/mem` works.

## The cause and the fix

The memory arbiter (MBUS) decides who goes first. U-Boot gives the display a high
level there, but leaves its priority bit clear (port 16, address `0x047fa310`,
bit 1). A busy GPU could then delay the display for too long. The patch sets the
bit when the display driver starts.

The GPU now waits for the display, so it is slower. A lower frame rate with a
correct picture is the better choice here.

## What to remember

- Describe the picture exactly before you name the problem.
- A test that fails for another reason proves nothing. Keep the idea open.
- Write down what your measurement *assumes*, and test that first.
- Prefer a counter to your eyes: "10 to 15%" and "0 in 2995" can be compared.
- A runtime register change is a quick test. Write the patch after it works.

## Not known

- Tested only at 3440x1440, 100 Hz. Not with video playback, and not for hours.
- Other modes may behave differently.
- The display IOMMU also reduces the bad frames, but not under full load. It can't
  replace the priority bit ([measurements](display-iommu-slowdown.md#can-the-iommu-replace-the-priority-bit)).

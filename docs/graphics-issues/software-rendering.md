# The launcher draws with the CPU instead of the GPU

| | |
| --- | --- |
| Seen | First picture after 35 s. One CPU core at 100% for about 28 s in each minute. |
| Cause | The launcher was not allowed to open the GPU device, so Mesa drew in software. **Proven.** |
| Fix | Render nodes are open to all users (`MODE="0666"`), now in [`90-albox.rules`](../../meta-albox/recipes-core/udev/files/90-albox.rules) |
| Result | First picture 33.3 s to 5.4 s. Idle: almost no CPU time. |
| Measured on | Kernel 6.18.53, 1720x1440 at 60 Hz, December 21 |

## Background

A Linux system with a GPU has two kinds of device files:

- `/dev/dri/card0` controls the *display*. Only the compositor needs it.
- `/dev/dri/renderD128` is for *drawing*. Every app needs it.

If Mesa can't open the render device, it does not stop. It silently draws with
the CPU. The picture is right, but very slow.

## How to guess the cause

The first sign was misleading. A test said that the launcher "survived" the exit
of the compositor, in about one run of two. That looks like a bug in the
connection, not like a graphics problem.

These numbers should make you think of software rendering:

- **CPU time, not waiting.** The launcher used a whole core.
- **User time, not system time.** The CPU was calculating, not calling the kernel.
- **Seconds per frame.** No sensible picture takes 28 s on a GPU.
- **It does not happen on the PC**, where the GPU or a fast CPU hides it.

## What we tried, in order

| Guess | Test | Result |
| --- | --- | --- |
| The new clock timer hides the lost connection | Close the connection on a PC | Wrong: it exits at once |
| Two programs answer each other without end | Compare user and system CPU time | Wrong: only user time grew |
| The new wallpaper and icons | An image with the older launcher | Unclear: idle was fine, but the first frame still took 34 s |
| An endless redraw loop | A sample every 5 s | Wrong: bursts of about 28 s, always at a full minute |

The last test gave the key. Something happened *once per minute*: the clock on
the screen changed, and the whole window was drawn again. One frame cost
27.67 s of CPU time. The older launcher only looked healthy because its clock never
changed.

So the question was no longer "why does it redraw?" but "why is one frame so
expensive?". The memory map of the process gave the answer: `swrast_dri.so`, the
software driver.

## The test that proved it

No new image was needed. On the running box:

```sh
chmod 0666 /dev/dri/renderD128
# restart the launcher
grep -oE 'panfrost_dri|swrast_dri' /proc/<launcher pid>/maps | sort -u
```

The launcher then loaded `panfrost_dri.so`, and its first picture came after 5.4 s
instead of 33.3 s.

Adding the user to the `video` group did **not** help: the program that starts
apps drops all extra groups.

## A sister problem: the wrong device name

Earlier, a client also reported `softpipe`, although it could open the GPU. There,
the compositor told clients to use `card0` (the display) instead of `renderD128`
(the GPU). On this box they are two separate devices. The fix was in the
compositor ([334260d](https://github.com/albox-project/albox-compositor/commit/334260d5c6ea4913d8b364b0ec14802b7aafe954)).

The log had shown completed page flips, so we believed that the picture was fine.
But a flip that only clears the screen also completes. The log now says what each
flip showed.

## What to remember

- **Check the renderer before anything else.** It takes one command.
- Look at *when* it happens. A period of one minute points to a clock.
- We had an early explanation for the slow first frame: "the screen is large". It
  sounded right and nobody tested it.
- The first plan was to change the launcher's renderer. That would have hidden the
  cause.

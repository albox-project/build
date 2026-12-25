# Frames wait for a timer

| | |
| --- | --- |
| Seen | Animations look like 5 frames per second. The CPU is 97% idle. |
| Cause | The compositor talked to apps only every 16 ms, and showed each picture twice. **Proven.** |
| Fix | albox-compositor [d789314](https://github.com/albox-project/albox-compositor/commit/d789314b1d504ded6bd6b111c21f024456e3de2d) |
| Result | Time between launcher frames: 70-76 ms to 49-50 ms |
| Measured on | Kernel 6.18.53, 1720x1440 at 60 Hz, December 22 |

## Background

An app does not draw whenever it wants. It works with the compositor:

1. The app hands over a picture (*commit*).
2. The compositor draws it and asks the display to show it (*flip*).
3. The compositor tells the app to draw the next one (*frame callback*).

If a step waits for a timer instead of an event, each frame loses time although
nobody is busy.

## How to guess the cause

**Slow and idle at the same time means waiting.** If the CPU were the limit, it
would be busy.

Then look at the numbers. The display refreshes every 16.7 ms, so times that are
multiples of 16.7 ms point to waiting for a refresh or a timer:

```text
time between flips            33.4 ms  = 2 x 16.7
time between launcher frames  68-70 ms = about 4 x 16.7
```

So each launcher frame took *two* flips of two refreshes each. Why two flips for
one picture?

## What we tried

| Guess | Test | Result |
| --- | --- | --- |
| Software rendering | `panfrost_dri.so` is loaded | Ruled out |
| The CPU copies the pictures | Count the buffer types | Ruled out, after the counter was repaired |
| All work hangs on one 16 ms timer | Read the main loop | **Right** |
| The app gets its buffer back too late | Compare flips and frames | Withdrawn: the second flip explained the time |
| The GPU is not the limit | The log said 0.0 ms of waiting | **Wrong**, see below |

There were two causes:

- The compositor read from apps and answered them only when its timer fired. A
  frame waited for it twice.
- After each picture it drew the same picture a second time, as a "repair". In 16
  of 17 animations there were two flips for each commit.

## The trap: a counter that could not count

The log showed `qlat 0.0 ms`, so we wrote "the GPU is not the limit". But the
counter looked for the buffer after a library had already taken it. It never had a
sample, and an empty counter printed 0.

A second number seemed to agree: `render_ms` was only 5 ms. But that is the CPU time
to *prepare* the drawing. The GPU works later.

After the repair, the wait for the GPU was 33 to 38 ms.

## The fix and the result

The compositor now reacts to a commit and to the refresh signal at once. It draws
only if something changed.

| | Before | After |
| --- | --- | --- |
| Time between launcher frames, median | 70-76 ms | 49-50 ms |
| Key press to the compositor's answer, median | 1-13 ms | 0.1-0.2 ms |
| CPU use while nothing moves | 4.3% of a core | 0.5-0.7% |

The goal was 20 ms. We missed it, because now the GPU was the limit. That is
[the next issue](launcher-gpu-cost.md).

## How to debug it yourself

Use the timing log from the [start page](README.md#2-which-step-is-slow) and ask:

- Are there more flips than commits? Then pictures are shown twice.
- Are the times multiples of the refresh time? Then something waits.
- Does `COMPOSITOR_TICK_STATS` show renders while nothing moves? Then work is done
  for nothing.

## What to remember

- Idle and slow means: look for waiting, not for heavy code.
- Compare your numbers with the refresh time.
- When a counter says 0, first make it show something else than 0.

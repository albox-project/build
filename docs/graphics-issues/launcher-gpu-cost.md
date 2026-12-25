# The launcher needs too much GPU time per frame

| | |
| --- | --- |
| Seen | Launcher animations stay at about 20 frames per second after the [timer fix](frames-wait-for-a-timer.md) |
| Cause | The GPU redrew the wallpaper and the cards in every frame, although they did not move. **Proven.** |
| Fix | Cached layers, albox-launcher [c2050a8](https://github.com/albox-project/albox-launcher/commit/c2050a80bffe531afe5c765d4a88b6be5ae07a1a) |
| Result | About 40 ms to 20 ms of GPU time per frame |
| Measured on | Kernel 6.18.53, 1720x1440 at 60 Hz, December 23, with the older Slint version |

## Background

The GPU cost of a flat user interface is mostly *pixels x layers*. Drawing a small
card costs little. Drawing the full screen four times costs a lot, even if nobody
sees the lower three layers. This is called *overdraw*.

The time budget at 60 Hz is 16.7 ms for the launcher **and** the compositor.

## How to guess the cause

Measure the GPU time first, per process
([how](README.md#3-how-much-gpu-time-does-each-process-use)):

```text
launcher     about 39 ms per frame
compositor   about  7 ms per frame
```

This rules out everything else at once: with 39 ms of GPU work, no change in the
CPU code can give 60 frames per second.

Then make a list of what costs many pixels, and read the UI code for each point:

| Suspect | Found in the code? |
| --- | --- |
| Blur and shadows | No |
| Multisampling | No |
| Large layers on top of each other | Yes |
| Layers with opacity, rebuilt in each frame | Yes, while the app grid opens |
| Full redraw for a small change | Yes: the renderer always redraws the whole window |
| An expensive way to paint one element | Yes: the wallpaper uses the costliest shader |

## The fix

The background does not move while the drawer opens. So draw it once into a texture,
and copy that texture in each frame. In Slint this is one property:

```slint
Rectangle {
    cache-rendering-hint: true;
    // wallpaper and cards
}
```

GPU time per frame:

| Animation | Before | After |
| --- | --- | --- |
| Drawer opens | 40.3 ms | 20.1 ms |
| Drawer closes | 39.3 ms | 19.0 ms |
| Grid opens | 46.6 ms | 23.6 ms |
| Grid closes | 47.4 ms | 26.5 ms |

A cached layer is only useful if nothing in it changes. One changing element makes
the GPU draw the whole layer again, *plus* the copy.

## Where the rest goes

We took parts away and measured again:

| Drawer opens, with | GPU time |
| --- | --- |
| Everything | 20.1 ms |
| Almost nothing drawn | 3.8 ms |
| The same, plus one full-screen cached layer | 15.05 ms |

So **one copy of a full-screen layer costs about 11 ms**, more than half of the
frame. Before the measurement we had assumed 1.2 to 2.7 GPU cycles per copied
pixel. The real value was 3.2 to 3.4.

This "take it away and measure" test is the best way to find where GPU time goes.

## Mistakes in the measurement

- One result was 52.1 ms instead of 47.4 ms, because the time of 11 frames was
  divided by 10. Count the frames in exactly the measured time.
- We counted `glClear` calls to count redrawn layers. The renderer also clears its
  text cache, so the count was too high.

## What to remember

- Get the GPU time per process before you change code.
- Ask for each layer: does it cover the full screen, and does it change?
- Caching is not free: it costs memory and one copy per frame. It also caused
  [the next issue](one-long-frame.md).

## Still open

60 frames per second. That needs less than 16.7 ms together with the compositor, whose
[copy](compositor-frame-copy.md) takes 7 ms. The launcher now uses upstream Slint
1.19.1, and nobody has repeated these numbers with it.

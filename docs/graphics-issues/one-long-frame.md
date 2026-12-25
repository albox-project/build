# One long frame at the end of an animation

| | |
| --- | --- |
| Seen | Closing the app grid is smooth, then it hitches at the very end |
| Cause | The cached background was thrown away and built again at that moment. **Strongly supported:** counted on a PC, and the fix worked on the box. |
| Fix | Keep the layers, albox-launcher [3f86458](https://github.com/albox-project/albox-launcher/commit/3f86458444775e54cb86745831e0a63559e4ab64) |
| Result | Longest frame 82 ms to 36.5 ms |
| Measured on | Kernel 6.18.53, 1720x1440 at 60 Hz, December 23 |

## How to notice it

This problem is invisible in averages. The [cached layers](launcher-gpu-cost.md) had
made the animation twice as fast, and the median was good. Only `max_ms` was worse:

| Closing the grid | Before the cached layers | With them |
| --- | --- | --- |
| Longest frame | 65-68 ms | 79-82 ms |

People notice one frame of 80 ms at the end of a movement more than a slightly lower
frame rate. So look at the longest frame of each animation, and at *which* frame it
is.

## How to guess the cause

A single long frame usually means that something is done **once**:

- a texture is created or uploaded,
- a shader is compiled,
- an image is decoded or a file is read,
- memory is allocated.

Then use the position. *First* frame: something is prepared. *Last* frame: something
is cleaned up or rebuilt. Here it was the last one, where the launcher switches from
the moving background back to the still one.

## The test

On a PC we logged each texture that was created. Every close made a new one of
1720x968 pixels (6.66 MB), filled by the CPU.

The reason: Slint frees a cached layer as soon as `cache-rendering-hint` becomes
false. The launcher switched it off while the grid was open, so each close had to
build it again.

## The fix

The launcher has two copies of the background, a still one and a moving one. It now
hides one of them instead of switching its cache off. It also prepares both in the
first second after the start.

| | Before | After |
| --- | --- | --- |
| Longest frame when the grid closes | 82.0 ms | 36.5 ms |
| Longest frame, first time the grid opens | about 57 ms | 43.1 ms |
| Graphics memory | 70.2 MB | 76.0 MB |
| Average frame | 27.1 ms | 27.1 ms |

The average did not change at all. The hitch is gone anyway.

## What to remember

- Report the longest frame together with the median.
- For one long frame, ask "what happens only once?".
- After an optimisation, check the numbers that you did *not* want to improve.
- Hiding is often cheaper than freeing and rebuilding, but it costs memory.

# Debugging: rendering

Part of the [recompilation playbook](README.md).

## Software GPU

- Black window on the software GPU: `XR_SHOTS=<seconds>` (windowed) saves
  numbered frames to `runs/shots`; `RECOMP_FB_VA=<va>` pins the window to
  one buffer; `XR_PEEK_AT=<seconds>` with `XR_PEEK` dumps memory mid-run.
  Bink on Xbox CPU-blits into the back buffer through the 0xF0000000 alias
  (the contiguous window) and may not touch the overlay.

## Vulkan renderer (the toolkit's `src/nv2a_vk`)

- Text or another texture the title fills itself shows a frame late, blank
  the first time, or stale: the renderer compares a texture with
  guest memory once a frame, at its first use. A title that draws with a
  texture, writes new texels into it and draws with it again in the same
  frame (a glyph cache) gets the old texels for the later draws. By design:
  the renderer does not watch for such writes. The game's own code calls
  `nv2a_vk_textures_written()` (`nv2a_vk.h`, any thread) right after it
  writes, and the next draws compare their textures again. Halo's text
  cache does (`src/text_cache.c` there, a hook on the function that fills
  the cache). Find the writer in the game's disassembly; the call goes in
  the game's repository, never in the toolkit.
- A picture that looks wrong: capture the frame (F8) and replay it with the
  toolkit's `nv2a-replay`, on Vulkan (`--mode vulkan`) and on the software
  executor (`--mode draw`). The two disagreeing points at the renderer;
  both wrong points at what the title sent, or at the executor.
- Widescreen: see [widescreen.md](widescreen.md).
- Judge an image-quality change by switching it at the same spot (the F1
  menu), not by headless metrics: generated mips with a Kaiser filter once
  measured fine headless and looked worse in play.

## Glitches and capturing

- A one-frame glitch: get every frame over the motion and score each by
  pixels that change and change back (the smaller of the two neighbour
  differences, minus the neighbours' own); a whole-image score misses a
  small patch.
- A glitch that comes and goes and never shows while capturing: suspect
  frame rate. Capturing slows the game, which hides anything it advances
  per frame. Compare at the console's rate: read the title's presentation
  interval (render state 127; `80000002` is 30 fps). The title's own D3D
  holds to it, given guest vblanks (`RECOMP_VBLANK=paced`); check the
  log's `[GPU] ... fps` lines, and that `RECOMP_FLIP_INTERVAL` or a saved
  frame-rate setting is not forcing another.
- What the window shows: `RECOMP_NV2A_VK_PRESENT_DUMP=<prefix>`.
  Screenshots of the desktop are unreliable: the game window may not be in
  front.

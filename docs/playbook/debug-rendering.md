# Debugging: rendering

Part of the [recompilation playbook](README.md).

## Software GPU

- These need `RECOMP_NV2A_VK=0` (drawing in software). Under Vulkan the
  window is the renderer's from its start, and `XR_SHOTS` gets no picture.
- Black window on the software GPU: `XR_SHOTS=<seconds>` (windowed) saves
  numbered frames to `runs/shots`; `RECOMP_FB_VA=<va>` pins the window to
  one buffer; `XR_PEEK_AT=<seconds>` with `XR_PEEK` dumps memory mid-run.
  Bink on Xbox CPU-blits into the back buffer through the 0xF0000000 alias
  (the contiguous window) and may not touch the overlay.

## Vulkan renderer (the toolkit's `src/nv2a_vk`)

- It never falls back to software: the game exits at start-up with one line
  in the log when Vulkan cannot start, or when `RECOMP_PB_EXEC` is set and
  `RECOMP_NV2A_VK` is not. What it cannot draw it drops and counts: run
  with `RECOMP_NV2A_VK_STATS=1` and read the `since the start` lines.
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
  both wrong points at what the title sent, or at the executor. See
  [Replaying a capture](#replaying-a-capture).
- Widescreen: see [widescreen.md](widescreen.md).
- A brightness or gamma setting with no effect: the title sets the
  display's gamma ramp (the DAC palette, PRMDIO), applied as the picture
  goes out, so frame captures and replays never show it. Replay captures
  at two settings: identical frames mean the ramp. D3D writes it at once
  only when asked to; otherwise its flip service does, at a flip queued
  by its own interrupt handler (with `RECOMP_NV2A_TRACE=1`,
  `[NV2A] PCRTC_START` stays 0 in the log when that never runs). The toolkit's
  `display-gamma` branch models the palette and applies it in the present.
- Judge an image-quality change by switching it at the same spot (the
  settings menu, Esc), not by headless metrics: generated mips with a Kaiser filter once
  measured fine headless and looked worse in play.

## Glitches and capturing

- A one-frame glitch: get every frame over the motion (`--frames`, below)
  and score each by pixels that change and change back (the smaller of the
  two neighbour differences, minus the neighbours' own); a whole-image score
  misses a small patch.
- A glitch that comes and goes and never shows while capturing: suspect
  frame rate. Capturing slows the game, which hides anything it advances
  per frame. Compare at the console's rate: read the title's presentation
  interval (render state 127; `80000002` is 30 fps). The title's own D3D
  holds to it, given guest vblanks (`RECOMP_VBLANK=paced`); check the
  log's `[GPU] ... fps` lines (`RECOMP_PB_REPORT_MS=10000`),
  and that `RECOMP_FLIP_INTERVAL` or a saved frame-rate setting is not
  forcing another.
- What the window shows: `RECOMP_NV2A_VK_PRESENT_DUMP=<prefix>`.
  Screenshots of the desktop are unreliable: the game window may not be in
  front.

## Replaying a capture

Every option: the toolkit's `docs/technical/nv2a-replay.md`, or
`nv2a-replay --help`. Before writing a replay option, check there and
`git log --all -S` in the toolkit: per-frame output was written twice on
side branches before it was integrated.

- F8, with Frame capture on in the developer options (F1, Frames), saves `bin/capture-<n>.nvcap`;
  the menu sets how many frames and one in how many. Game data.
- Build the replay from the toolkit commit the game pins (`tests/nv2a_capture`,
  target `nv2a-replay`): an older one stops at `bad record N`.
- Every frame of a capture: `--mode vulkan --frames <dir>/<prefix>` (the
  folder must exist). `--bmp` gives only the last.
- The draw behind a region: `--watch x,y,w,h --watch-frames 0,1,...`; then
  `--skip frame:draw` with `--frames` to confirm it.
- A contact sheet: paste the `--frames` pictures into one image with PIL,
  in the scratchpad or the game's `runs/`, never a repository.

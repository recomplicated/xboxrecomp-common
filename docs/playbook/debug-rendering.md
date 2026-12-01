# Debugging: rendering

Part of the [recompilation playbook](README.md).

## Software GPU

- Black window on the software GPU: `XR_SHOTS=<seconds>` (windowed) saves
  numbered frames to `runs/shots`; `RECOMP_FB_VA=<va>` pins the window to
  one buffer; `XR_PEEK_AT=<seconds>` with `XR_PEEK` dumps memory mid-run.
  Bink on Xbox CPU-blits into the back buffer through the 0xF0000000 alias
  (the contiguous window) and may not touch the overlay.

## Vulkan renderer

- Renderer frame black: split the pipeline before theorising. A dump-path
  test (`XD3D_VK_FILLTEST`), then the upload's own pixel count, then the
  call order (`XD3D_TRACE=Clear,LockRect,Swap,Draw`), then one draw's full
  state (`XD3D_VK_LOGDRAWS`). Three different bugs once hid behind "all
  black" (a constant vertex colour, clears missing from guest memory, the
  Xbox transform numbering); each showed in one of those steps.
- The picture black at one spot or view angle, the HUD fine: dump the
  frame at the threshold, then skip passes (`XD3D_VK_SKIPPS`) from the
  last one back until it lights up, and read the clears between them.
  Xbox `Clear` takes one bit per channel (`D3DCLEAR_TARGET_R/G/B/A`,
  0x10-0x80); Halo cleared alpha alone before its ground-fog layers,
  which a whole-target clear turned into black. `vkCmdClearAttachments`
  cannot mask channels: draw such a clear with a write mask.
- Every frame black on an XDK the renderer has not seen: compare the
  functions the title calls (`XD3D_STATS=600`) with the ones the renderer
  handles, and the draw log's constants and stage states with their
  defaults. Halo (XDK 3925) set vertex shader constants through
  `SetVertexShaderConstant`, a function there and inlined later, so every
  vertex program ran on zeros. Its state tables are numbered differently
  too (22 fewer render states, texture stage states with ColorOp first):
  stage 0 reading "address 4/1/2" was ColorOp, ColorArg0, ColorArg1. Read
  the layout from `SetRenderStateNotInline` (its two bounds and its table
  of setters) before trusting any state the renderer reports.
- A draw whose generated pixel shader has nothing to do with what it
  draws (Halo's menu text ran a seven-stage effect shader, as opaque black
  bars): trace `XD3D_TRACE=PixelShader,RenderState,SetTexture,Draw` for
  one frame. A title can write combiner words through `SetRenderState`
  (methods 0x260, 0xA60-0xADC, 0x1E20-0x1E78) over the last
  `SetPixelShader`, with no shader call of its own.
- A pass that should show and doesn't: force its tests one at a time
  (`XD3D_VK_DBGPS`/`XD3D_VK_DBGMODE`, `XD3D_VK_SHADOWCMP`) before
  theorising about its inputs. A projected light: depth ALWAYS showed it;
  LESSEQUAL lit walls and not floors, GREATEREQUAL the reverse: a sideways
  sub-pixel shift (the runtime's 0.53125 screen offset), not a depth error.
- Code borrowed from another title's port: check every enum it indexes by
  against the Xbox XDK numbering (D3DTS differs from PC).
- A wrong object: find its draws with `XD3D_VK_SKIPPS=<ps key>`, then read
  the draw log's vertex lines. A `stride 0` register is a `SetVertexData`
  value left from an earlier draw, not the mesh's (a fully lit character:
  a white v3 read as emissive colour). Check what the runtime makes of
  that state in the D3D disassembly before tuning shader maths.
- Glows or lens flares missing (or a world culled away) on the renderer,
  their surfaces drawn: suspect visibility tests. Tiny 4-vertex draws with
  colour writes off and depth on are their test quads. The push buffer's
  executor answers `GET_REPORT` with its own rasteriser's count, 0 once the
  renderer draws, so the title saw every light hidden (Halo's calibration
  lights, which should glow at 5:53 of the longplay). The renderer now
  answers a hooked `GetVisibilityTestResult` from Vulkan occlusion queries,
  counted in the title's pixels and taken from the frame that ran the test:
  a test number is a place in that frame's list, so an older frame's count
  can be another object's. The title waits for that frame as for the
  console's GPU (Halo: about 8 ms a frame, 30 fps held);
  `XD3D_VK_VIS_WAIT=0` answers with the newest count, never waiting.
  `XD3D_VK_STATS` lines show the waits. A title whose
  `GetVisibilityTestResult` is not hooked (a negative id in `d3d_funcs.h`)
  still reads 0. Confirm a suspect by forcing the count up for one run: the
  glows should appear.
- Widescreen problems (sprites pulled toward the middle, stretched HUD
  or effects): see [widescreen.md](widescreen.md).
- Judge an image-quality change by switching it at the same spot (the F1
  menu, the F-keys), not by headless metrics: generated mips with a Kaiser
  filter measured fine headless and looked worse in play. A new renderer
  option gets a key, an `XD3D_VK_*` variable for its start state and a row
  in the menu.
- A movie that shows a few pictures a second in a window but plays fine
  headless, with the frame rate steady: count changed uploads per present
  (`XD3D_VK_STATS=30`) against the title's locks (`XD3D_STATS=30`), then
  look for one slow frame early in it (`XD3D_VK_SLOW=100`). MechAssault's
  boot logos decoded every loop, but a 230 ms swap chain creation in their
  first second put Bink behind its clock for good: held to one frame a
  loop it never caught up, and skipped three copies in four. Any host
  stall in a movie's first frames does that; the swap chain is now made
  at CreateDevice.

## Pushbuffer Vulkan renderer (the toolkit's `src/nv2a_vk`)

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

## Glitches and capturing

- A one-frame glitch: dump every frame over the motion
  (`XD3D_VK_DUMP_EVERY=1`, `XD3D_VK_DUMP_FROM`/`TO`) and score each frame
  by pixels that change and change back (the smaller of the two neighbour
  differences, minus the neighbours' own); a whole-image score misses a
  small patch.
- A glitch that comes and goes and never shows while capturing: suspect
  frame rate. Capturing slows the game, which hides anything it advances
  per frame. Log the element every frame without dumps (`XD3D_VK_WATCH`),
  then compare at the console's rate: read the title's presentation
  interval (render state 127; `80000002` is 30 fps) and hold to it with
  `RECOMP_VBLANK=paced RECOMP_FLIP_PACING=1`. Flip pacing alone does
  nothing without guest vblanks; check `[GPU] flip hold: holds` is
  non-zero.
- What the window shows (gamma ramp, flicker filter): dump it headless with
  `XD3D_VK_DUMP_SHOWN=1`. Screenshots of the desktop are unreliable: the
  game window may not be in front.

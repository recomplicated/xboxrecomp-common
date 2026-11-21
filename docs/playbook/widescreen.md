# Widescreen patches

Part of the [recompilation playbook](README.md). How a 4:3-only title is
made to draw 16:9, from Halo (`combat-revolved/src/widescreen.c`).

## What is involved

A title that only draws 4:3 keeps drawing into its 4:3 frame. The patch
widens what that frame shows, and the renderer stretches it to 16:9
(anamorphic). The work has four parts:

1. **Widen the view, in the game.** Find the camera setup and widen x by
   4/3 where both the projection and the culling frustum are built from
   it. Widening only the projection leaves objects culled before they
   reach the new sides. A console patch for the title, if one exists, shows
   the spot (Halo: Nemesis2000's patch scaled the camera's bounds
   rectangle; ours passes a widened rectangle into `sub_0005C5E0`).
2. **Tell the renderer.** `xd3d_TitleWidescreen(1)` shows the frame 16:9
   and draws the title's 2D squeezed by 0.75 into the middle 4:3, so that
   menus, the HUD and text keep their shape. Frames the CPU wrote (movies)
   stay 4:3. If the title's 2D goes through vertex programs, name their
   pixel-to-clip constant with `xd3d_Title2DConstants(reg)` (Halo: -68,
   from the beta source's screen, text and widget setup); otherwise only
   screen-space and flat fixed-function draws count as 2D.
3. **Remove what was there for 4:3.** Halo's cutscene letterbox bars: its
   rectangle fill is skipped when it returns to the two bar calls (it
   checks the return address; every other caller of the fill is left
   alone).
4. **Fix the exceptions one by one,** found in play. Each needs a capture
   and a small hook; see below.

Switch it on from the console setting that titles read at boot
(`RECOMP_VIDEO=w`, the renderer's Widescreen box), with a game variable to
turn it off (`HALO_WIDESCREEN=0`).

## Which draws the squeeze takes

A 2D draw into a frame-sized target is squeezed, except when it:

- covers the whole width: fades, tints and bars stay full width;
- samples a frame-sized target, or is big and samples any target: a
  full-screen effect. A small draw that samples a small target is a HUD
  piece the title drew offscreen first (Halo's motion sensor sweep) and is
  squeezed with the rest of the HUD;
- is bracketed by `xd3d_Title2DWorld(1)`/`(0)`: 2D placed in the widened 3D
  view.

Only the texture stages the pixel shader actually reads count. Halo's
scope leaves the frame bound on stages 1-3 under its HUD, which made the
HUD look like an effect, so it was drawn stretched.

## Exceptions found in Halo

| Symptom in 16:9 | Cause | Fix |
|---|---|---|
| A glow sits 3/4 of the way from the middle to its object | 2D sprite placed in the 3D view, squeezed as HUD | Bracket the function that draws it with `xd3d_Title2DWorld` (lens flares `0x606B0`, their occlusion tests `0x60560`, light volumes such as glowstick halos `0x97A80`) |
| Scope circle stretched to an oval | Screen effect samples its mask one texel per pixel | Squeeze the effect's texture-transform row 4/3 about the viewport middle (`sub_0006B490`); the clamped mask's edge fills the sides |
| Parts of the picture flick between 4:3 and 16:9 | 2D test cached by shader address, reused by another program | Renderer caches by program contents (fixed) |
| A HUD piece full width beside the squeezed HUD | Drawn into a small target first, so taken for an effect | Renderer: only frame-sized or big draws are effects (fixed) |

Bracket the occlusion tests along with the sprite they test. If only one
of them is squeezed, the test measures the wrong spot.

## Finding an exception

- Capture the spot twice, once 16:9 and once 4:3:
  `XD3D_VK_CAPTURE=<file>`, without `XD3D_VK_SNAP`, because snap captures
  log no draws. The user takes them in play.
- Measure the misplacement. If the object is at x and its effect at
  320 + (x − 320) × 0.75, the effect was squeezed and should not have been.
  If an element that should be 4:3 is stretched, it was not squeezed and
  should have been.
- The draw log shows positions before the squeeze. A world-placed sprite
  sits at its object there, which confirms the diagnosis. Look for small
  additive quads in pixel coordinates near the object.
- Find the drawing function from the code, not by guessing. Halo's
  sprites all go through one widget draw (`0x64480`), so list its callers in
  the generated C (some are only called indirectly through a table) and
  bracket the one not yet covered. A data array's name in the XBE
  (`"light volumes"`) identifies a function quickly.
- Hook it through `recomp_manual.c`, which makes regen emit a `_gen` body.
  That means a regen and a full build.

## Testing

- The user checks it in play; a headless dump shows the 640×480 frame
  before it is stretched to 16:9.
- Routes replay with the settings they were recorded with: one recorded in
  4:3 gets stuck with `RECOMP_VIDEO=w`.

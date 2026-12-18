# Widescreen patches

Part of the [recompilation playbook](README.md). How a 4:3-only title is
made to draw 16:9, from Halo (`combat-revolved/src/widescreen.c`) and
Splinter Cell (`shrapnel-prison/src/widescreen.c`).

## What is involved

A title that only draws 4:3 keeps drawing into its 4:3 frame. The patch
widens what that frame shows, and the renderer shows the frame 16:9
(anamorphic), as a widescreen television does. The work has four parts:

1. **Widen the view, in the game.** Find the camera setup and widen x by
   4/3 where both the projection and the culling frustum are built from
   it. Widening only the projection leaves objects culled before they
   reach the new sides. A console patch for the title, if one exists, shows
   the spot. Nemesis2000's console patches did both games:
   - Halo: the camera setup's bounds rectangle; ours passes a widened
     rectangle into `sub_0005C5E0`.
   - Splinter Cell (Unreal Engine 2): one float in the viewport object,
     its x scale (+0x8C), set to 0.75. The viewport is allocated through
     the class's table, so the hook is a `recomp_lookup_manual` override of
     the allocator (`sub_000113A0`) that sets the float on the new object.
2. **Tell the renderer.** `nv2a_vk_aspect(NV2A_VK_ASPECT_16_9)` (the
   toolkit's `nv2a_vk/nv2a_vk.h`) shows the frame 16:9. Call it only while
   `nv2a_vk_aspect_is()` is `NV2A_VK_ASPECT_AUTO`, so an aspect the player
   chose in the settings menu (Esc) or `nv2a.ini` stays. The whole frame is stretched:
   the HUD, menus and text with the picture.
3. **Remove what was there for 4:3.** Halo's cutscene letterbox bars: its
   rectangle fill is skipped when it returns to the two bar calls (it
   checks the return address; every other caller of the fill is left
   alone).
4. **Fix the exceptions one by one,** found in play. Each needs a capture
   and a small hook; see below.

Switch it on from the console setting that titles read at boot
(`RECOMP_VIDEO` with `w`, or `RECOMP_VIDEO_WIDESCREEN=1`: the renderer's
widescreen setting), with a game variable to turn it off
(`HALO_WIDESCREEN=0`, `SC_WIDESCREEN=0`). A title with its own widescreen
mode needs none of this: with the aspect on auto the renderer shows 16:9
when the title sets a widescreen display mode.

## Exceptions found in Halo

| Symptom in 16:9 | Cause | Fix |
|---|---|---|
| Scope circle stretched to an oval | Screen effect samples its mask one texel per pixel | Squeeze the effect's texture-transform row 4/3 about the viewport middle (`sub_0006B490`); the clamped mask's edge fills the sides |

## Finding an exception

- Capture the spot (F8), to replay it with the toolkit's `nv2a-replay`
  ([debug-rendering.md](debug-rendering.md#replaying-a-capture)). The user
  takes captures in play.
- Find the drawing function from the code, not by guessing: list the
  callers of the draw routine in the generated C (some are only called
  indirectly through a table). A data array's name in the XBE identifies a
  function quickly.
- Hook it through `recomp_manual.c`, which makes regen emit a `_gen` body.
  That means a regen and a full build.

## Testing

- The user checks it in play.
- Routes replay with the settings they were recorded with: one recorded in
  4:3 gets stuck with `RECOMP_VIDEO=w`.

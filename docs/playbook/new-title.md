# New title checklist

Part of the [recompilation playbook](README.md).

1. `python -m tools.xbe_parser` (toolkit): note the XDK build, entry point,
   sections and libraries.
2. `tools.kernel_audit.coverage <analysis.json>` and
   `tools.kernel_audit.gen_ordinal_remap`: kernel gaps and the ordinal
   remap. "Handled" counts stubs that only return success: when a thread
   sleeps for ever, read the bridge function of what should wake it.
3. Start the repository from an existing game's layout (Shrapnel Prison):
   `regen.sh` with the new `GAME_ID`, `CMakeLists.txt`, the
   `common` submodule, seeds in `config/seed_functions.json`,
   and the DirectSound effects images in `config/apu_gp_fx.txt` (regen
   requires it; `tools/apu/gp_fx_gen.py --check <file>` in the toolkit
   says whether a file holds any).
4. Build `XR_DEBUG_SOURCES` in from day one: call `xr_debug_init()` at
   the top of `main()` and `xr_debug_start()` just before the entry point.
   That gives the crash report (generated function, guest registers, guest
   stack) and the `XR_*` hooks in the debugging files; `src/xr_debug.h`
   lists them.
5. Call `xr_defaults_common(headless)` (`src/xr_defaults.h`, built with
   `XR_DEBUG_SOURCES`) in `main()` before the host main: it sets the
   [defaults below](#defaults-in-mainc), each only when the variable is
   unset, so the environment can override it. Set the title's own
   switches with `xr_default()` just before it.
6. Hand D3D's fence word to the executor: `[[g_pDevice]+get_ptr]`, once
   the device exists, to `nv2a_pb_set_semaphore_target`. Find it in the
   D3D section: the function that loads `[g_pDevice]` and spins comparing
   `[[dev+get_ptr]]` with `[dev+put]`. XDK 4928 (Splinter Cell):
   `0x001FD160, 0x30, 0x34`; XDK 5849 (Burnout 3): offsets `0x2C, 0x30`.
   Nothing else of D3D's is registered: its flips, its frame counter and
   the event its far fence wait sleeps on are moved by its own interrupt
   handlers, which the toolkit calls as the console does (the toolkit's
   `docs/technical/flip-completion.md`).
7. Call `nv2a_hook_init(offset)` and route faults at
   0xFD000000-0xFDFFFFFF to `nv2a_hook_handle_mmio` in the exception
   handler: the video overlay (PVIDEO) needs it.
8. Leave `XR_ABI_CHECK` off. It wraps every call in the generated C
   (250,000 in Fable) to catch truncated functions and clobbered registers,
   which slows every build; turn it on only to chase an `[ABI]`-type bug,
   then off again.
9. After the first regen, grep `build/xr/recomp.log` for `unimplemented`, `LOST` and
   `unresolved`. Add the clear finds of `build/xr/missing-functions.txt` to the
   seeds (`tools/missing_functions.py ... --write`) and regenerate until it
   lists none.
10. Build and run, with `RECOMP_BRINGUP=1`.

## No console window

`xr_windowed(<target>)` in the game's `CMakeLists.txt` links a windowed
program. Its `main()` then calls `xr_log_open()` before anything prints, and
reports startup errors with `xr_fail()`, which adds a message box when stderr
is not redirected (`src/xr_host.h`). `xr_ready()`, the last call before the
title starts, opens the window and ends the run when it, or the sound chip's
model, is not there: check anything else a title needs there too.

## Defaults in main.c

The toolkit's defaults are the other way round for every switch below, so
a title started from its template boots with no picture, sound, pad or
window. `xr_defaults_common()` sets these, plus `RECOMP_ACK_SLEEP=1` and
`RECOMP_NV2A_VK=1` (the toolkit's Vulkan renderer); change a shared default there, once for every game:

| Switch | Why | Shown by |
|---|---|---|
| `RECOMP_PB_EXEC=1` | The NV2A pushbuffer executor; without it nothing is drawn. With it on, `RECOMP_NV2A_VK` must be set too (`1` Vulkan, `0` software), or the toolkit ends the process. The runtime tests only that it is set (as for `AC97_READY`, `USB` and `FB_WINDOW`), so `xr_default`'s `presence_only` maps `0` to unset. | all |
| `RECOMP_AC97_READY=1` | The codec reports ready and the APU aperture reaches the APU model; without it no sound. | all |
| `RECOMP_USB=1`, `RECOMP_USB_PADS=1` | The pads. `2` for split screen. | all; Burnout 3: 2 |
| `RECOMP_FB_WINDOW=1` | The window, unless `--headless`. | all |
| `RECOMP_VBLANK=paced` | Vblanks at the display mode's rate. Unset means none at all. The title's own D3D completes its flips in its vblank routine and holds each to the interval it asked for, so without them nothing is shown, BlockUntilVerticalBlank returns at once and Sofdec movies stall (DOAX). `RECOMP_FLIP_INTERVAL=1..3` forces another interval. | all |
| `RECOMP_ETH_LINK=0` | No cable: there is no network card behind a link, and with one the network stack starts at boot (Burnout 3's DHCP held its loading screen 10 s). | all |
| `XR_FREEZE_DUMP=1` | Every thread's stack and the APU's voices when no flip comes for 3 s, so a 1-in-N hang in play leaves its cause in the log. Costs a 500 ms poll of one counter. | all |
| `RECOMP_ASYNC_IO=1` | A read on a handle opened for asynchronous I/O reports pending and completes later, as on the console. Without it MechAssault's cache streamer read zeros (an empty menu); Burnout 2 needs it for its streamed files. | MechAssault, Burnout 2; the others boot-checked as they move to it |

Not set yet: `RECOMP_VIDEO` += `p`, 480p in the console's video settings
(add the letter to the value); not yet run on our titles. The keyboard pad
stays off (`RECOMP_KEYBOARD=on` turns it on).

A switch only one XDK or title needs is set in that game's `main.c`, with
`xr_default()` before `xr_defaults_common()`. None is left: the last,
`RECOMP_APU_SSL_TICK=0` for Halo, went when the toolkit stopped raising
the sample-limit interrupt at all (6eb664b7).

`RECOMP_ACK_SLEEP=1` is set in every game for the `nv2a-ack-thread`
toolkit branch; the pinned toolkit ignores it until that branch lands.
Memory model 2 is the toolkit's only memory model: no memory switch but
`RECOMP_EXT_VMA` (Fable) is left to set.

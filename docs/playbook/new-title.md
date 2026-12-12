# New title checklist

Part of the [recompilation playbook](README.md).

1. `python -m tools.xbe_parser` (toolkit): note the XDK build, entry point,
   sections and libraries.
2. `tools.kernel_audit.coverage <analysis.json>` and
   `tools.kernel_audit.gen_ordinal_remap`: kernel gaps and the ordinal
   remap.
3. Start the repository from an existing game's layout (Shrapnel Prison):
   `regen.sh` with the new `GAME_ID`, `CMakeLists.txt`, the
   `common/static-cling` submodule, seeds in `config/seed_functions.json`,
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
6. Register D3D's fence: `xbox_Nv2aMirrorFence(g_pDevice_va, put_off,
   get_ptr_off)`. Find it in the D3D section: the function that loads
   `[g_pDevice]` and spins comparing `[[dev+get_ptr]]` with `[dev+put]`.
   XDK 4928 (Splinter Cell): `0x001FD160, 0x30, 0x34`; XDK 5849 (Burnout
   3): offsets `0x2C, 0x30`. Mirror only with `RECOMP_PB_EXEC=0`. With the
   software GPU on, hand the fence word (`[[g_pDevice]+get_ptr]`, once the
   device exists) to `nv2a_pb_set_semaphore_target`: the instant mirror
   lets the CPU race the GPU (flashing, partial frames). Also hand
   `nv2a_pb_set_wake_event` the KEVENT D3D's far fence wait sleeps on
   (`D3D_BlockOnTime`, once the GPU is 0x2000 or more behind: it patches
   software method 5 into the pushbuffer and waits on the miniport's
   event at miniport + 0x1A4). Without it that wait never ends: a hang
   under load. MechAssault (XDK 5849): device + 0x2564.
7. Call `nv2a_hook_init(offset)` and route faults at
   0xFD000000-0xFDFFFFFF to `nv2a_hook_handle_mmio` in the exception
   handler: the video overlay (PVIDEO) needs it.
8. Leave `XR_ABI_CHECK` off. It wraps every call in the generated C
   (250,000 in Fable) to catch truncated functions and clobbered registers,
   which slows every build; turn it on only to chase an `[ABI]`-type bug,
   then off again.
9. After the first regen, grep `build/xr/recomp.log` for `UNIMPL` and
   `unresolved`, run `tools/missed_prologues.py` and seed every hit.
10. Build and run.

## Defaults in main.c

The toolkit's defaults are the other way round for every switch below, so
a title started from its template boots with no picture, sound, pad or
window. `xr_defaults_common()` sets these, plus `RECOMP_ACK_SLEEP=1` and
`RECOMP_NV2A_VK=1` (the toolkit's Vulkan renderer); change a shared default there, once for every game:

| Switch | Why | Shown by |
|---|---|---|
| `RECOMP_PB_EXEC=1` | The software NV2A; without it nothing is drawn. The runtime tests only that it is set (as for `AC97_READY`, `USB` and `FB_WINDOW`), so `xr_default`'s `presence_only` maps `0` to unset. | all |
| `RECOMP_AC97_READY=1` | The codec reports ready and the APU aperture reaches the APU model; without it no sound. | all |
| `RECOMP_USB=1`, `RECOMP_USB_PADS=1` | The pads. `2` for split screen. | all; Burnout 3: 2 |
| `RECOMP_FB_WINDOW=1` | The window, unless `--headless`. | all |
| `RECOMP_VBLANK=paced` | 60 Hz vblanks. Unset means none at all. Without them BlockUntilVerticalBlank returns at once and Sofdec movies stall (DOAX), and XDK 3925's Present waits for ever (Halo). | all |
| `RECOMP_FLIP_PACING=1` | Holds each flip to the title's presentation interval; needs `RECOMP_VBLANK`. Without it the title runs at the monitor's rate (DOAX's attract mode, Burnout 3 in fast forward). | all (Splinter Cell and MechAssault 30 fps in play; Halo keeps its own 30 fps limiter) |
| `RECOMP_PGRAPH_TRAP=1` | D3D's software methods reach the title's own graphics interrupt handler, as on the console. XDK 3925's Present waits for ever without it (Halo), and the flips it queues are also when a deferred gamma ramp reaches the DAC: Splinter Cell's brightness and contrast did nothing without it. | Halo, Burnout 1, Fable, Splinter Cell; the others boot-checked as they move to it |
| `RECOMP_APU_SSL_ADVANCE=1` | A stream voice goes on through an empty segment list and never replays one it has played. Without it a late packet put a movie stream out of step for good (Burnout 3's attract trailer, XDK 5849), and Halo's dialogue popped at each line's end (XDK 3911). | all |
| `RECOMP_ETH_LINK=0` | No cable: there is no network card behind a link, and with one the network stack starts at boot (Burnout 3's DHCP held its loading screen 10 s). | all |
| `XR_FREEZE_DUMP=1` | Every thread's stack and the APU's voices when no flip comes for 3 s, so a 1-in-N hang in play leaves its cause in the log. Costs a 500 ms poll of one counter. | all |
| `RECOMP_ASYNC_IO=1` | A read on a handle opened for asynchronous I/O reports pending and completes later, as on the console. Without it MechAssault's cache streamer read zeros (an empty menu); Burnout 2 needs it for its streamed files. | MechAssault, Burnout 2; the others boot-checked as they move to it |

Not set yet: `RECOMP_VIDEO` += `p`, 480p in the console's video settings
(add the letter to the value, which may already hold `w` for
widescreen); not yet run on our titles. The keyboard pad
stays off (`RECOMP_KEYBOARD=1` turns it on).

Set these only for the XDK or title that needs them, with `xr_default()`
before `xr_defaults_common()`:

| Switch | When |
|---|---|
| `RECOMP_APU_SSL_TICK=0` | XDK 3911 DirectSound (Halo) resets the APU at every sample-limit interrupt; XDK 5849 needs the interrupt to finish initialising. |

`RECOMP_ACK_SLEEP=1` is set in every game for the `nv2a-ack-thread`
toolkit branch; the pinned toolkit ignores it until that branch lands.
`RECOMP_CONTIG_AVOID_IMAGE` and `RECOMP_HEAP_RECLAIM` are not set: memory
model 2, the default on Windows, ignores the first and always reclaims.

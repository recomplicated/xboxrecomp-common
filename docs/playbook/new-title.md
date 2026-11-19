# New title checklist

Part of the [recompilation playbook](README.md).

1. `python -m tools.xbe_parser` (toolkit): note the XDK build, entry point,
   sections and libraries.
2. `tools.kernel_audit.coverage <analysis.json>` and
   `tools.kernel_audit.gen_ordinal_remap`: kernel gaps and the ordinal
   remap.
3. Start the repository from an existing game's layout (Shrapnel Prison):
   `regen.sh` with the new `GAME_ID`, `CMakeLists.txt`, the two
   submodules, seeds in `config/seed_functions.json`.
4. Build `XR_DEBUG_SOURCES` in from day one: call `xr_debug_init()` at
   the top of `main()` and `xr_debug_start()` just before the entry point.
   That gives the crash report (generated function, guest registers, guest
   stack) and the `XR_*` hooks in the debugging files; `src/xr_debug.h`
   lists them.
5. Defaults in `main.c`:
   - `RECOMP_CONTIG_AVOID_IMAGE=1`.
   - `RECOMP_ETH_LINK=0`: no network link. With one, the network stack
     starts at boot (Burnout 3's DHCP held its loading screen 10 s).
   - The keyboard pad stays off (`RECOMP_KEYBOARD=1` turns it on).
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
8. Configure the first build with `-DXR_ABI_CHECK=ON`. It catches truncated
   functions and clobbered registers; turning it on later costs a full
   rebuild.
9. After the first regen, grep `build/xr/recomp.log` for `UNIMPL` and
   `unresolved`, run `tools/missed_prologues.py` and seed every hit.
10. Build and run.

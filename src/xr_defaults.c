/*
 * The environment defaults every recompiled game shares (see xr_defaults.h).
 * The toolkit's own defaults are the other way round for each, so a game
 * that set none of them would boot with no picture, sound, pad or window.
 */
#include "xr_defaults.h"

#include <stdlib.h>
#include <string.h>

void xr_default(const char *name, const char *value, int presence_only)
{
    const char *e = getenv(name);
    if (!e)
        _putenv_s(name, value);
    else if (presence_only && !strcmp(e, "0"))
        _putenv_s(name, "");   /* removes it */
}

void xr_defaults_common(int headless)
{
    /* The audio codec reports ready, and the APU aperture reaches the APU
     * model: without it no sound. Presence only, like USB, PB_EXEC and
     * FB_WINDOW: NAME=0 turns each off. */
    xr_default("RECOMP_AC97_READY", "1", 1);
    /* The USB pads; a game that wants two for split screen sets
     * RECOMP_USB_PADS=2 before this call. */
    xr_default("RECOMP_USB", "1", 1);
    xr_default("RECOMP_USB_PADS", "1", 0);
    /* The software NV2A: without it nothing is drawn. RECOMP_PB_EXEC=0 turns
     * it off for faster boot tracing. */
    xr_default("RECOMP_PB_EXEC", "1", 1);
    /* The GPU walks the pushbuffer as the DMA engine does, following every
     * JUMP; the segment scan ended at the first one, so a title replaying
     * recorded pushbuffers (RunPushBuffer) lost the fence releases after it
     * and D3D waited for ever (Fable). The walk needs D3D's software methods
     * trapped: its interrupt handler patches a buffer replayed while still
     * queued, and its far-fence wait sleeps until one wakes it (Halo's
     * flips need the traps too). RECOMP_PB_WALK=segment and
     * RECOMP_PGRAPH_TRAP=0 restore the old behaviour. */
    xr_default("RECOMP_PB_WALK", "dma", 0);
    xr_default("RECOMP_PGRAPH_TRAP", "1", 0);
    /* The one-CPU DISPATCH gate: raised-IRQL code and DirectSound's DPC never
     * run together, as on the console. Without it the DPC raced the title's
     * own DirectSound calls: a speech stream stopped (Splinter Cell, 1
     * headless run in 8), StopEx waited for ever (Burnout 3). */
    xr_default("RECOMP_DISPATCH_GATE", "1", 0);
    /* The console's frame rate: 60 Hz guest vblanks, and each flip held to
     * the presentation interval the title asks for. Without vblanks
     * BlockUntilVerticalBlank returns at once (DOAX's Sofdec movies stall)
     * and XDK 3925's Present waits for ever (Halo); without the hold a title
     * runs at the monitor's rate (Burnout 3 in fast forward).
     * RECOMP_FLIP_PACING=0 runs unpaced; RECOMP_VBLANK=0 turns vblanks off. */
    xr_default("RECOMP_VBLANK", "paced", 0);
    xr_default("RECOMP_FLIP_PACING", "1", 0);
    /* A stream voice goes on through an empty segment list and never replays
     * one it has played, as DirectSound expects. Under the toolkit's default
     * (xemu's rule) a late packet put Burnout 3's movie stream out of step for
     * good, and Halo's dialogue popped at each line's end on a replayed
     * segment. RECOMP_APU_SSL_ADVANCE=0 restores xemu's rule. */
    xr_default("RECOMP_APU_SSL_ADVANCE", "1", 0);
    /* The NV2A ack thread sleeps between kickoffs instead of polling (a core
     * down to 5-12%, no cost). Read by the toolkit's nv2a-ack-thread branch;
     * a toolkit without it ignores the variable. */
    xr_default("RECOMP_ACK_SLEEP", "1", 0);
    /* No Ethernet cable: there is no network card behind a link, and with one
     * the network stack starts at boot (Burnout 3's DHCP held its loading
     * screen 10 s). RECOMP_ETH_LINK=1 reports the link. */
    xr_default("RECOMP_ETH_LINK", "0", 0);
    /* Every thread's stack and the APU's voices when flips stop for 3 s
     * (xr_debug.c; XR_FREEZE_MINIDUMP=<s> adds a process dump), so a rare
     * hang in play leaves its cause in the log; a 500 ms poll of one counter.
     * XR_FREEZE_DUMP=0 turns it off. */
    xr_default("XR_FREEZE_DUMP", "1", 0);
    /* A read on a handle opened for asynchronous I/O reports STATUS_PENDING
     * and completes later, as on the console. Without it MechAssault's cache
     * streamer read zeros (an empty menu), and Burnout 2 needs it for the
     * files it streams. Presence only: RECOMP_ASYNC_IO=0 turns it off. */
    xr_default("RECOMP_ASYNC_IO", "1", 1);
    /* The toolkit's pushbuffer Vulkan renderer. RECOMP_NV2A_VK=0 turns it
     * off. */
    xr_default("RECOMP_NV2A_VK", "1", 0);
    if (!headless)
        xr_default("RECOMP_FB_WINDOW", "1", 1);
}

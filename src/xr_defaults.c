/*
 * The environment defaults every recompiled game shares (see xr_defaults.h).
 * The toolkit's own defaults are the other way round for each, so a game
 * that set none of them would boot with no picture, sound, pad or window.
 */
#include "xr_defaults.h"
#include "xr_mods.h"

#include <stdlib.h>
#include <string.h>
#if !defined(_WIN32)
#include <windows.h>      /* src/posix: _putenv_s */
#endif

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
    /* The NV2A pushbuffer executor: without it nothing is drawn.
     * RECOMP_PB_EXEC=0 turns it off for faster boot tracing. */
    xr_default("RECOMP_PB_EXEC", "1", 1);
    /* Guest vblanks at the display mode's rate. The title's own D3D
     * completes each flip in its vblank routine, so without them nothing is
     * shown; BlockUntilVerticalBlank would return at once, too (DOAX's
     * Sofdec movies stall). RECOMP_VBLANK=0 turns them off. */
    xr_default("RECOMP_VBLANK", "paced", 0);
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
    /* The toolkit's Vulkan renderer draws what the pushbuffer executor reads;
     * RECOMP_NV2A_VK=0 draws in software. The toolkit ends the process when
     * this is unset with RECOMP_PB_EXEC on, or when Vulkan cannot start. */
    xr_default("RECOMP_NV2A_VK", "1", 0);
    if (!headless)
        xr_default("RECOMP_FB_WINDOW", "1", 1);
    /* Not a default: the player's mods, before the title opens a file. */
    xr_mods_start();
}

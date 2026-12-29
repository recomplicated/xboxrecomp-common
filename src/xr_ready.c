/* The last check before the title starts (xr_host.h). */
#include <stdio.h>
#include <windows.h>

#include "xr_host.h"
#include "../video/host_window.h"
#include "../nv2a_vk/nv2a_vk.h"

#define WINDOW_MS 10000u                /* a driver's first window takes a few hundred */

extern struct MCPXAPUState *g_apu_state;

static void check(const char *failed, const char *why)
{
    if (!failed)
        return;
    xr_fail("%s%s%s", why ? why : "", why ? ": " : "", failed);
    fflush(stdout);
    fflush(stderr);
    TerminateProcess(GetCurrentProcess(), 1);
}

void xr_ready(void)
{
    ULONGLONG from = GetTickCount64();

    check(g_apu_state ? NULL : "The sound chip's model could not start", NULL);
    xbox_HostWindowOpen();
    check(nv2a_vk_window_wait(WINDOW_MS), "The game's window could not be opened");
    printf("Ready: the window took %u ms\n", (unsigned)(GetTickCount64() - from));
}

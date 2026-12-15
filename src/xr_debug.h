/*
 * Debugging support every recompiled game shares: an exception handler with a
 * crash report, and debug hooks switched on by environment variables.
 *
 * Use: call xr_debug_init() at the top of main(), before anything can fault,
 * and xr_debug_start() on the thread that runs the guest, once guest memory
 * is mapped and g_esp is set, just before the XBE entry point.
 *
 * The exception handler routes faults on trapped hardware registers (the
 * NV2A video overlay page, then the toolkit's APU and USB models) and turns
 * any other access violation into a crash report: the faulting generated
 * function (from the game's PDB), the guest registers and the guest stack.
 *
 * Guest addresses below are hex virtual addresses; window addresses
 * (0x80000000 + physical) work too.
 *
 *   XR_PEEK=va[,*va...]  at a crash, dump 64 bytes at each address; a leading
 *                        '*' dereferences once ("*2d66c4": the memory the
 *                        dword at 0x2D66C4 points to)
 *   XR_PEEK_AT=N         also dump them N seconds in
 *   XR_WATCH=va[,va...]  hardware write watchpoints (up to 4, 4 bytes each) on
 *                        the guest thread: each write prints the value, the
 *                        writing generated function and the guest stack
 *   XR_POLL=va[,va...]   print each change of these dwords (up to 16, read
 *                        every 20 ms), whichever thread writes them
 *   XR_SAMPLE=N          N seconds in, sample the guest thread ~5 s and print
 *                        its hottest generated functions
 *   XR_SHOTS=N           every N seconds, save the software GPU's frame to
 *                        runs/shots/fNNN.bmp (needs the window and
 *                        RECOMP_NV2A_VK=0: no picture under Vulkan)
 *   XR_FREEZE_DUMP=N     once frames have started, when no flip comes for N
 *                        seconds (1: 3 s), print every thread's host stack and
 *                        guest stack, once per stall (a long load prints one
 *                        too); needs the toolkit's nv2a_pb_flip_count
 */
#ifndef XR_DEBUG_H
#define XR_DEBUG_H

#include <stdint.h>

void xr_debug_init(void);
void xr_debug_start(void);

/* Whether [va, va+len) is guest memory that can be read: RAM, the contiguous
 * window, or wherever else the toolkit has mapped guest memory (the heap and
 * the stacks, when they are above RAM). */
int xr_guest_readable(uint32_t va, uint32_t len);

/* "  in sub_XXXXXXXX+0x.. (file:line)" for a host code address, on stderr. */
void xr_print_host_symbol(void *addr);

/* The top of the guest stack at esp and the return addresses in it, on stderr. */
void xr_print_guest_stack_at(uint32_t esp);

#endif

/*
 * xr_debug.h and xr_host.h off Windows: the fault handler with a crash report,
 * the report of a stall (XR_FREEZE_DUMP), and startup errors. The other XR_*
 * switches, the log file and release folders are Windows only (xr_debug.c,
 * xr_host.c).
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <dlfcn.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <time.h>
#include <ucontext.h>
#include <unistd.h>
#include <unwind.h>

#include "../platform/host_log.h"
#include "kernel.h"
#include "xbox_memory_layout.h"
#include "xr_debug.h"
#include "xr_host.h"

#ifndef RECOMP_REGS_IN_ONE
extern RECOMP_TLS uint32_t g_eax, g_ecx, g_edx, g_esp;
extern RECOMP_TLS uint32_t g_ebx, g_esi, g_edi;
#endif
extern ptrdiff_t g_xbox_mem_offset;
extern uint32_t nv2a_pb_flip_count(void);
extern void mcpx_apu_debug_dump_voices(const char *why);

/* ---- xr_host.h ------------------------------------------------------------ */

void xr_log_open(void) {}

int xr_installed(const char *save_dir_variable)
{
    (void)save_dir_variable;
    return 0;
}

void xr_fail(const char *format, ...)
{
    char text[1024];
    va_list args;

    va_start(args, format);
    vsnprintf(text, sizeof text, format, args);
    va_end(args);
    xbox_HostLog("%s\n", text);
    xbox_HostLogFlush();
}

/* ---- guest memory, symbols, stacks ---------------------------------------- */

/* Copies what is there; the kernel says so instead of a fault. */
static int host_read(uintptr_t from, void *to, size_t n)
{
    struct iovec here = { to, n }, there = { (void *)from, n };

    return process_vm_readv(getpid(), &here, 1, &there, 1, 0) == (ssize_t)n;
}

int xr_guest_readable(uint32_t va, uint32_t len)
{
    uint64_t end = (uint64_t)va + len, p;
    char c;

    if (!len || va < 0x00010000u || end > 0x100000000ull)
        return 0;
    for (p = va; p < end; p = (p | 0xFFFu) + 1)
        if (!host_read((uintptr_t)g_xbox_mem_offset + (uintptr_t)p, &c, 1))
            return 0;
    return 1;
}

void xr_print_host_symbol(void *addr)
{
    Dl_info at;

    if (!dladdr(addr, &at) || !at.dli_fname)
        fprintf(stderr, "  at %p\n", addr);
    else
        fprintf(stderr, "  in %s+0x%lx (%s+0x%lx)\n", at.dli_sname ? at.dli_sname : "?",
                at.dli_sname ? (unsigned long)((char *)addr - (char *)at.dli_saddr) : 0ul,
                strrchr(at.dli_fname, '/') ? strrchr(at.dli_fname, '/') + 1 : at.dli_fname,
                (unsigned long)((char *)addr - (char *)at.dli_fbase));
}

void xr_print_guest_stack_at(uint32_t esp)
{
    uint32_t words[256];
    int n = 0, i, shown = 0;

    while (n < 256 && host_read((uintptr_t)g_xbox_mem_offset + esp + (uint32_t)n * 4, &words[n], 4))
        n++;
    if (!esp || !n)
        return;
    fprintf(stderr, "  guest stack @%08X, return candidates:", esp);
    for (i = 0; i < n && shown < 14; i++)
        if (words[i] > g_xbox_code_lo && words[i] < g_xbox_code_hi) {
            fprintf(stderr, " %08X", words[i]);
            shown++;
        }
    fprintf(stderr, "\n");
}

static _Unwind_Reason_Code frame(struct _Unwind_Context *c, void *left)
{
    uintptr_t pc = _Unwind_GetIP(c);

    if (!pc || !(*(int *)left)--)
        return _URC_END_OF_STACK;
    xr_print_host_symbol((void *)pc);
    return _URC_NO_REASON;
}

static void this_stack(void)
{
    int left = 24;

    _Unwind_Backtrace(frame, &left);
}

/* ---- faults ---------------------------------------------------------------- */

static void on_fault(int sig, siginfo_t *si, void *ucv)
{
    static volatile int reported;

    if (sig != SIGABRT && sig != SIGILL
        && xbox_PosixMmioFault(ucv, (uintptr_t)si->si_addr))
        return;
    if (!__atomic_exchange_n(&reported, 1, __ATOMIC_SEQ_CST)) {
        ucontext_t *uc = (ucontext_t *)ucv;
#if defined(__aarch64__)
        void *pc = (void *)uc->uc_mcontext.pc;
#else
        void *pc = (void *)uc->uc_mcontext.gregs[REG_RIP];
#endif
        xbox_HostLogFlush();        /* the rest straight to stderr, as the log's writer may be hit */
        fprintf(stderr, "[CRASH] signal %d (code %d) at %p, address %p, guest VA 0x%08X\n", sig,
                si->si_code, pc, si->si_addr,
                (uint32_t)((uintptr_t)si->si_addr - (uintptr_t)g_xbox_mem_offset));
        fprintf(stderr, "  eax=%08X ecx=%08X edx=%08X ebx=%08X esi=%08X edi=%08X esp=%08X\n",
                g_eax, g_ecx, g_edx, g_ebx, g_esi, g_edi, g_esp);
        xr_print_host_symbol(pc);
        this_stack();
        xr_print_guest_stack_at(g_esp);
        fflush(stderr);
    }
    signal(sig, SIG_DFL);           /* the system's own report, and the end */
    if (sig == SIGABRT)
        raise(sig);
}

/* ---- XR_FREEZE_DUMP --------------------------------------------------------- */

#define STACK_SIGNAL (SIGRTMIN + 6)

static volatile int s_said;

static void on_stack_signal(int sig)
{
    char name[32] = "";

    (void)sig;
    pthread_getname_np(pthread_self(), name, sizeof name);
    fprintf(stderr, "[FREEZE] thread %d %s\n", (int)gettid(), name);
    this_stack();
    if (g_esp)
        xr_print_guest_stack_at(g_esp);
    s_said = 1;
}

static void freeze_dump(unsigned secs, uint32_t flips)
{
    DIR *d = opendir("/proc/self/task");
    struct dirent *e;

    xbox_HostLogFlush();
    fprintf(stderr, "[FREEZE] no flip for %u s (%u so far); every thread's stack:\n", secs, flips);
    while (d && (e = readdir(d)) != NULL) {
        int tid = atoi(e->d_name), i;

        if (!tid || tid == (int)gettid())
            continue;
        s_said = 0;
        if (syscall(SYS_tgkill, getpid(), tid, STACK_SIGNAL) != 0)
            continue;
        for (i = 0; i < 200 && !s_said; i++)    /* one at a time */
            usleep(1000);
    }
    if (d)
        closedir(d);
    mcpx_apu_debug_dump_voices("freeze");
    fprintf(stderr, "[FREEZE] end\n");
    fflush(stderr);
}

/* Armed by the first flip, then one report a stall. */
static void *freeze_watcher(void *arg)
{
    unsigned secs = (unsigned)(uintptr_t)arg, still = 0;
    uint32_t seen = 0;

    for (;;) {
        uint32_t f;

        usleep(500000);
        f = nv2a_pb_flip_count();
        still = f == seen ? still + 1 : 0;
        seen = f;
        if (f && still == secs * 2)
            freeze_dump(secs, f);
    }
    return NULL;
}

/* ---- xr_debug.h -------------------------------------------------------------- */

void xr_debug_init(void)
{
    static const int fatal[] = { SIGSEGV, SIGBUS, SIGILL, SIGABRT };
    struct sigaction sa;
    size_t i;

    memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = on_fault;
    /* NODEFER: another trapped register may be touched while one is served. */
    sa.sa_flags = SA_SIGINFO | SA_NODEFER;
    for (i = 0; i < sizeof fatal / sizeof *fatal; i++)
        sigaction(fatal[i], &sa, NULL);
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_stack_signal;
    sa.sa_flags = SA_RESTART;
    sigaction(STACK_SIGNAL, &sa, NULL);
}

void xr_debug_start(void)
{
    const char *v = getenv("XR_FREEZE_DUMP");
    int secs = v ? atoi(v) : 0;
    pthread_t th;

    if (secs > 0)
        pthread_create(&th, NULL, freeze_watcher, (void *)(uintptr_t)(secs > 1 ? secs : 3));
}

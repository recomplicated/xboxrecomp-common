/*
 * Debugging support every recompiled game shares; see xr_debug.h.
 *
 * Compiled into the game, with the toolkit's include directories (src,
 * src/kernel) and the game's PDB, which names every generated function.
 */
#include <windows.h>
#include <dbghelp.h>
#include <tlhelp32.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "kernel.h"
#include "../platform/host_log.h"         /* beside kernel.h's folder in the toolkit */
#include "xbox_memory_layout.h"
#include "xr_debug.h"

/* RECOMP_TLS is required: the runtime defines these thread-local, and a plain
 * extern resolves to the image's TLS template rather than this thread's copy. */
#ifndef RECOMP_REGS_IN_ONE
extern RECOMP_TLS uint32_t g_eax, g_ecx, g_edx, g_esp;
extern RECOMP_TLS uint32_t g_ebx, g_esi, g_edi;
#endif
extern ptrdiff_t g_xbox_mem_offset;

/* The toolkit's NV2A register model (nv2a_mmio_hook.h, declared here to keep
 * its platform header out of a file that includes windows.h) and frame dump. */
extern bool nv2a_hook_handle_mmio(PCONTEXT ctx, uintptr_t fault_addr,
                                  uint32_t fault_xbox_va, int is_write);
extern int xbox_FramebufferDumpBmp(const char *path);

#define GUEST_PTR(va) ((void *)((uintptr_t)g_xbox_mem_offset + (uint32_t)(va)))

/* A log line. A thread that crashed writes its own, in case it was a thread
 * the log's writer needs. */
static RECOMP_TLS int t_crashed;

static void say(const char *format, ...)
{
    char text[1024];
    va_list args;

    va_start(args, format);
    vsnprintf(text, sizeof text, format, args);
    va_end(args);
    if (t_crashed)
        fputs(text, stderr);
    else
        xbox_HostLog("%s", text);
}

/* ── Symbols and the guest stack ──────────────────────────────────────── */

/* Every generated function is a real symbol, so dbghelp turns a host code
 * address into the guest function (sub_XXXXXXXX) it belongs to. */
void xr_print_host_symbol(void *addr)
{
    char buf[sizeof(SYMBOL_INFO) + 256];
    SYMBOL_INFO *sym = (SYMBOL_INFO *)buf;
    DWORD64 disp = 0;
    IMAGEHLP_LINE64 line;
    DWORD ldisp = 0;

    memset(buf, 0, sizeof(buf));
    sym->SizeOfStruct = sizeof(SYMBOL_INFO);
    sym->MaxNameLen = 255;
    if (SymFromAddr(GetCurrentProcess(), (DWORD64)(uintptr_t)addr, &disp, sym))
        say("  in %s+0x%llX", sym->Name, (unsigned long long)disp);
    memset(&line, 0, sizeof(line));
    line.SizeOfStruct = sizeof(line);
    if (SymGetLineFromAddr64(GetCurrentProcess(), (DWORD64)(uintptr_t)addr,
                             &ldisp, &line))
        say(" (%s:%lu)", line.FileName, line.LineNumber);
    say("\n");
}

/* RAM below 64 MB and the contiguous window are always there. Where the heap
 * and the stacks are depends on the toolkit (in RAM, or in an arena above
 * it), and so does whether anything is mapped above RAM at all, so any other
 * address is asked of the host: committed and not protected. */
int xr_guest_readable(uint32_t va, uint32_t len)
{
    uint64_t end = (uint64_t)va + len;
    uintptr_t p, stop;

    if ((va >= 0x00010000u && end < 0x04000000u)
            || (va >= 0x80000000u && end < 0x84000000u))
        return 1;
    if (va < 0x00010000u || end > 0x100000000ull)
        return 0;
    p = (uintptr_t)GUEST_PTR(va);
    stop = p + len;
    do {
        MEMORY_BASIC_INFORMATION mbi;
        if (!VirtualQuery((void *)p, &mbi, sizeof mbi) || mbi.State != MEM_COMMIT
                || !mbi.Protect || (mbi.Protect & (PAGE_NOACCESS | PAGE_GUARD)))
            return 0;
        p = (uintptr_t)mbi.BaseAddress + mbi.RegionSize;
    } while (p < stop);
    return 1;
}

/* Return addresses on the guest stack that land in code: a cheap guest
 * backtrace, since the host stack only shows generated C frames. */
void xr_print_guest_stack_at(uint32_t esp)
{
    const uint32_t *sp;
    int i, shown = 0, words;

    /* As much as is readable: a stack pointer gone wrong must not fault the
     * report that is about to say so. */
    words = !g_xbox_mem_offset || !esp ? 0
          : xr_guest_readable(esp, 256 * 4) ? 256
          : xr_guest_readable(esp, 16 * 4) ? 16 : 0;
    if (!words) {
        if (esp)
            say("  guest stack @%08X: not readable\n", esp);
        return;
    }
    sp = (const uint32_t *)GUEST_PTR(esp);
    say("  guest stack @%08X:", esp);
    for (i = 0; i < 16; i++)
        say("%s%08X", (i % 8) ? " " : "\n    ", sp[i]);
    say("\n  guest return candidates:");
    for (i = 0; i < words && shown < 12; i++) {
        uint32_t v = sp[i];
        if (v > g_xbox_code_lo && v < g_xbox_code_hi) {
            say(" %08X", v);
            shown++;
        }
    }
    if (!shown)
        say(" (none in range)");
    say("\n");
}

/* Another thread's copy of a thread-local (g_esp is one): its TEB's TLS
 * array, at this module's index, plus the variable's offset in our block. */
typedef struct {
    LONG ExitStatus; PVOID TebBaseAddress; PVOID ClientId[2];
    ULONG_PTR AffinityMask; LONG Priority, BasePriority;
} XR_THREAD_BASIC_INFORMATION;
extern ULONG _tls_index;

static uint32_t other_thread_tls_u32(HANDLE th, const uint32_t *mine)
{
    typedef LONG (NTAPI *query_fn)(HANDLE, int, PVOID, ULONG, PULONG);
    static query_fn query;
    XR_THREAD_BASIC_INFORMATION tbi;
    char **mine_tls = *(char ***)((char *)NtCurrentTeb() + 0x58);
    char **its_tls;

    if (!query)
        query = (query_fn)(void *)GetProcAddress(GetModuleHandleA("ntdll.dll"),
                                                 "NtQueryInformationThread");
    if (!query || query(th, 0, &tbi, sizeof tbi, NULL) != 0)
        return 0;
    its_tls = *(char ***)((char *)tbi.TebBaseAddress + 0x58);
    if (!its_tls || !its_tls[_tls_index])
        return 0;
    return *(const uint32_t *)(its_tls[_tls_index]
                               + ((const char *)mine - mine_tls[_tls_index]));
}

/* ── XR_PEEK, XR_PEEK_AT ──────────────────────────────────────────────── */

static void dump_peeks(void)
{
    const char *spec = getenv("XR_PEEK");
    char buf[512], *tok, *ctx = NULL;

    if (!spec || !g_xbox_mem_offset)
        return;
    strncpy(buf, spec, sizeof buf - 1);
    buf[sizeof buf - 1] = 0;
    for (tok = strtok_s(buf, ",", &ctx); tok; tok = strtok_s(NULL, ",", &ctx)) {
        int deref = (*tok == '*');
        uint32_t va = (uint32_t)strtoul(tok + deref, NULL, 16), i;
        const uint8_t *p;

        if (deref) {
            if (!xr_guest_readable(va, 4)) {
                say("  peek *%08X: address out of range\n", va);
                continue;
            }
            say("  peek *%08X -> ", va);
            va = *(const uint32_t *)GUEST_PTR(va);
        } else
            say("  peek ");
        if (!xr_guest_readable(va, 64)) {
            say("%08X: out of range\n", va);
            continue;
        }
        p = (const uint8_t *)GUEST_PTR(va);
        say("%08X:", va);
        for (i = 0; i < 64; i++)
            say("%s%02X", (i % 16) ? " " : "\n    ", p[i]);
        say("\n");
    }
}

static DWORD WINAPI peek_at(LPVOID arg)
{
    Sleep((DWORD)(uintptr_t)arg * 1000u);
    say("[PEEK] at %u s:\n", (unsigned)(uintptr_t)arg);
    dump_peeks();
    return 0;
}

/* ── XR_WATCH ─────────────────────────────────────────────────────────── */

static uint32_t s_watch_va[4];
static int s_watch_n;
static volatile LONG s_watch_hits;
static ULONGLONG s_watch_t0;

/* Debug registers are a thread's own and can only be set while it is
 * suspended. 0 when the thread could not be armed (it ended meanwhile). */
static int watch_arm_thread(HANDLE th)
{
    CONTEXT c;
    int i, ok;

    if (SuspendThread(th) == (DWORD)-1)
        return 0;
    memset(&c, 0, sizeof c);
    c.ContextFlags = CONTEXT_DEBUG_REGISTERS;
    ok = GetThreadContext(th, &c);
    for (i = 0; ok && i < s_watch_n; i++) {
        (&c.Dr0)[i] = (DWORD64)(uintptr_t)GUEST_PTR(s_watch_va[i]);
        c.Dr7 |= 1ull << (i * 2);               /* local enable */
        c.Dr7 |= 1ull << (16 + i * 4);          /* R/W = 01: write */
        c.Dr7 |= 3ull << (18 + i * 4);          /* LEN = 11: 4 bytes */
    }
    ok = ok && SetThreadContext(th, &c);
    ResumeThread(th);
    return ok;
}

/* Arms every thread of the process but this one, then every 10 ms the ones
 * started since: a write shows whichever thread makes it, the toolkit's own
 * included. A thread's first 10 ms can go unseen. */
#define WATCH_THREADS 1024
static DWORD WINAPI watch_threads(LPVOID started)
{
    static DWORD armed[WATCH_THREADS], now[WATCH_THREADS];
    int n = 0, full = 0;
    DWORD pid = GetCurrentProcessId(), me = GetCurrentThreadId();

    for (;;) {
        HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
        THREADENTRY32 te;
        int m = 0;

        te.dwSize = sizeof te;
        if (snap != INVALID_HANDLE_VALUE && Thread32First(snap, &te)) {
            do {
                int k, seen = 0;
                HANDLE th;

                if (te.th32OwnerProcessID != pid || te.th32ThreadID == me)
                    continue;
                if (m == WATCH_THREADS) {
                    if (!full++)
                        say("[WATCH] over %d threads: the rest are not watched\n",
                            WATCH_THREADS);
                    break;
                }
                for (k = 0; k < n && !seen; k++)
                    seen = armed[k] == te.th32ThreadID;
                if (!seen) {
                    th = OpenThread(THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT | THREAD_SET_CONTEXT,
                                    FALSE, te.th32ThreadID);
                    seen = th && watch_arm_thread(th);
                    if (th)
                        CloseHandle(th);
                }
                if (seen)
                    now[m++] = te.th32ThreadID;
            } while (Thread32Next(snap, &te));
        }
        if (snap != INVALID_HANDLE_VALUE)
            CloseHandle(snap);
        /* Only the threads still there stay listed: an id is used again. */
        memcpy(armed, now, m * sizeof now[0]);
        n = m;
        if (started) {
            SetEvent((HANDLE)started);
            started = NULL;
        }
        Sleep(10);
    }
}

static void watch_start(void)
{
    const char *spec = getenv("XR_WATCH");
    char buf[256], *tok, *ctx = NULL;
    HANDLE started;

    if (!spec)
        return;
    strncpy(buf, spec, sizeof buf - 1);
    buf[sizeof buf - 1] = 0;
    for (tok = strtok_s(buf, ",", &ctx); tok && s_watch_n < 4;
         tok = strtok_s(NULL, ",", &ctx))
        s_watch_va[s_watch_n++] = (uint32_t)strtoul(tok, NULL, 16) & ~3u;
    if (!s_watch_n)
        return;
    s_watch_t0 = GetTickCount64();
    started = CreateEventW(NULL, TRUE, FALSE, NULL);
    CloseHandle(CreateThread(NULL, 0, watch_threads, started, 0, NULL));
    WaitForSingleObject(started, INFINITE);     /* this thread is armed from here */
    CloseHandle(started);
    say("[WATCH] %d write watchpoint(s) armed on every thread\n", s_watch_n);
}

/* 1 when the single step was a watchpoint's. The guest registers and stack
 * are the writing thread's: all 0, and no stack, on a thread that runs no
 * guest code. */
static int watch_hit(PEXCEPTION_POINTERS ep)
{
    DWORD64 dr6 = ep->ContextRecord->Dr6;
    int i, hit = 0;

    for (i = 0; i < s_watch_n; i++) {
        if (!(dr6 & (1ull << i)))
            continue;
        hit = 1;
        if (InterlockedIncrement(&s_watch_hits) <= 200) {
            say("[WATCH] +%llu ms thread %lu: write %08X = %08X (eax=%08X ecx=%08X esi=%08X edi=%08X esp=%08X)\n",
                (unsigned long long)(GetTickCount64() - s_watch_t0), GetCurrentThreadId(),
                s_watch_va[i], *(uint32_t *)GUEST_PTR(s_watch_va[i]),
                g_eax, g_ecx, g_esi, g_edi, g_esp);
            xr_print_host_symbol((void *)ep->ContextRecord->Rip);
            xr_print_guest_stack_at(g_esp);
        }
    }
    if (hit)
        ep->ContextRecord->Dr6 = 0;
    return hit;
}

/* ── XR_POLL ──────────────────────────────────────────────────────────── */

static DWORD WINAPI poll_thread(LPVOID arg)
{
    char buf[256], *tok, *ctx = NULL;
    uint32_t va[16], last[16];
    int n = 0, i;
    ULONGLONG t0 = GetTickCount64();

    (void)arg;
    strncpy(buf, getenv("XR_POLL"), sizeof buf - 1);
    buf[sizeof buf - 1] = 0;
    for (tok = strtok_s(buf, ",", &ctx); tok && n < 16; tok = strtok_s(NULL, ",", &ctx))
        if (xr_guest_readable(va[n] = (uint32_t)strtoul(tok, NULL, 16) & ~3u, 4))
            last[n++] = 0xDEADBEEFu;
    for (;;) {
        for (i = 0; i < n; i++) {
            uint32_t v = *(volatile const uint32_t *)GUEST_PTR(va[i]);
            if (v != last[i]) {
                say("[POLL] t=%.2fs %08X = %08X (%d)\n",
                    (double)(GetTickCount64() - t0) / 1000.0, va[i], v, (int)v);
                last[i] = v;
            }
        }
        Sleep(20);
    }
}

/* ── XR_SAMPLE ────────────────────────────────────────────────────────── */

#define SAMPLE_MAX 64
static HANDLE s_main_thread;

/* 300 samples of the guest thread's host RIP (~5 s at Sleep granularity),
 * reported by function: names where a busy-wait spins without calling the
 * kernel, which no log shows. Every 100th sample also prints the guest stack. */
static DWORD WINAPI sampler(LPVOID arg)
{
    struct { DWORD64 base; char name[64]; unsigned n; } hot[SAMPLE_MAX];
    int nhot = 0, i, j, total = 0;
    char buf[sizeof(SYMBOL_INFO) + 256];
    SYMBOL_INFO *sym = (SYMBOL_INFO *)buf;

    Sleep((DWORD)(uintptr_t)arg * 1000u);
    for (i = 0; i < 300; i++, Sleep(2)) {
        CONTEXT c;
        DWORD64 disp = 0;
        uint32_t esp;

        memset(&c, 0, sizeof c);
        c.ContextFlags = CONTEXT_CONTROL;
        if (SuspendThread(s_main_thread) == (DWORD)-1)
            break;
        GetThreadContext(s_main_thread, &c);
        /* Read while suspended, print after: the guest may hold stderr. */
        esp = (i % 100 == 50) ? other_thread_tls_u32(s_main_thread, &g_esp) : 0;
        ResumeThread(s_main_thread);
        if (esp) {
            say("[SAMPLE] #%d rip 0x%llX\n", i, (unsigned long long)c.Rip);
            xr_print_guest_stack_at(esp);
        }
        memset(buf, 0, sizeof buf);
        sym->SizeOfStruct = sizeof(SYMBOL_INFO);
        sym->MaxNameLen = 255;
        if (!SymFromAddr(GetCurrentProcess(), c.Rip, &disp, sym)) {
            /* No symbol: keep the raw address, bucketed by 64 bytes so one
             * loop lands in one row. */
            snprintf(sym->Name, 64, "rip 0x%llX", (unsigned long long)(c.Rip & ~63ull));
            sym->Address = c.Rip & ~63ull;
        }
        total++;
        for (j = 0; j < nhot && hot[j].base != sym->Address; j++)
            ;
        if (j == nhot) {
            if (nhot == SAMPLE_MAX)
                continue;
            hot[nhot].base = sym->Address;
            strncpy(hot[nhot].name, sym->Name, 63);
            hot[nhot].name[63] = 0;
            hot[nhot++].n = 0;
        }
        hot[j].n++;
    }
    say("[SAMPLE] %d samples of the main thread:\n", total);
    for (i = 0; i < 15 && i < nhot; i++) {
        int best = i;
        for (j = i + 1; j < nhot; j++)
            if (hot[j].n > hot[best].n)
                best = j;
        if (best != i) {
            char tmp[sizeof hot[0]];
            memcpy(tmp, &hot[i], sizeof tmp);
            memcpy(&hot[i], &hot[best], sizeof tmp);
            memcpy(&hot[best], tmp, sizeof tmp);
        }
        say("  %5.1f%%  %s\n", 100.0 * hot[i].n / total, hot[i].name);
    }
    return 0;
}

/* ── XR_SHOTS ─────────────────────────────────────────────────────────── */

/* Saved frames are game data: runs/ is ignored by git; never distribute them. */
static DWORD WINAPI shots(LPVOID arg)
{
    unsigned period = (unsigned)(uintptr_t)arg, n;
    char path[64];

    CreateDirectoryA("runs", NULL);
    CreateDirectoryA("runs\\shots", NULL);
    for (n = 0;; n++) {
        Sleep(period * 1000u);
        snprintf(path, sizeof path, "runs\\shots\\f%03u.bmp", n);
        if (xbox_FramebufferDumpBmp(path) != 0)
            say("[SHOT] %s: no framebuffer yet\n", path);
    }
}

/* ── XR_FREEZE_DUMP ───────────────────────────────────────────────────── */

/* name is fallback when nothing linked in defines it. */
#if defined(_MSC_VER)
#  define XR_STANDIN(ret, name, args, fallback) \
    __pragma(comment(linker, "/alternatename:" #name "=" #fallback))
#else
#  define XR_STANDIN(ret, name, args, fallback) \
    extern ret name args __attribute__((weak, alias(#fallback)));
#endif

/* The toolkit's flip count. An older toolkit lacks it: the linker then takes
 * the stand-in below, and the watcher says so instead of starting. */
extern uint32_t nv2a_pb_flip_count(void);
uint32_t xr_no_flip_count(void) { return 0; }
XR_STANDIN(uint32_t, nv2a_pb_flip_count, (void), xr_no_flip_count)

/* The APU's voice dump (every listed voice, and any active one no list
 * reaches, with its last command). An older toolkit lacks it: then nothing. */
extern void mcpx_apu_debug_dump_voices(const char *why);
void xr_no_apu_dump(const char *why) { (void)why; }
XR_STANDIN(void, mcpx_apu_debug_dump_voices, (const char *why), xr_no_apu_dump)

#define FREEZE_THREADS 256
static DWORD s_fz_tid[FREEZE_THREADS];
static HANDLE s_fz_th[FREEZE_THREADS];
static CONTEXT s_fz_ctx[FREEZE_THREADS];
static uint32_t s_fz_esp[FREEZE_THREADS];
static int s_fz_ok[FREEZE_THREADS];

static int host_readable(DWORD64 p, SIZE_T n)
{
    MEMORY_BASIC_INFORMATION m;
    if (!VirtualQuery((LPCVOID)(uintptr_t)p, &m, sizeof m) || m.State != MEM_COMMIT
            || (m.Protect & (PAGE_GUARD | PAGE_NOACCESS)))
        return 0;
    return p + n <= (DWORD64)(uintptr_t)m.BaseAddress + m.RegionSize;
}

/* The host stack from saved registers; every read is checked first, since a
 * fault here would reach the handler above as a crash. */
static void freeze_walk(CONTEXT c)
{
    int i;
    for (i = 0; i < 32 && c.Rip; i++) {
        DWORD64 base = 0, frame = 0;
        PRUNTIME_FUNCTION f;
        PVOID data = NULL;

        xr_print_host_symbol((void *)(uintptr_t)c.Rip);
        if (!host_readable(c.Rsp, 512))
            break;
        f = RtlLookupFunctionEntry(c.Rip, &base, NULL);
        if (!f) {                       /* a leaf: the return address is on top */
            c.Rip = *(DWORD64 *)(uintptr_t)c.Rsp;
            c.Rsp += 8;
        } else {
            RtlVirtualUnwind(UNW_FLAG_NHANDLER, base, c.Rip, f, &c, &data, &frame, NULL);
        }
    }
}

/* Each thread is suspended only to read its registers and guest esp; nothing
 * is allocated, printed or looked up meanwhile (it may hold the heap's or
 * stderr's lock). The stacks are walked afterwards, so a running thread shows
 * where it was; a stuck one shows the same either way. */
static void freeze_dump(uint32_t flips, unsigned secs)
{
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
    THREADENTRY32 te;
    DWORD me = GetCurrentThreadId(), pid = GetCurrentProcessId();
    int n = 0, i;

    if (snap == INVALID_HANDLE_VALUE)
        return;
    te.dwSize = sizeof te;
    if (Thread32First(snap, &te)) {
        do {
            if (te.th32OwnerProcessID != pid || te.th32ThreadID == me || n == FREEZE_THREADS)
                continue;
            s_fz_th[n] = OpenThread(THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT
                                    | THREAD_QUERY_INFORMATION, FALSE, te.th32ThreadID);
            if (s_fz_th[n])
                s_fz_tid[n++] = te.th32ThreadID;
        } while (Thread32Next(snap, &te));
    }
    CloseHandle(snap);

    for (i = 0; i < n; i++) {
        s_fz_ok[i] = 0;
        if (SuspendThread(s_fz_th[i]) == (DWORD)-1)
            continue;
        s_fz_ctx[i].ContextFlags = CONTEXT_FULL;
        s_fz_ok[i] = GetThreadContext(s_fz_th[i], &s_fz_ctx[i]) != 0;
        s_fz_esp[i] = other_thread_tls_u32(s_fz_th[i], &g_esp);
        ResumeThread(s_fz_th[i]);
    }

    say("[FREEZE] no flip for %u s (%u so far); every thread's stack:\n",
        secs, flips);
    for (i = 0; i < n; i++) {
        if (s_fz_ok[i]) {
            say("[FREEZE] thread %lu\n", s_fz_tid[i]);
            freeze_walk(s_fz_ctx[i]);
            if (s_fz_esp[i])
                xr_print_guest_stack_at(s_fz_esp[i]);
        }
        CloseHandle(s_fz_th[i]);
    }
    mcpx_apu_debug_dump_voices("freeze");
    say("[FREEZE] end\n");
}

/* XR_FREEZE_MINIDUMP=<s>: once per run, a full-memory dump of the process
 * when a stall reaches <s> seconds (1: with the stack report), in runs/.
 * Written from inside the process, so the other threads keep running. It
 * holds game memory: it never leaves this computer. */
static void freeze_minidump(unsigned secs)
{
    char path[MAX_PATH];
    HANDLE f;
    BOOL ok;
    ULONGLONG t0 = GetTickCount64();

    CreateDirectoryA("runs", NULL);
    snprintf(path, sizeof path, "runs\\freeze-%lu.dmp", GetCurrentProcessId());
    f = CreateFileA(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) {
        say("[FREEZE] minidump: cannot create %s (%lu)\n", path, GetLastError());
        return;
    }
    ok = MiniDumpWriteDump(GetCurrentProcess(), GetCurrentProcessId(), f,
                           MiniDumpWithFullMemory | MiniDumpWithHandleData
                           | MiniDumpWithThreadInfo | MiniDumpWithUnloadedModules,
                           NULL, NULL, NULL);
    if (ok) {
        LARGE_INTEGER size;
        GetFileSizeEx(f, &size);
        say("[FREEZE] minidump after %u s of no flip: %s, %lld MB in %llu ms\n",
            secs, path, size.QuadPart >> 20, GetTickCount64() - t0);
    } else {
        say("[FREEZE] minidump to %s failed (%lu)\n", path, GetLastError());
    }
    CloseHandle(f);
}

/* Armed by the first flip, so a long boot before it prints nothing; then one
 * dump per stall of `secs` seconds, and the minidump once per run. */
static DWORD WINAPI freeze_watcher(LPVOID arg)
{
    unsigned secs = (unsigned)(uintptr_t)arg;
    const char *v = getenv("XR_FREEZE_MINIDUMP");
    unsigned md_secs = v ? (unsigned)atoi(v) : 0;   /* 0: none */
    uint32_t seen = 0;
    ULONGLONG since = GetTickCount64();
    int dumped = 0, md_done = 0;

    if (md_secs && md_secs < secs)
        md_secs = secs;                 /* never before the stack report */
    for (;;) {
        uint32_t f;
        Sleep(500);
        f = nv2a_pb_flip_count();
        if (f != seen) {
            seen = f;
            since = GetTickCount64();
            dumped = 0;
        } else if (f) {
            ULONGLONG ms = GetTickCount64() - since;
            if (!dumped && ms >= secs * 1000ull) {
                freeze_dump(f, secs);
                dumped = 1;
            }
            if (md_secs && !md_done && ms >= md_secs * 1000ull) {
                freeze_minidump(md_secs);
                md_done = 1;
            }
        }
    }
}

/* ── The exception handler ────────────────────────────────────────────── */

static LONG CALLBACK veh_handler(PEXCEPTION_POINTERS ep)
{
    DWORD code = ep->ExceptionRecord->ExceptionCode;

    if (code == EXCEPTION_SINGLE_STEP && s_watch_n && watch_hit(ep))
        return EXCEPTION_CONTINUE_EXECUTION;
    if (code == EXCEPTION_ACCESS_VIOLATION) {
        uintptr_t fault = ep->ExceptionRecord->ExceptionInformation[1];
        uint32_t va = (uint32_t)(fault - (uintptr_t)g_xbox_mem_offset);

        /* NV2A registers: only the video overlay (PVIDEO) page is trapped,
         * and only after nv2a_hook_init(). */
        if (va >= 0xFD000000u && va < 0xFE000000u
                && nv2a_hook_handle_mmio(ep->ContextRecord, fault, va,
                       ep->ExceptionRecord->ExceptionInformation[0] != 0))
            return EXCEPTION_CONTINUE_EXECUTION;
        /* Other trapped hardware registers (APU, USB OHCI) -> their models. */
        if (xbox_VehMmioFault(ep))
            return EXCEPTION_CONTINUE_EXECUTION;

        xbox_HostLogFlush();
        t_crashed = 1;
        say("[CRASH] access violation (%s) at RIP=0x%llX, "
            "host addr 0x%llX, guest VA 0x%08X\n",
            ep->ExceptionRecord->ExceptionInformation[0] ? "write" : "read",
            (unsigned long long)ep->ContextRecord->Rip,
            (unsigned long long)fault, va);
        say("  eax=%08X ecx=%08X edx=%08X ebx=%08X\n"
            "  esi=%08X edi=%08X esp=%08X\n",
            g_eax, g_ecx, g_edx, g_ebx, g_esi, g_edi, g_esp);
        {   /* the page as Windows has it: missing, or protected (a guest call may have changed it) */
            MEMORY_BASIC_INFORMATION mbi;
            if (VirtualQuery((void *)fault, &mbi, sizeof mbi))
                say("  page: state 0x%lX protect 0x%lX type 0x%lX, region %p + 0x%llX\n",
                    mbi.State, mbi.Protect, mbi.Type, mbi.BaseAddress,
                    (unsigned long long)mbi.RegionSize);
        }
        xr_print_host_symbol((void *)ep->ContextRecord->Rip);
        xr_print_guest_stack_at(g_esp);
        dump_peeks();
        fflush(stderr);
        t_crashed = 0;
    }
    return EXCEPTION_CONTINUE_SEARCH;
}

/* ── Entry points ─────────────────────────────────────────────────────── */

void xr_debug_init(void)
{
    SymSetOptions(SYMOPT_DEFERRED_LOADS | SYMOPT_UNDNAME | SYMOPT_LOAD_LINES);
    SymInitialize(GetCurrentProcess(), NULL, TRUE);
    AddVectoredExceptionHandler(1, veh_handler);
}

static void start_thread(LPTHREAD_START_ROUTINE fn, unsigned arg)
{
    CloseHandle(CreateThread(NULL, 0, fn, (LPVOID)(uintptr_t)arg, 0, NULL));
}

void xr_debug_start(void)
{
    const char *v;

    watch_start();
    if ((v = getenv("XR_SAMPLE")) != NULL) {
        DuplicateHandle(GetCurrentProcess(), GetCurrentThread(), GetCurrentProcess(),
                        &s_main_thread, 0, FALSE, DUPLICATE_SAME_ACCESS);
        start_thread(sampler, (unsigned)strtoul(v, NULL, 10));
    }
    if (getenv("XR_POLL") && g_xbox_mem_offset)
        start_thread(poll_thread, 0);
    if ((v = getenv("XR_PEEK_AT")) != NULL && atoi(v) > 0)
        start_thread(peek_at, (unsigned)atoi(v));
    if ((v = getenv("XR_SHOTS")) != NULL && atoi(v) > 0)
        start_thread(shots, (unsigned)atoi(v));
    if ((v = getenv("XR_FREEZE_DUMP")) != NULL && atoi(v) > 0) {
        if (nv2a_pb_flip_count == xr_no_flip_count)
            say("[FREEZE] XR_FREEZE_DUMP ignored: this toolkit has no"
                " nv2a_pb_flip_count\n");
        else
            start_thread(freeze_watcher, atoi(v) > 1 ? (unsigned)atoi(v) : 3u);
    }
}

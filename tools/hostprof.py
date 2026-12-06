"""Sampling profiler for a running recompiled game: attach, sample every thread's host stack, report.

Usage: python tools/hostprof.py (--name GAME.exe | --pid N) [--seconds 10] [--out DIR] [--sym DIR]

Attaches to the newest process with that image name (titles that relaunch themselves for a level
load leave the newest one running), samples every thread's call stack for the given time, then
detaches. No admin rights: it only suspends a thread for the moment it takes to copy its
registers and the top of its stack, and walks the copy after the thread runs again.

Report (stdout, also <out>/report.txt):
  the frame rate over the window, read from the toolkit's count of the title's flips (what
  nv2a_pb_flip_count returns), or from the counter --frame-symbol names;
  per thread: CPU use over the window, the functions it was in (self) and the functions on its
  stack (inclusive), so a frame's time splits into game code, renderer, driver and waits. The
  renderer is the toolkit's Vulkan one: any function whose source file is in its nv2a_vk folder;
  guest code over all threads: each thread's share of the sampling rounds in which it was running
  generated code (not waiting, not inside a kernel call), their sum, and how many threads were in
  it in the same round. On the console these shared one CPU. A round samples the threads one after
  another, so "the same round" is within a round's length (the first line gives the rounds per
  second), not one instant.
<out>/stacks.txt holds every stack in folded form ("outer;...;inner count", for flame graphs).

Symbols: the game's PDB from --sym (default: the exe's folder); other modules by export name.
"""
import argparse
import collections
import ctypes
import ctypes.wintypes as wt
import os
import sys
import time

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
dbg = ctypes.WinDLL('dbghelp', use_last_error=True)
ntdll = ctypes.WinDLL('ntdll')

PROCESS_QUERY_INFORMATION, PROCESS_VM_READ = 0x400, 0x10
THREAD_SUSPEND_RESUME, THREAD_GET_CONTEXT, THREAD_QUERY_INFORMATION = 0x2, 0x8, 0x40
THREAD_QUERY_LIMITED_INFORMATION = 0x800
TH32CS_SNAPPROCESS = 0x2
CONTEXT_AMD64_CONTROL_INTEGER = 0x100003
IMAGE_FILE_MACHINE_AMD64 = 0x8664
SYMOPT_UNDNAME, SYMOPT_DEFERRED_LOADS, SYMOPT_LOAD_LINES, SYMOPT_FAIL_CRITICAL_ERRORS = 0x2, 0x4, 0x10, 0x200
STACK_COPY = 128 * 1024
KEY_BYTES = 512
MAX_FRAMES = 96


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [('dwSize', wt.DWORD), ('cntUsage', wt.DWORD), ('th32ProcessID', wt.DWORD),
                ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wt.DWORD), ('cntThreads', wt.DWORD),
                ('th32ParentProcessID', wt.DWORD), ('pcPriClassBase', ctypes.c_long), ('dwFlags', wt.DWORD),
                ('szExeFile', ctypes.c_wchar * 260)]


class ADDRESS64(ctypes.Structure):
    _fields_ = [('Offset', ctypes.c_uint64), ('Segment', wt.WORD), ('Mode', ctypes.c_int)]


class STACKFRAME64(ctypes.Structure):
    _fields_ = [('AddrPC', ADDRESS64), ('AddrReturn', ADDRESS64), ('AddrFrame', ADDRESS64),
                ('AddrStack', ADDRESS64), ('AddrBStore', ADDRESS64), ('FuncTableEntry', ctypes.c_void_p),
                ('Params', ctypes.c_uint64 * 4), ('Far', wt.BOOL), ('Virtual', wt.BOOL),
                ('Reserved', ctypes.c_uint64 * 3), ('KdHelp', ctypes.c_byte * 512)]


class SYMBOL_INFOW(ctypes.Structure):
    _fields_ = [('SizeOfStruct', wt.ULONG), ('TypeIndex', wt.ULONG), ('Reserved', ctypes.c_uint64 * 2),
                ('Index', wt.ULONG), ('Size', wt.ULONG), ('ModBase', ctypes.c_uint64), ('Flags', wt.ULONG),
                ('Value', ctypes.c_uint64), ('Address', ctypes.c_uint64), ('Register', wt.ULONG),
                ('Scope', wt.ULONG), ('Tag', wt.ULONG), ('NameLen', wt.ULONG), ('MaxNameLen', wt.ULONG),
                ('Name', ctypes.c_wchar * 512)]


class IMAGEHLP_MODULEW64(ctypes.Structure):
    _fields_ = [('SizeOfStruct', wt.DWORD), ('BaseOfImage', ctypes.c_uint64), ('ImageSize', wt.DWORD),
                ('TimeDateStamp', wt.DWORD), ('CheckSum', wt.DWORD), ('NumSyms', wt.DWORD), ('SymType', ctypes.c_int),
                ('ModuleName', ctypes.c_wchar * 32), ('ImageName', ctypes.c_wchar * 256),
                ('LoadedImageName', ctypes.c_wchar * 256), ('LoadedPdbName', ctypes.c_wchar * 256),
                ('CVSig', wt.DWORD), ('CVData', ctypes.c_wchar * 780), ('PdbSig', wt.DWORD),
                ('PdbSig70', ctypes.c_byte * 16), ('PdbAge', wt.DWORD), ('PdbUnmatched', wt.BOOL),
                ('DbgUnmatched', wt.BOOL), ('LineNumbers', wt.BOOL), ('GlobalSymbols', wt.BOOL),
                ('TypeInfo', wt.BOOL), ('SourceIndexed', wt.BOOL), ('Publics', wt.BOOL),
                ('MachineType', wt.DWORD), ('Reserved', wt.DWORD)]


class IMAGEHLP_LINEW64(ctypes.Structure):
    _fields_ = [('SizeOfStruct', wt.DWORD), ('Key', ctypes.c_void_p), ('LineNumber', wt.DWORD),
                ('FileName', wt.LPWSTR), ('Address', ctypes.c_uint64)]


READMEM = ctypes.WINFUNCTYPE(wt.BOOL, wt.HANDLE, ctypes.c_uint64, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD))

k32.OpenProcess.restype = wt.HANDLE
k32.OpenThread.restype = wt.HANDLE
k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t,
                                  ctypes.POINTER(ctypes.c_size_t)]
k32.SuspendThread.argtypes = k32.ResumeThread.argtypes = k32.CloseHandle.argtypes = [wt.HANDLE]
k32.SuspendThread.restype = wt.DWORD    # the default, a signed int, hides the 0xFFFFFFFF of a failure
k32.GetThreadId.argtypes = [wt.HANDLE]
ntdll.NtGetNextThread.argtypes = [wt.HANDLE, wt.HANDLE, wt.DWORD, wt.ULONG, wt.ULONG, ctypes.POINTER(wt.HANDLE)]
k32.GetThreadContext.argtypes =[wt.HANDLE, ctypes.c_void_p]
k32.GetThreadTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(ctypes.c_uint64)] * 4
k32.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(ctypes.c_uint64)] * 4
k32.GetThreadDescription.argtypes = [wt.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
dbg.SymInitializeW.argtypes = [wt.HANDLE, wt.LPCWSTR, wt.BOOL]
dbg.SymRefreshModuleList.argtypes = [wt.HANDLE]
dbg.SymFromAddrW.argtypes = [wt.HANDLE, ctypes.c_uint64, ctypes.POINTER(ctypes.c_uint64), ctypes.POINTER(SYMBOL_INFOW)]
dbg.SymGetModuleInfoW64.argtypes = [wt.HANDLE, ctypes.c_uint64, ctypes.POINTER(IMAGEHLP_MODULEW64)]
dbg.SymFromNameW.argtypes = [wt.HANDLE, wt.LPCWSTR, ctypes.POINTER(SYMBOL_INFOW)]
dbg.SymGetLineFromAddrW64.argtypes = [wt.HANDLE, ctypes.c_uint64, ctypes.POINTER(wt.DWORD),
                                      ctypes.POINTER(IMAGEHLP_LINEW64)]
dbg.SymCleanup.argtypes = [wt.HANDLE]
dbg.StackWalk64.argtypes = [wt.DWORD, wt.HANDLE, wt.HANDLE, ctypes.POINTER(STACKFRAME64), ctypes.c_void_p,
                            READMEM, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
FN_TABLE = ctypes.cast(dbg.SymFunctionTableAccess64, ctypes.c_void_p)
MOD_BASE = ctypes.cast(dbg.SymGetModuleBase64, ctypes.c_void_p)


def snapshot(kind, entry_type, first, nxt):
    h = k32.CreateToolhelp32Snapshot(kind, 0)
    e = entry_type()
    e.dwSize = ctypes.sizeof(e)
    ok = first(h, ctypes.byref(e))
    while ok:
        yield e
        ok = nxt(h, ctypes.byref(e))
    k32.CloseHandle(h)


def find_pid(name):
    best = None
    for e in snapshot(TH32CS_SNAPPROCESS, PROCESSENTRY32W, k32.Process32FirstW, k32.Process32NextW):
        if e.szExeFile.lower() != name.lower():
            continue
        h = k32.OpenProcess(PROCESS_QUERY_INFORMATION, False, e.th32ProcessID)
        if not h:
            continue
        c, x, kt, ut = (ctypes.c_uint64() for _ in range(4))
        k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(x), ctypes.byref(kt), ctypes.byref(ut))
        k32.CloseHandle(h)
        if best is None or c.value > best[0]:
            best = (c.value, e.th32ProcessID)
    return best and best[1]


def thread_ids(hp):
    """The process's threads, by walking its own list: a toolhelp snapshot lists every thread on the
    machine, tens of milliseconds in which nothing is sampled."""
    ids, h = [], None
    while True:
        nxt = wt.HANDLE()
        if ntdll.NtGetNextThread(hp, h, THREAD_QUERY_LIMITED_INFORMATION, 0, 0, ctypes.byref(nxt)):
            break       # STATUS_NO_MORE_ENTRIES, or the process is gone
        if h:
            k32.CloseHandle(h)
        h = nxt.value
        ids.append(k32.GetThreadId(h))
    if h:
        k32.CloseHandle(h)
    return ids


class Thread:
    def __init__(self, tid):
        self.tid = tid
        self.h = k32.OpenThread(THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT | THREAD_QUERY_INFORMATION, False, tid)
        self.name = ''
        p = ctypes.c_wchar_p()
        if self.h and k32.GetThreadDescription(self.h, ctypes.byref(p)) >= 0 and p.value:
            self.name = p.value
        self.cpu0 = self.cpu()
        self.key = None        # capture()'s key at the last walk: the stack is reused while it matches
        self.stack = None
        self.stacks = collections.Counter()
        self.samples = 0

    def cpu(self):
        c, x, kt, ut = (ctypes.c_uint64() for _ in range(4))
        if not k32.GetThreadTimes(self.h, ctypes.byref(c), ctypes.byref(x), ctypes.byref(kt), ctypes.byref(ut)):
            return None
        return kt.value + ut.value


class Sampler:
    def __init__(self, pid, sympath):
        self.pid = pid
        self.hp = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
        if not self.hp:
            sys.exit(f'cannot open process {pid} (error {ctypes.get_last_error()})')
        dbg.SymSetOptions(SYMOPT_UNDNAME | SYMOPT_DEFERRED_LOADS | SYMOPT_LOAD_LINES | SYMOPT_FAIL_CRITICAL_ERRORS)
        if not dbg.SymInitializeW(self.hp, sympath, True):
            sys.exit(f'SymInitialize failed (error {ctypes.get_last_error()})')
        self.ctx_buf = ctypes.create_string_buffer(1232 + 16)
        self.ctx = (ctypes.addressof(self.ctx_buf) + 15) & ~15
        self.stack_buf = ctypes.create_string_buffer(STACK_COPY)
        self.stack_lo = self.stack_hi = 0
        self.readmem = READMEM(self._read)
        self.names = {}
        self.renderer = set()   # the names of functions in the toolkit's Vulkan renderer
        self.frame_va = 0

    def find(self, name):
        s = SYMBOL_INFOW()
        s.SizeOfStruct = 88
        s.MaxNameLen = 511
        return s.Address if dbg.SymFromNameW(self.hp, name, ctypes.byref(s)) else 0

    def flip_counter(self):
        """Where the toolkit counts the title's flips: the dword nv2a_pb_flip_count returns, read out of
        its code (mov eax, [rip + disp32]; ret). 0 when the function is not there or is built another way."""
        fn = self.find('nv2a_pb_flip_count')
        code, got = ctypes.create_string_buffer(7), ctypes.c_size_t()
        if not fn or not k32.ReadProcessMemory(self.hp, fn, code, 7, ctypes.byref(got)) or got.value != 7:
            return 0
        return flip_counter_va(fn, code.raw)

    def read_u32(self, va):
        v, got = ctypes.c_uint32(), ctypes.c_size_t()
        k32.ReadProcessMemory(self.hp, va, ctypes.byref(v), 4, ctypes.byref(got))
        return v.value

    def _read(self, hp, addr, buf, size, nread):
        if self.stack_lo <= addr and addr + size <= self.stack_hi:
            ctypes.memmove(buf, ctypes.addressof(self.stack_buf) + (addr - self.stack_lo), size)
            n = size
        else:
            got = ctypes.c_size_t()
            if not k32.ReadProcessMemory(self.hp, addr, buf, size, ctypes.byref(got)):
                return False
            n = got.value
        if nread:
            nread[0] = n
        return True

    def capture(self, t):
        """Registers and the top of the stack, taken while the thread is stopped. Returns what tells
        this stop from another: rip, rsp and the nearest frames' bytes (two callers blocked in the
        same call at the same depth differ only in their return addresses)."""
        ctypes.memset(self.ctx, 0, 1232)
        ctypes.c_uint32.from_address(self.ctx + 0x30).value = CONTEXT_AMD64_CONTROL_INTEGER
        if k32.SuspendThread(t.h) == 0xFFFFFFFF:
            return None
        try:
            if not k32.GetThreadContext(t.h, self.ctx):
                return None
            rsp = ctypes.c_uint64.from_address(self.ctx + 0x98).value
            got = ctypes.c_size_t()
            k32.ReadProcessMemory(self.hp, rsp, self.stack_buf, STACK_COPY, ctypes.byref(got))
            if got.value == 0:      # the copy ran past the stack's end: take what is there, page by page
                n = 0
                while n < STACK_COPY and k32.ReadProcessMemory(self.hp, rsp + n, ctypes.addressof(self.stack_buf) + n,
                                                               min(4096 - ((rsp + n) & 4095), STACK_COPY - n),
                                                               ctypes.byref(got)):
                    n += got.value
                got.value = n
        finally:
            k32.ResumeThread(t.h)
        self.stack_lo, self.stack_hi = rsp, rsp + got.value
        rip = ctypes.c_uint64.from_address(self.ctx + 0xF8).value
        return rip, rsp, ctypes.string_at(self.stack_buf, min(got.value, KEY_BYTES))

    def walk(self, t):
        rip = ctypes.c_uint64.from_address(self.ctx + 0xF8).value
        rsp = ctypes.c_uint64.from_address(self.ctx + 0x98).value
        f = STACKFRAME64()
        f.AddrPC.Offset, f.AddrPC.Mode = rip, 3
        f.AddrStack.Offset, f.AddrStack.Mode = rsp, 3
        f.AddrFrame.Offset, f.AddrFrame.Mode = ctypes.c_uint64.from_address(self.ctx + 0xA0).value, 3
        pcs = []
        while len(pcs) < MAX_FRAMES and dbg.StackWalk64(IMAGE_FILE_MACHINE_AMD64, self.hp, t.h, ctypes.byref(f),
                                                        self.ctx, self.readmem, FN_TABLE, MOD_BASE, None):
            if not f.AddrPC.Offset:
                break
            pcs.append(f.AddrPC.Offset)
        return tuple(pcs) or (rip,)

    def name(self, pc):
        n = self.names.get(pc)
        if n:
            return n
        s = SYMBOL_INFOW()
        s.SizeOfStruct = 88    # sizeof(SYMBOL_INFOW) with its one-character Name
        s.MaxNameLen = 511
        disp = ctypes.c_uint64()
        m = IMAGEHLP_MODULEW64()
        m.SizeOfStruct = ctypes.sizeof(m)
        mod = m.ModuleName if dbg.SymGetModuleInfoW64(self.hp, pc, ctypes.byref(m)) else '?'
        if dbg.SymFromAddrW(self.hp, pc, ctypes.byref(disp), ctypes.byref(s)):
            n = f'{mod}!{s.Name}'
        else:
            n = f'{mod}!0x{pc:X}'
        line = IMAGEHLP_LINEW64()
        line.SizeOfStruct = ctypes.sizeof(line)
        if (dbg.SymGetLineFromAddrW64(self.hp, pc, ctypes.byref(wt.DWORD()), ctypes.byref(line))
                and in_renderer(line.FileName)):
            self.renderer.add(n)
        self.names[pc] = n
        return n

    def run(self, seconds, period):
        threads = {}
        gone = []          # threads that exited during the window, with what they did until then
        frames = []        # (time, frame counter) per round
        per_round = []     # per round, the (thread id, stack) samples taken in it
        t_next = time.perf_counter()
        t_end = t_next + seconds
        t_refresh = 0
        rounds = 0
        while time.perf_counter() < t_end:
            now = time.perf_counter()
            if now >= t_refresh:            # threads come and go: re-list them every half second
                dbg.SymRefreshModuleList(self.hp)
                live = set(thread_ids(self.hp))
                if not live:
                    break
                for tid in threads.keys() - live:
                    t = threads.pop(tid)
                    t.cpu_last = t.cpu()
                    k32.CloseHandle(t.h)
                    gone.append(t)
                for tid in live - threads.keys():
                    t = Thread(tid)
                    if t.h:
                        threads[tid] = t
                t_refresh = now + 0.5
            row = []
            for t in threads.values():
                key = self.capture(t)
                if key is None:         # exited
                    continue
                if key != t.key or not t.stack:
                    t.stack, t.key = self.walk(t), key
                t.stacks[t.stack] += 1
                t.samples += 1
                row.append((t.tid, t.stack))
            per_round.append(row)
            rounds += 1
            if self.frame_va:
                frames.append((time.perf_counter(), self.read_u32(self.frame_va)))
            t_next += period        # a fixed timetable: a sleep that runs long shortens the next one
            rest = t_next - time.perf_counter()
            if rest > 0:
                time.sleep(rest)
            else:
                t_next -= rest      # a round that overran: start again from now, no burst to catch up
        for t in threads.values():
            t.cpu_last = t.cpu()
        return list(threads.values()) + gone, rounds, frames, per_round


def frame_rate(frames):
    """Average fps, the slowest second's, and how frame times spread (to the sampling round's resolution)."""
    if len(frames) < 2 or frames[-1][1] == frames[0][1]:
        return 'frames: none presented in the window'
    (t0, f0), (t1, f1) = frames[0], frames[-1]
    per_sec, i = [], 0
    while i < len(frames):
        j = i
        while j + 1 < len(frames) and frames[j + 1][0] - frames[i][0] <= 1.0:
            j += 1
        if frames[j][0] - frames[i][0] >= 0.9:
            per_sec.append((frames[j][1] - frames[i][1]) / (frames[j][0] - frames[i][0]))
        i = j + 1
    gaps, last_t, last_f = [], frames[0][0], frames[0][1]
    for t, f in frames[1:]:
        if f != last_f:
            gaps.append((t - last_t) * 1000 / (f - last_f))
            last_t, last_f = t, f
    gaps.sort()
    q = lambda p: gaps[min(len(gaps) - 1, int(p * len(gaps)))]
    out = f'frames: {f1 - f0} in {t1 - t0:.1f} s = {(f1 - f0) / (t1 - t0):.1f} fps'
    if per_sec:
        out += f'; per second {min(per_sec):.0f}-{max(per_sec):.0f}'
    if gaps:
        out += f'; frame time median {q(0.5):.1f} ms, 90th {q(0.9):.1f} ms, worst {gaps[-1]:.1f} ms'
    return out


WAITS = ('ZwWait', 'NtWait', 'ZwDelayExecution', 'NtDelayExecution', 'ZwRemoveIoCompletion', 'NtRemoveIoCompletion',
         # win32u's: a message loop and a vblank wait block there, and the module alone would read as driver
         'NtUserMsgWait', 'NtUserGetMessage', 'NtUserWaitMessage', 'NtGdiDdDDIWaitFor')
DRIVER = ('nvoglv64', 'nvgpucomp64', 'amdvlk64', 'igvk64', 'vulkan-1', 'win32u', 'gdi32', 'dxgi', 'nvwgf2umx')


def in_renderer(source):
    """Whether a source file is the toolkit's Vulkan renderer's: one in its nv2a_vk folder."""
    return 'nv2a_vk' in (source or '').replace('\\', '/').lower().split('/')[:-1]


def flip_counter_va(fn, code):
    """The address `mov eax, [rip + disp32]; ret` at fn reads; 0 for any other code."""
    if len(code) < 7 or code[:2] != b'\x8b\x05' or code[6:7] != b'\xc3':
        return 0
    return (fn + 6 + int.from_bytes(code[2:6], 'little', signed=True)) & 0xFFFFFFFFFFFFFFFF


def category(st, renderer=()):
    """Where one sample's time goes: waiting, inside the renderer (with the driver below it), the driver
    on its own, the generated game code, or the rest of the host runtime. `renderer`: the names of the
    renderer's functions."""
    leaf = st[0]
    if any(w in leaf for w in WAITS):
        return 'waiting'
    if any(fn in renderer for fn in st):
        return 'renderer+driver'
    if leaf.split('!')[0] in DRIVER:
        return 'driver'
    if '!sub_' in leaf:
        return 'game code'
    return 'runtime/other'


def on_guest_cpu(st):
    """Whether a sample is guest code running: generated code, or host code it reached without a
    kernel call (a trapped device access). On the console all of it shared one CPU. A kernel call
    is outside, as is a wait; a guest routine a kernel call runs (a DPC, an APC) is inside again."""
    if any(w in st[0] for w in WAITS):
        return False
    for fn in st:
        if '!sub_' in fn:
            return True
        if '!kernel_thunk_dispatch' in fn:
            return False
    return False


def thread_root(st):
    """The function a thread started in: its outermost frame past the system's own."""
    for fn in reversed(st):
        if fn.split('!')[0].lower() not in ('ntdll', 'kernel32'):
            return fn.split('!')[-1]
    return ''


def guest_cpu_lines(rows, labels=None):
    """The report's lines on guest code. rows: per sampling round, the ids of the threads sampled in
    guest code; labels: what to call a thread."""
    if not rows:
        return []
    labels = labels or {}
    per, at_once = collections.Counter(), collections.Counter()
    for row in rows:
        per.update(row)
        at_once[min(len(row), 3)] += 1
    n = len(rows)
    lines = [f'guest code: {sum(per.values()) / n:.2f} of one core, summed over threads']
    if per:
        lines.append('  per thread: ' + ', '.join(f'{labels.get(tid, tid)} {100 * c / n:.0f}%'
                                                 for tid, c in per.most_common(8)))
    lines.append('  threads in it in the same round: ' + ', '.join(
        f'{word} {100 * at_once[k] / n:.0f}%' for k, word in enumerate(('none', 'one', 'two', 'three or more'))))
    return lines


def report(s, threads, rounds, frames, seconds, out, per_round=()):
    lines = []
    w = lines.append
    w(f'pid {s.pid}: {rounds} rounds over {seconds:.1f} s ({rounds / seconds:.0f}/s)')
    w(frame_rate(frames) if s.frame_va else 'frames: no frame counter symbol')
    held = {}          # stack -> its names when it is guest code running, else None

    def guest(st):
        if st not in held:
            named = tuple(s.name(pc) for pc in st)
            held[st] = named if on_guest_cpu(named) else None
        return held[st]
    labels = {}
    for t in threads:
        mine = [(n, guest(st)) for st, n in t.stacks.items() if guest(st)]
        if mine:
            labels[t.tid] = ' '.join(x for x in (str(t.tid), t.name, thread_root(max(mine)[1])) if x)
    lines += guest_cpu_lines([[tid for tid, st in row if guest(st)] for row in per_round], labels)
    order = sorted(threads, key=lambda t: -((t.cpu_last or 0) - (t.cpu0 or 0)))
    folded = []
    for t in order:
        if not t.samples:
            continue
        cpu = ((t.cpu_last or 0) - (t.cpu0 or 0)) / 1e7 / seconds * 100
        named = [(n, tuple(s.name(pc) for pc in st)) for st, n in t.stacks.items()]
        for n, st in named:
            folded.append(f'{t.tid}{"-" + t.name if t.name else ""};' + ';'.join(reversed(st)) + f' {n}')
        if cpu < 2 and len(lines) > 3:
            w(f'\nthread {t.tid} {t.name}: CPU {cpu:.0f}%, top: {max(named, key=lambda x: x[0])[1][0] if named else "?"}')
            continue
        self_c, incl, mods = collections.Counter(), collections.Counter(), collections.Counter()
        for n, st in named:
            self_c[st[0]] += n
            mods[st[0].split('!')[0]] += n
            for fn in set(st):
                incl[fn] += n
        cats = collections.Counter()
        for n, st in named:
            cats[category(st, s.renderer)] += n
        w(f'\nthread {t.tid} {t.name}: CPU {cpu:.0f}% of one core, {t.samples} samples')
        w('  time: ' + ', '.join(f'{c} {100 * n / t.samples:.0f}%' for c, n in cats.most_common()))
        w('  by module (self): ' + ', '.join(f'{m} {100 * n / t.samples:.0f}%' for m, n in mods.most_common(6)))
        w('  self:')
        for fn, n in self_c.most_common(20):
            w(f'    {100 * n / t.samples:5.1f}%  {fn}')
        w('  inclusive:')
        for fn, n in incl.most_common(30):
            w(f'    {100 * n / t.samples:5.1f}%  {fn}')
        top = max(named, key=lambda x: x[0])
        w(f'  most common stack ({100 * top[0] / t.samples:.1f}%):')
        for fn in top[1][:25]:
            w(f'      {fn}')
    text = '\n'.join(lines)
    print(text)
    if out:
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, 'report.txt'), 'w') as f:
            f.write(text + '\n')
        with open(os.path.join(out, 'stacks.txt'), 'w') as f:
            f.write('\n'.join(folded) + '\n')
        print(f'\nwritten to {out}')


def main():
    ap = argparse.ArgumentParser(description='Sample a running recompiled game and report where its time goes.')
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument('--name', help='image name; attaches to the newest such process')
    who.add_argument('--pid', type=int)
    ap.add_argument('--seconds', type=float, default=10)
    ap.add_argument('--hz', type=float, default=300, help='sampling rounds per second (a target)')
    ap.add_argument('--out')
    ap.add_argument('--sym', help='symbol search path (default: the exe folder)')
    ap.add_argument('--frame-symbol',
                    help="a 32-bit counter bumped once per frame (default: the toolkit's count of flips)")
    a = ap.parse_args()
    pid = a.pid or find_pid(a.name)
    if not pid:
        sys.exit(f'no {a.name} running')
    image = a.name
    hp = k32.OpenProcess(0x1000, False, pid)    # PROCESS_QUERY_LIMITED_INFORMATION
    buf = ctypes.create_unicode_buffer(1024)
    size = wt.DWORD(1024)
    if hp and k32.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(size)):
        image = buf.value
    k32.CloseHandle(hp)
    if not image:
        sys.exit(f'cannot read the image name of pid {pid}')
    sympath = a.sym or os.path.dirname(image) or None
    s = Sampler(pid, sympath)
    exe_mod = os.path.splitext(os.path.basename(image))[0]
    if a.frame_symbol:
        s.frame_va = s.find(f'{exe_mod}!{a.frame_symbol}') or s.find(a.frame_symbol)
    else:
        s.frame_va = s.flip_counter()
    print(f'sampling pid {pid} for {a.seconds:g} s (symbols: {sympath})', flush=True)
    t0 = time.perf_counter()
    threads, rounds, frames, per_round = s.run(a.seconds, 1 / a.hz)
    report(s, threads, rounds, frames, time.perf_counter() - t0, a.out, per_round)
    dbg.SymCleanup(s.hp)


if __name__ == '__main__':
    main()

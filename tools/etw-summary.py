"""Summarise an ETW trace (.etl) of a game: frame rate, graphics card load, threads, hot functions.

Usage: python tools/etw-summary.py TRACE.etl [--exe GAME.exe] [--range A B] [--bucket S] ...

Record the trace with Windows' own recorder, in an administrator shell, while the game runs:
    wpr -start CPU -filemode                 (processor only, ~100 MB for 30 s)
    wpr -start CPU -start GPU -filemode      (plus the card's work and the frame rate, 1.5-2.5 GB)
    wpr -stop C:\\path\\trace.etl
Recording goes on while wpr -stop saves, so a trace is longer than the time asked for.

Reading needs xperf, from the Windows Performance Toolkit (Windows ADK). It decodes the trace and
names the game's functions from its PDB (--symbols, default: the trace's folder; no symbol
server is asked). The first read of a trace takes minutes; what this script keeps is cached
beside it (TRACE.etl.summary.gz), so later runs with other switches take seconds.

Report:
  the processes using the processor, in cores;
  the game's threads: "busy" is the share of the time the thread was on a core; "work" leaves out
    the samples that match --idle, for threads that spin while they wait (the toolkit's GPU thread
    always looks 100% busy). --idle is a guess at what spinning looks like: check it with the
    thread's functions before trusting "work";
  a timeline in --bucket steps: the game's presents a second and how busy the graphics card was
    (both only with the GPU recording; the card's figure counts every program's work on it), and
    the work share of the busiest threads;
  each of the busiest threads' hottest functions (self time; addresses without a name are
    grouped by module as module!?).
"""
import argparse
import collections
import gzip
import os
import pickle
import re
import subprocess
import sys

XPERF = r'C:\Program Files (x86)\Windows Kits\10\Windows Performance Toolkit\xperf.exe'
IDLE = r'ntdll\.dll|ntoskrnl\.exe|KernelBase\.dll|kernel32\.dll|xbox_HostNowNs|nv2a_thread_duties|idle_poll'
CACHE_VERSION = 2


def func_name(f):
    """module!0x0000... -> module!? so unnamed addresses add up per module."""
    mod, _, name = f.partition('!')
    return mod + '!?' if name.startswith('0x') or name == '"Unknown"' else f


def read_trace(path, symbols):
    """Run xperf's dumper and keep the CPU samples, the card's work packets and the presents."""
    env = dict(os.environ, _NT_SYMBOL_PATH=symbols)
    p = subprocess.Popen([XPERF, '-i', path, '-symbols', '-a', 'dumper'], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, env=env, text=True, errors='replace',
                         bufsize=1 << 20)
    samples, packets, presents = [], [], []
    open_packets = {}
    interval = 0.001            # wpr's default, if the trace does not say
    for line in p.stdout:
        s = line.lstrip()
        if s.startswith('SampledProfile,'):
            f = [x.strip() for x in s.split(',')]
            if not f[1].isdigit():
                continue
            # time, process, thread, cpu, thread start, function
            samples.append((int(f[1]), f[2], int(f[3]), int(f[5]), f[6], func_name(f[7])))
        elif s.startswith('Microsoft-Windows-DxgKrnl/DmaPacket/win:Start,'):
            f = [x.strip() for x in s.split(',')]
            if f[1].isdigit():
                open_packets[(f[9], f[12])] = int(f[1])     # context, submission id
        elif s.startswith('Microsoft-Windows-DxgKrnl/DmaPacket/win:Stop,'):
            f = [x.strip() for x in s.split(',')]
            if f[1].isdigit():
                t0 = open_packets.pop((f[9], f[11]), None)  # context, completion id
                if t0 is not None:
                    packets.append((t0, int(f[1])))
        elif s.startswith('Microsoft-Windows-DxgKrnl/Present/win:Info,'):
            f = [x.strip() for x in s.split(',', 3)]
            if f[1].isdigit():
                presents.append((int(f[1]), f[2]))
        elif s.startswith('ProfileFreq-'):
            # Source 0 is the timer the samples come from; New Interval in 100 ns.
            f = [x.strip() for x in s.split(',')]
            if f[1].isdigit() and f[4] == '0':
                interval = int(f[5]) / 1e7
    if p.wait() != 0 and not samples:
        sys.exit('xperf could not read %s' % path)
    return {'version': CACHE_VERSION, 'samples': samples, 'packets': packets,
            'presents': presents, 'interval': interval}


def load(path, symbols, use_cache):
    cache = path + '.summary.gz'
    if use_cache and os.path.exists(cache) and os.path.getmtime(cache) >= os.path.getmtime(path):
        with gzip.open(cache, 'rb') as fh:
            data = pickle.load(fh)
        if data.get('version') == CACHE_VERSION:
            return data
    print('Reading %s with xperf (minutes for a large trace)...' % path, file=sys.stderr)
    data = read_trace(path, symbols)
    if use_cache:
        with gzip.open(cache, 'wb') as fh:
            pickle.dump(data, fh)
    return data


def busy_per_bucket(intervals, t0, t1, step):
    """The share of each bucket covered by the union of the intervals."""
    n = max(1, int((t1 - t0 + step - 1) // step))
    cover = [0.0] * n
    end = None
    for a, b in sorted(intervals):
        a, b = max(a, t0), min(b, t1)
        if end is not None and a < end:
            a = end
        if b <= a:
            continue
        end = b
        i = int((a - t0) // step)
        while a < b and i < n:
            edge = min(b, t0 + (i + 1) * step)
            cover[i] += edge - a
            a, i = edge, i + 1
    return [c / step for c in cover]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0],
                                 epilog=__doc__.split('\n', 2)[2],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('trace', help='the .etl file')
    ap.add_argument('--exe', help='the game\'s process image, e.g. bo4.exe '
                    '(default: the process with the most samples)')
    ap.add_argument('--range', nargs=2, type=float, metavar=('A', 'B'),
                    help='only seconds A to B, counted from the start of the trace')
    ap.add_argument('--bucket', type=float, default=2.0, metavar='S',
                    help='timeline step in seconds (default 2; 0: no timeline)')
    ap.add_argument('--threads', type=int, default=3, metavar='N',
                    help='show the hot functions of the N busiest threads (default 3)')
    ap.add_argument('--thread', action='append', default=[], metavar='NAME|TID',
                    help='show this thread\'s functions too: its id, or part of its start '
                    'function\'s name (e.g. nv2a_ack); can be repeated')
    ap.add_argument('--top', type=int, default=12, metavar='N',
                    help='functions per thread (default 12)')
    ap.add_argument('--idle', default=IDLE, metavar='REGEX',
                    help='functions counted as waiting, not work (default: %(default)s)')
    ap.add_argument('--symbols', metavar='DIR',
                    help='folder with the game\'s PDB (default: the trace\'s folder)')
    ap.add_argument('--no-cache', action='store_true', help='read the trace again, write no cache')
    args = ap.parse_args()

    if not os.path.exists(args.trace):
        sys.exit('no such file: %s' % args.trace)
    if not os.path.exists(XPERF) and not os.path.exists(args.trace + '.summary.gz'):
        sys.exit('xperf not found at %s (install the Windows Performance Toolkit)' % XPERF)
    symbols = args.symbols or os.path.dirname(os.path.abspath(args.trace))
    data = load(args.trace, symbols, not args.no_cache)
    samples = data['samples']
    if not samples:
        sys.exit('no processor samples in the trace (record with wpr -start CPU)')

    start = min(s[0] for s in samples)
    t0, t1 = start, max(s[0] for s in samples)
    if args.range:
        t0, t1 = start + args.range[0] * 1e6, min(t1, start + args.range[1] * 1e6)
    samples = [s for s in samples if t0 <= s[0] <= t1]
    span = (t1 - t0) / 1e6
    if span <= 0 or not samples:
        sys.exit('nothing in that range')

    cpus = max(s[3] for s in samples) + 1
    per_sample = data['interval']                    # seconds of a core one sample stands for

    by_proc = collections.Counter(s[1] for s in samples)
    real = [(n, p) for p, n in by_proc.items() if not p.startswith(('Idle', 'System'))]
    if args.exe:
        procs = [p for p in by_proc if p.lower().startswith(args.exe.lower() + ' (')]
        if not procs:
            sys.exit('no samples of %s; processes: %s' % (args.exe, ', '.join(sorted(by_proc))))
        proc = max(procs, key=lambda p: by_proc[p])
    else:
        proc = max(real)[1]
    exe = proc.split(' (')[0]

    print('%s: %.1f s, %d processors, one sample every %.2f ms' %
          (os.path.basename(args.trace), span, cpus, per_sample * 1000))
    print('\nProcesses, in cores (of %d):' % cpus)
    for n, p in sorted(real, reverse=True)[:6]:
        print('  %5.2f  %s' % (n * per_sample / span, p))

    idle = re.compile(args.idle)
    mine = [s for s in samples if s[1] == proc]
    names = {}
    count, work = collections.Counter(), collections.Counter()
    for s in mine:
        names[s[2]] = s[4].replace(exe + '!', '')
        count[s[2]] += 1
        if not idle.search(s[5]):
            work[s[2]] += 1
    print('\n%s threads (busy: on a core; work: without --idle functions):' % proc)
    print('   busy   work  thread')
    for tid, n in count.most_common(10):
        print('  %4.0f%%  %4.0f%%  %s (%d)' % (100 * n * per_sample / span,
                                               100 * work[tid] * per_sample / span,
                                               names[tid], tid))

    top = [tid for tid, _ in count.most_common(args.threads)]
    for want in args.thread:
        for tid in count:
            if (want.isdigit() and int(want) == tid) or (not want.isdigit() and want in names[tid]):
                if tid not in top:
                    top.append(tid)

    if args.bucket > 0:
        step = args.bucket * 1e6
        n = max(1, int((t1 - t0 + step - 1) // step))
        pres = [0] * n
        for t, p in data['presents']:
            if p == proc and t0 <= t < t1:
                pres[int((t - t0) // step)] += 1
        card = busy_per_bucket(data['packets'], t0, t1, step) if data['packets'] else None
        tw = {tid: [0] * n for tid in top[:3]}
        for s in mine:
            if s[2] in tw and not idle.search(s[5]):
                tw[s[2]][min(n - 1, int((s[0] - t0) // step))] += 1
        print('\nTimeline (work of: %s):' % ', '.join(names[t] for t in tw))
        print('  %-11s %8s %6s  %s' % ('seconds', 'frames/s', 'card', '  '.join(
            '%7s' % ('#%d' % (i + 1)) for i in range(len(tw)))))
        for i in range(n):
            a = (t0 - start) / 1e6 + i * args.bucket
            width = min(args.bucket, span - i * args.bucket)
            fps = '%8.1f' % (pres[i] / width) if data['presents'] else '%8s' % '-'
            cd = '%5.0f%%' % (100 * card[i] * args.bucket / width) if card else '%6s' % '-'
            th = '  '.join('%6.0f%%' % (100 * tw[t][i] * per_sample / width) for t in tw)
            print('  %5.1f-%-5.1f %s %s  %s' % (a, a + width, fps, cd, th))

    for tid in top:
        funcs = collections.Counter(s[5] for s in mine if s[2] == tid)
        total = sum(funcs.values())
        print('\n%s (%d), %d samples:' % (names[tid], tid, total))
        for f, k in funcs.most_common(args.top):
            print('  %5.1f%%  %s' % (100 * k / total, f.replace(exe + '!', '')))


if __name__ == '__main__':
    main()

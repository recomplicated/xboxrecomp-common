#!/usr/bin/env python3
"""route.py - a path through a game's menus, recorded once from a real pad and replayed by screen.

A timed pad script presses blindly: a save on disk, a slow load or a press the game dropped puts every later press
on the wrong screen. A route keeps, for each press, a small picture of the screen it was made on, and the replay
waits for that screen before pressing. It stops, with the frame it is stuck on, when the game goes somewhere else.

Run from a game repository's root, which has config/route.cfg:

  route.py record <name> [--from <save folder>] [VAR=value ...]
      The game opens in a window, starting from a copy of the save folder (default: the game's own). Play with
      the pad plugged into this PC; each press is written as it is released, so a crash keeps them. Close the
      game to finish. Your own save folder is never written.
  route.py record <name> --script <ms:button[:hold],...> [--window] [--after <s>] ...
      The same, pressed from a timeline instead of the pad (headless unless --window; the clock starts at the
      first frame drawn), then --after seconds more and the game is closed: a route made with nobody at the pad.
  route.py play <name> [--window] [--keep] [--after <s>] [--timeout <s>] [--sound] [VAR=value ...]
      Headless unless --window. After the last press the game runs --after seconds more (default 10), then is
      closed; --keep leaves it running (a window handed to someone). Exit status 0 arrived, 2 stuck, 3 the game
      exited on the way.
  route.py show <name>      every step's picture as PNG, and a sheet of them all, in <route>/png
  route.py list

A route lives in <workspace>/routes/<game>/<name>, outside every repository: it holds the save it starts from and
pictures of the game's screens, which are game data and stay on this machine. route.txt is readable; a "# ..." after
a step is a note (what the screen is), kept by the tools. match=<percent> on a step sets its own limit (default 1):
for a box over a scene that moves more than the recording learned.

config/route.cfg (in the game repository):
  game sc1                      the routes' folder name
  exe bin/sc1.exe
  saves saves/sc1               the game's own save folder
  save_var SC_SAVE_DIR          the variable that points the game at another save folder
  env XD3D_RENDERER=vk          set for every run (any number of these)

Needs the renderer's XD3D_VK_THUMB (common/d3d) and the toolkit's RECOMP_PAD_LIVE. The pad is read with XInput,
mapped as the toolkit maps it (LB Black, RB White, sticks past half way as directions); a keyboard is not recorded.
"""
import ctypes
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import zlib

DIFF = 20           # a 2x2 block differs when its pixels' mean moves more than this
MATCH = 0.01        # a screen matches when at most this fraction of its steady blocks differ
UNSTEADY = 40       # a pixel that moved more than this in the second before a press is animated: not compared
SETTLE = 0.3        # a match must hold this long before pressing
RETRY = 8.0         # a press the screen ignored this long (it should have changed) is pressed once more
MAX_DWELL = 10.0    # the longest a replay waits on a matched screen, for the recording's time on it
MOVING_MATCH = 0.05  # the same for a screen that was moving when pressed
COMBO = 0.6        # a press this soon after the last is replayed by time: its screen was still changing
DRIFT_HELD = 0.2   # a match held this long, then lost by at most DRIFT times its limit, was a moving shot passing
DRIFT = 3
LIVE_WINDOW = 2.0  # a menu over a moving scene: what moved on the live screen in this long is left out too,
LIVE_UNSTEADY = 16  # by more than this, while at least LIVE_KEEP of the step's telling blocks (steady, and not
LIVE_KEEP = 0.1     # the same on every screen of the route: letterbox bars) and LIVE_MIN of them stay compared;
LIVE_MIN = 150
SAME_SCENE = 0.5   # a step whose recorded screen differs from the last step's in at most this much of it (a
SAME_CHANGE = 0.2  # menu over a paused game) is also known by the change: this much of the smaller change shared
LIVE_SETTLE = 1.0  # such a match holds this long before the press (the recorded dwell saw the scene, not the menu)

# ---- pictures --------------------------------------------------------------------------------------------------


class Pic:
    def __init__(self, w, h, px, info=None):
        self.w, self.h, self.px, self.info = w, h, px, info or {}


def read_pgm(path):
    """A binary PGM (P5) with the renderer's "# present N pid P scale S" comment, or None."""
    try:
        with open(path, 'rb') as f:
            data = f.read()
    except OSError:
        return None
    if not data.startswith(b'P5'):
        return None
    pos, fields, info = 2, [], {}
    while len(fields) < 3:
        while pos < len(data) and data[pos:pos + 1].isspace():
            pos += 1
        if data[pos:pos + 1] == b'#':
            end = data.index(b'\n', pos)
            words = data[pos + 1:end].split()
            for k, v in zip(words[::2], words[1::2]):
                info[k.decode()] = int(v) if v.isdigit() else v.decode()
            pos = end + 1
            continue
        m = re.match(rb'\d+', data[pos:])
        if not m:
            return None
        fields.append(int(m.group()))
        pos += len(m.group())
    w, h, _ = fields
    px = data[pos + 1:pos + 1 + w * h]
    return Pic(w, h, px, info) if len(px) == w * h else None


def write_pgm(path, pic, note=''):
    with open(path, 'wb') as f:
        f.write(b'P5\n' + (f'# {note}\n'.encode() if note else b'') + f'{pic.w} {pic.h}\n255\n'.encode() + pic.px)


def write_png(path, w, h, gray):
    rows = b''.join(b'\0' + gray[y * w:(y + 1) * w] for y in range(h))

    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 0, 0, 0, 0)) +
                chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def sheet(path, pics):
    """The pictures four across, in order, as one PNG (all the first one's size)."""
    w, h = pics[0].w, pics[0].h
    cols, pad = 4, 4
    sw, sh = cols * (w + pad), (len(pics) + cols - 1) // cols * (h + pad)
    out = bytearray([64]) * (sw * sh)
    for k, pic in enumerate(pics):
        if pic.w != w or pic.h != h:
            continue
        ox, oy = (k % cols) * (w + pad), (k // cols) * (h + pad)
        for y in range(h):
            out[(oy + y) * sw + ox:(oy + y) * sw + ox + w] = pic.px[y * w:(y + 1) * w]
    write_png(path, sw, sh, bytes(out))


def steady_mask(pics, w, h):
    """255 where the pictures agree (within UNSTEADY), 0 where something moved."""
    pics = [p for p in pics if p.w == w and p.h == h]
    if len(pics) < 3:
        return bytes([255]) * (w * h)
    lo = bytearray(pics[0].px)
    hi = bytearray(pics[0].px)
    for p in pics[1:]:
        for i, v in enumerate(p.px):
            if v < lo[i]:
                lo[i] = v
            elif v > hi[i]:
                hi[i] = v
    return bytes(255 if hi[i] - lo[i] <= UNSTEADY else 0 for i in range(w * h))


def distance(want, mask, got):
    """The fraction of want's steady 2x2 blocks that differ in got (1.0 for another size)."""
    if got is None or got.w != want.w or got.h != want.h:
        return 1.0
    w, a, b = want.w, want.px, got.px
    differ = total = 0
    for y in range(0, want.h - 1, 2):
        row = y * w
        for x in range(0, w - 1, 2):
            i = row + x
            if mask and not (mask[i] and mask[i + 1] and mask[i + w] and mask[i + w + 1]):
                continue
            total += 1
            if abs(a[i] + a[i + 1] + a[i + w] + a[i + w + 1] - b[i] - b[i + 1] - b[i + w] - b[i + w + 1]) > 4 * DIFF:
                differ += 1
    return differ / total if total else 0.0


def changed(a, b):
    """The 2x2 blocks that differ between two screens (None for different sizes)."""
    if a is None or b is None or (a.w, a.h) != (b.w, b.h):
        return None
    w, p, q = a.w, a.px, b.px
    return {i for y in range(0, a.h - 1, 2) for i in range(y * w, y * w + w - 1, 2)
            if abs(p[i] + p[i + 1] + p[i + w] + p[i + w + 1] - q[i] - q[i + 1] - q[i + w] - q[i + w + 1]) > 4 * DIFF}


# ---- configuration and routes ----------------------------------------------------------------------------------


def read_cfg(root):
    cfg = {'env': []}
    path = os.path.join(root, 'config', 'route.cfg')
    if not os.path.exists(path):
        sys.exit(f'no {path}: run from a game repository root that has one (see route.py --help)')
    with open(path) as f:
        for line in f:
            line = line.split('#', 1)[0].strip()
            if not line:
                continue
            key, _, val = line.partition(' ')
            if key == 'env':
                cfg['env'].append(val.strip())
            else:
                cfg[key] = val.strip()
    for k in ('game', 'exe', 'saves', 'save_var'):
        if k not in cfg:
            sys.exit(f'config/route.cfg has no "{k}" line')
    return cfg


def routes_dir(root, cfg):
    return os.path.join(os.path.dirname(os.path.abspath(root)), 'routes', cfg['game'])


class Step:
    def __init__(self, n, button, hold, gap, screen, note='', dwell=0):
        self.n, self.button, self.hold, self.gap, self.screen, self.note = n, button, hold, gap, screen, note
        self.dwell = dwell
        self.match = MATCH   # read_route loosens it for a screen that was moving (a movie)
        self.pic = self.mask = None


def read_route(rdir):
    path = os.path.join(rdir, 'route.txt')
    if not os.path.exists(path):
        sys.exit(f'no route at {rdir}')
    steps, end, scale, limits = [], None, None, {}
    with open(path) as f:
        for line in f:
            body, _, note = line.partition('#')
            words = body.split()
            if not words:
                continue
            kv = dict(w.split('=', 1) for w in words if '=' in w)
            if words[0] == 'scale':
                scale = int(words[1])
            elif words[0] == 'step':
                steps.append(Step(int(words[1]), words[2], int(kv.get('hold', 150)), int(kv.get('gap', 0)),
                                  kv.get('screen'), note.strip(), int(kv.get('dwell', 0))))
                if 'match' in kv:
                    limits[int(words[1])] = float(kv['match'])
            elif words[0] == 'end':
                end = Step(0, 'end', 0, 0, kv.get('screen'), note.strip())
    steps.sort(key=lambda s: s.n)
    for s in steps + ([end] if end else []):
        if s.screen:
            s.pic = read_pgm(os.path.join(rdir, s.screen))
            s.mask = read_pgm(os.path.join(rdir, s.screen.replace('.pgm', 'm.pgm')))
            s.mask = s.mask.px if s.mask else None
            # a tenth of it moving in the second before the press: a movie, whose frame never comes back exactly
            if s.mask and s.mask.count(0) > len(s.mask) // 10:
                s.match = MOVING_MATCH
    # match=<percent> on a step: its own limit (a screen over a scene that moves more than the mask learned)
    for s in steps + ([end] if end else []):
        if s.n in limits:
            s.match = limits[s.n] / 100
    return steps, end, scale


def new_run_dir(root, base):
    for i in range(1, 1000):
        d = os.path.join(root, 'runs', f'{base}-{i}')
        if not os.path.exists(d):
            os.makedirs(d)
            return d
    sys.exit('too many runs')


def make_env(cfg, run, extra):
    env = dict(os.environ)
    for kv in cfg['env'] + extra:
        k, _, v = kv.partition('=')
        env[k] = v
    env['XD3D_VK_THUMB'] = os.path.join(run, 'thumb.pgm')
    env['XD3D_VK_CAPTURE'] = os.path.join(run, 'capture.txt')
    env[cfg['save_var']] = os.path.join(run, 'save')
    open(env['XD3D_VK_CAPTURE'], 'w').close()
    return env


# ---- the game's processes --------------------------------------------------------------------------------------


def image_pids(image):
    """The processes running an executable of that name (asked of Windows directly: tasklist takes most of a
    second, long enough to miss a press)."""
    k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
    k32.OpenProcess.restype = ctypes.c_void_p
    pids = (ctypes.c_uint32 * 4096)()
    got = ctypes.c_uint32()
    if not psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(got)):
        return set()
    out, buf = set(), ctypes.create_unicode_buffer(1024)
    for pid in pids[:got.value // 4]:
        h = k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        size = ctypes.c_uint32(len(buf))
        if k32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(size)):
            if os.path.basename(buf.value).lower() == image.lower():
                out.add(pid)
        k32.CloseHandle(ctypes.c_void_p(h))
    return out


class Game:
    """The game and the copies it relaunches itself as (a level load): every process of its image that was not
    running before it started."""

    def __init__(self, root, cfg, run, env, args):
        self.image = os.path.basename(cfg['exe'])
        self.before = image_pids(self.image)
        self.err_path = os.path.join(run, 'stderr.log')
        self.proc = subprocess.Popen([os.path.join(root, cfg['exe'])] + args, cwd=root, env=env,
                                     stdout=open(os.path.join(run, 'stdout.log'), 'wb'),
                                     stderr=open(self.err_path, 'wb'))
        self.seen, self.checked, self.alive_at = set(), 0.0, time.time()

    def alive(self):
        """False once none of its processes has run for 10 s (the gap a relaunch may leave)."""
        now = time.time()
        if now - self.checked < 1.0:
            return now - self.alive_at < 10
        self.checked = now
        pids = image_pids(self.image) - self.before
        self.seen |= pids
        if pids or self.proc.poll() is None:
            self.alive_at = now
        return now - self.alive_at < 10

    def end(self):
        for pid in (self.seen | {self.proc.pid}) & image_pids(self.image):
            subprocess.run(['taskkill', '/F', '/PID', str(pid)], capture_output=True)

    def log_since(self, pos):
        try:
            with open(self.err_path, 'rb') as f:
                f.seek(pos)
                return f.read()
        except OSError:
            return b''


# ---- the pad ---------------------------------------------------------------------------------------------------

BUTTONS = [(0x0001, 'up'), (0x0002, 'down'), (0x0004, 'left'), (0x0008, 'right'), (0x0010, 'start'),
           (0x0020, 'back'), (0x0040, 'lthumb'), (0x0080, 'rthumb'), (0x0100, 'black'), (0x0200, 'white'),
           (0x1000, 'a'), (0x2000, 'b'), (0x4000, 'x'), (0x8000, 'y')]


class XInputGamepad(ctypes.Structure):
    _fields_ = [('buttons', ctypes.c_ushort), ('lt', ctypes.c_ubyte), ('rt', ctypes.c_ubyte),
                ('lx', ctypes.c_short), ('ly', ctypes.c_short), ('rx', ctypes.c_short), ('ry', ctypes.c_short)]


class XInputState(ctypes.Structure):
    _fields_ = [('packet', ctypes.c_uint), ('pad', XInputGamepad)]


def open_xinput():
    for dll in ('xinput1_4', 'xinput1_3', 'xinput9_1_0'):
        try:
            return getattr(ctypes.windll, dll).XInputGetState
        except (OSError, AttributeError):
            pass
    sys.exit('no XInput on this system')


def pad_held(get_state):
    """The names held on the first connected pad, or None with none connected."""
    st = XInputState()
    for i in range(4):
        if get_state(i, ctypes.byref(st)) == 0:
            p = st.pad
            held = {name for bit, name in BUTTONS if p.buttons & bit}
            half = 16384
            for name, on in (('lt', p.lt > 128), ('rt', p.rt > 128),
                             ('lleft', p.lx < -half), ('lright', p.lx > half), ('ldown', p.ly < -half),
                             ('lup', p.ly > half), ('rleft', p.rx < -half), ('rright', p.rx > half),
                             ('rdown', p.ry < -half), ('rup', p.ry > half)):
                if on:
                    held.add(name)
            return held
    return None


# ---- record ----------------------------------------------------------------------------------------------------


class PadReader(threading.Thread):
    """The pad read 200 times a second on a thread of its own, so a short press is never missed while the recorder
    reads screens or checks on the game. events(): (time, button, pressed) since the last call."""

    def __init__(self, get_state):
        super().__init__(daemon=True)
        self.get_state, self.queue = get_state, queue.Queue()
        try:
            ctypes.windll.winmm.timeBeginPeriod(1)   # 5 ms sleeps, not Windows's default 15.6
        except (OSError, AttributeError):
            pass
        self.start()

    def run(self):
        held = set()
        while True:
            cur = pad_held(self.get_state) or set()
            now = time.time()
            for b in cur - held:
                self.queue.put((now, b, True))
            for b in held - cur:
                self.queue.put((now, b, False))
            held = cur
            time.sleep(0.005)

    def events(self):
        out = []
        while not self.queue.empty():
            out.append(self.queue.get_nowait())
        return out


def screen_at_press(recent, now):
    """The screen a press was made on, its mask (what moved in the second before is not compared) and how long it
    had been showing, in ms: the replay waits as long, since a screen can look ready before it takes input (a load
    behind a still title)."""
    recent = [(t, p) for t, p in recent if t <= now]
    if not recent:
        return None, None, 0
    pic = recent[-1][1]
    mask = steady_mask([p for t, p in recent if now - t <= 1.0], pic.w, pic.h)
    since = now
    for t, p in reversed(recent):
        if distance(pic, mask, p) > MATCH:
            break
        since = t
    return pic, mask, int(min(now - since, MAX_DWELL) * 1000)


def write_step(rdir, txt, n, button, hold, gap, dwell, pic, mask, scale):
    """One step into route.txt (at once: a crash keeps it) with its picture; returns the route's scale."""
    screen = ''
    if pic:
        write_pgm(os.path.join(rdir, f'{n:03d}.pgm'), pic)
        write_pgm(os.path.join(rdir, f'{n:03d}m.pgm'), Pic(pic.w, pic.h, mask))
        screen = f' screen={n:03d}.pgm'
        if scale is None and 'scale' in pic.info:
            scale = pic.info['scale']
            txt.write(f'scale {scale}\n')
    txt.write(f'step {n} {button} hold={hold} gap={gap} dwell={dwell}{screen}\n')
    txt.flush()
    print(f'  step {n}: {button} ({hold} ms){"" if pic else " (no screen yet)"}')
    return scale


def parse_script(spec):
    """RECOMP_PAD_SCRIPT's timeline, <ms>:<button>[:<hold>], comma separated: [(s, button, hold ms)]."""
    out = []
    for item in spec.split(','):
        parts = item.strip().split(':')
        if len(parts) < 2:
            sys.exit(f'{item}: expected <ms>:<button>[:<hold ms>]')
        out.append((int(parts[0]) / 1000, parts[1], int(parts[2]) if len(parts) > 2 else 150))
    return sorted(out)


CHUNK = 1 << 20


def copy_sparse(src, dst):
    """shutil's copy, but zero megabytes are left as holes: the toolkit's partition images are sparse files of
    gigabytes, nearly all zero, and a plain copy writes every byte of them for each run."""
    size = os.path.getsize(src)
    if size < CHUNK:
        return shutil.copy2(src, dst)
    holes = []
    with open(src, 'rb') as fi, open(dst, 'wb') as fo:
        while True:
            at = fi.tell()
            b = fi.read(CHUNK)
            if not b:
                break
            if b.count(0) == len(b):
                fo.seek(len(b), os.SEEK_CUR)
                if holes and holes[-1][1] == at:
                    holes[-1][1] = at + len(b)
                else:
                    holes.append([at, at + len(b)])
            else:
                fo.write(b)
        fo.truncate(size)
        fo.flush()
        if os.name == 'nt' and holes:
            # NTFS keeps a seek past the end allocated, sparse or not: mark the file sparse (FSCTL_SET_SPARSE),
            # then give back each zero run (FSCTL_SET_ZERO_DATA)
            import ctypes
            import msvcrt
            from ctypes import wintypes
            k32 = ctypes.WinDLL('kernel32', use_last_error=True)
            k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                            ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                            ctypes.c_void_p]
            h, ret = msvcrt.get_osfhandle(fo.fileno()), wintypes.DWORD()
            if k32.DeviceIoControl(h, 0x900C4, None, 0, None, 0, ctypes.byref(ret), None):
                for a, b in holes:
                    rng = (ctypes.c_longlong * 2)(a, b)
                    k32.DeviceIoControl(h, 0x980C8, rng, 16, None, 0, ctypes.byref(ret), None)
    shutil.copystat(src, dst)
    return dst


def copy_save(src, dst):
    shutil.copytree(src, dst, copy_function=copy_sparse)


def record(root, cfg, name, args, extra):
    """From the pad (a window someone plays), or with --script from a timeline that is pressed for them (headless
    unless --window; the clock starts at the first frame drawn): a route made without anyone at the pad."""
    rdir = os.path.join(routes_dir(root, cfg), name)
    if os.path.exists(rdir):
        sys.exit(f'{rdir} exists: pick another name or remove it')
    src = args.src or os.path.join(root, cfg['saves'])
    if not os.path.isdir(src):
        sys.exit(f'no save folder {src}')
    script = parse_script(args.script) if args.script else None
    get_state = None if script else open_xinput()
    if get_state and pad_held(get_state) is None:
        print('no pad connected yet: plug one in (presses are read from the first one connected)')
    os.makedirs(rdir)
    copy_save(src, os.path.join(rdir, 'save'))
    run = new_run_dir(root, f'route-{name}-rec')
    copy_save(src, os.path.join(run, 'save'))
    ini = os.path.join(root, os.path.dirname(cfg['exe']), 'xd3d.ini')
    env = make_env(cfg, run, extra)
    if os.path.exists(ini):   # the renderer's settings shape the picture: the replay uses the same
        shutil.copy(ini, os.path.join(rdir, 'xd3d.ini'))
        shutil.copy(ini, os.path.join(run, 'xd3d.ini'))
        env['XD3D_VK_INI'] = os.path.join(run, 'xd3d.ini')
    txt = open(os.path.join(rdir, 'route.txt'), 'w')
    txt.write(f'# route {cfg["game"]}/{name}, recorded {time.strftime("%Y-%m-%d %H:%M")} from {src}\n')
    txt.flush()
    headless = script and not args.window
    if script:
        env['RECOMP_PAD_LIVE'] = os.path.join(run, 'pad.txt')
        if not args.sound:
            env['RECOMP_AUDIO_MUTE'] = '1'
    game = Game(root, cfg, run, env, ['--headless', '--seconds', '100000'] if headless else [])
    player = Player(game, run, args) if script else None
    print(f'recording {cfg["game"]}/{name}: ' +
          (f'{len(script)} scripted presses' if script else 'play with the pad, close the game to finish') +
          f' (run log in {run})')
    thumb_path = env['XD3D_VK_THUMB']
    recent, last_mtime, last_read = [], 0, 0.0
    down, n, last_down, scale = {}, 0, None, None
    pad = PadReader(get_state) if get_state else None
    t_first, done_at = None, None
    while game.alive():
        if script is not None:   # the timeline, from the first frame; then --after seconds, then the game is closed
            now = time.time()
            if recent and t_first is None:
                t_first = now
            if t_first is not None and script and now - t_first >= script[0][0]:
                _, b, hold = script.pop(0)
                n += 1
                gap = int((now - last_down) * 1000) if last_down else 0
                last_down = now
                pic, mask, dwell = screen_at_press(recent, now)
                scale = write_step(rdir, txt, n, b, hold, gap, dwell, pic, mask, scale)
                player.press(b, hold)
                if not script:
                    done_at = time.time()
            if done_at and time.time() - done_at >= args.after:
                game.end()
                break
        now = time.time()
        if now - last_read >= 0.05:
            last_read = now
            try:
                m = os.stat(thumb_path).st_mtime_ns
            except OSError:
                m = 0
            if m and m != last_mtime:
                pic = read_pgm(thumb_path)
                if pic:
                    last_mtime = m
                    recent.append((now, pic))
                    recent = [(t, p) for t, p in recent if now - t <= MAX_DWELL + 1]
        if script is not None:
            time.sleep(0.02)
            continue
        for t, b, is_down in pad.events():
            if is_down:   # pressed: the screen it was pressed on
                n += 1
                gap = int((t - last_down) * 1000) if last_down else 0
                last_down = t
                down[b] = (n, t, gap) + screen_at_press(recent, t)
            elif b in down:   # released: the step is written now
                n_, t0, gap, pic, mask, dwell = down.pop(b)
                scale = write_step(rdir, txt, n_, b, max(20, int((t - t0) * 1000)), gap, dwell, pic, mask, scale)
        time.sleep(0.01)
    if recent:   # where it ended (a crash's last screen)
        t_end, pic = recent[-1]
        write_pgm(os.path.join(rdir, 'end.pgm'), pic)
        write_pgm(os.path.join(rdir, 'endm.pgm'),
                  Pic(pic.w, pic.h, steady_mask([p for t, p in recent if t_end - t <= 1.0], pic.w, pic.h)))
        txt.write('end screen=end.pgm\n')
    txt.close()
    print(f'recorded {n} presses in {rdir}')


# ---- play ------------------------------------------------------------------------------------------------------


class Player:
    def __init__(self, game, run, args):
        self.game, self.run, self.args = game, run, args
        self.thumb = os.path.join(run, 'thumb.pgm')
        self.pad = os.path.join(run, 'pad.txt')
        open(self.pad, 'w').close()
        self.last_mtime, self.pic, self.trail, self.trail_n, self.t0 = 0, None, None, 0, time.time()
        self.recent, self.live = [], None   # the last LIVE_WINDOW of screens, and what stood still in them
        self.common = None                  # where every screen of the route is the same: tells nothing
        self.pressed_on = None              # the screen the last press was made on

    def know(self, steps):
        """What the route's screens all share (letterbox bars), from its steps."""
        pics = [x.pic for x in steps if x.pic]
        if len(pics) < 2 or any((q.w, q.h) != (pics[0].w, pics[0].h) for q in pics):
            return
        lo, hi = bytearray(pics[0].px), bytearray(pics[0].px)
        for q in pics[1:]:
            lo = bytearray(map(min, lo, q.px))
            hi = bytearray(map(max, hi, q.px))
        self.common = bytes(255 if h - l <= DIFF else 0 for l, h in zip(lo, hi))

    def look(self):
        """The newest screen (None before the first)."""
        try:
            m = os.stat(self.thumb).st_mtime_ns
        except OSError:
            return self.pic
        if m != self.last_mtime:
            pic = read_pgm(self.thumb)
            if pic:
                self.pic, self.last_mtime = pic, m
                now = time.time()
                self.recent = [(t, q) for t, q in self.recent
                               if now - t <= LIVE_WINDOW and (q.w, q.h) == (pic.w, pic.h)] + [(now, pic)]
                self.live = None
                if len(self.recent) >= 6 and now - self.recent[0][0] >= LIVE_WINDOW / 2:
                    lo, hi = bytearray(pic.px), bytearray(pic.px)
                    for _, q in self.recent[:-1]:
                        lo = bytearray(map(min, lo, q.px))
                        hi = bytearray(map(max, hi, q.px))
                    self.live = bytes(255 if h - l <= LIVE_UNSTEADY else 0 for l, h in zip(lo, hi))
                # the trail: each new screen, for seeing where a replay went (all of them in <run>/trail)
                if self.trail is None or distance(self.trail[-1], None, pic) > 2 * MATCH:
                    self.trail = (self.trail or [])[-15:] + [pic]
                    self.trail_n += 1
                    os.makedirs(os.path.join(self.run, 'trail'), exist_ok=True)
                    write_pgm(os.path.join(self.run, 'trail', f'{self.trail_n:04d}-{time.time() - self.t0:06.1f}s-'
                                                               f'p{pic.info.get("pid", 0)}-{pic.info.get("present", 0)}.pgm'),
                              pic)
        return self.pic

    def live_distance(self, s, pic):
        """distance() over what also stands still on the live screen: a menu over a scene that moves (a video
        behind it) never comes back as recorded, but its own pixels do. None when too little is left to tell."""
        if not self.live or not self.common or not s.mask or len(self.live) != len(s.mask):
            return None
        w = s.pic.w
        blocks = lambda m: sum(1 for y in range(0, s.pic.h - 1, 2) for i in range(y * w, y * w + w - 1, 2)
                               if m[i] and m[i + 1] and m[i + w] and m[i + w + 1])
        if not hasattr(s, 'telling'):
            s.telling = bytes(a & ~c & 255 for a, c in zip(s.mask, self.common))
            s.tells = blocks(s.telling)
        if blocks(bytes(a & b for a, b in zip(s.telling, self.live))) < max(LIVE_KEEP * s.tells, LIVE_MIN):
            return None
        return distance(s.pic, bytes(a & b for a, b in zip(s.mask, self.live)), pic)

    def by_change(self, s, prev, pic):
        """A screen that cannot come back as recorded, known by what the last press did. A game paused by the
        press: the recording went from moving to still, and so did this run. A menu over that still scene: the
        same blocks changed since the press as between the two recorded screens."""
        if not prev or not prev.pic or not s.mask or not self.live or s.mask.count(0) > len(s.mask) // 10:
            return False
        if self.live.count(0) > len(self.live) // 10:
            return False
        if prev.match > MATCH:
            return True
        want, got = changed(prev.pic, s.pic), changed(self.pressed_on, pic)
        limit = SAME_SCENE * (s.pic.w // 2) * (s.pic.h // 2)
        if want is None or got is None or len(want) > limit or len(got) > limit:
            return False
        # a menu's highlight is caught mid-move in both: the changes overlap, they are not the same blocks
        if not want or not got:   # a press that changed nothing, but for the highlight's own animation
            return not want and len(got) < LIVE_MIN
        return len(want & got) >= SAME_CHANGE * min(len(want), len(got))

    def press(self, button, hold):
        """Appends the press to the live pad file, waits for the game to take it, then blanks the file in place:
        a relaunched copy reads it from the start and must not press it again."""
        line = f'{button}:{hold}'
        self.recent, self.live = [], None   # what this press changes is the next screen, not something moving
        self.pressed_on = self.pic
        # not before the game reads its pad (again after each relaunch): a press it cannot see yet would land
        # whenever it starts reading, on whatever screen that is
        deadline = time.time() + 30
        while time.time() < deadline:
            log = self.game.log_since(0)
            if log.count(b'PAD: live input from') > log.count(b'relaunching the title'):
                break
            time.sleep(0.1)
        start = os.path.getsize(self.game.err_path) if os.path.exists(self.game.err_path) else 0
        with open(self.pad, 'ab') as f:
            f.write(line.encode() + b'\n')
        deadline = time.time() + 5
        taken = False
        while time.time() < deadline and not taken:
            taken = f'PAD: live "{line}"'.encode() in self.game.log_since(start)
            time.sleep(0.02)
        if taken:
            size = os.path.getsize(self.pad)
            with open(self.pad, 'r+b') as f:
                f.write(b'\n' * size)
        else:
            print(f'    the game has not read "{line}" from {self.pad} yet')
        time.sleep(hold / 1000 + 0.05)

    def wait_for(self, step, later, prev, prev_at, same_as_prev, timeout):
        """Until the screen matches step's for SETTLE s (and, when the recorded screen did not change from the last
        press, the recorded gap has passed), or one of the later steps' (a screen this run skipped: the game went
        straight on, a save or profile already chosen). Returns (what, best distance, how many steps on)."""
        t0 = time.time()
        best, since, retried = 1.0, {}, False
        while time.time() - t0 < timeout:
            if not self.game.alive():
                return 'exited', best, 0
            pic = self.look()
            now = time.time()
            for j, s in enumerate([step] + later):
                d = distance(s.pic, s.mask, pic) if s.pic else (0.0 if j == 0 else 1.0)
                live = False
                if j == 0 and s.pic and d > s.match:
                    d2 = self.live_distance(s, pic)
                    if d2 is not None and d2 < d:
                        d, live = d2, d2 <= MATCH
                    if not live and self.by_change(s, prev, pic) and now - prev_at >= min(s.gap / 1000, MAX_DWELL):
                        live = True
                if j == 0:
                    best = min(best, d)
                ok = (d <= s.match or live) and (j > 0 or not same_as_prev or now - prev_at >= step.gap / 1000)
                # a moving screen gives no dwell to wait out: not sooner after the last press than the recording
                # (a title screen ignores a Start pressed as it fades in)
                if ok and j == 0 and s.match > MATCH and now - prev_at < min(step.gap / 1000, MAX_DWELL):
                    ok = False
                if not ok:
                    # a slow movie shot drifts off its frame before the dwell is up: press as it leaves
                    if j == 0 and 0 in since and now - since[0] >= DRIFT_HELD and d <= DRIFT * s.match:
                        return 'ok', d, 0
                    since.pop(j, None)
                    continue
                since.setdefault(j, now)
                # as long as the recording stood on it (a movie skipped as it began: at once); routes from before
                # dwell times were kept, SETTLE. A moving screen (a movie) never holds a match: the first one counts
                need = 0.0 if s.match > MATCH else s.dwell / 1000 if s.dwell or s.gap else SETTLE
                if live:
                    need = max(s.dwell / 1000, LIVE_SETTLE)
                if now - since[j] >= (need if j == 0 and need >= 0.1 else 0 if j == 0 else max(need, 3 * SETTLE)):
                    return ('ok' if j == 0 else 'skip'), d, j
            # the last press ignored: the screen should have changed and still shows the one it was pressed on
            if (prev and prev.pic and not same_as_prev and not retried and not self.args.no_retry and
                    now - prev_at > RETRY and distance(prev.pic, prev.mask, pic) <= MATCH):
                print(f'    step {prev.n} looks ignored after {RETRY:.0f} s: pressing {prev.button} again')
                self.press(prev.button, prev.hold)
                retried = True
            time.sleep(0.05)
        return 'stuck', best, 0

    def stuck(self, step):
        """The screen it is stuck on, beside the one it waits for, and a full frame from the renderer."""
        pic = self.look()
        if pic is not None and step.pic is not None and pic.w == step.pic.w and pic.h == step.pic.h:
            w, h = pic.w, pic.h
            gap = bytes([128]) * 4
            rows = b''.join(step.pic.px[y * w:(y + 1) * w] + gap + pic.px[y * w:(y + 1) * w] for y in range(h))
            write_png(os.path.join(self.run, 'stuck.png'), 2 * w + 4, h, rows)
            print(f'    waited for (left) and shown (right): {os.path.join(self.run, "stuck.png")}')
        if self.trail:
            sheet(os.path.join(self.run, 'trail.png'), self.trail)
            print(f'    the last {len(self.trail)} screens it went through, in order: '
                  f'{os.path.join(self.run, "trail.png")}')
        with open(os.path.join(self.run, 'capture.txt'), 'a') as f:
            f.write('stuck\n')
        time.sleep(2)
        print(f'    full frame: {os.path.join(self.run, "capture.txt")}-frame_<pid>_<n>.bmp')


def play(root, cfg, name, args, extra):
    rdir = os.path.join(routes_dir(root, cfg), name)
    steps, end, scale = read_route(rdir)
    run = new_run_dir(root, f'route-{name}')
    copy_save(os.path.join(rdir, 'save'), os.path.join(run, 'save'))
    env = make_env(cfg, run, [])
    env['RECOMP_PAD_LIVE'] = os.path.join(run, 'pad.txt')
    if not args.sound:
        env['RECOMP_AUDIO_MUTE'] = '1'
    if os.path.exists(os.path.join(rdir, 'xd3d.ini')):
        shutil.copy(os.path.join(rdir, 'xd3d.ini'), os.path.join(run, 'xd3d.ini'))
        env['XD3D_VK_INI'] = os.path.join(run, 'xd3d.ini')
    if scale:   # drawn at the recording's scale, the screens scale down to the same pictures
        env['XD3D_VK_SCALE'] = str(scale)
    for kv in extra:
        k, _, v = kv.partition('=')
        env[k] = v
    game_args = [] if args.window else ['--headless', '--seconds', '100000']
    print(f'playing {cfg["game"]}/{name}: {len(steps)} presses, run in {run}')
    game = Game(root, cfg, run, env, game_args)
    player = Player(game, run, args)
    player.know(steps)
    status, prev, prev_at, prev_down, t_start = 0, None, 0.0, 0.0, time.time()
    seq = steps + ([end] if end and end.pic else [])
    i = 0
    try:
        while i < len(seq):
            s = seq[i]
            if s.n and prev and s.gap < COMBO * 1000:
                # pressed hard on the last one (a tab, then A): its screen was caught changing and may never show
                # again, so it goes by the recorded time instead
                time.sleep(max(0.0, prev_down + s.gap / 1000 - time.time()))
                print(f'  step {s.n} {s.button}: {s.gap} ms after step {prev.n}, as recorded'
                      f'{"  # " + s.note if s.note else ""}')
                prev_down = time.time()
                player.press(s.button, max(s.hold, 100))
                prev, prev_at = s, time.time()
                i += 1
                continue
            same = bool(prev and prev.pic and s.pic and distance(s.pic, s.mask, prev.pic) <= MATCH)
            # later screens worth skipping to: up to three on, each unlike this one and the one just pressed on
            later = [x for x in seq[i + 1:i + 4] if x.pic and x.gap >= COMBO * 1000 and
                     not (s.pic and distance(x.pic, x.mask, s.pic) <= MATCH) and
                     not (prev and prev.pic and distance(x.pic, x.mask, prev.pic) <= MATCH)]
            t0 = time.time()
            what, d, j = player.wait_for(s, later, prev, prev_at, same, args.timeout)
            if what == 'skip':
                s = later[j - 1]
                print(f'  the screen of step {seq[i].n or "end"} never came: the game is on step '
                      f'{s.n or "end"}\'s ({d:.1%}), going on from there')
                i = seq.index(s)
            label = f'step {s.n} {s.button}' if s.n else 'the end screen'
            note = f'  # {s.note}' if s.note else ''
            if what == 'exited':
                print(f'  the game exited while waiting for {label}{note}')
                status = 3
                break
            if what == 'stuck':
                print(f'  stuck at {label}{note}: no match in {args.timeout:.0f} s (closest {d:.1%}, '
                      f'a match is {MATCH:.0%} or less)')
                player.stuck(s)
                status = 2
                break
            print(f'  {label}: screen after {time.time() - t0:.1f} s ({d:.1%}){note}')
            if s.n:
                prev_down = time.time()
                player.press(s.button, max(s.hold, 100))   # a tap the game polled within, not one it may miss
                prev, prev_at = s, time.time()
            i += 1
        if status == 0:
            print(f'arrived after {time.time() - t_start:.0f} s')
            t_after = time.time()
            while time.time() - t_after < args.after and (args.keep or game.alive()):
                time.sleep(0.5)
            if not game.alive():
                print('  the game exited after the route')
                status = 3
    finally:
        if args.keep and status in (0, 2):   # stuck too: left for a debugger
            print('the game keeps running' + (' (stuck: attach to it, then close it)' if status == 2 else ''))
        else:
            game.end()
    tail = game.log_since(max(0, os.path.getsize(game.err_path) - 4000)) if os.path.exists(game.err_path) else b''
    if status == 3 and tail:
        print('end of its log:\n' + tail.decode('utf-8', 'replace')[-1500:])
    return status


# ---- show, list --------------------------------------------------------------------------------------------------


def show(root, cfg, name):
    rdir = os.path.join(routes_dir(root, cfg), name)
    steps, end, _ = read_route(rdir)
    out = os.path.join(rdir, 'png')
    os.makedirs(out, exist_ok=True)
    pics = [(s.screen, s.pic) for s in steps + ([end] if end else []) if s.pic]
    for screen, pic in pics:
        write_png(os.path.join(out, screen.replace('.pgm', '.png')), pic.w, pic.h, pic.px)
    if pics:
        sheet(os.path.join(out, 'sheet.png'), [p for _, p in pics])
    for s in steps:
        print(f'  step {s.n:3d} {s.button:7s} hold {s.hold:4d} gap {s.gap:6d}  {s.screen or "-"}'
              f'{"  # " + s.note if s.note else ""}')
    print(f'pictures in {out} (sheet.png: four across, in step order{", the end screen last" if end else ""})')


def list_routes(root, cfg):
    d = routes_dir(root, cfg)
    names = sorted(os.listdir(d)) if os.path.isdir(d) else []
    for n in names:
        steps, end, _ = read_route(os.path.join(d, n))
        print(f'  {n}: {len(steps)} presses{", ends on a screen" if end else ""}')
    if not names:
        print(f'no routes in {d}')


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['record', 'play', 'show', 'list'])
    ap.add_argument('name', nargs='?')
    ap.add_argument('vars', nargs='*', help='VAR=value set for the game')
    ap.add_argument('--from', dest='src', help='record: the save folder to start from')
    ap.add_argument('--script', help='record: a pad timeline pressed for you (ms:button[:hold],...), not the pad')
    ap.add_argument('--window', action='store_true', help='in a window, not headless (play, record --script)')
    ap.add_argument('--keep', action='store_true', help='play: leave the game running after the route, or stuck')
    ap.add_argument('--after', type=float, default=10, help='play: seconds to run after the last press')
    ap.add_argument('--timeout', type=float, default=60, help='play: seconds to wait for each screen')
    ap.add_argument('--sound', action='store_true', help='play: not muted')
    ap.add_argument('--no-retry', action='store_true', help='play: never press a step twice')
    args = ap.parse_args(argv)
    root = os.getcwd()
    cfg = read_cfg(root)
    if args.command != 'list' and not args.name:
        ap.error('a route name is needed')
    for kv in args.vars:
        if '=' not in kv:
            ap.error(f'{kv}: expected VAR=value')
    if args.command == 'record':
        record(root, cfg, args.name, args, args.vars)
    elif args.command == 'play':
        return play(root, cfg, args.name, args, args.vars)
    elif args.command == 'show':
        show(root, cfg, args.name)
    else:
        list_routes(root, cfg)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

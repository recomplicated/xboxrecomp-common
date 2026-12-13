#!/usr/bin/env python3
"""route.py - a path through a game's menus, recorded once from a real pad and replayed as timed presses.

A route is the presses someone made and the time between them. The replay makes the same presses after the same
delays; it never waits on what the screen shows. Pictures are taken at each press, recorded and replayed, only to
see afterwards where a replay went another way.

Run from a game repository's root, which has config/route.cfg:

  route.py record <name> [--from <save folder>] [--mute] [VAR=value ...]
      The game opens in a window, starting from a copy of the save folder (default: the game's own). Play with the
      pad plugged into this PC, at your own pace: the replay waits as long as you did, so a second more on each
      loading screen is a margin. Each press is written as it is released, so a crash keeps the route up to it.
      Close the game to finish; the time since the last press becomes the route's end.
  route.py play <name> [--stretch <f>] [--after <s>] [--every <s>] [--keep] [--sound] [--show] [VAR=value ...]
      In a window that never takes focus, moved off-screen (--show leaves it where it opens), muted, from the
      route's own save copy, with the window's saved renderer settings ignored. Every wait is multiplied by
      --stretch (default 1). After the last press the game runs the route's end time, or --after seconds, then is
      closed; --keep leaves it running. --every takes a full-size picture every <s> seconds after the last press
      (shots/after-<s>.png), the same moments in every run, to compare runs. Exit status 0 the presses were made, 2 a relaunch never came, 3 the game
      exited on the way.
  route.py show <name>      a sheet of the recorded pictures, one per press, in <route>/sheet.png
  route.py list

route.txt, one line each, editable by hand:
  wait <s> press <button> <hold ms>   # note      the press, <s> after the last one (or after the game's start)
  relaunch                                        the game restarted itself: the next wait counts from the new
                                                  process's start
  end <s>                                         how long it runs after the last press
"The game's start" is when it first reads its pad: the line "PAD: live input from" in its log, written by each
process, the relaunched one too.

A route lives in <workspace>/routes/<game>/<name>, outside every repository: its save and pictures are game data
and stay on this machine.

config/route.cfg (in the game repository):
  game sc1                      the routes' folder name
  exe bin/sc1.exe
  saves saves/sc1               the game's own save folder
  save_var SC_SAVE_DIR          the variable that points the game at another save folder
  env VAR=value                 set for every run (any number of these)

Needs the toolkit's RECOMP_PAD_LIVE, and RECOMP_NV2A_VK_SHOT for the pictures (without it a run has none). The pad
is read with XInput, mapped as the toolkit maps it (LB Black, RB White, sticks past half way as directions); a
keyboard is not recorded.
"""
import ctypes
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from ctypes import wintypes

START = b'PAD: live input from'
RELAUNCH = b'relaunching the title'
MIN_HOLD = 80        # ms: the shortest press recorded (a tap the game may miss); route.txt is played as written
RELAUNCH_WAIT = 180  # s: the longest a replay waits for a relaunched process to start
THUMB = (320, 240)   # the size pictures are kept at
ROLL_EVERY = 0.25    # s: while recording, how often a picture is taken (a press keeps the one before it)
PRE_SHOT = 0.25      # s: a replay asks for its picture this long before each press
END_DIFFER = 40      # mean difference (0-255) above which the end picture is reported as unlike the recording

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
    def __init__(self, n, wait, button, hold, relaunch, note):
        self.n, self.wait, self.button, self.hold, self.relaunch, self.note = n, wait, button, hold, relaunch, note


def read_route(rdir):
    """([Step], end seconds or None). A route recorded by the screen-matching tool has no wait lines: refused."""
    path = os.path.join(rdir, 'route.txt')
    if not os.path.exists(path):
        sys.exit(f'no route at {rdir}')
    steps, end, relaunch, old = [], None, 0, False
    with open(path) as f:
        for k, line in enumerate(f, 1):
            body, _, note = line.partition('#')
            w = body.split()
            if not w:
                continue
            if w[0] == 'wait' and len(w) >= 4 and w[2] == 'press':
                steps.append(Step(len(steps) + 1, float(w[1]), w[3], int(w[4]) if len(w) > 4 else 150,
                                  relaunch, note.strip()))
                relaunch = 0
            elif w[0] == 'relaunch':
                relaunch += 1
            elif w[0] == 'end' and len(w) > 1 and '=' not in w[1]:
                end = float(w[1])
            elif w[0] in ('step', 'scale', 'end'):
                old = True
            else:
                sys.exit(f'{path}:{k}: cannot read "{line.strip()}"')
    if old and not steps:
        sys.exit(f'{rdir} was recorded by the screen-matching route tool: record it again')
    return steps, end


def new_run_dir(root, base):
    for i in range(1, 1000):
        d = os.path.join(root, 'runs', f'{base}-{i}')
        if not os.path.exists(d):
            os.makedirs(d)
            return d
    sys.exit('too many runs')


def make_env(cfg, run, extra):
    env = dict(os.environ)
    for kv in cfg['env']:
        k, _, v = kv.partition('=')
        env[k] = v
    env[cfg['save_var']] = os.path.join(run, 'save')
    env['RECOMP_PAD_LIVE'] = os.path.join(run, 'pad.txt')
    env['RECOMP_NV2A_VK_SHOT'] = os.path.join(run, 'shot.txt')
    env['RECOMP_NV2A_VK_SETTINGS'] = '0'   # what someone chose in the window would change the run
    for name in ('pad.txt', 'shot.txt'):
        open(os.path.join(run, name), 'w').close()
    for kv in extra:
        k, _, v = kv.partition('=')
        env[k] = v
    return env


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
            import msvcrt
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


# ---- the game's processes --------------------------------------------------------------------------------------


def image_pids(image):
    """The processes running an executable of that name (asked of Windows directly: tasklist takes most of a
    second)."""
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


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def windows_of(pids):
    """The visible top-level windows of those processes."""
    u32, out = ctypes.windll.user32, []

    def each(hwnd, _):
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and u32.IsWindowVisible(hwnd) and not u32.GetWindow(hwnd, 4):   # GW_OWNER
            out.append(hwnd)
        return True
    u32.EnumWindows(WNDENUMPROC(each), 0)
    return out


class Game:
    """The game and the copies it relaunches itself as (a level load): every process of its image that was not
    running before it started. Its log is read as it is written, for the starts and relaunches."""

    def __init__(self, root, cfg, run, env, quiet):
        self.image = os.path.basename(cfg['exe'])
        self.before = image_pids(self.image)
        self.err_path = os.path.join(run, 'stderr.log')
        si = None
        if quiet:   # shown without taking focus (the first ShowWindow of a WS_VISIBLE window obeys this)
            si = subprocess.STARTUPINFO()
            si.dwFlags = subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 4   # SW_SHOWNOACTIVATE
        self.proc = subprocess.Popen([os.path.join(root, cfg['exe'])], cwd=root, env=env, startupinfo=si,
                                     stdout=open(os.path.join(run, 'stdout.log'), 'wb'),
                                     stderr=open(self.err_path, 'wb'))
        self.seen, self.checked, self.alive_at = {self.proc.pid}, 0.0, time.time()
        self.pos, self.partial = 0, b''
        self.starts, self.relaunches = [], []   # when each was seen in the log
        self.moved = set()

    def poll_log(self):
        """Reads what the log gained: the times of new starts and relaunches."""
        try:
            with open(self.err_path, 'rb') as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return
        if not data:
            return
        now = time.time()
        self.pos += len(data)
        lines = (self.partial + data).split(b'\n')
        self.partial = lines.pop()
        for line in lines:
            if START in line:
                self.starts.append(now)
            elif RELAUNCH in line:
                self.relaunches.append(now)

    def alive(self):
        """False once none of its processes has run for 10 s (the gap a relaunch may leave)."""
        now = time.time()
        if now - self.checked < 0.5:
            return now - self.alive_at < 10
        self.checked = now
        pids = image_pids(self.image) - self.before
        self.seen |= pids
        if pids or self.proc.poll() is None:
            self.alive_at = now
        return now - self.alive_at < 10

    def move_away(self):
        """Its windows, each once, off every screen and without taking focus."""
        u32 = ctypes.windll.user32
        for hwnd in windows_of(self.seen):
            if hwnd not in self.moved:
                # SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
                u32.SetWindowPos(hwnd, None, -10000, -10000, 0, 0, 0x1 | 0x4 | 0x10)
                self.moved.add(hwnd)

    def end(self):
        for pid in self.seen & image_pids(self.image):
            subprocess.run(['taskkill', '/F', '/PID', str(pid)], capture_output=True)

    def tail(self, n=1500):
        try:
            with open(self.err_path, 'rb') as f:
                f.seek(max(0, os.path.getsize(self.err_path) - n))
                return f.read().decode('utf-8', 'replace')
        except OSError:
            return ''


# ---- pictures --------------------------------------------------------------------------------------------------


class Shots(threading.Thread):
    """Pictures asked of the renderer (RECOMP_NV2A_VK_SHOT): each is written as a BMP by the game, then kept here
    as a small PNG and the BMP deleted, on a thread of its own so no press waits for it."""

    def __init__(self, run):
        super().__init__(daemon=True)
        self.req, self.todo = os.path.join(run, 'shot.txt'), queue.Queue()
        self.start()

    def take(self, png, full=False):
        """Asks for the next picture shown; it ends up at png (if the game draws one in the next 10 s), at THUMB
        size unless full."""
        bmp = png[:-4] + '.bmp'
        with open(self.req, 'a') as f:
            f.write(bmp + '\n')
        self.todo.put((time.time(), bmp, png, full))

    def run(self):
        while True:
            t, bmp, png, full = self.todo.get()
            while time.time() - t < 10 and not complete(bmp):
                time.sleep(0.05)
            if complete(bmp):
                try:
                    from PIL import Image
                    img = Image.open(bmp).convert('RGB')
                    # Saved under another name, then renamed: the PNG is whole from the moment it is there
                    # (a recording copies it as soon as it exists, and once copied it empty).
                    part = png + '.part'
                    (img if full else img.resize(THUMB, Image.BILINEAR)).save(part, 'PNG')
                    os.replace(part, png)
                    os.remove(bmp)
                except Exception as e:   # a picture is never worth stopping a route for
                    print(f'    picture {bmp}: {e}')
            self.todo.task_done()

    def finish(self):
        self.todo.join()


def complete(bmp):
    """The renderer's BMP is all there (its header gives the size)."""
    try:
        with open(bmp, 'rb') as f:
            head = f.read(6)
        return len(head) == 6 and os.path.getsize(bmp) >= int.from_bytes(head[2:6], 'little')
    except OSError:
        return False


def sheet(out, rows, labels):
    """rows: lists of PNG paths (None for none), one row each, labelled; written as one PNG."""
    from PIL import Image, ImageDraw
    w, h = THUMB
    pad, label = 6, 18
    cols = max(len(r) for r in rows)
    img = Image.new('RGB', (cols * (w + pad) + pad, len(rows) * (h + label + pad) + pad), (32, 32, 32))
    d = ImageDraw.Draw(img)
    for i, (row, text) in enumerate(zip(rows, labels)):
        y = pad + i * (h + label + pad)
        d.text((pad + 2, y + 3), text, fill=(230, 230, 230))
        for j, p in enumerate(row):
            if p and os.path.exists(p):
                try:
                    img.paste(Image.open(p).convert('RGB').resize(THUMB), (pad + j * (w + pad), y + label))
                except Exception as e:   # an unreadable picture leaves its place empty
                    print(f'    picture {p}: {e}')
    img.save(out)


def unlike(a, b):
    """Mean difference of two pictures, 0-255, on small grey copies."""
    from PIL import Image, ImageChops, ImageStat
    pa, pb = (Image.open(p).convert('L').resize((80, 60)) for p in (a, b))
    return ImageStat.Stat(ImageChops.difference(pa, pb)).mean[0]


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


class PadReader(threading.Thread):
    """The pad read 200 times a second on a thread of its own, so a short press is never missed.
    events(): (time, button, pressed) since the last call."""

    def __init__(self, get_state):
        super().__init__(daemon=True)
        self.get_state, self.queue = get_state, queue.Queue()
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


def fine_timer():
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)   # 1 ms sleeps, not Windows's default 15.6
    except (OSError, AttributeError):
        pass


# ---- record ----------------------------------------------------------------------------------------------------


def record(root, cfg, name, args, extra):
    rdir = os.path.join(routes_dir(root, cfg), name)
    if os.path.exists(rdir):
        sys.exit(f'{rdir} exists: pick another name or remove it')
    src = args.src or os.path.join(root, cfg['saves'])
    if not os.path.isdir(src):
        sys.exit(f'no save folder {src}')
    get_state = open_xinput()
    if pad_held(get_state) is None:
        print('no pad connected yet: plug one in (presses are read from the first one connected)')
    fine_timer()
    os.makedirs(os.path.join(rdir, 'shots'))
    copy_save(src, os.path.join(rdir, 'save'))
    run = new_run_dir(root, f'route-{name}-rec')
    copy_save(src, os.path.join(run, 'save'))
    env = make_env(cfg, run, extra)
    if args.mute:
        env['RECOMP_AUDIO_MUTE'] = '1'
    txt = open(os.path.join(rdir, 'route.txt'), 'w')
    txt.write(f'# route {cfg["game"]}/{name}, recorded {time.strftime("%Y-%m-%d %H:%M")} from {src}\n')
    txt.flush()
    game = Game(root, cfg, run, env, quiet=False)
    shots = Shots(run)
    pad = PadReader(get_state)
    print(f'recording {cfg["game"]}/{name}: play with the pad, close the game to finish (run log in {run})')
    down = {}               # button: (step, time pressed, wait, relaunches before it, picture)
    n, ref, k_ref = 0, None, 0   # presses so far; what the next wait counts from; the start it belongs to
    # a picture every ROLL_EVERY s: each press keeps the last one asked for before it (the screen it was made
    # on: one asked for at the press comes after the game has reacted), and the last one is the route's end
    roll, rolled, last_roll = os.path.join(run, 'roll'), [], 0.0
    os.makedirs(roll)
    copies = []             # (picture, where it goes), once the picture is there
    while game.alive():
        game.poll_log()
        now = time.time()
        if now - last_roll >= ROLL_EVERY:
            last_roll = now
            rolled.append((now, os.path.join(roll, f'{len(rolled):06d}.png')))
            shots.take(rolled[-1][1])
        for t, b, is_down in pad.events():
            k = sum(1 for s in game.starts if s <= t)   # the process start this press follows
            if is_down:
                if k == 0:
                    print(f'  {b} pressed before the game reads its pad: left out')
                    continue
                if k > k_ref:   # a new process since the last press: count from its start
                    relaunches, base = k - max(k_ref, 1), game.starts[k - 1]
                else:
                    relaunches, base = 0, ref
                n += 1
                before = [p for at, p in rolled if at <= t]
                down[b] = (n, t, t - base, relaunches, before[-1] if before else None)
                ref, k_ref = t, k
            elif b in down:   # released: the step is written now, so a crash keeps it
                n_, t0, wait, relaunches, pic = down.pop(b)
                hold = max(MIN_HOLD, int((t - t0) * 1000))
                txt.write('relaunch\n' * relaunches + f'wait {wait:.2f} press {b} {hold}\n')
                txt.flush()
                print(f'  {n_}: {"(relaunch) " * relaunches}{wait:.2f} s, {b} {hold} ms')
                if pic:
                    copies.append((pic, os.path.join(rdir, 'shots', f'{n_:03d}.png')))
        for c in [c for c in copies if os.path.exists(c[0])]:
            shutil.copy(*c)
            copies.remove(c)
        time.sleep(0.005)
    t_end = time.time()
    shots.finish()
    for pic, dst in copies:
        if os.path.exists(pic):
            shutil.copy(pic, dst)
    after = max(0.0, t_end - 10 - ref) if ref else 0.0   # alive() reports the exit up to 10 s late
    end_at = None
    drawn = [(at, p) for at, p in rolled if os.path.exists(p) and ref and at >= ref]
    if drawn:   # the last one the game drew before it was closed
        end_at = drawn[-1][0] - ref
        shutil.copy(drawn[-1][1], os.path.join(rdir, 'shots', 'end.png'))
    shutil.rmtree(roll, ignore_errors=True)
    txt.write(f'end {after:.0f}' + (f'   # end.png taken {end_at:.1f} s after the last press' if end_at else '')
              + '\n')
    txt.close()
    print(f'recorded {n} presses in {rdir}')


# ---- play ------------------------------------------------------------------------------------------------------


class Pad:
    """Presses through RECOMP_PAD_LIVE: appended, then once the game has taken it the file is blanked in place,
    since a relaunched copy reads it from the start and must not press it again."""

    def __init__(self, run, game):
        self.path, self.game = os.path.join(run, 'pad.txt'), game

    def press(self, button, hold):
        line = f'{button}:{hold}'
        try:   # from here on: the same press made earlier is in the log already
            pos = os.path.getsize(self.game.err_path)
        except OSError:
            pos = 0
        with open(self.path, 'ab') as f:
            f.write(line.encode() + b'\n')
        want = f'PAD: live "{line}"'.encode()
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                with open(self.game.err_path, 'rb') as f:
                    f.seek(pos)
                    if want in f.read():
                        break
            except OSError:
                pass
            time.sleep(0.01)
        else:
            print(f'    the game has not taken "{line}" in 5 s')
            return False
        size = os.path.getsize(self.path)
        with open(self.path, 'r+b') as f:
            f.write(b'\n' * size)
        return True


def play(root, cfg, name, args, extra):
    rdir = os.path.join(routes_dir(root, cfg), name)
    steps, end = read_route(rdir)
    fine_timer()
    run = new_run_dir(root, f'route-{name}')
    os.makedirs(os.path.join(run, 'shots'))
    copy_save(os.path.join(rdir, 'save'), os.path.join(run, 'save'))
    env = make_env(cfg, run, extra)
    if not args.sound:
        env['RECOMP_AUDIO_MUTE'] = '1'
    after = args.after if args.after is not None else (end if end is not None else 10)
    print(f'playing {cfg["game"]}/{name}: {len(steps)} presses, then {after:.0f} s'
          f'{f", waits x{args.stretch}" if args.stretch != 1 else ""}; run in {run}')
    game = Game(root, cfg, run, env, quiet=True)
    shots, pad = Shots(run), Pad(run, game)
    status, ref, k = 0, None, 0   # what the next wait counts from; the process starts used so far
    t_start = time.time()

    moved = [0.0]

    def wait_until(cond, limit):
        """Keeps the window away while waiting; 'exited' when the game exits, 'late' when limit (a time) passes."""
        while not cond():
            game.poll_log()
            if not args.show and time.time() - moved[0] >= 0.2:
                moved[0] = time.time()
                game.move_away()
            if not game.alive():
                return 'exited'
            if limit and time.time() >= limit:
                return 'late'
            time.sleep(0.005)
        return 'ok'

    try:
        for s in steps:
            need = k + s.relaunch + (1 if k == 0 else 0)   # the process this press is made in
            if need > k:
                got = wait_until(lambda: len(game.starts) >= need, time.time() + RELAUNCH_WAIT)
                if got != 'ok':
                    what = 'the game exited' if got == 'exited' else f'no new process in {RELAUNCH_WAIT} s'
                    print(f'  step {s.n}: {what} while waiting for {"its start" if need == 1 else "a relaunch"}')
                    status = 3 if got == 'exited' else 2
                    break
                ref, k = game.starts[need - 1], need
            at = ref + s.wait * args.stretch
            # the picture is asked for before the press: one asked for with it comes after the game reacted
            got = wait_until(lambda: time.time() >= at - PRE_SHOT, None)
            if got == 'ok':
                shots.take(os.path.join(run, 'shots', f'{s.n:03d}.png'))
                got = wait_until(lambda: time.time() >= at, None)
            if got != 'ok':
                print(f'  the game exited before step {s.n}')
                status = 3
                break
            late = time.time() - at
            pad.press(s.button, s.hold)   # as written: a hand-edited hold is meant
            ref = at   # the next wait counts from when this press was due, so lateness does not add up
            note = f'  # {s.note}' if s.note else ''
            print(f'  {s.n:3d} {time.time() - t_start:7.1f} s  {s.button} {s.hold} ms'
                  f'{f"  ({late * 1000:.0f} ms late)" if late > 0.05 else ""}{note}')
        if status == 0:
            print(f'pressed all {len(steps)} after {time.time() - t_start:.0f} s')
            t_end, end_png = time.time(), None
            end_at = end_shot_time(rdir)
            if end_at is not None:   # the route's end time is rounded: the picture still comes before it
                end_at = min(end_at, max(0.0, after - 0.5))
            every = args.every
            next_at = every
            while time.time() - t_end < after and (args.keep or game.alive()):
                game.poll_log()
                if not args.show:
                    game.move_away()
                if end_at is not None and end_png is None and time.time() - ref >= end_at:
                    end_png = os.path.join(run, 'shots', 'end.png')
                    shots.take(end_png)
                if every and time.time() - ref >= next_at:
                    # full size, named by the seconds after the last press was due, to compare runs picture by picture
                    shots.take(os.path.join(run, 'shots', f'after-{next_at:06.1f}.png'), full=True)
                    next_at += every
                time.sleep(0.05)
            if not game.alive():
                print('  the game exited after the route')
                status = 3
    finally:
        if args.keep and status == 0:
            print('the game keeps running')
        else:
            game.end()
    shots.finish()
    if status == 3:
        print('end of its log:\n' + game.tail())
    compare_end(rdir, run)
    if not any(f.endswith('.png') for f in os.listdir(os.path.join(run, 'shots'))):
        print('  no pictures: this exe predates RECOMP_NV2A_VK_SHOT, or drew nothing')
        return status
    rows =[[os.path.join(rdir, 'shots', f'{s.n:03d}.png'), os.path.join(run, 'shots', f'{s.n:03d}.png')]
            for s in steps]
    labels = [f'{s.n} {s.button}  {s.note}' for s in steps]
    if os.path.exists(os.path.join(rdir, 'shots', 'end.png')):
        rows.append([os.path.join(rdir, 'shots', 'end.png'), os.path.join(run, 'shots', 'end.png')])
        labels.append('end')
    if rows:
        sheet(os.path.join(run, 'sheet.png'), rows, labels)
        print(f'recorded (left) and this run (right), press by press: {os.path.join(run, "sheet.png")}')
    return status


def end_shot_time(rdir):
    """When the recording's end picture was taken, in seconds after the last press (from the end line)."""
    try:
        with open(os.path.join(rdir, 'route.txt')) as f:
            for line in f:
                if line.startswith('end ') and 'end.png taken' in line:
                    return float(line.split('end.png taken')[1].split()[0])
    except (OSError, ValueError, IndexError):
        pass
    return None


def compare_end(rdir, run):
    a, b = os.path.join(rdir, 'shots', 'end.png'), os.path.join(run, 'shots', 'end.png')
    if not (os.path.exists(a) and os.path.exists(b)):
        return
    try:
        d = unlike(a, b)
    except Exception as e:
        print(f'  the end pictures could not be compared: {e}')
        return
    if d > END_DIFFER:
        print(f'  warning: the end picture is unlike the recording\'s ({d:.0f} of 255 apart): see the sheet')
    else:
        print(f'  the end picture looks like the recording\'s ({d:.0f} of 255 apart)')


# ---- show, list --------------------------------------------------------------------------------------------------


def show(root, cfg, name):
    rdir = os.path.join(routes_dir(root, cfg), name)
    steps, end = read_route(rdir)
    for s in steps:
        print(f'  {s.n:3d} {"(relaunch) " * s.relaunch}wait {s.wait:6.2f} {s.button:7s} {s.hold:4d} ms'
              f'{"  # " + s.note if s.note else ""}')
    print(f'  end {end if end is not None else "-"} s')
    pics = [os.path.join(rdir, 'shots', f'{s.n:03d}.png') for s in steps] + [os.path.join(rdir, 'shots', 'end.png')]
    labels = [f'{s.n} {s.button}' for s in steps] + ['end']
    rows = [pics[i:i + 4] for i in range(0, len(pics), 4)]
    rlabels = [', '.join(labels[i:i + 4]) for i in range(0, len(labels), 4)]
    sheet(os.path.join(rdir, 'sheet.png'), rows, rlabels)
    print(f'pictures four across, in press order, the end last: {os.path.join(rdir, "sheet.png")}')


def list_routes(root, cfg):
    d = routes_dir(root, cfg)
    names = sorted(n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n))) if os.path.isdir(d) else []
    for n in names:
        try:
            steps, end = read_route(os.path.join(d, n))
            total = sum(s.wait for s in steps)
            print(f'  {n}: {len(steps)} presses over {total:.0f} s, end {end if end is not None else "-"} s')
        except SystemExit as e:
            print(f'  {n}: {e}')
    if not names:
        print(f'no routes in {d}')


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=['record', 'play', 'show', 'list'])
    ap.add_argument('name', nargs='?')
    ap.add_argument('vars', nargs='*', help='VAR=value set for the game')
    ap.add_argument('--from', dest='src', help='record: the save folder to start from')
    ap.add_argument('--mute', action='store_true', help='record: without sound')
    ap.add_argument('--stretch', type=float, default=1.0, help='play: multiply every wait by this')
    ap.add_argument('--after', type=float, help="play: seconds to run after the last press (default: the route's end)")
    ap.add_argument('--every', type=float, help='play: a full-size picture every this many seconds after the last '
                                                'press (shots/after-<s>.png), to compare runs')
    ap.add_argument('--keep', action='store_true', help='play: leave the game running after the route')
    ap.add_argument('--sound', action='store_true', help='play: not muted')
    ap.add_argument('--show', action='store_true', help='play: leave the window where it opens (still no focus)')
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

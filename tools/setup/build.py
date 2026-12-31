"""Builds a released game from its disc with the portable tools in source/tools.

    build.py --root <release folder> --game <its source/game>
             --work <root>/build [--disc <image or unpacked folder>]
             [--log <file that also gets everything printed>] [--progress <its part, up to 1>]

Checks the disc, unpacks it to game-data/, generates the C, compiles it to
bin/. Started from there, the game finds game-data/ and keeps its saves in
saves/ and its log in logs/ (src/xr_host.c). Each step is skipped when its
result is already there.
With --progress it prints lines for a game launcher (setup's --prepare).
The game repository describes itself in config/setup.json:

    name        shown to the user
    title       the name, without .exe, of the program players start: the XBE's
                title, which older versions named it after
    title_id    the XBE's, as the saves' folders are named: 4541005b. With it the
                release has a recomplauncher.json (tools/release.py)
    setup_exe   true if versions were published that had a setup.exe: a second
                zip is made for their updates (tools/release.py)
    id          GAME_ID in regen.sh; the exe is <id>.exe, and CMake's
                <ID>_GEN_DIR and <ID>_BIN_DIR say where the C and it go
    release     the release zip's name (tools/release.py)
    xbe_sha256  default.xbe's hash on the disc the port is made for
    disk_gb     free space a first setup needs, in whole GB
    textures    for a game with xr_textures() (cmake/recomp-game.cmake), what the
                launcher says of them: "mb" (millions of bytes) on the disk, "time" to make them, in
                that order
    reference   rough times on one PC, so a player knows what to expect: the
                PC, the total, and the longer steps (by
                a tool's name or a log's). Round them up.

The generate step runs the same commands as tools/regen.sh, which needs Bash
and Git: change both together. The disassembler and the translator are the
release's own programs in source/xbtools (tools/release.py builds them).
"""

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time


class Tee:
    """The console and setup's log, without the user's folder name in the log."""

    def __init__(self, console, log):
        self.console, self.log = console, log

    def write(self, text):
        self.console.write(text)
        home = os.environ.get("USERPROFILE")
        if home:      # in any case: paths can come as C:\users\<name>
            for name in (home, home.replace("\\", "/")):
                text = re.sub(re.escape(name), "%USERPROFILE%", text, flags=re.I)
            # CMake's object names: C_/Users/<name>/...
            text = re.sub(re.escape(home[2:].replace("\\", "/") + "/"), "/%USERPROFILE%/", text, flags=re.I)
        self.log.write(text)
        self.log.flush()
        return len(text)

    def flush(self):
        self.console.flush()


def fail(message):
    sys.stdout.flush()
    print(f"\nSetup stopped: {message}", file=sys.stderr)
    sys.exit(1)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


reference = {}      # config/setup.json's rough times, by the step's log name
show_progress = 0.0
# Where each step starts, for --progress: Burnout 3's times on a Core i7-4790.
STARTS = {"disc": 0.01, "unpack": 0.02, "xbe_parser": 0.18, "disasm": 0.19, "func_id": 0.25,
          "abi_analysis": 0.31, "recomp": 0.33, "effects": 0.50, "configure": 0.51, "compile": 0.54}


def progress(done, text):
    if show_progress:
        print(f"progress {done * show_progress:.3f} {text[:1].upper()}{text[1:]}", flush=True)


def duration(seconds):
    seconds = round(seconds)
    return f"{seconds // 60} min {seconds % 60:02} s" if seconds >= 60 else f"{seconds} s"


def announce(what, step):
    expected = reference.get(step)
    print(f"==> {what}" + (f" (about {expected})" if expected else ""), flush=True)
    progress(STARTS[step], what)


def what_failed(lines):
    """A failed step's errors with the lines after each, or else its last lines:
    other files' warnings can follow the error."""
    shown = []
    for i, line in enumerate(lines):
        if re.search(r"\berror:|^CMake Error|^Traceback", line):
            shown += [n for n in range(i, min(i + 4, len(lines))) if n not in shown]
    return [lines[n] for n in shown[:40]] + lines[-5 if shown else -25:]


def compiled(log):
    """How much of the build is done, 0 to 1, from Ninja's last [12/345] in its log."""
    with open(log, "rb") as f:
        f.seek(max(0, os.path.getsize(log) - 8192))
        counts = re.findall(rb"^\[(\d+)/(\d+)\]", f.read(), re.M)
    return int(counts[-1][0]) / int(counts[-1][1]) if counts else 0.0


def run(what, cmd, log, cwd=None):
    """Runs one step with its output in a log file; stops setup if it fails."""
    step = os.path.splitext(os.path.basename(log))[0]
    announce(what, step)
    start = time.monotonic()
    with open(log, "wb") as out:
        process = subprocess.Popen(cmd, cwd=cwd, stdout=out, stderr=subprocess.STDOUT)
        shown = 0.0
        while show_progress and step == "compile":
            try:
                process.wait(1)
                break
            except subprocess.TimeoutExpired:
                done = compiled(log)
                if done > shown:
                    shown = done
                    progress(STARTS[step] + (0.99 - STARTS[step]) * done, "compiling the game")
        code = process.wait()
    if code:
        with open(log, encoding="utf-8", errors="replace") as f:
            print("".join(what_failed(f.readlines())))
        fail(f"'{what}' failed (exit {code}). The whole log is {os.path.abspath(log)}")
    print(f"    took {duration(time.monotonic() - start)}", flush=True)


def read_marker(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def write_marker(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def check_xbe(xbe, game, picked=False):
    """picked: it is from the disc the player chose, not from game-data."""
    if sha256(xbe) != game["xbe_sha256"]:
        if picked and show_progress:        # the launcher asks for the disc again
            print(f"wrong-input game This is not the disc this port is made for: {game['name']}. "
                  "Another region or revision does not work.")
        fail(f"this is not the disc this port is made for: {game['name']}.\n"
             "Another game, region or revision has different code, so it cannot be built.")


def get_disc(args, game, logs):
    """game-data/, unpacked from an image or copied from a folder."""
    disc = os.path.join(args.root, "game-data")
    if os.path.isfile(os.path.join(disc, "default.xbe")):
        check_xbe(os.path.join(disc, "default.xbe"), game)
        print("==> the disc is already in game-data")
        return disc
    if os.path.lexists(disc):
        fail(f"{disc} has no default.xbe. Delete or rename that folder, then run setup again.")
    if not args.disc:
        fail("no disc given")
    part = disc + ".part"
    shutil.rmtree(part, ignore_errors=True)
    if os.path.isdir(args.disc):
        xbe = os.path.join(args.disc, "default.xbe")
        if not os.path.isfile(xbe):
            fail(f"{args.disc} has no default.xbe, so it is not an unpacked disc")
        check_xbe(xbe, game, picked=True)
        print("==> copying the disc", flush=True)
        progress(STARTS["unpack"], "copying the disc")
        shutil.copytree(args.disc, part)
    else:
        os.makedirs(part)
        xiso = [sys.executable, "-m", "tools.xiso"]
        # The executable first: a wrong disc is refused before gigabytes are copied.
        run("reading the disc image", xiso + ["get", args.disc, "default.xbe", "-o", part + os.sep],
            os.path.join(logs, "disc.log"), args.toolkit)
        check_xbe(os.path.join(part, "default.xbe"), game, picked=True)
        run("unpacking the disc", xiso + ["unpack", args.disc, "-o", part],
            os.path.join(logs, "unpack.log"), args.toolkit)
    os.rename(part, disc)
    return disc


def generate(args, game, disc, logs):
    """tools/regen.sh's pipeline, into build/gen."""
    root, work = args.game, args.work
    xbe = os.path.join(disc, "default.xbe")
    gen = os.path.join(work, "gen")
    manual = os.path.join(root, "src", "recomp", "recomp_manual.c")
    seeds = os.path.join(root, "config", "seed_functions.json")
    fx_list = os.path.join(root, "config", "apu_gp_fx.txt")

    made_from = "".join(f"{name} {value}\n" for name, value in [
        ("version", sha256(args.version)),
        ("xbe", sha256(xbe)),
        ("manual", sha256(manual)),
        ("seeds", sha256(seeds) if os.path.isfile(seeds) else "none"),
        ("effects", sha256(fx_list)),
        ("script", sha256(__file__))])
    marker = os.path.join(gen, ".setup-stamp")
    if read_marker(marker) == made_from:
        print("==> the game's code is already translated")
        return
    if os.path.isfile(marker):
        os.remove(marker)
    programs = os.path.abspath(os.path.join(root, "..", "xbtools"))
    for name in ("xbdisasm.exe", "xbabi_analysis.exe", "xbrecomp.exe"):
        if not os.path.isfile(os.path.join(programs, name)):
            fail(f"{os.path.join(programs, name)} is missing. An antivirus program may have removed it: "
                 "allow it there, unpack the zip over this folder again, then run setup again.")

    out = os.path.join(work, "analysis")
    os.makedirs(out, exist_ok=True)
    os.makedirs(gen, exist_ok=True)

    def o(*parts):
        return os.path.join(out, *parts)

    def tool(what, module, *arguments):
        run(what, [sys.executable, "-m", f"tools.{module}", xbe, *arguments],
            os.path.join(logs, f"{module}.log"), args.toolkit)

    def program(what, module, *arguments):
        run(what, [os.path.join(programs, f"xb{module}.exe"), xbe, *arguments],
            os.path.join(logs, f"{module}.log"), args.toolkit)

    tool("reading the game's executable", "xbe_parser", "--json", o("analysis.json"), "--quiet")
    program("disassembling", "disasm", "--analysis-json", o("analysis.json"),
            *(["--seed-functions", seeds] if os.path.isfile(seeds) else []),
            "-o", o("disasm"), "-v")
    tool("identifying library functions", "func_id",
         "--functions", o("disasm", "functions.json"), "--strings", o("disasm", "strings.json"),
         "--xrefs", o("disasm", "xrefs.json"), "-o", o("func_id"))
    program("finding calling conventions", "abi_analysis",
            "--functions", o("disasm", "functions.json"),
            "--identified", o("func_id", "identified_functions.json"), "--output-dir", o("abi"))
    program("translating to C", "recomp", "--all", "--split", "1000", "--split-functions", "1000",
            "--back-edge-yield", "--disasm-dir", o("disasm"), "--func-id-dir", o("func_id"),
            "--abi-dir", o("abi"), "--exclude-manual", manual, "--gen-dir", gen, "-o", o("recomp"))

    effects = []
    with open(fx_list, encoding="utf-8") as f:
        for line in f:
            name = line.split("#", 1)[0].strip()
            if name:
                effects.append(os.path.join(disc, *name.split("/")))
    fx_out = os.path.join(gen, "recomp_apu_gp_fx.c")
    if effects:
        run("translating the sound effects",
            [sys.executable, os.path.join(args.toolkit, "tools", "apu", "gp_fx_gen.py"),
             "-o", fx_out, *effects], os.path.join(logs, "effects.log"))
    elif os.path.isfile(fx_out):
        os.remove(fx_out)
    write_marker(marker, made_from)


def compile_jobs():
    """Two logical processors fewer than the PC has, so it stays usable while the
    game builds, and no more than one per GB of free memory."""
    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
            (n, ctypes.c_uint64) for n in ("total", "free", "total_page", "free_page",
                                           "total_virtual", "free_virtual", "extended")]
    s = Status()
    s.length = ctypes.sizeof(s)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
    return max(1, min((os.cpu_count() or 1) - 2, s.free >> 30))


def launcher_name(game):
    """The release folder's "<title>.exe": setup and the game window, which starts bin\\<id>.exe."""
    return game["title"] + ".exe"


def give_icon(args, game, disc):
    """The game's own icon, which is game data and so not in the release, into
    "<title>.exe". That runs this script: it is moved away, and the new one put there."""
    launcher = os.path.join(args.root, launcher_name(game))
    ico, new, old = (os.path.join(args.work, name) for name in ("title.ico", "with-icon.exe", "without-icon.exe"))
    xbe_icon = os.path.join(args.game, "common", "tools", "xbe_icon.py")
    if subprocess.run([sys.executable, "-I", xbe_icon, os.path.join(disc, "default.xbe"), ico]).returncode:
        return
    with open(os.path.join(args.game, "common", "src", "xr_launcher.manifest"), "rb") as f:
        manifest = f.read()
    with open(ico, "rb") as f:
        icon = f.read()
    group = icon[:6]                                    # as in the file, but an entry ends in an id, not a place
    resources = [(24, 1, manifest)]                     # RT_MANIFEST
    for i in range(struct.unpack_from("<H", icon, 4)[0]):
        size, at = struct.unpack_from("<II", icon, 6 + 16 * i + 8)
        resources.append((3, i + 1, icon[at:at + size]))            # RT_ICON
        group += icon[6 + 16 * i:6 + 16 * i + 12] + struct.pack("<H", i + 1)
    resources.append((14, 1, group))                    # RT_GROUP_ICON

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.BeginUpdateResourceW.restype = ctypes.c_void_p
    kernel32.UpdateResourceW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint16,
                                         ctypes.c_char_p, ctypes.c_uint32]
    kernel32.EndUpdateResourceW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    try:
        shutil.copyfile(launcher, new)
        update = kernel32.BeginUpdateResourceW(new, True)       # True: without those it has
        done = [kernel32.UpdateResourceW(update, kind, name, 0x409, data, len(data)) for kind, name, data in resources]
        if not kernel32.EndUpdateResourceW(update, not all(done)) or not all(done):
            raise ctypes.WinError(ctypes.get_last_error())
        if os.path.isfile(old):
            os.remove(old)
        os.rename(launcher, old)
        try:
            os.rename(new, launcher)
        except OSError:
            os.rename(old, launcher)
            raise
    except OSError as e:                                # it works as well without
        print(f"    {launcher_name(game)} keeps setup's icon: {e}")


def compile_game(args, game, logs):
    build = os.path.join(args.work, "cmake")
    source = os.path.abspath(os.path.join(args.game, ".."))
    tools = os.path.join(source, "tools")
    llvm = os.path.join(tools, "llvm-mingw", "bin")
    gid = game["id"].upper()

    # Another version starts afresh: a zip's files keep their old dates, which
    # Ninja would take for unchanged. So does a try after CMake failed, which
    # remembers half its settings: the game came out without optimization.
    marker = os.path.join(build, ".setup-version")
    version = sha256(args.version)
    if read_marker(marker) != version:
        shutil.rmtree(build, ignore_errors=True)
        os.makedirs(build, exist_ok=True)

    def define(name, value):
        return f"-D{name}=" + value.replace("\\", "/")

    cmake = os.path.join(tools, "cmake", "bin", "cmake.exe")
    triplet = os.path.join(llvm, "x86_64-w64-mingw32-")
    run("configuring", [
        cmake, "-S", args.game, "-B", build, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
        define("CMAKE_MAKE_PROGRAM", os.path.join(tools, "ninja", "ninja.exe")),
        define("CMAKE_C_COMPILER", triplet + "clang.exe"),
        define("CMAKE_CXX_COMPILER", triplet + "clang++.exe"),
        define("CMAKE_RC_COMPILER", triplet + "windres.exe"),
        define("Python3_EXECUTABLE", sys.executable),
        define("XBOXRECOMP_DIR", args.toolkit),
        define(f"{gid}_GEN_DIR", os.path.join(args.work, "gen")),
        define(f"{gid}_BIN_DIR", os.path.join(args.root, "bin")),
        define("XR_VULKAN_INCLUDE_DIR", os.path.join(source, "vulkan", "include")),
        define("XBOXRECOMP_IMGUI", os.path.join(source, "imgui")),
        define("XR_UPSCALE_NETWORK", os.path.join(source, "realesrgan", "upscale.bin")),
    ], os.path.join(logs, "configure.log"))
    write_marker(marker, version)
    jobs = compile_jobs()
    run(f"compiling, {jobs} files at a time",
        [cmake, "--build", build, "--parallel", str(jobs)], os.path.join(logs, "compile.log"))


def remove_old_sources(source):
    """Files of source/ the release does not have (its list, source/FILES): some
    launchers unpack a new version over the old one and leave them, and CMake
    compiles every file it finds."""
    listed = read_marker(os.path.join(source, "FILES"))
    if listed is None:
        return
    keep = {os.path.normcase(os.path.join(source, name)) for name in listed.splitlines()}
    for folder, folders, files in os.walk(source):
        folders[:] = [name for name in folders if name != "__pycache__"]
        for name in files:
            path = os.path.join(folder, name)
            if os.path.normcase(path) not in keep:
                print(f"    removing an older version's {os.path.relpath(path, source)}")
                os.remove(path)


def main():
    global show_progress
    parser = argparse.ArgumentParser()
    for name in ("root", "game", "work"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--disc")
    parser.add_argument("--log")
    parser.add_argument("--progress", type=float, default=0.0)
    args = parser.parse_args()
    show_progress = args.progress
    if args.log:
        log = open(args.log, "a", encoding="utf-8", newline="\n")
        sys.stdout, sys.stderr = Tee(sys.stdout, log), Tee(sys.stderr, log)
    args.toolkit = os.path.abspath(os.path.join(args.game, "..", "xboxrecomp"))
    args.version = os.path.join(args.root, "VERSION")
    with open(os.path.join(args.game, "config", "setup.json"), encoding="utf-8") as f:
        game = json.load(f)
    timed = game.get("reference")
    if timed:
        reference.update(timed["steps"])

    # Below-normal priority, inherited by every step: the PC stays usable.
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetPriorityClass(ctypes.c_void_p(kernel32.GetCurrentProcess()), 0x4000)

    logs = os.path.join(args.work, "logs")
    os.makedirs(logs, exist_ok=True)
    built = os.path.join(args.root, "bin", "VERSION")   # the version bin/ was built from
    if os.path.isfile(built):
        os.remove(built)
    remove_old_sources(os.path.abspath(os.path.join(args.game, "..")))
    disc = get_disc(args, game, logs)
    generate(args, game, disc, logs)
    compile_game(args, game, logs)

    gid = game["id"]
    if not os.path.isfile(os.path.join(args.root, "bin", gid + ".exe")):
        fail(f"the build finished without making bin\\{gid}.exe")
    if os.environ.get("SETUP_FROM_LINUX"):      # Steam there takes no icon out of an exe
        subprocess.run([sys.executable, os.path.join(args.game, "common", "tools", "xbe_icon.py"),
                        os.path.join(disc, "default.xbe"), os.path.join(args.root, "bin", "icon.png")])
    for folder in ("logs", "saves"):
        os.makedirs(os.path.join(args.root, folder), exist_ok=True)
    # Versions 0.1 and 0.2 wrote this to start the game, in a console window.
    old = os.path.join(args.root, gid + ".cmd")
    if os.path.isfile(old):
        os.remove(old)
    # A game launcher keeps track of the release's files: there it stays as it came.
    if not os.environ.get("RECOMPLAUNCHER"):
        give_icon(args, game, disc)
    shutil.copyfile(args.version, built)
    print(f"\n{game['name']} is ready. Start it with {launcher_name(game)} in this folder.\n"
          "The build folder is no longer needed: you can delete it.")


if __name__ == "__main__":
    main()

"""Builds a game from its disc with the portable tools setup.ps1 fetched.

    build.py --root <game repository> --disc <image or unpacked folder>
             --work <root>/build-portable --toolkit <xboxrecomp folder>

Checks the disc, unpacks it, generates the C, compiles it and writes Play.cmd.
Each step is skipped when its result is already there. The game repository
describes itself in config/setup.json:

    name        shown to the user
    id          the disc's folder name, GAME_ID in regen.sh
    exe         what the build makes, relative to the repository
    xbe_sha256  default.xbe's hash on the disc the port is made for

The generate step runs the same commands as tools/regen.sh, which needs Bash
and Git: change both together.
"""

import argparse
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time


def fail(message):
    sys.stdout.flush()
    print(f"\nSetup stopped: {message}", file=sys.stderr)
    sys.exit(1)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run(what, cmd, log, cwd=None):
    """Runs one step with its output in a log file; stops setup if it fails."""
    print(f"==> {what}", flush=True)
    start = time.monotonic()
    with open(log, "wb") as out:
        code = subprocess.run(cmd, cwd=cwd, stdout=out, stderr=subprocess.STDOUT).returncode
    if code:
        with open(log, encoding="utf-8", errors="replace") as f:
            print("".join(f.readlines()[-25:]))
        fail(f"'{what}' failed (exit {code}). The whole log is {log}")
    print(f"    {time.monotonic() - start:.0f} s", flush=True)


def read_marker(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def write_marker(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def check_xbe(xbe, game):
    if sha256(xbe) != game["xbe_sha256"]:
        fail(f"this is not the disc this port is made for: {game['name']}.\n"
             "Another game, region or revision has different code, so it cannot be built.")


def get_disc(args, game, logs):
    """The unpacked disc's folder, from an image or a folder."""
    if os.path.isdir(args.disc):
        xbe = os.path.join(args.disc, "default.xbe")
        if not os.path.isfile(xbe):
            fail(f"{args.disc} has no default.xbe, so it is not an unpacked disc")
        check_xbe(xbe, game)
        return args.disc

    disc = os.path.join(args.work, "disc")
    if os.path.isdir(disc):
        check_xbe(os.path.join(disc, "default.xbe"), game)
        print("==> the disc is already unpacked")
        return disc
    part = disc + ".part"
    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(part)
    xiso = [sys.executable, "-m", "tools.xiso"]
    # The executable first: a wrong disc is refused before gigabytes are copied.
    run("reading the disc image", xiso + ["get", args.disc, "default.xbe", "-o", part + os.sep],
        os.path.join(logs, "disc.log"), args.toolkit)
    check_xbe(os.path.join(part, "default.xbe"), game)
    run("unpacking the disc (a few GB)", xiso + ["unpack", args.disc, "-o", part],
        os.path.join(logs, "unpack.log"), args.toolkit)
    os.rename(part, disc)
    return disc


def generate(args, game, disc, logs):
    """tools/regen.sh's pipeline, into the folder the CMake project reads."""
    root, work = args.root, args.work
    xbe = os.path.join(disc, "default.xbe")
    gen = os.path.join(root, "src", "recomp", "gen")
    manual = os.path.join(root, "src", "recomp", "recomp_manual.c")
    seeds = os.path.join(root, "config", "seed_functions.json")
    fx_list = os.path.join(root, "config", "apu_gp_fx.txt")

    made_from = "".join(f"{name} {value}\n" for name, value in [
        ("toolkit", args.toolkit),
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
    # regen.sh's stamp no longer describes what is in the folder.
    if os.path.isfile(os.path.join(gen, ".regen-stamp")):
        os.remove(os.path.join(gen, ".regen-stamp"))

    out = os.path.join(work, "analysis")
    os.makedirs(out, exist_ok=True)
    os.makedirs(gen, exist_ok=True)

    def o(*parts):
        return os.path.join(out, *parts)

    def tool(what, module, *arguments):
        run(what, [sys.executable, "-m", f"tools.{module}", xbe, *arguments],
            os.path.join(logs, f"{module}.log"), args.toolkit)

    tool("reading the game's executable", "xbe_parser", "--json", o("analysis.json"), "--quiet")
    tool("disassembling", "disasm", "--analysis-json", o("analysis.json"),
         *(["--seed-functions", seeds] if os.path.isfile(seeds) else []),
         "-o", o("disasm"), "-v")
    tool("identifying library functions", "func_id",
         "--functions", o("disasm", "functions.json"), "--strings", o("disasm", "strings.json"),
         "--xrefs", o("disasm", "xrefs.json"), "-o", o("func_id"))
    tool("finding calling conventions", "abi_analysis",
         "--functions", o("disasm", "functions.json"),
         "--identified", o("func_id", "identified_functions.json"), "--output-dir", o("abi"))
    tool("translating to C", "recomp", "--all", "--split", "1000", "--split-functions", "1000",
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
    """One per core, but no more than one per GB of free memory."""
    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
            (n, ctypes.c_uint64) for n in ("total", "free", "total_page", "free_page",
                                           "total_virtual", "free_virtual", "extended")]
    s = Status()
    s.length = ctypes.sizeof(s)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
    return max(1, min(os.cpu_count() or 1, s.free >> 30))


def compile_game(args, game, disc, logs):
    tools = os.path.join(args.work, "tools")
    llvm = os.path.join(tools, "llvm-mingw", "bin")
    build = os.path.join(args.work, "build")

    # The CMake project finds the disc at <extracted>/<id>: a junction, which
    # needs no administrator and no second copy.
    extracted = os.path.join(args.work, "extracted")
    link = os.path.join(extracted, game["id"])
    os.makedirs(extracted, exist_ok=True)
    if os.path.lexists(link):
        os.rmdir(link)                      # the junction, never what it points at
    import _winapi
    _winapi.CreateJunction(disc, link)

    def define(name, value):
        return f"-D{name}=" + value.replace("\\", "/")

    cmake = os.path.join(tools, "cmake", "bin", "cmake.exe")
    triplet = os.path.join(llvm, "x86_64-w64-mingw32-")
    run("configuring", [
        cmake, "-S", args.root, "-B", build, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
        define("CMAKE_MAKE_PROGRAM", os.path.join(tools, "ninja", "ninja.exe")),
        define("CMAKE_C_COMPILER", triplet + "clang.exe"),
        define("CMAKE_CXX_COMPILER", triplet + "clang++.exe"),
        define("CMAKE_RC_COMPILER", triplet + "windres.exe"),
        define("Python3_EXECUTABLE", sys.executable),
        define("XBOXRECOMP_DIR", args.toolkit),
        define("XR_EXTRACTED_DIR", extracted),
        define("XR_VULKAN_INCLUDE_DIR", os.path.join(args.work, "deps", "vulkan", "include")),
        define("XBOXRECOMP_IMGUI", os.path.join(args.work, "deps", "imgui")),
    ], os.path.join(logs, "configure.log"))
    jobs = compile_jobs()
    run(f"compiling, {jobs} files at a time (several minutes on most PCs)",
        [cmake, "--build", build, "--parallel", str(jobs)], os.path.join(logs, "compile.log"))


def main():
    parser = argparse.ArgumentParser()
    for name in ("root", "disc", "work", "toolkit"):
        parser.add_argument(f"--{name}", required=True)
    args = parser.parse_args()
    with open(os.path.join(args.root, "config", "setup.json"), encoding="utf-8") as f:
        game = json.load(f)

    # Below-normal priority, inherited by every step: the PC stays usable.
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetPriorityClass(ctypes.c_void_p(kernel32.GetCurrentProcess()), 0x4000)

    logs = os.path.join(args.work, "logs")
    os.makedirs(logs, exist_ok=True)
    disc = get_disc(args, game, logs)
    generate(args, game, disc, logs)
    compile_game(args, game, disc, logs)

    exe = game["exe"].replace("/", "\\")
    if not os.path.isfile(os.path.join(args.root, exe)):
        fail(f"the build finished without making {exe}")
    play = os.path.join(args.root, "Play.cmd")
    with open(play, "w", encoding="ascii", newline="\r\n") as f:
        f.write(f'@echo off\ncd /d "%~dp0"\n"{exe}" > play-out.log 2> play.log\n')
    print(f"\n{game['name']} is ready. Start it with {play.replace(chr(47), chr(92))}")


if __name__ == "__main__":
    main()

"""Builds a game with the tools its releases use.

Run from the game repository's root:

    build.py                      configures build/ if needed, and builds
    build.py --target bo3         one target only
    build.py -DXR_ABI_CHECK=ON    sets a CMake option, and builds
    build.py --get-tools          downloads the compiler, CMake and Ninja

The tools are the ones a release is built with (setup/tools.json), unpacked in deps/
beside the game, and no others: what is tried here is built as players build
it. A build/ made with others is configured again. XBOXRECOMP_DIR says which
toolkit a new build/ uses (default ../xboxrecomp); an existing one keeps its own.

Every logical processor, at below-normal priority. Ends with the build's own
exit status.
"""

import argparse
import ctypes
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import release                                              # noqa: E402

DEPS = os.path.join("..", "deps")


def tools_json():
    with open(os.path.join(HERE, "setup", "tools.json"), encoding="utf-8") as f:
        return f.read()


def find(name, program):
    """A tool's program, in deps/."""
    tool = next(t for t in json.loads(tools_json())["tools"] if t["name"] == name)
    ours = os.path.join(release.tool_folder(tool, DEPS), program)
    if os.path.isfile(ours):
        return os.path.abspath(ours)
    sys.exit(f"build: no {name}: run this with --get-tools to download it into {os.path.abspath(DEPS)}")


def configure(options):
    llvm = os.path.dirname(find("llvm-mingw", "bin/x86_64-w64-mingw32-clang.exe"))
    triplet = os.path.join(llvm, "x86_64-w64-mingw32-")
    settings = {
        "CMAKE_BUILD_TYPE": "Release",
        "CMAKE_MAKE_PROGRAM": find("ninja", "ninja.exe"),
        "CMAKE_C_COMPILER": triplet + "clang.exe",
        "CMAKE_CXX_COMPILER": triplet + "clang++.exe",
        "CMAKE_RC_COMPILER": triplet + "windres.exe",
        "Python3_EXECUTABLE": sys.executable,
    }
    if os.environ.get("XBOXRECOMP_DIR"):
        settings["XBOXRECOMP_DIR"] = os.path.abspath(os.environ["XBOXRECOMP_DIR"])
    # Afresh: a folder configured for another generator or compiler starts again.
    return [find("cmake", "bin/cmake.exe"), "--fresh", "-S", ".", "-B", "build", "-G", "Ninja",
            *[f"-D{name}=" + value.replace("\\", "/") for name, value in settings.items()], *options]


def made_with(programs):
    """Whether build/ was configured by these: CMakeCache.txt's names, and paths."""
    with open(os.path.join("build", "CMakeCache.txt"), encoding="utf-8") as f:
        cache = dict(re.findall(r"^(\w+):\w+=(.*)$", f.read(), re.M))
    return all(os.path.normcase(os.path.normpath(cache.get(name, ""))) == os.path.normcase(path)
               for name, path in programs.items())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--get-tools", action="store_true")
    parser.add_argument("--target")
    parser.add_argument("-D", dest="options", action="append", default=[], metavar="NAME=VALUE")
    args = parser.parse_args()
    options = ["-D" + option for option in args.options]
    if not os.path.isfile("TOOLKIT_COMMIT"):
        sys.exit("build: run this from the root of a game repository")
    if args.get_tools:
        for tool in json.loads(tools_json())["tools"]:
            print(release.unpacked_tool(tools_json(), tool["name"], DEPS))
        return

    # Inherited by CMake, Ninja and the compiler.
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetPriorityClass(ctypes.c_void_p(kernel32.GetCurrentProcess()), 0x4000)

    cmake = find("cmake", "bin/cmake.exe")
    commands = []
    if not os.path.isfile(os.path.join("build", "build.ninja")):
        commands.append(configure(options))
    else:
        ninja = find("ninja", "ninja.exe")
        if not made_with({"CMAKE_COMMAND": cmake, "CMAKE_MAKE_PROGRAM": ninja}):
            options.append("-DCMAKE_MAKE_PROGRAM=" + ninja.replace("\\", "/"))
        if options:
            commands.append([cmake, "-S", ".", "-B", "build", *options])
    commands.append([cmake, "--build", "build", "--parallel", str(os.cpu_count()),
                     *(["--target", args.target] if args.target else [])])
    for command in commands:
        status = subprocess.run(command).returncode
        if status:
            sys.exit(status)


if __name__ == "__main__":
    main()

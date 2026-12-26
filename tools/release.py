"""Makes a game's release zip: all the source it is built from, at fixed versions.

Run from the game repository's root:

    release.py tag 0.1        tags what is checked out, in all three repositories
    release.py build 0.1      makes dist/<release>-0.1.zip from those tags
    release.py publish 0.1    pushes the tags and makes a draft GitHub release

The tags are v0.1 in the game, and <game repository>-v0.1 in xboxrecomp-common
(the submodule common/) and in the toolkit (XBOXRECOMP_DIR, or ../xboxrecomp),
at the commit TOOLKIT_COMMIT names.

build reads only the tags, never the files on disk, so the same tags always
give the same zip. The third-party files are in tools/setup/third-party.txt,
each with its hash. Only tracked files can get in: no game data. The programs
in it are compiled from the tags: setup.exe from tools/setup/setup.c with the
llvm-mingw that setup itself downloads (tools/setup/tools.json), kept unpacked
in dist/cache, and the disassembler and translator, source/xbtools/*.exe, from
the toolkit's tools/recomp_rs with cargo (needs Rust and Visual Studio's C++
tools; another Visual Studio version gives other bytes).

publish asks before it sends anything, refuses a version already published,
and leaves the release a draft: publishing that is done on GitHub.
"""

import argparse
import glob
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import shutil
import tarfile
import tempfile
import time
import urllib.request
import zipfile

COMMON = "common"
PROGRAMS = ("xbdisasm", "xbabi_analysis", "xbrecomp")       # of tools/recomp_rs


def fail(message):
    sys.exit(f"release: {message}")


def git(repo, *args, raw=False, ok=False):
    r = subprocess.run(["git", "-C", repo, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode:
        if ok:
            return None
        fail(f"git {' '.join(args)} in {repo}:\n{r.stderr.decode(errors='replace')}")
    return r.stdout if raw else r.stdout.decode().strip()


def commit_of(repo, name):
    return git(repo, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}", ok=True)


def slug(repo, remotes):
    """owner/name on GitHub, from the first of these remotes the repository has."""
    for remote in remotes:
        url = git(repo, "remote", "get-url", remote, ok=True)
        m = re.search(r"github\.com[/:]([^/]+/[^/]+?)(\.git)?$", url or "")
        if m:
            return remote, m.group(1)
    fail(f"{repo} has no GitHub remote")


class Release:
    def __init__(self, game, version):
        if not re.fullmatch(r"\d+\.\d+(\.\d+)?(-[a-z0-9.]+)?", version):
            fail(f"'{version}' is not a version like 0.1 or 0.1-test1")
        self.version = version
        game = os.path.abspath(game)
        if not os.path.isfile(os.path.join(game, "config", "setup.json")):
            fail("run this from the root of a game repository that has config/setup.json")
        toolkit = os.environ.get("XBOXRECOMP_DIR") or os.path.join(game, "..", "xboxrecomp")
        # folder in source/, repository, its remote and GitHub name, its tag
        _, name = slug(game, ["origin"])
        shared = f"{name.split('/')[1]}-v{version}"
        self.repos = {
            "game": (game, *slug(game, ["origin"]), f"v{version}"),
            "common": (os.path.join(game, COMMON), *slug(os.path.join(game, COMMON), ["origin"]), shared),
            "xboxrecomp": (os.path.abspath(toolkit), *slug(toolkit, ["fork", "origin"]), shared),
        }

    def wanted(self, game_commit):
        """The three commits that belong together, as the game's commit names them."""
        game = self.repos["game"][0]
        link = git(game, "ls-tree", game_commit, COMMON).split()
        if not link or link[1] != "commit":
            fail(f"{game_commit[:12]} has no {COMMON}/ submodule")
        return {"game": game_commit, "common": link[2],
                "xboxrecomp": git(game, "show", f"{game_commit}:TOOLKIT_COMMIT").split()[0]}

    def tagged(self):
        commits = {}
        for part, (repo, _, _, tag) in self.repos.items():
            commits[part] = commit_of(repo, f"refs/tags/{tag}")
            if not commits[part]:
                fail(f"{repo} has no tag {tag}: run 'release.py tag {self.version}' first")
        for part, commit in self.wanted(commits["game"]).items():
            if commits[part] != commit:
                fail(f"tag {self.repos[part][3]} is at {commits[part][:12]}, "
                     f"but the game's tag needs {commit[:12]}")
        return commits


def make_tags(release):
    game = release.repos["game"][0]
    for part in ("game", "common"):
        dirty = git(release.repos[part][0], "status", "--short")
        if dirty:
            fail(f"uncommitted changes in {release.repos[part][0]}:\n{dirty}")
    commits = release.wanted(commit_of(game, "HEAD"))
    for part, (repo, _, _, tag) in release.repos.items():
        if not commit_of(repo, commits[part]):
            fail(f"{repo} does not have commit {commits[part]}")
        if git(repo, "tag", "--list", tag):
            fail(f"{repo} already has tag {tag}")
    for part, (repo, _, _, tag) in release.repos.items():
        git(repo, "tag", "-a", tag, commits[part], "-m", tag)
        print(f"{tag:32} {commits[part][:12]}  {repo}")


def third_party(listing, cache):
    """source/ path -> bytes, each file checked against its git blob hash."""
    files = {}
    repo = commit = folder = None
    for line in listing.splitlines():
        words = line.split("#", 1)[0].split()
        if not words:
            continue
        if len(words) == 3:
            folder, repo, commit = words
            continue
        blob, path = words
        saved = os.path.join(cache, blob)
        if os.path.isfile(saved):
            with open(saved, "rb") as f:
                data = f.read()
        else:
            print(f"downloading {repo} {path}")
            with urllib.request.urlopen(f"https://raw.githubusercontent.com/{repo}/{commit}/{path}") as r:
                data = r.read()
        if hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != blob:
            fail(f"{repo} {path} is not the expected file")
        if not os.path.isfile(saved):
            os.makedirs(cache, exist_ok=True)
            with open(saved, "wb") as f:
                f.write(data)
        files[f"{folder}/{path}"] = data
    return files


def tool_folder(tool, cache):
    return os.path.join(cache, f"{tool['name']}-{tool['sha256'][:12]}")


def unpacked_tool(tools_json, name, cache):
    """A tool setup downloads, unpacked once into the cache."""
    tool = next(t for t in json.loads(tools_json)["tools"] if t["name"] == name)
    folder = tool_folder(tool, cache)
    if os.path.isdir(folder):
        return folder
    os.makedirs(cache, exist_ok=True)
    archive = os.path.join(cache, tool["file"])
    if not os.path.isfile(archive):
        print(f"downloading {tool['file']}")
        urllib.request.urlretrieve(tool["url"], archive + ".part")
        os.replace(archive + ".part", archive)
    with open(archive, "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != tool["sha256"]:
            os.remove(archive)
            fail(f"{tool['file']} is not the expected file: try again")
    print(f"unpacking {tool['file']}")
    part = folder + ".part"
    shutil.rmtree(part, ignore_errors=True)
    with zipfile.ZipFile(archive) as z:
        z.extractall(part)
    top = [os.path.join(part, name) for name in os.listdir(part)]
    shutil.move(top[0] if len(top) == 1 and os.path.isdir(top[0]) else part, folder)
    shutil.rmtree(part, ignore_errors=True)
    os.remove(archive)
    return folder


def build_setup(files, cache):
    """setup.exe from the tagged sources. No time stamps and no symbols: the
    same sources give the same bytes."""
    setup = f"source/game/{COMMON}/tools/setup/"
    tools = os.path.join(unpacked_tool(files[setup + "tools.json"], "llvm-mingw", cache), "bin", "x86_64-w64-mingw32-")
    names = sorted(n[len(setup):] for n in files if n.startswith(setup) and "/" not in n[len(setup):]
                   and n.endswith((".c", ".h", ".rc", ".ico", ".manifest")))
    with tempfile.TemporaryDirectory() as tmp:
        for name in names:
            with open(os.path.join(tmp, name), "wb") as f:
                f.write(files[setup + name])
        for cmd in ([tools + "windres.exe", "setup.rc", "-O", "coff", "-o", "setup.res.o"],
                    [tools + "clang.exe", "-O2", "-Wall", "-municode", "-mwindows", "-s",
                     "-Wl,--no-insert-timestamp", "-o", "setup.exe", *[n for n in names if n.endswith(".c")],
                     "setup.res.o", "-lcomctl32", "-lcomdlg32", "-lshell32", "-lole32", "-luuid",
                     "-lwinhttp", "-lbcrypt"]):
            r = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True)
            if r.returncode or r.stderr.strip():
                fail(f"building setup.exe, {os.path.basename(cmd[0])}:\n{r.stdout}{r.stderr}")
        with open(os.path.join(tmp, "setup.exe"), "rb") as f:
            return f.read()


# Real-ESRGAN's small network in its weak denoise version, for a game with xr_textures().
NETWORK = {"url": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-wdn-x4v3.pth",
           "sha256": "1641f8c4464b9f097c9fdda5589273713f67cf59f3d909e0bd688f0cee269dca"}


def build_network(files, cache):
    """upscale.bin from the network's own file, by the tagged toolkit's weights.py."""
    script = "source/xboxrecomp/tools/texture_upscale/weights.py"
    if script not in files:
        fail(f"the game has textures to make, but the tagged toolkit has no {script[len('source/xboxrecomp/'):]}")
    saved = os.path.join(cache, NETWORK["sha256"])
    if not os.path.isfile(saved):
        print(f"downloading {NETWORK['url'].rsplit('/', 1)[1]}")
        os.makedirs(cache, exist_ok=True)
        urllib.request.urlretrieve(NETWORK["url"], saved + ".part")
        os.replace(saved + ".part", saved)
    with open(saved, "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != NETWORK["sha256"]:
            f.close()
            os.remove(saved)
            fail(f"{NETWORK['url']} is not the expected file: try again")
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "weights.py"), "wb") as f:
            f.write(files[script])
        out = os.path.join(tmp, "upscale.bin")
        r = subprocess.run([sys.executable, "-I", os.path.join(tmp, "weights.py"), saved, out],
                           capture_output=True, text=True)
        if r.returncode:
            fail(f"weights.py:\n{r.stdout}{r.stderr}")
        with open(out, "rb") as f:
            return f.read()


def build_programs(files):
    """source/xbtools/: PROGRAMS from the tagged toolkit, and the licences of
    what is linked into them. The C library is linked in, so a player's PC needs
    nothing installed. No time stamp, symbols or folder names of this PC: the
    same sources give the same bytes."""
    toolkit = "source/xboxrecomp/"
    crate = "tools/recomp_rs/"
    if toolkit + crate + "Cargo.toml" not in files:
        fail(f"the tagged toolkit has no {crate}")
    if not shutil.which("cargo"):
        fail("cargo not found: install Rust (rustup)")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = os.path.realpath(tmp)
        for name, data in files.items():
            if name.startswith((toolkit + crate, toolkit + "tools/recomp/data/")):
                path = os.path.join(tmp, name[len(toolkit):])
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(data)
        folder = os.path.join(tmp, *crate.strip("/").split("/"))
        env = dict(os.environ, CARGO_TARGET_DIR=os.path.join(tmp, "target"))

        def tool(*cmd):
            r = subprocess.run(cmd, cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8")
            if r.returncode:
                fail(f"building tools/recomp_rs, {' '.join(cmd[:2])}:\n{r.stdout}{r.stderr}")
            return r.stdout

        rust = tool("rustc", "--print", "sysroot").strip()
        home = env.get("CARGO_HOME") or os.path.join(os.path.expanduser("~"), ".cargo")
        env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join([
            "-Ctarget-feature=+crt-static", "-Clink-arg=/Brepro", "-Cstrip=symbols",
            f"--remap-path-prefix={tmp}=xboxrecomp", f"--remap-path-prefix={home}=cargo",
            f"--remap-path-prefix={rust}=rust"])
        print("building", ", ".join(PROGRAMS))
        tool("cargo", "build", "--release", "--locked", "--quiet", *[a for p in PROGRAMS for a in ("--bin", p)])
        built = {}
        for name in PROGRAMS:
            with open(os.path.join(tmp, "target", "release", name + ".exe"), "rb") as f:
                exe = built[name + ".exe"] = f.read()
            for private in (os.path.expanduser("~"), tmp):
                for text in {private, private.replace("\\", "/")}:
                    if text.lower().encode() in exe.lower():
                        fail(f"{name}.exe has this PC's folder {text} in it")

        folders = {(p["name"], p["version"]): os.path.dirname(p["manifest_path"])
                   for p in json.loads(tool("cargo", "metadata", "--locked", "--format-version", "1"))["packages"]}
        for line in set(tool("cargo", "tree", "--locked", "-e", "normal", "--prefix", "none",
                             "--no-dedupe", "--format", "{p}").splitlines()):
            name, version = line.split()[:2]
            if name == "recomp_rs":
                continue
            source = folders[name, version[1:]]
            # Its own, and one folder down for a C library it brings (Capstone).
            found = [os.path.relpath(p, source) for pattern in ("*", "*/*")
                     for p in glob.glob(os.path.join(glob.escape(source), pattern))
                     if re.match(r"(licen[cs]e|copying|unlicense|notice)", os.path.basename(p), re.I)
                     and os.path.isfile(p)]
            if not found:
                fail(f"{name} {version} has no licence file")
            for path in found:
                with open(os.path.join(source, path), "rb") as f:
                    built[f"licenses/{name}-{version[1:]}/" + path.replace("\\", "/")] = f.read()
        with open(os.path.join(rust, "share", "doc", "rust", "COPYRIGHT-library.html"), "rb") as f:
            built["licenses/rust-standard-library.html"] = f.read()
    return {"source/xbtools/" + name: data for name, data in built.items()}


def make_zip(release):
    commits = release.tagged()
    files = {}
    for part, (repo, _, _, _) in release.repos.items():
        # As a checkout writes them: .gitattributes decides the line endings.
        tar = git(repo, "-c", "core.autocrlf=false", "archive", "--format=tar", commits[part], raw=True)
        top = "source/game/common/" if part == "common" else f"source/{part}/"
        with tarfile.open(fileobj=io.BytesIO(tar)) as t:
            for m in t:
                if m.isfile():
                    files[top + m.name] = t.extractfile(m).read()
                elif not m.isdir():
                    fail(f"{repo}: {m.name} is not a plain file")
    setup = "source/game/common/tools/setup/"
    for name in ("setup.c", "tools.json", "README.txt", "third-party.txt", "setup-linux.sh"):
        if setup + name not in files:
            fail(f"the tagged {COMMON}/ has no tools/setup/{name}")
    game = release.repos["game"][0]
    for name, data in third_party(files[setup + "third-party.txt"].decode(),
                                  os.path.join(game, "dist", "cache")).items():
        files["source/" + name] = data

    about = json.loads(files["source/game/config/setup.json"])
    if b"xr_textures(" in files.get("source/game/CMakeLists.txt", b""):
        files["source/realesrgan/upscale.bin"] = build_network(files, os.path.join(game, "dist", "cache"))
    else:
        files = {name: data for name, data in files.items() if not name.startswith("source/realesrgan/")}
    files["setup.exe"] = build_setup(files, os.path.join(game, "dist", "cache"))
    files.update(build_programs(files))
    readme = files[setup + "README.txt"].decode()
    readme = readme.replace("{textures}", "" if "source/realesrgan/upscale.bin" not in files else (
        "  Its Textures tab can draw the game's textures again, sharper, before you play\n"
        "  (experimental): it says how long that takes and how much disk space.\n"))
    for key, value in (("name", about["name"]), ("version", release.version), ("id", about["id"])):
        readme = readme.replace("{" + key + "}", value)
    files["README.txt"] = readme.replace("\r\n", "\n").replace("\n", "\r\n").encode()
    files["setup-linux.sh"] = files[setup + "setup-linux.sh"]
    files["VERSION"] = (f"{about['release']} {release.version}\n" + "".join(
        f"{release.repos[p][2]} {c}\n" for p, c in commits.items())).encode()

    # One date for every file: a day before the game's commit. A zip has no time
    # zone, and Ninja never finishes configuring with files from the future.
    when = time.gmtime(int(git(game, "log", "-1", "--format=%ct", commits["game"])) - 86400)[:6]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, when)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3      # Unix, or the modes are not looked at
            info.external_attr = (0o755 if name == "setup-linux.sh" else 0o644) << 16
            z.writestr(info, files[name], compresslevel=9)
    return about, f"{about['release']}-{release.version}.zip", out.getvalue(), files["VERSION"].decode()


def build(release):
    _, name, data, version = make_zip(release)
    dist = os.path.join(release.repos["game"][0], "dist")
    os.makedirs(dist, exist_ok=True)
    path = os.path.join(dist, name)
    with open(path, "wb") as f:
        f.write(data)
    print(f"{version}\n{path}\n{len(data) / 1e6:.1f} MB, SHA-256 {hashlib.sha256(data).hexdigest()}")


def publish(release):
    about, name, data, version = make_zip(release)
    path = os.path.join(release.repos["game"][0], "dist", name)
    try:
        with open(path, "rb") as f:
            same = f.read() == data
    except OSError:
        fail(f"there is no {path}: build and try it first")
    if not same:
        fail(f"{path} is not what the tags give: build and try it again")
    target, tag = release.repos["game"][2], release.repos["game"][3]
    seen = subprocess.run(["gh", "release", "view", tag, "--repo", target], capture_output=True, text=True)
    if seen.returncode == 0:
        fail(f"{target} already has a release {tag}")
    if "not found" not in seen.stderr:
        fail(f"cannot ask GitHub about {target}: {seen.stderr.strip()}")
    digest = hashlib.sha256(data).hexdigest()

    order = ("xboxrecomp", "common", "game")
    print(f"{version}\nThis sends, to GitHub:")
    for part in order:
        repo, remote, where, t = release.repos[part]
        print(f"  tag {t}, with the commits it needs, to {where}")
    print(f"  {name} ({len(data) / 1e6:.1f} MB), to a draft release {tag} of {target}\n"
          "No branch is pushed.")
    if input(f"Type {release.version} to send it: ").strip() != release.version:
        fail("nothing sent")
    for part in order:
        repo, remote, _, t = release.repos[part]
        # Not captured: the pre-push hook's answer must be seen.
        if subprocess.run(["git", "-C", repo, "push", remote, f"refs/tags/{t}"]).returncode:
            fail(f"could not push {t}; what came before it is already sent")
    notes = f"{about['name']}. Download {name}; its README.txt says how to install it.\n\nSHA-256: `{digest}`\n"
    if subprocess.run(["gh", "release", "create", tag, path, "--repo", target, "--verify-tag", "--draft",
                       "--title", f"{about['release']} {release.version}", "--notes", notes]).returncode:
        fail("the tags are pushed, but the release was not made")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("tag", "build", "publish"))
    parser.add_argument("version")
    args = parser.parse_args()
    {"tag": make_tags, "build": build, "publish": publish}[args.command](Release(".", args.version))


if __name__ == "__main__":
    main()

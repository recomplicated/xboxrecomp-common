# Repositories, pinning and builds

Part of the [recompilation playbook](README.md).

## Repositories and pinning

- Each game is its own repository with one submodule,
  `common` (this one). Commit inside the submodule first,
  then the new pointer in the game; push the submodule first.
- `TOOLKIT_COMMIT` pins the toolkit; `regen.sh` refuses another commit and
  CMake warns. Toolkit fixes go on the toolkit fork's `integration` branch:
  upstream `main` plus our commits, with `FORK.md` (each commit's status)
  always last; work in flight branches from `integration^`.
  `tools/fork/rebuild-integration.sh` rebases it after upstream merges.
  Order: commit the toolkit fix, write its hash to
  `TOOLKIT_COMMIT`, run `./regen.sh` (it stops at once unless the
  translator changed, see below), build, commit the game. Push the toolkit
  branch before the game commit that pins it, or a clone cannot find the
  pinned commit.
- Pin `integration^` (the last code commit), never the `FORK.md` commit.
  `FORK.md` is amended and replayed on top at every change, so its hash
  never lasts; the commits under it stay in the branch's history until an
  upstream rebuild (which tags the old tip). A `FORK.md` edit then needs
  no re-pin.
- Runtime definitions a toolkit library must also see (`RECOMP_ABI_CHECK`)
  go in `cmake/recomp-game.cmake` with `add_compile_definitions`, before
  `add_subdirectory`.
- Toolkit fixes are upstream candidates: keep them separate and general.
- Rewriting a repository's history changes every hash: update
  `TOOLKIT_COMMIT`, submodule pointers and hashes quoted in docs and
  messages in the same pass (`git filter-repo --replace-text
  --replace-message`).

## Disassembler and translator: Rust, with the Python as reference

- `regen.sh` runs the toolkit's Rust ports, `tools/recomp_rs`: `xbdisasm`,
  `xbabi_analysis` and `xbrecomp`. It builds them with cargo when they
  changed: install Rust (rustup). `TRANSLATOR=python` uses the Python,
  `tools/disasm`, `tools/abi_analysis` and `tools/recomp`; `func_id` and
  `xbe_parser` are Python only.
- The Python is the reference: upstream fixes land there. Port a chosen
  fix to the Rust file its README names, then check both agree:
  `python tools/fork/test-all.py recomp_rs` (the Python's tests and made-up
  XBEs, about a minute), and `TRANSLATOR=compare ./regen.sh` in each game,
  which runs both and stops when their output differs (minutes: the Python).
- A fix made in the Rust only is a fork of the tools: make it in the
  Python first.

## Building

From the game's root: `python common/tools/build.py`. It uses the compiler the
releases use (llvm-mingw, with Ninja), so what is tested and profiled is what
players run. `--target <game>` builds the game alone, `-DNAME=VALUE` sets a
CMake option, `--get-tools` downloads the tools into `../deps`.

- Symbols are in `bin/<game>.pdb` and `bin/<game>.map`. Crash reports,
  `tools/hostprof.py` and cdb read the PDB. The generated code has line tables
  only; hand-written code has types too.
- Speed measured on builds made before 2026-12-22 is MSVC's: measure both
  sides of a comparison again.
- Clang optimises on undefined behaviour MSVC let pass. A bug that came with
  this compiler is most likely such code of ours: read the warnings of the
  file first.
- Thread-local variables are `RECOMP_TLS` (`recomp_types.h`), never
  `__declspec(thread)`: this compiler ignores that with only the warning
  `unknown attribute 'thread' ignored`, and every thread shares the variable.
  Fable's page-fault depth and stack were shared so, and it ended in about one
  start in three with three copies running at once.
- The games' CMake files still build with MSVC (`-G "Visual Studio 17 2022"`,
  in another build folder), to tell whether a bug comes with the compiler.

## Build costs

| Change | Cost |
|---|---|
| the game's own sources (`main.c`) | build the game target only |
| `recomp_manual.c` (its `_gen` bodies) | `./regen.sh`, then build the game target |
| a compile definition | full rebuild |
| the toolkit runtime (`src/`, other tools) | rebuild, no regen |
| the toolkit's translator, or `recomp_types.h`, which each game has a copy of (`tools/translator-paths.txt`) | `./regen.sh`, then a rebuild |
| seeds, `not_function`, the XBE | `./regen.sh`: it redoes the disassembly itself |
| `TRANSLATOR_ARGS` (translator probes), or a file it names | `./regen.sh` with it set, then a rebuild |
| `config/apu_gp_fx.txt`, the toolkit's `tools/apu/` | `./regen.sh` (seconds: only the effects file), then build the game target |
| environment variables (`RECOMP_*`, `XR_*`) | none |

The generated C depends only on the translator, the XBE, the seeds,
`recomp_manual.c` and `regen.sh`. `regen.sh` records them in `src/recomp/gen/.regen-stamp`
and stops when they are unchanged, so running it after a toolkit pin
change costs seconds unless the translator moved. CMake warns only when
the stamp's translator differs from the toolkit it builds against.
`--disasm` forces every step. A regen names the stamp lines that differ
(`==> regen: translator a8261234 -> d922e6a7`). The translator's hash
covers its sources, comments and help text too, and a pin move that skips
`regen.sh` leaves the stamp behind: the next run, maybe pins later, pays
the backlog (2026-12-09: a help-text edit of 12-06 regenerated eight
games). Run it at every pin move.

Moving a build to another toolkit worktree changes every include path, so
Ninja recompiles all the generated C: a full build (each game's README
gives its build times). A toolkit fix tried in a game goes into the
worktree that game's `build/` already uses (`XBOXRECOMP_DIR` in
`build/CMakeCache.txt`): only the changed library recompiles and the exe
relinks. Never repoint an existing build
folder, and never make a side build folder, for a small fix. When that
worktree is shared and the other games must not move, say it will be a full
rebuild before starting one. A change to a toolkit header the generated C
includes recompiles everything wherever it is made.

Batch every change that needs a regen or a full rebuild into one cycle.
Run regens and full builds in the background. Both use every core at
below-normal priority, so the machine stays usable: `tools/regen.sh` lowers
itself and so does `tools/build.py` (each step inherits it). A bare
`cmake --build` or `ninja` does not.

- Never pipe a build through `grep` or `tail` and trust the exit code: a
  failed build can pass and the next run uses the old exe. After each
  build, check `bin/<game>.exe` is newer than `src/recomp/gen`.
- Titles that relaunch themselves keep the exe locked (the link fails:
  `failed to write output`, "permission denied") while the
  child runs. End it before building.
- One concern per commit, so a fix cherry-picks onto an upstream branch on
  its own. Comments say what and why in one to three lines; toolkit
  comments carry no game-specific details (addresses, figures).

## Releases

`tools/release.py`, from the game's root: `tag 0.1` (refuses uncommitted
changes), `build 0.1` (from the tags only, never the files on disk), then try
that zip, then `publish 0.1`, which asks before it sends and makes a draft.

- Try versions as `0.1-test1`: local tags in all three repositories, deleted
  afterwards. Never move a tag that was pushed.
- Unpack the zip to a fresh folder on another PC, best one without developer
  tools, and run setup from a disc image there.
- `tools/setup/build.py` repeats `tools/regen.sh`'s commands without Bash and
  Git: change both together.
- A release has one program, `<title>.exe`: setup until the game is built, then the
  window the game is started from. RecompLauncher asks for one program, and the
  build never makes another. `release.py` compiles it from the tagged
  `tools/setup/*.c` and `src/xr_launcher.c` with `tools.json`'s llvm-mingw, from
  `../deps` as `tools/build.py`. Its icon is the game's
  `config/icon.ico`, our own drawing (`config/icon.svg`, `tools/svg_icon.py`); the game's
  own exe and Steam's entry on Linux have the same one. `release.py` also makes the
  pictures for Steam's library from it (`tools/steam_art.py`), which `setup-linux.sh` adds.
  Setup and the launcher are one window (`tools/setup/window.c`): the same shape and the
  same header. It opens no larger than the free part of the screen and can be resized: a new
  control says what it does then (`follows()` in the launcher, `layout()` in setup). Try it
  under KDE too, where a control not repainted loses its border.
  The programs in `source/xbtools/` (the disassembler, the ABI analysis, the
  translator) are compiled there too, from the tagged toolkit with cargo,
  with their libraries' licences beside them.
  Look at its window in your own test runs by capturing it with
  `PrintWindow`, never a desktop screenshot. A window opened without focus
  can come out half drawn with `PW_RENDERFULLCONTENT` (flag 2) though it
  has painted; capture it with flag 0, which has it draw itself.
- Every game's icon is a knock-off of its title image: keep the one thing people
  remember (a colour, a shape, a pose), draw all else ourselves, and use the
  repository's pun where it gives the better joke. No traced lettering, no game title,
  no copied character, nothing of the title image in the file. Look at the title image
  with `tools/xbe_icon.py`, and check the drawing at 16 pixels on dark and light.
- The zip has the build tools too, `source/tools/`, trimmed by `KEEP` in
  `release.py` (user's call, 2026-12-31: setup downloads nothing). The trim is one for
  every game and by rule: all headers and libraries for 64-bit Windows stay. After a
  change of `KEEP` or of `tools.json`, build a game from the zip with no other
  compiler on the `PATH`, and compare its code with `tools/build.py`'s.
- For RecompLauncher and Quiver, a game's `config/setup.json` has `title_id`, and
  `release.py settings` writes `config/settings.txt` (`tag` refuses an old one). The
  zip then has a `recomplauncher.json`. Check that against their schema
  (github.com/elripalda/RecompLauncher, `docs/recomplauncher.schema.json`)
  after a change to it.
- Those launchers run `<title>.exe --prepare --game=<disc>`: no window, `progress`
  lines on stdout, `Already built` at once when `bin/VERSION` equals `VERSION`.
  Under them (`RECOMPLAUNCHER=1`) nothing of ours looks for updates.
- The mods of `config/mods.ini` are options there too, by themselves: Off or On, and a
  slider for each `value`, written to `[mods]` of `settings.ini`.
- `"textures"` in `config/setup.json` also gives them a tick, off at first
  (`prepare.options`): `--prepare --textures` makes the upscaled textures once the game
  is built. A failure there is told, but never fails the setup.
- The zip is `<release>-<version>-windows-x64.zip`. A game with versions out that had
  a `setup.exe` (up to Burnout 3's 0.4 and Burnout Revenge's 0.8) sets `setup_exe` in
  `config/setup.json`: their updates take only `<release>-<version>.zip`, and only
  with a `setup.exe` in it, so `release.py` makes that zip too. Both go in the release.
  Updates do not bring `setup-linux.sh`: the new version puts its own there when it
  first starts (`place_linux_script()`), also over Burnout Revenge's that starts `setup.exe`.
- Setup has to run under Proton too: no program of Windows' own in its steps
  (PowerShell, `curl.exe` and `tar.exe` are missing or stubs there).

## Huge functions run unoptimized (MSVC only)

MSVC skips optimizing any function past a size limit (warning C4883,
hidden by `/w` on the generated sources). The translator turns each guest
instruction into several C statements, so an engine's largest functions
(skinning, scene walks) compile literally: 50 to 90 times the guest size,
with a thread-local lookup and a stack spill at every register access.

- `regen.sh` avoids them: it passes the translator `--split-functions
  1000` (`SPLIT_FUNCTIONS`), which emits each function over 1,000 lines of
  C as chunks of about 500 that MSVC optimises quickly (the toolkit's
  `docs/technical/function-splitting.md`). The bullets below are for
  `SPLIT_FUNCTIONS=0`.
- `-DXR_OPTIMIZE_HUGE=ON` adds `/d2OptimizeHugeFunctions` to the sources
  passed to `xr_generated_sources()`. In Splinter Cell those functions
  shrank 4 to 5 times, the exe by a fifth and the worst frame at a test
  spot from 51 to 28 ms.
- It roughly triples a full build, so keep it off during bring-up and bug
  fixing; turn it on for release builds and performance work. Toggling it
  recompiles every generated file.
- To see which functions it affects, compile one generated file by hand
  with `/W1 /w14883` instead of `/w`.

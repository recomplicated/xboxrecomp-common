# xboxrecomp-common

Shared tooling for original Xbox games statically recompiled with
[xboxrecomp](https://github.com/sp00nznet/xboxrecomp): the regeneration
script, the common CMake setup, shared crash reporting and debug hooks, a
pre-push guard against leaking game data, analysis and debugging tools, and
a bring-up playbook.

Each game repository includes it as the submodule `common`.
The games draw with the toolkit's pushbuffer Vulkan renderer.

| Game repository | Game |
|---|---|
| [shrapnel-prison](https://github.com/rtaranu/shrapnel-prison) | Tom Clancy's Splinter Cell (Xbox) |
| [sink-or-swim](https://github.com/rtaranu/sink-or-swim) | Dead or Alive Xtreme Beach Volleyball (Xbox) |
| [heavy-metal-feet](https://github.com/rtaranu/heavy-metal-feet) | MechAssault (Xbox) |
| [combat-revolved](https://github.com/rtaranu/combat-revolved) | Halo: Combat Evolved (Xbox) |
| [first-degree-burns](https://github.com/rtaranu/first-degree-burns) | Burnout (Xbox) |
| [second-degree-burns](https://github.com/rtaranu/second-degree-burns) | Burnout 2: Point of Impact (Xbox) |
| [third-degree-burns](https://github.com/rtaranu/third-degree-burns) | Burnout 3: Takedown (Xbox) |
| [fourth-degree-burns](https://github.com/rtaranu/fourth-degree-burns) | Burnout Revenge (Xbox) |
| [fork-in-the-road](https://github.com/rtaranu/fork-in-the-road) | OutRun 2 (Xbox) |
| chicken-chaser (not on GitHub) | Fable (Xbox) |
| chicken-kicker (not on GitHub) | Fable: The Lost Chapters (Xbox) |

Only the Burnout repositories are public so far.

No game data is in this repository, and none of the tools ships any: they
read the user's own discs.

## Workspace layout

The scripts expect the game repository next to the toolkit and the
dependencies:

```
workspace/
  <game>/                      the game repository
    common/                    this repository (submodule)
  xboxrecomp/                  the toolkit, at the commit in <game>/TOOLKIT_COMMIT
  deps/vulkan/include/         Vulkan-Headers
  deps/imgui/                  Dear ImGui, for the renderer's menu and panel
  extracted/<game id>/         the unpacked disc: default.xbe and its data
```

## Setup for players

`tools/release.py` makes a game's release zip from tags in the game, this
repository and the toolkit (`tag`, `build`, then `publish`, which asks
first). In it, `<title>.exe`, built by `release.py`, is the one program
players start. Until the game is built it is setup (`tools/setup/setup.c`), a
window that shows what its steps print, and updates the folder to the game's latest GitHub release (`update.c`: the zip checked against GitHub's
SHA-256, the saves backed up first; `SETUP_LATEST_URL` points it at a test
server). The steps (`steps.c`) build the game on a PC with no developer tools,
under Proton too, where `setup-linux.sh` starts it and adds the game to Steam.
They need no internet and no program of Windows' own: the compiler, CMake and Ninja
(`tools/setup/tools.json`) are in the zip, trimmed to what a build needs (`KEEP`
in `release.py`). `tools/setup/build.py` checks the disc, unpacks it to `game-data/`, and
generates and compiles the code. A game needs a `config/setup.json` (its
fields are in `build.py`), `<ID>_GEN_DIR` and `<ID>_BIN_DIR` in its CMake
project, and `<ID>_SAVE_DIR` and `xr_installed()` in its `main.c`.

From then on it is the game's window (`src/xr_launcher.c`): a window with Play, the renderer's Basic settings, keyboard, sound and
rumble switches, the saves and help. It asks the game for its settings
(`bin\<id>.exe --settings`, answered in `xr_log_open()` from the toolkit's
`nv2a_vk_settings_describe()`), and writes them and the switches to
`bin\settings.ini`, which the game reads itself (the toolkit's
`platform/xr_settings.h`), as its menu does. Its Update button, and Repair or update under Help, open setup
again (`--setup`). With arguments it starts the game at once (`--play`:
none).

## Using it in a game

1. Add the submodule: `git submodule add <url> common`.
2. A one-line `regen.sh` at the game's root:
   ```bash
   #!/usr/bin/env bash
   here="$(cd "$(dirname "$0")" && pwd)"
   GAME_ID=<game id> exec "$here/common/tools/regen.sh" "$here" "$@"
   ```
   The game also holds `TOOLKIT_COMMIT` (the pinned toolkit commit),
   `config/apu_gp_fx.txt` (required: the disc's DirectSound effects images,
   one path per line; a game with none says so in a `#` comment),
   `config/seed_functions.json` (optional) and
   `src/recomp/recomp_manual.c` (hand-written replacements).
3. In `CMakeLists.txt`, after `project()`:
   ```cmake
   include(common/cmake/recomp-game.cmake)
   ```
   then add the executable from the generated C in `src/recomp/gen`, the
   game's own sources and `XR_DEBUG_SOURCES`; include
   `XR_DEBUG_INCLUDE_DIR`; pass the generated sources to
   `xr_generated_sources()`.
4. In `main()`, call `xr_debug_init()` first and `xr_debug_start()` just
   before the XBE entry point (see Debugging below).
5. Install `tools/pre-push-check.sh` as the pre-push hook (its header has
   the command).

### regen.sh

`tools/regen.sh <game repository> [--disasm]` runs the toolkit's pipeline
(XBE parser, disassembler, library identification, ABI analysis,
translator). Output: `build/xr` (analysis) and `src/recomp/gen` (generated
C), both ignored by git. It refuses to run when the toolkit is not at
`TOOLKIT_COMMIT`.

It regenerates only when needed. Each run records what the generated C was
made from in `src/recomp/gen/.regen-stamp`:
- the toolkit's translator, as git trees of the paths in
  `tools/translator-paths.txt`
- the XBE, the seeds and `recomp_manual.c`
- `SPLIT_FUNCTIONS` and `BACK_EDGE_YIELD`
- `regen.sh` itself

With the same inputs it says so and stops. A toolkit change outside the
translator (the runtime) needs a rebuild only. The disassembly is redone on
its own when the translator, the XBE or the seeds changed; `--disasm`
forces every step. An uncommitted change in the translator paths always
regenerates.

| Variable | Default |
|---|---|
| `GAME_ID` | required: the folder under `EXTRACTED_DIR` |
| `EXTRACTED_DIR` | `<game>/../extracted` |
| `XBOXRECOMP_DIR` | `<game>/../xboxrecomp` |
| `XR_OUT` | `<game>/build/xr` |
| `GEN_DIR` | `<game>/src/recomp/gen` |
| `PYTHON` | `py -3` |
| `SPLIT_FUNCTIONS` | `1000`: the translator's `--split-functions`; `0` leaves functions whole |
| `BACK_EDGE_YIELD` | `1`: a yield point at every loop back edge; `0` leaves them out |
| `ALLOW_TOOLKIT_MISMATCH` | `1` runs with a different toolkit commit |

### recomp-game.cmake

| Cache variable | Default | |
|---|---|---|
| `XBOXRECOMP_DIR` | `<game>/../xboxrecomp` | the toolkit |
| `XR_EXTRACTED_DIR` | `<game>/../extracted` | unpacked discs |
| `XR_VULKAN_INCLUDE_DIR` | `<game>/../deps/vulkan/include` | Vulkan headers |
| `XBOXRECOMP_IMGUI` | `<game>/../deps/imgui` | Dear ImGui |
| `XR_COMPILE_JOBS` | every logical core (not a cache setting) | MSVC only: `/MP` jobs for the generated sources |
| `XR_ABI_CHECK` | `OFF` | report lifted functions that break the calling convention |
| `XR_OPTIMIZE_HUGE` | `OFF` | optimize the generated code's huge functions too (MSVC; about 3x the build time) |

`xr_generated_sources(<files>)` gives the generated sources their compile
options: no warnings, and `/d2OptimizeHugeFunctions` with
`XR_OPTIMIZE_HUGE`.

## Debugging

`src/xr_debug.c`, compiled into each game, installs an exception handler
that routes trapped hardware registers to the toolkit's models and turns
any other access violation into a crash report: the faulting generated
function, the guest registers and the guest stack. Hooks, by environment
variable (addresses in hex):

| Variable | Does |
|---|---|
| `XR_PEEK=va[,*va...]` | at a crash, dump 64 bytes at each address (`*` dereferences once) |
| `XR_PEEK_AT=N` | also dump them N seconds in |
| `XR_WATCH=va[,va...]` | hardware write watchpoints on every thread (up to 4): time, thread, value, writer, guest stack |
| `XR_POLL=va[,va...]` | print each change of these dwords, whichever thread writes them |
| `XR_SAMPLE=N` | N seconds in, sample the guest thread and print its hottest generated functions |
| `XR_SHOTS=N` | save the software GPU's frame every N seconds to `runs/shots` |

## Tools

Python 3; the XBE tools need the toolkit's `analysis.json`
(`build/xr/analysis.json` after a regen). Run tools that read game files
with `python -I`.

| Tool | Does |
|---|---|
| `tools/regen.sh` | XBE to generated C (above). |
| `tools/build.py` | Configures and builds a game with the compiler of its releases, llvm-mingw, at below-normal priority. `--get-tools` downloads it, CMake and Ninja into `../deps`. |
| `tools/translator-paths.txt` | The toolkit paths the generated C depends on; `regen.sh` and CMake read it. |
| `tools/pre-push-check.sh` | Pre-push hook: refuses disc images, executables, asset formats, generated C, runtime folders and files over 1 MB. |
| `tools/missing_functions.py <xbe> <analysis> <functions.json> <recomp_dispatch.c>` | What the game can call that the regen gave no function: exception handlers, table entries, stored addresses. `regen.sh` runs it; `--seeds <file> --write` adds the clear ones to the seeds. |
| `tools/cxx_eh.py <xbe> <analysis> [functions.json]` | MSVC C++ exception tables; flags handlers that need seeds. |
| `tools/xbefind.py <xbe> <analysis> <text>...` | Where a string is (UTF-16LE and ASCII), as virtual addresses. |
| `tools/xbewstr.py <xbe> <analysis> [-a] <va>...` | The string at a virtual address. |
| `tools/hostprof.py --name <game>.exe` | Attach to a running game and sample it: frame times, and per thread where the time goes. |
| `tools/routes/route.py` | Record a path through a game's menus from a real pad (or a timeline), replay it by screen: each press waits for the screen it was made on. The game repository's `config/route.cfg` says how to run it; routes stay outside every repository. `skills/game-routes` is the Claude Code skill for it (`tools/routes/install-skill.sh`). |
| `tools/ue2/` | Unreal Engine 2: decompress `.lin` files (`unlin.py`), read package tables (`upk.py`), disassemble UnrealScript (`udis.py`), find per-frame steps in script (`frscan.py`). |

## Tests

`python -m unittest discover -s tests` runs the tools against synthetic
data (no game files needed) and the pre-push hook against a scratch
repository.

## Documentation

[`docs/playbook/`](docs/playbook/README.md): how to bring up a title, the
build and run loop, and debugging methods that worked, one file per topic
with a symptom index on the first page.

## License

GPL-3.0 (`LICENSE`).

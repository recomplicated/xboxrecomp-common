# Static Cling

Shared tooling for original Xbox games statically recompiled with
[xboxrecomp](https://github.com/sp00nznet/xboxrecomp): the regeneration
script, the common CMake setup, a pre-push guard against leaking game data,
analysis and debugging tools, and a bring-up playbook.

Each game repository includes it as the submodule `common/static-cling`,
next to the Vulkan renderer
([xbox-d3d-vulkan](https://github.com/rtaranu/xbox-d3d-vulkan)) at
`common/d3d`.

| Game repository | Game |
|---|---|
| [shrapnel-prison](https://github.com/rtaranu/shrapnel-prison) | Tom Clancy's Splinter Cell (Xbox) |

No game data is in this repository, and none of the tools ships any: they
read the user's own discs.

## Workspace layout

The scripts expect the game repository next to the toolkit and the
dependencies:

```
workspace/
  <game>/                      the game repository
    common/d3d/                the renderer (submodule)
    common/static-cling/       this repository (submodule)
  xboxrecomp/                  the toolkit, at the commit in <game>/TOOLKIT_COMMIT
  deps/vulkan/include/         Vulkan-Headers
  deps/glslang-msvc/           glslang, built by common/d3d/tools/build-glslang.ps1
  deps/XbSymbolDatabase/       XDK signature tables (Cxbx-Reloaded), read as data
  extracted/<game id>/         the unpacked disc: default.xbe and its data
```

## Using it in a game

1. Add the submodules: `git submodule add <url> common/static-cling`, and
   the renderer at `common/d3d`.
2. A one-line `regen.sh` at the game's root:
   ```bash
   #!/usr/bin/env bash
   here="$(cd "$(dirname "$0")" && pwd)"
   GAME_ID=<game id> exec "$here/common/static-cling/tools/regen.sh" "$here" "$@"
   ```
   The game also holds `TOOLKIT_COMMIT` (the pinned toolkit commit),
   `config/seed_functions.json` (optional) and
   `src/recomp/recomp_manual.c` (hand-written replacements).
3. In `CMakeLists.txt`, after `project()`:
   ```cmake
   include(common/static-cling/cmake/recomp-game.cmake)
   ```
   then add the executable from the generated C in `src/recomp/gen`, the
   game's own sources and `XR_D3D_SOURCES`, with `XR_D3D_INCLUDES`, and link
   `XR_GLSLANG_LIBS` from `XR_GLSLANG_DIR/lib`.
4. Install `tools/pre-push-check.sh` as the pre-push hook (its header has
   the command).

### regen.sh

`tools/regen.sh <game repository> [--disasm]` runs the toolkit's pipeline
(XBE parser, disassembler, library identification, ABI analysis,
translator), then names the XDK Direct3D functions and hooks the renderer
in. Output: `build/xr` (analysis) and `src/recomp/gen` (generated C), both
ignored by git. `--disasm` redoes the disassembly, needed after a seed
change. It refuses to run when the toolkit is not at `TOOLKIT_COMMIT`.

| Variable | Default |
|---|---|
| `GAME_ID` | required: the folder under `EXTRACTED_DIR` |
| `EXTRACTED_DIR` | `<game>/../extracted` |
| `XBOXRECOMP_DIR` | `<game>/../xboxrecomp` |
| `XBSYMDB_DIR` | `<game>/../deps/XbSymbolDatabase` |
| `XR_OUT` | `<game>/build/xr` |
| `GEN_DIR` | `<game>/src/recomp/gen` |
| `PYTHON` | `py -3` |
| `ALLOW_TOOLKIT_MISMATCH` | `1` runs with a different toolkit commit |

### recomp-game.cmake

| Cache variable | Default | |
|---|---|---|
| `XBOXRECOMP_DIR` | `<game>/../xboxrecomp` | the toolkit |
| `XR_EXTRACTED_DIR` | `<game>/../extracted` | unpacked discs |
| `XR_VULKAN_INCLUDE_DIR` | `<game>/../deps/vulkan/include` | Vulkan headers |
| `XR_GLSLANG_DIR` | `<game>/../deps/glslang-msvc` | glslang install prefix |
| `XR_COMPILE_JOBS` | half the logical cores | `/MP` jobs for the generated sources |
| `XR_ABI_CHECK` | `OFF` | report lifted functions that break the calling convention |

## Tools

Python 3; the XBE tools need the toolkit's `analysis.json`
(`build/xr/analysis.json` after a regen). Run tools that read game files
with `python -I`.

| Tool | Does |
|---|---|
| `tools/regen.sh` | XBE to generated C (above). |
| `tools/pre-push-check.sh` | Pre-push hook: refuses disc images, executables, asset formats, generated C, runtime folders and files over 1 MB. |
| `tools/missed_prologues.py <xbe> <analysis> <functions.json>` | Function starts the disassembler missed: addresses something points to that begin with a frame prologue. |
| `tools/cxx_eh.py <xbe> <analysis> [functions.json]` | MSVC C++ exception tables; flags handlers that need seeds. |
| `tools/xbefind.py <xbe> <analysis> <text>...` | Where a string is (UTF-16LE and ASCII), as virtual addresses. |
| `tools/xbewstr.py <xbe> <analysis> [-a] <va>...` | The string at a virtual address. |
| `tools/hostprof.py --name <game>.exe` | Attach to a running game and sample it: frame times, and per thread where the time goes. |
| `tools/ue2/` | Unreal Engine 2: decompress `.lin` files (`unlin.py`), read package tables (`upk.py`), disassemble UnrealScript (`udis.py`), find per-frame steps in script (`frscan.py`). |

## Documentation

[`docs/recomp-playbook.md`](docs/recomp-playbook.md): how to bring up a
title, the build and run loop, and debugging methods that worked.

## License

GPL-3.0 (`LICENSE`).

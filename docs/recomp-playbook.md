# Recompilation playbook

How to bring up an original Xbox title with xboxrecomp and this repository,
and debugging methods that have worked. Entries are short and imperative;
add one when a mistake costs time. Examples come from Splinter Cell
(Shrapnel Prison, the first game built on this) and Burnout 3.

Paths: `tools/` and `cmake/` are this repository's; `src/`, `config/`,
`build/` and `bin/` are the game repository's.

## Project rules

- Never distribute game data: no disc images, XBEs, extracted files,
  generated C, decompressed archives, saves, captured frames or dumps in
  git, uploads or releases. Unpack discs outside every repository
  (`../extracted/<game id>`). Check `git status --short` path by path
  before each commit; the pre-push hook is the last line of defence.
- Never use leaked XDK SDKs. To learn what the runtime sends the hardware,
  read its code in the game's own disassembly.
- The toolkit, the renderer and this repository stay game-neutral: no title
  addresses, paths or sizes. Find library tables by signature or contents
  at regen time (into the game's generated header). A rule seen in one game
  needs a hardware reference (xemu) or a second game before it is written
  as general. Game-specific code lives in the game's repository.
- Licences: the toolkit is MIT, so toolkit patches stay small and free of
  GPL code. Games, the renderer and this repository are GPL-3.0 and may
  borrow from GPL ports; keep each borrowed file's copyright header and note
  its source.

## Repositories and pinning

- Each game is its own repository with two submodules: `common/d3d` (the
  renderer) and `common/static-cling` (this one). Commit inside a
  submodule first, then the new pointer in the game; push the submodule
  first.
- `TOOLKIT_COMMIT` pins the toolkit; `regen.sh` refuses another commit and
  CMake warns. Toolkit fixes go on a branch of a toolkit fork, based on the
  pinned release. Order: commit the toolkit fix, write its hash to
  `TOOLKIT_COMMIT`, regenerate and build, commit the game. Push the toolkit
  branch before the game commit that pins it, or a clone cannot find the
  pinned commit.
- Runtime definitions a toolkit library must also see (`RECOMP_ABI_CHECK`)
  go in `cmake/recomp-game.cmake` with `add_compile_definitions`, before
  `add_subdirectory`.
- Toolkit fixes are upstream candidates: keep them separate and general.
- Rewriting a repository's history changes every hash: update
  `TOOLKIT_COMMIT`, submodule pointers and hashes quoted in docs and
  messages in the same pass (`git filter-repo --replace-text
  --replace-message`).

## Build costs

| Change | Cost |
|---|---|
| the game's own sources (`main.c`, `recomp_manual.c`) | build the game target only, about a minute |
| a compile definition, the toolkit runtime | full rebuild |
| seeds, `not_function`, the disassembler | `regen.sh --disasm` (minutes), then a full rebuild |
| environment variables (`RECOMP_*`, `XD3D_*`, `XR_*`) | none |

Batch every change that needs a regen or a full rebuild into one cycle.
Run regens and full builds in the background; `--parallel 2` keeps the
machine usable.

- Never pipe a build through `grep` or `tail` and trust the exit code: a
  failed build can pass and the next run uses the old exe. After each
  build, check `bin/<game>.exe` is newer than `src/recomp/gen`.
- Titles that relaunch themselves keep the exe locked (LNK1104) while the
  child runs. End it before building.

### Huge functions run unoptimized

MSVC skips optimizing any function past a size limit (warning C4883,
hidden by `/w` on the generated sources). The translator turns each guest
instruction into several C statements, so an engine's largest functions
(skinning, scene walks) compile literally: 50 to 90 times the guest size,
with a thread-local lookup and a stack spill at every register access.

- `-DXR_OPTIMIZE_HUGE=ON` adds `/d2OptimizeHugeFunctions` to the sources
  passed to `xr_generated_sources()`. In Splinter Cell those functions
  shrank 4 to 5 times, the exe by a fifth and the worst frame at a test
  spot from 51 to 28 ms.
- It roughly triples a full build, so keep it off during bring-up and bug
  fixing; turn it on for release builds and performance work. Toggling it
  recompiles every generated file.
- To see which functions it affects, compile one generated file by hand
  with `/W1 /w14883` instead of `/w`.

## New title checklist

1. `python -m tools.xbe_parser` (toolkit): note the XDK build, entry point,
   sections and libraries.
2. `tools.kernel_audit.coverage <analysis.json>` and
   `tools.kernel_audit.gen_ordinal_remap`: kernel gaps and the ordinal
   remap.
3. Start the repository from an existing game's layout (Shrapnel Prison):
   `regen.sh` with the new `GAME_ID`, `CMakeLists.txt`, the two
   submodules, seeds in `config/seed_functions.json`.
4. Build `XR_DEBUG_SOURCES` in from day one: call `xr_debug_init()` at
   the top of `main()` and `xr_debug_start()` just before the entry point.
   That gives the crash report (generated function, guest registers, guest
   stack) and the `XR_*` hooks below; `src/xr_debug.h` lists them.
5. Defaults in `main.c`:
   - `RECOMP_CONTIG_AVOID_IMAGE=1`.
   - `RECOMP_ETH_LINK=0`: no network link. With one, the network stack
     starts at boot (Burnout 3's DHCP held its loading screen 10 s).
   - The keyboard pad stays off (`RECOMP_KEYBOARD=1` turns it on).
6. Register D3D's fence: `xbox_Nv2aMirrorFence(g_pDevice_va, put_off,
   get_ptr_off)`. Find it in the D3D section: the function that loads
   `[g_pDevice]` and spins comparing `[[dev+get_ptr]]` with `[dev+put]`.
   XDK 4928 (Splinter Cell): `0x001FD160, 0x30, 0x34`; XDK 5849 (Burnout
   3): offsets `0x2C, 0x30`. Mirror only with `RECOMP_PB_EXEC=0`. With the
   software GPU on, hand the fence word (`[[g_pDevice]+get_ptr]`, once the
   device exists) to `nv2a_pb_set_semaphore_target`: the instant mirror
   lets the CPU race the GPU (flashing, partial frames). Also hand
   `nv2a_pb_set_wake_event` the KEVENT D3D's far fence wait sleeps on
   (`D3D_BlockOnTime`, once the GPU is 0x2000 or more behind: it patches
   software method 5 into the pushbuffer and waits on the miniport's
   event at miniport + 0x1A4). Without it that wait never ends: a hang
   under load. MechAssault (XDK 5849): device + 0x2564.
7. Call `nv2a_hook_init(offset)` and route faults at
   0xFD000000-0xFDFFFFFF to `nv2a_hook_handle_mmio` in the exception
   handler: the video overlay (PVIDEO) needs it.
8. Configure the first build with `-DXR_ABI_CHECK=ON`. It catches truncated
   functions and clobbered registers; turning it on later costs a full
   rebuild.
9. After the first regen, grep `build/xr/recomp.log` for `UNIMPL` and
   `unresolved`, run `tools/missed_prologues.py` and seed every hit.
10. Build and run.

## Running

- Headless boot trace: `RECOMP_PB_EXEC=0 bin/<game>.exe --headless
  --seconds 60 > runs/rN-stdout.log 2> runs/rN-stderr.log`. Number runs;
  never overwrite one. `RECOMP_PB_EXEC=0` skips the software GPU; leave it
  out when testing rendering.
- `RECOMP_WATCHDOG_SECS=N` ends the run at N seconds whatever happens (a
  deadline, not a hang detector); set it a little above `--seconds`.
- Titles relaunch themselves to load levels. The child outlives the
  watchdog: wait for it to exit (or a deadline) before ending it, or the
  kill lands as the parent exits and the level never loads.
- Saves live in `saves/<game>/`, an emulated hard disk ignored by git. A
  save on disk changes where a scripted menu run lands (Splinter Cell:
  Start/A opens Load Checkpoint). Look at the frames before trusting a
  script; keep a copy of a useful save outside the repository.
- Getting through menus: replay a route (`tools/routes/route.py`, the
  `game-routes` skill). It waits for each recorded screen before pressing,
  starts from its own save copy and stops with the frame when the game goes
  elsewhere. Timed scripts press blindly and fail silently: a save on disk
  or a slow load moves every later press.
- Scripted input: `RECOMP_PAD_SCRIPT=8000:start,12000:a` (milliseconds,
  button). Its clock restarts in a relaunched process, so menu presses
  fire again in the level: use `RECOMP_PAD_SCRIPT=@file` and rewrite the
  file once stderr shows `relaunching the title`. Live input from another
  process: `RECOMP_PAD_LIVE=<file>`, append lines like `start:200` while
  it runs. Presses take a hold time and a stick fraction (`rright:600`,
  `rright@40`).
- Logs contain binary bytes: read them with `grep -a`, dedupe repeated
  lines with `awk '!s[$0]++'`. PowerShell 5.1's `>` writes UTF-16; convert
  with `iconv -f UTF-16LE -t UTF-8` before grepping.
- Give the user `cmd /c "bin\<game>.exe 2> runs\playN.log"` for a logged
  run from PowerShell 5.1. PowerShell's own `2>` is a pipe it drains
  slowly, and every line a thread writes waits on it: MechAssault's audio
  thread spent 57% of its time in `WriteFile` under a trace switch, and
  the sound broke up.
- Frame dumps are BMP; convert to PNG to view them (PowerShell:
  `[System.Drawing.Image]::FromFile(...).Save(..., [System.Drawing.Imaging.ImageFormat]::Png)`).
  They are game data: keep them out of every repository.
- glslang is built once, by `common/d3d/tools/build-glslang.ps1`.

## Debugging method

- Prove a hypothesis with data before patching. (An XNet interrupt-vector
  theory was wrong; a watchpoint and the ABI report settled it.)
- A new seed can be dropped silently: read `disasm.log` for "Rejected ...
  seed" and grep `recomp_dispatch.c` for the address. A seed inside an
  instruction the sweep decoded needs `"observed": true` (the game called
  it).
- After a regen fix, read the generated C of the affected function before
  rebuilding.

### Lifting

- `[ABI]` report, a pointer below `esp`, or a register that changes across
  a call: "epilogue never ran" means a function truncated by a false
  function start. Look for a start that lands mid-instruction and add it
  as `"not_function": true` in the seed file.
- Some CRT helpers break the ABI on purpose, and their reports are
  expected: `_SEH_prolog` (`push <handler>; mov eax, fs:[0]`, returns
  with `esp` moved), `_SEH_epilog` (pops the caller's `ebx esi edi`),
  `_alloca_probe` (`xchg esp, eax`) and `_aulldvrm` (remainder in
  `ebx:ecx`). Burnout 3's first boot reported only these four.
- Unresolved call targets after a regen (`recomp_stubs_unresolved.c`) are
  jumps out of a function cut short, often by an `imm_ref_target` start
  inside it. Search the whole XBE for the start's address as a dword: in
  DOAX the only matches were unaligned bytes in other code (D3D, WMADEC),
  so the starts were false. A `gap_prologue` start on `mov edi, edi`
  followed by junk (`salc`, `aad` UNIMPLs) is a switch table. Mark both
  `not_function`. The translator never deletes an old stub file: remove it
  once the log stops reporting unresolved targets.
- `[ICALL] Failed to resolve VA x`: check that the bytes at x decode as a
  prologue and add a seed; find why the sweep missed it (usually data
  before it). Never write one off as noise. A start inside the nop padding
  before x (`imm_ref_target`, first bytes `90`) swallows x, so x gets no
  dispatch entry; `missed_prologues.py` only finds `push ebp` prologues. Splinter Cell's 0x1B5C8C
  (130,000 a run) was a CRT x87 math stub reached by `jmp [table]` after a
  `ret`; missing it made the first level ignore the controller. Find the
  whole table (dwords pointing into the range that are not function
  starts) and seed every entry in one regen.
- XDK sections (XPP, XNET, BINK...) often start with data tables: expect
  missed or misaligned functions right after them.
- C++ exceptions: `[KERNEL] RtlRaiseException ... code=0xE06D7363` then a
  crash is a C++ throw. The toolkit fork dispatches them: the translator
  arms a native `jmp_buf` in every function that installs a C++ EH frame
  and labels its catch continuations; `recomp_cxx_throw` walks fs:[0],
  runs unwind funclets, calls the catch funclet and longjmps back.
  `RECOMP_CXX_EH_TRACE=1` logs each catch. Run `tools/cxx_eh.py` on a new
  title: every catch handler and unwind action must be a function start
  (seed it), and every continuation must be in the parent's range or a
  split-off function right after the funclet.

### Memory and devices

- Garbled string or path: find its pieces in the XBE with
  `tools/xbefind.py`, find code referencing those addresses in
  `build/xr/disasm/asm/*.asm`, identify the table or global feeding it.
- Wrong data at a crash: `XR_PEEK=addr,*addr` dumps it. Heap and stack
  addresses are the same across runs, so reuse them.
- Who wrote that value: `XR_WATCH=addr[,addr...]` (hardware watchpoints,
  up to 4, on the guest thread) prints the writing function and the guest
  stack. `XR_POLL=addr[,addr...]` prints each change whichever thread
  writes it, with the time.
- Code zeroing live memory inside an allocation call: the toolkit's memory
  emulation is wrong, not the lifter.
- One physical address used by two owners (a window block on an image
  page): `RECOMP_CONTIG_AVOID_IMAGE=1`.
- Input works in menus but not in a level: a device model writing to the
  wrong owner of a physical address. Splinter Cell's USB host controller
  sent XAPI's report buffer to the contiguous window once level textures
  raised the high-water mark; the game's copy froze (packet number
  climbing, data constant). Device models resolve with
  `xbox_PhysRamNamedAt` first. Print what `XInputGetState` returns per
  caller (edit the generated C, regen to remove it), not the host side.
- Garbage or buzzing audio: `RECOMP_APU_TRACE=1 RECOMP_APU_VOICE_DUMP=all
  RECOMP_APU_VOICE_DUMP_FILE=runs/rN-audio/v`. Per-voice RMS and zero
  crossings find the bad voice; `[APU-VSTAT]` shows where its address
  resolved (`win`/`img`/`named`). Then `XR_WATCH=8xxxxxxx` (window VA =
  0x80000000 + physical) names the writer.
- A crash in the pushbuffer walker (`pb_walk_segment`) on an unmapped
  address: find out what it was walking before guarding the read. Print
  the segment's bounds and the words around the CALL or JUMP it followed.
  Halo's were map tag names: at each ring wrap the walker restarted at
  the lowest PUT ever seen, the freed pushbuffer of the title's first
  device, and a float 1.0 (`3F800000`) there reads as a JUMP.
- A diagnostic switch must not change what it watches. Lines from an
  interrupt or a device thread go into a buffer a logger thread writes
  (`apu_trace`), not straight to stderr. A trace never reads a device
  register again just to print it, since reads can have side effects.
  A trace of every register access gets its own switch
  (`RECOMP_APU_TRACE_REGS`), off under the general one.

### Hangs and slow spots

- No crash, kernel calls nearly stop, the run idles: `XR_SAMPLE=<seconds>`
  prints the main thread's hottest generated functions; read that
  function's disassembly. A spin on a device field is a missing hardware
  hand-off (fence, frame counter), not a lifter bug.
- A live session looks hung: attach before theorising. `cdbX64 -pv -p
  <pid> -y <bin dir>` (WinDbg's console debugger); `~*kn` names the
  generated functions per thread, `x <game>!g_esp` shows the current
  thread's guest registers, and guest VA x is host `g_xbox_mem_offset` + x,
  so `dd` reads guest memory. Sample a few times. Some screens wait for a
  button with frames stopped (Splinter Cell's Training-complete screen):
  they look frozen and are not.
- Never set a breakpoint in the user's running game. The runtime raises
  access violations on purpose, so cdb stops at the first one, and when
  its script ends it quits still attached, which kills the game. Read
  with `-pvr` or profile with `hostprof.py`. Use breakpoints only on runs
  you start, with `sxi av` first and `qd` on every path.
- Use `-pvr` for reads in a script: `-pv` suspends every thread until
  `q`, and a `-c` string stops at its first error and skips the `q`. Killed
  by a timeout, cdb then leaves the game frozen, which looks like a new hang.
  Undo it with `cdbX64 -pv -p <pid> -c "~*m; q"`.
- Frame rate drops: `tools/hostprof.py --name <game>.exe --seconds 10
  --out runs/prof-<name>` while the game sits at the spot. It attaches
  without admin rights to the newest such process and reports frame times
  and, per thread, where the time goes (game code, renderer, driver,
  waiting), with stacks. The main guest thread is the one under
  `xbe_entry_point`.
- The main thread waiting under `RtlEnterCriticalSection` at a drop:
  find the holder in the same profile. MechAssault's sound thread held the
  sound lock across a synchronous music read opened without buffering; the
  toolkit now reads read-only opens through the host cache.
- A guest function whose self time is a spin on a device bit spins as
  long as the thread that clears the bit takes to get there. Time both
  sides before changing either. Put `__rdtsc()` at the spin's start and
  end in the generated C, and at the moment the other thread clears the
  bit. Back the file up first and copy it back afterwards. D3D's KickOff
  spun about 25 us per call, 29 calls a frame, because the GPU thread
  cleared the PFB flush only after walking a whole segment. Answering an
  announced kickoff between commands (`RECOMP_KICK_SPIN_US`) cut that to
  about 1 us: 80 to 91 fps at MechAssault's busiest spot. Clearing it at
  the top of the GPU thread's loop alone changed nothing, and only the
  timing showed why.
- Measure a speed change as an A/B on a quiet machine. Keep a switch that
  turns the change off, replay a route to the spot, and profile once it
  arrives (run `route.py` with `python -u`, or its "arrived" line is
  buffered until it exits). Alternate off and on for at least two pairs.
  While builds ran, one pair showed a 15% gain that the quiet pairs did
  not.
- Intermittent hang that survives a level reload but not a relaunch (a
  scripted scene waiting, a sound that never ends): suspect host
  parallelism. Try `RECOMP_DISPATCH_GATE=1`, which serialises DPCs and
  raised-IRQL code as on the one-CPU console. Splinter Cell's briefings
  stalled 1 run in 8 without it, 0 in 24 with it. Measure with parallel
  headless batches (a save folder and an exe copy per run) and a log count
  that tells pass from fail, not by eye.

- Middleware written for the console's one CPU breaks on many host cores
  in ways no lock trace shows. CRI's ADXM lock (DOAX) raised the thread to
  priority 15 and resumed a spinner; its wrappers gated it on global,
  non-atomic depth counters. Here it excluded nothing: Sofdec movies came
  out with damaged blocks, then a thread released a lock another held and
  the attract mode deadlocked. Replace the raw pair and every counted
  wrapper with one recursive host lock, and release-before-wait helpers
  with this thread's depth. A depth counter that drifts far from 0 (read it
  with `cdbX64 -pv`) is the sign.
- Movies that stall just before their end, with the sound looping: check
  that vblanks run (`RECOMP_VBLANK=paced`). Without them
  BlockUntilVerticalBlank returns at once and a middleware vsync thread
  spins about ten times too fast.
- The first Present never returns on an early XDK (Halo, XDK 3925): there
  the flip is a software method (NO_OPERATION 0x300/0x304) that the GPU
  traps to D3D's interrupt handler, which queues it for the vblank DPC.
  Set `RECOMP_PGRAPH_TRAP=1` and `RECOMP_VBLANK=paced`. Such an XDK has no
  `D3DDevice_Swap`; the renderer ends frames at Present instead. The
  handler closes NV_PGRAPH_FIFO (0x400720) while it works and reads
  registers after acknowledging the interrupt, so the pushbuffer stays
  held until the FIFO opens again, not just until the acknowledgement.

### Rendering

- Black window on the software GPU: `XR_SHOTS=<seconds>` (windowed) saves
  numbered frames to `runs/shots`; `RECOMP_FB_VA=<va>` pins the window to
  one buffer; `XR_PEEK_AT=<seconds>` with `XR_PEEK` dumps memory mid-run.
  Bink on Xbox CPU-blits into the back buffer through the 0xF0000000 alias
  (the contiguous window) and may not touch the overlay.
- Renderer frame black: split the pipeline before theorising. A dump-path
  test (`XD3D_VK_FILLTEST`), then the upload's own pixel count, then the
  call order (`XD3D_TRACE=Clear,LockRect,Swap,Draw`), then one draw's full
  state (`XD3D_VK_LOGDRAWS`). Three different bugs once hid behind "all
  black" (a constant vertex colour, clears missing from guest memory, the
  Xbox transform numbering); each showed in one of those steps.
- Every frame black on an XDK the renderer has not seen: compare the
  functions the title calls (`XD3D_STATS=600`) with the ones the renderer
  handles, and the draw log's constants and stage states with their
  defaults. Halo (XDK 3925) set vertex shader constants through
  `SetVertexShaderConstant`, a function there and inlined later, so every
  vertex program ran on zeros. Its state tables are numbered differently
  too (22 fewer render states, texture stage states with ColorOp first):
  stage 0 reading "address 4/1/2" was ColorOp, ColorArg0, ColorArg1. Read
  the layout from `SetRenderStateNotInline` (its two bounds and its table
  of setters) before trusting any state the renderer reports.
- A draw whose generated pixel shader has nothing to do with what it
  draws (Halo's menu text ran a seven-stage effect shader, as opaque black
  bars): trace `XD3D_TRACE=PixelShader,RenderState,SetTexture,Draw` for
  one frame. A title can write combiner words through `SetRenderState`
  (methods 0x260, 0xA60-0xADC, 0x1E20-0x1E78) over the last
  `SetPixelShader`, with no shader call of its own.
- A pass that should show and doesn't: force its tests one at a time
  (`XD3D_VK_DBGPS`/`XD3D_VK_DBGMODE`, `XD3D_VK_SHADOWCMP`) before
  theorising about its inputs. A projected light: depth ALWAYS showed it;
  LESSEQUAL lit walls and not floors, GREATEREQUAL the reverse: a sideways
  sub-pixel shift (the runtime's 0.53125 screen offset), not a depth error.
- Code borrowed from another title's port: check every enum it indexes by
  against the Xbox XDK numbering (D3DTS differs from PC).
- A wrong object: find its draws with `XD3D_VK_SKIPPS=<ps key>`, then read
  the draw log's vertex lines. A `stride 0` register is a `SetVertexData`
  value left from an earlier draw, not the mesh's (a fully lit character:
  a white v3 read as emissive colour). Check what the runtime makes of
  that state in the D3D disassembly before tuning shader maths.
- A one-frame glitch: dump every frame over the motion
  (`XD3D_VK_DUMP_EVERY=1`, `XD3D_VK_DUMP_FROM`/`TO`) and score each frame
  by pixels that change and change back (the smaller of the two neighbour
  differences, minus the neighbours' own); a whole-image score misses a
  small patch.
- A glitch that comes and goes and never shows while capturing: suspect
  frame rate. Capturing slows the game, which hides anything it advances
  per frame. Log the element every frame without dumps (`XD3D_VK_WATCH`),
  then compare at the console's rate: read the title's presentation
  interval (render state 127; `80000002` is 30 fps) and hold to it with
  `RECOMP_VBLANK=paced RECOMP_FLIP_PACING=1`. Flip pacing alone does
  nothing without guest vblanks; check `[GPU] flip hold: holds` is
  non-zero.
- What the window shows (gamma ramp, flicker filter): dump it headless with
  `XD3D_VK_DUMP_SHOWN=1`. Screenshots of the desktop are unreliable: the
  game window may not be in front.

## Engine notes

- Unreal Engine 2 (the Splinter Cell trilogy): strings are UTF-16;
  `TArray` is `{Data, Num, Max}`; `FMallocXbox` indexes 64 KB pools by
  address bits 16-23, so `NtAllocateVirtualMemory` must return 64
  KB-aligned addresses. The engine throws a `TCHAR*` for every missing
  package and expects the catch.
- Unreal per-frame logic is UnrealScript in the level `.lin` files.
  `tools/ue2/` decompresses them (outside every repository: game data),
  lists a class's functions and disassembles bytecode. Fix script
  behaviour natively from the game's repository by overriding the native
  the statement calls (the GNatives table; `recomp_lookup_manual`),
  matched on the bytecode at the frame's code pointer and the property's
  FName, never by patching scripts.
- XNet starts at boot when the toolkit reports an Ethernet link
  (`PhyGetLinkState`); with a link, network-library bugs surface during
  startup. Games default to no link.

# Recompilation playbook

How to bring up an original Xbox title with xboxrecomp and this repository,
and debugging methods that have worked. Entries are short and imperative;
add one when a mistake costs time, in the file for its topic, and add its
symptom to the index below. Examples come from Splinter Cell (Shrapnel
Prison, the first game built on this), Burnout 3, Dead or Alive Xtreme
Beach Volleyball, MechAssault and Halo.

Paths: `tools/` and `cmake/` are this repository's; `src/`, `config/`,
`build/` and `bin/` are the game repository's.

Read this page in full before working on a title, and the topic file
before the work it covers.

## Project rules

- Never distribute game data: no disc images, XBEs, extracted files,
  generated C, decompressed archives, saves, captured frames or dumps in
  git, uploads or releases. Unpack discs outside every repository
  (`../extracted/<game id>`). Check `git status --short` path by path
  before each commit; the pre-push hook is the last line of defence.
- Never use leaked XDK SDKs. To learn what the runtime sends the hardware,
  read its code in the game's own disassembly.
- The toolkit and this repository stay game-neutral: no title
  addresses, paths or sizes. Find library tables by signature or contents
  at regen time (into the game's generated header). A rule seen in one game
  needs a hardware reference (xemu) or a second game before it is written
  as general. Game-specific code lives in the game's repository.
- Licences: the toolkit is MIT, so toolkit patches stay small and free of
  GPL code. Games and this repository are GPL-3.0 and may
  borrow from GPL ports; keep each borrowed file's copyright header and note
  its source.

## Topics

| File | Read before |
|---|---|
| [repos-and-builds.md](repos-and-builds.md) | committing, pinning the toolkit, building |
| [new-title.md](new-title.md) | starting a new title |
| [running.md](running.md) | running a game, scripted or live |
| [debug-method.md](debug-method.md) | any debugging |
| [debug-lifting.md](debug-lifting.md) | seeds, regen reports, crashes in generated code |
| [debug-memory-devices.md](debug-memory-devices.md) | wrong data, device models, audio |
| [debug-hangs.md](debug-hangs.md) | hangs, stalls, attaching a debugger |
| [debug-performance.md](debug-performance.md) | frame rate and speed changes |
| [debug-rendering.md](debug-rendering.md) | anything on screen |
| [engines.md](engines.md) | engine-specific work (Unreal Engine 2, XNet) |
| [widescreen.md](widescreen.md) | a widescreen patch for a 4:3 title |
| [mods.md](mods.md) | writing a mod for the launcher's Mods tab |

## Symptom index

| Symptom | File |
|---|---|
| A failed build seems to pass; the run uses the old exe | [repos-and-builds.md](repos-and-builds.md) |
| A thread-local value changes by itself, or is another thread's | [repos-and-builds.md](repos-and-builds.md#building) |
| The link cannot write the exe: it is locked | [repos-and-builds.md](repos-and-builds.md) |
| A level never loads after a scripted run | [running.md](running.md) |
| A scripted menu run lands somewhere else | [running.md](running.md) |
| Sound breaks up while logging from PowerShell | [running.md](running.md) |
| Logs unreadable (binary bytes, UTF-16) | [running.md](running.md) |
| A crash log whose last lines blame the newest code | [running.md](running.md) |
| A new seed has no effect | [debug-lifting.md](debug-lifting.md) |
| `[ABI]` report, a register changes across a call | [debug-lifting.md](debug-lifting.md) |
| A crash far away after a wrapper runs a `_gen` body twice or skips it | [mods.md](mods.md#data-or-code) |
| Unresolved call targets after a regen | [debug-lifting.md](debug-lifting.md) |
| Something missing, dead or crashing late in play (`bin/missing-calls.txt`) | [debug-lifting.md](debug-lifting.md) |
| `[ICALL] Failed to resolve VA` | [debug-lifting.md](debug-lifting.md) |
| Hundreds of `[ICALL]` addresses: handlers kept in objects or tables | [debug-lifting.md](debug-lifting.md) |
| `[ICALL] Failed to resolve VA` inside a lifted function (a missed switch arm) | [debug-lifting.md](debug-lifting.md) |
| `RtlRaiseException ... code=0xE06D7363`, then a crash | [debug-lifting.md](debug-lifting.md) |
| Garbled string or path | [debug-memory-devices.md](debug-memory-devices.md) |
| A title says a file is missing, nothing failed in the log | [debug-memory-devices.md](debug-memory-devices.md) |
| Wrong data at a crash; who wrote a value | [debug-memory-devices.md](debug-memory-devices.md) |
| Input works in menus but not in a level | [debug-memory-devices.md](debug-memory-devices.md) |
| Any audio glitch: where to start, marking it | [debug-memory-devices.md](debug-memory-devices.md) |
| Garbage or buzzing audio | [debug-memory-devices.md](debug-memory-devices.md) |
| Holes, crackle or a steady tone in the sound | [debug-memory-devices.md](debug-memory-devices.md) |
| Crackle all the time, `dpc stall` + `seq stop` in the Glitches tab | [debug-memory-devices.md](debug-memory-devices.md) |
| Movies at a few fps, slower as they play, main thread in `KeStallExecutionProcessor` | [debug-memory-devices.md](debug-memory-devices.md) |
| Pops when a streamed sound ends, pauses or resumes | [debug-memory-devices.md](debug-memory-devices.md) |
| Crash in the pushbuffer walk | [debug-memory-devices.md](debug-memory-devices.md) |
| The run idles, kernel calls nearly stop | [debug-hangs.md](debug-hangs.md) |
| Waiting for a sound to stop; `[APU] BUG: ... links to itself` | [debug-hangs.md](debug-hangs.md) |
| A thread sleeps for ever in `SleepEx`; a file copied to `Z:` is all zeros | [debug-hangs.md](debug-hangs.md#alertable-sleeps) |
| A live session looks hung | [debug-hangs.md](debug-hangs.md) |
| Main thread stuck in a worker's idle loop | [debug-hangs.md](debug-hangs.md) |
| Frozen with sound playing, main thread in `BlockOnTime` | [debug-hangs.md](debug-hangs.md) |
| Freeze after minutes in a lock-free protocol a thread shares with an interrupt | [debug-hangs.md](debug-hangs.md) |
| A game frozen after a debugger script | [debug-hangs.md](debug-hangs.md) |
| Hang 1 run in N, survives a level reload | [debug-hangs.md](debug-hangs.md) |
| Middleware deadlock, damaged movie blocks | [debug-hangs.md](debug-hangs.md) |
| Movies stall before their end, sound looping | [debug-hangs.md](debug-hangs.md) |
| The first Present never returns (early XDK) | [debug-hangs.md](debug-hangs.md) |
| Frame rate drops at a spot | [debug-performance.md](debug-performance.md) |
| Slow GPU frames right after a movie or menu | [debug-performance.md](debug-performance.md) |
| Main thread waiting in `RtlEnterCriticalSection` | [debug-performance.md](debug-performance.md) |
| A guest function spins on a device bit | [debug-performance.md](debug-performance.md) |
| KickOff spin in the interrupt routine too, with traps on | [debug-performance.md](debug-performance.md) |
| Black window on the software GPU | [debug-rendering.md](debug-rendering.md) |
| Text or a texture the title fills shows a frame late or stale | [debug-rendering.md](debug-rendering.md) |
| Black screen at a high frame rate, cache files locked | [running.md](running.md) |
| A picture that looks wrong on the Vulkan renderer | [debug-rendering.md](debug-rendering.md) |
| A brightness or gamma setting has no effect | [debug-rendering.md](debug-rendering.md) |
| Widescreen scope or screen effect stretched | [widescreen.md](widescreen.md) |
| A one-frame glitch | [debug-rendering.md](debug-rendering.md) |
| A glitch that never shows while capturing | [debug-rendering.md](debug-rendering.md) |
| Every frame of a capture, or which draw made a pixel | [debug-rendering.md](debug-rendering.md#replaying-a-capture) |
| `nv2a-replay` stops at `bad record N` | [debug-rendering.md](debug-rendering.md#replaying-a-capture) |

# Debugging: hangs and stalls

Part of the [recompilation playbook](README.md).

## Finding where it waits

- No crash, kernel calls nearly stop, the run idles: `XR_SAMPLE=<seconds>`
  prints the main thread's hottest generated functions; read that
  function's disassembly. A spin on a device field is a missing hardware
  hand-off (fence, frame counter), not a lifter bug.
- A hang the user hits in play, 1 run in N: have them play with
  `XR_FREEZE_DUMP=1`. When no flip comes for 3 s it prints every thread's
  host and guest stack, with no debugger attached, then the APU's voices
  (each listed voice and any active one no list reaches, with its last
  command). The stuck thread is often not the main one (DOAX: a middleware
  server thread). `XR_FREEZE_MINIDUMP=<s>` also writes a full-memory dump
  to `runs/freeze-<pid>.dmp` once per run, when a stall reaches `<s>`
  seconds (1: with the stack report), for reading guest objects afterwards
  in `cdbX64 -z`. Around a gigabyte, and game data: delete it once read.
- A live session looks hung: attach before theorising. `cdbX64 -pv -p
  <pid> -y <bin dir>` (WinDbg's console debugger); `~*kn` names the
  generated functions per thread, `x <game>!g_esp` shows the current
  thread's guest registers, and guest VA x is host `g_xbox_mem_offset` + x,
  so `dd` reads guest memory. Sample a few times. Some screens wait for a
  button with frames stopped (Splinter Cell's Training-complete screen):
  they look frozen and are not.
- The main thread waits in a worker's idle loop (its stack runs through
  `bridge_run_thread_inline`; the log says `out of thread stacks`): the
  toolkit ran a new worker on the creating thread, and that worker never
  returns. Fable keeps ten workers alive; the pool held 8 until toolkit
  419e0b0.
- Never set a breakpoint in the user's running game. The runtime raises
  access violations on purpose, so cdb stops at the first one, and when
  its script ends it quits still attached, which kills the game. Read
  with `-pvr` or profile with `hostprof.py`. Use breakpoints only on runs
  you start, with `sxi av` first and `qd` on every path.
- Use `-pvr` for reads in a script: `-pv` suspends every thread until
  `q`, and a `-c` string stops at its first error and skips the `q`. Killed
  by a timeout, cdb then leaves the game frozen, which looks like a new hang.
  Undo it with `cdbX64 -pv -p <pid> -c "~*m; q"`.

## Host parallelism

- A freeze after many minutes in a lock-free XDK protocol that a thread and
  an interrupt routine share (a `cmpxchg` on one side, a plain read and
  write on the other): on the console no thread runs while the routine
  does; here the routine runs on another host thread. Fable's D3D patch
  list froze the game after 8.5 minutes that way. `RECOMP_IRQ_EXCLUSIVE=1`
  (toolkit branch `irq-exclusive`, with the gate) stops the guest threads
  for each ISR and DPC; it needs code lifted with `--back-edge-yield`
  (`RECOMP_EXTRA_ARGS` for `regen.sh`). A title's own `cli` lock must call
  `xbox_GuestInterruptsOff`/`On`, and its direct calls into host code that
  can block `xbox_GuestHostCallEnter`/`Leave`, or a stopped thread holds what
  a routine needs. The `[IRQ] exclusive` summary line counts the stops; a
  "no safe point" line names a thread that never stops.
- Guest threads take turns on one guest CPU, as on the console (the
  toolkit's only threading model since its stage 8; `RECOMP_DISPATCH_GATE`
  and `RECOMP_CPU` are gone), so two guest threads never race on host
  cores. A hang where a ready thread never runs is a thread holding the
  CPU in host code: `[CPU] thread ... has been ready for 1 s` names it. A
  game's hand-written host wait must give the CPU up
  (`xbox_GuestHostCallEnter` / `Leave`). Measure an intermittent hang with
  parallel headless batches (a save folder and an exe copy per run) and a
  log count that tells pass from fail, not by eye.
- Middleware written for the console's one CPU broke on many host cores,
  before the one guest CPU, in ways no lock trace showed. CRI's ADXM lock (DOAX) raised the thread to
  priority 15 and resumed a spinner; its wrappers gated it on global,
  non-atomic depth counters. Here it excluded nothing: Sofdec movies came
  out with damaged blocks, then a thread released a lock another held and
  the attract mode deadlocked. The fix then was one recursive host lock
  for the raw pair and every counted wrapper; on the one guest CPU the
  lock excludes as written and the fix is gone. A depth counter that
  drifts far from 0 (read it with `cdbX64 -pv`) is the sign.

## Vblanks and flips

- Movies that stall just before their end, with the sound looping: check
  that vblanks run (`RECOMP_VBLANK=paced`). Without them
  BlockUntilVerticalBlank returns at once and a middleware vsync thread
  spins about ten times too fast.
- The first Present never returns on an early XDK (Halo, XDK 3925): there
  the flip is a software method (NO_OPERATION 0x300/0x304) that the GPU
  traps to D3D's interrupt handler, which queues it for the vblank DPC.
  Set `RECOMP_PGRAPH_TRAP=1` and `RECOMP_VBLANK=paced`. The
  handler closes NV_PGRAPH_FIFO (0x400720) while it works and reads
  registers after acknowledging the interrupt, so the pushbuffer stays
  held until the FIFO opens again, not just until the acknowledgement.

## Fences

- Frozen with sound playing, the main thread in D3D's `BlockOnTime`:
  read D3D's fence with `cdbX64 -pv` (the device's submitted value, and
  the word its completed-fence pointer names) and DMA_GET/DMA_PUT
  (`0xFD800044`/`0xFD800040`). GET at PUT with the fence behind means the
  walker passed releases without running them. Fable replays recorded
  pushbuffers (`RunPushBuffer`, a JUMP out of the ring and back), and the
  old segment scan ended at the first JUMP; a buffer replayed while still
  queued gets its jump back patched by D3D's interrupt handler, so the
  DMA walk needs the traps. Both are static-cling defaults since 85f0a1f
  (`RECOMP_PB_WALK=dma`, `RECOMP_PGRAPH_TRAP=1`).

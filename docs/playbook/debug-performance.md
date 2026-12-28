# Debugging: performance

Part of the [recompilation playbook](README.md). For build-side speed
(huge functions left unoptimized) see
[repos-and-builds.md](repos-and-builds.md).

- Frame rate drops: `tools/hostprof.py --name <game>.exe --seconds 10
  --out runs/prof-<name>` while the game sits at the spot. It attaches
  without admin rights to the newest such process and reports frame times
  and, per thread, where the time goes (game code, renderer, driver,
  waiting), with stacks. The main guest thread is the one under
  `xbe_entry_point`.
- Whether the card or a thread is the limit, or a PC without Python:
  record with Windows' `wpr` (`-start CPU`, plus `-start GPU` for the
  card and the frame rate, 1.5-2.5 GB), copy the `.etl` and the game's PDB
  to one folder, then `tools/etw-summary.py <trace>.etl --exe <game>.exe`
  (needs xperf; `--help`). The GPU thread spins, so read its "work"
  column, not "busy".
- `NtWriteFile` under `recomp_icall_fail_log`: a missing function is called
  for every object, every frame, and each failure is logged and flushed
  (Metal Slug 3: 60 to 15 fps). Seed the function; Third Slime Lucky's
  `recomp_manual.c` also counts the failures instead of printing each.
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
- The same KickOff spin in D3D's graphics interrupt routine as well as
  the main thread, the pushbuffer thread waiting for the acknowledgement
  of a software-method trap: the handler kicks off before it acknowledges
  the trap, and the wait cleared the flush once per 2 ms. Fable ran at
  20 fps, 60% of its main thread in the spin, until the wait answered the
  flush too: a steady 30. Visible at a capped 30 fps too, as main-thread
  load: profile, do not judge by the frame rate.
- A flat run of slow GPU frames right after a light stretch (a movie, a
  menu), same draws, ending abruptly: the card clocking up from a low
  power state, not the renderer. In DOAX about 13 island frames took
  18-20 ms of GPU time instead of 3 after the intro movie. Check with
  `nvidia-smi --query-gpu=timestamp,pstate,clocks.gr,clocks.mem,utilization.gpu
  --format=csv -lms 50` beside the run. NVIDIA's per-program "Prefer
  maximum performance" power mode removes it.
- Frame pacing against the display needs a design agreed before code. A
  tried and dropped design paced to a display clock: flat at a fixed
  120 Hz, but its period average drifted under G-Sync, its placement
  assumed a fixed refresh grid, and at a fixed 144 Hz a 30 fps title can
  only show 5-5-5-5-4. Under G-Sync, the timer clock without placement
  felt right at 120 and 144 Hz. What stays: `RECOMP_VBLANK=paced`, the title's own
  D3D holding its flips to it.
- Measure a speed change as an A/B on a quiet machine. Keep a switch that
  turns the change off, replay a route to the spot, and profile once it
  arrives (run `route.py` with `python -u`, or its "arrived" line is
  buffered until it exits). Alternate off and on for at least two pairs.
  While builds ran, one pair showed a 15% gain that the quiet pairs did
  not.
- Never write a log line straight to stderr or a file, from any thread: one a
  frame blocked the GPU thread 12 to 31 ms now and then and dropped frames in
  MechAssault, and about 23,000 fewer lines took a Splinter Cell level load
  from 5.9 to 3.8 s (2026-12-27). Use `xbox_HostLog` (the toolkit's `src/platform/host_log.h`),
  which another thread writes, with a switch that is off by default for
  anything that repeats (`RECOMP_BRINGUP`, `src/platform/bringup.h`). Only a
  crash report writes directly, after `xbox_HostLogFlush()`; call that before
  `ExitProcess` or `TerminateProcess` too. A game's dropped frames with nothing late in the
  title or the renderer: look at who writes the log.

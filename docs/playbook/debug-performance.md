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

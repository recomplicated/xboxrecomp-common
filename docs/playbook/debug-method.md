# Debugging method

Part of the [recompilation playbook](README.md). Rules for any bug; the
other `debug-*` files hold methods by area.

- Prove a hypothesis with data before patching. (An XNet interrupt-vector
  theory was wrong; a watchpoint and the ABI report settled it.)
- After a regen fix, read the generated C of the affected function before
  rebuilding.
- A diagnostic switch must not change what it watches. Lines from an
  interrupt or a device thread go into a buffer a logger thread writes
  (`apu_trace`), not straight to stderr. A trace never reads a device
  register again just to print it, since reads can have side effects.
  A trace of every register access gets its own switch
  (`RECOMP_APU_TRACE_REGS`), off under the general one.
- Timing logs record into a fixed in-memory array (or a buffer a logger
  thread drains) and write it at exit or every few seconds, never from the
  timed thread at the timed moment. Before adding a line to a timed path,
  ask whether its cost lands before the thing measured.
- Report numbers from runs with the diagnostic off. A logged run explains;
  check that its headline figure matches an unlogged one. The same goes
  for any tool watching a run (route recorder, capture, trace): compare
  one run with and without it first. The route recorder's thumbnail
  readback once added a renderer spike every 100 ms.

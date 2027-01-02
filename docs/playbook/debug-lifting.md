# Debugging: lifting

Part of the [recompilation playbook](README.md). Seeds, function starts and
what the translator reports.

- A branch the translator got wrong crashes nothing and logs nothing when it
  runs: a game only plays wrong (Sink or Swim always loaded a place's morning).
  Two things show it. `condition(s) LOST` at the end of a regen, with the
  functions in `build/xr/recomp.log`: branches whose flags were lost, never
  taken. Many at once in a function full of `UNIMPL` is data read as code. And
  the toolkit's `python -m tools.conformance.xbe_all`, which runs every function
  that can be called alone in the original machine code and in our C, and names
  those that differ. Run it on all the games after a change of the translator
  (its `docs/technical/conformance-testing.md`).
- A new seed can be dropped silently: read `disasm.log` for "Rejected ...
  seed" and grep `recomp_dispatch.c` for the address. A seed inside an
  instruction the sweep decoded needs `"observed": true` (the game called
  it).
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
- Something is missing, dead or crashes late in play: look in
  `bin/missing-calls.txt` first. It has every address without a function that
  any run called, with the time and the indirect calls before it; F1, Calls,
  shows the current run's.
- `[ICALL] Failed to resolve VA x`: check that the bytes at x decode as a
  prologue and add a seed; find why the sweep missed it (usually data
  before it). Never write one off as noise. A start inside the nop padding
  before x (`imm_ref_target`, first bytes `90`) swallows x, so x gets no
  dispatch entry. Splinter Cell's 0x1B5C8C
  (130,000 a run) was a CRT x87 math stub reached by `jmp [table]` after a
  `ret`; missing it made the first level ignore the controller. Find the
  whole table (dwords pointing into the range that are not function
  starts) and seed every entry in one regen.
- `[ICALL] Failed to resolve VA x` with x inside a lifted function, after
  an unconditional `jmp` (reachable only through a table): a switch arm the
  lifter missed. Read the table the function's `jmp [reg*4 + T]` indexes,
  slot by slot. Fable's object-type switches have zero slots (unused case
  values) between their arms; a reader that stopped at the first zero left
  the arms past it without code, and the first object of a late type
  crashed the game 25 minutes in. The lifter passes over zero slots since
  toolkit 96b0983d. A skipped dispatch shows next as `[ABI] ... epilogue
  never ran` and null indirect calls.
- A title that keeps handler addresses in its objects (Metal Slug 3, the
  arcade's 68000 code in C) has hundreds of functions nothing calls directly.
  Do not seed them one `[ICALL]` line at a time: `tools/missing_functions.py`,
  which every regen runs, lists them (`build/xr/missing-functions.txt`). With
  the 68 handlers found late in play taken out of its seeds, the translator
  finds 3 and it lists 59 as clear; nothing in the XBE points at the other 6.
  A missed one shows as
  part of a character gone and its controls dead, with one `[ICALL]` line.
  Its doubtful finds lie inside code another function reaches: read them before
  seeding, a wrong one cuts that function (`not_function`).
- `.rdata` can be flagged executable (both Fables): a scan for pointers in
  "data sections" that goes by the flag skips every method table. Name the
  sections instead. A method-table slot is real when most slots around it are
  known functions; text and small constants pass any looser test.
- A function reached only through a stored address (`mov eax, offset f`) is
  found by the translator, unless the function before it swallowed it: 3 of 217
  object factories in Fable: The Lost Chapters. Check a candidate against that
  game's own `recomp_dispatch.c`, before seeding it and before dropping a seed.
- A second game on the same engine: search its XBE for the first one's
  functions with the addresses masked, and read the new addresses of globals
  from the matches. All of Fable's overrides and all but one seed were found so.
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

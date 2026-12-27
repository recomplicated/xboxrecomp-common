# Writing a mod

Part of the [recompilation playbook](README.md). How to find what to change
and ship it as a mod in the launcher's Mods tab. The format is in
`tools/mods.py`, the design in [../mods.md](../mods.md). Worked examples, with
addresses: Fourth Degree Burns' `docs/mods.md` (a data mod and two code mods).

## Data or code

- **Data mod**: the value sits in a file on the disc. A `patch` line in
  `config/mods.ini` lays new bytes over the file as the game reads it; no C.
  Prefer it when one place in one file holds the value.
- **Code mod**: the value is computed, per object, or in many places. Wrap
  the function in `src/recomp/recomp_manual.c` (`sub_X` calls your code,
  which calls `sub_X_gen`), ask `xr_mod_on("id")` once, and put back
  anything you change after the call. One file per mod, named for it.
- A `sub_X_gen` body ends with the guest's `ret`, which takes its return
  address off `g_esp`. Call it exactly once per call of yours: to run it
  twice, push a copy of `MEM32(g_esp)` before the first (a function without
  stack arguments); to skip it, do the `ret` yourself (`g_esp += 4`). Get it
  wrong and the caller's saved registers shift: a crash later, elsewhere.

## Finding a value

1. **By name.** Many titles register their tuning values with names
   (strings in the XBE, a registry table). Dump the table from a running
   game and read the value's address and live value.
2. **In the data file.** Search the file for the live value's bytes, then
   narrow by its neighbours: values that sit together in memory usually sit
   together in the file. Read the value in the mode it matters in; per-event
   values are often copied in when the event loads.
3. **By what runs.** When nothing is named, find the code by what runs only
   while it happens. Regenerate with `--trace-functions` listing every
   function, define `recomp_trace_enter` in a temporary file in the game to
   count calls into two piles, and have the player hold an input they never
   otherwise use (a stick down) while it happens. Functions called about
   once a frame that run mostly in the held pile are the candidates; read
   them for the values they scale by. The temporary file must also define
   everything else the toolkit's `recomp_trace.c` defines
   (`recomp_debug_service`), or the linker pulls that file in and fails with
   LNK2005. Regenerate normally afterwards.
4. **Who sets it.** A per-object field (`car + 0x...`) leads to its writers
   in the generated C (`grep "+ 0x...) ="`), and from there to the tuning
   value it is copied from. Check its other readers before changing it.

## Writing it

- Off by default. `default = on` only for a fix most players want.
- `name` and `text` are for players: what it changes, plainly. `credit`
  names where the idea or the values came from.
- A data patch's original bytes are checked: a different disc or another mod
  over the same bytes refuses it, logged, with the game left as it was.
- Make the test value obvious (5x, not 1.2x); tune it once it is seen to
  work.
- A number worth tuning is a `value` line (code mods only): read it with
  `xr_mod_value("id", "name")` each time it is used, never once into a static,
  so the Mods tab's change takes effect. Its help says when that is (at once,
  from the next race). Keep the id when a mod gains a value: players'
  settings name it.

## Testing

- The log shows `[MODS] on: ...`, and `[MODS] <id>: N bytes in 1 place` for
  a data mod (`refused` when the bytes did not match). A code mod logs its
  first use once.
- Read the live value with the mod on and off.
- Have it played in the modes it changes and in those it must leave alone,
  from the launcher, as a player would.

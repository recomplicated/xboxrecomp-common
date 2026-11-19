# Debugging: memory and devices

Part of the [recompilation playbook](README.md). Wrong data, physical
addresses with two owners, and the device models (USB, APU, the
pushbuffer).

## Memory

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

## Devices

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

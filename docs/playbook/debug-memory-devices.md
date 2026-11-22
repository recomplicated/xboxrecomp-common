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
- One physical address used by two owners: memory model 2 (the default on
  Windows) gives the window, the heap and the image numbers of their own,
  so a device model reads the copy the title meant. The one case it still
  guesses, an image address used as a physical number, prints `[PHYS]`.
  Under the classic model (`RECOMP_MEM_MODEL=1`) a window block could land
  on an image page: `RECOMP_CONTIG_AVOID_IMAGE=1`.

## Devices

- Input works in menus but not in a level: a device model writing to the
  wrong owner of a physical address. Splinter Cell's USB host controller
  sent XAPI's report buffer to the contiguous window once level textures
  raised the high-water mark; the game's copy froze (packet number
  climbing, data constant). That was the classic model; under memory
  model 2 device models resolve through `xbox_mem2_phys_to_guest`, so
  suspect that first. Print what `XInputGetState` returns per caller (edit
  the generated C, regen to remove it), not the host side.
- Garbage or buzzing audio: `RECOMP_APU_TRACE=1 RECOMP_APU_VOICE_DUMP=all
  RECOMP_APU_VOICE_DUMP_FILE=runs/rN-audio/v`. Per-voice RMS and zero
  crossings find the bad voice; `[APU-VSTAT]` shows where its address
  resolved (`win`/`img`/`named`). Then `XR_WATCH=8xxxxxxx` (window VA =
  0x80000000 + physical) names the writer.
- Holes or crackle in the sound: record a headless run with
  `RECOMP_AUDIO_WAV` and find the holes and jumps with a script, then
  `RECOMP_APU_TRACE_REGS` around one, then read the DirectSound
  disassembly. Halo (XDK 3911) re-ran its whole APU set-up, with a 10 ms
  stall, on each sample-limit interrupt (ISTS bit 3, which later XDKs
  need): 23 times a second, each leaving a silent gap.
  `RECOMP_APU_SSL_TICK=0` (toolkit 1ee85ef) turns that
  interrupt off; a headless WAV went from 579 holes to none.
- Pops when a streamed sound pauses, ends or resumes: run
  `RECOMP_APU_SSL_LOG=<voice>` on that voice first, before building
  detectors. Halo's dialogue popped at each line's end: the voice replayed
  an earlier segment from a stale list count until DirectSound paused it.
  `RECOMP_APU_SSL_ADVANCE=1` (in `xr_defaults_common()`) ends it;
  a day of panels, probes and I/O timing came first and found nothing the
  segment log did not show.
- A loud steady tone: DirectSound's silence buffers are image data, and a
  title can put its own window blocks on the same physical page numbers,
  so the APU read the window instead (Halo, classic model). Memory model 2
  gives the image numbers of its own, which ends this.
- Read a device model's state in a live game with `cdbX64 -pvr` and a
  script file (`-cf`). When a global's name is shared by two models (the
  APU's and the GPU's `g_state`), cast its address to the type instead.
- A crash in the pushbuffer walker (`pb_walk_segment`) on an unmapped
  address: find out what it was walking before guarding the read. Print
  the segment's bounds and the words around the CALL or JUMP it followed.
  Halo's were map tag names: at each ring wrap the walker restarted at
  the lowest PUT ever seen, the freed pushbuffer of the title's first
  device, and a float 1.0 (`3F800000`) there reads as a JUMP.

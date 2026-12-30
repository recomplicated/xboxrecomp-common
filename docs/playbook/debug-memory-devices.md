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
  up to 4, on every thread of the process) prints the time, the writing
  thread and function and, for a thread that runs guest code, the guest
  stack. Not seen: a write the host kernel makes (a file read into the
  buffer) and a new thread's first 10 ms. Threads are suspended for a moment
  to arm them, so timing changes: use it for one run.
  `XR_POLL=addr[,addr...]` prints each change, with the time, without
  saying who made it.
- A file the title says is missing, with no failed open or probe in the
  log (`RECOMP_MISSING_FILES=all`): the bridge refused the path's buffer
  before looking. Follow the error's throw back to the caller's arguments
  (the stack above a C++ throw survives it) and check where the string
  lives. Fable's `File does not exist` came from a heap above the mirrors
  (`RECOMP_EXT_VMA`), which the bridge did not count as mapped.
- Code zeroing live memory inside an allocation call: the toolkit's memory
  emulation is wrong, not the lifter.
- One physical address used by two owners: memory model 2 (the toolkit's
  only model since 2026-12-13) gives the window, the heap and the
  image numbers of their own, so a device model reads the copy the title
  meant. The one case it still guesses, an image address used as a physical
  number, prints `[PHYS]`.

## Devices

- Input works in menus but not in a level: a device model writing to the
  wrong owner of a physical address. Splinter Cell's USB host controller
  sent XAPI's report buffer to the contiguous window once level textures
  raised the high-water mark; the game's copy froze (packet number
  climbing, data constant). That was the classic model, now deleted;
  device models resolve through `xbox_mem2_phys_to_guest`, so suspect that
  first. Print what `XInputGetState` returns per caller (edit
  the generated C, regen to remove it), not the host side.
- Any audio glitch, before a trace: the Glitches tab of the toolkit's
  developer options (F1; `apu_stats.c`; called the Audio tab before
  2026-12-21). "Audible" is what was heard: the output signal (holes,
  clicks, frame-edge jumps, clipping, on the channels the device gets) and
  the sound device. "Possible causes" are APU timing, the game held up (slow
  reads, busy-waits) and stream supply. Something audible with every cause
  clean at that moment puts the fault inside the mix. A row opens to its
  kinds; hover it for what it means; what to run next is in the toolkit's
  `src/apu/README.md`, "Finding a glitch". "Last minute" and "Around the
  last save" count events kept in the ring, at most 20 of a kind a second;
  "Since start" counts them all, so a flood reads larger there. A clip event is one block of
  256 samples (about 5 ms) with full-scale samples in it; its value says
  how many. Headless: `RECOMP_AUDIO_STATS_LOG=<s>` prints the totals as an
  `[AUDIO-STATS]` line. The user
  presses Pause when they hear it: `runs/audio-marks/mark-<time>.wav`
  (the last 10 s, 9.9 s once the record is full) and `.txt` (events,
  voices, pad input). Then
  `tools/audio-signature.py make <mark.txt> -o sig.json` finds the
  glitch in the WAV and the events beside it, and a scripted run with
  `RECOMP_AUDIO_EVENTS=runs/rN-events.txt`, checked with
  `audio-signature.py match sig.json runs/rN-events.txt`, says whether
  it came back (`RECOMP_AUDIO_MARK_AT=<s>` saves a mark there, to set
  beside the user's). A click near the check's line (10x the sound
  around it) can come and go between runs of the same sound: compare the
  WAVs before calling it new. The checks run off the audio thread
  (`RECOMP_AUDIO_STATS=0` turns them off for an A/B run).
- Garbage or buzzing audio: `RECOMP_APU_TRACE=1 RECOMP_APU_VOICE_DUMP=all
  RECOMP_APU_VOICE_DUMP_FILE=runs/rN-audio/v`. Per-voice RMS and zero
  crossings find the bad voice; `[APU-VSTAT]` shows where its address
  resolved (`win`/`img`/`named`). Then `XR_WATCH=8xxxxxxx` (window VA =
  0x80000000 + physical) names the writer.
- Holes or crackle in the sound: record a headless run with
  `RECOMP_AUDIO_WAV` and find the holes and jumps with a script, then
  `RECOMP_APU_TRACE_REGS` around one, then read the DirectSound
  disassembly. Halo (XDK 3911) re-ran its whole APU set-up, with a 10 ms
  stall, on each sample-limit interrupt (ISTS bit 3), which the toolkit
  then raised every 2048 samples: 23 times a second, each leaving a silent
  gap (579 holes in a headless WAV). DirectSound answers that bit as "the
  DSPs fell behind" in every XDK read; the toolkit no longer raises it
  (6eb664b7).
- Crackle all the time, with a `dpc stall` (10 ms) and a `seq stop` many
  times a second in the Glitches tab: DirectSound resetting the DSPs. Burnout
  Revenge (XDK 5849) checks, about 27 times a second, that the EP program
  wrote 0xCCCCCC to a word of EP memory (0xFE85A018); the toolkit runs no
  DSP program, so every check failed and reset both DSPs, stalling the
  title 10 ms and stopping the sequencer. The reset never writes the word:
  the game sets it once at boot (`fourth-degree-burns` `src/main.c`,
  `ep_alive_set`). 440 sequencer stops and 180 holes in 25 s went to none.
  Find the check from the stall's caller in the DirectSound disassembly.
  Fable: The Lost Chapters (XDK 5849) has the same check of the same word,
  and showed it as movies falling from 30 to 5 fps, worse the longer they
  played. The original Fable, also XDK 5849, has no such check: look for the
  constant 0xCCCCCC in the DSOUND section of each new title.
- Pops when a streamed sound pauses, ends or resumes: run
  `RECOMP_APU_SSL_LOG=<voice>` on that voice first, before building
  detectors. Halo's dialogue popped at each line's end: the voice replayed
  an earlier segment from a stale list count until DirectSound paused it.
  A played list now counts as empty until the title writes it again
  (toolkit 2626dd80; first as `RECOMP_APU_SSL_ADVANCE=1`). A day of
  panels, probes and I/O timing came first and found nothing the segment
  log did not show.
- A loud steady tone: DirectSound's silence buffers are image data, and a
  title can put its own window blocks on the same physical page numbers,
  so the APU read the window instead (Halo, classic model). Memory model 2
  gives the image numbers of its own, which ends this.
- Read a device model's state in a live game with `cdbX64 -pvr` and a
  script file (`-cf`). When a global's name is shared by two models (the
  APU's and the GPU's `g_state`), cast its address to the type instead.
- A crash in the pushbuffer walk (`nv2a_pb_walk.c`) on an unmapped
  address: find out what it was walking before guarding the read. Print
  the walk's last commands and the words around the CALL or JUMP it
  followed. Halo's, under the segment scan (removed 2026-12-13), were map
  tag names: at each ring wrap the scan restarted at
  the lowest PUT ever seen, the freed pushbuffer of the title's first
  device, and a float 1.0 (`3F800000`) there reads as a JUMP.

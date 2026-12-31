# Running a game

Part of the [recompilation playbook](README.md).

## Runs

- Headless boot trace: `RECOMP_PB_EXEC=0 bin/<game>.exe --headless
  --seconds 60 > runs/rN-stdout.log 2> runs/rN-stderr.log`. Number runs;
  never overwrite one. `RECOMP_PB_EXEC=0` skips the software GPU; leave it
  out when testing rendering.
- `RECOMP_WATCHDOG_SECS=N` ends the run at N seconds whatever happens (a
  deadline, not a hang detector); set it a little above `--seconds`.
- Titles relaunch themselves to load levels. The child outlives the
  watchdog: wait for it to exit (or a deadline) before ending it, or the
  kill lands as the parent exits and the level never loads.
- The log says how the run is set up, what went wrong, and once a minute
  `[STATUS]`: frame rate, memory and threads. `RECOMP_BRINGUP=1` adds the
  routine lines: kernel calls, `[MEM]`, `[HEAP]`, `[CONTIG]`, `[CPU]`, `[IRQ]`,
  vblanks, sound and the GPU's reports.
- Give the user `cmd /c "bin\<game>.exe 2> runs\playN.log"` for a logged
  run from PowerShell 5.1. PowerShell's own `2>` is a pipe it drains
  slowly, and every line a thread writes waits on it: MechAssault's audio
  thread spent 57% of its time in `WriteFile` under a trace switch, and
  the sound broke up.
- Every game is linked with `xr_windowed()` and opens no console. With
  stderr redirected it logs there, as above; otherwise to `logs/<exe>.log`
  beside `bin/`, overwritten by the next start. Follow that one with
  `Get-Content logs\<exe>.log -Wait`. Typed at a prompt it returns at once and
  Ctrl+C does not end it: close its window.
- One run per command, in the background, measuring about 15 s at the
  spot. Read its log while it runs and end it once the answer is clear,
  good or bad. Chained runs report nothing for minutes after the result
  was plain in the first 30 seconds. Run a regression set only once the
  single check passes, still one run at a time.
- Mute scripted and headless runs: `RECOMP_AUDIO_MUTE=1` sets the master
  volume to 0 on the same XAudio2 clock, so timing does not change.
- Scripted runs use `RECOMP_SETTINGS=0`, so settings saved from play
  (`settings.ini` beside the exe) do not leak in.
- Run scripted tests from a renamed exe copy (`bin/<game>-t.exe`), so a
  `taskkill //IM` by image name cannot end a game someone is playing.
- Two copies run from one game folder share its emulated disk: the second
  cannot open the cache files (`ERROR_SHARING_VIOLATION` on
  `z:\cache00N.map`) and shows a black screen at a high frame rate. Check
  for another running copy (another session's tests) before blaming a build.
- Under Proton, a run started while another still uses the same prefix joins
  its wineserver. Ending the first run's systemd unit kills that server, and
  the second game hangs with nothing more in its log, or only `[CPU] thread N
  has been ready for 1 s; the CPU is with nobody`. The sign: its log has no
  `ntsync: up and running`. One prefix per run at a time; wait for the last
  unit to be gone first (2026-12-30, taken for a freeze of the game).
- Never run two replays of one game, or start that game during one:
  `route.py` takes every new process with the exe's name for its own and ends
  it with the replay.
- Clean up after each scripted or route run: delete its save copy, BMP
  dumps and scratch folders once read. Route runs once copied 5 GB of save
  partitions each and filled the disk.

## Saves and input

- Saves live in `saves/<game>/`, an emulated hard disk ignored by git. A
  save on disk changes where a scripted menu run lands (Splinter Cell:
  Start/A opens Load Checkpoint). Look at the frames before trusting a
  script; keep a copy of a useful save outside the repository.
- Getting through menus: replay a route (`tools/routes/route.py`, the
  `game-routes` skill): the presses someone made, at the delays they made
  them, from the route's own save copy, counted again from each relaunched
  process's start. It takes a picture at each press and puts the recorded
  and replayed ones side by side, to see where a run went another way.
  Driving a replay by what the screen shows was tried first and got stuck
  too often (animated menus, movies, fades): the screen is for diagnosis.
- Scripted input: `RECOMP_PAD_SCRIPT=8000:start,12000:a` (milliseconds,
  button). Its clock restarts in a relaunched process, so menu presses
  fire again in the level: use `RECOMP_PAD_SCRIPT=@file` and rewrite the
  file once stderr shows `relaunching the title`. Live input from another
  process: `RECOMP_PAD_LIVE=<file>`, append lines like `start:200` while
  it runs. Presses take a hold time and a stick fraction (`rright:600`,
  `rright@40`).

## Logs and frames

- Logs contain binary bytes: read them with `grep -a`, dedupe repeated
  lines with `awk '!s[$0]++'`. PowerShell 5.1's `>` writes UTF-16; convert
  with `iconv -f UTF-16LE -t UTF-8` before grepping.
- Read a crash log from the first anomaly, not from its end. After a
  `[CRASH]` the crashed thread sits in the handler and later lines are
  effects (Fable's ended in "no safe point" lines that blamed the newest
  code); search back for the first `[ICALL]`, `[ABI]` or `[UNIMPL]` line.
- Frame dumps are BMP; convert to PNG to view them (PowerShell:
  `[System.Drawing.Image]::FromFile(...).Save(..., [System.Drawing.Imaging.ImageFormat]::Png)`).
  They are game data: keep them out of every repository.
- What the window gets: `RECOMP_NV2A_VK_PRESENT_DUMP=<prefix>` writes
  every 120th picture to `<prefix>NNNN.bmp`.
- A frame's commands: F8 in the window captures a frame to
  `bin/capture-<n>.nvcap` (the developer options, F1, Frames, turn it on and set what a capture covers), and the
  toolkit's `nv2a-replay` draws it again offline, on Vulkan or the software
  executor ([debug-rendering.md](debug-rendering.md#replaying-a-capture)).
  To find an effect's draws,
  compare a capture where it is missing with one where it should show,
  against the reference video at the same moment.

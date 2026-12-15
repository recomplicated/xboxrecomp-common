---
name: game-routes
description: Get a recompiled Xbox game to a spot (a menu, a level, a cutscene) by replaying a recorded route of timed pad presses, instead of a hand-made pad script. Use before any scripted run that has to get through menus, for measuring runs at a spot, or when the user offers to record a route.
---

# Game routes

A route is the presses someone made through a game's menus and the time between them. The replay makes the same
presses after the same delays, through the toolkit's live pad file. It never waits on the screen: pictures are
taken at each press, recorded and replayed, only to see afterwards where a replay went another way.

The tool is `common/tools/routes/route.py`. Run it from the game repository's root with the
workspace's Python (`-I`). The game needs `config/route.cfg` (its `--help` shows the format), and a toolkit with
`RECOMP_NV2A_VK_SHOT` for the pictures (without it the route still plays, with no pictures).

## Getting to a spot

1. `route.py list` shows the game's routes. Routes made by the old screen-matching tool are listed as such: they
   cannot be played; ask the user to record them again.
2. `route.py play <name> [VAR=value ...]` runs the game in a window that never takes focus, moved off-screen,
   muted, from the route's own copy of the save, with saved renderer settings ignored
   (`RECOMP_NV2A_VK_SETTINGS=0`). `VAR=value` arguments go to the game: the switches of the run you want to
   measure. Exit status:
   - 0: every press was made, and the game ran the route's end time after the last one;
   - 2: a relaunch the route expects never came;
   - 3: the game exited on the way, with the end of its log printed.

   Options:
   - `--stretch 1.3` multiplies every wait, for a busy or slow machine.
   - `--after <s>` replaces the route's end time (how long it runs after the last press: the measuring time).
   - `--keep` leaves the game running; `--show` leaves the window where it opens (still without focus).
3. Run it in the background, one run per command. Its run folder (`runs/route-<name>-<n>`) holds `stderr.log`,
   the pad file, `shots/` and `sheet.png`.

## When a replay went wrong

- `sheet.png` in the run folder shows, press by press, the recorded picture (left) beside this run's (right). The
  first row where they differ is where it went another way.
- At the end it compares the last picture with the recording's and prints a warning when they are far apart. It
  never stops the run for it.
- Decide what happened:
  - A load took longer than when recorded, so the presses after it landed early: replay with `--stretch`, or
    lengthen that one `wait` in `route.txt` by hand.
  - Another screen came up (a dialog, a save already on disk): the route no longer fits the game. Ask the user
    to record it again.
  - A screen that never comes, a crash, a hang: a bug in the game or the port, which may be what you were
    looking for.

## Making routes

- **The user records.** Give them the PowerShell command, then wait for them to finish; they close the game when
  done:
  ```powershell
  cd C:\workspace\<game>; & "C:\Users\Sysadmin\AppData\Local\Programs\Python\Python312\python.exe" -I common\tools\routes\route.py record <name>
  ```
  - `--from <save folder>` starts from another save; the default is a copy of the game's own. `--mute`
    records without sound.
  - Their pad is read through XInput, so the keyboard is not recorded.
  - Tell them their own pace becomes the timing: waiting a second longer on each loading screen gives the replay
    a margin. After the last press, they stay as long as the measuring should last, then close the game: that
    time becomes the route's `end`.
  - Each press is written as it is released, so a crash keeps the route up to it.
- **By hand.** `route.txt` is plain text: `wait <s> press <button> <hold ms>  # note`, `relaunch` (the game
  restarted itself; the next wait counts from the new process's start) and `end <s>`. A wait counts from the last
  press, or from the game's start: when it first reads its pad (`PAD: live input from` in its log). Copy a save
  folder into the route's `save/`.
- **Label the presses.** `route.py show <name>` writes `sheet.png` in the route folder (four across, in press
  order, the end last). Look at it and add a `# what this screen is` note to each `wait` line; the replay prints
  them.

## Rules

- Routes live in `<workspace>/routes/<game>/`, outside every repository. Their saves and pictures are game data:
  never commit, upload or send them.
- `play` and `record` end only the processes they started (by PID), so a game the user is playing keeps running.
- Delete a run's save copy and shots once read (`runs/route-*`): saves can be gigabytes.

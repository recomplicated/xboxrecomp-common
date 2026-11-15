---
name: game-routes
description: Get a recompiled Xbox game to a spot (a menu, a level, a crash) by replaying a recorded route that waits for each screen, instead of a timed pad script. Use before any scripted run that has to get through menus, to reproduce a crash in the menus, or when the user offers to record a route.
---

# Game routes

A route is a path through a game's menus, recorded once and replayed by screen. Each press keeps a small picture of
the screen it was made on, and the replay waits for that screen before pressing. Timed pad scripts
(`RECOMP_PAD_SCRIPT`) press blindly, so a save on disk, a slow load or a dropped press sends them to the wrong
screen without telling anyone. Prefer a route.

The tool is `common/static-cling/tools/routes/route.py`. Run it from the game repository's root with the
workspace's Python (`-I`). The game needs `config/route.cfg` (its `--help` shows the format) and a renderer with
`XD3D_VK_THUMB`.

## Getting to a spot

1. `route.py list` shows the routes the game has.
2. `route.py play <name>` runs headless and muted. It starts from the route's own copy of the save, so it never
   touches `saves/`. Each step prints how long its screen took and how close the match was. Exit status:
   - 0: it arrived;
   - 2: it got stuck;
   - 3: the game exited on the way, with the end of its log printed.

   Options:
   - `--after <s>` keeps the game running after the last press (default 10).
   - `--keep --window` hands a running window to the user.
   - `VAR=value` arguments go to the game, for the debugging variables of the run you want.
3. Run it in the background. Its run folder (`runs/route-<name>-<n>`) holds `stderr.log`, the pad file and the last
   thumbnail.

## When it gets stuck

- `stuck.png` in the run folder shows the screen it waited for (left) beside the screen shown (right). A full frame
  goes to `capture.txt-frame_<pid>_<n>.bmp`; convert it to PNG to look at it.
- Decide what happened:
  - Another screen came up, such as a dialog or a different save state: the route no longer fits the game. Re-record
    it, or ask the user to.
  - Same screen, but the closest match is just above the 1% limit: something on it animates and the mask missed it.
    Re-record; standing on the screen for a second before pressing gives the mask time to learn what moves.
  - A screen that never comes: that's a bug in the game or the port, which is what you were looking for.
- Never fall back to a blind timed script to get past it.

## Making routes

- **The user records.** This is best for anything long, and for crashes they have seen. Give them the PowerShell
  command, then wait for them to finish; they close the game when done:
  ```powershell
  cd C:\workspace\<game>; & "C:\Users\Sysadmin\AppData\Local\Programs\Python\Python312\python.exe" -I common\static-cling\tools\routes\route.py record <name>
  ```
  - `--from <save folder>` starts from another save. The default is a copy of the game's own.
  - Their pad is read through XInput, so the keyboard is not recorded.
  - Tell them to wait 1-2 s on each screen before pressing, including the first frame of a movie they skip:
    the replay matches what stood still that long. Fast presses replay by time and are less reliable.
  - Each press is saved as it is released, so a crash keeps the route up to it.
- **You record.** For short menu routes, use
  `route.py record <name> --script "8000:start,12000:a"`. It runs headless; the clock starts at the first frame,
  and the game is closed `--after` seconds after the last press. Then check the route with `play`: a scripted
  recording is only as good as the timeline that made it.
- **Label the screens.** After recording, `route.py show <name>` writes `png/sheet.png` (four across, in step order).
  Look at it and add a `# what this screen is` note to each step in `route.txt`. The replay prints these notes,
  which makes a stuck report readable.

## Rules

- Routes live in `<workspace>/routes/<game>/`, outside every repository. Their saves and pictures are game data:
  never commit, upload or send them.
- `play` and `record` end only the processes they started, so a game the user is playing keeps running. The
  routes' runs are muted unless `--sound` is given.
- A route replays with the renderer settings it was recorded with (its `xd3d.ini`, at its internal scale). Widescreen
  and the like change the pictures, so keep the route's copy.

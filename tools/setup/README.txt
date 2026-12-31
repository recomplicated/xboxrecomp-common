{name}, version {version}

Builds and runs the game natively on this PC from your own disc. There is no
game data in this download.

You need
  - 64-bit Windows 10 (1803 or later) or 11, or Linux with Steam's Proton
    (new: see Linux below)
  - a graphics card with a driver from 2023 or later: an NVIDIA GTX 900 series,
    an AMD RX 400 or newer. Older Intel built-in graphics do not work
  - an image (.iso) of your own disc, or its unpacked folder
  - an SSD with about 5 GB free
  - an internet connection: setup downloads about 240 MB of build tools

Install
  1. Unpack this zip to a folder of its own.
  2. Start {program}, choose your disc image (or drag it onto the window)
     and press Install. It takes a few minutes, and installs nothing outside
     this folder. If Windows warns that it came from the internet, choose
     More info, then Run anyway.
  3. Press Continue: the game's own window opens, where you can change the
     settings before you press Play. From then on, start the game with the
     same {program}, or the desktop shortcut setup makes. The first
     start compiles shaders for the settings chosen, for about half a minute
     on an older PC. So does the first one after a driver update.

Linux
  Setup and the game run under Steam's Proton. Support is new and has had
  little testing: please report what you find.
  1. Have Steam, with a Proton version installed (Library, Tools).
  2. Start setup-linux.sh in this folder. If a text editor opens instead,
     right-click it and choose to run it, or run it in a terminal.
  3. Install as above. Browse shows your Linux folders on drive Z:.
  4. Press Finish: the game is now in your Steam library. Play from there, and
     update it with the Update button in its window.
  If the game does not show up in Steam, choose Games, Add a Non-Steam Game,
  and add {program}. If Steam will not start it, choose a
  Proton version in its Properties, under Compatibility.
  With the Flatpak version of Steam, setup ends with two steps to do yourself:
  let Steam open the game's folder, and add the game to Steam.

Playing
  {program} opens a window with Play, the graphics
  settings, the keyboard keys, sound and rumble, the saves and help. In the
  game, press Esc, or Back and Start together on the pad, for its settings
  menu.
{textures}
Folders
  game-data\     the unpacked disc
  bin\           the game, its settings and its shader cache
  saves\         your saves: keep this one. An emulated Xbox hard disk: its
                 files say 5 GB but take up almost nothing, until a plain
                 copy writes them out in full. The game's window copies
                 saves from another install, on its Saves tab
  saves-backup\  copies of saves\ from before each update, copy or restore
  logs\          what setup and the last run of the game printed
  build\         tools and intermediate files: safe to delete once the game runs
  source\        all the code, the licences included, and in xbtools\
                 the programs that turn the game's code into C, ready built

If setup fails
  Send logs\setup.log with your report. It has everything setup printed and
  this PC's Windows version, processor, memory and graphics card. It may
  contain folder names.

New version
  The game's window says when there is one. Press Update there: setup opens and
  shows what is new. Its Update button downloads it, backs up your saves to
  saves-backup\, replaces the code and rebuilds the game. game-data\, saves\
  and your settings stay.
  By hand: delete source\, unpack the new zip over this folder and start
  {program}.
  To repair the game: Help, Repair or update.

An unofficial fan project, not affiliated with or endorsed by the game's
publisher or developer.

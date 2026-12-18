{name}, version {version}

Builds and runs the game natively on this PC from your own disc. There is no
game data in this download.

You need
  - 64-bit Windows 10 (1803 or later) or 11
  - a graphics card with a driver from 2023 or later: an NVIDIA GTX 745, an
    AMD RX 400 or newer. Older Intel built-in graphics do not work
  - an image (.iso) of your own disc, or its unpacked folder
  - an SSD with about 5 GB free
  - an internet connection: setup downloads about 240 MB of build tools

Install
  1. Unpack this zip to a folder of its own.
  2. Drag the disc image onto setup.cmd. It takes a few minutes, and installs
     nothing outside this folder.
     If Windows warns that setup.cmd came from the internet, choose to run it.
  3. Start the game with the exe named after it, which setup puts next to
     setup.cmd (it starts bin\{id}.exe). A shortcut to either works too.
     The first start compiles shaders, for about half a minute on an older
     PC. So does the first one after a driver update.

Folders
  game-data\   the unpacked disc
  bin\         the game, its settings and its shader cache
  saves\       your saves: keep this one
               (an emulated Xbox hard disk: its files say 5 GB but take up
               almost nothing, until a copy writes them out in full)
  logs\        what setup and the last run of the game printed
  build\       tools and intermediate files: safe to delete once the game runs
  source\      all the code, the licences included

If setup fails
  Send logs\setup.log with your report. It has everything setup printed and
  this PC's Windows version, processor, memory and graphics card. It may
  contain folder names.

New version
  Delete source\, unpack the new zip over this folder and run setup.cmd again.
  game-data\, saves\ and your settings stay.

An unofficial fan project, not affiliated with or endorsed by the game's
publisher or developer.

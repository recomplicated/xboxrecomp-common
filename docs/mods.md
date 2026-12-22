# Mods: design

Status: design, 2026-12-19. Nothing here is built yet except the
proof of concept in Fourth Degree Burns (below).

A mod changes how a game plays: a tuning value, a rule, a mode. Players turn
mods on and off in the launcher. Mods are off by default; a few, chosen one by
one, are on by default because nearly every player wants them (MechAssault's
widescreen view, for one). A game with no mods on is the original. Mods never
change a file on disk.

## Proof of concept

Fourth Degree Burns (Burnout Revenge), 2026-12-19, uncommitted: no traffic
checking outside Traffic Attack and Crash, the idea of "Disable Traffic Check -
Regular modes only" from Burnout Re-Balanced (PS2), found again in the Xbox
code.

- The value: a named tuning value, "Minimum closing speed to check traffic
  (MPH)", 75. The game loads its tuning file from the disc once at startup
  and copies the values into place when an event loads.
- As a data patch: 3500 in that file turned traffic checking off in every
  mode (tested in play).
- As a code mod: a wrapper around the game's traffic-check function raises
  the value for that call only, unless the current event type is Traffic
  Attack or Crash (asked of the game's mode object). Tested in play: Race and
  Burning Lap off, Traffic Attack kept. The addresses are in the game's
  `src/rebalance.c`.

## Two kinds

| | Data patch | Code mod |
|---|---|---|
| Changes | bytes the game reads from its disc files | anything: rules, per-mode behaviour |
| Written as | a few lines of text in the game's mod list | C in the game repository |
| Cost to add | no regen, no build beyond the list | regen and build, its own testing |
| Per mode | no: it applies wherever the game uses the value | yes |
| Shared support | one toolkit mechanism, tested once | each mod is its own code |

Keep both. Data patches make a value tweak cost a line; code mods do what
data cannot. A code mod may also set values itself (the proof of concept
does).

## What the player sees

- The launcher gets a **Mods** tab when the game has any mods: a checkbox per
  mod with its name, a short description, its credit, a note when it is on by
  default and one when it affects saves; **Defaults** puts every tick back as
  the game ships it, **All off** unticks them all. Changed only while the game
  is closed, like the other start-up settings; never in game (see Decided).
- The game's settings menu (Esc) gets a **Mods** tab while any mod is on: each
  mod that is on, with a number box for each of its values. Typed, or stepped
  with left and right; its help gives the game's own value, the mod's default,
  the range and when a change takes effect. Kept in `settings.ini` at once.
- Setup has no mods step. It builds every code mod into the exe (each as its
  default until switched), so turning a mod on or off never needs a rebuild.
- The original game is "all mods off". There is no backup or restore, because
  nothing on disk is ever changed.

## The mod list

Each game declares its mods in `config/mods.ini` in its repository. INI, as
`settings.ini`. One section per mod; the section name is its id.

```ini
[no_traffic_check]
name   = No traffic checking in races
text   = Hitting traffic from behind wrecks you, as in Burnout 3. Traffic Attack and Crash are unchanged.
credit = Idea: Burnout Re-Balanced by Deiman (PS2)
kind   = code

[cheaper_checks]
name   = Traffic checks at any speed
text   = ...
credit = ...
kind   = data
patch  = D:\Data\tuning.bin 0x1234 00009642 00000000
saves  = no
```

- `kind = code`: the game's C asks `xr_mod_on("no_traffic_check")`.
- `kind = data`: one `patch` line per change: the disc path, the file offset,
  the original bytes, the new bytes (hex, same length). A mod may have
  several.
- `value = <name> <int|float> <game> <mod> <lowest> <highest> | <label> |
  <help>`, code mods only, none or more: a number the player may tune in the
  Mods tab. The game's C reads it with `xr_mod_value("id", "name")` each time
  it uses it, so a change applies when the code next runs; the help says when.
- `saves = yes` when a mod changes what is written to saves (scores,
  unlocks); the launcher says so.
- `default = on` for a mod that is on until the player turns it off: decided
  mod by mod, for fixes nearly every player wants (MechAssault's widescreen
  view, which today is its own switch, would become one). Off when left out.
- The build turns the list into a table compiled into the exe (common's
  CMake), so the exe alone answers the launcher and nothing reads the list at
  run time.

## Settings

- `bin\settings.ini` gets a `[mods]` section: `no_traffic_check = on`, or
  `= off`. A mod left out is as its default, so the launcher writes only the
  mods a player set away from their default. A value is `id.name = 4`, written
  only when it differs from the mod's default; one outside its range is
  logged and the default used.
- `RECOMP_MODS=no_traffic_check,cheaper_checks` turns those mods on for one run
  and every other off, default-on ones too (`RECOMP_MODS=` for none). Scripted
  runs use `RECOMP_SETTINGS=0`, which reads no `[mods]`: without `RECOMP_MODS`
  they get each mod's default.
- The exe's answer to `--settings` gains one line per mod
  (`mod\tid\tname\ttext\tcredit\tsaves`), as the graphics settings and keys
  reach the launcher now.

## Data patches: how the toolkit applies them

In the toolkit's file layer (`src/kernel/kernel_file.c`), game-neutral; the
game hands it the enabled patches at start, before the title runs.

1. **Open.** When the title opens a file on the disc (`D:`) that a patch names
   (case-insensitive path), the toolkit reads the original bytes at each
   patch's offset from the host file and compares. All match: the handle is
   marked patched. Any mismatch (another disc version, a damaged file): the
   whole mod is refused for this run and logged; the game runs without it.
2. **Read.** `xbox_NtReadFile` reads as now, at `ByteOffset` or at the
   handle's current position (taken before the read), then overwrites the part
   of the buffer that falls inside each patch's range. Partial overlaps and
   reads across several patches are fine; every read of a patched spot gets
   the same bytes.
3. **Close.** The mark goes with the handle, before the value can be reused
   (as `cache_vol_take` does now).

Limits:

- Only bytes as they are on disc. Data the game unpacks or decompresses is
  out of reach of a byte patch: that is a code mod.
- Same length only: a patch never inserts or removes bytes, and never reaches
  past the end of the file (refused).
- Disc reads only. A title that copies a disc file to its cache partition
  (`Z:`) would keep a patched copy after the mod is turned off. When writing
  a data patch, check the file is read from `D:` (the file log,
  `[FILE] D:\...`); a file the title caches needs a code mod.
- `NtReadFileScatter` is a stub in the toolkit today; a title that reads a
  patched file that way gets no patch (logged once if it happens).

## Logs and problem reports

- At start: `[MODS] on: no_traffic_check` (or `none`), then one line per
  refused patch with the file, the offset and the bytes found.
- The launcher's problem report lists the mods that were on, so a report
  never hides one.

## Conflicts

- Two data patches on overlapping bytes of one file: the second mod is
  refused at start and logged. The launcher could grey it out later; not in
  the first version.
- Two code mods wrapping one function do not link: caught when the mod is
  written, never by a player.

### Risk for later: rebalancing mods from many people

An on/off mod that changes one behaviour (no traffic checking) is easy to
take as a pull request and offer in the launcher. Mods that rebalance the
game (car speeds, boost, aftertouch) are harder: several people will want
to change the same values or the same functions in different ways, and
each pull request then has to be weighed against the others.

- Two data patches on one value cannot both be on: the second is refused.
  With many of them, players meet that refusal often.
- Two code mods wrapping one function have to be merged into one by hand.
- Keeping each mod apart as a diff, applied before the build, avoids the
  link clash but makes every build and every mix of mods a different
  program to test.

How much of a problem this becomes depends on how many people write mods.
Not solved now (user's call, 2026-12-19); things to weigh if it happens:
one maintained pack per kind of rebalance instead of many small mods, mods
naming the mods they cannot be on with (greyed out in the tab), or taking
only on/off mods as pull requests.

## Credit and licences

- Every mod names where its idea came from. A port that finds the values
  again on the Xbox copies nothing; still ask the original author before
  presenting it as theirs.
- Never copy code or text from a source without a licence that allows it
  (Burnout Re-Balanced has none in its repository).

## Where the pieces go

| Piece | Repository |
|---|---|
| File-layer patching, its tests | toolkit `integration` (one commit, test-all, re-pin all games) |
| `config/mods.ini` to compiled table, `xr_mod_on()`, `[mods]`, `RECOMP_MODS`, `--settings` lines, `[MODS]` log | common |
| Mods tab, problem report | common (`xr_launcher.c`) |
| The mods themselves | each game |
| How to find a value and write a mod | common, a playbook topic |

## Order

1. Toolkit: the data patch layer and its tests (read at an offset, at the
   current position, partial overlap, two patches in one read, end of file,
   mismatch refused, a reused handle value).
2. Common: the mod list, settings, variable, `--settings` lines and log.
3. Common: the launcher's Mods tab and problem report.
4. Re-pin the games; Fourth Degree Burns moves the proof of concept to
   `config/mods.ini` and `xr_mod_on()`.
5. Playbook: writing a mod (finding a value, the cache check, testing it in a
   Race and in the modes it must leave alone).

## Decided

- Mods are never switchable in game (user, 2026-12-19): only in the
  launcher, taking effect from a start. A switch mid-game would need every
  mod tested at every point it could be flipped.
- A mod's values are tuned in game, in the settings menu's Mods tab, which
  lists the mods that are on, values or not (user, 2026-12-21). A plain number
  box with what the game and the mod use; a value in a data patch stays fixed
  (Burnout Revenge's boost mod) until it is made a code mod.
- Mods from other people are welcome as pull requests to the game's
  repository (user, 2026-12-19). Proposed for what a pull request brings:
  the `config/mods.ini` entry with its credit, the modes it was played in
  (and those it must leave alone), and for a data patch, that the file is
  read from `D:`.
- The launcher's tab is called Mods (user, 2026-12-19).

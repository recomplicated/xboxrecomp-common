# Engine notes

Part of the [recompilation playbook](README.md).

## Unreal Engine 2 (the Splinter Cell trilogy)

- Strings are UTF-16; `TArray` is `{Data, Num, Max}`; `FMallocXbox`
  indexes 64 KB pools by address bits 16-23, so `NtAllocateVirtualMemory`
  must return 64 KB-aligned addresses. The engine throws a `TCHAR*` for
  every missing package and expects the catch.
- Unreal per-frame logic is UnrealScript in the level `.lin` files.
  `tools/ue2/` decompresses them (outside every repository: game data),
  lists a class's functions and disassembles bytecode. Fix script
  behaviour natively from the game's repository by overriding the native
  the statement calls (the GNatives table; `recomp_lookup_manual`),
  matched on the bytecode at the frame's code pointer and the property's
  FName, never by patching scripts.

## XNet

- XNet starts at boot when the toolkit reports an Ethernet link
  (`PhyGetLinkState`); with a link, network-library bugs surface during
  startup. Games default to no link.

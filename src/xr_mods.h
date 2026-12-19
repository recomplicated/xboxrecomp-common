/*
 * Player mods (docs/mods.md): the game's list (config/mods.ini, compiled in by
 * tools/mods.py), which of them are on, and the data patches handed to the
 * toolkit. A mod is as its list says (default = on, or off) unless settings.ini's
 * [mods] says "id = on" or "id = off"; RECOMP_MODS lists the ones on for one run
 * and no others (RECOMP_MODS=a,b; RECOMP_MODS= for none).
 * Mods take effect from a start, never while the game runs.
 */
#ifndef XR_MODS_H
#define XR_MODS_H

#include <stdio.h>

typedef struct {
    const char *file;                   /* on the disc, D:\... */
    unsigned long long offset;
    unsigned length;
    const unsigned char *original, *replacement;
} XrModPatch;

typedef struct {
    const char *id, *name, *text, *credit;
    int code, saves;                    /* code: the game's C asks xr_mod_on */
    int default_on;                     /* on until the player turns it off */
    const XrModPatch *patches;
    int patch_count;
} XrMod;

extern const XrMod xr_mod_table[];
extern const int xr_mod_count;

/* Whether the mod is on for this run. An id the list lacks is a bug in the
 * game's code: said once in the log, and off. */
int xr_mod_on(const char *id);

/* Reads which mods are on, logs them ([MODS] on: ...) and hands the data
 * patches to the toolkit. Before the title starts: xr_defaults_common() calls
 * it. */
void xr_mods_start(void);

/* The launcher's lines (--settings): mod<TAB>id<TAB>name<TAB>text<TAB>credit
 * <TAB>saves<TAB>default, the last two yes or no / on or off, one per mod. */
void xr_mods_describe(FILE *out);

#endif /* XR_MODS_H */

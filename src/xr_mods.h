/*
 * Player mods (docs/mods.md): the game's list (config/mods.ini, compiled in by
 * tools/mods.py), which of them are on, and the data patches handed to the
 * toolkit. A mod is as its list says (default = on, or off) unless settings.ini's
 * [mods] says "id = on" or "id = off"; RECOMP_MODS lists the ones on for one run
 * and no others (RECOMP_MODS=a,b; RECOMP_MODS= for none).
 * Mods are turned on and off from a start, never while the game runs; a mod's
 * values (config/mods.ini's value lines) are tuned in the settings menu's Mods tab
 * while it runs, and kept in [mods] as id.name = value.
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
    const char *name, *label, *help;
    int whole;                          /* int, else float */
    double game, mod, lowest, highest;  /* the game's own, the mod's default */
} XrModValue;

typedef struct {
    const char *id, *name, *text, *credit;
    int code, saves;                    /* code: the game's C asks xr_mod_on */
    int default_on;                     /* on until the player turns it off */
    const XrModPatch *patches;
    int patch_count;
    const XrModValue *values;
    int value_count;
} XrMod;

extern const XrMod xr_mod_table[];
extern const int xr_mod_count;

/* Whether the mod is on for this run. An id the list lacks is a bug in the
 * game's code: said once in the log, and off. */
int xr_mod_on(const char *id);

/* One of the mod's values as in use now: the player's, else the mod's default. It
 * may change at any time while the game runs (the Mods tab). A name the list lacks
 * is a bug in the game's code: said once in the log, and 0. */
double xr_mod_value(const char *id, const char *name);

/* Reads which mods are on, logs them ([MODS] on: ...) and hands the data
 * patches to the toolkit, and the values of those on to the Mods tab. Before the title starts: xr_defaults_common() calls
 * it. */
void xr_mods_start(void);

/* The launcher's lines (--settings): mod<TAB>id<TAB>name<TAB>text<TAB>credit
 * <TAB>saves<TAB>default, the last two yes or no / on or off, one per mod. */
void xr_mods_describe(FILE *out);

#endif /* XR_MODS_H */

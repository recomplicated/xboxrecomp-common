/*
 * The environment defaults every recompiled game sets in main(), before the
 * toolkit reads any of them: the playbook's "Defaults in main.c" table
 * (docs/playbook/new-title.md). The environment always wins: each is set only
 * when the variable is unset.
 *
 * Use: in main(), set the title's own switches first with xr_default() (a
 * different value for a common one, such as two pads), then call
 * xr_defaults_common(headless).
 */
#ifndef XR_DEFAULTS_H
#define XR_DEFAULTS_H

/* Set name to value unless the environment has it. presence_only: the
 * toolkit only tests whether the variable exists, so "0" in the environment
 * is removed, and NAME=0 turns the switch off as for any other. */
void xr_default(const char *name, const char *value, int presence_only);

/* The defaults every game shares. headless: no window (--headless). */
void xr_defaults_common(int headless);

#endif /* XR_DEFAULTS_H */

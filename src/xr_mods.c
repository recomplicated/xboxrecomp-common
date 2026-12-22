/* Player mods: which are on, and the data patches handed to the toolkit (xr_mods.h). */
#include "xr_mods.h"
#include "kernel.h"                         /* xbox_file_patch_add */
#include "../platform/xr_settings.h"        /* beside kernel.h's folder in the toolkit */
#include "../nv2a_vk/nv2a_vk_mods.h"        /* the settings menu's Mods tab */

#include <stdlib.h>
#include <string.h>
#include <windows.h>

static unsigned char *s_on;                 /* one per mod */
static double **s_value;                    /* per mod, one per value: what is in use */
static int s_started;

static int find(const char *id, size_t n)
{
    int i;
    for (i = 0; i < xr_mod_count; i++)
        if (strlen(xr_mod_table[i].id) == n && !_strnicmp(xr_mod_table[i].id, id, n))
            return i;
    return -1;
}

/* RECOMP_MODS=a,b: these and no others, for one run. */
static void from_variable(const char *list)
{
    const char *p = list;

    while (*p) {
        size_t n = strcspn(p, ", ");
        int i = n ? find(p, n) : -1;
        if (i >= 0)
            s_on[i] = 1;
        else if (n)
            fprintf(stderr, "[MODS] RECOMP_MODS: no mod %.*s in this game\n", (int)n, p);
        p += n;
        p += strspn(p, ", ");
    }
}

static void from_settings(void)
{
    char value[16];
    int i;

    for (i = 0; i < xr_mod_count; i++) {
        s_on[i] = (unsigned char)xr_mod_table[i].default_on;
        if (!xr_setting_get("mods", xr_mod_table[i].id, value, sizeof value))
            continue;
        if (!_stricmp(value, "on"))
            s_on[i] = 1;
        else if (!_stricmp(value, "off"))
            s_on[i] = 0;
        else
            fprintf(stderr, "[MODS] settings.ini: %s = %s is neither on nor off: %s, its default\n",
                    xr_mod_table[i].id, value, s_on[i] ? "on" : "off");
    }
}

static const char *number(char *out, size_t n, double v, int whole)
{
    snprintf(out, n, whole ? "%.0f" : "%.9g", v);
    return out;
}

/* A value is written whole, so the game's thread never reads half of one. */
static void value_set(int mod, int i, double v)
{
    LONG64 bits;

    memcpy(&bits, &v, sizeof bits);
    InterlockedExchange64((volatile LONG64 *)&s_value[mod][i], bits);
}

/* [mods] id.name = number, within the value's range; else the mod's default. */
static void values_read(int mod)
{
    const XrMod *m = &xr_mod_table[mod];
    char key[128], text[64], *end;
    int i;

    for (i = 0; i < m->value_count; i++) {
        const XrModValue *v = &m->values[i];
        double x = v->mod;

        snprintf(key, sizeof key, "%s.%s", m->id, v->name);
        if (xr_setting_get("mods", key, text, sizeof text)) {
            double got = strtod(text, &end);
            if (end != text && !*end && got >= v->lowest && got <= v->highest
                && (!v->whole || got == (double)(long long)got))
                x = got;
            else
                fprintf(stderr, "[MODS] settings.ini: %s = %s is not a%s number from %g "
                        "to %g: %g, the mod's\n", key, text, v->whole ? " whole" : "",
                        v->lowest, v->highest, v->mod);
        }
        value_set(mod, i, x);
        if (x != v->mod)
            fprintf(stderr, "[MODS] %s = %s\n", key, number(text, sizeof text, x, v->whole));
    }
}

/* The Mods tab's: kept in settings.ini at once, or taken out when it is the mod's. */
static void value_changed(void *ctx, int i, double v)
{
    int mod = (int)(intptr_t)ctx;
    const XrMod *m = &xr_mod_table[mod];
    char key[128], text[64];

    value_set(mod, i, v);
    snprintf(key, sizeof key, "%s.%s", m->id, m->values[i].name);
    number(text, sizeof text, v, m->values[i].whole);
    xr_settings_set("mods", key, v == m->values[i].mod ? NULL : text);
    xr_settings_write();
    fprintf(stderr, "[MODS] %s = %s (Mods tab)\n", key, text);
    fflush(stderr);
}

/* A mod that is on, with its values, into the Mods tab. */
static void tab_add(int mod)
{
    const XrMod *m = &xr_mod_table[mod];
    NV2aVkModValue *shown = NULL;
    int i;

    if (m->value_count) {
        shown = (NV2aVkModValue *)calloc((size_t)m->value_count, sizeof *shown);
        if (!shown)
            return;
        for (i = 0; i < m->value_count; i++) {
            const XrModValue *v = &m->values[i];
            NV2aVkModValue s = { v->label, v->help, v->whole, v->lowest, v->highest,
                                 v->game, v->mod };
            shown[i] = s;
        }
    }
    nv2a_vk_mods_add(m->name, m->text, shown, m->value_count, s_value[mod], value_changed,
                     (void *)(intptr_t)mod);
}

void xr_mods_start(void)
{
    const char *list = getenv("RECOMP_MODS");
    int i, j, any = 0;

    if (s_started)
        return;
    s_started = 1;
    s_on = (unsigned char *)calloc(xr_mod_count ? xr_mod_count : 1, 1);
    s_value = (double **)calloc(xr_mod_count ? xr_mod_count : 1, sizeof *s_value);
    if (!s_on || !s_value)
        return;
    for (i = 0; i < xr_mod_count; i++) {
        s_value[i] = (double *)calloc(xr_mod_table[i].value_count + 1, sizeof **s_value);
        if (!s_value[i])
            return;
    }
    if (list)
        from_variable(list);
    else
        from_settings();

    fprintf(stderr, "[MODS] on:");
    for (i = 0; i < xr_mod_count; i++)
        if (s_on[i]) {
            fprintf(stderr, "%s %s", any ? "," : "", xr_mod_table[i].id);
            any = 1;
        }
    fprintf(stderr, "%s%s\n", any ? "" : " none", list ? " (RECOMP_MODS)" : "");

    for (i = 0; i < xr_mod_count; i++) {
        const XrMod *m = &xr_mod_table[i];
        values_read(i);
        if (!s_on[i])
            continue;
        tab_add(i);
        for (j = 0; j < m->patch_count; j++) {
            const XrModPatch *p = &m->patches[j];
            xbox_file_patch_add(m->id, p->file, p->offset, p->original, p->replacement,
                                p->length);
        }
    }
    fflush(stderr);
}

int xr_mod_on(const char *id)
{
    int i = id ? find(id, strlen(id)) : -1;

    if (i < 0) {
        static int said;
        if (!said++)
            fprintf(stderr, "[MODS] the game asked for %s, which config/mods.ini lacks\n",
                    id ? id : "(null)");
        return 0;
    }
    if (!s_started)
        xr_mods_start();
    return s_on && s_on[i];
}

double xr_mod_value(const char *id, const char *name)
{
    int i = id ? find(id, strlen(id)) : -1, j;

    if (!s_started)
        xr_mods_start();
    if (i >= 0 && name && s_value && s_value[i])
        for (j = 0; j < xr_mod_table[i].value_count; j++)
            if (!_stricmp(xr_mod_table[i].values[j].name, name))
                return *(volatile double *)&s_value[i][j];
    {
        static int said;
        if (!said++)
            fprintf(stderr, "[MODS] the game asked for %s.%s, which config/mods.ini lacks\n",
                    id ? id : "(null)", name ? name : "(null)");
    }
    return 0.0;
}

void xr_mods_describe(FILE *out)
{
    int i;
    for (i = 0; i < xr_mod_count; i++) {
        const XrMod *m = &xr_mod_table[i];
        fprintf(out, "mod\t%s\t%s\t%s\t%s\t%s\t%s\n", m->id, m->name, m->text, m->credit,
                m->saves ? "yes" : "no", m->default_on ? "on" : "off");
    }
}

/* Player mods: which are on, and the data patches handed to the toolkit (xr_mods.h). */
#include "xr_mods.h"
#include "kernel.h"                         /* xbox_file_patch_add */
#include "../platform/xr_settings.h"        /* beside kernel.h's folder in the toolkit */

#include <stdlib.h>
#include <string.h>

static unsigned char *s_on;                 /* one per mod */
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

void xr_mods_start(void)
{
    const char *list = getenv("RECOMP_MODS");
    int i, j, any = 0;

    if (s_started)
        return;
    s_started = 1;
    s_on = (unsigned char *)calloc(xr_mod_count ? xr_mod_count : 1, 1);
    if (!s_on)
        return;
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
        if (!s_on[i])
            continue;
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

void xr_mods_describe(FILE *out)
{
    int i;
    for (i = 0; i < xr_mod_count; i++) {
        const XrMod *m = &xr_mod_table[i];
        fprintf(out, "mod\t%s\t%s\t%s\t%s\t%s\t%s\n", m->id, m->name, m->text, m->credit,
                m->saves ? "yes" : "no", m->default_on ? "on" : "off");
    }
}

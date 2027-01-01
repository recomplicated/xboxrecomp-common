/*
 * The release folder's "<title>.exe", the one program players start: a window to
 * start the game from, with the settings that take effect from a start, the saves
 * and help. Until this version of the game is built, and with --setup or another of
 * its arguments, it is setup instead (tools/setup/setup.c). tools/release.py builds
 * both into it; XR_GAME_EXE is the game's file name in bin\.
 *
 * Everything it sets is in bin\settings.ini, which the game reads itself (the
 * toolkit's xr_settings.h): the graphics settings, as the game describes them
 * (bin\<game>.exe --settings, nv2a_vk_settings_describe()), in [video], which its
 * in-game menu writes too; keyboard and rumble in [input], sound in [sound], and
 * the mods the player turned on in [mods] (the game lists its mods in the same
 * answer; the Mods tab is there only when it has any; docs/mods.md).
 * Nothing is changed while the game runs.
 *
 * A game that has bin\<game>-textures.exe (xr_textures() in cmake/recomp-game.cmake)
 * gets a Textures tab: it runs that program, which makes the upscaled textures in
 * bin\upscaled, shows its lines, and counts the files there. Ended at any time, the
 * program goes on from there the next time.
 *
 * With arguments it starts the game at once and passes them on (--play alone:
 * none), as before it had a window. For a game launcher (RECOMPLAUNCHER=1) it then
 * stays until the game ends, and ends with its exit code.
 */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#include <windows.h>
#include <commctrl.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#include "../tools/setup/files.h"
#include "../tools/setup/window.h"
#include "xr_ini.h"            /* the toolkit's: settings.ini's text, as the game reads it */

#define WIDEN2(s) L##s
#define WIDEN(s) WIDEN2(s)

enum {
    ID_UPDATE = 100, ID_TABS, ID_PLAY, ID_CLOSE, ID_DEFAULTS, ID_KEYBOARD, ID_SOUND, ID_RUMBLE,
    ID_OPEN_SAVES, ID_COPY_SAVES, ID_BACKUPS, ID_RESTORE, ID_OPEN_BACKUPS, ID_LOGS, ID_REPORT,
    ID_README, ID_CACHE, ID_REPAIR, ID_PAGE, ID_MODS, ID_MODS_OFF, ID_MODS_DEFAULTS, ID_TEX_MAKE, ID_TEX_DELETE,
    ID_TEX_USE, ID_ROW = 200
};
enum { PAGE_GRAPHICS, PAGE_TEXTURES, PAGE_CONTROLS, PAGE_MODS, PAGE_SAVES, PAGE_HELP, PAGES };
#define WM_APP_LATEST (WM_APP + 1)      /* lParam: the newer version's number, malloc'd */
#define WM_APP_TEX_LINE (WM_APP + 2)    /* lParam: a line of the textures' program, malloc'd */
#define WM_APP_TEX_END (WM_APP + 3)     /* wParam: its exit code */
#define TIMER_RUNNING 1

/* ---- the folder ---- */

static wchar_t g_root[MAX_PATH];        /* the release folder, ending in \ */
static wchar_t g_exe[MAX_PATH];         /* bin\<game>.exe */
static wchar_t g_name[256] = L"The game";
static wchar_t g_release[64], g_version[64], g_repo[256];
static char g_release8[64];
static wchar_t g_texexe[MAX_PATH];      /* bin\<game>-textures.exe, or empty: it has none */
static wchar_t g_tex_time[128];         /* how long that takes, from config\setup.json */
static int g_tex_mb;                    /* and the disk space */
static char g_tex_version[17];          /* of the sets it makes; empty: it did not say */

static void path(wchar_t *out, const wchar_t *format, ...)
{
    va_list args;

    va_start(args, format);
    _vsnwprintf(out, MAX_PATH, format, args);
    out[MAX_PATH - 1] = 0;
    va_end(args);
}

/* A whole file, NUL-terminated; NULL if it cannot be read. */
static char *read_file(const wchar_t *name, DWORD *size)
{
    HANDLE f = CreateFileW(name, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           NULL, OPEN_EXISTING, 0, NULL);
    LARGE_INTEGER n;
    char *text = NULL;
    DWORD got = 0;

    if (f == INVALID_HANDLE_VALUE)
        return NULL;
    if (GetFileSizeEx(f, &n) && n.QuadPart < (64 << 20) && (text = malloc((size_t)n.QuadPart + 1))
        && ReadFile(f, text, (DWORD)n.QuadPart, &got, NULL))
        text[got] = 0;
    else {
        free(text);
        text = NULL;
    }
    CloseHandle(f);
    if (size)
        *size = got;
    return text;
}

static void widen(const char *s, wchar_t *out, int n)
{
    if (!MultiByteToWideChar(CP_UTF8, 0, s, -1, out, n))
        out[0] = 0;
    out[n - 1] = 0;
}

/* A program holds its exe open while it runs. */
static BOOL runs(const wchar_t *exe)
{
    HANDLE f = CreateFileW(exe, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                           OPEN_EXISTING, 0, NULL);

    if (f != INVALID_HANDLE_VALUE) {
        CloseHandle(f);
        return FALSE;
    }
    return GetLastError() == ERROR_SHARING_VIOLATION;
}

static BOOL game_running(void) { return runs(g_exe); }

/* ---- bin\settings.ini ---- */

struct settings {
    wchar_t path[MAX_PATH];
    XrIni ini;
};

static void settings_read(struct settings *s)
{
    char *text;

    path(s->path, L"%lsbin\\settings.ini", g_root);
    text = read_file(s->path, NULL);
    xr_ini_parse(&s->ini, text);
    free(text);
}

/* Whole, or the old one stays: written beside it, then moved over it. Freed. */
static BOOL settings_write(struct settings *s)
{
    static const char kHeader[] = "# This game's settings, written by its menus and the launcher.\n"
                                  "# An environment variable wins over its setting.\n";
    wchar_t part[MAX_PATH + 8];
    char *text = xr_ini_text(&s->ini);
    FILE *f;
    int ok;

    xr_ini_free(&s->ini);
    _snwprintf(part, MAX_PATH + 8, L"%ls.new", s->path);
    part[MAX_PATH + 7] = 0;
    if (!text || !(f = _wfopen(part, L"wb"))) {
        free(text);
        return FALSE;
    }
    if (text[0] != '#')
        fputs(kHeader, f);
    fputs(text, f);
    free(text);
    ok = !ferror(f);
    ok = !fclose(f) && ok;
    if (ok && MoveFileExW(part, s->path, MOVEFILE_REPLACE_EXISTING))
        return TRUE;
    DeleteFileW(part);
    return FALSE;
}

/* ---- the game's settings, as it describes them ---- */

#define MAX_ROWS 24
#define MAX_VALUES 8
struct row {
    char name[32], def[16], forced[64];
    wchar_t label[64], tip[1024];
    char word[MAX_VALUES][16];
    wchar_t value[MAX_VALUES][48];
    int values, group, first;   /* first: the game writes it when it makes the file */
    HWND title, combo;
};
static struct row g_row[MAX_ROWS];
static int g_rows;

#define MAX_KEYS 48
static wchar_t g_key[MAX_KEYS][2][40];  /* the key, and the pad's control it is */
static int g_keys;

#define MAX_MODS 32
struct mod {
    char id[64];
    wchar_t name[96], text[512], credit[256];
    int saves;                  /* it changes what is written to saves */
    int default_on;             /* on until the player turns it off */
};
static struct mod g_mod[MAX_MODS];
static int g_mods;

/* What the program prints with this one argument, within ten seconds; malloc'd. */
static char *output_of(const wchar_t *exe, const wchar_t *argument, DWORD wait_ms)
{
    static wchar_t line[2 * MAX_PATH];
    wchar_t dir[MAX_PATH];
    SECURITY_ATTRIBUTES sa = { sizeof sa, NULL, TRUE };
    STARTUPINFOW si = { sizeof si };
    PROCESS_INFORMATION pi;
    HANDLE r, w;
    char *text = NULL;
    size_t size = 0, used = 0;
    DWORD got, start = GetTickCount();

    if (!CreatePipe(&r, &w, &sa, 0))
        return NULL;
    SetHandleInformation(r, HANDLE_FLAG_INHERIT, 0);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
    si.hStdOutput = w;
    si.hStdError = w;
    _snwprintf(line, 2 * MAX_PATH, L"\"%ls\" %ls", exe, argument);
    line[2 * MAX_PATH - 1] = 0;
    wcscpy(dir, exe);
    *wcsrchr(dir, L'\\') = 0;
    if (!CreateProcessW(exe, line, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, dir, &si, &pi)) {
        CloseHandle(r);
        CloseHandle(w);
        return NULL;
    }
    CloseHandle(w);
    for (;;) {
        DWORD ready = 0;

        if (!PeekNamedPipe(r, NULL, 0, NULL, &ready, NULL))
            break;                              /* it closed its end: done */
        if (!ready) {
            if (GetTickCount() - start > wait_ms) {
                TerminateProcess(pi.hProcess, 1);
                break;
            }
            Sleep(20);
            continue;
        }
        if (used + ready + 1 > size) {
            char *more = realloc(text, size = used + ready + 4096);
            if (!more)
                break;
            text = more;
        }
        if (!ReadFile(r, text + used, ready, &got, NULL))
            break;
        used += got;
    }
    if (text)
        text[used] = 0;
    CloseHandle(r);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return text;
}

/* "\n" in the game's text is a new line: \r\n for an edit control. */
static void unescape(const char *s, wchar_t *out, int n)
{
    char buffer[2048], *o = buffer;

    for (; *s && o < buffer + sizeof buffer - 2; s++)
        if (s[0] == '\\' && s[1] == 'n') {
            *o++ = '\r';
            *o++ = '\n';
            s++;
        } else {
            *o++ = *s;
        }
    *o = 0;
    widen(buffer, out, n);
}

static void describe(void)
{
    char *text = output_of(g_exe, L"--settings", 10000), *line, *next;
    int group = 0;

    if (!text)
        return;
    for (line = text; line && *line; line = next) {
        char *field[4 + MAX_VALUES + 2];
        int n = 0, i;

        if ((next = strchr(line, '\n')))
            *next++ = 0;
        line[strcspn(line, "\r")] = 0;
        for (field[n++] = line; n < (int)(sizeof field / sizeof *field) && (line = strchr(line, '\t'));)
            *line++ = 0, field[n++] = line;
        if (!strcmp(field[0], "group")) {
            group = 1;
        } else if (!strcmp(field[0], "setting") && n >= 9 && g_rows < MAX_ROWS) {
            struct row *r = &g_row[g_rows++];

            snprintf(r->name, sizeof r->name, "%s", field[1]);
            snprintf(r->forced, sizeof r->forced, "%s", strcmp(field[2], "-") ? field[2] : "");
            snprintf(r->def, sizeof r->def, "%s", field[3]);
            r->first = !strcmp(field[4], "first");
            unescape(field[5], r->label, 64);
            unescape(field[6], r->tip, 1024);
            for (i = 7; i < n && r->values < MAX_VALUES; i++) {
                char *eq = strchr(field[i], '=');
                if (!eq)
                    continue;
                *eq = 0;
                snprintf(r->word[r->values], 16, "%s", field[i]);
                widen(eq + 1, r->value[r->values++], 48);
            }
            r->group = group;
            group = 0;
        } else if (!strcmp(field[0], "key") && n >= 3 && g_keys < MAX_KEYS) {
            widen(field[1], g_key[g_keys][0], 40);
            widen(field[2], g_key[g_keys++][1], 40);
        } else if (!strcmp(field[0], "mod") && n >= 6 && g_mods < MAX_MODS) {
            struct mod *m = &g_mod[g_mods++];

            snprintf(m->id, sizeof m->id, "%s", field[1]);
            widen(field[2], m->name, 96);
            widen(field[3], m->text, 512);
            widen(field[4], m->credit, 256);
            m->saves = !strcmp(field[5], "yes");
            m->default_on = n >= 7 && !strcmp(field[6], "on");
        }
    }
    free(text);
}

/* ---- the switches the launcher passes at a start ---- */

static const struct {
    const char *section, *name;
    const wchar_t *label;
    const char *word[3];
    const wchar_t *value[3];
} kSwitch[] = {
    { "sound", "output", L"Sound",
      { "stereo", "5.1" }, { L"Stereo", L"5.1 surround" } },
    { "input", "rumble", L"Rumble",
      { "on", "console", "off" }, { L"On", L"Original Xbox", L"Off" } } };
enum { SWITCH_SOUND, SWITCH_RUMBLE, SWITCHES };

/* ---- starting the game ---- */

/* The command line after the program's own name, which may be quoted. */
static wchar_t *arguments(wchar_t *line)
{
    if (*line == L'"') {
        for (line++; *line && *line != L'"'; line++)
            ;
        if (*line)
            line++;
    } else {
        while (*line && *line != L' ' && *line != L'\t')
            line++;
    }
    while (*line == L' ' || *line == L'\t')
        line++;
    return line;
}

/* With code it waits for the game to end, and gives its exit code. */
static BOOL start_game(const wchar_t *args, HWND owner, DWORD *code)
{
    static wchar_t line[32768];
    wchar_t dir[MAX_PATH];
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;

    path(dir, L"%lsbin", g_root);
    _snwprintf(line, 32768, L"\"%ls\" %ls", g_exe, args);
    line[32767] = 0;
    GetStartupInfoW(&si);       /* the shortcut's window state */
    if (!CreateProcessW(g_exe, line, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        wchar_t text[2 * MAX_PATH];
        _snwprintf(text, 2 * MAX_PATH,
                   L"Could not start %ls (error %lu).\n\n"
                   L"To repair the game, open its window and choose Repair or update under Help.",
                   g_exe, GetLastError());
        text[2 * MAX_PATH - 1] = 0;
        MessageBoxW(owner, text, g_name, MB_OK | MB_ICONERROR);
        return FALSE;
    }
    AllowSetForegroundWindow(pi.dwProcessId);   /* the game's window comes to the front */
    if (code) {
        WaitForSingleObject(pi.hProcess, INFINITE);
        GetExitCodeProcess(pi.hProcess, code);
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return TRUE;
}

/* ---- the saves ---- */

/* The game's title id from its executable's certificate, as UDATA's folders are
 * named: "4541005b". Empty if it cannot be read. */
static void title_id(wchar_t *out)
{
    wchar_t xbe[MAX_PATH];
    unsigned char head[0x180];
    HANDLE f;
    DWORD got = 0, base, cert, id;
    LARGE_INTEGER at;

    out[0] = 0;
    path(xbe, L"%lsgame-data\\default.xbe", g_root);
    f = CreateFileW(xbe, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (f == INVALID_HANDLE_VALUE)
        return;
    if (ReadFile(f, head, sizeof head, &got, NULL) && got == sizeof head && !memcmp(head, "XBEH", 4)) {
        memcpy(&base, head + 0x104, 4);
        memcpy(&cert, head + 0x118, 4);
        at.QuadPart = (LONGLONG)cert - base + 8;
        if (cert > base && SetFilePointerEx(f, at, NULL, FILE_BEGIN) && ReadFile(f, &id, 4, &got, NULL)
            && got == 4)
            _snwprintf(out, 16, L"%08lx", (unsigned long)id);
    }
    CloseHandle(f);
}

struct saves {
    int count;              /* saved games: the folders under UDATA\<title id>\ */
    FILETIME newest;        /* the newest file under UDATA */
    BOOL title;             /* whether UDATA has this game's title id */
};

static void newest_in(const wchar_t *folder, FILETIME *newest)
{
    wchar_t pattern[MAX_PATH], sub[MAX_PATH];
    WIN32_FIND_DATAW f;
    HANDLE h;

    path(pattern, L"%ls\\*", folder);
    if ((h = FindFirstFileW(pattern, &f)) == INVALID_HANDLE_VALUE)
        return;
    do {
        if (!wcscmp(f.cFileName, L".") || !wcscmp(f.cFileName, L".."))
            continue;
        if (f.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            path(sub, L"%ls\\%ls", folder, f.cFileName);
            newest_in(sub, newest);
        } else if (CompareFileTime(&f.ftLastWriteTime, newest) > 0) {
            *newest = f.ftLastWriteTime;
        }
    } while (FindNextFileW(h, &f));
    FindClose(h);
}

static void saves_in(const wchar_t *saves, struct saves *s)
{
    wchar_t udata[MAX_PATH], pattern[MAX_PATH], title[MAX_PATH], id[16];
    WIN32_FIND_DATAW t, g;
    HANDLE h, h2;

    memset(s, 0, sizeof *s);
    title_id(id);
    path(udata, L"%ls\\UDATA", saves);
    path(pattern, L"%ls\\*", udata);
    if ((h = FindFirstFileW(pattern, &t)) == INVALID_HANDLE_VALUE)
        return;
    do {
        if (!(t.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || t.cFileName[0] == L'.')
            continue;
        if (id[0] && !_wcsicmp(t.cFileName, id))
            s->title = TRUE;
        path(title, L"%ls\\%ls\\*", udata, t.cFileName);
        if ((h2 = FindFirstFileW(title, &g)) == INVALID_HANDLE_VALUE)
            continue;
        do
            if ((g.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) && g.cFileName[0] != L'.')
                s->count++;
        while (FindNextFileW(h2, &g));
        FindClose(h2);
    } while (FindNextFileW(h, &t));
    FindClose(h);
    newest_in(udata, &s->newest);
}

static void when(const FILETIME *t, wchar_t *out, int n)
{
    FILETIME local;
    SYSTEMTIME s;

    FileTimeToLocalFileTime(t, &local);
    FileTimeToSystemTime(&local, &s);
    _snwprintf(out, n, L"%04u-%02u-%02u %02u:%02u", s.wYear, s.wMonth, s.wDay, s.wHour, s.wMinute);
    out[n - 1] = 0;
}

static void saves_text(const struct saves *s, wchar_t *out, int n)
{
    wchar_t at[32];

    if (!s->count) {
        _snwprintf(out, n, L"No saved games.");
    } else {
        when(&s->newest, at, 32);
        _snwprintf(out, n, L"%d saved game%ls. Last saved: %ls.", s->count, s->count == 1 ? L"" : L"s", at);
    }
    out[n - 1] = 0;
}

/* A new folder in saves-backup: "<date> <time>, <why>", or with (2) and on. */
static BOOL new_backup(const wchar_t *why, wchar_t *out)
{
    wchar_t base[MAX_PATH];
    SYSTEMTIME now;
    int i;

    GetLocalTime(&now);
    path(base, L"%lssaves-backup", g_root);
    CreateDirectoryW(base, NULL);
    path(base, L"%lssaves-backup\\%04u-%02u-%02u %02u.%02u, %ls", g_root, now.wYear, now.wMonth, now.wDay,
         now.wHour, now.wMinute, why);
    wcscpy(out, base);
    for (i = 2; exists(out) && i < 100; i++)
        path(out, L"%ls (%d)", base, i);
    return !exists(out) && CreateDirectoryW(out, NULL);
}

/* saves\ replaced by another folder's copy; what is there now backed up first. */
static BOOL replace_saves(HWND owner, const wchar_t *from, const wchar_t *why)
{
    wchar_t saves[MAX_PATH], backup[MAX_PATH], text[2 * MAX_PATH];
    struct saves now;

    path(saves, L"%lssaves", g_root);
    saves_in(saves, &now);
    if (exists(saves)) {
        if (!new_backup(why, backup) || !copy_tree(saves, backup, NULL)) {
            MessageBoxW(owner, L"Could not back up your current saves. Nothing was changed.",
                        g_name, MB_OK | MB_ICONERROR);
            return FALSE;
        }
        if (!delete_tree(saves)) {
            MessageBoxW(owner, L"Could not replace the saves. A file in the saves folder may be in use.", g_name,
                        MB_OK | MB_ICONERROR);
            return FALSE;
        }
    }
    if (!copy_tree(from, saves, NULL)) {
        _snwprintf(text, 2 * MAX_PATH, L"Could not copy the saves. Your previous saves are in\n%ls",
                   exists(saves) && now.count ? backup : L"(there were none)");
        text[2 * MAX_PATH - 1] = 0;
        MessageBoxW(owner, text, g_name, MB_OK | MB_ICONERROR);
        return FALSE;
    }
    return TRUE;
}

/* ---- the window ---- */

static HWND g_win, g_tabs, g_update, g_status, g_play, g_tip, g_defaults;
static HWND g_keyboard, g_keylist, g_switch[SWITCHES], g_saves_text, g_backups, g_restore;
static HWND g_modlist, g_mod_text, g_mods_off, g_mods_defaults, g_controls_text;
static int g_tab_page[PAGES], g_tab_count;   /* the page of each tab shown */
static HWND g_tex_state, g_tex_bar, g_tex_make, g_tex_delete, g_tex_use;
static BOOL g_mods_filling;                 /* the list's checks set from the file, not clicked */
static HFONT g_font;
static UINT g_dpi = 96;
static BOOL g_running = -1;
static wchar_t g_newer[64];

#define MAX_CONTROLS 160
static struct { HWND h; int page; } g_page_of[MAX_CONTROLS];
static int g_controls;
/* Where each control was made, in a window of g_made_for, and what follows its edges. */
enum { WIDER = 1, TALLER = 2, RIGHT = 4, DOWN = 8 };
static struct { HWND h; int x, y, w, tall, follow; } g_place[MAX_CONTROLS];
static int g_places;
static SIZE g_made_for;

static int S(int v) { return MulDiv(v, (int)g_dpi, 96); }

static HWND control(const wchar_t *cls, const wchar_t *text, DWORD style, int page, int id, int x, int y,
                    int w, int h)
{
    /* A border as the theme draws one: WS_BORDER alone is a black line. */
    HWND c = CreateWindowExW(style & WS_BORDER ? WS_EX_CLIENTEDGE : 0, cls, text,
                             WS_CHILD | (style & ~(DWORD)WS_BORDER), x, y, w, h, g_win, (HMENU)(INT_PTR)id,
                             GetModuleHandleW(NULL), NULL);

    SendMessageW(c, WM_SETFONT, (WPARAM)g_font, FALSE);
    if (g_places < MAX_CONTROLS) {
        g_place[g_places].h = c;
        g_place[g_places].x = x;
        g_place[g_places].y = y;
        g_place[g_places].w = w;
        g_place[g_places++].tall = h;
    }
    if (page >= 0 && g_controls < MAX_CONTROLS) {
        g_page_of[g_controls].h = c;
        g_page_of[g_controls++].page = page;
    } else {
        ShowWindow(c, SW_SHOW);
    }
    return c;
}

/* The control does this when the window is resized; it stays as it is without. */
static HWND follows(HWND c, int follow)
{
    int i;

    for (i = 0; i < g_places; i++)
        if (g_place[i].h == c)
            g_place[i].follow = follow;
    return c;
}

static void text_room(HWND box)
{
    RECT r;

    GetClientRect(box, &r);
    InflateRect(&r, -S(8), -S(6));
    SendMessageW(box, EM_SETRECT, 0, (LPARAM)&r);
}

/* A page's description box: text to read, with room around it. */
static HWND text_box(const wchar_t *text, int page, int x, int y, int w, int h)
{
    HWND c = control(WC_EDITW, text, WS_BORDER | ES_MULTILINE | ES_READONLY, page, 0, x, y, w, h);

    text_room(c);
    return c;
}

static BOOL on_page(HWND h)
{
    int i;

    for (i = 0; i < g_controls; i++)
        if (g_page_of[i].h == h)
            return TRUE;
    return FALSE;
}

/* The colour of the tab's panel, which the theme draws and does not name: a
 * pixel of the panel as the tab control paints it. */
static HBRUSH pane_brush(void)
{
    static HBRUSH brush;
    RECT r;
    HDC dc, mem;
    HBITMAP bmp;
    COLORREF c;

    if (brush)
        return brush;
    GetClientRect(g_tabs, &r);
    dc = GetDC(g_tabs);
    mem = CreateCompatibleDC(dc);
    bmp = CreateCompatibleBitmap(dc, r.right, r.bottom);
    SelectObject(mem, bmp);
    SendMessageW(g_tabs, WM_PRINTCLIENT, (WPARAM)mem, PRF_CLIENT | PRF_ERASEBKGND);
    c = GetPixel(mem, r.right / 2, r.bottom - S(8));
    DeleteDC(mem);
    DeleteObject(bmp);
    ReleaseDC(g_tabs, dc);
    brush = c == CLR_INVALID ? GetSysColorBrush(COLOR_WINDOW) : CreateSolidBrush(c);
    return brush;
}

static void show_page(int page)
{
    int i;

    for (i = 0; i < g_controls; i++)
        ShowWindow(g_page_of[i].h, g_page_of[i].page == page ? SW_SHOW : SW_HIDE);
}

/* Which rows can be changed: none while the game runs or with its variable set, and
 * transparency antialiasing only with some antialiasing. */
static void graphics_enable(void)
{
    BOOL aa = TRUE;
    int i;

    for (i = 0; i < g_rows; i++)
        if (!strcmp(g_row[i].name, "antialiasing")) {
            LRESULT v = SendMessageW(g_row[i].combo, CB_GETCURSEL, 0, 0);
            aa = v < 0 || v >= g_row[i].values || strcmp(g_row[i].word[v], "off");
        }
    for (i = 0; i < g_rows; i++) {
        BOOL can = aa || strcmp(g_row[i].name, "alpha_test_aa");

        EnableWindow(g_row[i].combo, !g_running && !g_row[i].forced[0] && can);
        EnableWindow(g_row[i].title, can);
    }
}

/* The rows' values from [video], or their defaults. */
static void graphics_read(void)
{
    struct settings s;
    int i, v;

    settings_read(&s);
    for (i = 0; i < g_rows; i++) {
        const char *is = xr_ini_get(&s.ini, "video", g_row[i].name);
        int chosen = 0;

        for (v = 0; v < g_row[i].values; v++)
            if (!strcmp(g_row[i].word[v], is ? is : g_row[i].def))
                chosen = v;
        SendMessageW(g_row[i].combo, CB_SETCURSEL, chosen, 0);
    }
    xr_ini_free(&s.ini);
    graphics_enable();
}

/* One row's choice into [video], or (row -1) every row back to its default, as the
 * game keeps it: what a player chose, and the "first" rows, which it writes when it
 * makes the section; a row left out follows the game's defaults. */
static void graphics_write(int row)
{
    struct settings s;
    BOOL fresh;
    int i;

    settings_read(&s);
    fresh = !xr_ini_has(&s.ini, "video");
    for (i = 0; i < g_rows; i++)
        if (g_row[i].first && (fresh || row < 0))
            xr_ini_set(&s.ini, "video", g_row[i].name, g_row[i].def);
        else if (row < 0)
            xr_ini_set(&s.ini, "video", g_row[i].name, NULL);
    if (row >= 0) {
        LRESULT v = SendMessageW(g_row[row].combo, CB_GETCURSEL, 0, 0);
        if (v >= 0 && v < g_row[row].values)
            xr_ini_set(&s.ini, "video", g_row[row].name, g_row[row].word[v]);
    }
    if (!settings_write(&s))
        MessageBoxW(g_win, L"Could not save the settings in bin\\settings.ini.", g_name,
                    MB_OK | MB_ICONERROR);
}

static void switches_read(void)
{
    struct settings s;
    const char *v;
    int i, n;

    settings_read(&s);
    v = xr_ini_get(&s.ini, "input", "keyboard");
    SendMessageW(g_keyboard, BM_SETCHECK, v && !strcmp(v, "on") ? BST_CHECKED : BST_UNCHECKED, 0);
    for (n = 0; n < SWITCHES; n++) {
        v = xr_ini_get(&s.ini, kSwitch[n].section, kSwitch[n].name);
        SendMessageW(g_switch[n], CB_SETCURSEL, 0, 0);
        for (i = 0; v && i < 3 && kSwitch[n].word[i]; i++)
            if (!strcmp(v, kSwitch[n].word[i]))
                SendMessageW(g_switch[n], CB_SETCURSEL, i, 0);
    }
    xr_ini_free(&s.ini);
}

static void switches_write(void)
{
    struct settings s;
    int n;

    settings_read(&s);
    xr_ini_set(&s.ini, "input", "keyboard",
               SendMessageW(g_keyboard, BM_GETCHECK, 0, 0) == BST_CHECKED ? "on" : "off");
    for (n = 0; n < SWITCHES; n++) {
        LRESULT v = SendMessageW(g_switch[n], CB_GETCURSEL, 0, 0);
        if (v >= 0 && v < 3 && kSwitch[n].word[v])
            xr_ini_set(&s.ini, kSwitch[n].section, kSwitch[n].name, kSwitch[n].word[v]);
    }
    if (!settings_write(&s))
        MessageBoxW(g_win, L"Could not save the settings in bin\\settings.ini.", g_name,
                    MB_OK | MB_ICONERROR);
}

/* Whether [mods] has the mod on: "id = on" or "id = off", else its default, as the
 * game reads it (xr_mods.c). */
static int mod_on_in(XrIni *ini, int i)
{
    const char *v = xr_ini_get(ini, "mods", g_mod[i].id);

    if (v && !_stricmp(v, "on"))
        return 1;
    if (v && !_stricmp(v, "off"))
        return 0;
    return g_mod[i].default_on;
}

static void mods_tick(int i, int on)
{
    LVITEMW it = { 0 };

    it.stateMask = LVIS_STATEIMAGEMASK;
    it.state = INDEXTOSTATEIMAGEMASK(on ? 2 : 1);
    SendMessageW(g_modlist, LVM_SETITEMSTATE, i, (LPARAM)&it);
}

static void mods_read(void)
{
    struct settings s;
    int i;

    if (!g_mods)
        return;
    settings_read(&s);
    g_mods_filling = TRUE;
    for (i = 0; i < g_mods; i++)
        mods_tick(i, mod_on_in(&s.ini, i));
    g_mods_filling = FALSE;
    xr_ini_free(&s.ini);
}

/* The ticks into [mods]: a mod as its default is left out, the others "on" or "off". */
static void mods_write(void)
{
    struct settings s;
    int i;

    settings_read(&s);
    for (i = 0; i < g_mods; i++) {
        int on = (SendMessageW(g_modlist, LVM_GETITEMSTATE, i, LVIS_STATEIMAGEMASK) >> 12) == 2;
        xr_ini_set(&s.ini, "mods", g_mod[i].id, on == g_mod[i].default_on ? NULL : on ? "on" : "off");
    }
    if (!settings_write(&s))
        MessageBoxW(g_win, L"Could not save the settings in bin\\settings.ini.", g_name,
                    MB_OK | MB_ICONERROR);
}

static void mod_text(int i)
{
    wchar_t text[1024];

    if (i < 0 || i >= g_mods) {
        SetWindowTextW(g_mod_text, L"Select a mod to see its description.\r\n\r\n"
                                   L"Turn all mods off to play the original game.");
        return;
    }
    _snwprintf(text, 1024, L"%ls%ls%ls\r\n\r\nCredits: %ls", g_mod[i].text,
               g_mod[i].default_on ? L"\r\n\r\nOn by default." : L"",
               g_mod[i].saves ? L"\r\n\r\nThis mod changes your saved games." : L"", g_mod[i].credit);
    text[1023] = 0;
    SetWindowTextW(g_mod_text, text);
}

static void saves_refresh(void)
{
    wchar_t saves[MAX_PATH], pattern[MAX_PATH], text[512], line[256];
    WIN32_FIND_DATAW f;
    HANDLE h;
    struct saves s;

    path(saves, L"%lssaves", g_root);
    saves_in(saves, &s);
    saves_text(&s, line, 256);
    _snwprintf(text, 512, L"%ls%ls", line,
               s.count ? L"" : L" To use saves from another folder, choose Import saves.");
    text[511] = 0;
    SetWindowTextW(g_saves_text, text);

    SendMessageW(g_backups, LB_RESETCONTENT, 0, 0);
    path(pattern, L"%lssaves-backup\\*", g_root);
    if ((h = FindFirstFileW(pattern, &f)) != INVALID_HANDLE_VALUE) {
        do
            if ((f.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) && f.cFileName[0] != L'.') {
                /* Newest first: the names start with the date and time. */
                LRESULT at, n = SendMessageW(g_backups, LB_GETCOUNT, 0, 0);
                wchar_t other[MAX_PATH];

                for (at = 0; at < n; at++)
                    if (SendMessageW(g_backups, LB_GETTEXTLEN, at, 0) < MAX_PATH
                        && SendMessageW(g_backups, LB_GETTEXT, at, (LPARAM)other) >= 0
                        && wcscmp(f.cFileName, other) > 0)
                        break;
                SendMessageW(g_backups, LB_INSERTSTRING, at, (LPARAM)f.cFileName);
            }
        while (FindNextFileW(h, &f));
        FindClose(h);
    }
    EnableWindow(g_restore, !g_running && SendMessageW(g_backups, LB_GETCURSEL, 0, 0) >= 0);
}

/* ---- upscaled textures ---- */

static struct {
    HANDLE job, process;                /* while they are being made */
    BOOL cancelled;
    unsigned have, total;               /* files there, of how many the game has (0: not known) */
    BOOL old;                           /* all there, but not of g_tex_version */
    unsigned long long bytes;
    unsigned kept;                      /* there before this run */
    wchar_t last[300];                  /* the program's last line */
} g_tex;

/* What sets the program makes: "version <16 hex digits>". */
static void textures_version(void)
{
    char *text = g_texexe[0] ? output_of(g_texexe, L"--version", 5000) : NULL;

    if (!text || sscanf(text, "version %16[0-9a-f]", g_tex_version) != 1)
        g_tex_version[0] = 0;
    free(text);
}

/* What is in bin\\upscaled. */
static void textures_count(void)
{
    char version[17] = "";
    wchar_t name[MAX_PATH];
    WIN32_FIND_DATAW f;
    char *text;
    HANDLE h;

    g_tex.have = g_tex.total = 0;
    g_tex.bytes = 0;
    path(name, L"%lsbin\\upscaled\\*.xup", g_root);
    if ((h = FindFirstFileW(name, &f)) != INVALID_HANDLE_VALUE) {
        do {
            const size_t n = wcslen(f.cFileName);

            if (n != 20 || _wcsicmp(f.cFileName + 16, L".xup"))
                continue;
            g_tex.have++;
            g_tex.bytes += (unsigned long long)f.nFileSizeHigh << 32 | f.nFileSizeLow;
        } while (FindNextFileW(h, &f));
        FindClose(h);
    }
    path(name, L"%lsbin\\upscaled\\set.txt", g_root);
    if ((text = read_file(name, NULL))) {
        if (sscanf(text, "%u textures version %16[0-9a-f]", &g_tex.total, version) < 1)
            g_tex.total = 0;
        free(text);
    }
    g_tex.old = g_tex.total && g_tex.have >= g_tex.total && g_tex_version[0]
             && strcmp(version, g_tex_version);
}

/* All there, and as this version makes them. */
static BOOL textures_whole(void) { return g_tex.total && g_tex.have >= g_tex.total && !g_tex.old; }

/* The line beside Play, when nothing else is to be said there. */
static void textures_note(void)
{
    if (!g_running && !g_tex.process)
        SetWindowTextW(g_status, g_tex.old && SendMessageW(g_tex_use, BM_GETCHECK, 0, 0) == BST_CHECKED
                                     ? L"The upscaled textures are out of date. Update them under Textures." : L"");
}

static void textures_enable(void)
{
    const BOOL free_to = !g_running && !g_tex.process;

    if (!g_texexe[0])
        return;
    EnableWindow(g_tex_make, g_tex.process || (free_to && !textures_whole()));
    EnableWindow(g_tex_delete, free_to && g_tex.have);
    EnableWindow(g_tex_use, free_to && g_tex.have);
    EnableWindow(g_play, free_to);
}

/* As the files are now. */
static void textures_refresh(void)
{
    wchar_t text[256];
    struct settings s;
    const char *v;

    if (!g_texexe[0] || g_tex.process)
        return;
    textures_count();
    if (!g_tex.have)
        _snwprintf(text, 256, L"Not created yet.");
    else if (textures_whole())
        _snwprintf(text, 256, L"Ready: %u textures, %.1f GB.", g_tex.have, g_tex.bytes / 1e9);
    else if (g_tex.old)
        _snwprintf(text, 256, L"Out of date: %u textures from an earlier version. They still work.", g_tex.have);
    else if (g_tex.total)
        _snwprintf(text, 256, L"Not finished: %u of %u textures, %.1f GB.",
                   g_tex.have, g_tex.total, g_tex.bytes / 1e9);
    else
        _snwprintf(text, 256, L"%u textures, %.1f GB. Some may be missing.", g_tex.have,
                   g_tex.bytes / 1e9);
    text[255] = 0;
    SetWindowTextW(g_tex_state, text);
    SetWindowTextW(g_tex_make, g_tex.old ? L"Update" : g_tex.have && !textures_whole() ? L"Continue" : L"Create");
    SendMessageW(g_tex_bar, PBM_SETRANGE32, 0, g_tex.total ? g_tex.total : 1);
    SendMessageW(g_tex_bar, PBM_SETPOS, g_tex.total ? g_tex.have : 0, 0);
    settings_read(&s);
    v = xr_ini_get(&s.ini, "video", "texture_upscale");
    SendMessageW(g_tex_use, BM_SETCHECK, v && !strcmp(v, "on") ? BST_CHECKED : BST_UNCHECKED, 0);
    xr_ini_free(&s.ini);
    textures_enable();
    textures_note();
}

/* Whether the game draws them. */
static void textures_use(BOOL on)
{
    struct settings s;

    settings_read(&s);
    if (!xr_ini_has(&s.ini, "video")) {     /* the first in it: with what the game writes then */
        int i;
        for (i = 0; i < g_rows; i++)
            if (g_row[i].first)
                xr_ini_set(&s.ini, "video", g_row[i].name, g_row[i].def);
    }
    xr_ini_set(&s.ini, "video", "texture_upscale", on ? "on" : NULL);
    if (!settings_write(&s))
        MessageBoxW(g_win, L"Could not save the settings in bin\\settings.ini.", g_name,
                    MB_OK | MB_ICONERROR);
}

/* The program's lines to the window, then its end. Takes the pipe. */
static DWORD WINAPI textures_thread(void *pipe)
{
    HANDLE process = g_tex.process;
    char line[600];
    DWORD got, code = 1;
    size_t n = 0;
    char c;

    SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED);    /* no sleep meanwhile */
    while (ReadFile(pipe, &c, 1, &got, NULL) && got) {
        if (c != '\n') {
            if (c != '\r' && n < sizeof line - 1)
                line[n++] = c;
            continue;
        }
        line[n] = 0;
        if (n) {
            wchar_t *w = malloc(sizeof line * sizeof *w);
            if (w) {
                widen(line, w, sizeof line);
                if (!PostMessageW(g_win, WM_APP_TEX_LINE, 0, (LPARAM)w))
                    free(w);
            }
        }
        n = 0;
    }
    CloseHandle(pipe);
    WaitForSingleObject(process, INFINITE);
    GetExitCodeProcess(process, &code);
    PostMessageW(g_win, WM_APP_TEX_END, code, 0);
    return 0;
}

static void textures_make(void)
{
    static wchar_t line[3 * MAX_PATH];
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limit = { 0 };
    SECURITY_ATTRIBUTES sa = { sizeof sa, NULL, TRUE };
    STARTUPINFOW si = { sizeof si };
    PROCESS_INFORMATION pi;
    ULARGE_INTEGER space;
    wchar_t dir[MAX_PATH], text[512];
    HANDLE r, w;

    path(dir, L"%lsbin", g_root);
    if (runs(g_texexe)) {
        MessageBoxW(g_win, L"The upscaled textures are already being created in another window.", g_name,
                    MB_OK | MB_ICONINFORMATION);
        return;
    }
    if (g_tex_mb && GetDiskFreeSpaceExW(dir, &space, NULL, NULL)) {
        const unsigned long long needs = ((unsigned long long)g_tex_mb + 200) * 1000000;

        if (space.QuadPart + g_tex.bytes < needs) {
            _snwprintf(text, 512, L"Not enough disk space. The upscaled textures need %.1f GB, and "
                                  L"%.1f GB is free.", (needs - g_tex.bytes) / 1e9, space.QuadPart / 1e9);
            text[511] = 0;
            MessageBoxW(g_win, text, g_name, MB_OK | MB_ICONWARNING);
            return;
        }
    }
    if (!CreatePipe(&r, &w, &sa, 0))
        return;
    SetHandleInformation(r, HANDLE_FLAG_INHERIT, 0);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
    si.hStdOutput = si.hStdError = w;
    _snwprintf(line, 3 * MAX_PATH, L"\"%ls\" \"%lsgame-data\" --to \"%lsbin\\upscaled\"", g_texexe, g_root,
               g_root);
    line[3 * MAX_PATH - 1] = 0;
    /* In a job, so that it ends with this window. */
    g_tex.job = CreateJobObjectW(NULL, NULL);
    limit.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    SetInformationJobObject(g_tex.job, JobObjectExtendedLimitInformation, &limit, sizeof limit);
    if (!CreateProcessW(g_texexe, line, NULL, NULL, TRUE, CREATE_NO_WINDOW | CREATE_SUSPENDED, NULL, dir, &si,
                        &pi)) {
        _snwprintf(text, 512, L"Could not start %ls (error %lu).\n\nTo repair the game, choose Repair or update under Help.",
                   g_texexe, GetLastError());
        text[511] = 0;
        CloseHandle(r);
        CloseHandle(w);
        CloseHandle(g_tex.job);
        MessageBoxW(g_win, text, g_name, MB_OK | MB_ICONERROR);
        return;
    }
    CloseHandle(w);
    AssignProcessToJobObject(g_tex.job, pi.hProcess);
    ResumeThread(pi.hThread);
    CloseHandle(pi.hThread);
    g_tex.process = pi.hProcess;
    g_tex.cancelled = FALSE;
    g_tex.kept = 0;
    g_tex.last[0] = 0;
    CloseHandle(CreateThread(NULL, 0, textures_thread, r, 0, NULL));
    SetWindowTextW(g_tex_make, L"Cancel");
    SetWindowTextW(g_tex_state, L"Starting\u2026");
    SetWindowTextW(g_status, L"Creating upscaled textures. Cancel to play now.");
    textures_enable();
}

static void textures_line(const wchar_t *line)
{
    unsigned n, all;
    const wchar_t *left;
    wchar_t text[400];

    wcsncpy(g_tex.last, line, 299);
    if (g_tex.cancelled)
        return;
    if (swscanf(line, L"%u textures, %u of them", &all, &n) == 2) {
        g_tex.total = all;
        g_tex.kept = n;
        SendMessageW(g_tex_bar, PBM_SETRANGE32, 0, all ? all : 1);
        SendMessageW(g_tex_bar, PBM_SETPOS, n, 0);
    } else if (swscanf(line, L"%u of %u textures", &n, &all) == 2) {
        SendMessageW(g_tex_bar, PBM_SETPOS, g_tex.kept + n, 0);
        left = wcschr(line, L',');
        _snwprintf(text, 400, L"%u of %u textures%ls", g_tex.kept + n, g_tex.total, left ? left : L"");
        text[399] = 0;
        SetWindowTextW(g_tex_state, text);
    } else {
        SetWindowTextW(g_tex_state, line);
    }
}

static void textures_ended(DWORD code)
{
    const BOOL cancelled = g_tex.cancelled;
    wchar_t text[600];

    CloseHandle(g_tex.process);
    CloseHandle(g_tex.job);
    g_tex.process = g_tex.job = NULL;
    SetWindowTextW(g_status, g_running ? L"The game is running. Close it to change settings or saves." : L"");
    if (!code && !cancelled)
        textures_use(TRUE);             /* what they were made for */
    textures_refresh();
    if (code && !cancelled) {
        _snwprintf(text, 600, L"Not all textures were created.\n\n%ls", g_tex.last);
        text[599] = 0;
        MessageBoxW(g_win, text, g_name, MB_OK | MB_ICONWARNING);
    } else if (!cancelled && GetForegroundWindow() != g_win) {
        FLASHWINFO f = { sizeof f, g_win, FLASHW_TRAY | FLASHW_TIMERNOFG, 0, 0 };
        FlashWindowEx(&f);
    }
}

static void textures_cancel(void)
{
    g_tex.cancelled = TRUE;
    EnableWindow(g_tex_make, FALSE);    /* until it has ended */
    SetWindowTextW(g_tex_state, L"Stopping\u2026");
    TerminateJobObject(g_tex.job, 1);
}

/* Only what the program made: anything else in the folder stays, and the folder with it. */
static void textures_delete(void)
{
    wchar_t folder[MAX_PATH], name[MAX_PATH], text[256];
    WIN32_FIND_DATAW f;
    unsigned failed = 0;
    HANDLE h;

    _snwprintf(text, 256, L"Delete the upscaled textures? This frees %.1f GB. You can create them "
                          L"again later.", g_tex.bytes / 1e9);
    text[255] = 0;
    if (MessageBoxW(g_win, text, g_name, MB_OKCANCEL | MB_ICONQUESTION | MB_DEFBUTTON2) != IDOK)
        return;
    if (game_running()) {
        MessageBoxW(g_win, L"Close the game first.", g_name, MB_OK | MB_ICONWARNING);
        return;
    }
    SetCursor(LoadCursorW(NULL, (LPCWSTR)IDC_WAIT));
    path(folder, L"%lsbin\\upscaled", g_root);
    path(name, L"%ls\\*", folder);
    if ((h = FindFirstFileW(name, &f)) != INVALID_HANDLE_VALUE) {
        do {
            const wchar_t *end = wcslen(f.cFileName) >= 20 ? f.cFileName + 16 : L"";

            if (_wcsicmp(end, L".xup") && _wcsicmp(end, L".xup.new") && _wcsicmp(f.cFileName, L"set.txt"))
                continue;
            path(name, L"%ls\\%ls", folder, f.cFileName);
            if (!DeleteFileW(name))
                failed++;
        } while (FindNextFileW(h, &f));
        FindClose(h);
    }
    RemoveDirectoryW(folder);
    if (!failed)
        textures_use(FALSE);
    textures_refresh();
    if (failed)
        MessageBoxW(g_win, L"Some files could not be deleted. They may be in use.", g_name, MB_OK | MB_ICONWARNING);
}

/* Whether the window may close: not over a run without asking. */
static BOOL may_close(void)
{
    return !g_tex.process
        || MessageBoxW(g_win, L"Stop creating upscaled textures? The finished ones are kept, and you can "
                              L"continue later.", g_name, MB_OKCANCEL | MB_ICONQUESTION) == IDOK;
}

/* What can change, and Play, only while the game is closed. */
static void running_is(BOOL running)
{
    int i;

    if (running == g_running)
        return;
    g_running = running;
    graphics_enable();
    EnableWindow(g_defaults, !running && g_rows);
    EnableWindow(g_keyboard, !running);
    for (i = 0; i < SWITCHES; i++)
        EnableWindow(g_switch[i], !running);
    if (g_mods) {
        EnableWindow(g_modlist, !running);
        EnableWindow(g_mods_off, !running);
        EnableWindow(g_mods_defaults, !running);
    }
    EnableWindow(GetDlgItem(g_win, ID_COPY_SAVES), !running);
    EnableWindow(GetDlgItem(g_win, ID_CACHE), !running);
    EnableWindow(g_play, !running);
    SetWindowTextW(g_play, running ? L"Running" : L"Play");
    SetWindowTextW(g_status, running ? L"The game is running. Close it to change settings or saves." : L"");
    textures_enable();
    if (!running) {
        graphics_read();        /* its menu may have changed them */
        textures_refresh();
        mods_read();
        saves_refresh();
    } else {
        EnableWindow(g_restore, FALSE);
    }
}

static void tip_of(int row)
{
    wchar_t text[1200];

    if (g_row[row].forced[0])
        _snwprintf(text, 1200, L"%ls\r\n\r\nOverridden by the environment variable %hs.",
                   g_row[row].tip, g_row[row].forced);
    else
        _snwprintf(text, 1200, L"%ls", g_row[row].tip);
    text[1199] = 0;
    SetWindowTextW(g_tip, text);
}

static void open_folder(const wchar_t *sub)
{
    wchar_t where[MAX_PATH];

    path(where, L"%ls%ls", g_root, sub);
    CreateDirectoryW(where, NULL);
    ShellExecuteW(g_win, L"open", where, NULL, NULL, SW_SHOWNORMAL);
}

/* A folder the player picks; FALSE if none. */
static BOOL pick_folder(wchar_t *out)
{
    IFileOpenDialog *d;
    IShellItem *item;
    PWSTR chosen;
    FILEOPENDIALOGOPTIONS o;
    BOOL ok = FALSE;

    if (FAILED(CoCreateInstance(&CLSID_FileOpenDialog, NULL, CLSCTX_INPROC_SERVER, &IID_IFileOpenDialog,
                                (void **)&d)))
        return FALSE;
    IFileOpenDialog_GetOptions(d, &o);
    IFileOpenDialog_SetOptions(d, o | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM);
    IFileOpenDialog_SetTitle(d, L"Select a game folder or saves folder");
    if (SUCCEEDED(IFileOpenDialog_Show(d, g_win)) && SUCCEEDED(IFileOpenDialog_GetResult(d, &item))) {
        if (SUCCEEDED(IShellItem_GetDisplayName(item, SIGDN_FILESYSPATH, &chosen))) {
            wcsncpy(out, chosen, MAX_PATH - 1);
            out[MAX_PATH - 1] = 0;
            CoTaskMemFree(chosen);
            ok = TRUE;
        }
        IShellItem_Release(item);
    }
    IFileOpenDialog_Release(d);
    return ok;
}

static void copy_saves(void)
{
    wchar_t folder[MAX_PATH], from[MAX_PATH], file[MAX_PATH], text[1024], line[256], version[64] = L"";
    char *v;
    struct saves s;
    BOOL same = FALSE;

    if (!pick_folder(folder))
        return;
    while (wcslen(folder) > 3 && folder[wcslen(folder) - 1] == L'\\')
        folder[wcslen(folder) - 1] = 0;
    path(from, L"%ls\\saves", folder);
    if (!exists(from))
        wcscpy(from, folder);           /* the saves folder itself */
    else {
        path(file, L"%ls\\VERSION", folder);
        if ((v = read_file(file, NULL))) {
            char release[64], number[64];
            if (sscanf(v, "%63s %63s", release, number) == 2) {
                same = !strcmp(release, g_release8);
                widen(number, version, 64);
            }
            free(v);
        }
    }
    path(file, L"%lssaves", g_root);
    if (!_wcsicmp(from, file)) {
        MessageBoxW(g_win, L"This saves folder is already in use by this game.", g_name, MB_OK | MB_ICONINFORMATION);
        return;
    }
    saves_in(from, &s);
    if (!s.count || !(same || s.title)) {
        _snwprintf(text, 1024, L"No saves for %ls found in\n%ls\n\nSelect the game's folder "
                               L"or its saves folder.", g_name, from);
        text[1023] = 0;
        MessageBoxW(g_win, text, g_name, MB_OK | MB_ICONWARNING);
        return;
    }
    saves_text(&s, line, 256);
    _snwprintf(text, 1024, L"Import saves from\n%ls%ls%ls%ls\n\n%ls\n\nThis replaces your current saves. "
                           L"A backup will be made first.",
               from, version[0] ? L"\n(version " : L"", version, version[0] ? L")" : L"", line);
    text[1023] = 0;
    if (MessageBoxW(g_win, text, g_name, MB_OKCANCEL | MB_ICONQUESTION | MB_DEFBUTTON2) != IDOK)
        return;
    if (game_running()) {
        MessageBoxW(g_win, L"Close the game first.", g_name, MB_OK | MB_ICONWARNING);
        return;
    }
    if (replace_saves(g_win, from, L"before import"))
        MessageBoxW(g_win, L"Saves imported.", g_name, MB_OK | MB_ICONINFORMATION);
    saves_refresh();
}

static void restore_backup(void)
{
    wchar_t name[MAX_PATH], from[MAX_PATH], text[1024];
    LRESULT i = SendMessageW(g_backups, LB_GETCURSEL, 0, 0);

    if (i < 0 || SendMessageW(g_backups, LB_GETTEXTLEN, i, 0) >= MAX_PATH - 1)
        return;
    SendMessageW(g_backups, LB_GETTEXT, i, (LPARAM)name);
    path(from, L"%lssaves-backup\\%ls", g_root, name);
    _snwprintf(text, 1024, L"Restore \"%ls\"?\n\nThis replaces your current saves. A backup will be "
                           L"made first.", name);
    text[1023] = 0;
    if (MessageBoxW(g_win, text, g_name, MB_OKCANCEL | MB_ICONQUESTION | MB_DEFBUTTON2) != IDOK)
        return;
    if (game_running()) {
        MessageBoxW(g_win, L"Close the game first.", g_name, MB_OK | MB_ICONWARNING);
        return;
    }
    if (replace_saves(g_win, from, L"before restore"))
        MessageBoxW(g_win, L"Backup restored.", g_name, MB_OK | MB_ICONINFORMATION);
    saves_refresh();
}

/* The lines of text after the last line that starts with marker, or the last n. */
static void append_tail(wchar_t *out, size_t size, const wchar_t *file, int n)
{
    DWORD got;
    char *text = read_file(file, &got), *p;
    int lines = 0;
    size_t used = wcslen(out);
    int w;

    if (!text) {
        _snwprintf(out + used, size - used, L"(no %ls)\r\n", file);
        out[size - 1] = 0;
        return;
    }
    for (p = text + got; p > text; p--)
        if (p[-1] == '\n' && ++lines > n)
            break;
    w = MultiByteToWideChar(CP_UTF8, 0, p, -1, out + used, (int)(size - used - 1));
    if (!w)        /* not UTF-8: as bytes */
        for (w = 0; p[w] && used + w < size - 1; w++)
            out[used + w] = (unsigned char)p[w];
    out[size - 1] = 0;
    free(text);
}

static void problem_report(void)
{
    const size_t size = 512 * 1024;
    wchar_t *text = malloc(size * sizeof *text), file[MAX_PATH], exe[64];
    HGLOBAL mem;

    if (!text)
        return;
    _snwprintf(text, size, L"%ls, %ls %ls\r\n", g_name, g_release, g_version);
    if (g_mods) {          /* a report never hides a mod */
        struct settings s;
        int i, any = 0;

        settings_read(&s);
        wcscat(text, L"Mods on:");
        for (i = 0; i < g_mods; i++) {
            if (mod_on_in(&s.ini, i)) {
                size_t used = wcslen(text);
                _snwprintf(text + used, size - used, L"%ls %hs", any++ ? L"," : L"", g_mod[i].id);
            }
        }
        wcscat(text, any ? L"\r\n" : L" none\r\n");
        xr_ini_free(&s.ini);
    }
    if (g_tex.have) {
        size_t used = wcslen(text);
        _snwprintf(text + used, size - used, L"Upscaled textures: %u of %u%ls, %ls\r\n", g_tex.have, g_tex.total,
                   g_tex.old ? L", out of date" : L"",
                   SendMessageW(g_tex_use, BM_GETCHECK, 0, 0) == BST_CHECKED ? L"on" : L"off");
    }
    wcscat(text, L"\r\n--- setup.log (the end)\r\n");
    path(file, L"%lslogs\\setup.log", g_root);
    append_tail(text, size, file, 40);
    wcscpy(exe, WIDEN(XR_GAME_EXE));
    if (wcsrchr(exe, L'.'))
        *wcsrchr(exe, L'.') = 0;
    wcscat(text, L"\r\n--- the game's log (the end)\r\n");
    path(file, L"%lslogs\\%ls.log", g_root, exe);
    append_tail(text, size, file, 400);
    if ((mem = GlobalAlloc(GMEM_MOVEABLE, (wcslen(text) + 1) * sizeof *text))) {
        memcpy(GlobalLock(mem), text, (wcslen(text) + 1) * sizeof *text);
        GlobalUnlock(mem);
        if (OpenClipboard(g_win)) {
            EmptyClipboard();
            if (!SetClipboardData(CF_UNICODETEXT, mem))
                GlobalFree(mem);
            CloseClipboard();
            MessageBoxW(g_win, L"Report copied to the clipboard. Paste it into your bug report.\n\n"
                               L"It includes your Windows version, graphics card and folder names.",
                        g_name, MB_OK | MB_ICONINFORMATION);
        } else {
            GlobalFree(mem);
        }
    }
    free(text);
}

static void clear_cache(void)
{
    wchar_t cache[MAX_PATH];

    if (MessageBoxW(g_win, L"Clear the shader cache? The next launch will take about 30 seconds "
                           L"longer.", g_name, MB_OKCANCEL | MB_ICONQUESTION) != IDOK)
        return;
    if (game_running()) {
        MessageBoxW(g_win, L"Close the game first.", g_name, MB_OK | MB_ICONWARNING);
        return;
    }
    path(cache, L"%lsbin\\nv2a.cache", g_root);
    if (DeleteFileW(cache) || GetLastError() == ERROR_FILE_NOT_FOUND)
        MessageBoxW(g_win, L"Shader cache cleared.", g_name, MB_OK | MB_ICONINFORMATION);
    else
        MessageBoxW(g_win, L"Could not delete bin\\nv2a.cache.", g_name, MB_OK | MB_ICONERROR);
}

/* This program again, as setup's window. */
static BOOL open_setup(HWND owner)
{
    wchar_t self[MAX_PATH];

    GetModuleFileNameW(NULL, self, MAX_PATH);
    return (INT_PTR)ShellExecuteW(owner, L"open", self, L"--setup", g_root, SW_SHOWNORMAL) > 32;
}

static DWORD WINAPI latest_thread(void *unused)
{
    wchar_t self[MAX_PATH];
    char *text;

    (void)unused;
    GetModuleFileNameW(NULL, self, MAX_PATH);
    if (!(text = output_of(self, L"--latest", 30000)))
        return 0;
    text[strcspn(text, "\r\n")] = 0;
    if (text[0]) {
        wchar_t *version = malloc(64 * sizeof *version);
        if (version) {
            widen(text, version, 64);
            PostMessageW(g_win, WM_APP_LATEST, 0, (LPARAM)version);
        }
    }
    free(text);
    return 0;
}

static void about_text(void)
{
    wchar_t text[256];

    if (g_newer[0])
        _snwprintf(text, 256, L"Version %ls is available.", g_newer);
    else
        _snwprintf(text, 256, L"Version %ls", g_version);
    text[255] = 0;
    header_text(g_win, HEADER_VERSION, text);
    ShowWindow(g_update, g_newer[0] ? SW_SHOW : SW_HIDE);
}

static void create_controls(void)
{
    RECT c, page;
    int W, H, x, y, w, x2, w2, i, v, M;
    TCITEMW item = { TCIF_TEXT };
    static const wchar_t *const kTabs[PAGES] = { L"Graphics", L"Textures", L"Controls and sound", L"Mods",
                                                  L"Saves", L"Help" };
    LVCOLUMNW col = { LVCF_TEXT | LVCF_WIDTH };

    GetClientRect(g_win, &c);
    W = c.right;
    H = c.bottom;
    g_made_for.cx = W;
    g_made_for.cy = H;
    M = S(16);

    g_update = control(L"BUTTON", L"Update\u2026", WS_TABSTOP | BS_PUSHBUTTON, -1, ID_UPDATE, 0, 0, 0, 0);
    header_button(g_update);
    header_text(g_win, HEADER_NAME, g_name);
    header_text(g_win, HEADER_HINT, L"In game, press Esc or Back + Start to open the settings menu.");

    g_tabs = control(WC_TABCONTROLW, L"", WS_TABSTOP | WS_CLIPSIBLINGS, -1, ID_TABS, S(10), S(98),
                     W - S(20), H - S(98) - S(54));
    follows(g_tabs, WIDER | TALLER);
    for (i = 0; i < PAGES; i++) {
        if (i == PAGE_MODS && !g_mods)
            continue;           /* a game without mods has no Mods tab */
        if (i == PAGE_TEXTURES && !g_texexe[0])
            continue;
        item.pszText = (LPWSTR)kTabs[i];
        SendMessageW(g_tabs, TCM_INSERTITEMW, g_tab_count, (LPARAM)&item);
        g_tab_page[g_tab_count++] = i;
    }
    /* Under the pages' controls, which it would paint over (WS_CLIPSIBLINGS only
     * leaves out the siblings above it). */
    SetWindowPos(g_tabs, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
    GetClientRect(g_tabs, &page);
    SendMessageW(g_tabs, TCM_ADJUSTRECT, FALSE, (LPARAM)&page);
    OffsetRect(&page, S(10), S(98));
    x = page.left + S(10);
    w = page.right - page.left - S(20);
    x2 = x + S(470);                    /* a page's right half: what explains the left one */
    w2 = w - S(470);

    /* Graphics: the game's Basic settings, in its groups. */
    y = page.top + S(8);
    if (!g_rows)
        control(L"STATIC", L"Could not load the settings. Choose Repair or update under Help.",
                SS_NOPREFIX, PAGE_GRAPHICS, 0, x, y, S(450), S(40));
    for (i = 0; i < g_rows; i++) {
        wchar_t label[96];

        if (g_row[i].group && i)
            y += S(10);
        _snwprintf(label, 96, L"%ls%ls", g_row[i].label, g_row[i].forced[0] ? L" *" : L"");
        label[95] = 0;
        g_row[i].title = control(L"STATIC", label, SS_NOPREFIX | SS_CENTERIMAGE, PAGE_GRAPHICS, 0, x, y,
                                 S(200), S(26));
        g_row[i].combo = control(WC_COMBOBOXW, L"", WS_TABSTOP | WS_VSCROLL | CBS_DROPDOWNLIST,
                                 PAGE_GRAPHICS, ID_ROW + i, x + S(205), y, S(245), S(240));
        for (v = 0; v < g_row[i].values; v++)
            SendMessageW(g_row[i].combo, CB_ADDSTRING, 0, (LPARAM)g_row[i].value[v]);
        y += S(30);
    }
    g_tip = text_box(L"Select a setting to see its description.\r\n\r\n"
                     L"You can also change these in game.",
                     PAGE_GRAPHICS, x2, page.top + S(8), w2, page.bottom - page.top - S(16));
    follows(g_tip, WIDER | TALLER);
    /* As far above the panel's bottom as the first row is below its top. */
    g_defaults = control(L"BUTTON", L"Defaults", WS_TABSTOP | BS_PUSHBUTTON, PAGE_GRAPHICS, ID_DEFAULTS, x,
                         page.bottom - S(8 + 28), S(110), S(28));
    follows(g_defaults, DOWN);

    if (g_texexe[0]) {
        wchar_t text[700];

        y = page.top + S(8);
        follows(control(L"STATIC", L"Upscaled textures\n\n"
                           L"Sharper, 2x versions of the game's textures, created on this PC from your copy of "
                           L"the game.",
                SS_NOPREFIX, PAGE_TEXTURES, 0, x, y, w, S(56)), WIDER);
        _snwprintf(text, 700, L"Time to create: %ls\nDisk space: %.1f GB\n"
                              L"Video memory: up to 1 GB",
                   g_tex_time[0] ? g_tex_time : L"a few minutes", g_tex_mb / 1000.0);
        text[699] = 0;
        follows(control(L"STATIC", text, SS_NOPREFIX, PAGE_TEXTURES, 0, x, y + S(66), w, S(60)), WIDER);
        g_tex_state = control(L"STATIC", L"", SS_NOPREFIX | SS_CENTERIMAGE | SS_ENDELLIPSIS, PAGE_TEXTURES, 0, x,
                              y + S(140), w, S(22));
        follows(g_tex_state, WIDER);
        g_tex_bar = control(PROGRESS_CLASSW, L"", 0, PAGE_TEXTURES, 0, x, y + S(166), w, S(18));
        follows(g_tex_bar, WIDER);
        g_tex_make = control(L"BUTTON", L"Create", WS_TABSTOP | BS_PUSHBUTTON, PAGE_TEXTURES, ID_TEX_MAKE, x,
                             y + S(196), S(110), S(28));
        g_tex_delete = control(L"BUTTON", L"Delete\u2026", WS_TABSTOP | BS_PUSHBUTTON, PAGE_TEXTURES,
                               ID_TEX_DELETE, x + S(120), y + S(196), S(110), S(28));
        g_tex_use = control(L"BUTTON", L"Use upscaled textures (F7 in game)",
                            WS_TABSTOP | BS_AUTOCHECKBOX, PAGE_TEXTURES, ID_TEX_USE, x, y + S(240), w, S(24));
        follows(g_tex_use, WIDER);
    }

    /* Controls and sound: what acts only from a start. */
    y = page.top + S(8);
    g_keyboard = control(L"BUTTON", L"Use the keyboard as controller 1",
                         WS_TABSTOP | BS_AUTOCHECKBOX, PAGE_CONTROLS, ID_KEYBOARD, x, y, w, S(24));
    follows(g_keyboard, WIDER);
    g_keylist = control(WC_LISTVIEWW, L"", WS_BORDER | LVS_REPORT | LVS_NOSORTHEADER | LVS_SINGLESEL,
                        PAGE_CONTROLS, 0, x, y + S(30), S(450), page.bottom - S(8) - y - S(30));
    follows(g_keylist, TALLER);
    col.cx = S(200);
    col.pszText = L"Key";
    SendMessageW(g_keylist, LVM_INSERTCOLUMNW, 0, (LPARAM)&col);
    col.cx = S(450 - 200 - 30);
    col.pszText = L"Controller";
    SendMessageW(g_keylist, LVM_INSERTCOLUMNW, 1, (LPARAM)&col);
    for (i = 0; i < g_keys; i++) {
        LVITEMW it = { LVIF_TEXT };
        it.iItem = i;
        it.pszText = g_key[i][0];
        SendMessageW(g_keylist, LVM_INSERTITEMW, 0, (LPARAM)&it);
        it.iSubItem = 1;
        it.pszText = g_key[i][1];
        SendMessageW(g_keylist, LVM_SETITEMTEXTW, i, (LPARAM)&it);
    }
    for (i = 0; i < SWITCHES; i++) {
        control(L"STATIC", kSwitch[i].label, SS_NOPREFIX | SS_CENTERIMAGE, PAGE_CONTROLS, 0, x2, y, S(120),
                S(26));
        g_switch[i] = control(WC_COMBOBOXW, L"", WS_TABSTOP | CBS_DROPDOWNLIST, PAGE_CONTROLS,
                              i ? ID_RUMBLE : ID_SOUND, x2 + S(130), y, w2 - S(130), S(200));
        follows(g_switch[i], WIDER);
        for (v = 0; v < 3 && kSwitch[i].value[v]; v++)
            SendMessageW(g_switch[i], CB_ADDSTRING, 0, (LPARAM)kSwitch[i].value[v]);
        y += S(32);
    }
    g_controls_text = text_box(L"Sound\r\n"
                               L"Stereo: for two speakers or headphones.\r\n"
                               L"5.1 surround: for surround speakers, or a headset set to 5.1 in Windows.\r\n\r\n"
                               L"Rumble\r\n"
                               L"On: standard rumble.\r\n"
                               L"Original Xbox: weak rumble is softer, like on the original controller.",
                               PAGE_CONTROLS, x2, y + S(4), w2, page.bottom - S(8) - y - S(4));
    follows(g_controls_text, WIDER | TALLER);

    /* Mods: what the game lists, each off until ticked unless the list says otherwise. */
    if (g_mods) {
        y = page.top + S(8);
        g_modlist = control(WC_LISTVIEWW, L"", WS_TABSTOP | WS_BORDER | LVS_REPORT | LVS_NOCOLUMNHEADER |
                            LVS_SINGLESEL | LVS_SHOWSELALWAYS, PAGE_MODS, ID_MODS, x, y, S(450),
                            page.bottom - S(8 + 28 + 8) - y);
        follows(g_modlist, TALLER);
        SendMessageW(g_modlist, LVM_SETEXTENDEDLISTVIEWSTYLE, LVS_EX_CHECKBOXES | LVS_EX_FULLROWSELECT,
                     LVS_EX_CHECKBOXES | LVS_EX_FULLROWSELECT);
        col.cx = S(450 - 28);
        col.pszText = L"Mod";
        SendMessageW(g_modlist, LVM_INSERTCOLUMNW, 0, (LPARAM)&col);
        g_mods_filling = TRUE;
        for (i = 0; i < g_mods; i++) {
            LVITEMW it = { LVIF_TEXT };
            it.iItem = i;
            it.pszText = g_mod[i].name;
            SendMessageW(g_modlist, LVM_INSERTITEMW, 0, (LPARAM)&it);
        }
        g_mods_filling = FALSE;
        g_mod_text = text_box(L"", PAGE_MODS, x2, y, w2, page.bottom - S(8) - y);
        follows(g_mod_text, WIDER | TALLER);
        mod_text(-1);
        g_mods_defaults = control(L"BUTTON", L"Defaults", WS_TABSTOP | BS_PUSHBUTTON, PAGE_MODS,
                                  ID_MODS_DEFAULTS, x, page.bottom - S(8 + 28), S(110), S(28));
        follows(g_mods_defaults, DOWN);
        g_mods_off = control(L"BUTTON", L"All off", WS_TABSTOP | BS_PUSHBUTTON, PAGE_MODS, ID_MODS_OFF,
                             x + S(120), page.bottom - S(8 + 28), S(110), S(28));
        follows(g_mods_off, DOWN);
    }

    /* Saves. */
    y = page.top + S(8);
    g_saves_text = control(L"STATIC", L"", SS_NOPREFIX, PAGE_SAVES, 0, x, y, w, S(20));
    follows(g_saves_text, WIDER);
    control(L"BUTTON", L"Open saves folder", WS_TABSTOP | BS_PUSHBUTTON, PAGE_SAVES, ID_OPEN_SAVES, x,
            y + S(26), S(200), S(28));
    control(L"BUTTON", L"Import saves\u2026", WS_TABSTOP | BS_PUSHBUTTON, PAGE_SAVES,
            ID_COPY_SAVES, x + S(210), y + S(26), S(200), S(28));
    follows(control(L"STATIC", L"Backups are made before every update, import and restore.", SS_NOPREFIX,
            PAGE_SAVES, 0, x, y + S(74), w, S(20)), WIDER);
    g_backups = control(WC_LISTBOXW, L"", WS_TABSTOP | WS_BORDER | WS_VSCROLL | LBS_NOTIFY |
                        LBS_NOINTEGRALHEIGHT, PAGE_SAVES, ID_BACKUPS, x, y + S(98), w,
                        page.bottom - S(8 + 28 + 8) - y - S(98));
    follows(g_backups, WIDER | TALLER);
    g_restore = control(L"BUTTON", L"Restore backup\u2026", WS_TABSTOP | BS_PUSHBUTTON, PAGE_SAVES,
                        ID_RESTORE, x, page.bottom - S(8 + 28), S(200), S(28));
    follows(g_restore, DOWN);
    follows(control(L"BUTTON", L"Open backups folder", WS_TABSTOP | BS_PUSHBUTTON, PAGE_SAVES, ID_OPEN_BACKUPS,
            x + S(210), page.bottom - S(8 + 28), S(200), S(28)), DOWN);

    /* Help. */
    {
        static const struct { int id; const wchar_t *button, *text; } kHelp[] = {
            { ID_REPORT, L"Copy problem report", L"Copies the setup and game logs, to paste into a bug report." },
            { ID_LOGS, L"Open logs folder", L"Setup and game logs." },
            { ID_README, L"Open README", L"Requirements, installation and updates." },
            { ID_CACHE, L"Clear shader cache", L"Try this if the game used to work and no longer launches." },
            { ID_REPAIR, L"Repair or update\u2026", L"Opens setup, which builds the game again or installs a newer version." } };
        y = page.top + S(8);
        for (i = 0; i < (int)(sizeof kHelp / sizeof *kHelp); i++) {
            control(L"BUTTON", kHelp[i].button, WS_TABSTOP | BS_PUSHBUTTON, PAGE_HELP, kHelp[i].id, x, y,
                    S(200), S(28));
            follows(control(L"STATIC", kHelp[i].text, SS_NOPREFIX | SS_CENTERIMAGE, PAGE_HELP, 0, x + S(212), y,
                    w - S(212), S(28)), WIDER);
            y += S(38);
        }
    }

    g_status = control(L"STATIC", L"", SS_NOPREFIX | SS_CENTERIMAGE, -1, 0, M, H - S(42), W - 2 * M - S(240),
                       S(30));
    follows(g_status, WIDER | DOWN);
    g_play = control(L"BUTTON", L"Play", WS_TABSTOP | BS_DEFPUSHBUTTON, -1, ID_PLAY, W - M - S(230),
                     H - S(42), S(110), S(30));
    follows(g_play, RIGHT | DOWN);
    follows(control(L"BUTTON", L"Close", WS_TABSTOP | BS_PUSHBUTTON, -1, ID_CLOSE, W - M - S(110),
                      H - S(42), S(110), S(30)), RIGHT | DOWN);
    show_page(PAGE_GRAPHICS);
}

static void resized(int width, int height)
{
    const int more_w = width - g_made_for.cx, more_h = height - g_made_for.cy;
    HDWP all = BeginDeferWindowPos(g_places);
    int i;

    for (i = 0; i < g_places; i++) {
        const int f = g_place[i].follow;

        if (all && g_place[i].h != g_update)            /* the header's */
            all = DeferWindowPos(all, g_place[i].h, NULL, g_place[i].x + (f & RIGHT ? more_w : 0),
                                 g_place[i].y + (f & DOWN ? more_h : 0), g_place[i].w + (f & WIDER ? more_w : 0),
                                 g_place[i].tall + (f & TALLER ? more_h : 0),
                                 SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOCOPYBITS);
    }
    if (all)
        EndDeferWindowPos(all);
    text_room(g_tip);
    text_room(g_controls_text);
    if (g_mod_text)
        text_room(g_mod_text);
    RedrawWindow(g_win, NULL, NULL, RDW_INVALIDATE | RDW_ERASE | RDW_FRAME | RDW_ALLCHILDREN);
}

static LRESULT CALLBACK window(HWND h, UINT message, WPARAM w, LPARAM l)
{
    if (header_message(h, message, w, l))
        return 0;
    switch (message) {
    case WM_COMMAND: {
        int id = LOWORD(w), code = HIWORD(w);

        if (id >= ID_ROW && id < ID_ROW + g_rows) {
            if (code == CBN_SETFOCUS)
                tip_of(id - ID_ROW);
            else if (code == CBN_SELCHANGE)
                graphics_write(id - ID_ROW), graphics_enable();
            return 0;
        }
        switch (id) {
        case ID_PLAY:
        case IDOK:
            if (!g_tex.process && !game_running() && start_game(L"", h, NULL))
                DestroyWindow(h);
            break;
        case ID_CLOSE:
        case IDCANCEL:
            if (may_close())
                DestroyWindow(h);
            break;
        case ID_UPDATE:
        case ID_REPAIR:
            if (may_close() && open_setup(h))
                DestroyWindow(h);
            break;
        case ID_DEFAULTS: {
            graphics_write(-1);
            graphics_read();
            break;
        }
        case ID_TEX_MAKE:
            if (g_tex.process)
                textures_cancel();
            else
                textures_make();
            break;
        case ID_TEX_DELETE:
            textures_delete();
            break;
        case ID_TEX_USE:
            if (code == BN_CLICKED)
                textures_use(SendMessageW(g_tex_use, BM_GETCHECK, 0, 0) == BST_CHECKED);
            textures_note();
            break;
        case ID_KEYBOARD:
            if (code == BN_CLICKED)
                switches_write();
            break;
        case ID_SOUND:
        case ID_RUMBLE:
            if (code == CBN_SELCHANGE)
                switches_write();
            break;
        case ID_OPEN_SAVES:
            open_folder(L"saves");
            break;
        case ID_COPY_SAVES:
            copy_saves();
            break;
        case ID_BACKUPS:
            if (code == LBN_SELCHANGE)
                EnableWindow(g_restore, !g_running);
            else if (code == LBN_DBLCLK && !g_running)
                restore_backup();
            break;
        case ID_RESTORE:
            restore_backup();
            break;
        case ID_OPEN_BACKUPS:
            open_folder(L"saves-backup");
            break;
        case ID_LOGS:
            open_folder(L"logs");
            break;
        case ID_REPORT:
            problem_report();
            break;
        case ID_README: {
            wchar_t readme[MAX_PATH];
            path(readme, L"%lsREADME.txt", g_root);
            ShellExecuteW(h, L"open", readme, NULL, NULL, SW_SHOWNORMAL);
            break;
        }
        case ID_CACHE:
            clear_cache();
            break;
        case ID_MODS_OFF:
        case ID_MODS_DEFAULTS: {
            int i;
            g_mods_filling = TRUE;
            for (i = 0; i < g_mods; i++)
                mods_tick(i, id == ID_MODS_DEFAULTS && g_mod[i].default_on);
            g_mods_filling = FALSE;
            mods_write();
            break;
        }
        }
        return 0;
    }
    case WM_NOTIFY:
        if (((NMHDR *)l)->hwndFrom == g_tabs && ((NMHDR *)l)->code == TCN_SELCHANGE) {
            int tab = (int)SendMessageW(g_tabs, TCM_GETCURSEL, 0, 0);
            if (tab >= 0 && tab < g_tab_count)
                show_page(g_tab_page[tab]);
        } else if (g_mods && ((NMHDR *)l)->hwndFrom == g_modlist
                   && ((NMHDR *)l)->code == LVN_ITEMCHANGED) {
            NMLISTVIEW *n = (NMLISTVIEW *)l;
            if (!(n->uChanged & LVIF_STATE))
                return 0;
            if ((n->uNewState & LVIS_SELECTED) && !(n->uOldState & LVIS_SELECTED))
                mod_text(n->iItem);
            /* A tick changed by the player (the list's own first state, 0, is none). */
            if (!g_mods_filling && ((n->uNewState ^ n->uOldState) & LVIS_STATEIMAGEMASK)
                && (n->uOldState & LVIS_STATEIMAGEMASK))
                mods_write();
        }
        return 0;
    case WM_CTLCOLORBTN:                /* a button's corners, on a page the panel's colour */
        return (LRESULT)(on_page((HWND)l) ? pane_brush() : GetSysColorBrush(COLOR_WINDOW));
    case WM_CTLCOLORSTATIC:
        if (l && ((HWND)l == g_tip || (HWND)l == g_mod_text || (HWND)l == g_controls_text))
            break;
        SetBkMode((HDC)w, TRANSPARENT);
        return (LRESULT)(on_page((HWND)l) ? pane_brush() : GetSysColorBrush(COLOR_WINDOW));
    case WM_SIZE:
        if (g_places && w != SIZE_MINIMIZED)
            resized(LOWORD(l), HIWORD(l));
        return 0;
    case WM_TIMER:
        running_is(game_running());
        return 0;
    case WM_ACTIVATE:
        if (LOWORD(w) != WA_INACTIVE)
            running_is(game_running());
        break;
    case WM_APP_LATEST:
        wcsncpy(g_newer, (wchar_t *)l, 63);
        free((void *)l);
        about_text();
        return 0;
    case WM_APP_TEX_LINE:
        textures_line((const wchar_t *)l);
        free((void *)l);
        return 0;
    case WM_APP_TEX_END:
        textures_ended((DWORD)w);
        return 0;
    case WM_CLOSE:
        if (!may_close())
            return 0;
        break;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(h, message, w, l);
}

static void read_folder(void)
{
    wchar_t file[MAX_PATH];
    char *text, *p;

    path(file, L"%lsVERSION", g_root);
    if ((text = read_file(file, NULL))) {      /* "<release> <version>", "<owner/repo> <commit>" */
        char release[64], version[64], repo[256];
        if (sscanf(text, "%63s %63s %255s", release, version, repo) == 3) {
            strcpy(g_release8, release);
            widen(release, g_release, 64);
            widen(version, g_version, 64);
            widen(repo, g_repo, 256);
        }
        free(text);
    }
    /* The game's name, from setup's description of it. */
    path(file, L"%lssource\\game\\config\\setup.json", g_root);
    if ((text = read_file(file, NULL))) {
        if ((p = strstr(text, "\"textures\""))) {     /* { "mb": 1700, "time": "..." } */
            char time[128] = "";
            sscanf(p, "\"textures\" : { \"mb\" : %d , \"time\" : \"%127[^\"]", &g_tex_mb, time);
            widen(time, g_tex_time, 128);
        }
        if ((p = strstr(text, "\"name\"")) && (p = strchr(p + 6, '"'))) {
            char *end = strchr(++p, '"');
            if (end) {
                *end = 0;
                widen(p, g_name, 256);
            }
        }
        free(text);
    }
}

/* Whether bin\ has the game, made from this version (bin\VERSION, which
 * tools/setup/build.py writes last). */
static BOOL built(void)
{
    wchar_t file[MAX_PATH];
    char *now, *made;
    BOOL same;

    if (!exists(g_exe))
        return FALSE;
    path(file, L"%lsVERSION", g_root);
    now = read_file(file, NULL);
    path(file, L"%lsbin\\VERSION", g_root);
    made = read_file(file, NULL);
    same = now && made && !strcmp(now, made);
    free(now);
    free(made);
    return same;
}

/* Whether the first argument is one of setup's (tools/setup/setup.c), or this is
 * named setup.exe, as older versions' updates want it. */
static BOOL setup_asked(const wchar_t *rest)
{
    static const wchar_t *const kSetup[] = { L"--setup", L"--prepare", L"--latest", L"--updated" };
    wchar_t self[MAX_PATH], *name;
    size_t i, n = wcscspn(rest, L" \t");

    for (i = 0; i < sizeof kSetup / sizeof *kSetup; i++)
        if (n == wcslen(kSetup[i]) && !wcsncmp(rest, kSetup[i], n))
            return TRUE;
    GetModuleFileNameW(NULL, self, MAX_PATH);
    self[MAX_PATH - 1] = 0;
    name = wcsrchr(self, L'\\');
    return name && !_wcsicmp(name + 1, L"setup.exe");
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR args, int show)
{
    INITCOMMONCONTROLSEX icc = { sizeof icc, ICC_TAB_CLASSES | ICC_LISTVIEW_CLASSES | ICC_STANDARD_CLASSES
                                                | ICC_PROGRESS_CLASS };
    wchar_t *rest, title[300];
    MSG msg;
    DWORD n = GetModuleFileNameW(NULL, g_root, MAX_PATH);

    (void)previous;
    (void)args;
    if (!n || n >= MAX_PATH || !wcsrchr(g_root, L'\\'))
        return 1;
    wcsrchr(g_root, L'\\')[1] = 0;
    path(g_exe, L"%lsbin\\%ls", g_root, WIDEN(XR_GAME_EXE));
    path(g_texexe, L"%ls", g_exe);
    if (wcsrchr(g_texexe, L'.') && wcslen(g_texexe) + 10 < MAX_PATH)
        wcscpy(wcsrchr(g_texexe, L'.'), L"-textures.exe");
    if (!exists(g_texexe))
        g_texexe[0] = 0;
    read_folder();

    rest = arguments(GetCommandLineW());
    if (setup_asked(rest) || !built())
        return setup_main(instance, show);
    /* Arguments: the game at once, as before the launcher had a window. */
    if (*rest) {
        DWORD code = 0;
        BOOL wait = GetEnvironmentVariableW(L"RECOMPLAUNCHER", NULL, 0) != 0;

        return start_game(wcscmp(rest, L"--play") ? rest : L"", NULL, wait ? &code : NULL) ? (int)code : 1;
    }

    CoInitializeEx(NULL, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
    InitCommonControlsEx(&icc);
    describe();
    textures_version();

    _snwprintf(title, 300, L"%ls %ls", g_name, g_version);
    title[299] = 0;
    g_win = window_open(instance, window, L"xboxrecomp launcher", title, &g_dpi, &g_font);
    if (!g_win)
        return 1;
    create_controls();
    about_text();
    graphics_read();
    switches_read();
    mods_read();
    running_is(game_running());
    SetTimer(g_win, TIMER_RUNNING, 1000, NULL);
    ShowWindow(g_win, show);
    SetFocus(g_play);
    CloseHandle(CreateThread(NULL, 0, latest_thread, NULL, 0, NULL));

    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        if (!IsDialogMessageW(g_win, &msg)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
    return 0;
}

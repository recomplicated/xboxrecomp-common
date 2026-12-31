/* What setup.c (the window), steps.c (its work), update.c (updates, saves
 * backup) and unzip.c share. */
#ifndef SETUP_H
#define SETUP_H

#include "files.h"

#define WM_APP_OUTPUT (WM_APP + 1)      /* lParam: struct chunk *, freed by the window */
#define WM_APP_DONE (WM_APP + 2)        /* wParam: 0 once the game is built */
#define WM_APP_CHECKED (WM_APP + 3)     /* wParam: one of enum checked */
#define WM_APP_UPDATED (WM_APP + 4)     /* wParam: TRUE once the new files are in place */

enum checked { CHECK_LATEST, CHECK_NEWER, CHECK_FAILED };

struct chunk {
    DWORD size;
    char data[];
};

/* The latest release, once check_thread found one newer than this. */
struct release {
    wchar_t version[64];
    wchar_t url[2048];
    char sha256[65];
    char *notes;                /* UTF-8, as written on GitHub */
};

extern HWND g_win;
extern HANDLE g_job;                    /* what steps.c starts ends with setup */
extern wchar_t g_root[MAX_PATH];        /* the release folder, ending in \ */
extern wchar_t g_launcher[MAX_PATH];    /* "<title>.exe", this program */
extern wchar_t g_id[64];                /* bin\<id>.exe is the game */
extern wchar_t g_version[64];
extern wchar_t g_release_name[64];      /* the zip's name before -<version> */
extern wchar_t g_repo[256];             /* owner/name on GitHub */
extern struct release g_latest;
extern BOOL g_prepare;                  /* --prepare: no window, everything to stdout */
extern double g_share;                  /* the build's part of its progress, up to 1 */

/* Text for the output box, from any thread: \r starts the line over. */
void say(const wchar_t *format, ...);
void say_bytes(const char *utf8, DWORD size);   /* a character may be cut */
/* With --prepare, a line "progress <0 to 1> <text>" for the program that asked. */
void progress(double done, const wchar_t *format, ...);
/* A game launcher started this (RecompLauncher, Quiver): it does the updates. */
BOOL from_launcher(void);
/* A whole file, NUL-terminated and malloc'd; NULL if it cannot be read. */
char *read_file(const wchar_t *path);
/* Formats into out[MAX_PATH]. */
void path(wchar_t *out, const wchar_t *format, ...);
/* The string value of the first "key" in JSON at or after text, decoded;
 * malloc'd UTF-8, or NULL. *end, if given, is set past the value. */
char *json_string(const char *text, const char *key, const char **end);
int compare_versions(const wchar_t *a, const wchar_t *b);

/* A URL into a file, the progress shown; FALSE with the last error set, to the
 * HTTP status if that was not 200. */
BOOL download(const wchar_t *url, const wchar_t *to);
/* Where a download is among setup's steps (steps.c). */
void download_progress(DWORD done, DWORD total);
BOOL sha256_matches(const wchar_t *file, const char *hex);
/* A zip into a folder; FALSE if any of it is damaged or could not be written. */
BOOL unzip(const wchar_t *zip, const wchar_t *to);

/* Wine's version, Proton's too; NULL on Windows. */
const char *wine_version(void);

DWORD run_steps(const wchar_t *disc);           /* the disc or ""; 0 once the game is built */

/* With --prepare, once the game is built: its textures drawn larger, and the setting
 * that uses them on. from: where that starts in the progress; why: what went wrong. */
enum textures { TEXTURES_THERE, TEXTURES_MADE, TEXTURES_FAILED };
enum textures make_textures(double from, wchar_t *why, int n);

DWORD WINAPI steps_thread(void *disc);          /* the same, on a thread; malloc'd */
DWORD WINAPI check_thread(void *unused);
DWORD WINAPI update_thread(void *unused);

#endif

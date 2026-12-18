/* What setup.c (the window) and update.c (updates, saves backup) share. */
#ifndef SETUP_H
#define SETUP_H

#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#define _WIN32_WINNT 0x0A00
#define WINVER 0x0A00
#include <windows.h>

#define WM_APP_OUTPUT (WM_APP + 1)      /* lParam: struct chunk *, freed by the window */
#define WM_APP_DONE (WM_APP + 2)        /* wParam: setup.ps1's exit code */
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
extern wchar_t g_root[MAX_PATH];        /* the release folder, ending in \ */
extern wchar_t g_version[64];
extern wchar_t g_release_name[64];      /* the zip's name before -<version> */
extern wchar_t g_repo[256];             /* owner/name on GitHub */
extern struct release g_latest;

BOOL exists(const wchar_t *path);
/* Text for the output box, from any thread: \r starts the line over. */
void say(const wchar_t *format, ...);
/* The string value of the first "key" in JSON at or after text, decoded;
 * malloc'd UTF-8, or NULL. *end, if given, is set past the value. */
char *json_string(const char *text, const char *key, const char **end);
int compare_versions(const wchar_t *a, const wchar_t *b);
BOOL delete_tree(const wchar_t *path);

DWORD WINAPI check_thread(void *unused);
DWORD WINAPI update_thread(void *unused);

#endif

/*
 * A windowed game's log file, startup errors and release folders (see
 * xr_host.h).
 */
#include "xr_host.h"
#include "xr_mods.h"
#include "../nv2a_vk/nv2a_vk_settings.h"   /* beside kernel.h's folder in the toolkit */
#include "../platform/host_log.h"
#include "../input/keyboard.h"
#include "../input/input_map.h"

#include <windows.h>
#include <io.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

/* Set in the environment once the log is ours: a relaunched title appends. */
#define OWN_LOG L"XR_OWN_LOG"

static int s_own_log;
static wchar_t s_log_name[MAX_PATH];

/* The folder above the exe's, with its last backslash; the exe's name without
 * its extension in name. 0 when the path is too long. */
static int root_folder(wchar_t root[MAX_PATH], wchar_t name[MAX_PATH])
{
    DWORD n = GetModuleFileNameW(NULL, root, MAX_PATH);
    wchar_t *slash, *dot;

    if (!n || n >= MAX_PATH || !(slash = wcsrchr(root, L'\\')))
        return 0;
    wcscpy(name, slash + 1);
    if ((dot = wcsrchr(name, L'.')) != NULL)
        *dot = 0;
    *slash = 0;
    if (!(slash = wcsrchr(root, L'\\')))
        return 0;
    slash[1] = 0;
    return 1;
}

static int usable(FILE *f)
{
    return _fileno(f) >= 0 && _get_osfhandle(_fileno(f)) != -1;
}

/* Whether the command line, after the program's own name, is just this. */
static int only_argument(const wchar_t *wanted)
{
    const wchar_t *line = GetCommandLineW();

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
    return !wcscmp(line, wanted);
}

void xr_log_open(void)
{
    wchar_t root[MAX_PATH], name[MAX_PATH], path[2 * MAX_PATH];
    int again = GetEnvironmentVariableW(OWN_LOG, NULL, 0) != 0;

    /* The launcher's question (xr_launcher.c): the settings it offers, on stdout,
     * and nothing else started. */
    if (only_argument(L"--settings")) {
        char keys[128];
        const char *guest;
        int c;

        nv2a_vk_settings_describe(stdout);
        for (c = 0; c < INPUT_CONTROL_COUNT; c++)       /* the keys in use: the game's, and [keys] */
            if (xbox_InputKeyboardKeys(c, keys, sizeof keys, &guest))
                printf("key\t%s\t%s\n", keys, guest);
        xr_mods_describe(stdout);                       /* the game's mods */
        fflush(stdout);
        ExitProcess(0);
    }

    if (again || !usable(stderr)) {
        if (!root_folder(root, name))
            return;
        _snwprintf(path, 2 * MAX_PATH, L"%lslogs", root);
        CreateDirectoryW(path, NULL);
        _snwprintf(s_log_name, MAX_PATH, L"%ls.log", name);
        s_log_name[MAX_PATH - 1] = 0;
        _snwprintf(path, 2 * MAX_PATH, L"%lslogs\\%ls", root, s_log_name);
        path[2 * MAX_PATH - 1] = 0;
        /* Append mode either way: the relaunching process still writes while
         * the next one starts. */
        if (!again)
            DeleteFileW(path);
        if (!_wfreopen(path, L"ab", stderr))
            return;
        s_own_log = 1;
        SetEnvironmentVariableW(OWN_LOG, L"1");
    }
    if (s_own_log || !usable(stdout)) {
        if (!usable(stdout) && !freopen("NUL", "wb", stdout))
            return;
        _dup2(_fileno(stderr), _fileno(stdout));
    }
}

int xr_installed(const char *save_dir_variable)
{
    wchar_t root[MAX_PATH], name[MAX_PATH], path[2 * MAX_PATH];
    const char *save_dir = getenv(save_dir_variable);

    if (!root_folder(root, name))
        return 0;
    _snwprintf(path, 2 * MAX_PATH, L"%lsVERSION", root);
    if (GetFileAttributesW(path) == INVALID_FILE_ATTRIBUTES)
        return 0;
    _snwprintf(path, 2 * MAX_PATH, L"%lslogs", root);
    CreateDirectoryW(path, NULL);
    if (!SetCurrentDirectoryW(path))
        return 0;
    if (!save_dir || !*save_dir)
        _putenv_s(save_dir_variable, "..\\saves");
    return 1;
}

void xr_fail(const char *format, ...)
{
    char text[1024];
    wchar_t wide[1024 + MAX_PATH + 32];
    va_list args;
    int n;

    va_start(args, format);
    vsnprintf(text, sizeof text, format, args);
    va_end(args);
    xbox_HostLog("%s\n", text);
    xbox_HostLogFlush();
    if (!s_own_log)
        return;
    n = MultiByteToWideChar(CP_ACP, 0, text, -1, wide, 1024);
    if (n > 0)
        _snwprintf(wide + n - 1, MAX_PATH + 32, L"\n\nLog: logs\\%ls", s_log_name);
    MessageBoxW(NULL, n > 0 ? wide : L"The game could not start.", L"The game could not start",
                MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
}

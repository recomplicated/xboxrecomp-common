/*
 * The release folder's "<game name>.exe": starts bin\<id>.exe beside it and
 * exits. It finds the game from its own path, so the folder can be moved,
 * unlike a shortcut. Built only for a release (XR_LAUNCHER_NAME in
 * cmake/recomp-game.cmake); XR_GAME_EXE is the game's file name.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

#define WIDEN2(s) L##s
#define WIDEN(s) WIDEN2(s)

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

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR args, int show)
{
    static wchar_t dir[MAX_PATH], exe[MAX_PATH], line[32768];
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    DWORD n = GetModuleFileNameW(NULL, dir, MAX_PATH);
    wchar_t *slash;

    (void)instance; (void)previous; (void)args; (void)show;
    if (!n || n >= MAX_PATH || !(slash = wcsrchr(dir, L'\\')))
        return 1;
    slash[1] = 0;
    _snwprintf(exe, MAX_PATH, L"%lsbin\\%ls", dir, WIDEN(XR_GAME_EXE));
    exe[MAX_PATH - 1] = 0;
    _snwprintf(dir + wcslen(dir), MAX_PATH - wcslen(dir), L"bin");
    _snwprintf(line, 32768, L"\"%ls\" %ls", exe, arguments(GetCommandLineW()));
    line[32767] = 0;

    GetStartupInfoW(&si);       /* the shortcut's or launcher's window state */
    if (!CreateProcessW(exe, line, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        wchar_t text[2 * MAX_PATH];
        _snwprintf(text, 2 * MAX_PATH,
                   L"Could not start %ls (error %lu).\n\n"
                   L"If it is missing, run setup.cmd in this folder again.",
                   exe, GetLastError());
        text[2 * MAX_PATH - 1] = 0;
        MessageBoxW(NULL, text, NULL, MB_OK | MB_ICONERROR);
        return 1;
    }
    AllowSetForegroundWindow(pi.dwProcessId);   /* the game's window comes to the front */
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}

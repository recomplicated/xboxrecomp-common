/*
 * Setup, the part of the release folder's "<title>.exe" that builds the game: the
 * program's other part, src/xr_launcher.c, comes here until this version is built,
 * and when asked to. Its steps (steps.c) run build.py with the build tools in
 * source\tools, with no console window, and it shows what they print. The game's name comes from
 * source\game\config\setup.json.
 * It also updates the folder to the game's latest release (update.c).
 * tools/release.py builds the program with the same llvm-mingw.
 *
 *   <title>.exe [disc image or unpacked folder]    until the game is built
 *                        (dragging one onto it works too)
 *   <title>.exe --setup  the window, also once it is built: repairs and updates
 *   <title>.exe --latest the newer version's number, if there is one
 *   <title>.exe --updated <old setup's process id> <old version>
 *                        the new version, started by the old one after an update
 *   <title>.exe --prepare [--game=<disc image or unpacked folder>] [--textures]
 *                        the same steps with no window, for a game launcher
 *                        (recomplauncher.json, tools/release.py): all it says goes to
 *                        stdout, with "progress <0 to 1> <text>" lines, the reason last
 *                        if it fails. Without a disc it builds from game-data\.
 *                        --textures also makes the upscaled textures. If that fails,
 *                        it says so and ends well: the game plays without them.
 *
 * Until 2026-12-31 setup was a program of its own, setup.exe, and the updates of
 * those versions need one in the zip: named so, this puts itself in place as
 * "<title>.exe" and starts that (hand_over).
 */
#include "setup.h"
#include <commctrl.h>
#include <commdlg.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

enum {
    ID_DISC = 100, ID_BROWSE, ID_SHORTCUT, ID_OUTPUT, ID_PLAY, ID_LABEL, ID_HINT, ID_STATUS,
    ID_ABOUT, ID_UPDATE
};
#define ID_INSTALL IDOK         /* Enter */
#define ID_CLOSE IDCANCEL       /* Esc */

HWND g_win;
wchar_t g_root[MAX_PATH];
wchar_t g_version[64];
wchar_t g_release_name[64];
wchar_t g_repo[256];
static HWND g_about, g_update, g_label, g_disc, g_browse, g_hint, g_shortcut, g_output, g_status;
static HWND g_install, g_play, g_close;
static HFONT g_font, g_mono;
static UINT g_dpi = 96;
static wchar_t g_script[MAX_PATH];
wchar_t g_launcher[MAX_PATH];           /* "<title>.exe", this program */
static wchar_t g_name[256] = L"the game";
wchar_t g_id[64];                       /* bin\<id>.exe is the game */
HANDLE g_job;
BOOL g_prepare;
double g_share = 1;
static BOOL g_running, g_ready, g_updating;
/* The output: UTF-8 bytes of a character not yet whole, where the last line
 * starts, and a \r seen (the next text overwrites that line: download progress). */
static char g_pending[4];
static int g_npending, g_line_start;
static BOOL g_cr;

static int scale(int v) { return MulDiv(v, g_dpi, 96); }

void say_bytes(const char *utf8, DWORD size)
{
    struct chunk *c;

    if (g_prepare) {
        DWORD put;
        WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), utf8, size, &put, NULL);
        return;
    }
    if (!(c = malloc(sizeof *c + size)))
        return;
    c->size = size;
    memcpy(c->data, utf8, size);
    if (!PostMessageW(g_win, WM_APP_OUTPUT, 0, (LPARAM)c))
        free(c);
}

void say(const wchar_t *format, ...)
{
    wchar_t text[2048];
    char utf8[3 * 2048];
    va_list args;
    int n;

    va_start(args, format);
    _vsnwprintf(text, 2048, format, args);
    va_end(args);
    text[2047] = 0;
    n = WideCharToMultiByte(CP_UTF8, 0, text, -1, utf8, sizeof utf8, NULL, NULL);
    if (n > 1)
        say_bytes(utf8, (DWORD)n - 1);
}

void progress(double done, const wchar_t *format, ...)
{
    wchar_t text[256];
    va_list args;

    if (!g_prepare)
        return;
    va_start(args, format);
    _vsnwprintf(text, 256, format, args);
    va_end(args);
    text[255] = 0;
    say(L"progress %.3f %ls\n", done * g_share, text);
}

BOOL from_launcher(void) { return GetEnvironmentVariableW(L"RECOMPLAUNCHER", NULL, 0) != 0; }

/* The game holds its exe open while it runs: no build or update then. */
static BOOL game_running(void)
{
    wchar_t exe[MAX_PATH];
    HANDLE f;

    _snwprintf(exe, MAX_PATH, L"%lsbin\\%ls.exe", g_root, g_id);
    exe[MAX_PATH - 1] = 0;
    f = CreateFileW(exe, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
    if (f != INVALID_HANDLE_VALUE) {
        CloseHandle(f);
        return FALSE;
    }
    return GetLastError() == ERROR_SHARING_VIOLATION;
}

char *read_file(const wchar_t *path)
{
    HANDLE f = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    LARGE_INTEGER size;
    char *data = NULL;
    DWORD n;

    if (f == INVALID_HANDLE_VALUE)
        return NULL;
    if (GetFileSizeEx(f, &size) && size.QuadPart < (1 << 20) && (data = malloc(size.QuadPart + 1))) {
        if (ReadFile(f, data, (DWORD)size.QuadPart, &n, NULL) && n == size.QuadPart) {
            data[n] = 0;
        } else {
            free(data);
            data = NULL;
        }
    }
    CloseHandle(f);
    return data;
}

/* A JSON string value as wide text in out. */
static void json_text(const char *json, const char *key, wchar_t *out, int n)
{
    char *value = json_string(json, key, NULL);
    if (value) {
        MultiByteToWideChar(CP_UTF8, 0, value, -1, out, n);
        out[n - 1] = 0;
        free(value);
    }
}

static void make_fonts(void)
{
    NONCLIENTMETRICSW m = { sizeof m };
    LOGFONTW mono = { 0 };

    if (g_font)
        DeleteObject(g_font);
    if (g_mono)
        DeleteObject(g_mono);
    if (!SystemParametersInfoForDpi(SPI_GETNONCLIENTMETRICS, sizeof m, &m, 0, g_dpi)) {
        m.lfMessageFont.lfHeight = -MulDiv(9, g_dpi, 72);
        wcscpy(m.lfMessageFont.lfFaceName, L"Segoe UI");
    }
    g_font = CreateFontIndirectW(&m.lfMessageFont);
    mono.lfHeight = -MulDiv(9, g_dpi, 72);
    mono.lfQuality = CLEARTYPE_QUALITY;
    wcscpy(mono.lfFaceName, L"Consolas");
    g_mono = CreateFontIndirectW(&mono);
}

static BOOL CALLBACK set_font(HWND child, LPARAM font)
{
    SendMessageW(child, WM_SETFONT, child == g_output ? (WPARAM)g_mono : (WPARAM)font, TRUE);
    return TRUE;
}

static void layout(void)
{
    RECT r;
    int m = scale(12), row = scale(25), button = scale(96), gap = scale(8), w, y, bottom;

    GetClientRect(g_win, &r);
    w = r.right - 2 * m;
    y = m;
    MoveWindow(g_about, m, y, w - scale(150) - gap, row, TRUE);
    MoveWindow(g_update, r.right - m - scale(150), y, scale(150), row, TRUE);
    y += row + scale(10);
    MoveWindow(g_label, m, y, w, scale(18), TRUE);
    y += scale(22);
    MoveWindow(g_disc, m, y, w - button - gap, row, TRUE);
    MoveWindow(g_browse, r.right - m - button, y, button, row, TRUE);
    y += row + scale(4);
    MoveWindow(g_hint, m, y, w, scale(18), TRUE);
    y += scale(24);
    MoveWindow(g_shortcut, m, y, w, scale(20), TRUE);
    y += scale(28);
    bottom = r.bottom - m - row;
    MoveWindow(g_output, m, y, w, bottom - gap - y, TRUE);
    MoveWindow(g_status, m, bottom, w - 2 * (button + gap), row, TRUE);
    MoveWindow(g_install, r.right - m - 2 * button - gap, bottom, button, row, TRUE);
    MoveWindow(g_play, r.right - m - 2 * button - gap, bottom, button, row, TRUE);
    MoveWindow(g_close, r.right - m - button, bottom, button, row, TRUE);
}

/* Appends text at the end of the output box. */
static void append(const wchar_t *text, int n)
{
    wchar_t *s = malloc((n + 1) * sizeof *s);
    int end = GetWindowTextLengthW(g_output);

    if (!s)
        return;
    memcpy(s, text, n * sizeof *s);
    s[n] = 0;
    SendMessageW(g_output, EM_SETSEL, end, end);
    SendMessageW(g_output, EM_REPLACESEL, FALSE, (LPARAM)s);
    free(s);
}

static void show_output(const char *data, DWORD size)
{
    int total = g_npending + (int)size, keep = 0, back = 0, wn, o = 0, i;
    char *bytes = malloc(total);
    wchar_t *w, *out;

    if (!bytes)
        return;
    memcpy(bytes, g_pending, g_npending);
    memcpy(bytes + g_npending, data, size);
    /* Keep a character cut by the pipe for the next chunk. */
    while (back < 3 && back < total && (bytes[total - 1 - back] & 0xC0) == 0x80)
        back++;
    if (back < total) {
        unsigned char lead = bytes[total - 1 - back];
        int need = lead >= 0xF0 ? 4 : lead >= 0xE0 ? 3 : lead >= 0xC0 ? 2 : 1;
        if (need > back + 1)
            keep = back + 1;
    }
    memcpy(g_pending, bytes + total - keep, keep);
    g_npending = keep;
    wn = MultiByteToWideChar(CP_UTF8, 0, bytes, total - keep, NULL, 0);
    w = malloc((wn + 1) * sizeof *w);
    out = malloc((2 * wn + 1) * sizeof *out);
    if (w && out) {
        int base = GetWindowTextLengthW(g_output);
        MultiByteToWideChar(CP_UTF8, 0, bytes, total - keep, w, wn);
        for (i = 0; i < wn; i++) {
            if (w[i] == L'\r') {
                g_cr = TRUE;
            } else if (w[i] == L'\n') {
                out[o++] = L'\r';
                out[o++] = L'\n';
                g_line_start = base + o;
                g_cr = FALSE;
            } else if (w[i]) {
                if (g_cr) {     /* overwrite the last line */
                    append(out, o);
                    SendMessageW(g_output, EM_SETSEL, g_line_start, -1);
                    SendMessageW(g_output, EM_REPLACESEL, FALSE, (LPARAM)L"");
                    base = g_line_start;
                    o = 0;
                    g_cr = FALSE;
                }
                out[o++] = w[i];
            }
        }
        append(out, o);
    }
    free(w);
    free(out);
    free(bytes);
}

static void set_status(const wchar_t *text) { SetWindowTextW(g_status, text); }

static void enable_choice(BOOL on)
{
    EnableWindow(g_disc, on);
    EnableWindow(g_browse, on);
    EnableWindow(g_shortcut, on);
    EnableWindow(g_install, on);
    EnableWindow(g_update, on);
    DragAcceptFiles(g_win, on);
}

/* Setup's steps (steps.c), with the disc chosen or "". */
static void start(const wchar_t *disc)
{
    HANDLE thread = CreateThread(NULL, 0, steps_thread, _wcsdup(disc), 0, NULL);

    if (!thread) {
        set_status(L"Could not start setup (no thread).");
        return;
    }
    CloseHandle(thread);
    g_running = TRUE;
    enable_choice(FALSE);
    set_status(L"Working: this takes several minutes.");
}

/* setup-linux.sh started this: it adds the game to Steam once setup has closed,
 * and Steam starts it from then on. Not named XR_*: Proton drops those. */
static BOOL from_linux_script(void)
{
    return GetEnvironmentVariableW(L"SETUP_FROM_LINUX", NULL, 0) != 0;
}

/* Tells setup-linux.sh what to add. */
static BOOL ask_for_steam(void)
{
    wchar_t file[MAX_PATH];
    char name[MAX_PATH * 3];
    FILE *f;
    int ok;

    path(file, L"%lslogs\\add-to-steam", g_root);
    if (!WideCharToMultiByte(CP_UTF8, 0, wcsrchr(g_launcher, L'\\') + 1, -1, name, sizeof name, NULL, NULL) ||
        !(f = _wfopen(file, L"wb")))
        return FALSE;
    ok = fputs(name, f) >= 0;
    return fclose(f) == 0 && ok;
}

/* A desktop shortcut to the launcher, named after it. */
static BOOL make_shortcut(void)
{
    wchar_t lnk[MAX_PATH], name[MAX_PATH], folder[MAX_PATH], *dot;
    PWSTR desktop;
    IShellLinkW *link;
    IPersistFile *file;
    HRESULT hr;

    wcscpy(name, wcsrchr(g_launcher, L'\\') + 1);
    if ((dot = wcsrchr(name, L'.')))
        *dot = 0;
    if (FAILED(SHGetKnownFolderPath(&FOLDERID_Desktop, 0, NULL, &desktop)))
        return FALSE;
    _snwprintf(lnk, MAX_PATH, L"%ls\\%ls.lnk", desktop, name);
    lnk[MAX_PATH - 1] = 0;
    CoTaskMemFree(desktop);
    wcscpy(folder, g_root);
    folder[wcslen(folder) - 1] = 0;
    if (FAILED(CoCreateInstance(&CLSID_ShellLink, NULL, CLSCTX_INPROC_SERVER, &IID_IShellLinkW, (void **)&link)))
        return FALSE;
    IShellLinkW_SetPath(link, g_launcher);
    IShellLinkW_SetWorkingDirectory(link, folder);
    IShellLinkW_SetDescription(link, g_name);
    hr = IShellLinkW_QueryInterface(link, &IID_IPersistFile, (void **)&file);
    if (SUCCEEDED(hr)) {
        hr = IPersistFile_Save(file, lnk, TRUE);
        IPersistFile_Release(file);
    }
    IShellLinkW_Release(link);
    return SUCCEEDED(hr);
}

static void finished(DWORD code)
{
    wchar_t text[400];
    FLASHWINFO flash = { sizeof flash, g_win, FLASHW_TRAY | FLASHW_TIMERNOFG, 0, 0 };

    g_running = FALSE;
    FlashWindowEx(&flash);
    if (code == 0) {
        g_ready = TRUE;
        if (SendMessageW(g_shortcut, BM_GETCHECK, 0, 0) == BST_CHECKED &&
            !(from_linux_script() ? ask_for_steam() : make_shortcut())) {
            const wchar_t *note = from_linux_script() ? L"\r\nCould not ask for the game to be added to Steam.\r\n"
                                                      : L"\r\nCould not make the desktop shortcut.\r\n";
            append(note, (int)wcslen(note));
        }
        _snwprintf(text, 400, from_linux_script() ? L"%ls is ready. Press Finish, then play from Steam."
                                                  : L"%ls is ready.", g_name);
        text[399] = 0;
        set_status(text);
        ShowWindow(g_install, SW_HIDE);
        ShowWindow(g_play, SW_SHOW);
        return;
    }
    set_status(L"Setup stopped: see above, or logs\\setup.log.");
    SetWindowTextW(g_install, L"Try again");
    enable_choice(TRUE);
}

static void install(void)
{
    wchar_t disc[MAX_PATH + 2], xbe[MAX_PATH], *s = disc;
    int n;

    GetWindowTextW(g_disc, disc, MAX_PATH);
    /* "Copy as path" pastes it in quotes. */
    while (*s == L' ' || *s == L'"')
        s++;
    n = (int)wcslen(s);
    while (n && (s[n - 1] == L' ' || s[n - 1] == L'"'))
        s[--n] = 0;
    _snwprintf(xbe, MAX_PATH, L"%lsgame-data\\default.xbe", g_root);
    xbe[MAX_PATH - 1] = 0;
    if (!*s && !exists(xbe)) {
        set_status(L"Choose your disc image first.");
        SetFocus(g_browse);
        return;
    }
    if (*s && !exists(s)) {
        set_status(L"That disc image is not there: choose it again.");
        return;
    }
    if (game_running()) {
        set_status(L"Close the game first: it cannot be rebuilt while it runs.");
        return;
    }
    SetWindowTextW(g_output, L"");
    g_line_start = g_npending = 0;
    g_cr = FALSE;
    start(s);
}

static void browse(void)
{
    wchar_t file[MAX_PATH] = L"";
    OPENFILENAMEW o = { sizeof o };

    o.hwndOwner = g_win;
    o.lpstrFilter = L"Disc images (*.iso)\0*.iso;*.xiso\0All files\0*.*\0";
    o.lpstrFile = file;
    o.nMaxFile = MAX_PATH;
    o.lpstrTitle = L"Your disc image";
    o.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_EXPLORER | OFN_HIDEREADONLY;
    if (GetOpenFileNameW(&o))
        SetWindowTextW(g_disc, file);
}

static void update(void)
{
    if (g_running || g_updating)
        return;
    if (game_running()) {
        set_status(L"Close the game first: it cannot be updated while it runs.");
        return;
    }
    SetWindowTextW(g_output, L"");
    g_line_start = g_npending = 0;
    g_cr = FALSE;
    g_updating = TRUE;
    enable_choice(FALSE);
    set_status(L"Updating\u2026");
    CloseHandle(CreateThread(NULL, 0, update_thread, NULL, 0, NULL));
}

/* The new version of this program, which carries on: it rebuilds the game. */
static void updated(BOOL ok)
{
    wchar_t line[2 * MAX_PATH];
    STARTUPINFOW si = { sizeof si };
    PROCESS_INFORMATION pi;

    g_updating = FALSE;
    if (ok) {
        _snwprintf(line, 2 * MAX_PATH, L"\"%ls\" --updated %lu %ls", g_launcher, GetCurrentProcessId(), g_version);
        line[2 * MAX_PATH - 1] = 0;
        if (CreateProcessW(g_launcher, line, NULL, NULL, FALSE, 0, NULL, g_root, &si, &pi)) {
            AllowSetForegroundWindow(pi.dwProcessId);
            CloseHandle(pi.hThread);
            CloseHandle(pi.hProcess);
            DestroyWindow(g_win);
            return;
        }
        say(L"The new version is in place, but %ls did not start (error %lu): start it yourself.\n",
            wcsrchr(g_launcher, L'\\') + 1, GetLastError());
    }
    set_status(L"The update stopped: see above.");
    enable_choice(TRUE);
}

/* check_thread's answer: the version line, and an Update button with the
 * release notes when there is a newer release. */
static void checked(enum checked result)
{
    wchar_t text[300];

    if (result == CHECK_NEWER) {
        _snwprintf(text, 300, L"Version %ls. Version %ls is out.", g_version, g_latest.version);
        text[299] = 0;
        SetWindowTextW(g_about, text);
        _snwprintf(text, 300, L"Update to %ls", g_latest.version);
        text[299] = 0;
        SetWindowTextW(g_update, text);
        ShowWindow(g_update, SW_SHOW);
        EnableWindow(g_update, !g_running && !g_ready);
        if (!g_running && !g_ready && g_latest.notes) {
            char heading[200];
            _snprintf(heading, 200, "\nWhat's new in %ls:\n", g_latest.version);
            heading[199] = 0;
            show_output(heading, (DWORD)strlen(heading));
            show_output(g_latest.notes, (DWORD)strlen(g_latest.notes));
            show_output("\n", 1);
        }
        return;
    }
    _snwprintf(text, 300, result == CHECK_LATEST ? L"Version %ls, the latest."
                                                 : L"Version %ls. Could not check for a newer one.", g_version);
    text[299] = 0;
    SetWindowTextW(g_about, text);
}

static void play(void)
{
    if (from_linux_script()) {      /* what this Proton holds goes away with setup */
        DestroyWindow(g_win);
        return;
    }
    /* The game window, where the settings can be chosen before the first start
     * prepares the shaders for them. */
    if ((INT_PTR)ShellExecuteW(g_win, NULL, g_launcher, NULL, g_root, SW_SHOWNORMAL) > 32)
        DestroyWindow(g_win);
}

static HWND control(const wchar_t *cls, const wchar_t *text, DWORD style, DWORD ex, int id)
{
    return CreateWindowExW(ex, cls, text, WS_CHILD | WS_VISIBLE | style, 0, 0, 0, 0, g_win,
                           (HMENU)(INT_PTR)id, GetModuleHandleW(NULL), NULL);
}

static void create_controls(void)
{
    wchar_t xbe[MAX_PATH], intro[1024];
    BOOL unpacked;

    _snwprintf(xbe, MAX_PATH, L"%lsgame-data\\default.xbe", g_root);
    xbe[MAX_PATH - 1] = 0;
    unpacked = exists(xbe);
    g_about = control(L"STATIC", L"", SS_LEFT | SS_CENTERIMAGE | SS_ENDELLIPSIS, 0, ID_ABOUT);
    g_update = control(L"BUTTON", L"Update", WS_TABSTOP | BS_PUSHBUTTON, 0, ID_UPDATE);
    ShowWindow(g_update, SW_HIDE);
    g_label = control(L"STATIC", unpacked
                      ? L"The disc is already unpacked in game-data. To use another, choose its image:"
                      : L"Your disc image (.iso), or the folder of an unpacked disc:", SS_LEFT | SS_ENDELLIPSIS, 0, ID_LABEL);
    g_disc = control(L"EDIT", L"", WS_TABSTOP | ES_AUTOHSCROLL, WS_EX_CLIENTEDGE, ID_DISC);
    g_browse = control(L"BUTTON", L"Browse\u2026", WS_TABSTOP | BS_PUSHBUTTON, 0, ID_BROWSE);
    g_hint = control(L"STATIC", L"You can also drag it onto this window.", SS_LEFT, 0, ID_HINT);
    g_shortcut = control(L"BUTTON", from_linux_script() ? L"Add the game to Steam" : L"Make a desktop shortcut to the game", WS_TABSTOP | BS_AUTOCHECKBOX, 0, ID_SHORTCUT);
    if (wine_version() && !from_linux_script())     /* it would go to a desktop inside Wine's folder, never seen */
        ShowWindow(g_shortcut, SW_HIDE);
    else
        SendMessageW(g_shortcut, BM_SETCHECK, BST_CHECKED, 0);
    g_output = control(L"EDIT", L"", WS_TABSTOP | WS_VSCROLL | ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL,
                       WS_EX_CLIENTEDGE, ID_OUTPUT);
    SendMessageW(g_output, EM_SETLIMITTEXT, 0, 0);
    g_status = control(L"STATIC", L"", SS_LEFT | SS_CENTERIMAGE | SS_ENDELLIPSIS, 0, ID_STATUS);
    g_install = control(L"BUTTON", L"Install", WS_TABSTOP | BS_DEFPUSHBUTTON, 0, ID_INSTALL);
    g_play = control(L"BUTTON", from_linux_script() ? L"Finish" : L"Continue", WS_TABSTOP | BS_DEFPUSHBUTTON, 0, ID_PLAY);
    ShowWindow(g_play, SW_HIDE);
    g_close = control(L"BUTTON", L"Close", WS_TABSTOP | BS_PUSHBUTTON, 0, ID_CLOSE);
    _snwprintf(intro, 1024,
               L"Setup builds %ls %ls on this PC from your own disc, in this folder. It takes several "
               L"minutes. Nothing is installed outside this "
               L"folder, and your saves stay in its saves folder. Updates keep them, and back them up "
               L"to saves-backup first.\r\n",
               g_name, g_version);
    intro[1023] = 0;
    SetWindowTextW(g_output, intro);
}

static LRESULT CALLBACK window(HWND w, UINT msg, WPARAM wp, LPARAM lp)
{
    switch (msg) {
    case WM_SIZE:
        layout();
        return 0;
    case WM_GETMINMAXINFO:
        ((MINMAXINFO *)lp)->ptMinTrackSize.x = scale(520);
        ((MINMAXINFO *)lp)->ptMinTrackSize.y = scale(420);
        return 0;
    case WM_DPICHANGED: {
        RECT *r = (RECT *)lp;
        g_dpi = HIWORD(wp);
        make_fonts();
        EnumChildWindows(w, set_font, (LPARAM)g_font);
        SetWindowPos(w, NULL, r->left, r->top, r->right - r->left, r->bottom - r->top, SWP_NOZORDER | SWP_NOACTIVATE);
        return 0;
    }
    case WM_CTLCOLORSTATIC:
        SetBkColor((HDC)wp, GetSysColor(COLOR_WINDOW));
        return (LRESULT)GetSysColorBrush(COLOR_WINDOW);
    case WM_DROPFILES: {
        wchar_t path[MAX_PATH];
        if (!g_running && !g_ready && DragQueryFileW((HDROP)wp, 0, path, MAX_PATH))
            SetWindowTextW(g_disc, path);
        DragFinish((HDROP)wp);
        return 0;
    }
    case WM_COMMAND:
        switch (LOWORD(wp)) {
        case ID_BROWSE:
            browse();
            return 0;
        case ID_INSTALL:        /* also Enter, which means Continue once ready */
            if (g_ready)
                play();
            else if (!g_running)
                install();
            return 0;
        case ID_PLAY:
            play();
            return 0;
        case ID_UPDATE:
            update();
            return 0;
        case ID_CLOSE:
            SendMessageW(w, WM_CLOSE, 0, 0);
            return 0;
        }
        break;
    case WM_APP_OUTPUT: {
        struct chunk *c = (struct chunk *)lp;
        show_output(c->data, c->size);
        free(c);
        return 0;
    }
    case WM_APP_DONE:
        finished((DWORD)wp);
        return 0;
    case WM_APP_CHECKED:
        checked((enum checked)wp);
        return 0;
    case WM_APP_UPDATED:
        updated((BOOL)wp);
        return 0;
    case WM_CLOSE:
        if (g_updating) {
            MessageBoxW(w, L"Wait for the update to finish: it takes a minute at most.", g_name, MB_OK | MB_ICONINFORMATION);
            return 0;
        }
        if (g_running) {
            if (MessageBoxW(w, L"Setup is still working. Stop it?\n\nRun it again later: it carries on where it stopped.",
                            g_name, MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2) != IDYES)
                return 0;
            TerminateJobObject(g_job, 1);
        }
        DestroyWindow(w);
        return 0;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(w, msg, wp, lp);
}

/* After an update: the old version has exited; its leftovers go, and the
 * game is rebuilt from the new sources. */
static void carry_on(DWORD old_process, const wchar_t *old_version)
{
    wchar_t work[MAX_PATH], xbe[MAX_PATH];
    HANDLE old = OpenProcess(SYNCHRONIZE, FALSE, old_process);

    if (old) {
        WaitForSingleObject(old, 10000);
        CloseHandle(old);
    }
    _snwprintf(work, MAX_PATH, L"%lsbuild\\update", g_root);
    work[MAX_PATH - 1] = 0;
    delete_tree(work);
    SetWindowTextW(g_output, L"");
    say(L"Updated from version %ls to %ls.\n\n", old_version, g_version);
    /* The first install made one if the player wanted it: never a new one. The
     * script looks for the game in Steam before it adds it. */
    if (!from_linux_script())
        SendMessageW(g_shortcut, BM_SETCHECK, BST_UNCHECKED, 0);
    _snwprintf(xbe, MAX_PATH, L"%lsgame-data\\default.xbe", g_root);
    xbe[MAX_PATH - 1] = 0;
    if (exists(xbe))
        install();      /* game-data is there: no disc needed */
    else
        set_status(L"Now choose your disc image and press Install.");
}

static void fail(const wchar_t *text)
{
    if (g_prepare)
        say(L"%ls\n", text);
    else
        MessageBoxW(NULL, text, L"Setup", MB_OK | MB_ICONERROR);
    ExitProcess(1);
}

/* Whether bin\ has this version's game (bin\VERSION, which build.py writes last)
 * with all it needs to start. */
static BOOL already_built(void)
{
    wchar_t file[MAX_PATH], exe[MAX_PATH];
    char *now, *built;
    BOOL same;

    path(file, L"%lsgame-data\\default.xbe", g_root);
    path(exe, L"%lsbin\\%ls.exe", g_root, g_id);
    if (!exists(file) || !exists(exe))
        return FALSE;
    path(file, L"%lsVERSION", g_root);
    now = read_file(file);
    path(file, L"%lsbin\\VERSION", g_root);
    built = read_file(file);
    same = now && built && !strcmp(now, built);
    free(now);
    free(built);
    return same;
}

/* The build's part of the progress when textures follow: Burnout 3 on a Core i7-4790 and
 * an RX 480 takes 3 minutes, then 4.5. */
#define BUILD_SHARE 0.4

/* --prepare: its exit code. */
static int prepare_only(const wchar_t *disc, BOOL textures)
{
    const BOOL there = already_built();
    wchar_t why[600];
    DWORD code;

    /* One number while it only checks: the launcher opens its window at a second one. */
    progress(0.01, L"Checking the game");
    if (there && !textures) {
        progress(1, L"Already built");
        return 0;
    }
    if (game_running()) {
        say(L"Close the game first: it cannot be rebuilt while it runs.\n");
        return 1;
    }
    if (!there) {
        g_share = textures ? BUILD_SHARE : 1;
        if ((code = run_steps(disc)))
            return (int)code;
        g_share = 1;
    }
    if (!textures) {
        progress(1, L"Ready");
        return 0;
    }
    switch (make_textures(there ? 0.01 : BUILD_SHARE, why, 600)) {
    case TEXTURES_THERE:
        progress(1, there ? L"Already built" : L"Ready");
        break;
    case TEXTURES_MADE:
        progress(1, L"Ready");
        break;
    case TEXTURES_FAILED:
        say(L"The game is ready, without upscaled textures: %ls\n", why);
        progress(1, L"Ready, without upscaled textures");
        break;
    }
    return 0;
}

/* This, as setup.exe, into the folder as "<title>.exe", and that started with the
 * same arguments. An older version's program there may take a moment to close. */
static int hand_over(const wchar_t *self)
{
    static wchar_t line[32768];
    const wchar_t *rest = GetCommandLineW();
    STARTUPINFOW si = { sizeof si };
    PROCESS_INFORMATION pi;
    int tries;

    for (tries = 0; !CopyFileW(self, g_launcher, FALSE); tries++) {
        if (tries == 20)
            fail(L"Could not write the game's program. Close the game and its window, then try again.");
        Sleep(250);
    }
    rest = *rest == L'"' ? wcschr(rest + 1, L'"') : wcschr(rest, L' ');
    _snwprintf(line, 32768, L"\"%ls\" %ls", g_launcher, rest && *rest ? rest + 1 : L"--setup");
    line[32767] = 0;
    if (!CreateProcessW(g_launcher, line, NULL, NULL, TRUE, 0, NULL, g_root, &si, &pi))
        fail(L"Could not start the game's program: start it yourself.");
    AllowSetForegroundWindow(pi.dwProcessId);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}

/* What older versions had beside this and an unpacked zip leaves behind:
 * setup.cmd, and setup.exe, which may be about to end (hand_over). */
static void remove_old_setup(void)
{
    wchar_t file[MAX_PATH];
    int tries;

    path(file, L"%lssetup.cmd", g_root);
    DeleteFileW(file);
    path(file, L"%lssetup.exe", g_root);
    for (tries = 0; tries < 20 && !DeleteFileW(file) && GetLastError() == ERROR_ACCESS_DENIED; tries++)
        Sleep(100);
}

int setup_main(HINSTANCE instance, int show)
{
    WNDCLASSEXW wc = { sizeof wc };
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limit = { 0 };
    wchar_t path[MAX_PATH + 32], self[MAX_PATH], title[400], **argv;
    char *text;
    int argc;
    RECT r;
    MSG msg;
    HMONITOR monitor;
    MONITORINFO mi = { sizeof mi };

    /* The program's manifest has the game window's, which never changes its size. */
    SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if (!GetModuleFileNameW(NULL, g_root, MAX_PATH) || !wcsrchr(g_root, L'\\'))
        return 1;
    wcscpy(self, g_root);
    wcsrchr(g_root, L'\\')[1] = 0;
    _snwprintf(g_script, MAX_PATH, L"%lssource\\game\\common\\tools\\setup\\build.py", g_root);
    g_script[MAX_PATH - 1] = 0;
    _snwprintf(path, MAX_PATH, L"%lssource\\game\\config\\setup.json", g_root);
    path[MAX_PATH - 1] = 0;
    if ((text = read_file(path))) {
        json_text(text, "name", g_name, 256);
        json_text(text, "id", g_id, 64);
        title[0] = 0;
        json_text(text, "title", title, 256);
        if (title[0])
            _snwprintf(g_launcher, MAX_PATH, L"%ls%ls.exe", g_root, title);
        g_launcher[MAX_PATH - 1] = 0;
        free(text);
    }
    _snwprintf(path, MAX_PATH, L"%lsVERSION", g_root);
    path[MAX_PATH - 1] = 0;
    /* "<release> <version>", then "<owner/game repository> <commit>" (release.py) */
    if ((text = read_file(path))) {
        char release[64], version[64], repo[256];
        if (sscanf(text, "%63s %63s %255s", release, version, repo) == 3) {
            MultiByteToWideChar(CP_UTF8, 0, release, -1, g_release_name, 64);
            MultiByteToWideChar(CP_UTF8, 0, version, -1, g_version, 64);
            MultiByteToWideChar(CP_UTF8, 0, repo, -1, g_repo, 256);
        }
        free(text);
    }
    if (!g_launcher[0])         /* no setup.json: the check below says so */
        _snwprintf(g_launcher, MAX_PATH, L"%ls", self);
    if (!_wcsicmp(wcsrchr(self, L'\\') + 1, L"setup.exe") && _wcsicmp(self, g_launcher))
        return hand_over(self);
    /* The game window's question (src/xr_launcher.c): a newer version's number on
     * stdout, or nothing. No window. */
    argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    g_prepare = argv && argc > 1 && !wcscmp(argv[1], L"--prepare");
    if (argv && argc == 2 && !wcscmp(argv[1], L"--latest")) {
        char version[64];
        DWORD n;

        if (from_launcher())
            return 0;
        check_thread(NULL);
        if (g_latest.url[0]) {
            n = (DWORD)WideCharToMultiByte(CP_UTF8, 0, g_latest.version, -1, version, sizeof version,
                                           NULL, NULL);
            if (n > 1)
                WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), version, n - 1, &n, NULL);
        }
        return 0;
    }
    if (!exists(g_script))
        fail(L"This is not the release download: part of the code is missing here.\n\n"
             L"Get the release zip from the project's Releases page and unpack all of it. "
             L"The \"Source code\" archives that GitHub adds there do not work.");
    remove_old_setup();

    CoInitializeEx(NULL, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
    InitCommonControls();
    g_job = CreateJobObjectW(NULL, NULL);
    limit.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    SetInformationJobObject(g_job, JobObjectExtendedLimitInformation, &limit, sizeof limit);
    if (g_prepare) {
        const wchar_t *disc = L"";
        BOOL textures = FALSE;
        int i;

        for (i = 2; i < argc; i++) {
            if (!wcsncmp(argv[i], L"--game=", 7))
                disc = argv[i] + 7;
            else if (!wcscmp(argv[i], L"--textures"))
                textures = TRUE;
        }
        return prepare_only(disc, textures);
    }
    LocalFree(argv);

    wc.lpfnWndProc = window;
    wc.hInstance = instance;
    wc.hIcon = LoadIconW(instance, MAKEINTRESOURCEW(1));
    wc.hCursor = LoadCursorW(NULL, (LPCWSTR)IDC_ARROW);
    wc.hbrBackground = GetSysColorBrush(COLOR_WINDOW);
    wc.lpszClassName = L"xboxrecomp setup";
    RegisterClassExW(&wc);
    _snwprintf(title, 400, L"%ls %ls setup", g_name, g_version);
    title[399] = 0;
    g_win = CreateWindowExW(WS_EX_CONTROLPARENT, wc.lpszClassName, title, WS_OVERLAPPEDWINDOW,
                            CW_USEDEFAULT, CW_USEDEFAULT, 640, 480, NULL, NULL, instance, NULL);
    if (!g_win)
        return 1;
    g_dpi = GetDpiForWindow(g_win);
    make_fonts();
    create_controls();
    EnumChildWindows(g_win, set_font, (LPARAM)g_font);

    /* 720 x 540 at 100 %, centred on its screen. */
    r.left = r.top = 0;
    r.right = scale(720);
    r.bottom = scale(540);
    AdjustWindowRectExForDpi(&r, WS_OVERLAPPEDWINDOW, FALSE, WS_EX_CONTROLPARENT, g_dpi);
    monitor = MonitorFromWindow(g_win, MONITOR_DEFAULTTONEAREST);
    GetMonitorInfoW(monitor, &mi);
    SetWindowPos(g_win, NULL,
                 mi.rcWork.left + (mi.rcWork.right - mi.rcWork.left - (r.right - r.left)) / 2,
                 mi.rcWork.top + (mi.rcWork.bottom - mi.rcWork.top - (r.bottom - r.top)) / 2,
                 r.right - r.left, r.bottom - r.top, SWP_NOZORDER | SWP_NOACTIVATE);
    layout();

    argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    DragAcceptFiles(g_win, TRUE);
    ShowWindow(g_win, show);
    if (argv && argc == 4 && !wcscmp(argv[1], L"--updated")) {
        carry_on((DWORD)wcstoul(argv[2], NULL, 10), argv[3]);
    } else if (argv && argc > 1 && wcsncmp(argv[1], L"--", 2)) {
        SetWindowTextW(g_disc, argv[1]);
    }
    LocalFree(argv);
    if (from_launcher()) {
        _snwprintf(title, 400, L"Version %ls.", g_version);
        SetWindowTextW(g_about, title);
    } else {
        SetWindowTextW(g_about, L"Checking for a newer version\u2026");
        CloseHandle(CreateThread(NULL, 0, check_thread, NULL, 0, NULL));
    }

    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        if (!IsDialogMessageW(g_win, &msg)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
    return 0;
}

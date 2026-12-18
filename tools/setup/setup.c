/*
 * setup.exe, the release folder's setup window: the same program for every
 * game. It runs source\game\common\tools\setup\setup.ps1, which downloads
 * the build tools and runs build.py, with no console window, and shows what
 * it prints. The game's name comes from source\game\config\setup.json.
 * tools/release.py builds it with the llvm-mingw that setup downloads.
 *
 *   setup.exe [disc image or unpacked folder]    (dragging one onto it works too)
 */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#define _WIN32_WINNT 0x0A00
#define WINVER 0x0A00
#include <windows.h>
#include <commctrl.h>
#include <commdlg.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

enum { ID_DISC = 100, ID_BROWSE, ID_SHORTCUT, ID_OUTPUT, ID_PLAY, ID_LABEL, ID_HINT, ID_STATUS };
#define ID_INSTALL IDOK         /* Enter */
#define ID_CLOSE IDCANCEL       /* Esc */
#define WM_APP_OUTPUT (WM_APP + 1)      /* lParam: struct chunk *, freed here */
#define WM_APP_DONE (WM_APP + 2)        /* wParam: setup.ps1's exit code */

struct chunk {
    DWORD size;
    char data[];
};

static HWND g_win, g_label, g_disc, g_browse, g_hint, g_shortcut, g_output, g_status;
static HWND g_install, g_play, g_close;
static HFONT g_font, g_mono;
static UINT g_dpi = 96;
static wchar_t g_root[MAX_PATH];        /* the release folder, ending in \ */
static wchar_t g_script[MAX_PATH];
static wchar_t g_launcher[MAX_PATH];    /* "<title>.exe", once built */
static wchar_t g_name[256] = L"the game";
static wchar_t g_version[64];
static HANDLE g_job, g_process;
static BOOL g_running, g_ready;
/* The output: UTF-8 bytes of a character not yet whole, where the last line
 * starts, and a \r seen (the next text overwrites that line: download progress). */
static char g_pending[4];
static int g_npending, g_line_start;
static BOOL g_cr;

static int scale(int v) { return MulDiv(v, g_dpi, 96); }

static BOOL exists(const wchar_t *path) { return GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES; }

/* A whole file, NUL-terminated; NULL if it cannot be read. */
static char *read_file(const wchar_t *path)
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

/* The string value of "key" in a small JSON file such as setup.json. */
static BOOL json_string(const char *json, const char *key, wchar_t *out, int n)
{
    char quoted[64], value[512];
    const char *p;
    int i = 0;

    wsprintfA(quoted, "\"%s\"", key);
    if (!(p = strstr(json, quoted)))
        return FALSE;
    p += strlen(quoted);
    while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n' || *p == ':')
        p++;
    if (*p++ != '"')
        return FALSE;
    while (*p && *p != '"' && i < (int)sizeof value - 1) {
        if (*p == '\\' && p[1])
            p++;
        value[i++] = *p++;
    }
    value[i] = 0;
    return MultiByteToWideChar(CP_UTF8, 0, value, -1, out, n) > 0;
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
    DragAcceptFiles(g_win, on);
}

static DWORD WINAPI reader(void *pipe)
{
    char buffer[4096];
    DWORD n, code = 1;

    while (ReadFile(pipe, buffer, sizeof buffer, &n, NULL) && n) {
        struct chunk *c = malloc(sizeof *c + n);
        if (!c)
            continue;
        c->size = n;
        memcpy(c->data, buffer, n);
        if (!PostMessageW(g_win, WM_APP_OUTPUT, 0, (LPARAM)c))
            free(c);
    }
    CloseHandle(pipe);
    WaitForSingleObject(g_process, INFINITE);
    GetExitCodeProcess(g_process, &code);
    PostMessageW(g_win, WM_APP_DONE, code, 0);
    return 0;
}

/* Runs setup.ps1 in the job, its output to the box. */
static void start(const wchar_t *disc)
{
    static wchar_t line[3 * MAX_PATH + 256];
    wchar_t shell[MAX_PATH], tail[4] = L"";
    SECURITY_ATTRIBUTES sa = { sizeof sa, NULL, TRUE };
    STARTUPINFOW si = { sizeof si };
    PROCESS_INFORMATION pi;
    HANDLE rd, wr, nul;

    GetSystemDirectoryW(shell, MAX_PATH);
    wcscat(shell, L"\\WindowsPowerShell\\v1.0\\powershell.exe");
    /* A path ending in \ would escape its closing quote: E:\ becomes E:\. */
    if (*disc && disc[wcslen(disc) - 1] == L'\\')
        wcscpy(tail, L".");
    _snwprintf(line, sizeof line / sizeof *line,
               L"\"%ls\" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"%ls\" -Root \"%ls.\"%ls%ls%ls%ls",
               shell, g_script, g_root, *disc ? L" -Disc \"" : L"", disc, tail, *disc ? L"\"" : L"");
    line[sizeof line / sizeof *line - 1] = 0;

    if (!CreatePipe(&rd, &wr, &sa, 0)) {
        set_status(L"Could not start setup (no pipe).");
        return;
    }
    SetHandleInformation(rd, HANDLE_FLAG_INHERIT, 0);
    nul = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, NULL);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = nul;
    si.hStdOutput = si.hStdError = wr;
    if (!CreateProcessW(shell, line, NULL, NULL, TRUE, CREATE_NO_WINDOW | CREATE_SUSPENDED, NULL, g_root, &si, &pi)) {
        wchar_t text[300];
        _snwprintf(text, 300, L"Could not start PowerShell (error %lu).", GetLastError());
        text[299] = 0;
        set_status(text);
        CloseHandle(rd);
        CloseHandle(wr);
        CloseHandle(nul);
        return;
    }
    /* In the job before it runs: closing setup ends every step it started. */
    AssignProcessToJobObject(g_job, pi.hProcess);
    ResumeThread(pi.hThread);
    CloseHandle(pi.hThread);
    CloseHandle(wr);
    CloseHandle(nul);
    g_process = pi.hProcess;
    g_running = TRUE;
    enable_choice(FALSE);
    set_status(L"Working: this takes several minutes.");
    CloseHandle(CreateThread(NULL, 0, reader, rd, 0, NULL));
}

/* The release folder's "<title>.exe" that build.py made: the exe beside this one. */
static BOOL find_launcher(void)
{
    wchar_t pattern[MAX_PATH], self[MAX_PATH], *own;
    WIN32_FIND_DATAW f;
    FILETIME newest = { 0 };
    HANDLE h;

    GetModuleFileNameW(NULL, self, MAX_PATH);
    own = wcsrchr(self, L'\\') ? wcsrchr(self, L'\\') + 1 : self;
    _snwprintf(pattern, MAX_PATH, L"%ls*.exe", g_root);
    pattern[MAX_PATH - 1] = 0;
    g_launcher[0] = 0;
    if ((h = FindFirstFileW(pattern, &f)) == INVALID_HANDLE_VALUE)
        return FALSE;
    do {
        if (!(f.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) && _wcsicmp(f.cFileName, own) &&
            CompareFileTime(&f.ftLastWriteTime, &newest) > 0) {
            newest = f.ftLastWriteTime;
            _snwprintf(g_launcher, MAX_PATH, L"%ls%ls", g_root, f.cFileName);
            g_launcher[MAX_PATH - 1] = 0;
        }
    } while (FindNextFileW(h, &f));
    FindClose(h);
    return g_launcher[0] != 0;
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
    CloseHandle(g_process);
    g_process = NULL;
    FlashWindowEx(&flash);
    if (code == 0 && find_launcher()) {
        g_ready = TRUE;
        if (SendMessageW(g_shortcut, BM_GETCHECK, 0, 0) == BST_CHECKED && !make_shortcut()) {
            static const wchar_t note[] = L"\r\nCould not make the desktop shortcut.\r\n";
            append(note, (int)wcslen(note));
        }
        _snwprintf(text, 400, L"%ls is ready.", g_name);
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

static void play(void)
{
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
    g_label = control(L"STATIC", unpacked
                      ? L"The disc is already unpacked in game-data. To use another, choose its image:"
                      : L"Your disc image (.iso), or the folder of an unpacked disc:", SS_LEFT | SS_ENDELLIPSIS, 0, ID_LABEL);
    g_disc = control(L"EDIT", L"", WS_TABSTOP | ES_AUTOHSCROLL, WS_EX_CLIENTEDGE, ID_DISC);
    g_browse = control(L"BUTTON", L"Browse\u2026", WS_TABSTOP | BS_PUSHBUTTON, 0, ID_BROWSE);
    g_hint = control(L"STATIC", L"You can also drag it onto this window.", SS_LEFT, 0, ID_HINT);
    g_shortcut = control(L"BUTTON", L"Make a desktop shortcut to the game", WS_TABSTOP | BS_AUTOCHECKBOX, 0, ID_SHORTCUT);
    SendMessageW(g_shortcut, BM_SETCHECK, BST_CHECKED, 0);
    g_output = control(L"EDIT", L"", WS_TABSTOP | WS_VSCROLL | ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL,
                       WS_EX_CLIENTEDGE, ID_OUTPUT);
    SendMessageW(g_output, EM_SETLIMITTEXT, 0, 0);
    g_status = control(L"STATIC", L"", SS_LEFT | SS_CENTERIMAGE | SS_ENDELLIPSIS, 0, ID_STATUS);
    g_install = control(L"BUTTON", L"Install", WS_TABSTOP | BS_DEFPUSHBUTTON, 0, ID_INSTALL);
    g_play = control(L"BUTTON", L"Play", WS_TABSTOP | BS_DEFPUSHBUTTON, 0, ID_PLAY);
    ShowWindow(g_play, SW_HIDE);
    g_close = control(L"BUTTON", L"Close", WS_TABSTOP | BS_PUSHBUTTON, 0, ID_CLOSE);
    _snwprintf(intro, 1024,
               L"Setup builds %ls %ls on this PC from your own disc, in this folder. It takes several "
               L"minutes and downloads about 240 MB of build tools. Nothing is installed outside this "
               L"folder, and your saves stay in its saves folder.\r\n",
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
        ((MINMAXINFO *)lp)->ptMinTrackSize.y = scale(380);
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
        case ID_INSTALL:        /* also Enter, which means Play once ready */
            if (g_ready)
                play();
            else if (!g_running)
                install();
            return 0;
        case ID_PLAY:
            play();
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
    case WM_CLOSE:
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

static void fail(const wchar_t *text)
{
    MessageBoxW(NULL, text, L"Setup", MB_OK | MB_ICONERROR);
    ExitProcess(1);
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR args, int show)
{
    WNDCLASSEXW wc = { sizeof wc };
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limit = { 0 };
    wchar_t path[MAX_PATH + 32], title[400], **argv;
    char *text;
    int argc;
    RECT r;
    MSG msg;
    HMONITOR monitor;
    MONITORINFO mi = { sizeof mi };

    (void)previous;
    (void)args;
    if (!GetModuleFileNameW(NULL, g_root, MAX_PATH) || !wcsrchr(g_root, L'\\'))
        return 1;
    wcsrchr(g_root, L'\\')[1] = 0;
    _snwprintf(g_script, MAX_PATH, L"%lssource\\game\\common\\tools\\setup\\setup.ps1", g_root);
    g_script[MAX_PATH - 1] = 0;
    if (!exists(g_script))
        fail(L"This is not the release download: part of the code is missing here.\n\n"
             L"Get the release zip from the project's Releases page and unpack all of it. "
             L"The \"Source code\" archives that GitHub adds there do not work.");
    /* Older versions ran setup from setup.cmd, in a console window: a new
     * version unpacked over one leaves it behind. */
    _snwprintf(path, MAX_PATH, L"%lssetup.cmd", g_root);
    path[MAX_PATH - 1] = 0;
    DeleteFileW(path);
    _snwprintf(path, MAX_PATH, L"%lssource\\game\\config\\setup.json", g_root);
    path[MAX_PATH - 1] = 0;
    if ((text = read_file(path))) {
        json_string(text, "name", g_name, 256);
        free(text);
    }
    _snwprintf(path, MAX_PATH, L"%lsVERSION", g_root);
    path[MAX_PATH - 1] = 0;
    if ((text = read_file(path))) {     /* "<release> <version>" first */
        char *space = strchr(text, ' '), *end;
        if (space && (end = strpbrk(space + 1, " \r\n")))
            *end = 0;
        if (space)
            MultiByteToWideChar(CP_UTF8, 0, space + 1, -1, g_version, 64);
        free(text);
    }

    CoInitializeEx(NULL, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
    InitCommonControls();
    /* Python's output reaches the box as it is printed, not in blocks. */
    SetEnvironmentVariableW(L"PYTHONUNBUFFERED", L"1");
    g_job = CreateJobObjectW(NULL, NULL);
    limit.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    SetInformationJobObject(g_job, JobObjectExtendedLimitInformation, &limit, sizeof limit);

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

    /* 720 x 500 at 100 %, centred on its screen. */
    r.left = r.top = 0;
    r.right = scale(720);
    r.bottom = scale(500);
    AdjustWindowRectExForDpi(&r, WS_OVERLAPPEDWINDOW, FALSE, WS_EX_CONTROLPARENT, g_dpi);
    monitor = MonitorFromWindow(g_win, MONITOR_DEFAULTTONEAREST);
    GetMonitorInfoW(monitor, &mi);
    SetWindowPos(g_win, NULL,
                 mi.rcWork.left + (mi.rcWork.right - mi.rcWork.left - (r.right - r.left)) / 2,
                 mi.rcWork.top + (mi.rcWork.bottom - mi.rcWork.top - (r.bottom - r.top)) / 2,
                 r.right - r.left, r.bottom - r.top, SWP_NOZORDER | SWP_NOACTIVATE);
    layout();

    argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (argv && argc > 1)
        SetWindowTextW(g_disc, argv[1]);
    LocalFree(argv);
    DragAcceptFiles(g_win, TRUE);
    ShowWindow(g_win, show);

    while (GetMessageW(&msg, NULL, 0, 0) > 0) {
        if (!IsDialogMessageW(g_win, &msg)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
    return 0;
}

/*
 * Setup's work, on a thread of its own: checks the PC and the folder,
 * downloads the portable build tools (tools.json) into build\tools, and runs
 * build.py with the Python among them. It needs no program of Windows' own:
 * Proton (Wine) has no PowerShell, curl or tar.
 *
 * Everything shown also goes to logs\setup.log, after what earlier runs left
 * there, without the user's folder name. build.py writes its own part.
 */
#include "setup.h"
#include "xr_ini.h"            /* the toolkit's: settings.ini's text, as the game reads it */
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include <winioctl.h>

static wchar_t g_log[MAX_PATH];

static BOOL has_prefix(const wchar_t *text, const wchar_t *prefix, size_t n)
{
    return n && !_wcsnicmp(text, prefix, n);
}

static void log_text(const wchar_t *text)
{
    static wchar_t out[8192];
    static char utf8[3 * 8192];
    wchar_t home[MAX_PATH];
    DWORD n = GetEnvironmentVariableW(L"USERPROFILE", home, MAX_PATH), put;
    size_t o = 0;
    HANDLE f;

    if (!g_log[0])
        return;
    if (n >= MAX_PATH)
        n = 0;
    while (*text && o < 8192 - 16) {
        if (has_prefix(text, home, n)) {    /* in any case: C:\users\<name> */
            wcscpy(out + o, L"%USERPROFILE%");
            o += 13;
            text += n;
        } else {
            out[o++] = *text++;
        }
    }
    n = (DWORD)WideCharToMultiByte(CP_UTF8, 0, out, (int)o, utf8, sizeof utf8, NULL, NULL);
    f = CreateFileW(g_log, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_ALWAYS, 0, NULL);
    if (f != INVALID_HANDLE_VALUE) {
        WriteFile(f, utf8, n, &put, NULL);
        CloseHandle(f);
    }
}

#define FORMAT(text, format)                                    \
    wchar_t text[2048];                                         \
    va_list args;                                               \
    va_start(args, format);                                     \
    _vsnwprintf(text, 2048, format, args);                      \
    va_end(args);                                               \
    text[2047] = 0

/* To the log only. */
static void note(const wchar_t *format, ...)
{
    FORMAT(text, format);
    log_text(text);
}

/* To the window and the log. */
static void report(const wchar_t *format, ...)
{
    FORMAT(text, format);
    say(L"%ls", text);
    log_text(text);
}

static BOOL stop(const wchar_t *format, ...)
{
    FORMAT(text, format);
    report(L"\nSetup stopped: %ls\n", text);
    return FALSE;
}

static void widen(const char *utf8, wchar_t *out, int n)
{
    out[0] = 0;
    MultiByteToWideChar(CP_UTF8, 0, utf8, -1, out, n);
    out[n - 1] = 0;
}

static BOOL json_wide(const char *text, const char *key, wchar_t *out, int n, const char **end)
{
    char *value = json_string(text, key, end);

    if (!value)
        return FALSE;
    widen(value, out, n);
    free(value);
    return TRUE;
}

/* ---- the PC ---- */

static BOOL registry(const wchar_t *key, const wchar_t *name, wchar_t *out, DWORD n)
{
    DWORD size = n * sizeof *out;

    return !RegGetValueW(HKEY_LOCAL_MACHINE, key, name, RRF_RT_REG_SZ, NULL, out, &size);
}

static double gb_free(void)
{
    ULARGE_INTEGER free_bytes = { 0 };

    GetDiskFreeSpaceExW(g_root, &free_bytes, NULL, NULL);
    return (double)free_bytes.QuadPart / (1 << 30);
}

const char *wine_version(void)
{
    const char *(CDECL *get)(void) = (void *)GetProcAddress(GetModuleHandleW(L"ntdll.dll"), "wine_get_version");

    return get ? get() : NULL;
}

static void note_pc(const wchar_t *disc)
{
    static const wchar_t windows[] = L"SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion";
    LONG(WINAPI *version)(OSVERSIONINFOW *) = (void *)GetProcAddress(GetModuleHandleW(L"ntdll.dll"), "RtlGetVersion");
    const char *wine = wine_version();
    OSVERSIONINFOW os = { sizeof os };
    MEMORYSTATUSEX memory = { sizeof memory };
    DISPLAY_DEVICEW card = { sizeof card };
    wchar_t text[256] = L"", last[128] = L"";
    SYSTEM_INFO cpu;
    DWORD i;
    size_t n;

    if (version)
        version(&os);
    registry(windows, L"DisplayVersion", text, 256);
    GlobalMemoryStatusEx(&memory);
    note(L"Windows %ls %ls %lu.%lu.%lu%ls%hs, %.0f GB of memory, %.0f GB free\n",
         os.dwBuildNumber >= 22000 ? L"11" : L"10", text, os.dwMajorVersion, os.dwMinorVersion, os.dwBuildNumber,
         wine ? L", in fact Wine " : L"", wine ? wine : "",
         (double)memory.ullTotalPhys / (1 << 30), (double)memory.ullAvailPhys / (1 << 30));
    text[0] = 0;
    registry(L"HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\0", L"ProcessorNameString", text, 256);
    for (n = wcslen(text); n && text[n - 1] == L' ';)
        text[--n] = 0;
    GetSystemInfo(&cpu);
    note(L"%ls, %lu threads\n", text, cpu.dwNumberOfProcessors);
    for (i = 0; EnumDisplayDevicesW(NULL, i, &card, 0); i++) {     /* one per output */
        static const wchar_t machine[] = L"\\Registry\\Machine\\";

        if (!wcscmp(card.DeviceString, last))
            continue;
        n = wcslen(machine);
        wcscpy(last, card.DeviceString);
        text[0] = 0;
        if (has_prefix(card.DeviceKey, machine, n))
            registry(card.DeviceKey + n, L"DriverVersion", text, 256);
        note(L"%ls, driver %ls\n", card.DeviceString, text);
    }
    note(L"%.1f GB free on %.2ls\nin %ls, disc: %ls\n", gb_free(), g_root, g_root, disc);
}

/* Whether the folder's drive has heads to move; FALSE if it does not say. */
static BOOL spinning_disk(void)
{
    STORAGE_PROPERTY_QUERY query = { StorageDeviceSeekPenaltyProperty, PropertyStandardQuery };
    DEVICE_SEEK_PENALTY_DESCRIPTOR answer = { 0 };
    wchar_t drive[] = L"\\\\.\\C:";
    HANDLE h;
    DWORD n;
    BOOL ok;

    drive[4] = g_root[0];
    h = CreateFileW(drive, 0, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return FALSE;
    ok = DeviceIoControl(h, IOCTL_STORAGE_QUERY_PROPERTY, &query, sizeof query, &answer, sizeof answer, &n, NULL);
    CloseHandle(h);
    return ok && n >= sizeof answer && answer.IncursSeekPenalty;
}

/* ---- the folder ---- */

static BOOL log_open(void)
{
    wchar_t version[MAX_PATH], text[512];
    SYSTEMTIME now;
    HANDLE f;
    char *v;

    path(g_log, L"%lslogs", g_root);
    CreateDirectoryW(g_log, NULL);
    path(g_log, L"%lslogs\\setup.log", g_root);
    f = CreateFileW(g_log, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_ALWAYS, 0, NULL);
    if (f == INVALID_HANDLE_VALUE) {
        g_log[0] = 0;
        return stop(L"cannot write to %ls. Unpack the zip to a folder of your own and run setup there.", g_root);
    }
    CloseHandle(f);
    GetLocalTime(&now);
    note(L"\n===== %04u-%02u-%02u %02u:%02u:%02u\n", now.wYear, now.wMonth, now.wDay, now.wHour, now.wMinute, now.wSecond);
    path(version, L"%lsVERSION", g_root);
    if ((v = read_file(version))) {
        widen(v, text, 512);
        note(L"%ls", text);
        free(v);
    }
    return TRUE;
}

static BOOL place_ok(void)
{
    static const wchar_t *const cloud[] = { L"OneDrive", L"OneDriveConsumer", L"OneDriveCommercial" };
    static const wchar_t move[] = L"Move this folder to this PC's own drive, outside OneDrive "
                                  L"(for example C:\\Games), and run setup there.";
    wchar_t drive[] = L"C:\\", sync[MAX_PATH];
    size_t i;

    drive[0] = g_root[0];
    if (g_root[0] == L'\\' || GetDriveTypeW(drive) == DRIVE_REMOTE)
        return stop(L"this folder is on a network drive. %ls", move);
    /* OneDrive would upload the game's files, and locks files while it syncs. */
    for (i = 0; i < 3; i++) {
        DWORD n = GetEnvironmentVariableW(cloud[i], sync, MAX_PATH);

        if (n >= MAX_PATH)
            continue;
        while (n && sync[n - 1] == L'\\')
            n--;
        if (has_prefix(g_root, sync, n) && g_root[n] == L'\\')
            return stop(L"this folder is in OneDrive, which would upload the game's files to your cloud storage. %ls", move);
    }
    return TRUE;
}

/* disk_gb is on NTFS. Setup writes about 20,000 files, mostly the tools, and
 * each takes a whole cluster: 256 KB on a large exFAT drive. */
static BOOL room_ok(const char *about)
{
    DWORD sectors = 0, bytes = 0, unused, cluster;
    const char *value = NULL;
    double need, have = gb_free();

    json_string(about, "disk_gb", &value);
    need = value ? atof(value) : 0;
    GetDiskFreeSpaceW(g_root, &sectors, &bytes, &unused, &unused);
    cluster = sectors * bytes;
    if (cluster > 4096)
        need += 20000.0 * (cluster - 4096) / (1 << 30);
    if (have < need)
        return stop(L"this needs about %.0f GB free on drive %.2ls, which has %.1f GB.", need + 0.49, g_root, have);
    return TRUE;
}

/* ---- the tools ---- */

/* The one folder at the top of `folder`, if there is nothing beside it. */
static BOOL single_folder(const wchar_t *folder, wchar_t *top)
{
    wchar_t pattern[MAX_PATH];
    WIN32_FIND_DATAW f;
    int files = 0;
    BOOL is_folder = FALSE;
    HANDLE h;

    path(pattern, L"%ls\\*", folder);
    if ((h = FindFirstFileW(pattern, &f)) == INVALID_HANDLE_VALUE)
        return FALSE;
    do {
        if (!wcscmp(f.cFileName, L".") || !wcscmp(f.cFileName, L".."))
            continue;
        files++;
        is_folder = (f.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
        path(top, L"%ls\\%ls", folder, f.cFileName);
    } while (FindNextFileW(h, &f));
    FindClose(h);
    return files == 1 && is_folder;
}

/* With --prepare: the tools are the steps from 0.02 to 0.29, each an equal part of that. */
static const wchar_t *g_tool = L"";
static double g_tool_at = 0.02;
#define TOOL_PART 0.09

void download_progress(DWORD done, DWORD total)
{
    progress(g_tool_at + TOOL_PART * 0.7 * done / total, L"Downloading %ls, %lu of %lu MB", g_tool, done >> 20, total >> 20);
}

/* build\tools\<name>, from its zip without the zip's single top folder. It
 * appears only once complete, so an interrupted run starts that tool again. */
static BOOL get_tool(const wchar_t *name, const wchar_t *file, const wchar_t *url, const char *sha256, const char *about)
{
    wchar_t to[MAX_PATH], zip[MAX_PATH], part[MAX_PATH], top[MAX_PATH], expected[64];
    char key[64];
    int tries;

    path(to, L"%lsbuild\\tools\\%ls", g_root, name);
    if (exists(to))
        return TRUE;
    path(zip, L"%lsbuild\\downloads\\%ls", g_root, file);
    if (!exists(zip)) {
        path(part, L"%ls.part", zip);
        report(L"==> downloading %ls\n", name);
        for (tries = 1; !download(url, part); tries++) {
            DWORD error = GetLastError();

            note(L"    try %d: error %lu\n", tries, error);
            if (tries == 4)
                return stop(L"could not download %ls (error %lu).\nDownload %ls in your browser, save it in "
                            L"%lsbuild\\downloads as %ls, then run setup again.", name, error, url, g_root, file);
            Sleep(1000u << (tries - 1));
        }
        if (!MoveFileExW(part, zip, MOVEFILE_REPLACE_EXISTING))
            return stop(L"could not rename %ls (error %lu)", part, GetLastError());
    }
    if (!sha256_matches(zip, sha256)) {
        DeleteFileW(zip);
        return stop(L"%ls is not the expected file (wrong SHA-256). Run setup again to download it afresh.", file);
    }
    WideCharToMultiByte(CP_UTF8, 0, name, -1, key, sizeof key, NULL, NULL);
    if (json_wide(about, key, expected, 64, NULL))
        report(L"==> unpacking %ls (about %ls)\n", name, expected);
    else
        report(L"==> unpacking %ls\n", name);
    progress(g_tool_at + TOOL_PART * 0.7, L"Unpacking %ls", name);
    path(part, L"%ls.part", to);
    if (!delete_tree(part) || !unzip(zip, part))
        return stop(L"could not unpack %ls (error %lu)", file, GetLastError());
    if (!MoveFileExW(single_folder(part, top) ? top : part, to, 0))
        return stop(L"could not rename %ls (error %lu)", part, GetLastError());
    delete_tree(part);
    DeleteFileW(zip);
    return TRUE;
}

static BOOL get_tools(const char *about)
{
    wchar_t file[MAX_PATH], name[64], zip[128], url[1024];
    char *tools, *sha256;
    const char *at;
    BOOL ok = TRUE;

    path(file, L"%lssource\\game\\common\\tools\\setup\\tools.json", g_root);
    if (!(tools = read_file(file)))
        return stop(L"cannot read %ls", file);
    for (at = tools; ok && json_wide(at, "name", name, 64, &at);) {
        ok = json_wide(at, "file", zip, 128, &at) && json_wide(at, "url", url, 1024, &at)
             && (sha256 = json_string(at, "sha256", &at));
        if (!ok) {
            stop(L"%ls is damaged", file);
            break;
        }
        g_tool = name;
        ok = get_tool(name, zip, url, sha256, about);
        g_tool_at += TOOL_PART;
        free(sha256);
    }
    free(tools);
    return ok;
}

/* ---- build.py ---- */

/* Only this build's tools: no compiler settings or Python paths from outside. */
static void clean_environment(void)
{
    static const wchar_t *const gone[] = {
        L"CC", L"CXX", L"CFLAGS", L"CXXFLAGS", L"LDFLAGS", L"CPATH", L"C_INCLUDE_PATH", L"CPLUS_INCLUDE_PATH",
        L"LIBRARY_PATH", L"CMAKE_TOOLCHAIN_FILE", L"CMAKE_GENERATOR", L"CMAKE_GENERATOR_PLATFORM",
        L"CMAKE_GENERATOR_TOOLSET", L"CMAKE_GENERATOR_INSTANCE", L"CMAKE_C_COMPILER_LAUNCHER",
        L"CMAKE_CXX_COMPILER_LAUNCHER", L"CMAKE_BUILD_TYPE", L"PYTHONHOME", L"PYTHONPATH", L"PYTHONSTARTUP",
        L"PYTHONSAFEPATH" };
    size_t i;

    for (i = 0; i < sizeof gone / sizeof *gone; i++)
        SetEnvironmentVariableW(gone[i], NULL);
    SetEnvironmentVariableW(L"PYTHONNOUSERSITE", L"1");
    SetEnvironmentVariableW(L"PYTHONUTF8", L"1");
    SetEnvironmentVariableW(L"PYTHONUNBUFFERED", L"1");     /* to the box as it is printed */
}

/* What a program prints, as it comes; FALSE ends the program. */
typedef BOOL (*output)(const char *text, DWORD size);

static BOOL show(const char *text, DWORD size)
{
    say_bytes(text, size);
    return TRUE;
}

/* Runs a program in the job, with no window; its exit code. */
static DWORD run(const wchar_t *program, wchar_t *line, const wchar_t *folder, output out)
{
    SECURITY_ATTRIBUTES sa = { sizeof sa, NULL, TRUE };
    STARTUPINFOW si = { sizeof si };
    PROCESS_INFORMATION pi;
    HANDLE rd, wr, nul;
    char buffer[4096];
    DWORD n, code = 1;

    if (!CreatePipe(&rd, &wr, &sa, 0)) {
        stop(L"no pipe (error %lu)", GetLastError());
        return 1;
    }
    SetHandleInformation(rd, HANDLE_FLAG_INHERIT, 0);
    nul = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, NULL);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = nul;
    si.hStdOutput = si.hStdError = wr;
    if (!CreateProcessW(program, line, NULL, NULL, TRUE, CREATE_NO_WINDOW | CREATE_SUSPENDED, NULL, folder, &si, &pi)) {
        stop(L"could not start %ls (error %lu)", program, GetLastError());
        CloseHandle(rd);
        CloseHandle(wr);
        CloseHandle(nul);
        return 1;
    }
    /* In the job before it runs: closing setup ends every step it started. */
    AssignProcessToJobObject(g_job, pi.hProcess);
    ResumeThread(pi.hThread);
    CloseHandle(pi.hThread);
    CloseHandle(wr);
    CloseHandle(nul);
    while (ReadFile(rd, buffer, sizeof buffer, &n, NULL) && n) {
        if (!out(buffer, n)) {
            TerminateProcess(pi.hProcess, 1);
            break;
        }
    }
    CloseHandle(rd);
    WaitForSingleObject(pi.hProcess, INFINITE);
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hProcess);
    return code;
}

/* build.py; its exit code. */
static DWORD build(const wchar_t *disc)
{
    static wchar_t line[8 * MAX_PATH];
    wchar_t python[MAX_PATH], root[MAX_PATH], share[32] = L"";
    size_t end;

    path(python, L"%lsbuild\\tools\\llvm-mingw\\python\\bin\\python3.exe", g_root);
    path(root, L"%ls", g_root);
    if ((end = wcslen(root)) > 3)
        root[end - 1] = 0;
    else
        wcscat(root, L".");
    if (g_prepare)
        _snwprintf(share, 32, L" --progress %.2f", g_share);
    /* A path ending in \ would escape its closing quote: E:\ becomes E:\. */
    _snwprintf(line, sizeof line / sizeof *line,
               L"\"%ls\" \"%lssource\\game\\common\\tools\\setup\\build.py\" --root \"%ls\" --game \"%lssource\\game\" "
               L"--work \"%lsbuild\" --log \"%ls\"%ls%ls%ls%ls%ls",
               python, g_root, root, g_root, g_root, g_log, share, *disc ? L" --disc \"" : L"", disc,
               *disc && disc[wcslen(disc) - 1] == L'\\' ? L"." : L"", *disc ? L"\"" : L"");
    line[sizeof line / sizeof *line - 1] = 0;
    return run(python, line, g_root, show);
}

/* Whether a file is an Xbox disc image, before anything is downloaded for it:
 * the places the toolkit's tools/xiso/xdvdfs.py looks for the disc's mark. */
static BOOL disc_image(const wchar_t *file)
{
    static const LONGLONG kBase[] = { 0, 0xFD90, 0x30600, 0xFD90000, 0x18300000 };
    static const char kMark[] = "MICROSOFT*XBOX*MEDIA";
    HANDLE h = CreateFileW(file, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    BOOL found = FALSE;
    int i;

    if (h == INVALID_HANDLE_VALUE)
        return FALSE;
    for (i = 0; i < 5 && !found; i++) {
        char mark[sizeof kMark - 1];
        LARGE_INTEGER at;
        DWORD got;

        at.QuadPart = kBase[i] + 32 * 2048;
        found = SetFilePointerEx(h, at, NULL, FILE_BEGIN) && ReadFile(h, mark, sizeof mark, &got, NULL) &&
                got == sizeof mark && !memcmp(mark, kMark, sizeof mark);
    }
    CloseHandle(h);
    return found;
}

static BOOL prepare(const wchar_t *disc)
{
    wchar_t file[MAX_PATH], pc[256], total[64];
    char *about;
    BOOL ok;

    path(file, L"%lsgame-data\\default.xbe", g_root);
    if (!*disc && !exists(file))
        return stop(L"choose your disc image (.iso) first.");
    if (*disc && !exists(disc))
        return stop(L"there is no %ls", disc);
    if (*disc && !(GetFileAttributesW(disc) & FILE_ATTRIBUTE_DIRECTORY) && !disc_image(disc)) {
        if (g_prepare)      /* RecompLauncher and Quiver ask for that file again */
            say(L"wrong-input game This is not an Xbox disc image. Choose the image (.iso) of your own disc.\n");
        return stop(L"%ls is not an Xbox disc image. Choose the image (.iso) of your own disc.",
                    wcsrchr(disc, L'\\') + 1);
    }
    GetSystemDirectoryW(file, MAX_PATH - 16);
    wcscat(file, L"\\vulkan-1.dll");
    if (!exists(file))
        report(L"Warning: no Vulkan on this PC. The game needs it; a current graphics driver brings it.\n");
    /* Thousands of small files are unpacked and read. */
    if (spinning_disk())
        report(L"Warning: this folder is on a spinning hard disk. Setup will be very slow; use an SSD if you can.\n");

    path(file, L"%lssource\\game\\config\\setup.json", g_root);
    if (!(about = read_file(file)))
        return stop(L"cannot read %ls", file);
    path(file, L"%lsgame-data", g_root);
    ok = exists(file) || room_ok(about);
    if (ok) {
        if (json_wide(about, "pc", pc, 256, NULL) && json_wide(about, "total", total, 64, NULL))
            report(L"This takes about %ls on a %ls, plus the downloads. The times below are from that PC.\n", total, pc);
        path(file, L"%lsbuild", g_root);
        CreateDirectoryW(file, NULL);
        path(file, L"%lsbuild\\downloads", g_root);
        CreateDirectoryW(file, NULL);
        path(file, L"%lsbuild\\tools", g_root);
        CreateDirectoryW(file, NULL);
        ok = get_tools(about);
    }
    free(about);
    return ok;
}

DWORD run_steps(const wchar_t *chosen)
{
    wchar_t disc[MAX_PATH] = L"";
    DWORD code = 1;
    size_t n;

    if (*chosen && !GetFullPathNameW(chosen, MAX_PATH, disc, NULL))
        path(disc, L"%ls", chosen);
    for (n = wcslen(disc); n > 3 && disc[n - 1] == L'\\';)    /* E:\ stays: E: is a folder on E */
        disc[--n] = 0;
    if (log_open()) {
        note_pc(disc);
        if (place_ok() && prepare(disc)) {
            clean_environment();
            code = build(disc);
        }
        note(L"===== setup ended, exit %lu\n", code);
    }
    return code;
}

DWORD WINAPI steps_thread(void *chosen)
{
    DWORD code = run_steps(chosen);

    free(chosen);
    PostMessageW(g_win, WM_APP_DONE, code, 0);
    return 0;
}

/* ---- the upscaled textures ---- */

/* bin\\<id>-textures.exe as its lines come (the toolkit's tools/texture_upscale/prebuild.h). */
static struct {
    double from;                /* where they start in the progress */
    unsigned total, kept;       /* the game's, and those there before */
    double mb;                  /* a whole set's size, 0: not known */
    char line[600];
    size_t n;
    wchar_t last[600];          /* what it said last: why it stopped, if it did */
} g_tex;

static BOOL texture_line(void)
{
    unsigned a, b;
    const wchar_t *left;

    widen(g_tex.line, g_tex.last, 600);
    if (swscanf(g_tex.last, L"%u of %u textures", &a, &b) == 2) {
        left = wcschr(g_tex.last, L',');
        progress(g_tex.from + (0.99 - g_tex.from) * (g_tex.kept + a) / (g_tex.total ? g_tex.total : 1),
                 L"Upscaling the textures, %u of %u%ls", g_tex.kept + a, g_tex.total, left ? left : L"");
        return TRUE;
    }
    report(L"    %ls\n", g_tex.last);
    if (swscanf(g_tex.last, L"%u textures, %u of them", &a, &b) == 2 && a) {
        const double need = (g_tex.mb * (a - b) / a + 200) / 1024;

        g_tex.total = a;
        g_tex.kept = b;
        if (b < a && gb_free() < need) {
            _snwprintf(g_tex.last, 600, L"they need %.1f GB free, and %.1f GB is", need, gb_free());
            return FALSE;
        }
    }
    return TRUE;
}

static BOOL texture_output(const char *text, DWORD size)
{
    BOOL on = TRUE;

    for (; on && size; text++, size--) {
        if (*text != '\n') {
            if (*text != '\r' && g_tex.n < sizeof g_tex.line - 1)
                g_tex.line[g_tex.n++] = *text;
            continue;
        }
        g_tex.line[g_tex.n] = 0;
        if (g_tex.n)
            on = texture_line();
        g_tex.n = 0;
    }
    return on;
}

/* The game draws them. A file that is not there yet starts with what the game writes in
 * a new one: the settings marked "first" in config\\settings.txt. */
static BOOL textures_on(void)
{
    wchar_t file[MAX_PATH], part[MAX_PATH], from[MAX_PATH];
    char *text, *listed, *line, *next;
    BOOL ok = FALSE;
    XrIni ini;
    FILE *f;

    path(file, L"%lsbin\\settings.ini", g_root);
    path(part, L"%ls.new", file);
    path(from, L"%lssource\\game\\config\\settings.txt", g_root);
    text = read_file(file);
    xr_ini_parse(&ini, text);
    if (!xr_ini_has(&ini, "video") && (listed = read_file(from))) {
        for (line = listed; line; line = next) {
            char name[64], value[64], first[16];

            if ((next = strchr(line, '\n')))
                *next++ = 0;
            if (sscanf(line, "setting\t%63[^\t]\t%*[^\t]\t%63[^\t]\t%15[^\t]", name, value, first) == 3 &&
                !strcmp(first, "first"))
                xr_ini_set(&ini, "video", name, value);
        }
        free(listed);
    }
    free(text);
    xr_ini_set(&ini, "video", "texture_upscale", "on");
    text = xr_ini_text(&ini);
    xr_ini_free(&ini);
    if (text && (f = _wfopen(part, L"wb"))) {
        ok = fputs(text, f) >= 0;
        ok = !fclose(f) && ok && MoveFileExW(part, file, MOVEFILE_REPLACE_EXISTING);
    }
    free(text);
    return ok;
}

/* Whether the player has the setting off: then a set made again leaves it so. */
static BOOL textures_kept_off(void)
{
    wchar_t file[MAX_PATH];
    const char *value;
    char *text;
    BOOL off;
    XrIni ini;

    path(file, L"%lsbin\\upscaled\\set.txt", g_root);
    if (!exists(file))
        return FALSE;           /* the first set */
    path(file, L"%lsbin\\settings.ini", g_root);
    text = read_file(file);
    xr_ini_parse(&ini, text);
    free(text);
    value = xr_ini_get(&ini, "video", "texture_upscale");
    off = value && strcmp(value, "on");
    xr_ini_free(&ini);
    return off;
}

enum textures make_textures(double from, wchar_t *why, int n)
{
    static wchar_t line[4 * MAX_PATH];
    wchar_t exe[MAX_PATH], file[MAX_PATH];
    const BOOL off = textures_kept_off();
    const char *value = NULL, *part;
    char *about;
    DWORD code;

    log_open();
    memset(&g_tex, 0, sizeof g_tex);
    g_tex.from = from;
    path(file, L"%lssource\\game\\config\\setup.json", g_root);
    if ((about = read_file(file))) {
        if ((part = strstr(about, "\"textures\"")))
            json_string(part, "mb", &value);
        g_tex.mb = value ? atof(value) : 0;
        free(about);
    }
    path(exe, L"%lsbin\\%ls-textures.exe", g_root, g_id);
    path(file, L"%lsbin", g_root);
    _snwprintf(line, 4 * MAX_PATH, L"\"%ls\" \"%lsgame-data\" --to \"%lsbin\\upscaled\"", exe, g_root, g_root);
    line[4 * MAX_PATH - 1] = 0;
    report(L"==> upscaling the textures\n");
    code = run(exe, line, file, texture_output);
    note(L"===== textures ended, exit %lu\n", code);
    if (code) {
        _snwprintf(why, n, L"%ls", g_tex.last[0] ? g_tex.last : L"their program did not start");
        why[n - 1] = 0;
        return TEXTURES_FAILED;
    }
    if (!off && !textures_on())
        report(L"    Turn them on in the settings: bin\\settings.ini could not be written.\n");
    return g_tex.total && g_tex.kept == g_tex.total ? TEXTURES_THERE : TEXTURES_MADE;
}

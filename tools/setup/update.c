/*
 * Updates for setup.exe: asks GitHub for the game's latest release, and
 * installs a newer one over this folder. The zip is checked against the
 * SHA-256 GitHub gives for it, the saves are backed up, and the old
 * source\, setup.exe, README.txt and VERSION are swapped for the new ones;
 * the window then starts the new setup.exe, which rebuilds the game.
 * game-data\, bin\ (settings, shader cache) and saves\ stay.
 *
 * XR_SETUP_LATEST_URL, for tests only: where to read the latest release's
 * JSON instead of api.github.com.
 */
#include "setup.h"
#include <bcrypt.h>
#include <shellapi.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include <winhttp.h>
#include <winioctl.h>

struct release g_latest;

/* ---- JSON: just enough for GitHub's release answer ---- */

static void put_utf8(char **out, unsigned code)
{
    char *o = *out;
    if (code < 0x80) {
        *o++ = (char)code;
    } else if (code < 0x800) {
        *o++ = (char)(0xC0 | code >> 6);
        *o++ = (char)(0x80 | (code & 0x3F));
    } else if (code < 0x10000) {
        *o++ = (char)(0xE0 | code >> 12);
        *o++ = (char)(0x80 | (code >> 6 & 0x3F));
        *o++ = (char)(0x80 | (code & 0x3F));
    } else {
        *o++ = (char)(0xF0 | code >> 18);
        *o++ = (char)(0x80 | (code >> 12 & 0x3F));
        *o++ = (char)(0x80 | (code >> 6 & 0x3F));
        *o++ = (char)(0x80 | (code & 0x3F));
    }
    *out = o;
}

static unsigned hex4(const char *p)
{
    char digits[5] = { p[0], p[1], p[2], p[3], 0 };
    return (unsigned)strtoul(digits, NULL, 16);
}

char *json_string(const char *text, const char *key, const char **end)
{
    char quoted[64];
    const char *p;
    char *value, *o;

    wsprintfA(quoted, "\"%s\"", key);
    for (p = text; (p = strstr(p, quoted)); p++) {
        const char *q = p + strlen(quoted);
        while (*q == ' ' || *q == '\t' || *q == '\r' || *q == '\n')
            q++;
        if (*q != ':')
            continue;           /* a value that happens to be the key's name */
        q++;
        while (*q == ' ' || *q == '\t' || *q == '\r' || *q == '\n')
            q++;
        if (*q != '"') {
            if (end)
                *end = q;
            return NULL;        /* null, a number or an object */
        }
        q++;
        /* \uXXXX is 6 bytes for at most 4 of UTF-8: the value never grows. */
        if (!(value = o = malloc(strlen(q) + 1)))
            return NULL;
        while (*q && *q != '"') {
            if (*q != '\\') {
                *o++ = *q++;
                continue;
            }
            q++;
            switch (*q) {
            case 'n': *o++ = '\n'; q++; break;
            case 'r': *o++ = '\r'; q++; break;
            case 't': *o++ = '\t'; q++; break;
            case 'b': *o++ = '\b'; q++; break;
            case 'f': *o++ = '\f'; q++; break;
            case 'u': {
                unsigned code;
                if (strlen(q) < 5)
                    goto bad;
                code = hex4(q + 1);
                q += 5;
                if (code >= 0xD800 && code < 0xDC00 && q[0] == '\\' && q[1] == 'u' && strlen(q) >= 6) {
                    unsigned low = hex4(q + 2);
                    if (low >= 0xDC00 && low < 0xE000) {
                        code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00);
                        q += 6;
                    }
                }
                put_utf8(&o, code);
                break;
            }
            case 0:
                goto bad;
            default:            /* \" \\ \/ */
                *o++ = *q++;
            }
        }
        if (*q != '"')
            goto bad;
        *o = 0;
        if (end)
            *end = q + 1;
        return value;
    bad:
        free(value);
        return NULL;
    }
    return NULL;
}

int compare_versions(const wchar_t *a, const wchar_t *b)
{
    for (;;) {
        wchar_t *ea, *eb;
        long x = wcstol(a, &ea, 10), y = wcstol(b, &eb, 10);
        if (x != y)
            return x < y ? -1 : 1;
        a = ea;
        b = eb;
        if (*a == L'.' && *b == L'.') {
            a++;
            b++;
            continue;
        }
        if (*a == L'.')
            return 1;           /* 0.3.1 after 0.3 */
        if (*b == L'.')
            return -1;
        if (!*a || !*b)         /* 0.3 after 0.3-test1 */
            return *a ? -1 : *b ? 1 : 0;
        x = wcscmp(a, b);
        return x < 0 ? -1 : x > 0;
    }
}

/* ---- files ---- */

BOOL delete_tree(const wchar_t *path)
{
    wchar_t from[MAX_PATH + 2] = { 0 };
    SHFILEOPSTRUCTW op = { 0 };

    if (!exists(path))
        return TRUE;
    wcsncpy(from, path, MAX_PATH);      /* ends in two NULs */
    op.wFunc = FO_DELETE;
    op.pFrom = from;
    op.fFlags = FOF_NO_UI;
    return SHFileOperationW(&op) == 0 && !exists(path);
}

static BOOL all_zero(const char *p, DWORD n)
{
    while (n && !*p) {
        p++;
        n--;
    }
    return !n;
}

/* A copy that stays sparse: the emulated hard disk's files say 5 GB and hold
 * almost nothing. Zeros are skipped, not written. A plain copy where the
 * drive has no sparse files (exFAT, FAT32). */
static BOOL copy_sparse(const wchar_t *from, const wchar_t *to)
{
    HANDLE in, out;
    LARGE_INTEGER size;
    FILE_ALLOCATED_RANGE_BUFFER all, ranges[64];
    DWORD n, got, put;
    BOOL ok = FALSE, more = TRUE;
    static char buffer[1 << 20];

    in = CreateFileW(from, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    if (in == INVALID_HANDLE_VALUE)
        return FALSE;
    out = CreateFileW(to, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, 0, NULL);
    if (out == INVALID_HANDLE_VALUE) {
        CloseHandle(in);
        return FALSE;
    }
    if (!GetFileSizeEx(in, &size) || !DeviceIoControl(out, FSCTL_SET_SPARSE, NULL, 0, NULL, 0, &n, NULL) ||
        !SetFilePointerEx(out, size, NULL, FILE_BEGIN) || !SetEndOfFile(out))
        goto done;
    all.FileOffset.QuadPart = 0;
    all.Length = size;
    while (more) {
        DWORD i;
        more = !DeviceIoControl(in, FSCTL_QUERY_ALLOCATED_RANGES, &all, sizeof all, ranges, sizeof ranges, &n, NULL);
        if (more && GetLastError() != ERROR_MORE_DATA)
            goto done;
        n /= sizeof *ranges;
        for (i = 0; i < n; i++) {
            LONGLONG at = ranges[i].FileOffset.QuadPart, left = ranges[i].Length.QuadPart;
            LARGE_INTEGER seek;
            seek.QuadPart = at;
            if (!SetFilePointerEx(in, seek, NULL, FILE_BEGIN) || !SetFilePointerEx(out, seek, NULL, FILE_BEGIN))
                goto done;
            while (left > 0) {
                DWORD chunk = left < (LONGLONG)sizeof buffer ? (DWORD)left : sizeof buffer;
                LARGE_INTEGER skip;
                if (!ReadFile(in, buffer, chunk, &got, NULL) || got != chunk)
                    goto done;
                skip.QuadPart = got;
                if (all_zero(buffer, got) ? !SetFilePointerEx(out, skip, NULL, FILE_CURRENT)
                                          : !WriteFile(out, buffer, got, &put, NULL) || put != got)
                    goto done;
                left -= got;
            }
        }
        if (!n)
            break;
        all.FileOffset.QuadPart = ranges[n - 1].FileOffset.QuadPart + ranges[n - 1].Length.QuadPart;
        all.Length.QuadPart = size.QuadPart - all.FileOffset.QuadPart;
    }
    ok = TRUE;
done:
    if (!ok)
        n = GetLastError();
    CloseHandle(in);
    CloseHandle(out);
    if (ok)
        return TRUE;
    DeleteFileW(to);
    say(L"    %ls copied in full (no sparse copy here, error %lu)\n", wcsrchr(from, L'\\') + 1, n);
    return CopyFileW(from, to, FALSE);
}

static BOOL copy_tree(const wchar_t *from, const wchar_t *to)
{
    wchar_t pattern[MAX_PATH], a[MAX_PATH], b[MAX_PATH];
    WIN32_FIND_DATAW f;
    HANDLE h;
    BOOL ok = TRUE;

    if (!CreateDirectoryW(to, NULL) && GetLastError() != ERROR_ALREADY_EXISTS)
        return FALSE;
    _snwprintf(pattern, MAX_PATH, L"%ls\\*", from);
    pattern[MAX_PATH - 1] = 0;
    if ((h = FindFirstFileW(pattern, &f)) == INVALID_HANDLE_VALUE)
        return TRUE;
    do {
        if (!wcscmp(f.cFileName, L".") || !wcscmp(f.cFileName, L".."))
            continue;
        _snwprintf(a, MAX_PATH, L"%ls\\%ls", from, f.cFileName);
        _snwprintf(b, MAX_PATH, L"%ls\\%ls", to, f.cFileName);
        a[MAX_PATH - 1] = b[MAX_PATH - 1] = 0;
        ok &= f.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY ? copy_tree(a, b) : copy_sparse(a, b);
    } while (FindNextFileW(h, &f));
    FindClose(h);
    return ok;
}

static void path(wchar_t *out, const wchar_t *format, ...)
{
    va_list args;
    va_start(args, format);
    _vsnwprintf(out, MAX_PATH, format, args);
    out[MAX_PATH - 1] = 0;
    va_end(args);
}

/* ---- HTTP ---- */

/* GETs url into *body (malloc'd, NUL-terminated) or, with file, into the
 * file with its SHA-256 in hash and the progress shown. */
static BOOL http_get(const wchar_t *url, char **body, HANDLE file, BCRYPT_HASH_HANDLE hash)
{
    URL_COMPONENTS u = { sizeof u };
    wchar_t host[256], target[2048];
    HINTERNET session, connection = NULL, request = NULL;
    DWORD status = 0, length = 0, n = sizeof status, got, total = 0, put, shown = ~0u;
    char *data = NULL, buffer[65536];
    BOOL ok = FALSE;

    u.lpszHostName = host;
    u.dwHostNameLength = 256;
    u.lpszUrlPath = target;
    u.dwUrlPathLength = 2048;
    if (!WinHttpCrackUrl(url, 0, 0, &u))
        return FALSE;
    session = WinHttpOpen(L"xboxrecomp-setup/1", WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY, NULL, NULL, 0);
    if (!session)       /* before Windows 8.1 */
        session = WinHttpOpen(L"xboxrecomp-setup/1", WINHTTP_ACCESS_TYPE_DEFAULT_PROXY, NULL, NULL, 0);
    if (!session)
        return FALSE;
    if (!(connection = WinHttpConnect(session, host, u.nPort, 0)) ||
        !(request = WinHttpOpenRequest(connection, L"GET", target, NULL, WINHTTP_NO_REFERER,
                                       WINHTTP_DEFAULT_ACCEPT_TYPES,
                                       u.nScheme == INTERNET_SCHEME_HTTPS ? WINHTTP_FLAG_SECURE : 0)) ||
        !WinHttpAddRequestHeaders(request, L"Accept: application/vnd.github+json", (DWORD)-1, WINHTTP_ADDREQ_FLAG_ADD) ||
        !WinHttpSendRequest(request, WINHTTP_NO_ADDITIONAL_HEADERS, 0, WINHTTP_NO_REQUEST_DATA, 0, 0, 0) ||
        !WinHttpReceiveResponse(request, NULL) ||
        !WinHttpQueryHeaders(request, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER, NULL, &status, &n, NULL) ||
        status != 200)
        goto done;
    n = sizeof length;
    WinHttpQueryHeaders(request, WINHTTP_QUERY_CONTENT_LENGTH | WINHTTP_QUERY_FLAG_NUMBER, NULL, &length, &n, NULL);
    for (;;) {
        if (!WinHttpReadData(request, buffer, sizeof buffer, &got))
            goto done;
        if (!got)
            break;
        if (file) {
            if (!WriteFile(file, buffer, got, &put, NULL) || put != got || BCryptHashData(hash, (UCHAR *)buffer, got, 0))
                goto done;
            if (length && (DWORD)((total + got) * 100.0 / length) != shown) {
                shown = (DWORD)((total + got) * 100.0 / length);
                say(L"\r    %lu of %lu MB, %lu%%", (total + got) >> 20, length >> 20, shown);
            }
        } else {
            char *more = realloc(data, total + got + 1);
            if (!more)
                goto done;
            data = more;
            memcpy(data + total, buffer, got);
        }
        total += got;
    }
    if (file)
        say(L"\n");
    else
        data[total] = 0;
    ok = !length || total == length;
done:
    if (request)
        WinHttpCloseHandle(request);
    if (connection)
        WinHttpCloseHandle(connection);
    WinHttpCloseHandle(session);
    if (ok && body)
        *body = data;
    else
        free(data);
    return ok;
}

/* ---- the update check ---- */

/* Past the end of the JSON object or array starting at *p; NULL if cut short. */
static const char *json_skip(const char *p)
{
    int depth = 0;

    for (; *p; p++) {
        if (*p == '"') {
            for (p++; *p && *p != '"'; p++)
                if (*p == '\\' && p[1])
                    p++;
            if (!*p)
                return NULL;
        } else if (*p == '{' || *p == '[') {
            depth++;
        } else if ((*p == '}' || *p == ']') && --depth == 0) {
            return p + 1;
        }
    }
    return NULL;
}

/* The asset whose download URL ends in wanted8: its URL and SHA-256, read
 * from its own object in "assets", whatever order its keys come in. */
static BOOL find_asset(const char *json, const char *wanted8)
{
    const char *p = strstr(json, "\"assets\""), *end;
    size_t w = strlen(wanted8);
    BOOL found = FALSE;

    if (!p || !(p = strchr(p, '[')))
        return FALSE;
    for (p++; !found && (p = strpbrk(p, "{]")) && *p == '{'; p = end) {
        char *asset, *url, *digest;

        if (!(end = json_skip(p)) || !(asset = malloc(end - p + 1)))
            return FALSE;
        memcpy(asset, p, end - p);
        asset[end - p] = 0;
        url = json_string(asset, "browser_download_url", NULL);
        if (url && strlen(url) > w && !strcmp(url + strlen(url) - w, wanted8)) {
            found = TRUE;
            MultiByteToWideChar(CP_UTF8, 0, url, -1, g_latest.url, 2048);
            g_latest.url[2047] = 0;
            digest = json_string(asset, "digest", NULL);
            if (digest && !strncmp(digest, "sha256:", 7) && strlen(digest) == 7 + 64)
                strcpy(g_latest.sha256, digest + 7);
            free(digest);
        }
        free(url);
        free(asset);
    }
    return found;
}

DWORD WINAPI check_thread(void *unused)
{
    wchar_t api[512], wanted[256], *tag;
    char *json = NULL, *value, wanted8[256];
    enum checked result = CHECK_FAILED;
    int n;

    (void)unused;
    n = GetEnvironmentVariableW(L"XR_SETUP_LATEST_URL", api, 512);
    if (n == 0 || n >= 512)
        _snwprintf(api, 512, L"https://api.github.com/repos/%ls/releases/latest", g_repo);
    api[511] = 0;
    if (!g_repo[0] || !http_get(api, &json, NULL, NULL) || !(value = json_string(json, "tag_name", NULL)))
        goto done;
    n = MultiByteToWideChar(CP_UTF8, 0, value, -1, g_latest.version, 64);
    free(value);
    if (!n)
        goto done;
    tag = g_latest.version[0] == L'v' ? g_latest.version + 1 : g_latest.version;
    memmove(g_latest.version, tag, (wcslen(tag) + 1) * sizeof *tag);
    if (compare_versions(g_latest.version, g_version) <= 0) {
        result = CHECK_LATEST;
        goto done;
    }
    /* The asset <release>-<version>.zip */
    _snwprintf(wanted, 256, L"/%ls-%ls.zip", g_release_name, g_latest.version);
    wanted[255] = 0;
    WideCharToMultiByte(CP_UTF8, 0, wanted, -1, wanted8, sizeof wanted8, NULL, NULL);
    if (find_asset(json, wanted8)) {
        g_latest.notes = json_string(json, "body", NULL);
        result = CHECK_NEWER;
    }
done:
    free(json);
    PostMessageW(g_win, WM_APP_CHECKED, result, 0);
    return 0;
}

/* ---- the update ---- */

static BOOL download(const wchar_t *to)
{
    BCRYPT_ALG_HANDLE alg = NULL;
    BCRYPT_HASH_HANDLE hash = NULL;
    UCHAR digest[32];
    char hex[65];
    HANDLE file;
    BOOL ok = FALSE;
    int i;

    if (BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, NULL, 0) ||
        BCryptCreateHash(alg, &hash, NULL, 0, NULL, 0, 0))
        goto done;
    file = CreateFileW(to, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, 0, NULL);
    if (file == INVALID_HANDLE_VALUE)
        goto done;
    ok = http_get(g_latest.url, NULL, file, hash);
    CloseHandle(file);
    if (!ok) {
        say(L"Setup stopped: could not download %ls.\n", g_latest.url);
        goto done;
    }
    ok = FALSE;
    if (BCryptFinishHash(hash, digest, 32, 0))
        goto done;
    for (i = 0; i < 32; i++)
        wsprintfA(hex + 2 * i, "%02x", digest[i]);
    if (_stricmp(hex, g_latest.sha256)) {
        say(L"Setup stopped: the download is not the file GitHub lists (wrong SHA-256). Try again.\n");
        goto done;
    }
    ok = TRUE;
done:
    if (hash)
        BCryptDestroyHash(hash);
    if (alg)
        BCryptCloseAlgorithmProvider(alg, 0);
    return ok;
}

/* Unpacks with Windows' own tar, as setup.ps1 does. */
static BOOL unpack(const wchar_t *zip, const wchar_t *to)
{
    static wchar_t line[3 * MAX_PATH];
    wchar_t tar[MAX_PATH];
    STARTUPINFOW si = { sizeof si };
    PROCESS_INFORMATION pi;
    DWORD code = 1;

    GetSystemDirectoryW(tar, MAX_PATH);
    wcscat(tar, L"\\tar.exe");
    if (!CreateDirectoryW(to, NULL))
        return FALSE;
    _snwprintf(line, 3 * MAX_PATH, L"\"%ls\" -m -xf \"%ls\" -C \"%ls\"", tar, zip, to);
    line[3 * MAX_PATH - 1] = 0;
    if (!CreateProcessW(tar, line, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, NULL, &si, &pi))
        return FALSE;
    WaitForSingleObject(pi.hProcess, INFINITE);
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return code == 0;
}

/* What a release puts at the folder's top, and so what an update replaces. */
static const wchar_t *const kReleaseFiles[] = { L"source", L"setup.exe", L"README.txt", L"VERSION" };
#define RELEASE_FILES (sizeof kReleaseFiles / sizeof *kReleaseFiles)

/* The old release files to old\, the new ones from fresh\; undone if a move fails. */
static BOOL swap(const wchar_t *fresh, const wchar_t *old)
{
    wchar_t a[MAX_PATH], b[MAX_PATH];
    BOOL moved_old[RELEASE_FILES] = { 0 }, moved_new[RELEASE_FILES] = { 0 };
    size_t i;

    if (!CreateDirectoryW(old, NULL))
        return FALSE;
    for (i = 0; i < RELEASE_FILES; i++) {
        path(a, L"%ls%ls", g_root, kReleaseFiles[i]);
        path(b, L"%ls\\%ls", old, kReleaseFiles[i]);
        if (exists(a) && !(moved_old[i] = MoveFileExW(a, b, 0)))
            goto undo;
    }
    for (i = 0; i < RELEASE_FILES; i++) {
        path(a, L"%ls\\%ls", fresh, kReleaseFiles[i]);
        path(b, L"%ls%ls", g_root, kReleaseFiles[i]);
        if (exists(a) && !(moved_new[i] = MoveFileExW(a, b, 0)))
            goto undo;
    }
    return TRUE;
undo:
    say(L"Setup stopped: could not replace %ls (error %lu). The old version stays.\n", kReleaseFiles[i], GetLastError());
    for (i = 0; i < RELEASE_FILES; i++) {
        path(a, L"%ls\\%ls", fresh, kReleaseFiles[i]);
        path(b, L"%ls%ls", g_root, kReleaseFiles[i]);
        if (moved_new[i])
            MoveFileExW(b, a, 0);
        path(a, L"%ls\\%ls", old, kReleaseFiles[i]);
        if (moved_old[i])
            MoveFileExW(a, b, 0);
    }
    return FALSE;
}

DWORD WINAPI update_thread(void *unused)
{
    wchar_t work[MAX_PATH], zip[MAX_PATH], fresh[MAX_PATH], old[MAX_PATH], check[MAX_PATH];
    wchar_t saves[MAX_PATH], backup[MAX_PATH], *name;
    SYSTEMTIME now;
    BOOL ok = FALSE;

    (void)unused;
    path(work, L"%lsbuild", g_root);
    CreateDirectoryW(work, NULL);
    path(work, L"%lsbuild\\update", g_root);
    if (!delete_tree(work) || !CreateDirectoryW(work, NULL)) {
        say(L"Setup stopped: cannot make %ls.\n", work);
        goto done;
    }
    if (!g_latest.sha256[0]) {
        say(L"Setup stopped: GitHub gives no SHA-256 for %ls, so it cannot be checked.\n", g_latest.url);
        goto done;
    }
    name = wcsrchr(g_latest.url, L'/') + 1;
    path(zip, L"%ls\\%ls", work, name);
    say(L"==> downloading %ls\n", name);
    if (!download(zip))
        goto done;
    say(L"==> unpacking it\n");
    path(fresh, L"%ls\\new", work);
    path(check, L"%ls\\setup.exe", fresh);
    if (!unpack(zip, fresh)) {
        say(L"Setup stopped: could not unpack %ls.\n", name);
        goto done;
    }
    if (!exists(check)) {
        say(L"Setup stopped: %ls has no setup.exe, so it cannot update this folder. "
            L"Update by hand instead, as README.txt says. Nothing was changed.\n", name);
        goto done;
    }

    path(saves, L"%lssaves", g_root);
    if (exists(saves)) {
        GetLocalTime(&now);
        path(backup, L"%lssaves-backup", g_root);
        CreateDirectoryW(backup, NULL);
        path(backup, L"%lssaves-backup\\%04u-%02u-%02u %02u.%02u, before %ls", g_root, now.wYear, now.wMonth,
             now.wDay, now.wHour, now.wMinute, g_latest.version);
        say(L"==> backing up your saves to %ls\n", backup + wcslen(g_root));
        if (!copy_tree(saves, backup)) {
            say(L"Setup stopped: could not back up the saves. Nothing was changed.\n");
            goto done;
        }
    }

    say(L"==> replacing version %ls with %ls\n", g_version, g_latest.version);
    path(old, L"%ls\\old", work);
    ok = swap(fresh, old);
done:
    PostMessageW(g_win, WM_APP_UPDATED, ok, 0);
    return 0;
}

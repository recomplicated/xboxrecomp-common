/*
 * File helpers setup.exe and the game's launcher share (files.h): a sparse copy
 * of a folder, as the saves need, and a folder deleted.
 */
#include "files.h"
#include <shellapi.h>
#include <wchar.h>
#include <winioctl.h>

BOOL exists(const wchar_t *path) { return GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES; }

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
static BOOL copy_sparse(const wchar_t *from, const wchar_t *to, full_copy_note note)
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
    if (note)
        note(wcsrchr(from, L'\\') + 1, n);
    return CopyFileW(from, to, FALSE);
}

BOOL copy_tree(const wchar_t *from, const wchar_t *to, full_copy_note note)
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
        ok &= f.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY ? copy_tree(a, b, note)
                                                              : copy_sparse(a, b, note);
    } while (FindNextFileW(h, &f));
    FindClose(h);
    return ok;
}

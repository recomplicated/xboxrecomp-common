/* What the two parts of a release's program share: setup (setup.c) and the game
 * window (src/xr_launcher.c). */
#ifndef XR_FILES_H
#define XR_FILES_H

#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#ifndef WINVER
#define WINVER 0x0A00
#endif
#include <windows.h>

/* Told of each file copied in full: the drive has no sparse files (exFAT, FAT32),
 * or the sparse copy failed with this error. May be NULL. */
typedef void (*full_copy_note)(const wchar_t *name, DWORD error);

/* Setup, for the whole run of the program; its exit code. */
int setup_main(HINSTANCE instance, int show);

BOOL exists(const wchar_t *path);
/* A folder and all in it; TRUE if it is gone, or was never there. */
BOOL delete_tree(const wchar_t *path);
/* A folder's files and folders into another, which may exist: sparse files stay
 * sparse, and zeros are skipped. FALSE if any file could not be copied. */
BOOL copy_tree(const wchar_t *from, const wchar_t *to, full_copy_note note);

#endif

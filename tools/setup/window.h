/* The window that setup and the launcher both are (window.c): one shape, one header. */
#ifndef SETUP_WINDOW_H
#define SETUP_WINDOW_H

#include <windows.h>

/* At 96 dpi: 16:9, so that it fills the screen of a handheld in gaming mode. */
#define WINDOW_W 960
#define WINDOW_H 540
/* The least that has room for every page. */
#define WINDOW_MIN_W 800
#define WINDOW_MIN_H 484
#define HEADER_H 90

enum { HEADER_NAME, HEADER_VERSION, HEADER_HINT, HEADER_LINES };

/* Made, not yet shown, in the middle of its screen and never larger than it. dpi: what its controls are scaled
 * by, and their font. NULL if it cannot be. */
HWND window_open(HINSTANCE instance, WNDPROC proc, const wchar_t *cls, const wchar_t *title, UINT *dpi,
                 HFONT *font);

/* One of the header's lines, beside the program's icon. */
void header_text(HWND w, int line, const wchar_t *text);

/* The Update button's place in the header. */
void header_button(HWND button);

/* From the window's procedure, first: TRUE if there is nothing left to do. */
BOOL header_message(HWND w, UINT message, WPARAM wp, LPARAM lp);

#endif

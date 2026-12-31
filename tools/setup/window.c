/*
 * The window of the release folder's one program, as setup (setup.c) and as the
 * launcher (src/xr_launcher.c): its size, and its header, the program's icon and three
 * lines.
 */
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#include "window.h"
#include <wchar.h>

static UINT g_dpi = 96;
static HFONT g_font, g_big;
static HICON g_icon;
static HWND g_button;
static wchar_t g_line[HEADER_LINES][300];

static int S(int v) { return MulDiv(v, g_dpi, 96); }

/* In SteamOS's gaming mode, whose compositor enlarges a window to the screen: a small
 * one is blurred. */
static BOOL gaming_mode(void)
{
    wchar_t desktop[64] = L"";

    GetEnvironmentVariableW(L"XDG_CURRENT_DESKTOP", desktop, 64);
    return GetEnvironmentVariableW(L"GAMESCOPE_WAYLAND_DISPLAY", NULL, 0) || !_wcsicmp(desktop, L"gamescope");
}

HWND window_open(HINSTANCE instance, WNDPROC proc, const wchar_t *cls, const wchar_t *title, UINT *dpi,
                 HFONT *font)
{
    WNDCLASSEXW wc = { sizeof wc };
    NONCLIENTMETRICSW m = { sizeof m };
    DWORD style = WS_OVERLAPPEDWINDOW;
    const BOOL whole = gaming_mode();
    RECT r = { 0 }, area = { 0 };
    int room_w, room_h;

    wc.lpfnWndProc = proc;
    wc.hInstance = instance;
    wc.hIcon = LoadIconW(instance, MAKEINTRESOURCEW(1));
    wc.hCursor = LoadCursorW(NULL, (LPCWSTR)IDC_ARROW);
    wc.hbrBackground = GetSysColorBrush(COLOR_WINDOW);
    wc.lpszClassName = cls;
    RegisterClassExW(&wc);
    g_dpi = GetDpiForSystem();
    if (whole || !SystemParametersInfoW(SPI_GETWORKAREA, 0, &area, 0))
        SetRect(&area, 0, 0, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN));
    if (whole) {                        /* as large as the screen, so that it is sharp */
        int by_w = MulDiv(96, GetSystemMetrics(SM_CXSCREEN), WINDOW_W);
        int by_h = MulDiv(96, GetSystemMetrics(SM_CYSCREEN), WINDOW_H);

        g_dpi = (UINT)(by_w < by_h ? by_w : by_h);
        style = WS_POPUP | WS_SYSMENU;
    }
    AdjustWindowRectExForDpi(&r, style, FALSE, WS_EX_CONTROLPARENT, g_dpi);
    room_w = area.right - area.left - (r.right - r.left);
    room_h = area.bottom - area.top - (r.bottom - r.top);
    if (!whole && (room_w < S(WINDOW_MIN_W) || room_h < S(WINDOW_MIN_H))) {
        /* Too little screen for this scaling: all of it smaller, not cut off. */
        int by_w = MulDiv(96, room_w, WINDOW_MIN_W), by_h = MulDiv(96, room_h, WINDOW_MIN_H);

        g_dpi = (UINT)(by_w < by_h ? by_w : by_h);
    }
    if (!SystemParametersInfoForDpi(SPI_GETNONCLIENTMETRICS, sizeof m, &m, 0, g_dpi)) {
        m.lfMessageFont.lfHeight = -MulDiv(9, g_dpi, 72);
        wcscpy(m.lfMessageFont.lfFaceName, L"Segoe UI");
    } else if (whole) {                 /* message boxes take their size from this font */
        SystemParametersInfoW(SPI_SETNONCLIENTMETRICS, sizeof m, &m, 0);
    }
    g_font = CreateFontIndirectW(&m.lfMessageFont);
    m.lfMessageFont.lfHeight = m.lfMessageFont.lfHeight * 3 / 2;
    m.lfMessageFont.lfWeight = FW_SEMIBOLD;
    g_big = CreateFontIndirectW(&m.lfMessageFont);
    g_icon = (HICON)LoadImageW(instance, MAKEINTRESOURCEW(1), IMAGE_ICON, S(64), S(64), 0);

    r.right += (S(WINDOW_W) < room_w ? S(WINDOW_W) : room_w) - r.left;
    r.bottom += (S(WINDOW_H) < room_h ? S(WINDOW_H) : room_h) - r.top;
    *dpi = g_dpi;
    *font = g_font;
    return CreateWindowExW(WS_EX_CONTROLPARENT, cls, title, style, (area.left + area.right - r.right) / 2,
                           (area.top + area.bottom - r.bottom) / 2, r.right, r.bottom, NULL, NULL, instance, NULL);
}

static RECT header_rect(HWND w)
{
    RECT r;

    GetClientRect(w, &r);
    r.bottom = S(HEADER_H);
    return r;
}

void header_text(HWND w, int line, const wchar_t *text)
{
    RECT r = header_rect(w);

    wcsncpy(g_line[line], text, 299);
    InvalidateRect(w, &r, FALSE);
}

void header_button(HWND button)
{
    RECT r = header_rect(GetParent(button));

    g_button = button;
    MoveWindow(button, r.right - S(16 + 130), S(31), S(130), S(28), TRUE);
}

static void paint(HWND w, HDC to)
{
    static const int kTop[HEADER_LINES] = { 8, 40, 62 };
    RECT r = header_rect(w);
    HDC dc = CreateCompatibleDC(to);
    HBITMAP all = CreateCompatibleBitmap(to, r.right, r.bottom);
    HGDIOBJ old = SelectObject(dc, all), font;
    int i;

    FillRect(dc, &r, GetSysColorBrush(COLOR_WINDOW));
    if (g_icon)
        DrawIconEx(dc, S(16), S(13), g_icon, S(64), S(64), 0, NULL, DI_NORMAL);
    SetBkMode(dc, TRANSPARENT);
    SetTextColor(dc, GetSysColor(COLOR_WINDOWTEXT));
    font = SelectObject(dc, g_big);
    for (i = 0; i < HEADER_LINES; i++) {
        RECT t = { S(g_icon ? 94 : 16), S(kTop[i]), r.right - S(16 + 130 + 10), r.bottom };

        DrawTextW(dc, g_line[i], -1, &t, DT_NOPREFIX | DT_SINGLELINE | DT_END_ELLIPSIS);
        SelectObject(dc, g_font);
    }
    SelectObject(dc, font);
    BitBlt(to, 0, 0, r.right, r.bottom, dc, 0, 0, SRCCOPY);
    SelectObject(dc, old);
    DeleteObject(all);
    DeleteDC(dc);
}

BOOL header_message(HWND w, UINT message, WPARAM wp, LPARAM lp)
{
    PAINTSTRUCT ps;
    HWND c;

    if (message == WM_PRINTCLIENT) {    /* what a button's round corners show, too */
        paint(w, (HDC)wp);
        return TRUE;
    }
    if (message == WM_GETMINMAXINFO) {
        RECT r = { 0, 0, S(WINDOW_MIN_W), S(WINDOW_MIN_H) };
        DWORD style = (DWORD)GetWindowLongW(w, GWL_STYLE);

        if (!(style & WS_THICKFRAME))
            return FALSE;
        AdjustWindowRectExForDpi(&r, style, FALSE, WS_EX_CONTROLPARENT, g_dpi);
        ((MINMAXINFO *)lp)->ptMinTrackSize.x = r.right - r.left;
        ((MINMAXINFO *)lp)->ptMinTrackSize.y = r.bottom - r.top;
        return TRUE;
    }
    if (message == WM_SIZE && g_button && wp != SIZE_MINIMIZED) {
        RECT r = header_rect(w);

        header_button(g_button);
        InvalidateRect(w, &r, FALSE);
    }
    if (message != WM_PAINT)
        return FALSE;
    BeginPaint(w, &ps);
    for (c = GetWindow(w, GW_CHILD); c; c = GetWindow(c, GW_HWNDNEXT)) {        /* never over the button */
        RECT r;

        if (!IsWindowVisible(c))
            continue;
        GetWindowRect(c, &r);
        MapWindowPoints(NULL, w, (POINT *)&r, 2);
        ExcludeClipRect(ps.hdc, r.left, r.top, r.right, r.bottom);
    }
    paint(w, ps.hdc);
    EndPaint(w, &ps);
    return TRUE;
}

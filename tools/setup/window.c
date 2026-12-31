/*
 * The window of the release folder's one program, as setup (setup.c) and as the
 * launcher (src/xr_launcher.c): its size, and its header. The header is the program's
 * icon and three lines, over the game's banner if the release has one (bitmap 1,
 * config/banner.svg, tools/release.py), else on the window's plain background.
 */
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#include "window.h"
#include <wchar.h>

static UINT g_dpi = 96;
static HFONT g_font, g_big;
static HICON g_icon;
static HBITMAP g_banner;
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
    DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
    const BOOL whole = gaming_mode();
    RECT r = { 0 }, area = { 0 };

    wc.lpfnWndProc = proc;
    wc.hInstance = instance;
    wc.hIcon = LoadIconW(instance, MAKEINTRESOURCEW(1));
    wc.hCursor = LoadCursorW(NULL, (LPCWSTR)IDC_ARROW);
    wc.hbrBackground = GetSysColorBrush(COLOR_WINDOW);
    wc.lpszClassName = cls;
    RegisterClassExW(&wc);
    g_dpi = GetDpiForSystem();
    if (whole) {                        /* as large as the screen, so that it is sharp */
        int by_w = MulDiv(96, GetSystemMetrics(SM_CXSCREEN), WINDOW_W);
        int by_h = MulDiv(96, GetSystemMetrics(SM_CYSCREEN), WINDOW_H);

        g_dpi = (UINT)(by_w < by_h ? by_w : by_h);
        style = WS_POPUP | WS_SYSMENU;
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
    g_banner = (HBITMAP)LoadImageW(instance, MAKEINTRESOURCEW(1), IMAGE_BITMAP, 0, 0, LR_CREATEDIBSECTION);

    r.right = S(WINDOW_W);
    r.bottom = S(WINDOW_H);
    AdjustWindowRectExForDpi(&r, style, FALSE, WS_EX_CONTROLPARENT, g_dpi);
    r.right -= r.left;
    r.bottom -= r.top;
    if (whole || !SystemParametersInfoW(SPI_GETWORKAREA, 0, &area, 0))
        SetRect(&area, 0, 0, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN));
    *dpi = g_dpi;
    *font = g_font;
    return CreateWindowExW(WS_EX_CONTROLPARENT, cls, title, style, (area.left + area.right - r.right) / 2,
                           (area.top + area.bottom - r.bottom) / 2, r.right, r.bottom, NULL, NULL, instance, NULL);
}

void header_text(HWND w, int line, const wchar_t *text)
{
    RECT r = { 0, 0, S(WINDOW_W), S(HEADER_H) };

    wcsncpy(g_line[line], text, 299);
    InvalidateRect(w, &r, FALSE);
}

void header_button(HWND button)
{
    MoveWindow(button, S(WINDOW_W - 16 - 130), S(31), S(130), S(28), TRUE);
}

static void paint(HDC to)
{
    static const int kTop[HEADER_LINES] = { 8, 40, 62 };
    RECT r = { 0, 0, S(WINDOW_W), S(HEADER_H) };
    HDC dc = CreateCompatibleDC(to);
    HBITMAP all = CreateCompatibleBitmap(to, r.right, r.bottom);
    HGDIOBJ old = SelectObject(dc, all), font;
    int i;

    FillRect(dc, &r, GetSysColorBrush(COLOR_WINDOW));
    if (g_banner) {
        BITMAP b;
        HDC from = CreateCompatibleDC(to);
        HGDIOBJ was = SelectObject(from, g_banner);

        GetObjectW(g_banner, sizeof b, &b);
        SetStretchBltMode(dc, HALFTONE);
        SetBrushOrgEx(dc, 0, 0, NULL);
        StretchBlt(dc, 0, 0, r.right, r.bottom, from, 0, 0, b.bmWidth, b.bmHeight, SRCCOPY);
        SelectObject(from, was);
        DeleteDC(from);
    }
    if (g_icon)
        DrawIconEx(dc, S(16), S(13), g_icon, S(64), S(64), 0, NULL, DI_NORMAL);
    SetBkMode(dc, TRANSPARENT);
    font = SelectObject(dc, g_big);
    for (i = 0; i < HEADER_LINES; i++) {
        RECT t = { S(g_icon ? 94 : 16), S(kTop[i]), r.right - S(16 + 130 + 10), r.bottom };

        SetTextColor(dc, !g_banner ? GetSysColor(COLOR_WINDOWTEXT) : i ? RGB(214, 214, 220) : RGB(255, 255, 255));
        DrawTextW(dc, g_line[i], -1, &t, DT_NOPREFIX | DT_SINGLELINE | DT_END_ELLIPSIS);
        SelectObject(dc, g_font);
    }
    SelectObject(dc, font);
    BitBlt(to, 0, 0, r.right, r.bottom, dc, 0, 0, SRCCOPY);
    SelectObject(dc, old);
    DeleteObject(all);
    DeleteDC(dc);
}

BOOL header_message(HWND w, UINT message, WPARAM wp)
{
    PAINTSTRUCT ps;
    HWND c;

    if (message == WM_PRINTCLIENT) {    /* what a button's round corners show, too */
        paint((HDC)wp);
        return TRUE;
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
    paint(ps.hdc);
    EndPaint(w, &ps);
    return TRUE;
}

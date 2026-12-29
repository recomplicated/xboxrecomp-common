/*
 * What a game needs as a windowed program (xr_windowed() in
 * cmake/recomp-game.cmake), which Windows gives no console: a log file of its
 * own, message boxes for startup errors, and the folders of an installed
 * release, so that the exe can be started directly.
 */
#ifndef XR_HOST_H
#define XR_HOST_H

/* Call first in main(). Unless stderr is redirected, stdout and stderr go to
 * ..\logs\<exe name>.log beside the exe's folder, written afresh by each start.
 * A title that relaunches itself writes on in the same file. With only stderr
 * redirected, stdout follows it. */
void xr_log_open(void);

/* Whether the exe is in a release folder: its bin\ lies beside the VERSION file
 * of the release zip (tools/release.py), whether or not game-data\ is there.
 * If so, logs\ becomes the current folder, the disc is in ..\game-data, and
 * save_dir_variable is set to ..\saves if it was unset. */
int xr_installed(const char *save_dir_variable);

/* A startup error: to the log, and in a message box when the log is our own
 * file. Never with stderr redirected: a script would wait on the box. */
void xr_fail(const char *format, ...);

/* Just before the title's entry point: opens the window, unless the run has none, and
 * checks that what the title needs is there: the sound chip's model, and a window that
 * shows pictures. If not, xr_fail() says why and the process ends. */
void xr_ready(void);

#endif /* XR_HOST_H */

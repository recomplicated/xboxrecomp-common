/*
 * <windows.h> off Windows, for the games' own sources: the toolkit's types and
 * its POSIX versions of the calls.
 */
#ifndef XR_POSIX_WINDOWS_H
#define XR_POSIX_WINDOWS_H

#include <stdlib.h>

#include "platform/xbox_winnt.h"

/* As Windows has it, an empty value removes the variable. */
static inline int _putenv_s(const char *name, const char *value)
{
    return *value ? setenv(name, value, 1) : unsetenv(name);
}

#endif

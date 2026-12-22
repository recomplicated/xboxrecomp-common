/* unzip_main.exe <zip> <folder>: tools/setup/unzip.c on its own, for test_unzip.py. */
#include "setup.h"

int wmain(int argc, wchar_t **argv)
{
    return argc == 3 && unzip(argv[1], argv[2]) ? 0 : 1;
}

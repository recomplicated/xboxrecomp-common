@echo off
rem Drag your disc image (.iso) onto this file. See source\game\common\tools\setup\setup.ps1.
setlocal
set setup=%~dp0source\game\common\tools\setup\setup.ps1
if not exist "%setup%" (
    echo This is not the release download: part of the code is missing here.
    echo Get the release zip from the project's Releases page and unpack all of it.
    echo The "Source code" archives that GitHub adds there do not work either.
    set code=1
    goto end
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%setup%" -Root "%~dp0." -Disc "%~1"
set code=%errorlevel%
:end
if not defined SETUP_NO_PAUSE pause
exit /b %code%

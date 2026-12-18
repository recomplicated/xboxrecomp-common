@echo off
rem Drag your disc image (.iso) onto this file. See source\game\common\tools\setup\setup.ps1.
setlocal
rem Quoted: a folder name can hold an &.
set "setup=%~dp0source\game\common\tools\setup\setup.ps1"
rem A folder ending in \ (E:\, D:\disc\) would end in \", an escaped quote.
set "disc=%~1"
if not defined disc goto disc_set
if "%disc:~-1%"=="\" set "disc=%disc%."
:disc_set
if not exist "%setup%" (
    echo This is not the release download: part of the code is missing here.
    echo Get the release zip from the project's Releases page and unpack all of it.
    echo The "Source code" archives that GitHub adds there do not work either.
    set code=1
    goto end
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%setup%" -Root "%~dp0." -Disc "%disc%"
set code=%errorlevel%
:end
if not defined SETUP_NO_PAUSE pause
exit /b %code%

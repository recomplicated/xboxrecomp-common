# Builds a game from your own disc on a PC with no developer tools: a portable
# compiler, CMake and Ninja are downloaded into <game>\build-portable, nothing
# is installed, and deleting that folder removes them. tools/setup/build.py
# does the rest. A game's setup.cmd calls this.
#
#   setup.cmd <disc image, or the folder of an unpacked disc>
#
# XBOXRECOMP_DIR uses a toolkit folder you already have instead of downloading
# the commit in TOOLKIT_COMMIT.
param([Parameter(Mandatory = $true)][string]$Root, [string]$Disc)

$ErrorActionPreference = 'Stop'

# Release files, each checked against its SHA-256. The compiler's zip has the
# Python that runs the translator.
$Tools = @(
    @{ Name = 'llvm-mingw'; File = 'llvm-mingw-20260922-ucrt-x86_64.zip'
       Url = 'https://github.com/mstorsjo/llvm-mingw/releases/download/20260922/llvm-mingw-20260922-ucrt-x86_64.zip'
       Sha = 'e3ad77d117a4bea19a7a3b333341824d79a5a371004a10e25b8504e7b3047666' }
    @{ Name = 'cmake'; File = 'cmake-4.5.1-windows-x86_64.zip'
       Url = 'https://github.com/Kitware/CMake/releases/download/v4.5.1/cmake-4.5.1-windows-x86_64.zip'
       Sha = 'bfe6eadb245dc8213e0d3feea316b520cb2aae92f5667ffd76059ba6b05c430c' }
    @{ Name = 'ninja'; File = 'ninja-win-1.13.2.zip'
       Url = 'https://github.com/ninja-build/ninja/releases/download/v1.13.2/ninja-win.zip'
       Sha = '07fc8261b42b20e71d1720b39068c2e14ffcee6396b76fb7a795fb460b78dc65' }
    @{ Name = 'capstone'; File = 'capstone-5.0.9-py3-none-win_amd64.zip'
       Url = 'https://files.pythonhosted.org/packages/50/e6/6f06fdb6a9ed32b2f7cd9c036b92d5324112c3ef7080f2c71efc367d40dd/capstone-5.0.9-py3-none-win_amd64.whl'
       Sha = '732cedbbb56d42e723f14d7af6387f1454194a820b4b96b56d1e53f865ef85d0' }
)
# Source archives, named by commit (GitHub makes these zips on request, so
# they have no fixed hash).
$ImGui = 'c1aaac65e896a45f81f47a4d68f9959e0f86c859'           # v1.93.0
$VulkanHeaders = '6802bb4733b63ed5efd3adb308a6c885ef180ea1'   # v1.4.363

$curl = Join-Path $env:SystemRoot 'System32\curl.exe'
$tar = Join-Path $env:SystemRoot 'System32\tar.exe'

function Stop-Setup([string]$Message) {
    Write-Host ''
    Write-Host "Setup stopped: $Message" -ForegroundColor Red
    exit 1
}

# Downloads a zip and unpacks it to $To, without its single top folder if it
# has one. $To appears only once complete, so an interrupted run starts that
# item again.
function Get-Archive([string]$Name, [string]$Url, [string]$File, [string]$Sha, [string]$To) {
    if (Test-Path -LiteralPath $To) { return }
    $zip = Join-Path $downloads $File
    if (-not (Test-Path -LiteralPath $zip)) {
        Write-Host "==> downloading $Name"
        & $curl --fail --location --retry 3 --progress-bar --output "$zip.part" $Url
        if ($LASTEXITCODE -ne 0) { Stop-Setup "could not download $Name from $Url" }
        Move-Item -LiteralPath "$zip.part" -Destination $zip -Force
    }
    if ($Sha -and (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $Sha) {
        Remove-Item -LiteralPath $zip -Force
        Stop-Setup "$File is not the expected file (wrong SHA-256). Run setup again to download it afresh."
    }
    Write-Host "==> unpacking $Name"
    $tmp = "$To.part"
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
    New-Item -ItemType Directory -Path $tmp | Out-Null
    & $tar -xf $zip -C $tmp
    if ($LASTEXITCODE -ne 0) { Stop-Setup "could not unpack $File" }
    $top = @(Get-ChildItem -LiteralPath $tmp -Force)
    if ($top.Count -eq 1 -and $top[0].PSIsContainer) {
        Move-Item -LiteralPath $top[0].FullName -Destination $To
        Remove-Item -LiteralPath $tmp -Recurse -Force
    } else {
        Move-Item -LiteralPath $tmp -Destination $To
    }
    Remove-Item -LiteralPath $zip -Force
}

$Root = (Resolve-Path -LiteralPath $Root).ProviderPath.TrimEnd('\')
if (-not [Environment]::Is64BitOperatingSystem) { Stop-Setup 'this needs 64-bit Windows.' }
foreach ($t in $curl, $tar) {
    if (-not (Test-Path -LiteralPath $t)) { Stop-Setup "$t is missing: this needs Windows 10 1803 or later." }
}
if (-not $Disc) { Stop-Setup 'drag your disc image (.iso) onto setup.cmd, or run: setup.cmd <image or unpacked folder>' }
if (-not (Test-Path -LiteralPath $Disc)) { Stop-Setup "there is no $Disc" }
$Disc = (Resolve-Path -LiteralPath $Disc).ProviderPath.TrimEnd('\')
if (-not (Test-Path -LiteralPath (Join-Path $env:SystemRoot 'System32\vulkan-1.dll'))) {
    Write-Host 'Warning: no Vulkan on this PC. The game needs it; a current graphics driver brings it.' -ForegroundColor Yellow
}

$work = Join-Path $Root 'build-portable'
$downloads = Join-Path $work 'downloads'
$toolDir = Join-Path $work 'tools'
$deps = Join-Path $work 'deps'
foreach ($d in $work, $downloads, $toolDir, $deps) { New-Item -ItemType Directory -Force -Path $d | Out-Null }

foreach ($t in $Tools) { Get-Archive $t.Name $t.Url $t.File $t.Sha (Join-Path $toolDir $t.Name) }
Get-Archive 'Dear ImGui' "https://github.com/ocornut/imgui/archive/$ImGui.zip" 'imgui.zip' '' (Join-Path $deps 'imgui')
Get-Archive 'Vulkan headers' "https://github.com/KhronosGroup/Vulkan-Headers/archive/$VulkanHeaders.zip" 'vulkan.zip' '' (Join-Path $deps 'vulkan')

if ($env:XBOXRECOMP_DIR) {
    $toolkit = (Resolve-Path -LiteralPath $env:XBOXRECOMP_DIR).ProviderPath
    Write-Host "==> using the toolkit in $toolkit (XBOXRECOMP_DIR)"
} else {
    $commit = (Get-Content -LiteralPath (Join-Path $Root 'TOOLKIT_COMMIT') -TotalCount 1).Trim()
    $toolkit = Join-Path $work "toolkit-$($commit.Substring(0, 12))"
    Get-Archive 'the xboxrecomp toolkit' "https://github.com/rtaranu/xboxrecomp/archive/$commit.zip" 'toolkit.zip' '' $toolkit
}

# Only this build's tools: no compiler settings or Python paths from outside.
foreach ($v in 'CC', 'CXX', 'CFLAGS', 'CXXFLAGS', 'LDFLAGS', 'PYTHONHOME', 'PYTHONSTARTUP') {
    Remove-Item -LiteralPath "Env:$v" -ErrorAction SilentlyContinue
}
$env:PYTHONPATH = Join-Path $toolDir 'capstone'
$env:PYTHONUTF8 = '1'
& (Join-Path $toolDir 'llvm-mingw\python\bin\python3.exe') (Join-Path $PSScriptRoot 'build.py') `
    --root $Root --disc $Disc --work $work --toolkit $toolkit
exit $LASTEXITCODE

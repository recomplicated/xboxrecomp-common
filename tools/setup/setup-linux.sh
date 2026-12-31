#!/bin/bash
# Installs the game on Linux: runs its program, in this folder, as setup with the
# Proton that Steam has (or umu-launcher's), then adds the finished game to Steam.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
mkdir -p logs
log=$PWD/logs/setup-linux.log
marker=$PWD/logs/add-to-steam          # setup writes the game's file name here
program=$PWD/$(sed -n 's/^ *"title": *"\(.*\)".*/\1/p' source/game/config/setup.json).exe
exec > >(tee "$log") 2>&1

# Started with a double click, there is no terminal to read.
tell() {
    echo "$1"
    if [ -t 0 ]; then return; fi
    if command -v kdialog; then kdialog --title Setup --msgbox "$1"
    elif command -v zenity; then zenity --info --title Setup --no-markup --text "$1"
    elif command -v notify-send; then notify-send Setup "$1"
    fi > /dev/null 2>&1
}

flatpak=$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam
for steam in "$HOME/.steam/root" "$HOME/.local/share/Steam" "$flatpak" ""; do
    [ -d "$steam/steamapps" ] && break
done

# Steam's library folders, one a line.
libraries() {
    [ -n "$steam" ] || return
    echo "$steam"
    sed -n 's/^[[:space:]]*"path"[[:space:]]*"\(.*\)"$/\1/p' "$steam/steamapps/libraryfolders.vdf" 2> /dev/null
}

# The newest numbered Proton, or else the experimental one.
find_proton() {
    libraries | while read -r l; do
        for p in "$l/steamapps/common/Proton "*; do
            [ -f "$p/proton" ] || continue
            case ${p##*/} in "Proton "[0-9]*) echo "1 ${p##*/}|$p" ;; *) echo "0 ${p##*/}|$p" ;; esac
        done
    done | sort -V | tail -n 1 | cut -d '|' -f 2-
}

# The container a Proton asks for in its toolmanifest.vdf.
find_runtime() {
    id=$(sed -n 's/.*"require_tool_appid"[[:space:]]*"\([0-9]*\)".*/\1/p' "$1/toolmanifest.vdf")
    libraries | while read -r l; do
        dir=$(sed -n 's/.*"installdir"[[:space:]]*"\(.*\)"/\1/p' "$l/steamapps/appmanifest_$id.acf" 2> /dev/null)
        [ -n "$dir" ] && [ -x "$l/steamapps/common/$dir/_v2-entry-point" ] || continue
        echo "$l/steamapps/common/$dir/_v2-entry-point"
        break
    done
}

# Steam as a Flatpak sees no folder it was not given, and whether to give it one
# is the player's choice.
flatpak_steps() {
    tell "${1%.exe} is ready. Your Steam is the Flatpak version, so two steps are left:

1. Let Steam open the game's folder. Run this in a terminal, then restart Steam:
flatpak override --user --filesystem=\"$PWD\" com.valvesoftware.Steam

2. In Steam, choose Games, Add a Non-Steam Game, and add:
$PWD/$1

These steps are also in $log"
}

hex() { od -An -v -tx1 | tr -d ' \n'; }

# The pictures for Steam's library (tools/steam_art.py), under the number Steam gave the
# game: in shortcuts.vdf, "appid" and four bytes come before the game's path. One that is
# there already may be the player's own, and stays.
add_pictures() {
    for list in "$steam"/userdata/*/config/shortcuts.vdf; do
        before=$(hex 2> /dev/null < "$list")
        path=$(printf %s "$game" | hex)
        case $before in *02617070696400*"$path"*) ;; *) continue ;; esac
        before=${before%%"$path"*}
        id=${before##*02617070696400}
        id=$((16#${id:6:2}${id:4:2}${id:2:2}${id:0:2}))
        grid=${list%/*}/grid
        mkdir -p "$grid"
        for end in p "" _hero _logo; do
            compgen -G "$grid/$id$end.*" > /dev/null || cp "source/steam/library$end.png" "$grid/$id$end.png"
        done
        echo "pictures for Steam's library: $grid/$id*"
    done
}

in_steam() { grep -qsF "$game" "$steam"/userdata/*/config/shortcuts.vdf; }

add_to_steam() {
    game=$PWD/$1
    if in_steam; then
        add_pictures
        tell "${1%.exe} is ready, and already in your Steam library. Start it from there."
        return
    fi
    if [ "$steam" = "$flatpak" ]; then
        flatpak_steps "$1"
        return
    fi
    chmod +x "$game"        # or Steam cannot read the entry, and adds that file as the game
    # Given the exe alone, Steam shows no icon and "<name>.exe" as the title.
    entry=$PWD/bin/steam.desktop
    printf '[Desktop Entry]\nType=Application\nName=%s\nExec="%s"\nPath=%s\nIcon=%s\n' \
        "${1%.exe}" "$game" "$PWD" "$PWD/bin/icon.png" > "$entry"
    url=$(printf %s "$entry" | od -An -v -tx1 | tr -d '\n' | tr ' ' %)
    touch /tmp/addnonsteamgamefile      # Steam takes the address below only with this file there
    setsid steam "steam://addnonsteamgame/$url" > /dev/null 2>&1 &
    for _ in {1..60}; do in_steam && break; sleep 1; done       # Steam may have to start first
    if ! in_steam; then
        tell "${1%.exe} is ready, but Steam did not add it. In Steam, choose Games, Add a Non-Steam Game, and add:
$game"
        return
    fi
    add_pictures
    tell "${1%.exe} is now in your Steam library. Start it from there."
}

rm -f "$marker"
prefix=$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/xbox-setup.XXXXXX") || exit 1
trap 'rm -rf "$prefix"' EXIT           # Proton's own files, only for this run of setup
export SETUP_FROM_LINUX=1

# The desktop's scale, as X programs are told it. Proton does not ask, and setup would be tiny.
dpi=$(xrdb -query 2> /dev/null | sed -n 's/^Xft\.dpi:[[:space:]]*\([0-9]*\).*/\1/p')
scale_with() {
    [ "${dpi:-0}" -gt 96 ] || return
    with_proton "$1" reg add 'HKCU\Control Panel\Desktop' /v LogPixels /t REG_DWORD /d "$dpi" /f
}

proton=$(find_proton)
command -v notify-send > /dev/null && notify-send Setup "Setup is starting: its window opens in a moment."
if [ -n "$proton" ]; then
    runtime=$(find_runtime "$proton")
    echo "with $proton, in ${runtime:-no container}"
    export STEAM_COMPAT_DATA_PATH=$prefix STEAM_COMPAT_CLIENT_INSTALL_PATH=$steam SteamAppId=0 SteamGameId=0
    with_proton() { ${runtime:+"$runtime" --verb=waitforexitandrun --} "$proton/proton" "$@"; }
    if [ "$steam" = "$flatpak" ]; then
        # Proton's usual way starts its steam.exe first, which needs ~/.steam: such a
        # Steam has none. The first command only makes the prefix.
        with_proton getcompatpath "$PWD" && { scale_with runinprefix; with_proton runinprefix "$program" --setup; }
    else
        scale_with waitforexitandrun
        with_proton waitforexitandrun "$program" --setup
    fi
elif command -v umu-run > /dev/null; then
    echo "with umu-run"
    WINEPREFIX=$prefix GAMEID=umu-default umu-run "$program" --setup
else
    tell "Setup needs Proton. In Steam, find Proton under Library, Tools and install it, then start this again."
    exit 1
fi
code=$?
echo "setup ended, exit $code"

if [ -s "$marker" ]; then
    exe=$(cat "$marker")
    rm -f "$marker"
    if [ "$steam" = "$flatpak" ] || { [ -n "$steam" ] && command -v steam > /dev/null; }; then
        add_to_steam "$exe"
    else
        tell "The game is ready. To play, add this file to Steam: $PWD/$exe"
    fi
elif [ "$code" != 0 ] && [ ! -f logs/setup.log ]; then
    tell "Setup did not start. See $log"
fi

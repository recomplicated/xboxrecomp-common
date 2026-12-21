#!/usr/bin/env bash
# Regenerate a game's recompiled C from your own default.xbe. Each game
# repository calls this from its own regen.sh with its root and GAME_ID.
#
#   xbe_parser    section layout            -> build/xr/analysis.json
#   disasm        ALL code sections          (never --text-only: the XDK
#                 sections D3D, DSOUND, XPP... need function boundaries too)
#   func_id       library-function identification (CRT, XDK)
#   abi_analysis  calling convention / params / return type
#   recomp        emits C into src/recomp/gen (gitignored)
#   effects       the DirectSound effects images config/apu_gp_fx.txt lists,
#                 translated for the APU's GP effects runtime
#                 -> src/recomp/gen/recomp_apu_gp_fx.c
#
# Nothing produced here is committed: everything is rebuilt from the XBE
# and the disc's files. Runs offline.
#
# config/apu_gp_fx.txt is required: the effects images, one path per line
# under the unpacked disc (an XBE or an effects .bin), # comments. A game
# with none says so in a comment and lists nothing. The effects step runs
# on every call, also when the rest needs no regen, and rewrites its file
# only when the result changes; it is not in the stamp, so a change to it
# never regenerates the game's code.
#
# Usage: tools/regen.sh <game repository> [--disasm]
#
# Only what the generated C is made from calls for a regen: the toolkit's
# translator (its tools/ packages below), the XBE, the seeds,
# recomp_manual.c, SPLIT_FUNCTIONS, TRANSLATOR_ARGS and this script. A toolkit change
# elsewhere (the runtime in src/, templates/, other tools) needs a rebuild
# only. Each regen writes what it used to $GEN/.regen-stamp; a later run
# with the same inputs says so and stops. The disassembly is redone on its
# own when its inputs changed (the translator, the XBE, the seeds); --disasm
# forces every step.
#
# The game repository holds TOOLKIT_COMMIT, config/seed_functions.json and
# src/recomp/recomp_manual.c.
#
# Environment:
#   GAME_ID        required: the disc's folder name under EXTRACTED_DIR
#   EXTRACTED_DIR  unpacked discs, default <game repository>/../extracted
#   XBOXRECOMP_DIR toolkit checkout, default <game repository>/../xboxrecomp
#   XR_OUT         analysis output, default <game repository>/build/xr
#   GEN_DIR        generated C, default <game repository>/src/recomp/gen
#   SPLIT_FUNCTIONS  the translator's --split-functions, default 1000: longer
#                  functions become chunks MSVC optimises; 0 leaves them whole
#   BACK_EDGE_YIELD  1 (default): a yield point at every loop back edge
#                  (the translator's --back-edge-yield), so the runtime can
#                  stop a thread inside a loop that makes no kernel call;
#                  0 leaves the edges bare
#   TRANSLATOR_ARGS  more translator options, for bring-up probes, e.g.
#                  "--force-return 0x0015D780=0 --trace-functions C:/work/trace.json"
#                  (python -m tools.recomp --help); split at spaces, file
#                  paths in full (the translator runs in the toolkit). The
#                  stamp records them and the contents of any file they name.
#                  setup's build.py has no such option
#   PYTHON         python interpreter, default "py -3"
#   ALLOW_TOOLKIT_MISMATCH=1  run even if the toolkit is not at TOOLKIT_COMMIT

set -uo pipefail

# Below-normal priority, inherited by every step: all the cores, but the rest
# of the machine comes first (a Windows priority class).
if [[ -r /proc/$$/winpid ]]; then
    powershell.exe -NoProfile -NonInteractive -Command \
        "(Get-Process -Id $(cat /proc/$$/winpid)).PriorityClass = 'BelowNormal'" >/dev/null 2>&1 || true
fi

[[ -n "${1:-}" && -n "${GAME_ID:-}" ]] || { echo "usage: GAME_ID=<id> $0 <game repository> [--disasm]"; exit 2; }
ROOT="$(cd "$1" && pwd -W 2>/dev/null || pwd)" || exit 2
shift

RECOMP="${XBOXRECOMP_DIR:-$ROOT/../xboxrecomp}"
EXTRACTED="${EXTRACTED_DIR:-$ROOT/../extracted}"
XBE="$EXTRACTED/$GAME_ID/default.xbe"
OUT="${XR_OUT:-$ROOT/build/xr}"
GEN="${GEN_DIR:-$ROOT/src/recomp/gen}"
read -r -a PY <<< "${PYTHON:-py -3}"
SPLIT="${SPLIT_FUNCTIONS:-1000}"
BACK_EDGE=()
[[ "${BACK_EDGE_YIELD:-1}" != 0 ]] && BACK_EDGE=(--back-edge-yield)
read -ra EXTRA <<< "${TRANSLATOR_ARGS:-}"

if [[ ! -f "$XBE" ]]; then
    echo "missing $XBE -- unpack it from your own disc:"
    echo "  (cd $RECOMP && ${PY[*]} -m tools.xiso unpack <your.iso> -o $EXTRACTED/$GAME_ID)"
    exit 1
fi

pinned="$(head -n1 "$ROOT/TOOLKIT_COMMIT")"
actual="$(git -C "$RECOMP" rev-parse HEAD 2>/dev/null || echo unknown)"
if [[ "$pinned" != "$actual" ]]; then
    echo "!! toolkit at $RECOMP is $actual, pinned is $pinned (TOOLKIT_COMMIT)"
    [[ "${ALLOW_TOOLKIT_MISMATCH:-}" == 1 ]] || exit 1
fi

mkdir -p "$OUT"
SEEDS=()
[[ -f "$ROOT/config/seed_functions.json" ]] && \
    SEEDS=(--seed-functions "$ROOT/config/seed_functions.json")

# What the generated C is made from, one "name value" line each. The
# translator is the toolkit packages the pipeline below imports
# (translator-paths.txt, which CMake reads too); a change there not yet
# committed never counts as the same.
mapfile -t TRANSLATOR < <(tr -d '\r' < "$(dirname "${BASH_SOURCE[0]}")/translator-paths.txt")
file_hash() { if [[ -f "$1" ]]; then sha256sum "$1" | cut -c1-16; else echo none; fi; }
translator_hash() {
    local p h=""
    if [[ -n "$(git -C "$RECOMP" status --porcelain -- "${TRANSLATOR[@]}" 2>/dev/null)" ]]; then
        echo "uncommitted"
        return
    fi
    for p in "${TRANSLATOR[@]}"; do
        h+="$(git -C "$RECOMP" rev-parse --verify --quiet "HEAD:$p" || echo -)"
    done
    printf '%s' "$h" | sha256sum | cut -c1-16
}
DISASM_FROM="translator $(translator_hash)
xbe $(file_hash "$XBE")
seeds $(file_hash "$ROOT/config/seed_functions.json")"
MADE_FROM="$DISASM_FROM
manual $(file_hash "$ROOT/src/recomp/recomp_manual.c")
split $SPLIT
back-edge ${#BACK_EDGE[@]}
regen.sh $(file_hash "${BASH_SOURCE[0]}")"
# Only when set, so a stamp made without them stays current.
if (( ${#EXTRA[@]} )); then
    MADE_FROM+=$'\n'"args ${EXTRA[*]}"
    for a in "${EXTRA[@]}"; do
        [[ -f "$a" ]] && MADE_FROM+=$'\n'"args-file:$a $(file_hash "$a")"
    done
fi
STAMP="$GEN/.regen-stamp"
OLD_STAMP="$(cat "$STAMP" 2>/dev/null || true)"

# The effects images config/apu_gp_fx.txt lists, translated to
# $GEN/recomp_apu_gp_fx.c (the game's recomp_*.c glob builds it).
FX_LIST="$ROOT/config/apu_gp_fx.txt"
FX_OUT="$GEN/recomp_apu_gp_fx.c"
FX_TOOL="$RECOMP/tools/apu/gp_fx_gen.py"
FX_PATHS=()
if [[ ! -f "$FX_LIST" ]]; then
    echo "!! missing $FX_LIST: list the game's DirectSound effects images, one"
    echo "   path per line under $EXTRACTED/$GAME_ID (# comments); a game with"
    echo "   none says so in a comment"
    exit 1
fi
[[ -f "$FX_TOOL" ]] || { echo "!! the toolkit at $RECOMP has no tools/apu/gp_fx_gen.py"; exit 1; }
while IFS= read -r f; do
    f="${f%%#*}"
    f="${f%"${f##*[![:space:]]}"}"
    [[ -z "$f" ]] && continue
    [[ -f "$EXTRACTED/$GAME_ID/$f" ]] || { echo "!! missing $EXTRACTED/$GAME_ID/$f ($FX_LIST)"; exit 1; }
    FX_PATHS+=("$EXTRACTED/$GAME_ID/$f")
done < <(tr -d '\r' < "$FX_LIST")
effects() {
    echo "==> effects: ${#FX_PATHS[@]} file(s) from config/apu_gp_fx.txt"
    mkdir -p "$GEN"
    if (( ${#FX_PATHS[@]} == 0 )); then
        rm -f "$FX_OUT"
        return 0
    fi
    "${PY[@]}" -I "$FX_TOOL" -o "$FX_OUT.tmp" "${FX_PATHS[@]}" || { rm -f "$FX_OUT.tmp"; return 1; }
    if cmp -s "$FX_OUT.tmp" "$FX_OUT"; then
        rm -f "$FX_OUT.tmp"
        echo "    $FX_OUT unchanged"
    else
        mv "$FX_OUT.tmp" "$FX_OUT"
        echo "    wrote $FX_OUT"
    fi
}

if [[ "${1:-}" != "--disasm" && "$OLD_STAMP" == "$MADE_FROM" && "$MADE_FROM" != *uncommitted* ]]; then
    echo "==> the generated C is current: same translator, XBE, seeds, recomp_manual.c,"
    echo "    SPLIT_FUNCTIONS, TRANSLATOR_ARGS and regen.sh as $STAMP records. No regen needed;"
    echo "    a toolkit change outside its translator needs a rebuild only."
    echo "    --disasm forces a regen."
    effects || exit 1
    exit 0
fi
# Why it regenerates: each stamp line that differs, old -> new. The
# translator's hash covers its sources, comments included.
if [[ "${1:-}" == "--disasm" ]]; then
    echo "==> regen: --disasm"
elif [[ -z "$OLD_STAMP" ]]; then
    echo "==> regen: no $STAMP (never made, or the last regen failed)"
else
    while IFS= read -r line; do
        key="${line%% *}"
        old="$(grep -m1 "^${key//./\\.} " <<< "$OLD_STAMP" || true)"
        [[ "$line" == "$old" ]] && continue
        if [[ -n "$old" ]]; then
            echo "==> regen: $key ${old#"$key "} -> ${line#"$key "}"
        else
            echo "==> regen: $key ${line#"$key "} (not in the stamp)"
        fi
    done <<< "$MADE_FROM"
    while IFS= read -r line; do         # lines dropped, e.g. TRANSLATOR_ARGS unset
        key="${line%% *}"
        grep -q "^${key//./\\.} " <<< "$MADE_FROM" || echo "==> regen: $key ${line#"$key "} (no longer set)"
    done <<< "$OLD_STAMP"
fi
rm -f "$STAMP"                  # written again only when this run succeeds

if [[ "${1:-}" == "--disasm" || ! -f "$OUT/disasm/functions.json" \
      || "$(head -n3 <<< "$OLD_STAMP")" != "$DISASM_FROM" || "$DISASM_FROM" == *uncommitted* ]]; then
    echo "==> xbe_parser"
    (cd "$RECOMP" && "${PY[@]}" -m tools.xbe_parser "$XBE" \
        --json "$OUT/analysis.json" --quiet) || exit 1

    echo "==> disasm"
    (cd "$RECOMP" && "${PY[@]}" -m tools.disasm "$XBE" \
        --analysis-json "$OUT/analysis.json" "${SEEDS[@]}" \
        -o "$OUT/disasm" -v) > "$OUT/disasm.log" 2>&1 || { tail -20 "$OUT/disasm.log"; exit 1; }
    tr '\r' '\n' < "$OUT/disasm.log" | grep -E "Total functions|Reachable|Seeded" || true
fi

echo "==> func_id"
(cd "$RECOMP" && "${PY[@]}" -m tools.func_id "$XBE" \
    --functions "$OUT/disasm/functions.json" \
    --strings   "$OUT/disasm/strings.json" \
    --xrefs     "$OUT/disasm/xrefs.json" \
    -o "$OUT/func_id" | tail -1) || exit 1

echo "==> abi_analysis"
(cd "$RECOMP" && "${PY[@]}" -m tools.abi_analysis "$XBE" \
    --functions  "$OUT/disasm/functions.json" \
    --identified "$OUT/func_id/identified_functions.json" \
    --output-dir "$OUT/abi" | tail -1) || exit 1

echo "==> recomp"
(cd "$RECOMP" && "${PY[@]}" -m tools.recomp "$XBE" --all --split 1000 --split-functions "$SPLIT" "${BACK_EDGE[@]}" \
    --disasm-dir  "$OUT/disasm" \
    --func-id-dir "$OUT/func_id" \
    --abi-dir     "$OUT/abi" \
    --exclude-manual "$ROOT/src/recomp/recomp_manual.c" \
    "${EXTRA[@]}" \
    --gen-dir     "$GEN" \
    -o "$OUT/recomp"
) > "$OUT/recomp.log" 2>&1
st=$?
grep -aE "unresolved|functions \(|Complete" "$OUT/recomp.log" || true
if [ $st -ne 0 ]; then
    echo "!! recomp failed (status $st) -- gen/ is now STALE" >&2
    tail -25 "$OUT/recomp.log" >&2
    exit $st
fi
printf '%s\n' "$MADE_FROM" > "$STAMP"
effects || exit 1
echo "==> done. Now: cmake --build build --config Release"

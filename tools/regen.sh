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
#   missing_functions  lists what the game can call that got no function
#                 -> build/xr/missing-functions.txt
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
# recomp_manual.c, SPLIT_FUNCTIONS, TRANSLATOR_ARGS, TRANSLATOR and this script. A toolkit change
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
#   TRANSLATOR     what runs disasm, abi_analysis and recomp. rust (default):
#                  the toolkit's tools/recomp_rs (xbdisasm, xbabi_analysis,
#                  xbrecomp), built with cargo when it changed; python: the
#                  tools packages, the reference the Rust is ported from;
#                  compare: both, and stop when their output differs (after
#                  porting a fix). func_id and xbe_parser are Python only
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
TRANSLATE_WITH="${TRANSLATOR:-rust}"
case "$TRANSLATE_WITH" in
    rust|python|compare) ;;
    *) echo "!! TRANSLATOR=$TRANSLATE_WITH: rust, python or compare" >&2; exit 1 ;;
esac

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
seeds $(file_hash "$ROOT/config/seed_functions.json")
recomp $TRANSLATE_WITH"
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
    echo "    SPLIT_FUNCTIONS, TRANSLATOR_ARGS, TRANSLATOR and regen.sh as $STAMP records. No regen needed;"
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

failed() {     # <what> <status> <log>
    echo "!! $1 failed (status $2) -- gen/ is now STALE" >&2
    tail -25 "$3" >&2
    exit "$2"
}

# The Rust programs first: a missing cargo or a build error stops here.
if [[ "$TRANSLATE_WITH" != python ]]; then
    CRATE="$RECOMP/tools/recomp_rs"
    if [[ ! -f "$CRATE/Cargo.toml" ]]; then
        echo "!! the toolkit at $RECOMP has no tools/recomp_rs; TRANSLATOR=python uses the Python" >&2
        exit 1
    fi
    if ! command -v cargo >/dev/null; then
        echo "!! cargo not found: install Rust (rustup), or TRANSLATOR=python uses the Python" >&2
        exit 1
    fi
    echo "==> building xbdisasm, xbabi_analysis and xbrecomp"
    (cd "$CRATE" && cargo build --release --quiet --bin xbdisasm --bin xbabi_analysis --bin xbrecomp) \
        > "$OUT/recomp_rs-build.log" 2>&1 || failed "building tools/recomp_rs" $? "$OUT/recomp_rs-build.log"
fi

# python_tool <tools package> <arguments>, rust_tool the same with its port.
python_tool() { local t="$1"; shift; (cd "$RECOMP" && "${PY[@]}" -m "tools.$t" "$XBE" "$@"); }
rust_tool() { local t="$1"; shift; (cd "$RECOMP" && "$CRATE/target/release/xb$t" "$XBE" "$@"); }

differ() {      # <what> <the Python's folder> <the files that differ>
    local what="$1" where="$2"
    shift 2
    (( $# )) || { echo "    the Rust and the Python wrote the same $what"; return 0; }
    echo "!! the Rust and the Python differ in the $what: $*" >&2
    echo "   the Python's is in $where" >&2
    exit 1
}

if [[ "${1:-}" == "--disasm" || ! -f "$OUT/disasm/functions.json" \
      || "$(head -n4 <<< "$OLD_STAMP")" != "$DISASM_FROM" || "$DISASM_FROM" == *uncommitted* ]]; then
    echo "==> xbe_parser"
    (cd "$RECOMP" && "${PY[@]}" -m tools.xbe_parser "$XBE" \
        --json "$OUT/analysis.json" --quiet) || exit 1

    echo "==> disasm ($TRANSLATE_WITH)"
    DISASM_ARGS=(--analysis-json "$OUT/analysis.json" "${SEEDS[@]}" -v)
    if [[ "$TRANSLATE_WITH" == compare ]]; then
        rm -rf "$OUT/disasm" "$OUT/disasm-python"       # no listing of an earlier run
        python_tool disasm "${DISASM_ARGS[@]}" -o "$OUT/disasm-python" > "$OUT/disasm-python.log" 2>&1 &
        py_pid=$!
        rust_tool disasm "${DISASM_ARGS[@]}" -o "$OUT/disasm" > "$OUT/disasm.log" 2>&1
        st=$?
        wait $py_pid
        py_st=$?
        [ $st -ne 0 ] && failed "disasm (Rust)" $st "$OUT/disasm.log"
        [ $py_st -ne 0 ] && failed "disasm (Python)" $py_st "$OUT/disasm-python.log"
        mapfile -t d < <(diff -rq -x .disasm_cache.json "$OUT/disasm-python" "$OUT/disasm")
        differ "disassembly" "$OUT/disasm-python" "${d[@]}"
    else
        "${TRANSLATE_WITH}_tool" disasm "${DISASM_ARGS[@]}" -o "$OUT/disasm" > "$OUT/disasm.log" 2>&1 \
            || failed disasm $? "$OUT/disasm.log"
    fi
    tr '\r' '\n' < "$OUT/disasm.log" | grep -E "Total functions|Reachable|Seeded" || true
fi

echo "==> func_id"
(cd "$RECOMP" && "${PY[@]}" -m tools.func_id "$XBE" \
    --functions "$OUT/disasm/functions.json" \
    --strings   "$OUT/disasm/strings.json" \
    --xrefs     "$OUT/disasm/xrefs.json" \
    -o "$OUT/func_id" | tail -1) || exit 1

echo "==> abi_analysis ($TRANSLATE_WITH)"
ABI_ARGS=(--functions "$OUT/disasm/functions.json"
    --identified "$OUT/func_id/identified_functions.json")
if [[ "$TRANSLATE_WITH" == compare ]]; then
    python_tool abi_analysis "${ABI_ARGS[@]}" --output-dir "$OUT/abi-python" | tail -1 || exit 1
    rust_tool abi_analysis "${ABI_ARGS[@]}" --output-dir "$OUT/abi" | tail -1 || exit 1
    mapfile -t d < <(diff -rq "$OUT/abi-python" "$OUT/abi")
    differ "ABI analysis" "$OUT/abi-python" "${d[@]}"
else
    "${TRANSLATE_WITH}_tool" abi_analysis "${ABI_ARGS[@]}" --output-dir "$OUT/abi" | tail -1 || exit 1
fi

RECOMP_ARGS=(--all --split 1000 --split-functions "$SPLIT" "${BACK_EDGE[@]}"
    --disasm-dir "$OUT/disasm" --func-id-dir "$OUT/func_id" --abi-dir "$OUT/abi"
    --exclude-manual "$ROOT/src/recomp/recomp_manual.c" "${EXTRA[@]}")
if [[ "$TRANSLATE_WITH" == compare ]]; then
    # The Python into a folder of its own, beside the Rust into gen/.
    echo "==> recomp (Rust and Python)"
    rm -rf "$OUT/recomp-python"
    mkdir -p "$OUT/recomp-python/gen"
    python_tool recomp "${RECOMP_ARGS[@]}" --gen-dir "$OUT/recomp-python/gen" -o "$OUT/recomp-python" \
        > "$OUT/recomp-python.log" 2>&1 &
    py_pid=$!
    rust_tool recomp "${RECOMP_ARGS[@]}" --gen-dir "$GEN" -o "$OUT/recomp" > "$OUT/recomp.log" 2>&1
    st=$?
    wait $py_pid
    py_st=$?
    [ $st -ne 0 ] && failed "recomp (Rust)" $st "$OUT/recomp.log"
    [ $py_st -ne 0 ] && failed "recomp (Python)" $py_st "$OUT/recomp-python.log"
    d=()
    for f in "$OUT/recomp-python/gen"/*; do
        cmp -s "$f" "$GEN/${f##*/}" || d+=("${f##*/}")
    done
    for f in "$GEN"/recomp_[0-9]*.c "$GEN"/recomp_stubs_unresolved.c; do
        [[ -f "$f" && ! -f "$OUT/recomp-python/gen/${f##*/}" ]] && d+=("${f##*/} (Rust only)")
    done
    differ "generated C" "$OUT/recomp-python/gen" "${d[@]}"
else
    echo "==> recomp ($TRANSLATE_WITH)"
    "${TRANSLATE_WITH}_tool" recomp "${RECOMP_ARGS[@]}" --gen-dir "$GEN" -o "$OUT/recomp" > "$OUT/recomp.log" 2>&1
    st=$?
    [ $st -ne 0 ] && failed recomp $st "$OUT/recomp.log"
fi
grep -aE "unresolved|functions \(|Complete|unimplemented, emitted|condition\(s\) LOST" "$OUT/recomp.log" || true

# A report only: a failure here leaves the generated C good.
echo "==> missing functions"
MISSING="$OUT/missing-functions.txt"
MISSING_ARGS=()
(( ${#SEEDS[@]} )) && MISSING_ARGS=(--seeds "${SEEDS[1]}")
if "${PY[@]}" -I "$(dirname "${BASH_SOURCE[0]}")/missing_functions.py" "$XBE" "$OUT/analysis.json" \
        "$OUT/disasm/functions.json" "$GEN/recomp_dispatch.c" "${MISSING_ARGS[@]}" --all > "$MISSING" 2>&1; then
    echo "    $(tail -1 "$MISSING"): $MISSING"
    grep -q '^0 callable' <(tail -1 "$MISSING") || \
        echo "    seed the clear ones: missing_functions.py ... --seeds config/seed_functions.json --write"
else
    echo "!! the check failed:" >&2
    tail -3 "$MISSING" >&2
fi
printf '%s\n' "$MADE_FROM" > "$STAMP"
effects || exit 1
echo "==> done. Now: python common/tools/build.py"

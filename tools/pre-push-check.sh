#!/bin/sh
# Git pre-push hook: refuse to push game data or anything generated from it.
#
# Install it in every repository you push (each game, xboxrecomp-common, the toolkit fork, the
# renderer):
#   printf '#!/bin/sh\nexec sh "<path to>/tools/pre-push-check.sh" "$@"\n' > .git/hooks/pre-push
#
# It checks every commit the push would add that no remote already has: each path the commit
# adds or changes, and each file's size. Refused: disc images, executables, game asset formats,
# generated C, the runtime folders (runs, saves, captures) and any file over 1 MB.
# Rust source directly in a src/bin/ (where Cargo keeps its programs) is not a bin/ path.
# SKIP_GAME_DATA_CHECK=1 bypasses it; only do that after reading what it refused.
#
# A file of your own that is over 1 MB (generated shader code, say) goes in the repository's
# allow list instead: .git/pre-push-allow, one path a line, exactly as the refusal printed it.
# The list lifts the size limit for those paths only, never the path and type rules, and is
# not part of any commit, so a push cannot add to it.

[ "$SKIP_GAME_DATA_CHECK" = 1 ] && exit 0

zero=0000000000000000000000000000000000000000
max=1048576
# game/ only at the top, where a project would keep its unpacked disc; a source folder of that
# name deeper down is code.
bad_path='(^|/)(gen|runs|saves|extracted|dumps|bin)/|^game/|\.(iso|xiso|xbe|xbx|exe|dll|pdb|bik|xmv|xwb|xsb|wma|wav|ogg|lin|utx|ukx|usx|uax|unr|u|bsp|umd|sav|xsv|bmp|png|jpg|dmp|img)$'
allow=$(git rev-parse --git-common-dir)/pre-push-allow
report=$(mktemp) || exit 1
trap 'rm -f "$report"' EXIT

while read -r local_ref local_sha remote_ref remote_sha; do
    [ "$local_sha" = "$zero" ] && continue          # deleting a branch
    if [ "$remote_sha" = "$zero" ]; then
        range="$local_sha --not --remotes"
    else
        range="$remote_sha..$local_sha"
    fi
    # A range git cannot list (the remote's commit was never fetched) refuses
    # the push rather than checking nothing.
    commits=$(git rev-list $range) || { echo "pre-push: cannot list the commits in $range (git fetch first)"; continue; }
    for c in $commits; do
        # paths this commit adds or changes, with their blobs; first parent only for merges
        git diff-tree -r --no-commit-id --root --diff-filter=AMCR -m --first-parent "$c" |
        while read -r _ _ _ blob _ path; do
            # src/bin/x.rs is judged as src/x.rs, so the folders above it still count
            if printf '%s\n' "$path" | sed -E 's#(^|/)src/bin/([^/]+\.rs)$#\1src/\2#' | grep -qiE "$bad_path"; then
                echo "pre-push: $(git log -1 --format=%h "$c") adds $path (blocked path or type)"
            fi
            size=$(git cat-file -s "$blob" 2>/dev/null || echo 0)
            if [ "$size" -gt "$max" ]; then
                if [ -f "$allow" ] && grep -qxF -- "$path" "$allow"; then
                    echo "pre-push: $path ($size bytes) is over 1 MB, allowed by $allow" >&2
                    continue
                fi
                echo "pre-push: $(git log -1 --format=%h "$c") adds $path ($size bytes, over 1 MB)"
            fi
        done
    done
done > "$report"

if [ -s "$report" ]; then
    cat "$report" >&2
    echo "pre-push: refused. Nothing derived from the game discs may leave this computer." >&2
    exit 1
fi
exit 0

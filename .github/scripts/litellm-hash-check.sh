#!/bin/sh
# Proves the plugin install changed no LiteLLM file (D1): sha256 of every file under the Python environment of the
# official image vs. the built litellm image, ignoring only the plugin's own package and dist-info and bytecode, and
# the one dependency swap of ops/litellm/Dockerfile: orjson may be gone, the pinned meteorjson files may be new
# (hash-pinned wheels). Every other added, changed or removed file fails.
# Usage: .github/scripts/litellm-hash-check.sh <official-image> <built-image>; exit 1 names every changed file.
set -eu
[ $# -eq 2 ] || { echo "usage: $0 <official-image> <built-image>" >&2; exit 2; }
sums() {
  docker run --rm --entrypoint sh "$1" -c 'cd /app/.venv/lib/python3*/site-packages && find . -type f \
    ! -path "./keyconnect_plugin/*" ! -path "./keyconnect_plugin-*.dist-info/*" ! -name "*.pyc" \
    -exec sha256sum {} + | sort -k2'
}
dir=$(mktemp -d); trap 'rm -rf "$dir"' EXIT
sums "$1" | grep -v -E ' \./(orjson|orjson-3\.13\.0\.dist-info)/' > "$dir/official"
sums "$2" | grep -v -E ' \./((_meteorjson_orjson|meteorjson|meteorjson-3\.13\.0\.dist-info|meteorjson_orjson-0\.1\.0\.dist-info|orjson-stubs)/|meteorjson_orjson_startup\.(pth|start)$)' > "$dir/built"
changed=$(awk 'NR == FNR { h[$2] = $1; next } ($2 in h) && h[$2] != $1 { print substr($2, 3) }' "$dir/official" "$dir/built")
missing=$(awk 'NR == FNR { h[$2] = 1; next } !($2 in h) { print substr($2, 3) }' "$dir/built" "$dir/official")
added=$(awk 'NR == FNR { h[$2] = 1; next } !($2 in h) { print substr($2, 3) }' "$dir/official" "$dir/built")
if [ -n "$changed$missing$added" ]; then
  [ -n "$added" ] && echo "$added" | sed 's/^/added: /'
  [ -n "$changed" ] && echo "$changed" | sed 's/^/changed: /'
  [ -n "$missing" ] && echo "$missing" | sed 's/^/removed: /'
  echo "litellm hash check FAILED: the plugin install changed LiteLLM's environment" >&2
  exit 1
fi
echo "litellm hash check: $(wc -l < "$dir/official" | tr -d ' ') files unchanged"

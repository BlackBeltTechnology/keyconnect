#!/bin/sh
# Prints the component map from the code, one line per file: exported components and helpers. Never stale, nothing to maintain.
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)" || exit 1
for f in server/web/src/components/*.js server/web/src/plugin/kit.js server/web/src/plugin/ui/*.jsx mockups/admin-surfaces/js/components/ui.js; do
  names=$({ sed -nE 's/^export (default )?(async )?(function|const|class) ([A-Za-z0-9_]+).*/\4/p' "$f"
    tr '\n' ' ' <"$f" | grep -oE 'export \{[^}]*\}' | sed -E 's/export \{//; s/\}//; s/[A-Za-z0-9_]+ as //g' | tr ',' '\n'; } | tr -s ' \n' ' ')
  [ -n "$(echo "$names" | tr -d ' ')" ] && echo "$f: $names"
done
exit 0

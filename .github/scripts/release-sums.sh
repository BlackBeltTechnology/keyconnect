#!/bin/sh
# SHA256SUMS over every release file in <dist> (installers, update files, server bundle and image sets; not the
# .sig/.asc signatures), then the file-set check for <stage> (none | bundle | all; see check_release_set.py).
# Usage: release-sums.sh <dist> <version> <stage>
set -eu
dist=$1 version=$2 stage=$3
(cd "$dist" && find . -maxdepth 1 -type f \( -name 'KeyConnect-*' -o -name 'keyconnect_*' -o -name 'keyconnect-server-*' \) \
  ! -name '*.sig' ! -name '*.asc' | sed 's|^\./||' | LC_ALL=C sort | xargs sha256sum -- > SHA256SUMS)
gpg=""; [ -f "$dist/keyconnect-gpg.asc" ] || gpg=--no-gpg
python3 "$(dirname "$0")/check_release_set.py" "$dist" "$version" $gpg --server "$stage"

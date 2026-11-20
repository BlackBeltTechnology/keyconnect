#!/bin/sh
# Detached GPG signatures (<file>.asc) plus <dist>/keyconnect-gpg.asc and <dist>/gpg-fingerprint.txt, with
# GPG_PRIVATE_KEY / GPG_PASSPHRASE of the `release` environment. No key: a warning, nothing signed, exit 0 (the set
# check then runs with --no-gpg). Usage: gpg-sign.sh <dist> <file>...
set -eu
dist=$1; shift
if [ -z "${GPG_PRIVATE_KEY:-}" ]; then
  echo "::warning::no GPG_PRIVATE_KEY: $* ship without detached signatures"; exit 0
fi
echo "$GPG_PRIVATE_KEY" | gpg --batch --import
fpr=$(gpg --batch --with-colons --list-secret-keys | awk -F: '$1 == "fpr" { print $10; exit }')
for f in "$@"; do
  gpg --batch --yes --pinentry-mode loopback --passphrase "$GPG_PASSPHRASE" --armor --detach-sign --local-user "$fpr" -o "$f.asc" "$f"
done
gpg --batch --armor --export "$fpr" > "$dist/keyconnect-gpg.asc"
echo "$fpr" | sed 's/.\{4\}/& /g; s/ $//' > "$dist/gpg-fingerprint.txt"

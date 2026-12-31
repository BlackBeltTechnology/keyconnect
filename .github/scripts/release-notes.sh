#!/bin/sh
# Release notes for <tag> (release workflow): the CHANGELOG section of the version ($VERSION, else the tag), rollback guidance from rollback_notes.py (LiteLLM Prisma migrations of
# the previous vs. new pinned digest, Postgres and Keycloak majors) and every merged `provider-outage` pull request
# since the previous tag (live conformance was red). Usage: release-notes.sh <tag>   (needs docker, git, gh)
set -eu
tag=$1
prev=$(git describe --tags --abbrev=0 "$tag^" 2> /dev/null || true)
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
arg() { git show "$1:$2" | sed -n "s/^ARG $3=//p"; }
# the Postgres image: the postgres module (modular-server-deployment); releases before it pinned it in ops/compose.yaml
pg() { { git show "$1:docs/deploy/examples/_shared/modules/postgres/compose.yaml" 2> /dev/null || git show "$1:ops/compose.yaml"; } \
  | sed -n 's/.*image: postgres:\([0-9]*\).*/\1/p' | head -1; }
kc() { docker run --rm --entrypoint /opt/keycloak/bin/kc.sh "$(arg "$1" ops/keycloak/Dockerfile KEYCLOAK_IMAGE)" --version \
  | sed -n 's/^Keycloak \([0-9.]*\).*/\1/p'; }
migrations() {  # <ref> <dir>
  img=$(arg "$1" ops/litellm/Dockerfile LITELLM_IMAGE)
  id=$(docker create "$img")
  src=$(docker run --rm --entrypoint sh "$img" -c 'find / -type d -path "*litellm_proxy_extras/migrations" 2>/dev/null | head -1')
  mkdir -p "$2"; [ -z "$src" ] || docker cp "$id:$src/." "$2"
  docker rm "$id" > /dev/null
}
echo "## KeyConnect $tag"
echo
python3 "$(dirname "$0")/changelog_section.py" "${VERSION:-${tag#v}}"
echo
if [ -z "$prev" ]; then
  echo "First release."
else
  migrations "$prev" "$work/old"; migrations "$tag" "$work/new"
  python3 "$(dirname "$0")/rollback_notes.py" --old-migrations "$work/old" --new-migrations "$work/new" \
    --old-postgres "$(pg "$prev")" --new-postgres "$(pg "$tag")" --old-keycloak "$(kc "$prev")" --new-keycloak "$(kc "$tag")" --previous "${prev#v}"
  since=$(git log -1 --format=%cI "$prev")
  outage=$(gh pr list --state merged --label provider-outage --search "merged:>=$since" --json number,title \
    --jq '.[] | "- #\(.number) \(.title)"')
  if [ -n "$outage" ]; then
    echo
    echo "### Merged with the \`provider-outage\` label (live conformance not green)"
    echo "$outage"
  fi
fi

#!/bin/sh
# List the Docker containers tests started (label com.keyconnect.test=1) and whether their owner process lives.
# Usage: ops/test-containers.sh            list (exit 1 if any exist)
#        ops/test-containers.sh --clean    remove those whose owner is gone (a dead or aborted run)
#        ops/test-containers.sh --clean --all   remove all of them, even of a run still going
# --clean also runs ops/docker-clean.sh (unused slot images, build cache, dangling images, anonymous volumes).
# Compose stacks (ops/test-stack.sh) are not labelled; they are listed for information only.
set -eu
clean=0 all=0
for a in "$@"; do
  case $a in --clean) clean=1 ;; --all) all=1 ;; *) echo "unknown argument: $a" >&2; exit 2 ;; esac
done
host=$(hostname)
ids=$(docker ps -aq --filter label=com.keyconnect.test=1)
if [ -z "$ids" ]; then
  echo "no labelled test containers"
else
  printf '%-14s %-44s %-10s %-8s %s\n' ID NAME STATE OWNER ALIVE
  for id in $ids; do
    set -- $(docker inspect -f '{{.Name}} {{.State.Status}} {{index .Config.Labels "com.keyconnect.test.pid"}} {{index .Config.Labels "com.keyconnect.test.host"}}' "$id")
    name=${1#/} state=$2 pid=${3:-?} owner_host=${4:-?}
    alive=no
    if [ "$owner_host" != "$host" ]; then alive=other-host
    elif ps -p "$pid" >/dev/null 2>&1; then alive=yes; fi
    printf '%-14s %-44s %-10s %-8s %s\n' "$id" "$name" "$state" "$pid" "$alive"
    if [ "$clean" = 1 ] && { [ "$all" = 1 ] || [ "$alive" = no ]; }; then
      docker rm -f "$id" >/dev/null && echo "  removed $id"
    fi
  done
fi
stacks=$(docker compose ls -q 2>/dev/null | grep '^keyconnect' || true)
[ -n "$stacks" ] && echo "compose stacks (not touched): $(echo $stacks)"
[ "$clean" = 1 ] && { "$(dirname "$0")/docker-clean.sh"; exit 0; }
[ -z "$ids" ]

#!/usr/bin/env bash
# Synthetic retrieval smoke test over public fixtures; not the private quality suite.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT

export HOME="$T/home"
MEM="$HOME/memory"
export MEMORY_ROOT="$MEM"
CORPUS="$T/corpus"
mkdir -p "$MEM/etc/recoll" "$MEM/index" "$MEM/bin" "$CORPUS"
cp -a "$ROOT/bin/memory" "$MEM/bin/memory"
cp -a "$ROOT/memory" "$MEM/memory"
cp -a "$ROOT/tests/fixtures/proj/." "$CORPUS/"
cat > "$MEM/etc/recoll/recoll.conf" <<EOF
topdirs = $CORPUS
dbdir = $MEM/index/recoll
skippedNames+ = .env* *.pem *.key id_rsa* credentials* *.lock
EOF
chmod 700 "$MEM" "$MEM/etc/recoll"

"$MEM/bin/memory" index >/dev/null 2>&1

total=0
r1=0
r5=0
while IFS=$'\t' read -r id query gold; do
  [ "$id" = id ] && continue
  total=$((total + 1))
  out=$("$MEM/bin/memory" find --paths --limit 5 "$query" 2>/dev/null || true)
  rank=$(printf '%s\n' "$out" | grep -nxF "$CORPUS/$gold" | cut -d: -f1 | head -n1)
  [ "$rank" = 1 ] && r1=$((r1 + 1))
  [ -n "$rank" ] && r5=$((r5 + 1))
  printf '%s\t%s\n' "$id" "${rank:-miss}"
done < "$ROOT/tests/public-probes.tsv"

printf 'public smoke: r@1 %d/%d, r@5 %d/%d\n' "$r1" "$total" "$r5" "$total"
[ "$r5" -eq "$total" ]

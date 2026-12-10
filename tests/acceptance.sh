#!/usr/bin/env bash
# Acceptance oracle for SPEC.md v1.7.
# Runs against a temporary HOME and fixture corpus; never touches ~/memory.
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
BIN="$ROOT/bin/memory"
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export HOME="$T/home"
MEM="$HOME/memory"
export MEMORY_ROOT="$MEM"
CORPUS="$T/corpus"
mkdir -p "$MEM/etc/recoll" "$MEM/index" "$CORPUS"
cp -a "$ROOT/tests/fixtures/proj/." "$CORPUS/"
CONF="$MEM/etc/recoll/recoll.conf"
cat > "$CONF" <<EOF
topdirs = $CORPUS
dbdir = $MEM/index/recoll
skippedNames+ = .git node_modules .env* *.pem *.key id_rsa* credentials* *.lock .netrc
EOF
chmod 700 "$MEM" "$MEM/etc/recoll" 2>/dev/null || true

if [ ! -x "$BIN" ]; then
  printf 'FAIL precondition: %s missing or not executable\n\n0 passed, 1 failed\n' "$BIN"
  exit 1
fi

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf 'ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf 'FAIL %s: %s\n' "$1" "${2:-}"; }
chk() { if [ "$2" -eq 0 ]; then ok "$1"; else bad "$1" "${3:-}"; fi; }

# R2: version and help
out=$("$BIN" --version 2>/dev/null); rc=$?
chk "R2 version" "$([ "$rc" -eq 0 ] && [ "$out" = 'memory 1.0.0' ]; echo $?)" "got '$out' rc=$rc"
out=$("$BIN" --help 2>/dev/null); rc=$?
for c in index find sessions brief log doctor; do
  printf '%s\n' "$out" | grep -Eq "^  $c( |$)" || { rc=1; break; }
done
chk "R2 help lists commands" "$rc" "help output incomplete"

# R1/R3: index and doctor
out=$("$BIN" index 2>&1); rc=$?
chk "R3 index" "$([ "$rc" -eq 0 ] && [ -z "$out" ]; echo $?)" "exit=$rc out='$out'"
out=$("$BIN" doctor 2>&1); rc=$?
printf '%s\n' "$out" | grep -qv '^ok:' && rc=1
chk "R1 doctor" "$rc" "$out"

# R4: find output shape
paths=$("$BIN" find --paths --limit 5 talajmechanika 2>/dev/null)
count=$(printf '%s\n' "$paths" | sed '/^$/d' | wc -l)
badpath=0
while IFS= read -r p; do [ -z "$p" ] || [ -f "$p" ] || badpath=1; done <<< "$paths"
titles=0; printf '%s\n' "$paths" | grep -q '#' && titles=1
chk "R4 find paths" "$([ "$count" -ge 2 ] && [ "$badpath" -eq 0 ] && [ "$titles" -eq 0 ]; echo $?)" "count=$count badpath=$badpath titles=$titles"
one=$("$BIN" find --paths --limit 1 talajmechanika 2>/dev/null)
chk "R4 limit" "$([ "$(printf '%s\n' "$one" | sed '/^$/d' | wc -l)" -eq 1 ]; echo $?)"
snip=$("$BIN" find --limit 1 talajmechanika 2>/dev/null)
chk "R4 default snippets" "$(printf '%s\n' "$snip" | grep -Eq '^/.*:[0-9]+:'; echo $?)" "snip='$snip'"
body=$("$BIN" find "numeric tag marker" 2>/dev/null)
chk "R4 snippet line choice" "$(printf '%s\n' "$body" | grep -q 'numeric-tag-marker body'; echo $?)" "out='$body'"
out=$("$BIN" find "What is the alpha needle content?" 2>/dev/null)
chk "R4 natural query" "$(printf '%s\n' "$out" | grep -q 'alpha.md'; echo $?)" "out='$out'"
out=$("$BIN" find numeric-tag-marker 2>/dev/null)
chk "R4 numeric tags" "$(printf '%s\n' "$out" | grep -q 'numeric.md'; echo $?)" "out='$out'"
out=$("$BIN" find "spaced path" 2>/dev/null)
chk "R4 spaced path" "$(printf '%s\n' "$out" | grep -q 'space name.md'; echo $?)" "out='$out'"
out=$("$BIN" find bad-yaml-marker 2>/dev/null)
chk "R4 malformed frontmatter" "$(printf '%s\n' "$out" | grep -q 'badyaml.md'; echo $?)" "out='$out'"

# R5: find exits
out=$("$BIN" find zzzz-no-such-token 2>/dev/null); rc=$?
chk "R5 no hits" "$([ "$rc" -eq 0 ] && [ -z "$out" ]; echo $?)" "rc=$rc out=$out"
"$BIN" find --limit 0 x >/dev/null 2>&1; chk "R5 invalid limit" "$([ $? -eq 2 ]; echo $?)"
moved=0
if [ -d "$MEM/index/recoll" ]; then mv "$MEM/index/recoll" "$T/db"; moved=1; fi
"$BIN" find x 2>"$T/err" >/dev/null; rc=$?
grep -qx "memory: index missing; run 'memory index'" "$T/err"; msg=$?
chk "R5 missing index" "$([ "$rc" -eq 3 ] && [ "$msg" -eq 0 ]; echo $?)" "rc=$rc stderr=$(cat "$T/err")"
[ "$moved" -eq 1 ] && mv "$T/db" "$MEM/index/recoll"
"$BIN" find "" >/dev/null 2>&1; chk "find empty query" "$([ $? -eq 2 ]; echo $?)"
"$BIN" find "   " >/dev/null 2>&1; chk "find blank query" "$([ $? -eq 2 ]; echo $?)"
"$BIN" sessions "" >/dev/null 2>&1; chk "sessions empty query" "$([ $? -eq 2 ]; echo $?)"
"$BIN" sessions "   " >/dev/null 2>&1; chk "sessions blank query" "$([ $? -eq 2 ]; echo $?)"
moved2=0
if [ -d "$MEM/index/recoll" ]; then mv "$MEM/index/recoll" "$T/db2"; moved2=1; fi
mkdir -p "$MEM/index/recoll"; : > "$MEM/index/recoll/junk"
"$BIN" find x 2>/dev/null >/dev/null; chk "R5 stale index" "$([ $? -eq 3 ]; echo $?)"
rm -rf "$MEM/index/recoll"
[ "$moved2" -eq 1 ] && mv "$T/db2" "$MEM/index/recoll"

# R6/R19: brief shape and degradation
"$BIN" log "alpha kickoff decision" >/dev/null 2>&1
"$BIN" index >/dev/null 2>&1
brief=$("$BIN" brief alpha 2>/dev/null); rc=$?
bytes=$(printf '%s\n' "$brief" | wc -c)
shape=0
for h in '# Brief: alpha' '## Recent' '## Docs'; do
  printf '%s\n' "$brief" | grep -qxF "$h" || shape=1
done
printf '%s\n' "$brief" | grep -qF 'alpha.md' || shape=1
printf '%s\n' "$brief" | grep -qF 'alpha kickoff decision' || shape=1
order=$(printf '%s\n' "$brief" | grep '^## ' | tr '\n' '|')
case "$order" in
  '## Recent|## Docs|## Sessions|'|'## Recent|## Docs|') ;;
  *) shape=1 ;;
esac
chk "R6 brief" "$([ "$rc" -eq 0 ] && [ "$bytes" -le 6000 ] && [ "$shape" -eq 0 ]; echo $?)" "rc=$rc bytes=$bytes order='$order'"
for i in 1 2 3; do "$BIN" log "long-$i $(printf 'x%.0s' $(seq 1 400))" >/dev/null; done
small=$("$BIN" brief long --max-bytes 1000 2>/dev/null); rc=$?
sbytes=$(printf '%s\n' "$small" | wc -c)
last=$(printf '%s\n' "$small" | grep -v '^$' | tail -n1)
printf '%s\n' "$small" | iconv -f UTF-8 -t UTF-8 >/dev/null 2>&1; utf=$?
chk "R6 brief truncation" "$([ "$rc" -eq 0 ] && [ "$sbytes" -le 1000 ] && [ "$last" = '[truncated]' ] && [ "$utf" -eq 0 ]; echo $?)" "rc=$rc bytes=$sbytes last='$last' utf=$utf"

moved=0
if [ -d "$MEM/index/recoll" ]; then mv "$MEM/index/recoll" "$T/db"; moved=1; fi
brief=$("$BIN" brief alpha 2>/dev/null); rc=$?
has_docs=$(printf '%s\n' "$brief" | grep -qx '## Docs'; echo $?)
has_none=$(printf '%s\n' "$brief" | grep -qF '(none)'; echo $?)
chk "R19 brief degradation" "$([ "$rc" -eq 0 ] && [ "$has_docs" -eq 1 ] && [ "$has_none" -eq 1 ]; echo $?)" "rc=$rc has_docs=$has_docs has_none=$has_none"
[ "$moved" -eq 1 ] && mv "$T/db" "$MEM/index/recoll"

# R7: log append
: > "$T/log.before"
[ -f "$MEM/log.md" ] && cp "$MEM/log.md" "$T/log.before"
before=$(wc -c < "$T/log.before")
out=$("$BIN" log "hello world" 2>/dev/null); rc=$?
last=$(tail -n 1 "$MEM/log.md")
printf '%s\n' "$last" | grep -Eq '^- [0-9]{4}-[0-9]{2}-[0-9]{2}: hello world$'; dateok=$?
head -c "$before" "$MEM/log.md" > "$T/prefix"
cmp -s "$T/log.before" "$T/prefix"; same=$?
[ "$out" = "$last" ] || same=1
chk "R7 log append" "$([ "$rc" -eq 0 ] && [ "$dateok" -eq 0 ] && [ "$same" -eq 0 ]; echo $?)" "rc=$rc last='$last' stdout='$out'"
nbefore=$(wc -l < "$MEM/log.md")
"$BIN" log $'line1\nline2' >/dev/null 2>&1
nafter=$(wc -l < "$MEM/log.md")
chk "R7 newline collapse" "$([ $((nafter-nbefore)) -eq 1 ] && tail -n1 "$MEM/log.md" | grep -q 'line1 line2'; echo $?)"
"$BIN" log '   ' >/dev/null 2>&1; chk "R7 empty" "$([ $? -eq 2 ]; echo $?)"

out=$("$BIN" brief no-such-project 2>/dev/null); rc=$?
printf '%s\n' "$out" | grep -q '^# Brief: no-such-project$'; head=$?
chk "brief unknown project" "$([ "$rc" -eq 0 ] && [ "$head" -eq 0 ]; echo $?)" "rc=$rc"

# R14: permissions
pm="$(stat -c '%a' "$MEM/index/recoll" 2>/dev/null) $(stat -c '%a' "$MEM/log.md" 2>/dev/null)"
chk "R14 permissions" "$([ "$pm" = '700 600' ]; echo $?)" "got '$pm'"
pmc=$(stat -c '%a' "$MEM/etc/recoll" 2>/dev/null)
chk "R14 config mode" "$([ "$pmc" = 700 ]; echo $?)" "got '$pmc'"
rm -rf "$MEM/index"
"$BIN" index >/dev/null 2>&1
pmi=$(stat -c '%a' "$MEM/index" 2>/dev/null); pmd=$(stat -c '%a' "$MEM/index/recoll" 2>/dev/null)
chk "R14 index recreate" "$([ "$pmi" = 700 ] && [ "$pmd" = 700 ]; echo $?)" "got '$pmi/$pmd'"
chmod 755 "$MEM"
"$BIN" index >/dev/null 2>&1
pmr=$(stat -c '%a' "$MEM" 2>/dev/null)
chk "R14 root mode repair" "$([ "$pmr" = 700 ]; echo $?)" "got '$pmr'"

# R10: freshness
printf '# Fresh\n\nfreshness-marker-r7\n' > "$CORPUS/fresh.md"
"$BIN" index >/dev/null 2>&1
out=$("$BIN" find freshness-marker-r7 2>/dev/null)
chk "R10 freshness" "$(printf '%s\n' "$out" | grep -q 'fresh.md'; echo $?)" "out='$out'"
rm -f "$CORPUS/fresh.md"

# R9: rebuild
before_paths=$("$BIN" find talajmechanika 2>/dev/null)
rm -rf "$MEM/index/recoll"
"$BIN" index --rebuild >/dev/null 2>&1; rc=$?
after_paths=$("$BIN" find talajmechanika 2>/dev/null)
chk "R9 rebuild" "$([ "$rc" -eq 0 ] && [ "$before_paths" = "$after_paths" ]; echo $?)" "rc=$rc"

# R13: secret exclusion
out=$("$BIN" find ZzSecretMarkerQq 2>/dev/null); rc=$?
chk "R13 secret" "$([ "$rc" -eq 0 ] && [ -z "$out" ]; echo $?)" "out='$out'"

# R18: determinism
a=$("$BIN" find needle 2>/dev/null); b=$("$BIN" find needle 2>/dev/null)
chk "R18 determinism" "$([ "$a" = "$b" ]; echo $?)"

# sessions: absent store, then one fake session
out=$("$BIN" sessions needle 2>/dev/null); rc=$?
"$BIN" sessions needle > "$T/sessions.empty" 2>/dev/null
chk "sessions absent" "$([ "$rc" -eq 0 ] && [ -z "$out" ] && [ ! -s "$T/sessions.empty" ]; echo $?)" "rc=$rc bytes=$(wc -c < "$T/sessions.empty")"
mkdir -p "$HOME/.kimi-code/sessions/wd_z/ses_z" "$HOME/.kimi-code/sessions/wd_a/ses_a"
for i in 1 2 3 4 5; do printf '{"text":"needle session text z %s"}\n' "$i"; done > "$HOME/.kimi-code/sessions/wd_z/ses_z/wire.jsonl"
printf '{"text":"needle session text a"}\n' > "$HOME/.kimi-code/sessions/wd_a/ses_a/wire.jsonl"
out=$("$BIN" sessions --limit 2 needle 2>/dev/null); rc=$?
line=$(printf '%s\n' "$out" | head -n1)
spath=${line%%$'\t'*}; ssnip=${line#*$'\t'}
first=$(printf '%s\n' "$out" | head -n1 | cut -f1)
second=$(printf '%s\n' "$out" | sed -n '2p' | cut -f1)
case "$first" in *wd_z*) ranked=0;; *) ranked=1;; esac
case "$second" in *wd_a*) ;; *) ranked=1;; esac
sfmt=0
[ "$line" != "$spath" ] || sfmt=1
[ -f "$spath" ] || sfmt=1
[ "$(printf '%s' "$ssnip" | wc -c)" -le 300 ] || sfmt=1
chk "sessions hit" "$([ "$rc" -eq 0 ] && printf '%s' "$out" | grep -q 'needle session text' && [ "$sfmt" -eq 0 ] && [ "$ranked" -eq 0 ]; echo $?)" "out='$out' path='$spath' ranked=$ranked"
printf '{"text":"change-marker"}\n' > "$HOME/.kimi-code/sessions/wd_z/ses_z/changes.jsonl"
out=$("$BIN" sessions change-marker 2>/dev/null)
chk "sessions changes.jsonl" "$([ -z "$out" ]; echo $?)" "out='$out'"
mkdir -p "$HOME/.kimi-code/sessions/wd_u/ses_u"
long=$(printf 'a%.0s' {1..287})
printf '{"text":"utf8-marker %s ő"}\n' "$long" > "$HOME/.kimi-code/sessions/wd_u/ses_u/wire.jsonl"
out=$("$BIN" sessions --limit 1 utf8-marker 2>/dev/null)
printf '%s' "$out" | iconv -f UTF-8 -t UTF-8 >/dev/null 2>&1; utf=$?
chk "sessions utf8 snippet" "$([ "$utf" -eq 0 ] && printf '%s' "$out" | grep -q 'utf8-marker'; echo $?)" "utf=$utf"
"$BIN" sessions --limit 0 x >/dev/null 2>&1; chk "sessions limit" "$([ $? -eq 2 ]; echo $?)"
mkdir -p "$HOME/.jcode/sessions"
printf '{"id":"session_test_1_hash","title":"jcode-marker"}\n{"title":"jcode-marker"}\n' > "$HOME/.jcode/sessions/session_test_1_hash.json"
printf '{"meta":{"title":"jcode-marker"}}\n' > "$HOME/.jcode/sessions/session_test_1_hash.journal.jsonl"
printf 'jcode-marker\n' > "$HOME/.jcode/sessions/session_test_1_hash.bak"
out=$("$BIN" sessions --limit 5 jcode-marker 2>/dev/null); rc=$?
jcount=$(printf '%s\n' "$out" | sed '/^$/d' | wc -l)
printf '%s\n' "$out" | grep -q 'journal.jsonl'; jpath=$?
printf '%s\n' "$out" | grep -q '\.bak'; jbak=$?
chk "sessions jcode dedupe" "$([ "$rc" -eq 0 ] && [ "$jcount" -eq 1 ] && [ "$jpath" -eq 0 ] && [ "$jbak" -eq 1 ]; echo $?)" "count=$jcount out='$out'"

# R12: source immutability
find "$CORPUS" -type f -print0 | sort -z | xargs -0 sha256sum > "$T/hash.before"
find "$HOME/.kimi-code/sessions" -type f -print0 | sort -z | xargs -0 sha256sum >> "$T/hash.before"
find "$HOME/.jcode/sessions" -type f -print0 | sort -z | xargs -0 sha256sum >> "$T/hash.before"
"$BIN" find needle >/dev/null 2>&1
"$BIN" brief alpha >/dev/null 2>&1
"$BIN" sessions needle >/dev/null 2>&1
find "$CORPUS" -type f -print0 | sort -z | xargs -0 sha256sum > "$T/hash.after"
find "$HOME/.kimi-code/sessions" -type f -print0 | sort -z | xargs -0 sha256sum >> "$T/hash.after"
find "$HOME/.jcode/sessions" -type f -print0 | sort -z | xargs -0 sha256sum >> "$T/hash.after"
cmp -s "$T/hash.before" "$T/hash.after"
chk "R12 immutability" "$?"

# R11: static no-network check
if rg -n '\b(curl|wget|nc|ssh)\b|https?://' "$BIN" >/dev/null 2>&1; then
  bad "R11 no network" "forbidden token in bin/memory"
else ok "R11 no network"; fi

# index with missing config
mv "$CONF" "$T/recoll.conf"
"$BIN" index >/dev/null 2>&1; chk "index missing config" "$([ $? -eq 4 ]; echo $?)"
mv "$T/recoll.conf" "$CONF"

# doctor rejects a config with no topdirs
cp "$CONF" "$T/conf.good"
printf 'dbdir = %s\nskippedNames = .env*\n' "$MEM/index/recoll" > "$CONF"
"$BIN" doctor >/dev/null 2>&1; chk "doctor empty topdirs" "$([ $? -eq 1 ]; echo $?)"
mv "$T/conf.good" "$CONF"
mv "$CONF" "$T/conf.missing"
"$BIN" doctor >/dev/null 2>&1; chk "doctor missing config" "$([ $? -eq 1 ]; echo $?)"
mv "$T/conf.missing" "$CONF"

printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]

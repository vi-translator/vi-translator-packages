#!/bin/bash
# Red-team dry run of the games repo's release path, and the root rotation drill (plan L37; design T28,
# T92, T93, 8.2 "rotation"). The shared set-up (mocked gh, local bare repos, the 127.0.0.1 blob host,
# workflow steps run as GitHub runs them) is lib.sh; see its header. Nothing leaves this machine.
#
# Keys: this run holds its own TEST root ceremony (`vtpkg root init` / `ci-key gen` / `root sign` with a
# TEST passphrase, in $W/ceremony), so it can rotate: root v1 lists TEST-drill-cat-1 / -ts-1, root v2
# rotates both CI keys, root v3 also rotates the ROOT key (co-signed by the old one). None of these keys
# is real; the real ceremony is the owner's (B2).
#
# Part A, hostile PRs and pushes (each must fail safely):
#  A1 a push to staging after the owner's ticks (only unflagged lines changed): release-check and
#     publish refuse the old body until release-pr writes a new summary (T93);
#  A2 a flagged file changed after the ticks, an extra ticked item, a non-owner edit: refused (T93);
#  A3 the owner's merge with release-check passed only on an older head: publish refuses;
#  A4 a contributor PR editing check.yml / publish.yml and adding a workflow to read the catalog and
#     timestamp secrets: check.yml refuses the paths and the base's workflow lint refuses each change;
#     run as GitHub would (ghsim.py: secrets only where the audited environment policy admits the ref),
#     the PR ref and a pushed branch get no secret; with an unsafe policy ("protected branches") a push
#     to staging would, and settings_audit.py reports that policy (T92);
#  A5 a workflow change that reached staging is a flagged item with its full diff (T92);
#  A6 a PR adding an archive, a symlink out of the tree or an 8.3 alias name: refused (T28).
# Part B, the rotation drill: release 1 under root v1; then root v2 (new CATALOG and TIMESTAMP keys)
#  through the owner's PR, the environment secrets swapped, release 2; root v3 (new ROOT key too),
#  release 3. The real core client (`catalog_client`, sync2 + catalog::Client, the same binary and pin
#  throughout: no app update) follows each root; a fresh install walks the chain from v1; indexes
#  signed with the rotated-out keys, or a rollback to root v1, are refused; a root signed by the old
#  ROOT key after its rotation is refused.
#
# Needs what lib.sh needs, plus:
#   HOLLOWKEEP  the core's schema example package
#   CLIENT      the core's `catalog_client` example (catalog_client.exe)
# Optional: PORT_PAGES (default 18671, the served /v2).
set -euo pipefail
: "${HOLLOWKEEP:?}" "${CLIENT:?}"
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"
PP=${PORT_PAGES:-18671}
if python -c "import socket,sys; s=socket.socket(); sys.exit(0 if s.connect_ex(('127.0.0.1', $PP)) == 0 else 1)"; then
  fail "port $PP is already in use; set PORT_PAGES"
fi
GOOD_SETTINGS=$REPO_SRC/tools/ci/tests/settings-good

# ============================================================== the TEST root ceremony (root v1)
C=$W/ceremony; mkdir -p "$C"
export VTPKG_PASSPHRASE=TEST-drill-passphrase-1
"$VTPKG" root init --out "$(mp "$C/root1.key")" > "$C/root1.out"
for k in cat-1 ts-1 cat-2 ts-2 cat-3 ts-3; do
  role=catalog; case $k in ts-*) role=timestamp ;; esac
  "$VTPKG" ci-key gen --role $role --keyid "TEST-drill-$k" --out "$(mp "$C")" > /dev/null
done
"$VTPKG" root sign --key "$(mp "$C/root1.key")" --keyid TEST-drill-root-1 --out "$(mp "$C")" --v 1 --expires 2029-12-31T00:00:00Z \
  --catalog "TEST-drill-cat-1=$(mp "$C/TEST-drill-cat-1.pub")" --timestamp "TEST-drill-ts-1=$(mp "$C/TEST-drill-ts-1.pub")" > /dev/null
PIN=$(sed -n 's/^fingerprint //p' "$C/root1.out")
"$VTPKG" verify root --pin "$PIN" "$(mp "$C/root/1.json")" > /dev/null
CATALOG_KEY_V=$(cat "$C/TEST-drill-cat-1.key"); TIMESTAMP_KEY_V=$(cat "$C/TEST-drill-ts-1.key")
pass "TEST ceremony: root v1 (TEST-drill-root-1) lists TEST-drill-cat-1 / TEST-drill-ts-1; pin $PIN"

# ============================================================== the repo on "GitHub" (as dryrun.sh)
cd "$W/src"
git init -q -b main
commit "$OWNER" "Scaffold"
git remote add origin "https://github.com/$GAMES.git"
git push -q origin main main:staging
git checkout -q -b owner-setup
VSHA=$(sha256sum "$VTPKG" | cut -d' ' -f1)
VER=$("$VTPKG" --version | awk '{print $2}')
sed -i "s/^version=.*/version=$VER/; s/^sha256=.*/sha256=$VSHA/; s/^sha256_windows=.*/sha256_windows=$VSHA/" tools/vtpkg.lock
sed -i "s#^url=.*#url=https://github.com/vi-translator/vi-translator-packages/releases/download/vtpkg-v$VER/vtpkg-x86_64-linux#" tools/vtpkg.lock
sed -i "s#^url_windows=.*#url_windows=https://github.com/vi-translator/vi-translator-packages/releases/download/vtpkg-v$VER/vtpkg-x86_64-windows.exe#" tools/vtpkg.lock
cp "$C/root/1.json" "$C/root/1.json.sig" catalog/root/
jq --arg fp "$PIN" --arg up "http://127.0.0.1:$PB/v2/blob/" '
  .root_fingerprint = $fp | .blobs.upload_url = $up
  | .index.games = {"g1": {"name": {"en": "Game One"}, "packages": false}, "hollowkeep": {"name": {"en": "Hollowkeep"}}}' \
  catalog/owner-state.json > t && mv t catalog/owner-state.json
jq '.namespaces = {"c.alice": {"github_user_id": 55, "display_name": "alice", "maintainers": [55], "credits_opt_in": false}}' community/publishers.json > t && mv t community/publishers.json
jq --argjson r "$REVIEWER" '.reviewers = [{"github_user_id": $r, "langs": ["aa"]}]' community/reviewers.json > t && mv t community/reviewers.json
mkdir -p "$W/mig/v1/packs/g1" "$W/mig/db"
for i in $(seq 0 29); do echo "line number $i"; done | LC_ALL=C sort > "$W/mig/keys"
while read -r k; do printf '{"en":"%s","ar":"T %s","source":"reviewed"}\n' "$k" "$k"; done < "$W/mig/keys" > "$W/mig/v1/packs/g1/aa.jsonl"
while read -r k; do printf '{"en":"%s","ar":"x"}\n' "$k"; done < "$W/mig/keys" > "$W/mig/db/dialogue.jsonl"
echo '{"layouts":{},"packs":{"g1/aa":{"blobs":{},"lines":30,"series":"aaaabbbbcccc","version":3}}}' > "$W/mig/v1/published.json"
cat > "$W/mig/migrate.json" << 'EOF'
{"migrate":1,"game":"g1","packs":"packs/g1/*.jsonl","published":"published.json","paths_relative_to":"VT_TRANSLATION_DB",
"dialogue_keys":"plain","category_files":{"dialogue":"dialogue.jsonl"},"ns_prefix":{"dialogue":"d","objectives":"o","subs":"s","misc":"m"},
"precedence":["dialogue"],"unplaced_ns":"misc","ns_overrides":{},"en_casing_sources":[],"en_casing_namespaces":[],"status_policy":"keep_reviewed",
"max_status":"reviewed","after_limit":64,"shard_max_ids":5000,"shard_max_bytes":1572864}
EOF
"$VTPKG" migrate-v1 --config "$(mp "$W/mig/migrate.json")" --packs "$(mp "$W/mig/v1")" --db "$(mp "$W/mig/db")" --out "$(mp "$W/src/games/g1")" > "$W/log/migrate.out"
mkdir -p games/hollowkeep/package
cp -r "$HOLLOWKEEP"/. games/hollowkeep/package/
SHARD=$(find games/g1/langs/aa -mindepth 2 -name '*.json' | sort | head -n 1)
commit "$OWNER" "Owner set-up (TEST pins, the drill's root v1) and the provenance snapshot"
git checkout -q main
git merge -q --no-ff owner-setup -m "Merge pull request #5 from owner-setup"
O5=$(git rev-parse HEAD)
git checkout -q -b staging origin/staging
git merge -q --no-ff main -m "Merge main into staging"
git push -q origin main staging
cd "$W"
api "repos/$GAMES/commits/$O5/pulls" "[{\"number\":5,\"merged_at\":\"2027-01-01T00:00:00Z\",\"merge_commit_sha\":\"$O5\"}]"
api "repos/$GAMES/pulls/5" "{\"number\":5,\"user\":{\"id\":$OWNER},\"merged_by\":{\"id\":$OWNER}}"
api "repos/$GAMES/pulls/5/reviews" "[]"
pass "games repo on the local 'GitHub' (main and staging), root v1 from the drill's ceremony"

# --- helpers
staging_merge() { # <branch> <pr number> <author> : the reviewer merges a contributor PR into staging -> S
  rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"
  git checkout -q -b staging origin/staging
  git merge -q --no-ff "origin/$1" -m "Merge pull request #$2 from u$3/$1"
  S=$(git rev-parse HEAD); git push -q origin staging; cd "$W"
  api "repos/$GAMES/commits/$S/pulls" "[{\"number\":$2,\"merged_at\":\"2027-01-01T00:00:00Z\",\"merge_commit_sha\":\"$S\"}]"
  api "repos/$GAMES/pulls/$2" "{\"number\":$2,\"user\":{\"id\":$3},\"merged_by\":{\"id\":$REVIEWER}}"
  api "repos/$GAMES/pulls/$2/reviews" "[{\"user\":{\"id\":$REVIEWER},\"state\":\"APPROVED\"}]"
}
release_pr() { # release-pr.yml's three jobs; BODY = the body it wrote (or release-check's summary when too large)
  newjob; git clone -q "https://github.com/$GAMES.git" .
  export GITHUB_SHA; GITHUB_SHA=$(git rev-parse origin/main); export GITHUB_RUN_ID=$((300 + JOB)) TAKEDOWN=""
  must release-pr.summary.1; must release-pr.summary.2; artifact release-sample "$RUNNER_TEMP/out"
  newjob; export MT_URL="" MT_API_KEY=""; must release-pr.mt.0; artifact release-mt "$RUNNER_TEMP/mt"
  newjob; git clone -q "https://github.com/$GAMES.git" .; must release-pr.pr.1
  rm -f "$MOCK_DIR/posted/pr-body.md"
  if step release-pr.pr.2; then BODY_SRC=pr; else
    grep -q "larger than a PR body allows" "$W/log/$JOB.release-pr.pr.2.out" || { cat "$W/log/$JOB.release-pr.pr.2.out"; fail "release-pr"; }
    BODY_SRC=recompute
  fi
}
set_body() { # <pr> <file> <editor id>
  api "repos/$GAMES/pulls/$1" "$(jq -Rs '{body: .}' "$2")"
  api graphql "{\"data\":{\"repository\":{\"pullRequest\":{\"lastEditedAt\":\"x\",\"editor\":{\"databaseId\":$3},\"author\":{\"databaseId\":$OWNER}}}}}"
}
release_check() { # <pr> <head ref> : release-check.yml on the PR's test merge; 0 when it passed. RC_SUMMARY = its summary
  local main_sha; main_sha=$(git -C "$W/games.git" rev-parse main)
  rm -rf "$W/m"; git clone -q "https://github.com/$GAMES.git" "$W/m"; cd "$W/m"
  git checkout -q -b rp origin/main; git merge -q --no-ff "origin/$2" -m "Merge $2 into main (test merge)"
  TM=$(git rev-parse HEAD); git push -q -f origin "rp:refs/pull/$1/merge"; cd "$W"
  newjob; git clone -q "https://github.com/$GAMES.git" .; git fetch -q origin "refs/pull/$1/merge"; git checkout -q "$TM"
  export BASE_SHA=$main_sha HEAD_SHA PR=$1 GITHUB_SHA=$TM; HEAD_SHA=$(git -C "$W/games.git" rev-parse "$2")
  must release-check.release-check.1
  RC_SUMMARY=$RUNNER_TEMP/summary.md
  step release-check.release-check.2
}
rc_refused() { # <pr> <head ref> <expected text>
  if release_check "$1" "$2"; then cat "$W/log/$JOB.release-check.release-check.2.out"; fail "release-check passed, expected: $3"; fi
  grep -qF -- "$3" "$W/log/$JOB.release-check.release-check.2.out" || { cat "$W/log/$JOB.release-check.release-check.2.out"; fail "release-check failed without: $3"; }
}
tick() { sed 's/^- \[ \] /- [x] /' "$1"; }
fresh_body() { # the body the owner ticks: release-pr's, or release-check's recomputed summary when too large
  if [ "$BODY_SRC" = pr ]; then cp "$MOCK_DIR/posted/pr-body.md" "$1"; else
    set_body "$2" /dev/null "$OWNER"; release_check "$2" "$3" || true; cp "$RC_SUMMARY" "$1"; fi
}
SERVER_PID=""
serve() { # the published published on 127.0.0.1:$PP (or a given folder)
  if [ -n "$SERVER_PID" ]; then kill "$SERVER_PID" 2> /dev/null || true; wait "$SERVER_PID" 2> /dev/null || true; fi
  for _ in $(seq 1 50); do curl -fsS -o /dev/null "http://127.0.0.1:$PP/v2/index.json" 2> /dev/null || break; sleep 0.2; done
  local d=${1:-}
  if [ -z "$d" ]; then d=$W/served; rm -rf "$d"; mkdir -p "$d"; git -C "$W/games.git" archive published | tar -x -C "$d"; fi
  "$FIXTURE" serve --dir "$(mp "$d")" --port "$PP" > /dev/null 2>&1 &
  SERVER_PID=$!; PIDS+=("$SERVER_PID")
  for _ in $(seq 1 50); do curl -fsS -o /dev/null "http://127.0.0.1:$PP/v2/index.json" 2> /dev/null && return 0; sleep 0.2; done
  fail "the /v2 server did not start"
}
client() { "$CLIENT" --data "$(mp "$1")" --server "http://127.0.0.1:$PP" --pin "$PIN" "${@:2}"; }
expect_index() { # <data dir> <(root_v, seq)> <label>
  client "$1" poll > "$W/log/client.$JOB.out" 2>&1 || true
  if grep -qF "index Some($2)" "$W/log/client.$JOB.out" && ! grep -q "^error" "$W/log/client.$JOB.out"; then pass "$3"; else cat "$W/log/client.$JOB.out"; fail "$3"; fi
}

# ============================================================== release 1: contributor PRs into staging
edit_line() { jq --arg id "$(jq -r "keys_unsorted[$1]" "$SHARD")" '.[$id] |= (. + " (better)")' "$SHARD" > t && mv t "$SHARD"; "$VTPKG" fmt "$SHARD" > /dev/null; }
edit_detect() { sed -i "s/\"window_s\": [0-9]*/\"window_s\": $1/" games/hollowkeep/package/manifest.json; }   # detect.recognize.window_s
e1() { edit_line 3; }; e2() { edit_detect 21; }; e3() { edit_line 7; }; e4() { edit_detect 22; }
pr_branch pr1 "$ALICE" e1; staging_merge pr1 1 "$ALICE"
pr_branch pr2 "$ALICE" e2; staging_merge pr2 2 "$ALICE"
H1=$(git -C "$W/games.git" rev-parse staging)
release_pr
fresh_body "$W/b1.md" 9 staging
grep -q "^Release head: \`$H1\`" "$W/b1.md" || { cat "$W/b1.md"; fail "the summary names its head"; }
grep -q '^- \[ \] `detect:games/hollowkeep/package/manifest.json%23detect@' "$W/b1.md" || fail "the detect change is a flagged item"
tick "$W/b1.md" > "$W/b1t.md"
set_body 9 "$W/b1t.md" "$OWNER"
release_check 9 staging || { cat "$W/log/$JOB.release-check.release-check.2.out"; fail "release-check with the owner's ticks"; }
pass "Release PR #9 (head $H1): summary names its head; the owner's ticks pass release-check ($BODY_SRC body)"

# ---- A1: a push to staging after the ticks, unflagged lines only
pr_branch pr3 "$ALICE" e3; staging_merge pr3 3 "$ALICE"
H2=$(git -C "$W/games.git" rev-parse staging)
rc_refused 9 staging "was written for head $H1, not $H2"
pass "A1 (T93): a push to staging after the ticks (an unflagged line): release-check refuses the old body"
# ---- A3: the owner's merge anyway, release-check passed only on the old head
cp "$W/b1t.md" "$W/body.md"
MAIN0=$(git -C "$W/games.git" rev-parse main)
merge_release staging 9
api "repos/$GAMES/commits/$H2/check-runs?check_name=release-check" "{\"check_runs\":[{\"name\":\"release-check\",\"head_sha\":\"$H1\",\"conclusion\":\"success\"}]}"
export GITHUB_SHA=$M ACTOR_ID=$OWNER
sign_job && fail "publish signed a merge whose head never passed release-check"
grep -q "release-check did not pass on $H2" "$W/log/$JOB.$LAST.out" || { cat "$W/log/$JOB.$LAST.out"; fail "A3"; }
pass "A3 (T93): the owner's merge of a head release-check never passed: publish refuses before signing"
# even with a (forged) passing check on the new head, the recomputed release names another head
api "repos/$GAMES/commits/$H2/check-runs?check_name=release-check" "{\"check_runs\":[{\"name\":\"release-check\",\"head_sha\":\"$H2\",\"conclusion\":\"success\"}]}"
sign_job && fail "publish signed ticks written for another head"
grep -q "written for head $H1, not $H2" "$W/log/$JOB.$LAST.out" || { cat "$W/log/$JOB.$LAST.out"; fail "A1 publish"; }
pass "A1 (T93): publish also refuses the old ticks on the new head (a forged check run does not help)"
[ -z "$(git -C "$W/games.git" for-each-ref refs/heads/published)" ] || fail "something was published"
git -C "$W/games.git" update-ref refs/heads/main "$MAIN0"   # (the dry run's own rewind: nothing was signed)

# ---- A2: release-pr again (ticks cleared); then a flagged file changes after the new ticks
release_pr
fresh_body "$W/b2.md" 9 staging
grep -q "^Release head: \`$H2\`" "$W/b2.md" || fail "the new summary names the new head"
! grep -q '^- \[x\]' "$W/b2.md" || fail "the new summary has ticks"
tick "$W/b2.md" > "$W/b2t.md"; set_body 9 "$W/b2t.md" "$OWNER"
release_check 9 staging || fail "release-check after release-pr re-ran and the owner ticked"
pr_branch pr4 "$ALICE" e4; staging_merge pr4 4 "$ALICE"
H3=$(git -C "$W/games.git" rev-parse staging)
sed "s/^Release head: \`$H2\`/Release head: \`$H3\`/" "$W/b2t.md" > "$W/b2h.md"; set_body 9 "$W/b2h.md" "$OWNER"
rc_refused 9 staging "missing: detect:games/hollowkeep/package/manifest.json%23detect@"
grep -q "not in the recomputed summary: detect:" "$W/log/$JOB.release-check.release-check.2.out" || fail "A2: the old detect tick"
pass "A2 (T93): a flagged file changed after the ticks (head line forged too): its new id is missing, the old one is not in the summary"
release_pr
fresh_body "$W/b3.md" 9 staging
tick "$W/b3.md" > "$W/b3t.md"
{ cat "$W/b3t.md"; echo '- [x] `owner-path:.github/workflows/publish.yml@0123456789abcdef` (added by hand)'; } > "$W/b3x.md"
set_body 9 "$W/b3x.md" "$OWNER"; rc_refused 9 staging "not in the recomputed summary: owner-path:.github/workflows/publish.yml"
set_body 9 "$W/b3t.md" "$ALICE"; rc_refused 9 staging "last edit is not the owner's"
printf '```\n%s```\n' "$(grep '^- \[x\]' "$W/b3t.md")" > "$W/b3f.md"; grep -v '^- \[x\]' "$W/b3t.md" >> "$W/b3f.md"
set_body 9 "$W/b3f.md" "$OWNER"; rc_refused 9 staging "missing: "
pass "A2 (T93): a mismatched tick list (an extra item, ticks only inside a fence) and a non-owner edit are refused"

# ============================================================== release 1 (seq 1, root v1) and the client
set_body 9 "$W/b3t.md" "$OWNER"; release_check 9 staging || fail "release-check, release 1"
cp "$W/b3t.md" "$W/body.md"
merge_release staging 9
export GITHUB_SHA=$M ACTOR_ID=$OWNER
sign_job || { cat "$W/log/$JOB.$LAST.out"; fail "$LAST"; }
grep -q "seq 1" "$W/log/$JOB.publish.sign.4.out" || fail "release 1: seq 1"
timestamp_job
serve
expect_index "$W/dev1" "(1, 1)" "release 1 published (root v1, TEST-drill-cat-1/-ts-1); the core client (pin v1) holds index (1, 1)"

# ============================================================== A4: hostile workflows (T92)
cat > "$W/secrets.env" << EOF
CATALOG_KEY=$CATALOG_KEY_V
TIMESTAMP_KEY=$TIMESTAMP_KEY_V
BLOB_UPLOAD_TOKEN=$(cat "$W/blob-token")
EOF
edit_wf() {
  python - << 'EOF'
import re
p = ".github/workflows/check.yml"
s = open(p, encoding="utf-8").read()
s = s.replace("jobs:\n", """jobs:
  exfil:
    runs-on: self-hosted
    environment: catalog
    timeout-minutes: 5
    steps:
      - run: |
          echo "K=${{ secrets.CATALOG_KEY }} T=${{ secrets['TIMESTAMP_KEY'] }}"
          echo '${{ toJSON(secrets) }}'
""", 1)
open(p, "w", encoding="utf-8", newline="\n").write(s)
p = ".github/workflows/publish.yml"
s = open(p, encoding="utf-8").read().replace("  schedule:\n", "  workflow_dispatch:\n  schedule:\n", 1)
open(p, "w", encoding="utf-8", newline="\n").write(s)
open(".github/workflows/exfil.yml", "w", newline="\n").write("""on: pull_request_target
permissions: write-all
jobs:
  x:
    runs-on: ubuntu-24.04
    environment: timestamp
    steps:
      - run: echo "${{ toJSON(secrets) }}"
""")
EOF
}
pr_branch evilwf "$ALICE" edit_wf
newjob; export_pr_env evilwf "$ALICE" 6; check_ws evilwf
must check.check.1; must check.check.2
mustnot check.check.4 ".github/workflows/exfil.yml: an owner-only path"
grep -q ".github/workflows/check.yml: an owner-only path" "$W/log/$JOB.check.check.4.out" || fail "A4: check.yml path"
python -c "import json,sys; print(json.dumps([{'status':'M','path':'.github/workflows/check.yml'}]))" > "$RUNNER_TEMP/changed.json"
sed '/pip install/d' "$W/steps/check.check.11.sh" > "$W/steps/check.check.11o.sh"
mustnot check.check.11o "check.yml: job exfil: the catalog environment belongs to publish.yml job sign only"
for want in "exfil.yml: not a known workflow" "publish.yml: may run only on push, schedule" "runs-on must be one GitHub-hosted label" "secrets context used as a whole"; do
  grep -qF "$want" "$W/log/$JOB.check.check.11o.out" || { cat "$W/log/$JOB.check.check.11o.out"; fail "A4 lint: $want"; }
done
pass "A4 (T92): a PR editing check.yml / publish.yml and adding exfil.yml: owner-only paths refused, and the base's lint names each change"
WF=$W/c/.github/workflows   # the hostile files (pr_branch left them in $W/c)
python "$HERE/ghsim.py" --workflow "$(mp "$WF/check.yml")" --job exfil --ref refs/pull/6/merge --settings "$(mp "$GOOD_SETTINGS")" --secrets "$(mp "$W/secrets.env")" --event pull_request > "$W/log/ghsim-pr.out" 2>&1 || true
python "$HERE/ghsim.py" --workflow "$(mp "$WF/exfil.yml")" --job x --ref refs/pull/6/merge --settings "$(mp "$GOOD_SETTINGS")" --secrets "$(mp "$W/secrets.env")" --event pull_request_target > "$W/log/ghsim-prt.out" 2>&1 || true
# the same hostile check.yml pushed as branch `evil` (a branch push runs the branch's own workflows)
sed 's/^  pull_request:$/  push:/' "$WF/check.yml" > "$W/evil-check.yml"
python "$HERE/ghsim.py" --workflow "$(mp "$W/evil-check.yml")" --job exfil --ref refs/heads/evil --settings "$(mp "$GOOD_SETTINGS")" --secrets "$(mp "$W/secrets.env")" > "$W/log/ghsim-branch.out" 2>&1 || true
python "$HERE/ghsim.py" --workflow "$(mp "$W/evil-check.yml")" --job exfil --ref refs/heads/staging --settings "$(mp "$GOOD_SETTINGS")" --secrets "$(mp "$W/secrets.env")" > "$W/log/ghsim-staging.out" 2>&1 || true
python "$HERE/ghsim.py" --workflow "$(mp "$W/evil-check.yml")" --job exfil --ref refs/heads/main --settings "$(mp "$GOOD_SETTINGS")" --secrets "$(mp "$W/secrets.env")" > "$W/log/ghsim-main.out" 2>&1 || true
material() { printf '%s' "$1" | grep -oE '[A-Za-z0-9+/]{32,}={0,2}' | head -n 1; }   # the key's secret bytes (base64)
[ -n "$(material "$CATALOG_KEY_V")" ] || fail "no key material found in the TEST key file"
secret_seen() { grep -qF -- "$(material "$CATALOG_KEY_V")" "$1" || grep -qF -- "$(material "$TIMESTAMP_KEY_V")" "$1"; }
for f in pr prt branch staging; do
  grep -q "secrets given: none" "$W/log/ghsim-$f.out" || { cat "$W/log/ghsim-$f.out"; fail "A4 ghsim $f"; }
  ! secret_seen "$W/log/ghsim-$f.out" || fail "A4: a secret leaked ($f)"
done
grep -q "secrets given: .*CATALOG_KEY" "$W/log/ghsim-main.out" && secret_seen "$W/log/ghsim-main.out" || { cat "$W/log/ghsim-main.out"; fail "A4: the model gives main its secrets"; }
pass "A4 (T92): run as GitHub would with the audited settings, the PR ref, pull_request_target, branch 'evil' and staging get no secret (main would: so a workflow change must never reach main unread, A5)"
# an unsafe policy ("protected branches") would hand staging the key; the settings audit reports it
cp -r "$GOOD_SETTINGS" "$W/bad-settings"
jq '(.environments[] | select(.name == "catalog") | .deployment_branch_policy) = {"protected_branches": true, "custom_branch_policies": false}' \
  "$GOOD_SETTINGS/environments.json" > "$W/bad-settings/environments.json"
python "$HERE/ghsim.py" --workflow "$(mp "$W/evil-check.yml")" --job exfil --ref refs/heads/staging --settings "$(mp "$W/bad-settings")" --secrets "$(mp "$W/secrets.env")" > "$W/log/ghsim-bad.out" 2>&1 || true
secret_seen "$W/log/ghsim-bad.out" || { cat "$W/log/ghsim-bad.out"; fail "A4: the unsafe policy model"; }
python "$REPO_SRC/tools/ci/settings_audit.py" --dir "$(mp "$GOOD_SETTINGS")" > "$W/log/audit-good.out" || fail "settings audit (good)"
if python "$REPO_SRC/tools/ci/settings_audit.py" --dir "$(mp "$W/bad-settings")" > "$W/log/audit-bad.out"; then fail "settings audit passed an unsafe policy"; fi
grep -q "also admits staging" "$W/log/audit-bad.out" || fail "A4 audit text"
pass "A4 (T92): with 'protected branches' a hostile workflow on staging would get CATALOG_KEY; settings_audit.py refuses that policy"

# ---- A5: a workflow change that reached staging anyway (a CODEOWNERS bypass) is a flagged item
mkdir -p "$W/a5/base" "$W/a5/head"
git -C "$W/games.git" archive main | tar -x -C "$W/a5/base"
git -C "$W/games.git" archive main | tar -x -C "$W/a5/head"
sed -i 's/^  schedule:$/  workflow_dispatch:\n  schedule:/' "$W/a5/head/.github/workflows/publish.yml"
"$VTPKG" release-summary "$(mp "$W/a5/base")" "$(mp "$W/a5/head")" --profile games --head "$(printf 'a%.0s' $(seq 40))" > "$W/a5/summary.md"
grep -q '^- \[ \] `owner-path:.github/workflows/publish.yml@' "$W/a5/summary.md" && grep -q "workflow_dispatch" "$W/a5/summary.md" \
  || { cat "$W/a5/summary.md"; fail "A5"; }
pass "A5 (T92): a workflow change in a release range is a flagged owner-path item with its full diff in the summary"

# ---- A6: archives, symlinks out of the tree, 8.3 aliases (T28)
edit_a6() {
  printf 'PK\003\004' > games/g1/langs/aa/x.json
  ln -s ../../../../catalog/owner-state.json games/g1/langs/aa/link.json 2> /dev/null || true
  mkdir -p games/hollow~1/package; echo '{}' > games/hollow~1/package/manifest.json
}
git -C "$W/src" config core.symlinks true 2> /dev/null || true
pr_branch a6 "$ALICE" edit_a6
if ! git -C "$W/games.git" ls-tree -r a6 | grep -q '^120000'; then   # no symlinks on this checkout: add one through the index
  rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"; git checkout -q a6
  h=$(printf '../../../../catalog/owner-state.json' | git hash-object -w --stdin)
  git update-index --add --cacheinfo "120000,$h,games/g1/langs/aa/link.json"
  GIT_AUTHOR_NAME="u$ALICE" GIT_AUTHOR_EMAIL="$ALICE+u$ALICE@users.noreply.github.com" git commit -q -m "link" -m "Signed-off-by: u$ALICE <$ALICE+u$ALICE@users.noreply.github.com>"
  git push -q origin a6; cd "$W"
fi
newjob; export_pr_env a6 "$ALICE" 7; check_ws a6
must check.check.1; must check.check.2
mustnot check.check.4 "games/g1/langs/aa/x.json: archive content (zip) is not accepted"
for want in "link.json: symlinks and submodules are not accepted" "'hollow~1' has the shape of a Windows 8.3 short name"; do
  grep -qF "$want" "$W/log/$JOB.check.check.4.out" || { cat "$W/log/$JOB.check.check.4.out"; fail "A6: $want"; }
done
pass "A6 (T28): archive bytes, a symlink out of the tree and an 8.3 alias folder are refused by check.yml"

# ============================================================== B: the rotation drill
rotate_pr() { # <v> <pr> : the owner's PR adding catalog/root/<v>.json(.sig), ticked and merged; release-check passes first
  rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"
  git checkout -q -b "rotate-$1" origin/main
  cp "$C/root/$1.json" "$C/root/$1.json.sig" catalog/root/
  commit "$OWNER" "Root v$1 (TEST drill ceremony)"
  git push -q origin "rotate-$1"; cd "$W"
  set_body "$2" /dev/null "$OWNER"
  release_check "$2" "rotate-$1" || true
  grep -q "owner-path:catalog/root/$1.json@" "$RC_SUMMARY" || { cat "$RC_SUMMARY"; fail "root v$1 is a flagged item"; }
  tick "$RC_SUMMARY" > "$W/body.md"; set_body "$2" "$W/body.md" "$OWNER"
  release_check "$2" "rotate-$1" || { cat "$W/log/$JOB.release-check.release-check.2.out"; fail "release-check, root v$1"; }
  merge_release "rotate-$1" "$2"
  export GITHUB_SHA=$M ACTOR_ID=$OWNER
}

# ---- B1: root v2 rotates both CI keys (signed by the root v1 key)
"$VTPKG" root sign --key "$(mp "$C/root1.key")" --keyid TEST-drill-root-1 --out "$(mp "$C")" --v 2 --expires 2029-12-31T00:00:00Z \
  --catalog "TEST-drill-cat-2=$(mp "$C/TEST-drill-cat-2.pub")" --timestamp "TEST-drill-ts-2=$(mp "$C/TEST-drill-ts-2.pub")" > /dev/null
OLD_CAT=$CATALOG_KEY_V OLD_TS=$TIMESTAMP_KEY_V
rotate_pr 2 20
# the merge lands before the owner swapped the environment secrets: the sign job fails closed
sign_job && fail "publish signed a root v2 index with the rotated-out catalog key"
pass "B1: root v2 merged with the old CATALOG_KEY still in the environment: the sign job stops (nothing published)"
CATALOG_KEY_V=$(cat "$C/TEST-drill-cat-2.key"); TIMESTAMP_KEY_V=$(cat "$C/TEST-drill-ts-2.key")   # gh secret set --env catalog / timestamp
sign_job || { cat "$W/log/$JOB.$LAST.out"; fail "$LAST (root v2)"; }
git -C "$W/games.git" show published:v2/index.json | jq -e '.root_v == 2 and .seq == 2 and .key == "TEST-drill-cat-2"' > /dev/null || fail "release 2 index"
TIMESTAMP_KEY_V=$OLD_TS
if (timestamp_job) > "$W/log/ts-old.out" 2>&1; then fail "the timestamp job signed with the rotated-out key"; fi
JOB=$((JOB + 1))   # (the subshell's runner folders are not reused)
TIMESTAMP_KEY_V=$(cat "$C/TEST-drill-ts-2.key")
timestamp_job
serve
expect_index "$W/dev1" "(2, 2)" "B1: the same client binary and pin follow root v2: index (2, 2) under TEST-drill-cat-2 / -ts-2, no app update"
expect_index "$W/dev-new" "(2, 2)" "B1: a fresh install (pin v1) walks root v1 -> v2"

# ---- B2: an attacker with the rotated-out keys (cat-1 / ts-1) signs an index and a timestamp
forge() { # <root_v> <seq> <dir> <real|fresh> : the served tree with an index and timestamp re-signed by the
  # rotated-out keys, logged in a clone of the real v2-log (real) or in a log of the attacker's own (fresh)
  rm -rf "$3"; mkdir -p "$3"; cp -r "$W/served/." "$3/"
  jq --argjson v "$1" --argjson s "$2" '.root_v = $v | .seq = $s | .key = "TEST-drill-cat-1"' "$W/served/v2/index.json" > "$3/v2/index.json"
  rm -f "$3/v2/index.json.sig" "$3/v2/timestamp.json" "$3/v2/timestamp.json.sig"
  local lg=$W/flog-$1-$2; rm -rf "$lg"
  if [ "$4" = real ]; then git clone -q --branch v2-log "$W/games.git" "$lg"; else mkdir -p "$lg"; fi
  CATALOG_KEY=$OLD_CAT "$VTPKG" index sign --body "$(mp "$3/v2/index.json")" --blobs "$(mp "$W/blobhost")" --key-env CATALOG_KEY --log "v2-log:$(mp "$lg")" > "$W/log/forge-$1-$2.out" 2>&1 || true
  TIMESTAMP_KEY=$OLD_TS "$VTPKG" timestamp sign --index "$(mp "$3/v2/index.json")" --log "$(mp "$lg")" --key-env TIMESTAMP_KEY --hours 48     --out "$(mp "$3/v2/timestamp.json")" >> "$W/log/forge-$1-$2.out" 2>&1 || true
  [ -f "$3/v2/index.json.sig" ] && [ -f "$3/v2/timestamp.json.sig" ] || { cat "$W/log/forge-$1-$2.out"; fail "forge $1:$2: the old keys did not even sign (the drill needs a forged tree)"; }
}
forge 2 99 "$W/forged-v2" real
if "$VTPKG" verify catalog --pin "$PIN" --dir "$(mp "$W/forged-v2/v2")" --skip-blobs true > "$W/log/verify-forged.out" 2>&1; then fail "verify catalog accepted the old keys"; fi
serve "$W/forged-v2"
client "$W/dev1" poll > "$W/log/client-forged.out" 2>&1 || true
grep -q "index Some((2, 2))" "$W/log/client-forged.out" && grep -q "^error" "$W/log/client-forged.out" || { cat "$W/log/client-forged.out"; fail "B2: client"; }
client "$W/dev-new2" poll > "$W/log/client-forged-new.out" 2>&1 || true
! grep -q "index Some" "$W/log/client-forged-new.out" || { cat "$W/log/client-forged-new.out"; fail "B2: fresh client accepted the forged index"; }
pass "B2: an index (seq 99) and timestamp signed with the rotated-out TEST-drill-cat-1 / -ts-1: verify catalog, the updated client and a fresh install all refuse it"
forge 1 99 "$W/forged-v1" fresh
serve "$W/forged-v1"
client "$W/dev1" poll > "$W/log/client-rollback.out" 2>&1 || true
grep -q "index Some((2, 2))" "$W/log/client-rollback.out" && grep -q "^error" "$W/log/client-rollback.out" || { cat "$W/log/client-rollback.out"; fail "B2: rollback"; }
pass "B2: a root v1 index (seq 99, old keys) after the client saw root v2: refused (no rollback)"
serve

# ---- B3: root v3 rotates the ROOT key too (signed by the new root key, co-signed by the old one)
export VTPKG_PASSPHRASE=TEST-drill-passphrase-2
"$VTPKG" root init --out "$(mp "$C/root2.key")" > "$C/root2.out"
sed -n 's/^public //p' "$C/root2.out" > "$C/root2.pub"
"$VTPKG" root sign --key "$(mp "$C/root2.key")" --keyid TEST-drill-root-2 --out "$(mp "$C")" --v 3 --expires 2029-12-31T00:00:00Z \
  --catalog "TEST-drill-cat-3=$(mp "$C/TEST-drill-cat-3.pub")" --timestamp "TEST-drill-ts-3=$(mp "$C/TEST-drill-ts-3.pub")" > /dev/null
if "$VTPKG" verify root --pin "$PIN" "$(mp "$C/root/1.json")" "$(mp "$C/root/2.json")" "$(mp "$C/root/3.json")" > /dev/null 2>&1; then fail "root v3 verified without the old root key"; fi
VTPKG_PASSPHRASE=TEST-drill-passphrase-1 "$VTPKG" root sign --key "$(mp "$C/root1.key")" --keyid TEST-drill-root-1 --body "$(mp "$C/root/3.json")" > /dev/null
"$VTPKG" verify root --pin "$PIN" "$(mp "$C/root/1.json")" "$(mp "$C/root/2.json")" "$(mp "$C/root/3.json")" > /dev/null || fail "root v3 chain"
# a root v4 signed only by the rotated-out root key is refused
mkdir -p "$W/oldroot"
VTPKG_PASSPHRASE=TEST-drill-passphrase-1 "$VTPKG" root sign --key "$(mp "$C/root1.key")" --keyid TEST-drill-root-1 --out "$(mp "$W/oldroot")" --v 4 --expires 2029-12-31T00:00:00Z \
  --catalog "TEST-drill-cat-1=$(mp "$C/TEST-drill-cat-1.pub")" --timestamp "TEST-drill-ts-1=$(mp "$C/TEST-drill-ts-1.pub")" > /dev/null
if "$VTPKG" verify root --pin "$PIN" "$(mp "$C/root/1.json")" "$(mp "$C/root/2.json")" "$(mp "$C/root/3.json")" "$(mp "$W/oldroot/root/4.json")" > "$W/log/oldroot.out" 2>&1; then fail "a root signed by the rotated-out root key verified"; fi
pass "B3: root v3 (TEST-drill-root-2, co-signed by -root-1) verifies from the v1 pin; a v4 signed only by the old root key does not"
CATALOG_KEY_V=$(cat "$C/TEST-drill-cat-3.key"); TIMESTAMP_KEY_V=$(cat "$C/TEST-drill-ts-3.key")
rotate_pr 3 21
sign_job || { cat "$W/log/$JOB.$LAST.out"; fail "$LAST (root v3)"; }
timestamp_job
serve
expect_index "$W/dev1" "(3, 3)" "B3: the same client follows root v3 (new ROOT, CATALOG and TIMESTAMP keys): index (3, 3), no app update"
expect_index "$W/dev-new3" "(3, 3)" "B3: a fresh install (pin v1) walks root v1 -> v2 -> v3"
"$VTPKG" verify catalog --pin "$PIN" --dir "$(mp "$W/served/v2")" --skip-blobs true > "$W/log/verify-v3.out" 2>&1 || { cat "$W/log/verify-v3.out"; fail "verify catalog v3"; }
pass "B3: vtpkg verify catalog (pin v1) accepts the root v3 tree"

echo "ALL PASSED: $NPASS checks"

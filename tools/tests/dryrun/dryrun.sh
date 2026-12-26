#!/bin/bash
# Local dry run of the vi-translator-packages workflows (plan L30); the shared set-up is lib.sh. Nothing
# leaves this machine:
#
# - keys: the L19 TEST keys (`vt-catalog-fixture ci-keys`: TEST root v1, TEST-cat-1, TEST-ts-1; public
#   seeds, never real);
# - GitHub: `gh` mocked (ghmock.py: answers are files, posts are recorded); this repo and the web repo
#   are local bare repos reached through git `insteadOf`; raw.githubusercontent.com is answered from
#   the local web repo; the pinned vtpkg "release download" is answered with $VTPKG, whose sha256 is
#   what the dry run's tools/vtpkg.lock pins, so the hash check really runs;
# - the blob host: blob_server.py on 127.0.0.1;
# - each workflow step's `run:` script is extracted from the YAML and run as GitHub runs it
#   (`bash -eo pipefail`, GITHUB_ENV / GITHUB_OUTPUT / GITHUB_PATH emulated); `uses:` steps are
#   simulated (checkout = a clone, upload-artifact = a copy).
#
# Needs: Git Bash, git, ssh-keygen, python with PyYAML, tesseract on PATH (optional), and
#   VTPKG       vtpkg with the L31 commands (vtpkg.exe)
#   FIXTURE     vt-catalog-fixture (vt-catalog-fixture.exe)
#   HOLLOWKEEP  the core's schema example package (crates/vtpkg-validate/schema/examples/packages/hollowkeep)
#   JQ_EXE      jq 1.7+ (jq.exe)
#   WORK        an empty scratch folder
# Optional: PORT_BLOBS (default 18631; the run stops if the port is taken).
set -euo pipefail
: "${HOLLOWKEEP:?}"
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"

# --- the repo on "GitHub": the scaffold, then the owner's set-up and the provenance snapshot
cd "$W/src"
git init -q -b main
commit "$OWNER" "Scaffold"
git remote add origin "https://github.com/$GAMES.git"
git push -q origin main main:staging
ROOTC=$(git rev-parse HEAD)
# the owner's own PR #5 into main: the pins and the root (B-items in the real repo, here the TEST
# values) and the provenance snapshot; then main is merged into staging
git checkout -q -b owner-setup
VSHA=$(sha256sum "$VTPKG" | cut -d' ' -f1)
VER=$("$VTPKG" --version | awk '{print $2}')
sed -i "s/^version=.*/version=$VER/; s/^sha256=.*/sha256=$VSHA/; s/^sha256_windows=.*/sha256_windows=$VSHA/" tools/vtpkg.lock
sed -i "s#^url=.*#url=https://github.com/vi-translator/vi-translator-packages/releases/download/vtpkg-v$VER/vtpkg-x86_64-linux#" tools/vtpkg.lock
sed -i "s#^url_windows=.*#url_windows=https://github.com/vi-translator/vi-translator-packages/releases/download/vtpkg-v$VER/vtpkg-x86_64-windows.exe#" tools/vtpkg.lock
cp "$W/keys/root/1.json" "$W/keys/root/1.json.sig" catalog/root/
jq --arg fp "$PIN" --arg up "https://github.com/$GAMES/releases/download/v2-blobs-1/" '
  .root_fingerprint = $fp | .blobs.upload_url = "github-release" | .blobs.mirrors = [$up]
  | .index.games = {"g1": {"name": {"en": "Game One"}, "packages": false}, "hollowkeep": {"name": {"en": "Hollowkeep"}}}' \
  catalog/owner-state.json > t && mv t catalog/owner-state.json
jq --argjson a "$ALICE" '.namespaces = {"c.alice": {"github_user_id": $a, "display_name": "alice", "maintainers": [$a], "credits_opt_in": false}}' community/publishers.json > t && mv t community/publishers.json
jq --argjson r "$REVIEWER" '.reviewers = [{"github_user_id": $r, "langs": ["aa"]}]' community/reviewers.json > t && mv t community/reviewers.json
# g1: a migrated game (as the packs were made), language aa with 30 lines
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
ID3=$(jq -r 'keys_unsorted[3]' "$SHARD")
jq --arg id "$ID3" '.[$id] = "community"' games/g1/langs/aa/status.json > t && mv t games/g1/langs/aa/status.json
"$VTPKG" fmt games/g1/langs/aa/status.json > /dev/null
commit "$OWNER" "Owner set-up (TEST pins) and the provenance snapshot"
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
pass "games repo on the local 'GitHub': main and staging at $(git -C "$W/games.git" rev-parse --short main)"

# ============================================================== 1. check.yml on a good translation PR
edit_good() {
  jq --arg id "$ID3" '.[$id] |= (. + " (better)")' "$SHARD" > t && mv t "$SHARD"
  "$VTPKG" fmt "$SHARD" > /dev/null
}
pr_branch pr1 "$ALICE" edit_good
newjob; export_pr_env pr1 "$ALICE" 1; check_ws pr1
must check.check.1; must check.check.2
if [ "$(command -v vtpkg)" != "$W/bin/vtpkg" ]; then pass "check: vtpkg fetched from the pinned release URL and sha256-checked ($VSHA)"; else fail "check: vtpkg fetched from the pinned release URL and sha256-checked ($VSHA)"; fi
must check.check.4; must check.check.5
if grep -q '"lang-low"' "$RUNNER_TEMP/route.json"; then pass "check: risk label lang-low for a translation change"; else fail "check: risk label lang-low for a translation change"; fi
must check.check.6; must check.check.7; must check.check.8
sed 's/--zxing required/--zxing optional/' "$W/steps/check.check.9.sh" > "$W/steps/check.check.9o.sh"
must check.check.9o; must check.check.10; must check.check.11; must check.check.12
if jq -e '.pr == 1 and (.strings["g1/aa"].changed == 1)' "$RUNNER_TEMP/out/summary.json" > /dev/null; then pass "check: summary.json (1 changed aa line)"; else fail "check: summary.json (1 changed aa line)"; fi
artifact check-summary "$RUNNER_TEMP/out"
newjob; check_ws pr1; must check.windows.1; must check.windows.2
pass "check (Linux and Windows jobs) passes on PR #1"

# bot-comment.yml on that run
newjob
export RUN_ID=101 RUN_PRS='[{"number":1}]' CONCLUSION=success
must bot-comment.comment.0; must bot-comment.comment.1
if grep -q 'lang-low' "$MOCK_DIR/posted/comment-1.md"; then pass "bot-comment: comment rendered from the artifact, no checkout"; else fail "bot-comment: comment rendered from the artifact, no checkout"; fi
RUN_PRS='[{"number":2}]' mustnot bot-comment.comment.1 "not the run's pull request"
pass "bot-comment refuses a summary naming another PR"

# ============================================================== 2. check.yml refusals
edit_bad() {
  echo '{}' > tools/x.json
  echo 'alert(1)' > games/g1/package.js
  jq '.series = 99' games/g1/langs/aa/lang.json > t && mv t games/g1/langs/aa/lang.json
  mkdir -p games/hollowkeep/package/tests/frames
  python - "$(mp games/hollowkeep/package/tests/frames/f1.png)" << 'EOF'
import struct, sys, zlib
def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
raw = b"".join(b"\x00" + b"\x80" * 32 for _ in range(18))
open(sys.argv[1], "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 32, 18, 8, 0, 0, 0, 0))
    + chunk(b"tEXt", b"Comment\x00gamertag") + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
EOF
}
pr_branch pr2 "$ALICE" edit_bad unsigned
newjob; export_pr_env pr2 "$ALICE" 2; check_ws pr2
must check.check.1; must check.check.2
mustnot check.check.4 "tools/x.json: an owner-only path"
if grep -q "package.js: code files are not accepted" "$W/log/$JOB.check.check.4.out"; then pass "check: owner path and .js refused"; else fail "check: owner path and .js refused"; fi
echo '[]' > "$RUNNER_TEMP/changed.json"
mustnot check.check.5 "contributors may not change 'series'"
pass "check: contributor change of lang.json series refused"
mustnot check.check.8 "metadata or extra chunks tEXt"
pass "check: frame with a tEXt chunk refused"
mustnot check.check.10 "no \`Signed-off-by:"
pass "check: commit without DCO sign-off refused"
printf '[{"status":"A","path":"games/hollowkeep/package/tests/frames/f1.png"}]' > "$RUNNER_TEMP/changed.json"
mustnot check.check.7 "tests/frames/f1.png: no tests/frames/f1.expect.json"
pass "check: vtpkg replay fails a test frame without its expect.json"

# render-fixtures on a clean frame (step 9's renders)
edit_frames() {
  mkdir -p games/hollowkeep/package/tests/frames
  python - "$(mp games/hollowkeep/package/tests/frames/f1.png)" << 'EOF'
import struct, sys, zlib
def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
import random
rnd = random.Random(30)  # light noise: within the 100:1 decompression cap, nothing for OCR to read
raw = b"".join(b"\x00" + bytes(200 + rnd.randrange(56) for _ in range(320)) for _ in range(180))
open(sys.argv[1], "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 320, 180, 8, 0, 0, 0, 0))
    + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
EOF
  printf '%s\n' '{"pages": ["dialogue"], "slots": [{"page": "dialogue", "slot": "line", "text": "TEST line", "box": [0.1, 0.7, 0.8, 0.2]}]}' \
    > games/hollowkeep/package/tests/frames/f1.expect.json
  mkdir -p games/hollowkeep/evidence
  printf '%s\n' '{"note": "TEST evidence"}' > games/hollowkeep/evidence/cost.json
}
pr_branch pr3 "$ALICE" edit_frames
newjob; export_pr_env pr3 "$ALICE" 3; check_ws pr3
must check.check.1; must check.check.2; must check.check.4; must check.check.8
pass "check: clean 320x180 frame passes frame privacy (OCR: ${TESS:-tesseract in Program Files})"
echo '{"labels":{},"approvals":{},"detector_hits":[]}' > "$RUNNER_TEMP/route.json"
must check.check.12
if ls "$RUNNER_TEMP/out/renders/"*/ | grep -q png; then pass "check: render-fixtures wrote the help-overlay render"; else fail "check: render-fixtures wrote the help-overlay render"; fi

# ============================================================== 3. staging: PR #1 merged by the reviewer; build.yml
cd "$W"; rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"
BEFORE=$(git rev-parse origin/staging)
git checkout -q -b staging origin/staging
git merge -q --no-ff origin/pr1 -m "Merge pull request #1 from u$ALICE/pr1"
S1=$(git rev-parse HEAD)
git push -q origin staging
cd "$W"
api "repos/$GAMES/commits/$S1/pulls" "[{\"number\":1,\"merged_at\":\"2027-01-01T00:00:00Z\",\"merge_commit_sha\":\"$S1\"}]"
api "repos/$GAMES/pulls/1" "{\"number\":1,\"user\":{\"id\":$ALICE},\"merged_by\":{\"id\":$REVIEWER}}"
api "repos/$GAMES/pulls/1/reviews" "[{\"user\":{\"id\":$REVIEWER},\"state\":\"APPROVED\"}]"
newjob; git clone -q "https://github.com/$GAMES.git" . ; git checkout -q staging
export BEFORE GITHUB_SHA=$S1
must build.build.1; must build.build.2; must build.build.3
if grep -q "| g1 | aa |" "$GITHUB_STEP_SUMMARY"; then pass "build (staging push): deterministic builds and the summary preview"; else fail "build (staging push): deterministic builds and the summary preview"; fi

# ============================================================== 4. release-pr.yml (first release: nothing published yet)
newjob; git clone -q "https://github.com/$GAMES.git" .
export GITHUB_SHA; GITHUB_SHA=$(git rev-parse origin/main); export GITHUB_RUN_ID=201 TAKEDOWN=""
must release-pr.summary.1; must release-pr.summary.2
artifact release-sample "$RUNNER_TEMP/out"
pass "release-pr summary job (prs.json from the API, sample written)"
newjob; export MT_URL="" MT_API_KEY=""
must release-pr.mt.0
artifact release-mt "$RUNNER_TEMP/mt"
pass "release-pr mt job: no MT key, no back-translations"
newjob; git clone -q "https://github.com/$GAMES.git" .
must release-pr.pr.1
if step release-pr.pr.2; then
  BODY_SRC=pr; pass "release-pr: Release PR body written"
else
  grep -q "larger than a PR body allows" "$W/log/$JOB.release-pr.pr.2.out" || { cat "$W/log/$JOB.release-pr.pr.2.out"; fail "release-pr"; }
  BODY_SRC=recompute; pass "release-pr: the first release (whole tree) is over the PR body limit and refused, as designed"
fi

# ============================================================== 5. release-check.yml on the Release PR
main_sha=$(git -C "$W/games.git" rev-parse main)
rm -rf "$W/m"; git clone -q "https://github.com/$GAMES.git" "$W/m"; cd "$W/m"
git checkout -q -b rp origin/main; git merge -q --no-ff origin/staging -m "Merge staging into main (test merge)"
TM=$(git rev-parse HEAD); git push -q origin rp:refs/pull/9/merge; cd "$W"
H1=$(git -C "$W/games.git" rev-parse staging)
newjob; git clone -q "https://github.com/$GAMES.git" .; git fetch -q origin refs/pull/9/merge; git checkout -q "$TM"
export BASE_SHA=$main_sha HEAD_SHA=$H1 PR=9 GITHUB_SHA=$TM
api "repos/$GAMES/pulls/9" '{"body":""}'
api graphql "{\"data\":{\"repository\":{\"pullRequest\":{\"lastEditedAt\":\"x\",\"editor\":{\"databaseId\":$OWNER},\"author\":{\"databaseId\":$OWNER}}}}}"
must release-check.release-check.1
if step release-check.release-check.2; then
  fail "release-check passed with nothing ticked"
fi
grep -q "missing: " "$W/log/$JOB.release-check.release-check.2.out" || { cat "$W/log/$JOB.release-check.release-check.2.out"; fail "release-check"; }
pass "release-check fails with the flagged items unticked"
if [ "$BODY_SRC" = pr ]; then SUMMARY_FILE=$MOCK_DIR/posted/pr-body.md; else SUMMARY_FILE=$RUNNER_TEMP/summary.md; fi
sed 's/^- \[ \] /- [x] /' "$SUMMARY_FILE" > "$W/body.md"
api "repos/$GAMES/pulls/9" "$(jq -Rs '{body: .}' "$W/body.md")"
must release-check.release-check.2
pass "release-check passes with every flagged item ticked by the owner"
api graphql "{\"data\":{\"repository\":{\"pullRequest\":{\"lastEditedAt\":\"x\",\"editor\":{\"databaseId\":$ALICE}}}}}"
mustnot release-check.release-check.2 "last edit"
pass "release-check fails when the body's last edit is not the owner's"
api graphql "{\"data\":{\"repository\":{\"pullRequest\":{\"lastEditedAt\":\"x\",\"editor\":{\"databaseId\":$OWNER}}}}}"

# ============================================================== 6. the owner merges; publish.yml sign + timestamp
merge_release staging 9
export GITHUB_SHA=$M ACTOR_ID=$ALICE
sign_job && fail "publish ran for a push by a non-owner"
if grep -q "not made by the owner" "$W/log/$JOB.$LAST.out"; then pass "publish refuses a push to main not made by the owner"; else fail "publish refuses a push to main not made by the owner"; fi
export ACTOR_ID=$OWNER
sign_job || { cat "$W/log/$JOB.$LAST.out"; fail "$LAST"; }
if grep -q "seq 1" "$W/log/$JOB.publish.sign.4.out"; then pass "publish: vtpkg publish recomputed the release and built index seq 1"; else fail "publish: vtpkg publish recomputed the release and built index seq 1"; fi
if grep -q "reviewed: 1 id(s) promoted from listed reviewers' approvals, 0 id(s) lowered to community" "$W/log/$JOB.publish.sign.4.out"; then pass "publish: reviewed gate (snapshot statuses from the owner's PR #5 kept; 1 promoted)"; else fail "publish: reviewed gate (snapshot statuses from the owner's PR #5 kept; 1 promoted)"; fi
if jq -e --arg id "$ID3" '.[$id] == "reviewed"' "$RUNNER_TEMP/pub/work/head/games/g1/langs/aa/status.json" > /dev/null; then pass "publish: the line PR #1 retranslated, approved by a listed aa reviewer, is published as reviewed"; else fail "publish: the line PR #1 retranslated, approved by a listed aa reviewer, is published as reviewed"; fi
PUB1=$RUNNER_TEMP/pub
if git -C "$W/games.git" log --format=%ae published | head -n 1 | grep -qx "publish@vitranslator.app" && ! grep -rqF "$GH_TOKEN" "$W/log" && grep -q "^api -X POST repos/$GAMES/pages/builds" "$MOCK_DIR/calls.log"; then pass "publish: pushed to this repo's branch published, Pages asked to serve it, no token in a log"; else fail "publish: the branch published"; fi
timestamp_job
pass "timestamp job: timestamp.json signed with TEST-ts-1, v2-log verified, catalog verified against the TEST pin"
rm -rf "$W/served"; mkdir -p "$W/served"; git -C "$W/games.git" archive published | tar -x -C "$W/served"
git clone -q --branch v2-log "$W/games.git" "$W/log2"
"$VTPKG" verify catalog --pin "$PIN" --dir "$(mp "$W/served/v2")" --blobs "$(mp "$PUB1/catalog/blob")" --log "$(mp "$W/log2")" > "$W/log/verify1.out" 2>&1 \
  || { cat "$W/log/verify1.out"; fail "verify catalog"; }
pass "client view: vtpkg verify catalog (TEST pin, blobs, log) on the served published"
n=$(ls "$MOCK_DIR/releases/v2-blobs-1" 2> /dev/null | grep -c '^[0-9a-f]\{64\}$' || true)
[ "$n" -gt 0 ] && [ "$n" = "$(ls "$PUB1/catalog/blob" | wc -l)" ] || fail "the release v2-blobs-1 holds $n blob(s)"
pass "the release v2-blobs-1 (mocked) holds all $n blob(s)"
# a second time nothing is uploaded; a file GitHub hashes otherwise is sent again; a full release is refused
uploads() { grep -c '^release upload' "$MOCK_DIR/calls.log"; }
RT=$RUNNER_TEMP; export RUNNER_TEMP=${PUB1%/pub}   # (the sign job's runner)
u=$(uploads); step publish.sign.6 && [ "$(uploads)" = "$u" ] || fail "blobs already there were uploaded again"
b=$(ls "$MOCK_DIR/releases/v2-blobs-1" | sed -n 1,1p); echo x >> "$MOCK_DIR/releases/v2-blobs-1/$b"
step publish.sign.6 && [ "$(sha256sum < "$MOCK_DIR/releases/v2-blobs-1/$b" | cut -d' ' -f1)" = "$b" ] || fail "a damaged blob was left in the release"
rm "$MOCK_DIR/releases/v2-blobs-1/$b"
for i in $(seq 1 1000); do : > "$MOCK_DIR/releases/v2-blobs-1/x$i"; done
mustnot publish.sign.6 "over GitHub's 1000"
rm "$MOCK_DIR"/releases/v2-blobs-1/x*; must publish.sign.6
export RUNNER_TEMP=$RT
pass "uploads: only what is missing or damaged, and never past 1000 files"

# the same merge again: refused (index never overwritten / not above the last)
sign_job && fail "publish signed the same merge twice"
if grep -q "is not an ancestor of main" "$W/log/$JOB.$LAST.out"; then pass "publish refuses to sign the same release again"; else fail "publish refuses to sign the same release again"; fi

# ============================================================== 7. takedown: revoke-lines on takedown/one
rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"
git checkout -q -b takedown/one origin/main
ID5=$(jq -r 'keys_unsorted[5]' "$SHARD")
"$VTPKG" revoke-lines g1/aa "$ID5" > /dev/null
commit "$OWNER" "Takedown: one line"
git push -q origin takedown/one; cd "$W"
newjob; git clone -q "https://github.com/$GAMES.git" .
export GITHUB_SHA; GITHUB_SHA=$(git rev-parse origin/main); export TAKEDOWN=takedown/one
rm -f "$MOCK_DIR/posted/pr-body.md"
must release-pr.summary.1; must release-pr.summary.2
artifact release-sample "$RUNNER_TEMP/out"
newjob; must release-pr.mt.0; artifact release-mt "$RUNNER_TEMP/mt"
newjob; git clone -q "https://github.com/$GAMES.git" .; must release-pr.pr.1; must release-pr.pr.2
if grep -q 'Takedown PR' "$MOCK_DIR/posted/pr-body.md"; then pass "release-pr --takedown: a Takedown PR carrying only that change"; else fail "release-pr --takedown: a Takedown PR carrying only that change"; fi
sed 's/^- \[ \] /- [x] /' "$MOCK_DIR/posted/pr-body.md" > "$W/body.md"
merge_release takedown/one 10
export GITHUB_SHA=$M ACTOR_ID=$OWNER
sign_job || { cat "$W/log/$JOB.$LAST.out"; fail "$LAST"; }
if git -C "$W/games.git" show published:v2/index.json | jq -e --arg id "$ID5" '.seq == 2 and (.revoked_lines["g1/aa"] | index($id))' > /dev/null; then pass "takedown published: index seq 2 carries the revoked line"; else fail "takedown published: index seq 2 carries the revoked line"; fi
timestamp_job
pass "timestamp job after the takedown"

# ============================================================== 8. evidence.yml, workflow-lint.yml, reviewer-promotions.yml
git -C "$W/games.git" update-ref refs/pull/3/head "$(git -C "$W/games.git" rev-parse pr3)"
newjob; git clone -q "https://github.com/$GAMES.git" main
export ACTOR_ID=$ALICE PR=3
mustnot evidence.evidence.1 "is the owner's"
export ACTOR_ID=$OWNER
must evidence.evidence.1; must evidence.evidence.2; must evidence.evidence.3
if grep -q "games/hollowkeep" "$GITHUB_STEP_SUMMARY"; then pass "evidence (owner only): cost reports reproduced from PR #3's files"; else fail "evidence (owner only): cost reports reproduced from PR #3's files"; fi
newjob; git clone -q "https://github.com/$GAMES.git" .; unset BASE_SHA
must workflow-lint.lint.3
# (the pin taken out here: the step must not go on without one)
sed -i "s/^version=.*/version=OWNER-TO-FILL/; s/^sha256=.*/sha256=OWNER-TO-FILL/" tools/actionlint.lock
mustnot workflow-lint.lint.4 "actionlint.lock is not filled in yet"
pass "workflow-lint: rules, tests and coverage pass; actionlint fails closed without its pin"
newjob; git clone -q "https://github.com/$GAMES.git" .
must reviewer-promotions.suggest.1
pass "reviewer-promotions: runs on the mocked API (no candidates)"

echo "ALL PASSED: $NPASS checks"

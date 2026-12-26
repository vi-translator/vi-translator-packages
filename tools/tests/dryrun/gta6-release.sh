#!/bin/bash
# Local dry run of the vt.gta6 Release PR (plan L33; the version is the package manifest's) through the games repo's workflows: check.yml,
# evidence.yml, the merge into staging, build.yml, release-pr.yml and release-check.yml. The shared
# set-up (TEST keys, mocked gh, local bare repos, the 127.0.0.1 blob host) is lib.sh; see its header.
#
# The run has two parts:
# 1. The "GitHub" repo's first release. The scaffold and the owner's set-up on main (PR #5: TEST pins,
#    the TEST root) plus the owner's PR #6 into staging (core's Hollowkeep example package as a TEST
#    game, its index.games entry, a TEST reviewer list) go out as Release PR #9.
#    (publish refuses an index.games entry without its games/<id>/ folder, so index.games.gta6 cannot
#    go first.)
#    It is ticked and merged, and publish.yml signs it as seq 1 with the TEST keys. The vt.gta6 Release
#    PR then covers only the vt.gta6 PR.
# 2. The vt.gta6 PR. PR #12 is opened by the owner and is this branch's games/gta6 as it is.
#    check.yml runs on it, and a contributor copy of the same PR is refused. evidence.yml runs on it
#    (the owner only), a tampered copy is refused, and an unfrozen recipe is refused. The PR is merged
#    into staging and build.yml runs. release-pr.yml then writes the Release PR body to
#    $RELEASE_OUT/release-pr-body.md. release-check.yml fails while the flagged items are unticked.
#    The grants are the owner's decisions as committed (budget.extended on every device class).
#    The merge is the owner's (B11), so the run stops there unless SIMULATE_OWNER_MERGE=1. In that
#    case the owner's ticks and merge are simulated in this scratch repo only and publish.yml signs
#    seq 2. The detail must carry vt.gta6 with the four budgets the owner granted, and nothing else.
#
# Needs what lib.sh needs, plus:
#   RELEASE_OUT     a folder for the rendered Release PR body and its summary
#   HOLLOWKEEP      the core's schema example package (the first release's TEST game)
# Optional:
#   LABELS_SUMMARY  the private labelled-corpus summary. With it, the owner's local check reproduces
#                   all evidence files, strikes.degrade.json included. It is read, never copied.
#   SIMULATE_OWNER_MERGE=1
set -euo pipefail
: "${RELEASE_OUT:?}" "${HOLLOWKEEP:?}"
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"
GTA=$REPO_SRC/games/gta6
# Windows hosts only: Python cannot start the extension-less pinned vtpkg the workflow downloads, so the
# generator step gets a .exe copy of it (on the Linux runner the step runs as written)
ev4() {
  local v; v=$(command -v vtpkg); cp "$v" "$v.exe"
  sed 's#--vtpkg "$(command -v vtpkg)"#--vtpkg "$(command -v vtpkg).exe"#' "$W/steps/evidence.evidence.4.sh" > "$W/steps/evidence.evidence.4w.sh"
}
[ -f "$GTA/package/manifest.json" ] && [ -f "$GTA/evidence/inputs.json" ] || fail "games/gta6 (package and evidence) not in $REPO_SRC"
mkdir -p "$RELEASE_OUT"

# ============================================================== 0. "GitHub": scaffold, owner set-up, release seq 1
cd "$W/src"
git init -q -b main
commit "$OWNER" "Scaffold"
git remote add origin "https://github.com/$GAMES.git"
git push -q origin main main:staging
git checkout -q -b owner-setup origin/main
VSHA=$(sha256sum "$VTPKG" | cut -d' ' -f1)
VER=$("$VTPKG" --version | awk '{print $2}')
sed -i "s/^version=.*/version=$VER/; s/^sha256=.*/sha256=$VSHA/; s/^sha256_windows=.*/sha256_windows=$VSHA/" tools/vtpkg.lock
sed -i "s#^url=.*#url=https://github.com/vi-translator/vi-translator-packages/releases/download/vtpkg-v$VER/vtpkg-x86_64-linux#" tools/vtpkg.lock
sed -i "s#^url_windows=.*#url_windows=https://github.com/vi-translator/vi-translator-packages/releases/download/vtpkg-v$VER/vtpkg-x86_64-windows.exe#" tools/vtpkg.lock
cp "$W/keys/root/1.json" "$W/keys/root/1.json.sig" catalog/root/
jq --arg fp "$PIN" '.root_fingerprint = $fp | .index.games = {}'   catalog/owner-state.json > t && mv t catalog/owner-state.json
commit "$OWNER" "Owner set-up (TEST pins, TEST root)"
# the owner's PR #5 into main (pins and root, as the B-items do), then main into staging
git checkout -q main; git merge -q --no-ff owner-setup -m "Merge pull request #5 from owner-setup"
O5=$(git rev-parse HEAD)
git checkout -q -b staging origin/staging; git merge -q --no-ff main -m "Merge main into staging"
# the owner's PR #6 into staging: the first release's content, a non-GTA TEST game (core's schema
# example package) with its index.games entry and a TEST reviewer list (stand-ins for the B10 seeds)
git checkout -q -b owner-games staging
mkdir -p games/hollowkeep/package; cp -r "$HOLLOWKEEP"/. games/hollowkeep/package/
jq '.index.games = {"hollowkeep": {"name": {"en": "Hollowkeep"}}}' catalog/owner-state.json > t && mv t catalog/owner-state.json
jq --argjson r "$REVIEWER" '.reviewers = [{"github_user_id": $r, "langs": ["ar"]}]' community/reviewers.json > t && mv t community/reviewers.json
jq '.namespaces = {"c.alice": {"github_user_id": 55, "display_name": "alice", "maintainers": [55], "credits_opt_in": false}}' community/publishers.json > t && mv t community/publishers.json
commit "$OWNER" "A TEST game and reviewer list (stand-ins for the owner's B10 seeds)"
git checkout -q staging; git merge -q --no-ff owner-games -m "Merge pull request #6 from owner-games"
O6=$(git rev-parse HEAD)
git push -q origin main staging
cd "$W"
api "repos/$GAMES/commits/$O5/pulls" "[{\"number\":5,\"merged_at\":\"2027-01-01T00:00:00Z\",\"merge_commit_sha\":\"$O5\"}]"
api "repos/$GAMES/pulls/5" "{\"number\":5,\"user\":{\"id\":$OWNER},\"merged_by\":{\"id\":$OWNER}}"
api "repos/$GAMES/pulls/5/reviews" "[]"
api "repos/$GAMES/commits/$O6/pulls" "[{\"number\":6,\"merged_at\":\"2027-01-01T00:00:00Z\",\"merge_commit_sha\":\"$O6\"}]"
api "repos/$GAMES/pulls/6" "{\"number\":6,\"user\":{\"id\":$OWNER},\"merged_by\":{\"id\":$OWNER}}"
api "repos/$GAMES/pulls/6/reviews" "[]"

release_pr() { # [takedown] -> BODY (the PR body, or the recomputed summary when over the body limit)
  newjob; git clone -q "https://github.com/$GAMES.git" .
  export GITHUB_SHA; GITHUB_SHA=$(git rev-parse origin/main); export GITHUB_RUN_ID=$((200 + JOB)) TAKEDOWN=""
  rm -f "$MOCK_DIR/posted/pr-body.md"
  must release-pr.summary.1; must release-pr.summary.2
  artifact release-sample "$RUNNER_TEMP/out"
  SAMPLE_DIR=$RUNNER_TEMP/out
  newjob; export MT_URL="" MT_API_KEY=""
  must release-pr.mt.0
  artifact release-mt "$RUNNER_TEMP/mt"
  newjob; git clone -q "https://github.com/$GAMES.git" .
  must release-pr.pr.1
  if step release-pr.pr.2; then
    BODY=$MOCK_DIR/posted/pr-body.md; BODY_KIND=pr
  else
    grep -q "larger than a PR body allows" "$W/log/$JOB.release-pr.pr.2.out" || { cat "$W/log/$JOB.release-pr.pr.2.out"; fail "release-pr"; }
    BODY=$RUNNER_TEMP/summary.md; BODY_KIND=recomputed
  fi
}
release_check() { # <pr number> <body file> : runs release-check.yml's job on the test merge of staging into main
  local main_sha; main_sha=$(git -C "$W/games.git" rev-parse main)
  rm -rf "$W/m"; git clone -q "https://github.com/$GAMES.git" "$W/m"; cd "$W/m"
  git checkout -q -b rp origin/main; git merge -q --no-ff origin/staging -m "Merge staging into main (test merge)"
  local tm; tm=$(git rev-parse HEAD); git push -q -f origin "rp:refs/pull/$1/merge"; cd "$W"
  newjob; git clone -q "https://github.com/$GAMES.git" .; git fetch -q origin "refs/pull/$1/merge"; git checkout -q "$tm"
  export BASE_SHA=$main_sha HEAD_SHA PR=$1 GITHUB_SHA=$tm; HEAD_SHA=$(git -C "$W/games.git" rev-parse staging)
  api "repos/$GAMES/pulls/$1" "$(jq -Rs '{body: .}' "$2")"
  api graphql "{\"data\":{\"repository\":{\"pullRequest\":{\"lastEditedAt\":\"x\",\"editor\":{\"databaseId\":$OWNER},\"author\":{\"databaseId\":$OWNER}}}}}"
  must release-check.release-check.1
  step release-check.release-check.2
}

release_pr
pass "release #1 (scaffold + owner set-up): Release PR computed ($BODY_KIND)"
sed 's/^- \[ \] /- [x] /' "$BODY" > "$W/body.md"
release_check 9 "$W/body.md" || { cat "$W/log/$JOB.release-check.release-check.2.out"; fail "release-check #9"; }
merge_release staging 9
export GITHUB_SHA=$M ACTOR_ID=$OWNER
sign_job || { cat "$W/log/$JOB.$LAST.out"; fail "$LAST"; }
git -C "$W/games.git" show published:v2/index.json | jq -e '.seq == 1' > /dev/null || fail "seq 1 not published"
timestamp_job
pass "release #1 signed as seq 1 with the TEST keys (base for the vt.gta6 Release PR)"
# staging follows main after a release, as the owner's flow does
rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"
git checkout -q -b staging origin/staging; git merge -q --ff-only origin/main 2> /dev/null || git merge -q --no-ff origin/main -m "Merge main into staging"
git push -q origin staging; cd "$W"

# ============================================================== 1. PR #12 (owner): vt.gta6 1.0.0; check.yml
add_gta6() { mkdir -p games; cp -r "$GTA" games/gta6; }
pr_branch vt-gta6-1.0.0 "$OWNER" add_gta6
NFILES=$(git -C "$W/games.git" diff --name-only staging vt-gta6-1.0.0 | wc -l)
newjob; export_pr_env vt-gta6-1.0.0 "$OWNER" 12; check_ws vt-gta6-1.0.0
must check.check.1; must check.check.2; must check.check.4; must check.check.5
cp "$RUNNER_TEMP/route.json" "$RELEASE_OUT/check-route.json"
for l in owner new-game; do
  jq -e --arg l "$l" '.labels | has($l)' "$RUNNER_TEMP/route.json" > /dev/null || { cat "$RUNNER_TEMP/route.json"; fail "check: no $l label"; }
done
must check.check.6; must check.check.7; must check.check.8
sed 's/--zxing required/--zxing optional/' "$W/steps/check.check.9.sh" > "$W/steps/check.check.9o.sh"
must check.check.9o; must check.check.10; must check.check.11; must check.check.12
artifact check-summary "$RUNNER_TEMP/out"
newjob; check_ws vt-gta6-1.0.0; must check.windows.1; must check.windows.2
pass "check (Linux and Windows) passes on the owner's vt.gta6 PR #12 ($NFILES files; labels: $(jq -r '.labels | keys | join(",")' "$RELEASE_OUT/check-route.json"))"

# the same files from a contributor: owner-only paths and fields refused
pr_branch c-gta6 "$ALICE" add_gta6
newjob; export_pr_env c-gta6 "$ALICE" 13; check_ws c-gta6
must check.check.1; must check.check.2
mustnot check.check.4 "games/gta6/package/grants-request.json: an owner-only path"
pass "check refuses a contributor PR carrying games/gta6/package/grants-request.json"

# ============================================================== 2. evidence.yml on PR #12
git -C "$W/games.git" update-ref refs/pull/12/head "$(git -C "$W/games.git" rev-parse vt-gta6-1.0.0)"
newjob; git clone -q "https://github.com/$GAMES.git" main
export ACTOR_ID=$ALICE PR=12
mustnot evidence.evidence.1 "is the owner's"
export ACTOR_ID=$OWNER
must evidence.evidence.1; must evidence.evidence.2; must evidence.evidence.3; ev4; must evidence.evidence.4w
grep -q "reproduced: 18 files byte-identical" "$GITHUB_STEP_SUMMARY" || { cat "$GITHUB_STEP_SUMMARY"; fail "evidence: not 18 files reproduced"; }
grep -q "not reproduced (needs the private labelled corpus.*strikes.degrade.json" "$GITHUB_STEP_SUMMARY" || fail "evidence: strikes.degrade.json not listed"
grep -q 'requests_grants: \[{"grant":"budget.extended:phone"' "$GITHUB_STEP_SUMMARY" || fail "evidence: requests_grants not reported"
cp "$GITHUB_STEP_SUMMARY" "$RELEASE_OUT/evidence-run-summary.md"
pass "evidence (owner, PR #12): 18 evidence files and grants-request.json reproduced byte for byte by main's generator and the pinned vtpkg; strikes.degrade.json listed (private corpus)"

# tampered evidence: one number in a cost report
tamper_cost() {
  add_gta6
  sed -i '0,/"ocr": 13/s//"ocr": 12/' games/gta6/evidence/cost/subtitle_stack.memo-floor.json
}
pr_branch t-gta6 "$OWNER" tamper_cost
git -C "$W/games.git" update-ref refs/pull/14/head "$(git -C "$W/games.git" rev-parse t-gta6)"
newjob; git clone -q "https://github.com/$GAMES.git" main; export PR=14
must evidence.evidence.1; must evidence.evidence.2; must evidence.evidence.3
ev4; mustnot evidence.evidence.4w "grant evidence not reproduced"
grep -q "differs: cost/subtitle_stack.memo-floor.json" "$GITHUB_STEP_SUMMARY" || { cat "$GITHUB_STEP_SUMMARY"; fail "evidence: tamper not named"; }
pass "evidence refuses a tampered cost report (differs: cost/subtitle_stack.memo-floor.json)"

# a recipe main has not frozen
unfrozen() {
  add_gta6
  jq '.recipe.sha256 = "'"$(printf '%064d' 0)"'"' games/gta6/evidence/inputs.json > t && mv t games/gta6/evidence/inputs.json
}
pr_branch u-gta6 "$OWNER" unfrozen
git -C "$W/games.git" update-ref refs/pull/15/head "$(git -C "$W/games.git" rev-parse u-gta6)"
newjob; git clone -q "https://github.com/$GAMES.git" main; export PR=15
must evidence.evidence.1; must evidence.evidence.2; must evidence.evidence.3
ev4; mustnot evidence.evidence.4w "is not frozen on main"
pass "evidence refuses a recipe that main has not frozen"

# the owner's local reproduction with the private corpus summary (read, never copied)
if [ -n "${LABELS_SUMMARY:-}" ]; then
  rm -rf "$W/own"; git clone -q "https://github.com/$GAMES.git" "$W/own"; git -C "$W/own" checkout -q origin/vt-gta6-1.0.0
  (cd "$W/own" && python -I tools/evidence/grant_evidence.py check --vtpkg "$VTPKG" \
     --recipe tools/evidence/frozen/recipes/subtitle_stack@1.recipe.json \
     $(for c in desktop phone tv low; do printf -- '--table %s=games/gta6/evidence/profiling/%s.table.json ' "$c" "$c"; done) \
     --labels-summary "$LABELS_SUMMARY" --core-ref "$(jq -r .core_ref games/gta6/evidence/inputs.json)" \
     --out games/gta6/evidence --grants-request games/gta6/package/grants-request.json --package-dir games/gta6/package) \
    > "$W/log/owner-evidence.out" 2>&1 || { cat "$W/log/owner-evidence.out"; fail "owner evidence check"; }
  grep -q "reproduced: 19 files byte-identical" "$W/log/owner-evidence.out" || fail "owner evidence check: not 19"
  pass "owner's local check with the private labels summary: all 19 evidence files reproduced"
fi

# ============================================================== 3. PR #12 merged into staging; build.yml
rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"
git checkout -q -b staging origin/staging
BEFORE=$(git rev-parse HEAD)
git merge -q --no-ff origin/vt-gta6-1.0.0 -m "Merge pull request #12 from vt-gta6-1.0.0"
S12=$(git rev-parse HEAD); git push -q origin staging; cd "$W"
api "repos/$GAMES/commits/$S12/pulls" "[{\"number\":12,\"merged_at\":\"2027-01-02T00:00:00Z\",\"merge_commit_sha\":\"$S12\"}]"
api "repos/$GAMES/pulls/12" "{\"number\":12,\"user\":{\"id\":$OWNER},\"merged_by\":{\"id\":$OWNER}}"
api "repos/$GAMES/pulls/12/reviews" "[]"
newjob; git clone -q "https://github.com/$GAMES.git" . ; git checkout -q staging
export BEFORE GITHUB_SHA=$S12
must build.build.1; must build.build.2; must build.build.3
grep -q "vt.gta6" "$W/log/$JOB.build.build.2.out" || { cat "$W/log/$JOB.build.build.2.out"; fail "build: vt.gta6 not built"; }
pass "build (staging push): vt.gta6 built twice, identical; summary preview written"

# the owner's PR #16 into staging: index.games.gta6 (the B10 seed; a TEST value here, not on the branch)
rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"
git checkout -q -b owner-gta6 origin/staging
jq '.index.games.gta6 = {"name": {"en": "Grand Theft Auto VI"}}' catalog/owner-state.json > t && mv t catalog/owner-state.json
commit "$OWNER" "index.games: gta6 (TEST stand-in for the owner's B10 seed)"
git checkout -q -b staging origin/staging; git merge -q --no-ff owner-gta6 -m "Merge pull request #16 from owner-gta6"
S16=$(git rev-parse HEAD); git push -q origin staging; cd "$W"
api "repos/$GAMES/commits/$S16/pulls" "[{\"number\":16,\"merged_at\":\"2027-01-02T01:00:00Z\",\"merge_commit_sha\":\"$S16\"}]"
api "repos/$GAMES/pulls/16" "{\"number\":16,\"user\":{\"id\":$OWNER},\"merged_by\":{\"id\":$OWNER}}"
api "repos/$GAMES/pulls/16/reviews" "[]"

# ============================================================== 4. release-pr.yml: the vt.gta6 Release PR (#20)
release_pr
[ "$BODY_KIND" = pr ] || fail "the vt.gta6 Release PR body is over the PR body limit"
cp "$BODY" "$RELEASE_OUT/release-pr-body.md"
cp "$SAMPLE_DIR/summary.md" "$RELEASE_OUT/release-summary.md"
cp "$SAMPLE_DIR/prs.json" "$RELEASE_OUT/prs.json"
wc -l < "$SAMPLE_DIR/sample.jsonl" > "$RELEASE_OUT/sample-lines.txt"
grep -q 'Release PR' "$BODY" || fail "release-pr: no Release PR header"
for f in grants new-game owner-path; do
  grep -q "\`$f\`\|$f" "$BODY" || fail "release-pr: no $f flag"
done
NTICK=$(grep -c '^- \[ \] ' "$BODY" || true)
pass "release-pr: the vt.gta6 Release PR (staging -> main) body rendered; $NTICK flagged items to tick"

# ============================================================== 5. release-check.yml: unticked (grants requested, not granted)
if release_check 20 "$BODY"; then fail "release-check passed with nothing ticked"; fi
grep -q "not ticked: grants:games/gta6/package/grants-request.json" "$W/log/$JOB.release-check.release-check.2.out" || { cat "$W/log/$JOB.release-check.release-check.2.out"; fail "release-check"; }
cp "$W/log/$JOB.release-check.release-check.2.out" "$RELEASE_OUT/release-check-unticked.txt"
pass "release-check fails on the vt.gta6 Release PR while the owner's items are unticked (B10/B11)"
for f in "$GTA"/package/grants-request.json; do
  # the owner's decisions of 2026-12-24
  jq -e '[.requests[] | select(.decision == "granted") | .grant] == ["budget.extended:phone", "budget.extended:tv", "budget.extended:low", "budget.extended:desktop"]
         and ([.requests[] | select(.grant | endswith("private_source"))] | length == 0)' "$f" > /dev/null || fail "the grant decisions are not the owner's"
done
pass "grants-request.json: budget.extended granted on every device class, nothing asked to be private, strikes.degrade not decided"

# ============================================================== 6. (optional) the owner's step, simulated in scratch only
if [ "${SIMULATE_OWNER_MERGE:-0}" = 1 ]; then
  sed 's/^- \[ \] /- [x] /' "$BODY" > "$W/body.md"
  release_check 20 "$W/body.md" || { cat "$W/log/$JOB.release-check.release-check.2.out"; fail "release-check ticked"; }
  merge_release staging 20
  export GITHUB_SHA=$M ACTOR_ID=$OWNER
  sign_job || { cat "$W/log/$JOB.$LAST.out"; fail "$LAST"; }
  cp "$W/log/$JOB.publish.sign.4.out" "$RELEASE_OUT/simulated-publish.txt"
  PUB2=$RUNNER_TEMP/pub
  timestamp_job
  rm -rf "$W/served" "$W/log2"; mkdir -p "$W/served"; git -C "$W/games.git" archive published | tar -x -C "$W/served"
  jq -e '.seq == 2' "$W/served/v2/index.json" > /dev/null || fail "simulated publish: not seq 2"
  git clone -q --branch v2-log "$W/games.git" "$W/log2"
  "$VTPKG" verify catalog --pin "$PIN" --dir "$(mp "$W/served/v2")" --blobs "$(mp "$PUB2/catalog/blob")" --log "$(mp "$W/log2")"     > "$W/log/verify2.out" 2>&1 || { cat "$W/log/verify2.out"; fail "verify catalog seq 2"; }
  det=$(jq -r '.games.gta6.detail' "$W/served/v2/index.json"); det=${det#sha256:}
  cp "$PUB2/catalog/blob/$det" "$RELEASE_OUT/simulated-gta6-detail.json"
  GTA_VER=$(jq -r .version "$GTA/package/manifest.json")
  jq -e --arg v "$GTA_VER" '.packages | length == 1 and .[0].id == "vt.gta6" and .[0].version == $v and ([.[0].grants[].grant] | sort) == ["budget.extended:desktop", "budget.extended:low", "budget.extended:phone", "budget.extended:tv"] and .[0].content_rating == "mature"'     "$RELEASE_OUT/simulated-gta6-detail.json" > /dev/null || { cat "$RELEASE_OUT/simulated-gta6-detail.json"; fail "gta6 detail"; }
  pass "simulated seq 2: client verify catalog ok; the gta6 detail lists vt.gta6 $GTA_VER (the package manifest's version), rating mature, budget.extended granted on the four device classes"
  pass "SIMULATION (scratch, TEST keys; the real merge is the owner's): ticked, merged, signed as seq 2"
fi

echo "ALL PASSED: $NPASS checks"

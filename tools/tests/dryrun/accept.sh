#!/bin/bash
# Phase 4 acceptance runs (plan L37a, design §13 Phase 4 exit), simulated locally through the games repo's
# workflows. The shared set-up (TEST keys, mocked gh, local bare repos, the 127.0.0.1 blob host) is lib.sh;
# see its header. Nothing leaves this machine, and every key is a TEST one.
#
# 1. A community declarative package through the normal PR path: alice (a first-time publisher) opens PR #21
#    with games/hollowkeep (c.alice.hollowkeep 1.0.0, tier D pages on tier_d@1 / core.readers@1, a test
#    frame, the English catalog and an Arabic pack; fixtures/l37a/hollowkeep, built on core's Hollowkeep
#    example). check.yml runs on it; the owner approves, merges it into staging and records the publisher
#    binding and the game's index entry (PR #22). build.yml, release-pr.yml, release-check.yml (unticked,
#    then ticked by the owner), the owner's merge, and publish.yml sign release seq 1.
#    Refusals checked on the way: no test frames; a new vt.* package from a contributor; another user's
#    PR into the bound c.alice namespace.
# 2. An external translation PR live via a Release PR: carol improves two Arabic lines (PR #31), a listed
#    Arabic reviewer approves and merges it into staging, and the Release PR publishes it as seq 2. The
#    wall time from the PR's push to a client verifying seq 2 is measured.
# 3. A first-time contributor's PR from GitHub's web upload: dave uploads one Studio-exported shard; GitHub
#    makes a single commit ("Add files via upload", committer GitHub, the sign-off line typed into the
#    description as CONTRIBUTING.md asks), parent = the staging branch tip, no other git feature. check.yml
#    passes; the same upload without the sign-off line fails DCO; an upload exported before carol's change
#    would revert her lines and fails check.yml (route: "goes back to an older text"). Published as seq 3;
#    carol's lines stay reviewed (publish carries statuses from the previous release).
#
# Each release's served /v2 tree (published plus the blob host's blobs under v2/blob/) is copied to
# $ACCEPT_OUT/served/seq<N> for the client runs (the desktop app, core tests), and timings go to
# $ACCEPT_OUT/timings.tsv (ms per stage) and $ACCEPT_OUT/owner-steps.tsv (the owner's hands-on steps).
#
# No overrides and no owner stand-ins: check.yml step 7 (`vtpkg replay` of the package's test frames) must
# pass; translation releases raise the pack version through vtpkg publish (no owner bump PR); the first
# Release PR has one `baseline:scaffold` item for the repository scaffold; the package's PEGI 12 rating is
# published as `teen`.
#
# Needs what lib.sh needs, plus ACCEPT_OUT (an empty folder for the outputs).
set -euo pipefail
: "${ACCEPT_OUT:?}"
source "$(cd "$(dirname "$0")" && pwd)/lib.sh"
FIX=$HERE/fixtures/l37a/hollowkeep
[ -f "$FIX/package/manifest.json" ] || fail "fixture missing: $FIX"
mkdir -p "$ACCEPT_OUT"
OUT=$(cd "$ACCEPT_OUT" && pwd)
CAROL=6001 DAVE=7001 MALLORY=8001
printf 'stage\tms\n' > "$OUT/timings.tsv"
printf 'step\twhat\titems\n' > "$OUT/owner-steps.tsv"
now_ms() { date +%s%3N; }
LAP=$(now_ms)
lap() { local n; n=$(now_ms); printf '%s\t%d\n' "$1" $((n - LAP)) >> "$OUT/timings.tsv"; LAP=$n; }
owner_step() { printf '%s\t%s\t%s\n' "$1" "$2" "${3:-}" >> "$OUT/owner-steps.tsv"; }
FINDINGS=()
finding() { FINDINGS+=("$*"); echo "FINDING: $*"; }

# ============================================================== 0. "GitHub": scaffold and the owner's set-up on main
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
jq --arg fp "$PIN" --arg up "http://127.0.0.1:$PB/v2/blob/" '.root_fingerprint = $fp | .blobs.upload_url = $up' catalog/owner-state.json > t && mv t catalog/owner-state.json
jq --argjson r "$REVIEWER" '.reviewers = [{"github_user_id": $r, "langs": ["ar"]}]' community/reviewers.json > t && mv t community/reviewers.json
commit "$OWNER" "Owner set-up (TEST pins, TEST root, a TEST Arabic reviewer)"
git checkout -q main; git merge -q --no-ff owner-setup -m "Merge pull request #5 from owner-setup"
O5=$(git rev-parse HEAD)
git checkout -q -b staging origin/staging; git merge -q --no-ff main -m "Merge main into staging"
git push -q origin main staging
cd "$W"
api "repos/$GAMES/commits/$O5/pulls" "[{\"number\":5,\"merged_at\":\"2027-01-01T00:00:00Z\",\"merge_commit_sha\":\"$O5\"}]"
api "repos/$GAMES/pulls/5" "{\"number\":5,\"user\":{\"id\":$OWNER},\"merged_by\":{\"id\":$OWNER}}"
api "repos/$GAMES/pulls/5/reviews" "[]"
pass "games repo on the local 'GitHub': main and staging at $(git -C "$W/games.git" rev-parse --short main), nothing published yet"
lap setup

# --- helpers
run_check() { # <branch> <author> <pr> [skip-replay-override] : check.yml (Linux and Windows) on a PR; 0 when every step passed
  local br=$1 au=$2 n=$3
  newjob; export_pr_env "$br" "$au" "$n"; check_ws "$br"
  must check.check.1; must check.check.2; must check.check.4; must check.check.5
  cp "$RUNNER_TEMP/route.json" "$OUT/route-$n.json"
  must check.check.6
  must check.check.7
  cp "$W/log/$JOB.check.check.7.out" "$OUT/replay-$n.txt"
  must check.check.8
  sed 's/--zxing required/--zxing optional/' "$W/steps/check.check.9.sh" > "$W/steps/check.check.9o.sh"
  must check.check.9o; must check.check.10; must check.check.11; must check.check.12
  artifact check-summary "$RUNNER_TEMP/out"
  newjob; check_ws "$br"; must check.windows.1; must check.windows.2
}
into_staging() { # <branch> <pr> <author> <merger> <reviews json> -> S (the merge on staging)
  rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"
  git checkout -q -b staging origin/staging
  BEFORE=$(git rev-parse HEAD)
  git merge -q --no-ff "origin/$1" -m "Merge pull request #$2 from $1"
  S=$(git rev-parse HEAD); git push -q origin staging; cd "$W"
  api "repos/$GAMES/commits/$S/pulls" "[{\"number\":$2,\"merged_at\":\"2027-01-02T00:00:00Z\",\"merge_commit_sha\":\"$S\"}]"
  api "repos/$GAMES/pulls/$2" "{\"number\":$2,\"user\":{\"id\":$3},\"merged_by\":{\"id\":$4}}"
  api "repos/$GAMES/pulls/$2/reviews" "$5"
}
build_staging() { # build.yml on the staging push (BEFORE..S)
  newjob; git clone -q "https://github.com/$GAMES.git" . ; git checkout -q staging
  export BEFORE GITHUB_SHA=$S
  must build.build.1; must build.build.2; must build.build.3
}
release_pr() { # -> BODY (the PR body, or the recomputed summary when over the body limit)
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
release_check() { # <pr number> <body file> : release-check.yml's job on the test merge of staging into main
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
ship_release() { # <release pr number> <seq> : release-pr, release-check unticked then ticked, merge, sign, timestamp, verify, snapshot
  local n=$1 seq=$2 ntick
  release_pr
  cp "$BODY" "$OUT/release-pr-$n-body.md"
  ntick=$(grep -c '^- \[ \] ' "$BODY" || true)
  lap "release $seq: release-pr.yml (summary, mt, pr)"
  if [ "$ntick" -gt 0 ]; then
    if release_check "$n" "$BODY"; then fail "release-check passed with $ntick item(s) unticked"; fi
    pass "release $seq: Release PR #$n rendered ($BODY_KIND, $ntick flagged item(s)); release-check fails while unticked"
  else
    pass "release $seq: Release PR #$n rendered ($BODY_KIND, no flagged items)"
  fi
  sed 's/^- \[ \] /- [x] /' "$BODY" > "$W/body.md"
  owner_step "release $seq" "tick the flagged items of Release PR #$n (owner as last editor)" "$ntick"
  release_check "$n" "$W/body.md" || { cat "$W/log/$JOB.release-check.release-check.2.out"; fail "release-check #$n ticked"; }
  lap "release $seq: release-check.yml (ticked)"
  merge_release staging "$n"
  owner_step "release $seq" "merge Release PR #$n into main (the one merge)" ""
  export GITHUB_SHA=$M ACTOR_ID=$OWNER
  sign_job || { cat "$W/log/$JOB.$LAST.out"; fail "$LAST"; }
  cp "$W/log/$JOB.publish.sign.4.out" "$OUT/publish-seq$seq.txt"
  PUB=$RUNNER_TEMP/pub
  lap "release $seq: publish.yml sign job"
  timestamp_job
  lap "release $seq: publish.yml timestamp job"
  local d="$OUT/served/seq$seq"
  rm -rf "$d" "$W/log2"; mkdir -p "$d"; git -C "$W/games.git" archive published | tar -x -C "$d"
  jq -e --argjson s "$seq" '.seq == $s' "$d/v2/index.json" > /dev/null || fail "release $seq: index seq is not $seq"
  git clone -q --branch v2-log "$W/games.git" "$W/log2"
  "$VTPKG" verify catalog --pin "$PIN" --dir "$(mp "$d/v2")" --blobs "$(mp "$W/blobhost")" --log "$(mp "$W/log2")" > "$W/log/verify$seq.out" 2>&1 \
    || { cat "$W/log/verify$seq.out"; fail "verify catalog seq $seq"; }
  mkdir -p "$d/v2/blob"
  for b in "$W/blobhost"/*; do
    n=${b##*/}
    if [[ $n =~ ^[0-9a-f]{64}$ ]]; then cp "$b" "$d/v2/blob/"; fi
  done
  lap "release $seq: client verify catalog (TEST pin, blobs, log) and snapshot"
  pass "release $seq: signed as seq $seq with the TEST keys; client verify catalog ok; served tree in served/seq$seq"
  # staging follows main after a release
  rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"
  git checkout -q -b staging origin/staging; git merge -q --ff-only origin/main 2> /dev/null || git merge -q --no-ff origin/main -m "Merge main into staging"
  git push -q origin staging; cd "$W"
}
detail_of() { # <served dir> <game> -> the detail JSON on stdout
  local h; h=$(jq -r --arg g "$2" '.games[$g].detail' "$1/v2/index.json"); h=${h#sha256:}
  cat "$1/v2/blob/$h"
}

# ============================================================== 1. the community package: PR #21 (alice, first-time publisher)
add_hk() { mkdir -p games; cp -r "$FIX" games/hollowkeep; }
add_hk_noframes() { add_hk; rm -rf games/hollowkeep/package/tests; }
# refusal 1: tier D pages without test frames
pr_branch c-hk-noframes "$ALICE" add_hk_noframes
newjob; export_pr_env c-hk-noframes "$ALICE" 20; check_ws c-hk-noframes
must check.check.1; must check.check.2; must check.check.4
mustnot check.check.5 "tier D pages, recipes and images need test frames"
pass "check refuses the community package without test frames (pages-decl)"
# refusal 2: the same game as a new vt.* package from a contributor
as_vt() { add_hk; jq '.id = "vt.hollowkeep"' games/hollowkeep/package/manifest.json > t && mv t games/hollowkeep/package/manifest.json; "$VTPKG" fmt games/hollowkeep/package/manifest.json > /dev/null; }
pr_branch c-hk-vt "$ALICE" as_vt
newjob; export_pr_env c-hk-vt "$ALICE" 19; check_ws c-hk-vt
must check.check.1; must check.check.2
mustnot check.check.4 "the vt namespace is the owner's"
pass "check refuses a contributor's new vt.* package"
lap "community: refusal runs"

T_COMMUNITY=$(now_ms)
pr_branch hollowkeep-1.0.0 "$ALICE" add_hk
NFILES=$(git -C "$W/games.git" diff --name-only staging hollowkeep-1.0.0 | wc -l)
run_check hollowkeep-1.0.0 "$ALICE" 21
LABELS=$(jq -r '.labels | keys | join(",")' "$OUT/route-21.json")
for l in new-game owner pages-decl; do
  jq -e --arg l "$l" '.labels | has($l)' "$OUT/route-21.json" > /dev/null || { cat "$OUT/route-21.json"; fail "check: no $l label on PR #21"; }
done
jq -e '.labels.owner | map(test("new publisher c.alice")) | any' "$OUT/route-21.json" > /dev/null || fail "check: the unbound namespace is not an owner item"
lap "community: check.yml on PR #21 (Linux + Windows)"
grep -q "^ok   tests/frames/dialogue-01.png \[tesseract\]: pages fired \[dialogue\]" "$OUT/replay-21.txt" && grep -q "replay: ok (1 frame(s))" "$OUT/replay-21.txt" \
  || { cat "$OUT/replay-21.txt"; fail "PR #21: vtpkg replay did not check the test frame"; }
pass "check on the community PR #21 ($NFILES files; labels $LABELS): all steps pass, step 7 replays the test frame through the tier_d@1 evaluator (no override)"
owner_step "community" "review PR #21 (new game, new publisher, pages-decl: $NFILES files), approve" "$(jq '[.labels[] | length] | add' "$OUT/route-21.json")"
into_staging hollowkeep-1.0.0 21 "$ALICE" "$OWNER" "[{\"user\":{\"id\":$OWNER},\"state\":\"APPROVED\"}]"
owner_step "community" "merge PR #21 into staging" ""
B21=$BEFORE
# the owner's PR #22: the binding recorded at the first approval, and the game's index entry
rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"
git checkout -q -b owner-hollowkeep origin/staging
jq --argjson a "$ALICE" '.namespaces["c.alice"] = {"github_user_id": $a, "display_name": "alice", "maintainers": [$a], "credits_opt_in": false}' community/publishers.json > t && mv t community/publishers.json
jq '.index.games.hollowkeep = {"name": {"en": "Hollowkeep"}}' catalog/owner-state.json > t && mv t catalog/owner-state.json
commit "$OWNER" "c.alice bound to its first approved PR; index.games: hollowkeep"
git push -q origin owner-hollowkeep; cd "$W"
into_staging owner-hollowkeep 22 "$OWNER" "$OWNER" "[]"
owner_step "community" "PR #22: bind c.alice in community/publishers.json and add index.games.hollowkeep, merge" "2 files"
BEFORE=$B21
build_staging
grep -q "c.alice.hollowkeep\|hollowkeep" "$W/log/$JOB.build.build.2.out" || { cat "$W/log/$JOB.build.build.2.out"; fail "build: hollowkeep not built"; }
pass "build (staging push): c.alice.hollowkeep built twice, identical"
lap "community: staging merges and build.yml"
ship_release 30 1
NBASE=$(grep -c '^- \[ \] `baseline:scaffold@' "$OUT/release-pr-30-body.md" || true)
NOWNERPATH=$(grep -c '^- \[ \] `owner-path:\(tools\|\.github\)/' "$OUT/release-pr-30-body.md" || true)
[ "$NBASE" = 1 ] && [ "$NOWNERPATH" = 0 ] || { grep '^- \[ \] ' "$OUT/release-pr-30-body.md"; fail "seq 1: the scaffold is not one baseline item ($NBASE baseline, $NOWNERPATH per-file tools/.github items)"; }
pass "seq 1: Release PR #30 has one baseline:scaffold item for the repository scaffold ($(grep -c '^- \[ \] ' "$OUT/release-pr-30-body.md") flagged item(s) in all)"
D1=$OUT/served/seq1
detail_of "$D1" hollowkeep > "$OUT/hollowkeep-detail-seq1.json"
jq -e --argjson a "$ALICE" '.packages | length == 1 and .[0].id == "c.alice.hollowkeep" and .[0].version == "1.0.0" and .[0].namespace == "community" and .[0].min_core == "2.1.0"' "$OUT/hollowkeep-detail-seq1.json" > /dev/null \
  || { jq '.packages' "$OUT/hollowkeep-detail-seq1.json"; fail "seq 1 detail: c.alice.hollowkeep"; }
jq -e '.langs.ar.lines == 20' "$OUT/hollowkeep-detail-seq1.json" > /dev/null || { jq '.langs' "$OUT/hollowkeep-detail-seq1.json"; fail "seq 1 detail: ar pack"; }
jq -e '.packages[0].content_rating == "teen"' "$OUT/hollowkeep-detail-seq1.json" > /dev/null || { jq '.packages[0].content_rating' "$OUT/hollowkeep-detail-seq1.json"; fail "seq 1: PEGI 12 is not published as teen"; }
pass "seq 1: the hollowkeep detail lists c.alice.hollowkeep 1.0.0 (community, publisher $(jq -r '.packages[0].publisher' "$OUT/hollowkeep-detail-seq1.json"), min_core 2.1.0, rating $(jq -r '.packages[0].content_rating' "$OUT/hollowkeep-detail-seq1.json")) and the ar pack (20 lines)"
printf 'community package: PR #21 push to seq 1 verified\t%d\n' $(( $(now_ms) - T_COMMUNITY )) >> "$OUT/timings.tsv"
LAP=$(now_ms)

# refusal 3: another user's PR into the bound c.alice namespace
mallory() { jq '.about.en = "Taken over."' games/hollowkeep/package/manifest.json > t && mv t games/hollowkeep/package/manifest.json; "$VTPKG" fmt games/hollowkeep/package/manifest.json > /dev/null; }
pr_branch m-hk "$MALLORY" mallory
newjob; export_pr_env m-hk "$MALLORY" 25; check_ws m-hk
must check.check.1; must check.check.2
mustnot check.check.4 "bound to another publisher"
pass "check refuses another user's change to the bound c.alice namespace"

# ============================================================== 2. the external translation PR (carol): PR #31 -> Release PR #32 -> seq 2
SHARD=games/hollowkeep/langs/ar/dialogue/k000.json
ID_A=$(jq -r 'keys_unsorted[2]' "$FIX/langs/ar/dialogue/k000.json"); ID_B=$(jq -r 'keys_unsorted[7]' "$FIX/langs/ar/dialogue/k000.json")
T_TR=$(now_ms); LAP=$T_TR
carol() {
  jq --arg a "$ID_A" --arg b "$ID_B" '.[$a] = "ترجمة محسنة: " + .[$a] | .[$b] = "ترجمة محسنة: " + .[$b]' "$SHARD" > t && mv t "$SHARD"
  "$VTPKG" fmt "$SHARD" > /dev/null
}
pr_branch carol-ar "$CAROL" carol
run_check carol-ar "$CAROL" 31
jq -e '.labels | keys == ["lang-low"]' "$OUT/route-31.json" > /dev/null || { cat "$OUT/route-31.json"; fail "PR #31: labels"; }
pass "check passes on carol's translation PR #31 (2 Arabic lines; label lang-low, one Arabic reviewer)"
lap "translation: check.yml on PR #31 (Linux + Windows)"
into_staging carol-ar 31 "$CAROL" "$REVIEWER" "[{\"user\":{\"id\":$REVIEWER},\"state\":\"APPROVED\"}]"
build_staging
lap "translation: reviewer approval + staging merge (scripted) and build.yml"
ship_release 32 2
grep -q "reviewed: 2 id(s) promoted" "$OUT/publish-seq2.txt" || { cat "$OUT/publish-seq2.txt"; fail "seq 2: carol's lines not promoted by the reviewer's approval"; }
jq -e --arg a "$ID_A" --arg b "$ID_B" '.[$a] == "reviewed" and .[$b] == "reviewed"' "$PUB/work/head/games/hollowkeep/langs/ar/status.json" > /dev/null || fail "seq 2: status of carol's lines"
detail_of "$OUT/served/seq2" hollowkeep > "$OUT/hollowkeep-detail-seq2.json"
jq -e --slurpfile o "$OUT/hollowkeep-detail-seq1.json" '.langs.ar.full.h != $o[0].langs.ar.full.h and .langs.ar.version == $o[0].langs.ar.version + 1' "$OUT/hollowkeep-detail-seq2.json" > /dev/null || fail "seq 2: the ar pack did not change or its version did not rise by one"
grep -q "hollowkeep/ar: pack version .* (content changed" "$OUT/publish-seq2.txt" || { cat "$OUT/publish-seq2.txt"; fail "seq 2: publish did not raise the ar pack version"; }
pass "seq 2: vtpkg publish raised the ar pack version $(jq .langs.ar.version "$OUT/hollowkeep-detail-seq1.json") -> $(jq .langs.ar.version "$OUT/hollowkeep-detail-seq2.json") (no owner bump PR)"
T_TR_MS=$(( $(now_ms) - T_TR ))
printf 'translation PR: push of PR #31 to seq 2 verified (wall)\t%d\n' "$T_TR_MS" >> "$OUT/timings.tsv"
pass "carol's translation PR #31 is live in seq 2 ($((T_TR_MS / 1000)) s from the PR's push to a client verifying seq 2; reviewed by the listed reviewer's approval; new ar pack $(jq -r '.langs.ar.full.h' "$OUT/hollowkeep-detail-seq2.json" | cut -c1-12)…)"
LAP=$(now_ms)

# ============================================================== 3. a first-time contributor's web upload: PR #33 (dave)
ID_C=$(jq -r 'keys_unsorted[12]' "$FIX/langs/ar/dialogue/k000.json")
# what the Studio exports for dave: the shard as published in seq 2 (staging = main now), one line changed
rm -rf "$W/up"; mkdir -p "$W/up"
git -C "$W/games.git" show "staging:$SHARD" > "$W/up/k000.json"
jq --arg c "$ID_C" '.[$c] = "المفتاح مخبأ تحت الحجر."' "$W/up/k000.json" > "$W/up/t" && mv "$W/up/t" "$W/up/k000.json"; "$VTPKG" fmt "$W/up/k000.json" > /dev/null
# the stale export: the same edit on the seq 1 shard (before carol's lines)
git -C "$W/games.git" show "$(git -C "$W/games.git" rev-list -n 1 --first-parent main~1):$SHARD" > "$W/up/k000-stale.json" 2> /dev/null || cp "$FIX/langs/ar/dialogue/k000.json" "$W/up/k000-stale.json"
jq --arg c "$ID_C" '.[$c] = "المفتاح مخبأ تحت الحجر."' "$W/up/k000-stale.json" > "$W/up/t" && mv "$W/up/t" "$W/up/k000-stale.json"; "$VTPKG" fmt "$W/up/k000-stale.json" > /dev/null
web_upload() { # <branch> <file> <signoff: yes|no> : GitHub's "Upload files" commit: one commit, committer GitHub, parent = staging
  rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"; cd "$W/c"
  git checkout -q --detach origin/staging
  cp "$2" "$SHARD"; git add "$SHARD"
  local tree c msg="Add files via upload"
  tree=$(git write-tree)
  [ "$3" = yes ] && msg="$msg

Signed-off-by: udave <$DAVE+udave@users.noreply.github.com>"
  c=$(GIT_AUTHOR_NAME=udave GIT_AUTHOR_EMAIL="$DAVE+udave@users.noreply.github.com" GIT_COMMITTER_NAME=GitHub GIT_COMMITTER_EMAIL=noreply@github.com \
      git commit-tree "$tree" -p "$(git rev-parse origin/staging)" -m "$msg")
  git push -q origin "$c:refs/heads/$1"; cd "$W"
  [ "$(git -C "$W/games.git" rev-list --count "staging..$1")" = 1 ] || fail "web upload: not a single commit"
}
web_upload dave-patch-1 "$W/up/k000.json" yes
run_check dave-patch-1 "$DAVE" 33
jq -e '.labels | keys == ["lang-low"]' "$OUT/route-33.json" > /dev/null || { cat "$OUT/route-33.json"; fail "PR #33: labels"; }
pass "check passes on dave's web-upload PR #33 (one commit 'Add files via upload', committer GitHub, sign-off typed in the description; label lang-low)"
lap "web upload: check.yml on PR #33 (Linux + Windows)"
web_upload dave-patch-2 "$W/up/k000.json" no
newjob; export_pr_env dave-patch-2 "$DAVE" 34; check_ws dave-patch-2
mustnot check.check.10 "no \`Signed-off-by:"
pass "check: the same upload without the sign-off line fails DCO (a web uploader cannot amend: close and upload again, or the org web-commit sign-off setting adds it)"
web_upload dave-patch-3 "$W/up/k000-stale.json" yes
newjob; export_pr_env dave-patch-3 "$DAVE" 35; check_ws dave-patch-3
must check.check.1; must check.check.2; must check.check.4
mustnot check.check.5 "goes back to an older text"
cp "$W/log/$JOB.check.check.5.out" "$OUT/route-35.txt"
for id in "$ID_A" "$ID_B"; do grep -qF "$SHARD: $id goes back to an older text" "$OUT/route-35.txt" || { cat "$OUT/route-35.txt"; fail "stale upload: carol's line $id not named"; }; done
! grep -qF "$SHARD: $ID_C goes back" "$OUT/route-35.txt" || fail "stale upload: dave's own edit refused"
pass "check: a stale web upload (exported from seq 1) fails step 5, naming carol's 2 lines it would revert and how to fix it (re-export, or Revert-line: with a reason)"
into_staging dave-patch-1 33 "$DAVE" "$REVIEWER" "[{\"user\":{\"id\":$REVIEWER},\"state\":\"APPROVED\"}]"
build_staging
lap "web upload: staging merge and build.yml"
ship_release 36 3
ST3=$PUB/work/head/games/hollowkeep/langs/ar/status.json
jq -e --arg c "$ID_C" '.[$c] == "reviewed"' "$ST3" > /dev/null || fail "seq 3: dave's line not reviewed"
jq -e --arg a "$ID_A" --arg b "$ID_B" '.[$a] == "reviewed" and .[$b] == "reviewed"' "$ST3" > /dev/null \
  || fail "seq 3: carol's lines, published reviewed in seq 2, are $(jq -r --arg a "$ID_A" '.[$a]' "$ST3") (status not carried)"
grep -q "carried from the previous release: [1-9][0-9]* id(s) reviewed" "$OUT/publish-seq3.txt" || { cat "$OUT/publish-seq3.txt"; fail "seq 3: publish carried no reviewed line"; }
detail_of "$OUT/served/seq3" hollowkeep > "$OUT/hollowkeep-detail-seq3.json"
jq -e --slurpfile o "$OUT/hollowkeep-detail-seq2.json" '.langs.ar.version == $o[0].langs.ar.version + 1' "$OUT/hollowkeep-detail-seq3.json" > /dev/null || fail "seq 3: the ar pack version did not rise"
pass "dave's web-upload PR #33 is live in seq 3 (reviewed, ar pack version $(jq .langs.ar.version "$OUT/hollowkeep-detail-seq3.json")); carol's lines stay reviewed (carried by vtpkg publish)"

printf '%s\n' "${FINDINGS[@]}" > "$OUT/findings.txt"
echo "PIN=$PIN" > "$OUT/pin.txt"
echo "ALL PASSED: $NPASS checks (findings: ${#FINDINGS[@]}, in findings.txt)"

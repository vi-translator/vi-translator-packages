#!/bin/bash
# Shared set-up of the local workflow dry runs (dryrun.sh, plan L30; gta6-release.sh, plan L33); sourced,
# never run on its own. Nothing leaves this machine:
#
# - keys: the L19 TEST keys (`vt-catalog-fixture ci-keys`: TEST root v1, TEST-cat-1, TEST-ts-1; public
#   seeds, never real);
# - GitHub: `gh` mocked (ghmock.py: answers are files, posts are recorded); this repo
#   (its sources, `published` and `v2-log`) is a local bare repo reached through git `insteadOf`; raw.githubusercontent.com is answered from
#   the local repo; the pinned vtpkg "release download" is answered with $VTPKG, whose sha256 is
#   what the dry run's tools/vtpkg.lock pins, so the hash check really runs;
# - the blob host: blob_server.py on 127.0.0.1;
# - each workflow step's `run:` script is extracted from the YAML and run as GitHub runs it
#   (`bash -eo pipefail`, GITHUB_ENV / GITHUB_OUTPUT / GITHUB_PATH emulated); `uses:` steps are
#   simulated (checkout = a clone, upload-artifact = a copy).
#
# Needs: Git Bash, git, ssh-keygen, python with PyYAML, tesseract on PATH (optional), and
#   VTPKG       vtpkg with the L31 commands (vtpkg.exe)
#   FIXTURE     vt-catalog-fixture (vt-catalog-fixture.exe)
#   JQ_EXE      jq 1.7+ (jq.exe)
#   WORK        an empty scratch folder
# Optional: PORT_BLOBS (default 18631; the run stops if the port is taken).
# After sourcing, $W/src is a copy of this repo's files without games/*/ and tools/tests/dryrun (the
# scenario adds its own games), not yet a git repo.
set -euo pipefail
: "${VTPKG:?}" "${FIXTURE:?}" "${JQ_EXE:?}" "${WORK:?}"
HERE=$(cd "$(dirname "$0")" && pwd)
REPO_SRC=$(cd "$HERE/../../.." && pwd)
PB=${PORT_BLOBS:-18631}
mkdir -p "$WORK"
W=$(cd "$WORK" && pwd)
[ -z "$(ls -A "$W")" ] || { echo "WORK must be empty"; exit 1; }
mp() { cygpath -m "$1" 2> /dev/null || printf '%s' "$1"; }
NPASS=0
pass() { NPASS=$((NPASS + 1)); echo "PASS: $*"; }
fail() { echo "FAIL: $*"; exit 1; }
PIDS=()
cleanup() { for p in "${PIDS[@]}"; do kill "$p" 2> /dev/null || true; done; }
trap cleanup EXIT

OWNER=1194488 ALICE=5001 REVIEWER=77
GAMES=vi-translator/vi-translator-packages
export GITHUB_REPOSITORY=$GAMES OWNER_STATE=catalog/owner-state.json RESIGN_DAYS=10
export REMOTE=https://github.com/$GAMES.git
export PUBLISHED=https://raw.githubusercontent.com/$GAMES/published/v2
export MOCK_DIR=$W/gh JQ_EXE GH_TOKEN=TEST-token
mkdir -p "$W/bin" "$W/steps" "$MOCK_DIR/api" "$MOCK_DIR/artifacts"

# --- tools on PATH: jq, the gh / curl / sudo / install stand-ins, python3
cat > "$W/bin/jq" << EOF
#!/bin/bash
exec "$JQ_EXE" -b "\$@"
EOF
cat > "$W/bin/gh" << EOF
#!/bin/bash
exec python "$(mp "$HERE/ghmock.py")" "\$@"
EOF
cat > "$W/bin/python3" << 'EOF'
#!/bin/bash
exec python "$@"
EOF
cat > "$W/bin/sudo" << 'EOF'
#!/bin/bash
echo "sudo (dry run, not run): $*" >&2
EOF
cat > "$W/bin/install" << 'EOF'
#!/bin/bash
/usr/bin/install "$@" 2> /dev/null && exit 0
[ "$1" = -d ] || exit 1
for a in "$@"; do case "$a" in -*|700|755) ;; *) mkdir -p "$a" ;; esac; done
EOF
REAL_CURL=$(command -v curl)
cat > "$W/bin/curl" << EOF
#!/bin/bash
# raw.githubusercontent.com (the published index) from the local repo; the pinned vtpkg release
# download from \$VTPKG; everything else (the blob host on 127.0.0.1) is real curl
out=""; url=""; wfmt=""
for ((i = 1; i <= \$#; i++)); do
  case "\${!i}" in
    -o) j=\$((i + 1)); out=\${!j} ;;
    -w) j=\$((i + 1)); wfmt=\${!j} ;;
    https://*|http://*) url=\${!i} ;;
  esac
done
case "\$url" in
  https://raw.githubusercontent.com/$GAMES/published/*)
    rel=\${url#*/published/}
    if git -C "$W/games.git" show "published:\$rel" > "\$out" 2> /dev/null; then code=200; else rm -f "\$out"; code=404; fi
    [ -z "\$wfmt" ] || printf '%s' "\$code"
    [ "\$code" = 200 ] || [ -n "\$wfmt" ] ;;
  https://github.com/vi-translator/vi-translator-packages/releases/download/vtpkg-v*)
    cp "$VTPKG" "\$out" ;;
  https://github.com/$GAMES/releases/download/v2-blobs-*)
    f="$MOCK_DIR/releases/\${url#*/releases/download/}"
    [ -f "\$f" ] || exit 22
    if [ -n "\$out" ]; then cp "\$f" "\$out"; else cat "\$f"; fi ;;
  https://*) echo "curl (dry run): no network: \$url" >&2; exit 6 ;;
  *) exec "$REAL_CURL" "\$@" ;;
esac
EOF
chmod +x "$W/bin"/*
export PATH="$W/bin:$PATH"
TESS=$(command -v tesseract || true)
[ -n "$TESS" ] || [ ! -x "/c/Program Files/Tesseract-OCR/tesseract.exe" ] || export PATH="$PATH:/c/Program Files/Tesseract-OCR"

# --- the step scripts
python - "$REPO_SRC" "$W/steps" << 'EOF'
import os, sys, yaml
src, out = sys.argv[1:3]
d = os.path.join(src, ".github", "workflows")
for n in sorted(os.listdir(d)):
    wf = yaml.safe_load(open(os.path.join(d, n), encoding="utf-8"))
    for job, j in wf["jobs"].items():
        for i, s in enumerate(j["steps"]):
            if "run" in s:
                assert "${{" not in s["run"], (n, s.get("name"))
                open(os.path.join(out, "%s.%s.%d.sh" % (n[:-4], job, i)), "w", newline="\n").write(s["run"])
EOF
echo "steps: $(ls "$W/steps" | wc -l)"

JOB=0
newjob() { # a fresh runner: RUNNER_TEMP, GITHUB_* files, PATH without earlier GITHUB_PATH entries
  JOB=$((JOB + 1))
  export RUNNER_TEMP; RUNNER_TEMP=$(mp "$W/rt/$JOB")
  mkdir -p "$W/rt/$JOB" "$W/ws/$JOB"
  export GITHUB_ENV=$W/rt/$JOB.env GITHUB_OUTPUT=$W/rt/$JOB.out GITHUB_PATH=$W/rt/$JOB.path GITHUB_STEP_SUMMARY=$W/rt/$JOB.summary
  : > "$GITHUB_ENV"; : > "$GITHUB_PATH"; : > "$GITHUB_STEP_SUMMARY"
  export PATH=$BASE_PATH
  cd "$W/ws/$JOB"
}
step() { # <workflow.job.index> : run like GitHub, then load GITHUB_ENV, GITHUB_PATH and outputs
  : > "$GITHUB_OUTPUT"
  local rc=0
  bash --noprofile --norc -eo pipefail "$W/steps/$1.sh" > "$W/log/$JOB.$1.out" 2>&1 || rc=$?
  while IFS='=' read -r k v; do [ -n "$k" ] && export "$k=$v"; done < "$GITHUB_ENV"
  while IFS= read -r p; do [ -n "$p" ] && export PATH="$(cygpath -u "$p" 2> /dev/null || echo "$p"):$PATH"; done < "$GITHUB_PATH"
  : > "$GITHUB_PATH"
  return $rc
}
must() { step "$1" || { cat "$W/log/$JOB.$1.out"; fail "$1"; }; }
mustnot() { # <step> <expected text>
  if step "$1"; then cat "$W/log/$JOB.$1.out"; fail "$1 passed, expected: $2"; fi
  grep -qF -- "$2" "$W/log/$JOB.$1.out" || { cat "$W/log/$JOB.$1.out"; fail "$1 failed without: $2"; }
}
out() { sed -n "s/^$1=//p" "$GITHUB_OUTPUT" | tail -n 1; }
api() { # <path> <json> : what GitHub's API answers
  local f="$MOCK_DIR/api/$(printf '%s' "$1" | tr '?=' '__').json"
  mkdir -p "$(dirname "$f")"
  printf '%s\n' "$2" > "$f"
}
artifact() { rm -rf "$MOCK_DIR/artifacts/$1"; mkdir -p "$MOCK_DIR/artifacts/$1"; cp -r "$2"/. "$MOCK_DIR/artifacts/$1/"; }
mkdir -p "$W/log"

# --- TEST keys
"$FIXTURE" ci-keys --out "$(mp "$W/keys")" > "$W/keys.out"
PIN=$(sed -n 's/^pin //p' "$W/keys.out")
[ -n "$PIN" ] || fail "ci-keys printed no pin"
pass "TEST keys: pin $PIN"

# --- git: the GitHub repo (sources, `published` and `v2-log`) as a local bare repo
git init -q --bare "$W/games.git"
git -C "$W/games.git" symbolic-ref HEAD refs/heads/main
export GIT_CONFIG_GLOBAL=$W/gitconfig GIT_CONFIG_NOSYSTEM=1
git config --global url."$(mp "$W/games.git")".insteadOf "https://github.com/$GAMES.git"
git config --global core.autocrlf false
git config --global init.defaultBranch main
git config --global user.name t
git config --global user.email t@t.invalid
git config --global commit.gpgsign false
BASE_PATH=$PATH

# --- the blob host (refuse a port another program already serves: its answers would be wrong)
if python -c "import socket,sys; s=socket.socket(); sys.exit(0 if s.connect_ex(('127.0.0.1', $PB)) == 0 else 1)"; then
  fail "port $PB is already in use; set PORT_BLOBS"
fi
echo "TEST-blob-token-$$" > "$W/blob-token"
python "$HERE/blob_server.py" --dir "$(mp "$W/blobhost")" --port "$PB" --token-file "$(mp "$W/blob-token")" > "$W/log/blob.log" 2>&1 &
PIDS+=($!)

# --- the scaffold copy (games come from the scenario)
mkdir "$W/src"
(cd "$REPO_SRC" && git ls-files -co --exclude-standard -z) | (cd "$REPO_SRC" && xargs -0 cp --parents -t "$W/src")
rm -rf "$W/src/tools/tests/dryrun"
find "$W/src/games" -mindepth 1 -maxdepth 1 -type d -exec rm -rf {} +

commit() { # <author id> <message> : a DCO-signed commit (author mapped to a TEST identity)
  git add -A
  GIT_AUTHOR_NAME="u$1" GIT_AUTHOR_EMAIL="$1+u$1@users.noreply.github.com" \
    git commit -q -m "$2" -m "Signed-off-by: u$1 <$1+u$1@users.noreply.github.com>"
}

# --- a pull request: the contributor's branch pushed, the workspace checked out as actions/checkout does
pr_branch() { # <name> <author> <change-fn> [unsigned]
  rm -rf "$W/c"; git clone -q "https://github.com/$GAMES.git" "$W/c"
  cd "$W/c"; git checkout -q -b "$1" origin/staging
  "$3"
  if [ "${4:-}" = unsigned ]; then
    git add -A; GIT_AUTHOR_NAME="u$2" GIT_AUTHOR_EMAIL="$2+u$2@users.noreply.github.com" git commit -q -m "change, no sign-off"
  else
    commit "$2" "Contribution $1"
  fi
  git push -q origin "$1"
  cd "$W"
}
check_ws() { # <branch> : the `pr` checkout of check.yml (full history, origin = the repo)
  git clone -q "https://github.com/$GAMES.git" pr
  git -C pr checkout -q "origin/$1"
}
export_pr_env() { # <branch> <author> <pr number>
  export BASE_SHA HEAD_SHA AUTHOR_ID=$2 PR=$3
  BASE_SHA=$(git -C "$W/games.git" rev-parse staging); HEAD_SHA=$(git -C "$W/games.git" rev-parse "$1")
}

# --- the owner's merge to main, and publish.yml's two jobs
merge_release() { # <head ref> <pr number> -> M (the merge on main)
  rm -rf "$W/m"; git clone -q "https://github.com/$GAMES.git" "$W/m"; cd "$W/m"
  git checkout -q main; git merge -q --no-ff "origin/$1" -m "Merge pull request #$2 from $1"
  M=$(git rev-parse HEAD); git push -q origin main; cd "$W"
  local h; h=$(git -C "$W/games.git" rev-parse "$M^2")
  api "repos/$GAMES/commits/$M/pulls" "[{\"number\":$2,\"merged_at\":\"x\",\"merge_commit_sha\":\"$M\",\"base\":{\"ref\":\"main\"}}]"
  api "repos/$GAMES/pulls/$2" "$(jq -Rs --arg m "$M" --arg h "$h" --arg ref "$1" --argjson o "$OWNER" --argjson n "$2" \
    '{number: $n, merged: true, merge_commit_sha: $m, base: {ref: "main"}, head: {sha: $h, ref: $ref}, user: {id: $o}, merged_by: {id: $o}, body: .}' "$W/body.md")"
  api "repos/$GAMES/commits/$h/check-runs?check_name=release-check" "{\"check_runs\":[{\"name\":\"release-check\",\"head_sha\":\"$h\",\"conclusion\":\"success\"}]}"
}
CATALOG_KEY_V=$(cat "$W/keys/TEST-cat-1.key"); TIMESTAMP_KEY_V=$(cat "$W/keys/TEST-ts-1.key")
sign_job() { # env: ACTOR_ID ; -> 0 when every step passed
  newjob; git clone -q "https://github.com/$GAMES.git" repo; git -C repo checkout -q "$GITHUB_SHA"
  export CATALOG_KEY=$CATALOG_KEY_V BLOB_UPLOAD_TOKEN TIMESTAMP_KEY=""
  BLOB_UPLOAD_TOKEN=$(cat "$W/blob-token")
  for s in 1 2 3 4 5 6 7; do step "publish.sign.$s" || { LAST=publish.sign.$s; return 1; }; done
}
timestamp_job() {
  newjob
  export CATALOG_KEY="" TIMESTAMP_KEY=$TIMESTAMP_KEY_V
  must publish.timestamp.0
  [ "$(out present)" = true ] || fail "timestamp: no index"
  git clone -q "https://github.com/$GAMES.git" repo
  must publish.timestamp.2; must publish.timestamp.3; must publish.timestamp.4
}


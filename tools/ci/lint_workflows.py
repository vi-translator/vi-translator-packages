#!/usr/bin/env python3
"""The workflow lint over .github/ of vi-translator-packages (design 10.3, T92; plan L30).

    python tools/ci/lint_workflows.py [repo-root]

workflow-lint.yml runs it from the PR's base, and check.yml runs it for any PR touching .github/**.
Fails (exit 1, one line per problem) on:
- a workflow file outside the known set (check, build, release-pr, release-check, publish,
  bot-comment, evidence, workflow-lint, reviewer-promotions), or a directory or repo-local action;
- `pull_request_target` anywhere;
- each workflow's triggers: check (pull_request), build (push to staging), release-pr (schedule,
  workflow_dispatch; every job gated on refs/heads/main), release-check (pull_request into main),
  publish (push to main, schedule; no workflow_dispatch), bot-comment (workflow_run; no checkout,
  no git fetch or clone), evidence (workflow_dispatch only), workflow-lint (push, pull_request),
  reviewer-promotions (schedule, workflow_dispatch);
- an action or reusable workflow not pinned by a full commit SHA, a `docker://` image without a
  digest, `secrets: inherit`, `actions/cache` (no caches shared with PR runs);
- the `catalog` / `timestamp` environments or their secrets (CATALOG_KEY, TIMESTAMP_KEY,
  BLOB_UPLOAD_TOKEN, TEST_CHANNEL_CODES) anywhere but publish.yml's `sign` / `timestamp` jobs;
  the `release-mt` environment or MT_API_KEY anywhere but
  release-pr.yml's `mt` job; any other `secrets.` in check, build, release-check, bot-comment,
  evidence and reviewer-promotions; an environment name computed by an expression;
- a workflow without top-level `permissions`, a job without `timeout-minutes` (20 at most for
  checks: check, release-check, bot-comment, workflow-lint, reviewer-promotions; 60 at most for
  builds: build, release-pr, publish, evidence).

Red-team additions (plan L37, T92):
- the `secrets` context used as a whole (`toJSON(secrets)`) or with a computed name
  (`secrets[format(...)]`), which would dodge the per-secret rules above;
- a duplicate key anywhere in a workflow (PyYAML keeps the last one, GitHub refuses the file: the lint
  must never judge a different document than the one GitHub reads);
- a runner other than a GitHub-hosted label (`ubuntu-*`, `windows-*`, `macos-*`): a self-hosted runner
  outlives a job, so a PR job could wait on it for the signing job;
- a job `container` or `services` image not pinned by a sha256 digest;
- `${{ ... }}` inside a `run:` script (expressions go through `env:`, never into the shell text);
- `write` permissions (or `write-all`) anywhere but the scopes listed in WRITES; top-level
  `permissions` must grant nothing (`{}`) or read only.

Needs PyYAML.
"""

import os
import re
import sys

import yaml

PINNED = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(/[^@\s]+)?@[0-9a-f]{40}$")
DOCKER_PINNED = re.compile(r"^docker://[^@\s]+@sha256:[0-9a-f]{64}$")
SECRET_RX = re.compile(r"secrets\s*\.\s*([A-Za-z_][A-Za-z0-9_]*)|secrets\s*\[\s*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]\s*\]")

# workflow -> (allowed triggers, max timeout)
WORKFLOWS = {
    "check.yml": ({"pull_request"}, 20),
    "build.yml": ({"push"}, 60),
    "release-pr.yml": ({"schedule", "workflow_dispatch"}, 60),
    "release-check.yml": ({"pull_request"}, 20),
    "publish.yml": ({"push", "schedule"}, 60),
    "bot-comment.yml": ({"workflow_run"}, 20),
    "evidence.yml": ({"workflow_dispatch"}, 60),
    "workflow-lint.yml": ({"push", "pull_request"}, 20),
    "reviewer-promotions.yml": ({"schedule", "workflow_dispatch"}, 20),
}
# environment -> (workflow, job)
ENVS = {"catalog": ("publish.yml", "sign"), "timestamp": ("publish.yml", "timestamp"), "release-mt": ("release-pr.yml", "mt")}
# secret -> allowed (workflow, job) pairs
SECRETS = {
    "CATALOG_KEY": {("publish.yml", "sign")},
    "BLOB_UPLOAD_TOKEN": {("publish.yml", "sign")},
    "TEST_CHANNEL_CODES": {("publish.yml", "sign")},
    "TIMESTAMP_KEY": {("publish.yml", "timestamp")},
    "MT_API_KEY": {("release-pr.yml", "mt")},
    "MT_URL": {("release-pr.yml", "mt")},
}
# (workflow, job) -> the permission scopes it may write (design 10.3: read-only GITHUB_TOKEN elsewhere)
WRITES = {
    ("bot-comment.yml", "comment"): {"pull-requests"},
    # (the signed files' own branches, the blob releases and the request to serve them)
    ("publish.yml", "sign"): {"contents", "pages"},
    ("publish.yml", "timestamp"): {"contents", "pages"},
    ("release-pr.yml", "pr"): {"contents", "pull-requests"},
    ("reviewer-promotions.yml", "suggest"): {"issues"},
}
HOSTED = re.compile(r"^(ubuntu|windows|macos)-(latest|[0-9]+(\.[0-9]+)?)(-arm|-arm64|-xlarge|-large)?$")
IMAGE_PINNED = re.compile(r"^[^@\s]+@sha256:[0-9a-f]{64}$")
EXPR = re.compile(r"\$\{\{(.*?)\}\}", re.S)
SECRET_OK = re.compile(r"secrets\s*(\.\s*[A-Za-z_][A-Za-z0-9_]*|\[\s*'[A-Za-z_][A-Za-z0-9_]*'\s*\]|\[\s*\"[A-Za-z_][A-Za-z0-9_]*\"\s*\])")
NO_SECRETS = {"check.yml", "build.yml", "release-check.yml", "bot-comment.yml", "evidence.yml", "reviewer-promotions.yml", "workflow-lint.yml"}


class Loader(yaml.SafeLoader):
    """SafeLoader without YAML 1.1 booleans, so the `on:` key stays the string "on", and refusing
    duplicate keys (GitHub refuses them; PyYAML would silently keep the last one)."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for k, _ in node.value:
            key = self.construct_object(k, deep=deep)
            try:
                dup = key in seen
            except TypeError:
                dup = False
            if dup:
                raise yaml.constructor.ConstructorError(None, None, "duplicate key %r" % (key,), k.start_mark)
            try:
                seen.add(key)
            except TypeError:
                pass
        return super().construct_mapping(node, deep=deep)


Loader.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:bool"]
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def triggers(doc):
    on = doc.get("on")
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {t: None for t in on if isinstance(t, str)}
    if isinstance(on, dict):
        return on
    return {}


def env_name(env):
    if isinstance(env, dict):
        env = env.get("name")
    return env if isinstance(env, str) else None


def secrets_in(obj):
    return {m.group(1) or m.group(2) for m in SECRET_RX.finditer(yaml.safe_dump(obj))}


def strings(obj, key=None):
    """(key, string) for every string value under obj, with the mapping key it sits under."""
    if isinstance(obj, str):
        yield key, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from strings(v, k)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v, key)


def computed_secrets(obj):
    """Expressions that use the `secrets` context other than as `secrets.NAME` / `secrets['NAME']`."""
    bad = []
    for key, text in strings(obj):
        exprs = [m.group(1) for m in EXPR.finditer(text)]
        if key == "if" and "${{" not in text:
            exprs.append(text)
        for e in exprs:
            for m in re.finditer(r"\bsecrets\b", e):
                if not SECRET_OK.match(e, m.start()):
                    bad.append(e.strip())
                    break
    return bad


def perm_writes(perms):
    """The scopes a `permissions` value writes; "*" for write-all."""
    if perms is None:
        return set()
    if isinstance(perms, str):
        return {"*"} if perms == "write-all" else set() if perms in ("read-all", "") else {"?" + perms}
    if isinstance(perms, dict):
        return {k for k, v in perms.items() if v == "write"} | {"?%s=%s" % (k, v) for k, v in perms.items() if v not in ("read", "write", "none")}
    return {"?"}


def lint_workflow(name, text):
    problems = []
    if name not in WORKFLOWS:
        return ["%s: not a known workflow of this repo (add it to tools/ci/lint_workflows.py first)" % name]
    allowed, max_t = WORKFLOWS[name]
    try:
        doc = yaml.load(text, Loader=Loader)
    except yaml.YAMLError as e:
        return ["%s: not valid YAML (%s)" % (name, str(e).splitlines()[0])]
    if not isinstance(doc, dict):
        return ["%s: not a workflow" % name]
    on = triggers(doc)
    if not on:
        problems.append("%s: no `on` triggers" % name)
    if "pull_request_target" in on:
        problems.append("%s: pull_request_target is forbidden" % name)
    extra = set(on) - allowed
    if extra:
        problems.append("%s: may run only on %s, not %s" % (name, ", ".join(sorted(allowed)), ", ".join(sorted(extra))))
    if "permissions" not in doc:
        problems.append("%s: no top-level permissions" % name)
    push = on.get("push") if isinstance(on.get("push"), dict) else {}
    if name == "publish.yml" and push.get("branches") != ["main"]:
        problems.append("%s: push must be limited to branches [main]" % name)
    if name == "build.yml" and push.get("branches") != ["staging"]:
        problems.append("%s: push must be limited to branches [staging]" % name)
    if name in ("publish.yml", "build.yml"):
        for k in ("tags", "paths", "branches-ignore", "tags-ignore", "paths-ignore"):
            if k in push:
                problems.append("%s: push.%s is not allowed" % (name, k))
    if name == "release-check.yml":
        pr = on.get("pull_request") if isinstance(on.get("pull_request"), dict) else {}
        if pr.get("branches") != ["main"]:
            problems.append("%s: pull_request must be limited to branches [main]" % name)
    outside = {k: v for k, v in doc.items() if k != "jobs"}
    for s in secrets_in(outside):
        problems.append("%s: secret %s named outside a job" % (name, s))
    for e in computed_secrets(doc):
        problems.append("%s: the secrets context used as a whole or by a computed name (%s)" % (name, e[:80]))
    if "permissions" in doc and perm_writes(doc.get("permissions")):
        problems.append("%s: top-level permissions must grant nothing or read only" % name)

    jobs = doc.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        problems.append("%s: no jobs" % name)
        jobs = {}
    for job_id, job in jobs.items():
        where = "%s: job %s" % (name, job_id)
        if not isinstance(job, dict):
            problems.append("%s: not a mapping" % where)
            continue
        uses = job.get("uses")
        if uses is not None:
            problems.append("%s: reusable workflows are not used in this repo" % where)
        ro = job.get("runs-on")
        if not (isinstance(ro, str) and HOSTED.match(ro)):
            problems.append("%s: runs-on must be one GitHub-hosted label (ubuntu-*, windows-*, macos-*), not %r" % (where, ro))
        c = job.get("container")
        images = [("container", c.get("image") if isinstance(c, dict) else c)] if c is not None else []
        for sid, sv in (job.get("services") or {}).items() if isinstance(job.get("services"), dict) else []:
            images.append(("service " + str(sid), sv.get("image") if isinstance(sv, dict) else sv))
        if job.get("services") is not None and not isinstance(job.get("services"), dict):
            problems.append("%s: services is not a mapping" % where)
        for what, img in images:
            if not (isinstance(img, str) and IMAGE_PINNED.match(img)):
                problems.append("%s: %s image %r is not pinned by a sha256 digest" % (where, what, img))
        extra_w = perm_writes(job.get("permissions")) - WRITES.get((name, job_id), set())
        if extra_w:
            problems.append("%s: may not write %s (read-only GITHUB_TOKEN)" % (where, ", ".join(sorted(extra_w))))
        t = job.get("timeout-minutes")
        if not isinstance(t, int) or isinstance(t, bool) or not 0 < t <= max_t:
            problems.append("%s: needs timeout-minutes between 1 and %d" % (where, max_t))
        if name == "release-pr.yml" and "refs/heads/main" not in str(job.get("if", "")):
            problems.append("%s: must be gated on github.ref == 'refs/heads/main'" % where)
        if "environment" in job:
            env = env_name(job["environment"])
            if env is None or "${{" in env:
                problems.append("%s: the environment must be a fixed name" % where)
            elif env in ENVS and ENVS[env] != (name, job_id):
                problems.append("%s: the %s environment belongs to %s job %s only" % (where, env, ENVS[env][0], ENVS[env][1]))
            elif env not in ENVS:
                problems.append("%s: unknown environment %s" % (where, env))
        for s in secrets_in(job):
            if s == "GITHUB_TOKEN":
                continue
            if name in NO_SECRETS:
                problems.append("%s: %s holds no secrets (%s)" % (where, name, s))
            elif s in SECRETS and (name, job_id) not in SECRETS[s]:
                problems.append("%s: %s may be named only in %s" % (where, s, " / ".join("%s job %s" % x for x in sorted(SECRETS[s]))))
            elif s not in SECRETS:
                problems.append("%s: unknown secret %s" % (where, s))
        steps = job.get("steps") or []
        if not isinstance(steps, list):
            problems.append("%s: steps is not a list" % where)
            steps = []
        for i, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            sw = "%s step %d" % (where, i + 1)
            if "${{" in str(step.get("run", "")):
                problems.append("%s: ${{ }} inside run: (pass it through env:)" % sw)
            if name == "bot-comment.yml":
                run = str(step.get("run", ""))
                if "actions/checkout" in str(step.get("uses", "")) or re.search(r"\bgit\s+(clone|fetch|checkout|pull)\b", run):
                    problems.append("%s: bot-comment.yml never checks out or fetches the repository" % sw)
            if "uses" not in step:
                continue
            u = step["uses"]
            if not isinstance(u, str):
                problems.append("%s: bad uses" % sw)
            elif u.startswith("./") or u.startswith(".\\"):
                problems.append("%s: repo-local action %s is forbidden" % (sw, u))
            elif u.startswith("docker://"):
                if not DOCKER_PINNED.match(u):
                    problems.append("%s: %s is not pinned by a sha256 digest" % (sw, u))
            elif not PINNED.match(u):
                problems.append("%s: %s is not pinned by a full commit SHA" % (sw, u))
            elif u.split("@")[0] == "actions/cache" or u.startswith("actions/cache/"):
                problems.append("%s: actions/cache is not used (no caches shared with PR runs)" % sw)
    if name == "publish.yml":
        if set(jobs) != {"sign", "timestamp"}:
            problems.append("%s: has exactly the sign and timestamp jobs" % name)
        for env, (wf, job_id) in ENVS.items():
            if wf == name and env_name((jobs.get(job_id) or {}).get("environment")) != env:
                problems.append("%s: job %s must run in the %s environment" % (name, job_id, env))
    return problems


def lint(root):
    gh = os.path.join(root, ".github")
    problems = []
    if os.path.isdir(os.path.join(gh, "actions")):
        problems.append(".github/actions: repo-local actions are forbidden")
    wf = os.path.join(gh, "workflows")
    names = sorted(os.listdir(wf)) if os.path.isdir(wf) else []
    for n in names:
        p = os.path.join(wf, n)
        if os.path.isdir(p):
            problems.append(".github/workflows/%s: a directory" % n)
            continue
        with open(p, encoding="utf-8") as f:
            problems += lint_workflow(n, f.read())
    for n in WORKFLOWS:
        if n not in names:
            problems.append(".github/workflows/%s: missing" % n)
    return problems


def main(argv):
    root = argv[0] if argv else os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    problems = lint(root)
    for p in problems:
        print(p)
    if problems:
        return 1
    print("workflow lint: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

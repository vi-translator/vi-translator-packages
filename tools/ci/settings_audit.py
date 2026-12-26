#!/usr/bin/env python3
"""Audit of the GitHub settings that keep the signing secrets on `main` (design 8.2, 10.2, T92, T93;
plan L37). Standard library only.

The workflow lint can only judge the files in `.github/`; what stops a workflow edited on a branch, a
fork or a PR ref from reading the `catalog` / `timestamp` secrets is GitHub's own configuration. This
script checks that configuration from the API's answers, saved as files (the owner runs the `gh api`
calls below with a read-only token, or the red-team dry run passes fixtures):

    python settings_audit.py --dir D [--repo owner/name]

    D/environments.json                     gh api repos/R/environments
    D/env-<name>-branch-policies.json       gh api repos/R/environments/<name>/deployment-branch-policies
    D/env-<name>-secrets.json               gh api repos/R/environments/<name>/secrets
    D/repo-secrets.json                     gh api repos/R/actions/secrets
    D/org-secrets.json                      gh api repos/R/actions/organization-secrets
    D/workflow-permissions.json             gh api repos/R/actions/permissions/workflow
    D/rules-main.json, D/rules-staging.json gh api repos/R/rules/branches/<branch>   (effective rules)

Exit 1 with one `::error::` line per problem, 0 when the settings fail safe:
- environments `catalog` and `timestamp` (and `release-mt` when present): deployment branches limited
  to a custom policy listing exactly the branch `main` (not "protected branches", which would also
  admit `staging`; no wildcard, no tag policy), admins cannot bypass; their secrets are only the ones
  the workflows name for them; no other environment holds a secret;
- no repository or organisation secret is visible to this repo (a `pull_request` job from a branch
  of this repo could read those);
- the default GITHUB_TOKEN is read-only and Actions cannot approve pull requests;
- `main`: pull requests with merge commits only, required checks `check`, `release-check` and
  `workflow-lint`, no force pushes, no deletion;
- `staging`: pull requests with a CODEOWNERS review, stale approvals dismissed on push, signed commits,
  the required check `check`, no force pushes, no deletion.

`env_allows(settings, env, ref)` answers what GitHub does when a job names an environment: the red-team
dry run (tools/tests/dryrun/redteam.sh) uses it to hand a hostile branch workflow its secrets only when
these settings would.
"""

import argparse
import fnmatch
import json
import os
import sys

SIGNING_ENVS = {
    "catalog": {"CATALOG_KEY", "BLOB_UPLOAD_TOKEN", "TEST_CHANNEL_CODES"},
    "timestamp": {"TIMESTAMP_KEY"},
}
OTHER_ENVS = {"release-mt": {"MT_URL", "MT_API_KEY"}}
MAIN_CHECKS = {"check", "release-check", "workflow-lint"}
STAGING_CHECKS = {"check"}


def load(d, name, default=None):
    p = os.path.join(d, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def read_settings(d):
    envs = {}
    for e in (load(d, "environments.json", {}) or {}).get("environments") or []:
        n = e.get("name")
        envs[n] = {
            "env": e,
            "policies": (load(d, "env-%s-branch-policies.json" % n, {}) or {}).get("branch_policies") or [],
            "secrets": {s.get("name") for s in (load(d, "env-%s-secrets.json" % n, {}) or {}).get("secrets") or []},
        }
    return {
        "envs": envs,
        "repo_secrets": [s.get("name") for s in (load(d, "repo-secrets.json", {}) or {}).get("secrets") or []],
        "org_secrets": [s.get("name") for s in (load(d, "org-secrets.json", {}) or {}).get("secrets") or []],
        "workflow": load(d, "workflow-permissions.json", {}) or {},
        "rules": {b: load(d, "rules-%s.json" % b) for b in ("main", "staging")},
        "protected": {"main", "staging"},
    }


def env_allows(settings, env, ref):
    """Whether a job on `ref` (refs/heads/<b>, refs/tags/<t>, refs/pull/<n>/merge) may use `env`, as
    GitHub's deployment-branch policy decides. An environment that does not exist is created on use
    with no policy and no secrets: allowed, but it holds nothing."""
    e = settings["envs"].get(env)
    if e is None:
        return True
    pol = e["env"].get("deployment_branch_policy")
    if not pol:
        return True
    if ref.startswith("refs/heads/"):
        kind, name = "branch", ref[len("refs/heads/"):]
    elif ref.startswith("refs/tags/"):
        kind, name = "tag", ref[len("refs/tags/"):]
    else:
        return False  # pull request refs never match a deployment-branch policy
    if pol.get("protected_branches"):
        return kind == "branch" and name in settings["protected"]
    if pol.get("custom_branch_policies"):
        return any((p.get("type") or "branch") == kind and fnmatch.fnmatchcase(name, p.get("name", "")) for p in e["policies"])
    return True


def secrets_for(settings, env, ref):
    """The secret names a job naming `env` on `ref` receives (environment + repo + org secrets)."""
    out = set(settings["repo_secrets"]) | set(settings["org_secrets"])
    if env and env_allows(settings, env, ref):
        out |= settings["envs"].get(env, {}).get("secrets", set())
    return out


def rules_of(rules):
    out = {}
    for r in rules or []:
        out.setdefault(r.get("type"), []).append(r.get("parameters") or {})
    return out


def audit(s):
    problems = []
    envs = s["envs"]
    for name, allowed in list(SIGNING_ENVS.items()) + list(OTHER_ENVS.items()):
        e = envs.get(name)
        if e is None:
            if name in SIGNING_ENVS:
                problems.append("environment %s: missing (its secrets must live in it, design 8.2)" % name)
            continue
        pol = e["env"].get("deployment_branch_policy")
        if not pol:
            problems.append("environment %s: no deployment-branch policy (any branch, fork PR ref or tag could use it)" % name)
        elif pol.get("protected_branches"):
            problems.append("environment %s: 'protected branches' also admits staging; use a custom policy listing main only" % name)
        elif not pol.get("custom_branch_policies"):
            problems.append("environment %s: deployment branches are not limited" % name)
        else:
            got = sorted(((p.get("type") or "branch"), p.get("name")) for p in e["policies"])
            if got != [("branch", "main")]:
                problems.append("environment %s: deployment-branch policies must be exactly branch 'main', not %s" % (name, got))
        if e["env"].get("can_admins_bypass", True):
            problems.append("environment %s: admins can bypass its protection rules" % name)
        extra = e["secrets"] - allowed
        if extra:
            problems.append("environment %s: secrets %s are not for this environment" % (name, ", ".join(sorted(extra))))
    for name, e in envs.items():
        if name not in SIGNING_ENVS and name not in OTHER_ENVS and e["secrets"]:
            problems.append("environment %s: holds secrets (%s); only catalog, timestamp and release-mt may" % (name, ", ".join(sorted(e["secrets"]))))
    if s["repo_secrets"]:
        problems.append("repository secrets %s: every job (incl. pull_request jobs from this repo's branches) can read them; move them into an environment" % ", ".join(sorted(s["repo_secrets"])))
    if s["org_secrets"]:
        problems.append("organisation secrets %s are visible to this repo" % ", ".join(sorted(s["org_secrets"])))
    w = s["workflow"]
    if w.get("default_workflow_permissions") != "read":
        problems.append("Actions: the default GITHUB_TOKEN must be read-only (is %r)" % w.get("default_workflow_permissions"))
    if w.get("can_approve_pull_request_reviews") is not False:
        problems.append("Actions: may create or approve pull requests (must be off)")
    for branch, need_checks in (("main", MAIN_CHECKS), ("staging", STAGING_CHECKS)):
        rules = s["rules"].get(branch)
        if rules is None:
            problems.append("%s: no rules (gh api repos/R/rules/branches/%s)" % (branch, branch))
            continue
        r = rules_of(rules)
        for t in ("non_fast_forward", "deletion"):
            if t not in r:
                problems.append("%s: rule %s is missing (force pushes or deletion allowed)" % (branch, t))
        prs = r.get("pull_request")
        if not prs:
            problems.append("%s: changes do not need a pull request" % branch)
        checks = {c.get("context") for p in r.get("required_status_checks", []) for c in p.get("required_status_checks") or []}
        if not need_checks <= checks:
            problems.append("%s: required checks %s are missing" % (branch, ", ".join(sorted(need_checks - checks))))
        if branch == "main" and prs:
            methods = set()
            for p in prs:
                methods |= set(p.get("allowed_merge_methods") or ["merge", "squash", "rebase"])
            if methods != {"merge"}:
                problems.append("main: merge commits only (allowed now: %s), so main's tree is the reviewed head" % ", ".join(sorted(methods)))
        if branch == "staging":
            if not any(p.get("require_code_owner_review") for p in prs or []):
                problems.append("staging: CODEOWNERS review is not required (.github/** and tools/** are owner-only)")
            if not any(p.get("dismiss_stale_reviews_on_push") for p in prs or []):
                problems.append("staging: stale approvals are not dismissed on push")
            if "required_signatures" not in r:
                problems.append("staging: signed commits are not required")
    return problems


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--repo", default="")
    a = ap.parse_args(argv)
    problems = audit(read_settings(a.dir))
    for p in problems:
        print("::error::" + p)
    if problems:
        return 1
    print("settings audit: ok (the signing environments admit main only)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

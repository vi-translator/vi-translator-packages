"""Red-team cases for the games CI tools (plan L37; design T28, T92, T93). Needs PyYAML and git.

Each case is a hostile change a contributor, a reviewer or a compromised branch could make; each must
be refused (or, for the settings audit, each unsafe setting reported).

    python -m unittest discover -s tools/ci/tests
"""

import copy
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CI = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(CI))
sys.path.insert(0, CI)
sys.path.insert(0, HERE)

import gamesci  # noqa: E402
import lint_workflows as lw  # noqa: E402
import settings_audit as sa  # noqa: E402
from test_gamesci import ALICE, BASE_FILES, ENV, OWNER, Repo  # noqa: E402

SHA = "fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09"
GOOD = os.path.join(HERE, "settings-good")


def read(name):
    with open(os.path.join(ROOT, ".github", "workflows", name), encoding="utf-8") as f:
        return f.read()


class HostileWorkflows(unittest.TestCase):
    """T92: a workflow edited on a branch or in a PR to reach the catalog / timestamp secrets."""

    def refused(self, name, text, needle):
        p = lw.lint_workflow(name, text)
        self.assertTrue(any(needle in x for x in p), "%s: %s not in %s" % (name, needle, p))

    def test_check_job_borrows_the_catalog_environment(self):
        t = read("check.yml").replace("    runs-on: ubuntu-24.04\n", "    runs-on: ubuntu-24.04\n    environment: catalog\n", 1)
        self.refused("check.yml", t, "catalog environment belongs to publish.yml job sign")

    def test_environment_by_expression_or_other_case(self):
        t = read("check.yml").replace("    runs-on: ubuntu-24.04\n", "    runs-on: ubuntu-24.04\n    environment: ${{ github.head_ref }}\n", 1)
        self.refused("check.yml", t, "fixed name")
        t = read("check.yml").replace("    runs-on: ubuntu-24.04\n", "    runs-on: ubuntu-24.04\n    environment:\n      name: Catalog\n", 1)
        self.refused("check.yml", t, "unknown environment Catalog")

    def test_secrets_dumped_whole_or_by_computed_name(self):
        base = "BASE_SHA: ${{ github.event.pull_request.base.sha }}"
        for expr in ("${{ toJSON(secrets) }}", "${{ secrets[format('CATALOG_{0}', 'KEY')] }}", "${{ join(secrets, ',') }}"):
            self.refused("check.yml", read("check.yml").replace(base, "BASE_SHA: " + expr, 1), "secrets context used as a whole")
        # even inside the signing job, where the literal names are allowed
        t = read("publish.yml").replace("${{ secrets.TIMESTAMP_KEY }}", "${{ toJSON(secrets) }}", 1)
        self.refused("publish.yml", t, "secrets context used as a whole")

    def test_signing_job_gets_a_dispatch_or_another_branch(self):
        self.refused("publish.yml", read("publish.yml").replace("  schedule:\n", "  workflow_dispatch:\n  schedule:\n", 1), "may run only on")
        self.refused("publish.yml", read("publish.yml").replace("branches: [main]", "branches: [main, evil]", 1), "branches [main]")
        self.refused("publish.yml", read("publish.yml").replace("    branches: [main]\n", "    branches: [main]\n    tags: ['*']\n", 1), "push.tags")

    def test_new_workflow_file_or_pull_request_target(self):
        self.assertTrue(lw.lint_workflow("exfil.yml", "on: push\njobs: {}\n"))
        self.refused("check.yml", read("check.yml").replace("  pull_request:\n", "  pull_request_target:\n", 1), "pull_request_target is forbidden")

    def test_self_hosted_runner_container_and_services(self):
        self.refused("check.yml", read("check.yml").replace("runs-on: ubuntu-24.04", "runs-on: self-hosted", 1), "GitHub-hosted label")
        self.refused("check.yml", read("check.yml").replace("runs-on: ubuntu-24.04", "runs-on: [self-hosted, linux]", 1), "GitHub-hosted label")
        self.refused("check.yml", read("check.yml").replace("runs-on: ubuntu-24.04", "runs-on: ${{ github.head_ref }}", 1), "GitHub-hosted label")
        t = read("publish.yml").replace("    runs-on: ubuntu-24.04\n", "    runs-on: ubuntu-24.04\n    container: ghcr.io/x/y:latest\n", 1)
        self.refused("publish.yml", t, "not pinned by a sha256 digest")
        t = read("publish.yml").replace("    runs-on: ubuntu-24.04\n", "    runs-on: ubuntu-24.04\n    services:\n      db:\n        image: redis:7\n", 1)
        self.refused("publish.yml", t, "service db image")

    def test_write_permissions(self):
        self.refused("check.yml", read("check.yml").replace("permissions: {}", "permissions: write-all", 1), "top-level permissions")
        t = read("check.yml").replace("      contents: read\n", "      contents: write\n", 1)
        self.refused("check.yml", t, "may not write contents")
        t = read("bot-comment.yml").replace("      pull-requests: write\n", "      pull-requests: write\n      contents: write\n", 1)
        self.refused("bot-comment.yml", t, "may not write contents")

    def test_expression_injection_into_run(self):
        t = read("check.yml").replace("set -euo pipefail", "echo \"${{ github.event.pull_request.title }}\"\n          set -euo pipefail", 1)
        self.refused("check.yml", t, "inside run:")

    def test_duplicate_keys_never_hide_a_trigger(self):
        self.refused("check.yml", "on:\n  pull_request_target: {}\n" + read("check.yml"), "duplicate key 'on'")
        self.refused("check.yml", read("check.yml") + "\njobs:\n  x: {}\n", "duplicate key 'jobs'")

    def test_unpinned_or_local_actions_in_the_signing_job(self):
        self.refused("publish.yml", read("publish.yml").replace("actions/checkout@" + SHA, "actions/checkout@main", 1), "not pinned")
        self.refused("publish.yml", read("publish.yml").replace("actions/checkout@" + SHA, "./.github/actions/x", 1), "repo-local action")

    def test_repo_as_committed_is_clean(self):
        self.assertEqual(lw.lint(ROOT), [])


class HostilePaths(unittest.TestCase):
    """T28 (zip-slip and folder attacks) and 10.2 rule 5a through the PR path allow-list."""

    def setUp(self):
        self.r = Repo()
        self.base = self.r.commit(BASE_FILES, "base")

    def tearDown(self):
        self.r.close()

    def check(self, head):
        return gamesci.check_paths(self.r.dir, self.base, head, ALICE, OWNER, {})[0]

    def entry(self, mode, path, data):
        h = subprocess.run(["git", "-C", self.r.dir, "hash-object", "-w", "--stdin"], input=data, env=ENV, capture_output=True, check=True).stdout.decode().strip()
        self.r.git("update-index", "--add", "--cacheinfo", "%s,%s,%s" % (mode, h, path))
        self.r.git("commit", "-q", "-m", "x\n\nSigned-off-by: Alice <alice@example.invalid>")
        return self.r.git("rev-parse", "HEAD")

    def assert_refused(self, head, needle):
        p = self.check(head)
        self.assertTrue(any(needle in x for x in p), p)

    def test_symlink_out_of_the_tree(self):
        self.assert_refused(self.entry("120000", "games/g1/langs/fr/menu/link.json", b"../../../../../catalog/owner-state.json"), "symlinks")

    def test_submodule(self):
        sha = self.r.git("rev-parse", "HEAD")
        self.r.git("update-index", "--add", "--cacheinfo", "160000,%s,games/g1/langs/fr/sub" % sha)
        self.r.git("commit", "-q", "-m", "x\n\nSigned-off-by: Alice <alice@example.invalid>")
        self.assert_refused(self.r.git("rev-parse", "HEAD"), "symlinks and submodules")

    def test_archives_by_name_and_by_content(self):
        self.assert_refused(self.entry("100644", "games/g1/langs/fr/x.zip", b"PK\x03\x04"), "archives are not accepted")
        self.assert_refused(self.entry("100644", "games/g1/langs/fr/y.json", b"PK\x03\x04slip"), "archive content (zip)")
        self.assert_refused(self.entry("100644", "games/g1/langs/fr/t.tar.gz", b"\x1f\x8b"), "archives are not accepted")

    def test_windows_names(self):
        for p, needle in [
            ("games/g1/langs/fr/con.json", "reserved name"),
            ("games/g1/langs/fr/a.json.", "ending in a dot"),
            ("games/g1/langs/fr/a.json:evil", "outside [A-Za-z0-9"),
            ("games/g1/langs/fr/a\\..\\b.json", "outside [A-Za-z0-9"),
            ("games/g1/langs/fr/mnе.json", "outside [A-Za-z0-9"),
            ("games/g1~1/package/x.json", "8.3 short name"),
            ("games/g1/langs/fr/abcdef~1.png", "8.3 short name"),
            ("games/g1/package/git~1/config.json", "8.3 short name"),
            ("games/g1/package/.git/config.json", "outside [A-Za-z0-9"),
        ]:
            self.r.git("reset", "-q", "--hard", self.base)
            self.r.git("config", "core.protectNTFS", "false")
            try:
                head = self.entry("100644", p, b"{}")
            except AssertionError as e:
                # Git for Windows will not even index some of these (backslashes); on the Linux CI it would
                self.assertIn("Invalid path", str(e))
                continue
            self.assert_refused(head, needle)

    def test_owner_paths_and_workflows(self):
        for p in (".github/workflows/check.yml", ".github/workflows/exfil.yml", "tools/ci/gamesci.py", "catalog/root/2.json", "catalog/owner-state.json", "games/g1/package/grants-request.json"):
            self.r.git("reset", "-q", "--hard", self.base)
            self.assert_refused(self.entry("100644", p, b"{}\n"), "owner-only path")


class Settings(unittest.TestCase):
    """T92: the GitHub settings that keep a branch, fork or PR workflow away from the signing secrets."""

    def setUp(self):
        self.s = sa.read_settings(GOOD)

    def test_good_settings_pass(self):
        self.assertEqual(sa.audit(self.s), [])

    def test_env_allows_main_only(self):
        for env in ("catalog", "timestamp"):
            self.assertTrue(sa.env_allows(self.s, env, "refs/heads/main"))
            for ref in ("refs/heads/staging", "refs/heads/evil", "refs/heads/main2", "refs/tags/main", "refs/pull/7/merge", "refs/heads/takedown/x"):
                self.assertFalse(sa.env_allows(self.s, env, ref), (env, ref))
        self.assertEqual(sa.secrets_for(self.s, "catalog", "refs/heads/evil"), set())
        self.assertIn("CATALOG_KEY", sa.secrets_for(self.s, "catalog", "refs/heads/main"))
        self.assertEqual(sa.secrets_for(self.s, None, "refs/pull/7/merge"), set())

    def bad(self, mutate, needle):
        s = copy.deepcopy(self.s)
        mutate(s)
        p = sa.audit(s)
        self.assertTrue(any(needle in x for x in p), p)
        return s

    def test_unsafe_environment_policies(self):
        def no_policy(s):
            s["envs"]["catalog"]["env"]["deployment_branch_policy"] = None
        s = self.bad(no_policy, "no deployment-branch policy")
        self.assertTrue(sa.env_allows(s, "catalog", "refs/heads/evil"))

        def protected(s):
            s["envs"]["catalog"]["env"]["deployment_branch_policy"] = {"protected_branches": True, "custom_branch_policies": False}
        s = self.bad(protected, "also admits staging")
        self.assertTrue(sa.env_allows(s, "catalog", "refs/heads/staging"))

        def wildcard(s):
            s["envs"]["timestamp"]["policies"] = [{"name": "ma*", "type": "branch"}]
        s = self.bad(wildcard, "exactly branch 'main'")
        self.assertTrue(sa.env_allows(s, "timestamp", "refs/heads/main-evil"))

        def tag(s):
            s["envs"]["catalog"]["policies"].append({"name": "main", "type": "tag"})
        s = self.bad(tag, "exactly branch 'main'")
        self.assertTrue(sa.env_allows(s, "catalog", "refs/tags/main"))

        def bypass(s):
            s["envs"]["catalog"]["env"]["can_admins_bypass"] = True
        self.bad(bypass, "admins can bypass")

        def missing(s):
            del s["envs"]["timestamp"]
        self.bad(missing, "environment timestamp: missing")

    def test_secrets_in_the_wrong_place(self):
        def repo_secret(s):
            s["repo_secrets"] = ["CATALOG_KEY"]
        s = self.bad(repo_secret, "repository secrets CATALOG_KEY")
        self.assertIn("CATALOG_KEY", sa.secrets_for(s, None, "refs/pull/7/merge"))

        def org_secret(s):
            s["org_secrets"] = ["NPM_TOKEN"]
        self.bad(org_secret, "organisation secrets")

        def swapped(s):
            s["envs"]["timestamp"]["secrets"].add("CATALOG_KEY")
        self.bad(swapped, "secrets CATALOG_KEY are not for this environment")

        def pages(s):
            s["envs"]["github-pages"] = {"env": {"name": "github-pages"}, "policies": [], "secrets": {"CATALOG_KEY"}}
        self.bad(pages, "environment github-pages: holds secrets")

    def test_token_and_branch_rules(self):
        def write(s):
            s["workflow"]["default_workflow_permissions"] = "write"
        self.bad(write, "read-only")

        def approve(s):
            s["workflow"]["can_approve_pull_request_reviews"] = True
        self.bad(approve, "approve pull requests")

        def squash(s):
            for r in s["rules"]["main"]:
                if r["type"] == "pull_request":
                    r["parameters"]["allowed_merge_methods"] = ["merge", "squash"]
        self.bad(squash, "merge commits only")

        def no_codeowners(s):
            for r in s["rules"]["staging"]:
                if r["type"] == "pull_request":
                    r["parameters"]["require_code_owner_review"] = False
        self.bad(no_codeowners, "CODEOWNERS review")

        def stale(s):
            for r in s["rules"]["staging"]:
                if r["type"] == "pull_request":
                    r["parameters"]["dismiss_stale_reviews_on_push"] = False
        self.bad(stale, "stale approvals")

        def force(s):
            s["rules"]["staging"] = [r for r in s["rules"]["staging"] if r["type"] != "non_fast_forward"]
        self.bad(force, "staging: rule non_fast_forward")

        def no_release_check(s):
            for r in s["rules"]["main"]:
                if r["type"] == "required_status_checks":
                    r["parameters"]["required_status_checks"] = [{"context": "check"}]
        self.bad(no_release_check, "release-check")

        def unsigned(s):
            s["rules"]["staging"] = [r for r in s["rules"]["staging"] if r["type"] != "required_signatures"]
        self.bad(unsigned, "signed commits")


if __name__ == "__main__":
    unittest.main()

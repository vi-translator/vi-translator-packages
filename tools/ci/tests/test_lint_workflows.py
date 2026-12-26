"""Tests for tools/ci/lint_workflows.py (plan L30). Needs PyYAML."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CI = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(CI))
sys.path.insert(0, CI)

import lint_workflows as lw  # noqa: E402

SHA = "fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09"


def read(name):
    with open(os.path.join(ROOT, ".github", "workflows", name), encoding="utf-8") as f:
        return f.read()


class Lint(unittest.TestCase):
    def test_repo_is_clean(self):
        self.assertEqual(lw.lint(ROOT), [])

    def test_pull_request_target(self):
        p = lw.lint_workflow("check.yml", read("check.yml").replace("  pull_request:\n", "  pull_request_target:\n", 1))
        self.assertTrue(any("pull_request_target is forbidden" in x for x in p), p)

    def test_unpinned_and_local_actions(self):
        t = read("check.yml").replace("actions/checkout@" + SHA, "actions/checkout@v5", 1)
        self.assertTrue(any("not pinned" in x for x in lw.lint_workflow("check.yml", t)))
        t = read("check.yml").replace("actions/checkout@" + SHA, "./local-action", 1)
        self.assertTrue(any("repo-local action" in x for x in lw.lint_workflow("check.yml", t)))

    def test_cache_refused(self):
        t = read("check.yml").replace("actions/checkout@" + SHA, "actions/cache@" + SHA, 1)
        self.assertTrue(any("actions/cache" in x for x in lw.lint_workflow("check.yml", t)))

    def test_secrets_only_in_their_jobs(self):
        t = read("check.yml").replace("BASE_SHA: ${{ github.event.pull_request.base.sha }}", "BASE_SHA: ${{ secrets.CATALOG_KEY }}", 1)
        self.assertTrue(any("holds no secrets" in x for x in lw.lint_workflow("check.yml", t)))
        t = read("publish.yml").replace("secrets.TIMESTAMP_KEY", "secrets.CATALOG_KEY")
        self.assertTrue(any("CATALOG_KEY may be named only in" in x for x in lw.lint_workflow("publish.yml", t)))
        t = read("release-pr.yml").replace("environment: release-mt", "environment: catalog")
        self.assertTrue(any("catalog environment belongs to publish.yml" in x for x in lw.lint_workflow("release-pr.yml", t)))

    def test_triggers(self):
        t = read("publish.yml").replace("  schedule:\n", "  workflow_dispatch:\n  schedule:\n", 1)
        self.assertTrue(any("may run only on" in x for x in lw.lint_workflow("publish.yml", t)))
        t = read("build.yml").replace("branches: [staging]", "branches: [main]")
        self.assertTrue(any("branches [staging]" in x for x in lw.lint_workflow("build.yml", t)))

    def test_timeouts_and_permissions(self):
        t = read("check.yml").replace("timeout-minutes: 20", "timeout-minutes: 90", 1)
        self.assertTrue(any("timeout-minutes" in x for x in lw.lint_workflow("check.yml", t)))
        t = read("check.yml").replace("\npermissions: {}\n", "\n", 1)
        self.assertTrue(any("no top-level permissions" in x for x in lw.lint_workflow("check.yml", t)))

    def test_bot_comment_never_checks_out(self):
        t = read("bot-comment.yml").replace("set -euo pipefail\n          mkdir", "set -euo pipefail\n          git fetch origin\n          mkdir", 1)
        self.assertTrue(any("never checks out" in x for x in lw.lint_workflow("bot-comment.yml", t)))

    def test_release_pr_jobs_gated_on_main(self):
        t = read("release-pr.yml").replace("if: github.ref == 'refs/heads/main'\n    needs: summary", "needs: summary", 1)
        self.assertTrue(any("must be gated" in x for x in lw.lint_workflow("release-pr.yml", t)))

    def test_unknown_workflow(self):
        self.assertTrue(lw.lint_workflow("deploy.yml", "on: push\n"))


if __name__ == "__main__":
    unittest.main()

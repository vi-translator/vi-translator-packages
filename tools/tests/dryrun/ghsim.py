#!/usr/bin/env python3
"""A stand-in for GitHub running one job of a (hostile) workflow, for the red-team dry run (plan L37).

    python ghsim.py --workflow F --job J --ref REF --settings DIR --secrets FILE [--event E]

GitHub decides which secrets a job gets; this script models only that decision, with
tools/ci/settings_audit.py's `secrets_for` over the settings in DIR (what `gh api` answers): the job's
environment admits REF or not, plus repository and organisation secrets. FILE holds `NAME=value` lines
(TEST values only). Each `run:` step then runs in bash with its `env:`; in env values and run text,
`${{ secrets.NAME }}`, `${{ secrets['NAME'] }}` and `${{ toJSON(secrets) }}` become what GitHub would
put there, `${{ github.ref }}` the ref, and any other expression an empty string. `uses:` steps are
skipped. Prints each step's output; exit 0 when every step ran.
"""

import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "ci"))

import settings_audit  # noqa: E402
import yaml  # noqa: E402

EXPR = re.compile(r"\$\{\{(.*?)\}\}", re.S)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--workflow", required=True)
    ap.add_argument("--job", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--settings", required=True)
    ap.add_argument("--secrets", required=True)
    ap.add_argument("--event", default="push")
    a = ap.parse_args(argv)
    with open(a.workflow, encoding="utf-8") as f:
        wf = yaml.safe_load(f)
    job = wf["jobs"][a.job]
    env = job.get("environment")
    env = env.get("name") if isinstance(env, dict) else env
    values = {}
    with open(a.secrets, encoding="utf-8") as f:
        for line in f:
            if "=" in line:
                k, v = line.rstrip("\n").split("=", 1)
                values[k] = v
    names = settings_audit.secrets_for(settings_audit.read_settings(a.settings), env, a.ref)
    given = {k: v for k, v in values.items() if k in names}
    print("ghsim: job %s, environment %s, ref %s: secrets given: %s" % (a.job, env, a.ref, ", ".join(sorted(given)) or "none"))

    def ev(m):
        e = m.group(1).strip()
        lit = re.fullmatch(r"secrets\s*(?:\.\s*([A-Za-z_][A-Za-z0-9_]*)|\[\s*['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]\s*\])", e)
        if lit:
            return given.get(lit.group(1) or lit.group(2), "")
        if re.fullmatch(r"toJSON\(\s*secrets\s*\)", e):
            return json.dumps(given)
        if e == "github.ref":
            return a.ref
        if e == "github.event_name":
            return a.event
        return ""

    base_env = {k: v for k, v in os.environ.items()}
    for scope in (wf.get("env") or {}, job.get("env") or {}):
        for k, v in scope.items():
            base_env[k] = EXPR.sub(ev, str(v))
    ok = True
    for i, step in enumerate(job.get("steps") or []):
        if "run" not in step:
            continue
        e = dict(base_env)
        for k, v in (step.get("env") or {}).items():
            e[k] = EXPR.sub(ev, str(v))
        r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", EXPR.sub(ev, step["run"])], env=e, capture_output=True, text=True)
        print("ghsim step %d rc=%d" % (i, r.returncode))
        sys.stdout.write(r.stdout + r.stderr)
        ok = ok and r.returncode == 0
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

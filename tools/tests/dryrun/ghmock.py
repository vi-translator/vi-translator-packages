#!/usr/bin/env python3
"""A TEST-ONLY `gh` for the local workflow dry run (plan L30). Nothing here talks to the network.

GitHub's answers are files the dry run writes under $MOCK_DIR:

    api/<path>.json        GET `gh api <path>` (`?` and `=` in the path become `_`); `--jq` runs jq -r
    api/graphql.json       `gh api graphql ...`
    artifacts/<name>/      `gh run download <id> -n <name> -D <dir>` copies it
    pr-list.json           `gh pr list` (default [])

What the workflows post is recorded, never sent:

    posted/comment-<n>.md  `gh api repos/<r>/issues/<n>/comments -F body=@<file>`
    posted/pr-body.md      `gh pr create|edit --body-file <f>` (`gh pr view --json body` reads it back)
    posted/issue.md        `gh issue create --body-file <f>`
    calls.log              every call

Releases are folders: `gh release view|create|upload` and their two `gh api` reads use $MOCK_DIR/releases/<tag>/.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys

D = os.environ["MOCK_DIR"]
JQ = os.environ.get("JQ_EXE", "jq")


def jq(expr, data):
    r = subprocess.run([JQ, "-r", expr], input=data, capture_output=True, check=False)
    sys.stdout.write(r.stdout.decode("utf-8").replace("\r\n", "\n"))
    if r.returncode:
        sys.stderr.write(r.stderr.decode("utf-8"))
    return r.returncode


def opt(args, name):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None


def body_file(args):
    f = opt(args, "--body-file")
    with open(f, "rb") as fh:
        return fh.read()


def record(name, data):
    os.makedirs(os.path.join(D, "posted"), exist_ok=True)
    with open(os.path.join(D, "posted", name), "wb") as f:
        f.write(data)


def api(args):
    path, fields, jqe, i = None, [], None, 0
    while i < len(args):
        a = args[i]
        if a in ("-f", "-F", "--raw-field", "--field"):
            fields.append(args[i + 1])
            i += 2
        elif a == "--jq":
            jqe = args[i + 1]
            i += 2
        elif a in ("-X", "--method", "-H", "--header"):
            i += 2
        elif a == "--paginate":
            i += 1
        else:
            path = path or a
            i += 1
    if "/releases/" in path:  # the id of a release is its tag here
        tag = path.split("?")[0].split("/")[4 if "/tags/" not in path else 5]
        d = os.path.join(D, "releases", tag)
        if not os.path.isdir(d):
            sys.stderr.write("gh: Not Found (HTTP 404) %s\n" % path)
            return 1
        def digest(n):
            with open(os.path.join(d, n), "rb") as fh:
                return "sha256:" + hashlib.sha256(fh.read()).hexdigest()
        v = {"id": tag} if "/tags/" in path else [{"name": n, "digest": digest(n)} for n in sorted(os.listdir(d))]
        return jq(jqe, json.dumps(v).encode())
    if path == "graphql":
        f = os.path.join(D, "api", "graphql.json")
    elif path.endswith("/comments") and fields:
        n = path.split("/")[-2]
        body = next(x for x in fields if x.startswith("body="))[5:]
        data = open(body[1:], "rb").read() if body.startswith("@") else body.encode()
        record("comment-%s.md" % n, data)
        sys.stdout.write("{}\n")
        return 0
    elif path.endswith("/pages/builds"):  # asks Pages to serve the branch: nothing to do here
        return 0
    elif fields:
        sys.stderr.write("gh mock: no POST for %s\n" % path)
        return 1
    else:
        f = os.path.join(D, "api", path.replace("?", "_").replace("=", "_") + ".json")
        if not os.path.exists(f) and path.startswith("repos/") and path.endswith("/pulls") and "/commits/" in path:
            f = None  # a commit that came from no pull request
    if f is None:
        data = b"[]"
    elif os.path.exists(f):
        data = open(f, "rb").read()
    else:
        sys.stderr.write("gh: Not Found (HTTP 404) %s\n" % path)
        return 1
    if jqe:
        return jq(jqe, data)
    sys.stdout.write(data.decode("utf-8"))
    return 0


def main(args):
    with open(os.path.join(D, "calls.log"), "a", encoding="utf-8") as f:
        f.write(" ".join(args) + "\n")
    if args[:1] == ["api"]:
        return api(args[1:])
    if args[:2] == ["run", "download"]:
        name, dest = opt(args, "-n"), opt(args, "-D")
        src = os.path.join(D, "artifacts", name)
        if not os.path.isdir(src):
            sys.stderr.write("no artifact %s\n" % name)
            return 1
        os.makedirs(dest, exist_ok=True)
        for n in os.listdir(src):
            s = os.path.join(src, n)
            (shutil.copytree if os.path.isdir(s) else shutil.copy)(s, os.path.join(dest, n))
        return 0
    if args[:2] == ["pr", "list"]:
        f = os.path.join(D, "pr-list.json")
        data = open(f, "rb").read() if os.path.exists(f) else b"[]"
        return jq(opt(args, "--jq"), data) if "--jq" in args else (sys.stdout.write(data.decode()) and 0)
    if args[:2] in (["pr", "create"], ["pr", "edit"]):
        record("pr-body.md", body_file(args))
        sys.stdout.write("https://github.invalid/pull/9\n")
        return 0
    if args[:2] == ["pr", "view"]:
        p = os.path.join(D, "posted", "pr-body.md")
        b = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
        return jq(opt(args, "--jq") or ".", json.dumps({"body": b}).encode())
    if args[:1] == ["release"]:
        d = os.path.join(D, "releases", args[2])
        if args[1] == "view":
            return 0 if os.path.isdir(d) else 1
        if args[1] == "create":
            os.makedirs(d)
            return 0
        if args[1] == "upload":
            for f in args[3:]:
                if not f.startswith("--"):
                    shutil.copy(f, d)
            return 0
    if args[:2] == ["issue", "create"]:
        record("issue.md", body_file(args))
        return 0
    sys.stderr.write("gh mock: unhandled %s\n" % " ".join(args))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

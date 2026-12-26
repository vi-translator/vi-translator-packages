#!/usr/bin/env python3
"""Owner CI checks for vi-translator-packages (design 10.2, 10.3; plan L30). Standard library only.

check.yml runs this file **from the PR's base** (extracted with `git show <base>:tools/ci/...`), never
from the PR head, and reads the PR's files as data through git plumbing. Nothing in the PR is executed.

    python gamesci.py paths    --repo R --base B --head H --author-id N --owner-id N [--publishers F]
                               [--reserved F] [--exe-denylist F] [--out F]
    python gamesci.py route    --repo R --base B --head H --release-base M --author-id N --owner-id N
                               [--routes F] [--publishers F] [--out F]
    python gamesci.py coverage [--routes F]
    python gamesci.py dco      --repo R --base B --head H
    python gamesci.py frames   --repo R --base B --head H --patterns F [--tesseract EXE|none]
    python gamesci.py images   --repo R --base B --head H [--zxing required|optional]
    python gamesci.py summary  --repo R --base B --head H --route F --pr N [--renders DIR] --out F

Exit 1 with one `::error::` line per problem; 0 when clean. The rules are in each command's doc.
"""

import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT_DEFAULT = os.path.dirname(os.path.dirname(HERE))

GAME_DIR = r"[a-z0-9][a-z0-9_-]{0,63}"
VARIANT_DIR = GAME_DIR + r"~[a-z0-9][a-z0-9_-]{0,31}"
CONTRIB = [
    re.compile(r"games/" + GAME_DIR + r"/(package|strings|langs|evidence)/.+"),
    re.compile(r"games/" + VARIANT_DIR + r"/(package|evidence)/.+"),
]
LIBRARY = re.compile(r"libraries/([a-z0-9][a-z0-9_.-]{0,95})/(.+)")
OWNER_DIRS = ("tools/", "schema/", "keying/", "community/", "catalog/", ".github/", "LICENSES/", "spec/")
OWNER_FILES = {"published.json", "CONTRIBUTING.md", "README.md", ".gitattributes", ".gitignore"}
COMPONENT = re.compile(r"[A-Za-z0-9_@+~-][A-Za-z0-9._@+~-]{0,99}")
RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?", re.I)
# the shape of an NTFS 8.3 short name (`HOLLOW~1`, `ABCDEF~1.PNG`, `GIT~1`): on a Windows checkout with
# short names on, such a path can open another file or folder (the Windows CI job would then check a
# different tree than the Linux one), so no path part may look like one (plan L37)
SHORT_NAME = re.compile(r"[^.~]{1,6}~[0-9]{1,6}(\.[^.]{0,3})?", re.I)
DATA_EXT = (".json", ".jsonl", ".png")
CODE_EXT = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".wasm", ".exe", ".dll", ".so", ".dylib", ".sh", ".bat", ".cmd", ".ps1", ".py", ".jar", ".class", ".com", ".scr", ".msi", ".apk")
ARCHIVE_EXT = (".zip", ".7z", ".rar", ".tar", ".tgz", ".gz", ".bz2", ".xz", ".zst", ".lz", ".lzma", ".cab", ".iso", ".tbz", ".txz")
MAX_PATH = 180


def err(msg):
    return "::error::" + msg


def is_owner_path(p):
    return p.startswith(OWNER_DIRS) or p in OWNER_FILES or p.endswith("/grants-request.json")


# ------------------------------------------------------------------------------------------- git

def git(repo, *args, binary=False):
    r = subprocess.run(["git", "-C", repo, "-c", "core.fsmonitor=false", "-c", "core.quotepath=false"] + list(args),
                       capture_output=True, check=False)
    if r.returncode != 0:
        raise SystemExit(err("git %s: %s" % (" ".join(args), r.stderr.decode("utf-8", "replace").strip())))
    return r.stdout if binary else r.stdout.decode("utf-8", "replace")


def changes(repo, base, head):
    """[(status, path, mode_new)] of base..head; renames are split into delete + add."""
    out = []
    raw = git(repo, "diff", "--raw", "-z", "--no-renames", "--no-abbrev", base, head, binary=True).split(b"\0")
    i = 0
    while i + 1 < len(raw):
        meta = raw[i].decode()
        path = raw[i + 1].decode("utf-8", "surrogateescape")
        i += 2
        if not meta.startswith(":"):
            continue
        f = meta[1:].split(" ")
        out.append((f[4][0], path, f[1]))
    return out


def show(repo, rev, path):
    r = subprocess.run(["git", "-C", repo, "cat-file", "blob", "%s:%s" % (rev, path)], capture_output=True, check=False)
    return r.stdout if r.returncode == 0 else None


def tree_paths(repo, rev):
    raw = git(repo, "ls-tree", "-r", "-z", "--full-tree", "--name-only", rev, binary=True)
    return [p.decode("utf-8", "surrogateescape") for p in raw.split(b"\0") if p]


def jload(b):
    if b is None:
        return None
    try:
        return json.loads(b.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


# ------------------------------------------------------------------------------------------- paths

MAGIC = [
    (b"PK\x03\x04", "zip"), (b"PK\x05\x06", "zip"), (b"7z\xbc\xaf\x27\x1c", "7z"), (b"Rar!\x1a\x07", "rar"),
    (b"\x1f\x8b", "gzip"), (b"BZh", "bzip2"), (b"\xfd7zXZ\x00", "xz"), (b"\x28\xb5\x2f\xfd", "zstd"), (b"MSCF", "cab"),
    (b"\x00asm", "wasm"), (b"MZ", "executable"), (b"\x7fELF", "executable"), (b"\xfe\xed\xfa\xce", "executable"),
    (b"\xfe\xed\xfa\xcf", "executable"), (b"\xcf\xfa\xed\xfe", "executable"), (b"\xce\xfa\xed\xfe", "executable"),
    (b"\xca\xfe\xba\xbe", "executable"), (b"#!", "script"),
]


def magic_kind(b):
    if b is None:
        return None
    for m, k in MAGIC:
        if b.startswith(m):
            return k
    if len(b) > 262 and b[257:262] == b"ustar":
        return "tar"
    return None


def publishers(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def library_people(pub, lib):
    """Numeric ids allowed to change libraries/<lib>/** (its publisher and maintainers)."""
    ids = set()
    for ns, e in (pub.get("namespaces") or {}).items():
        libs = e.get("libraries") or []
        if lib in libs:
            if isinstance(e.get("github_user_id"), int):
                ids.add(e["github_user_id"])
            for m in e.get("maintainers") or []:
                if isinstance(m, int):
                    ids.add(m)
                elif isinstance(m, dict) and isinstance(m.get("id"), int) and lib in (m.get("scope") or [lib]):
                    ids.add(m["id"])
    return ids


PACKAGE_ROOT = re.compile(r"(games/" + GAME_DIR + r"(?:~[a-z0-9][a-z0-9_-]{0,31})?/package)/.+")


def package_ids(repo, base, head, ch):
    """{package root: [manifest ids at base and head]} for every package folder base..head touches."""
    out = {}
    for _, p, _ in ch:
        m = PACKAGE_ROOT.fullmatch(p)
        if not m:
            continue
        root = m.group(1)
        if root in out:
            continue
        ids = []
        for rev in (base, head):
            man = jload(show(repo, rev, root + "/manifest.json"))
            i = man.get("id") if isinstance(man, dict) else None
            if isinstance(i, str) and i not in ids:
                ids.append(i)
        out[root] = ids
    return out


def namespace_people(pub, pkg_id):
    """(bound, ids allowed to change package `pkg_id`): `c.<publisher>` from community/publishers.json, its
    publisher and maintainers (a maintainer with a scope only for the ids in it). Design 8.3, 10.2."""
    parts = pkg_id.split(".")
    if len(parts) < 3 or parts[0] != "c":
        return False, set()
    e = (pub.get("namespaces") or {}).get("c." + parts[1])
    if not isinstance(e, dict):
        return False, set()
    ids = {e["github_user_id"]} if isinstance(e.get("github_user_id"), int) else set()
    for m in e.get("maintainers") or []:
        if isinstance(m, int):
            ids.add(m)
        elif isinstance(m, dict) and isinstance(m.get("id"), int) and pkg_id in (m.get("scope") or [pkg_id]):
            ids.add(m["id"])
    return True, ids


def word_list(path):
    """A one-entry-per-line list (`#` comments), lower-cased; empty when the file is missing."""
    try:
        with open(path, encoding="utf-8") as f:
            return {l.split("#", 1)[0].strip().lower() for l in f} - {""}
    except OSError:
        return set()


# what a reviewer lets through although the review refuses it (vtpkg check --review): a reviewer writes it, not the author
EXCEPTIONS = "community/review-exceptions.json"


def exceptions_change(repo, base, head, author, reviewers):
    """Problems of a change to EXCEPTIONS: only a reviewer of community/reviewers.json (as on the base) may make it, each
    new entry has their own id in `by`, nobody's entry is changed, and the change holds nothing else (so nobody lets their
    own package through in the pull request that brings it)."""
    if author not in reviewers:
        return [err("%s: only a reviewer (community/reviewers.json) or the owner may change it" % EXCEPTIONS)]
    if [p for _, p, _ in changes(repo, base, head)] != [EXCEPTIONS]:
        return [err("%s: in a pull request of its own" % EXCEPTIONS)]
    def entries(rev):
        d = jload(show(repo, rev, EXCEPTIONS))
        got = d.get("exceptions") if isinstance(d, dict) else None
        return got if isinstance(got, list) else None
    old, new = entries(base) or [], entries(head)
    if new is None:
        return [err("%s: not a list of exceptions" % EXCEPTIONS)]
    out = [err("%s: an entry of another reviewer is changed or gone" % EXCEPTIONS) for e in old if e not in new and not (isinstance(e, dict) and e.get("by") == author)]
    return out + [err("%s: a new entry has your own id in \"by\"" % EXCEPTIONS) for e in new if e not in old and not (isinstance(e, dict) and e.get("by") == author)]


def reviewer_ids(path):
    """The GitHub ids of community/reviewers.json."""
    with open(path, "rb") as f:
        d = jload(f.read())
    return frozenset(r["github_user_id"] for r in (d.get("reviewers") if isinstance(d, dict) else None) or [] if isinstance(r, dict) and isinstance(r.get("github_user_id"), int))


def check_paths(repo, base, head, author, owner, pub, reserved=frozenset(), exe_deny=frozenset(), reviewers=frozenset()):
    """Design 10.2 path allow-list and 10.3 steps 1 and 5a, plus reserved game ids and the non-game
    executable denylist for `detect.exe`. Returns (problems, changed)."""
    problems = []
    ch = changes(repo, base, head)
    base_paths = set(tree_paths(repo, base))
    base_libs = {m.group(1) for m in (LIBRARY.fullmatch(p) for p in base_paths) if m}
    is_owner = author == owner
    for st, p, mode in ch:
        comps = p.split("/")
        if len(p) > MAX_PATH:
            problems.append(err("%s: path longer than %d characters" % (p, MAX_PATH)))
        for c in comps:
            if not COMPONENT.fullmatch(c) or c.endswith((".", " ")):
                problems.append(err("%r: a path part outside [A-Za-z0-9._@+~-] or ending in a dot" % p))
                break
            if RESERVED.fullmatch(c):
                problems.append(err("%s: %r is a reserved name on Windows" % (p, c)))
                break
            if SHORT_NAME.fullmatch(c):
                problems.append(err("%s: %r has the shape of a Windows 8.3 short name" % (p, c)))
                break
        low = p.lower()
        if low.endswith(CODE_EXT) or ".js." in low or low.endswith(".js"):
            problems.append(err("%s: code files are not accepted (rule 5a, every PR)" % p))
        if low.endswith(ARCHIVE_EXT) or re.search(r"\.tar\.[a-z0-9]+$", low):
            problems.append(err("%s: archives are not accepted; submit extracted files (design 9.4)" % p))
        if st != "D":
            b = show(repo, head, p)
            k = magic_kind(b)
            if k in ("executable", "wasm"):
                problems.append(err("%s: an executable or wasm file (rule 5a)" % p))
            elif k == "script" and not is_owner_path(p):
                problems.append(err("%s: a script (#!) in a contributor path (rule 5a)" % p))
            elif k in ("zip", "7z", "rar", "gzip", "bzip2", "xz", "zstd", "cab", "tar"):
                problems.append(err("%s: archive content (%s) is not accepted" % (p, k)))
            if mode == "100755":
                problems.append(err("%s: the executable bit is not accepted" % p))
            if mode in ("120000", "160000"):
                problems.append(err("%s: symlinks and submodules are not accepted" % p))
        if is_owner:
            continue
        if p == EXCEPTIONS and st != "D":
            problems.extend(exceptions_change(repo, base, head, author, reviewers))
            continue
        if is_owner_path(p):
            problems.append(err("%s: an owner-only path (CODEOWNERS); only the owner may change it" % p))
            continue
        m = LIBRARY.fullmatch(p)
        if m:
            lib = m.group(1)
            if lib in base_libs and author not in library_people(pub, lib):
                problems.append(err("%s: only the library's publisher or maintainers (community/publishers.json) may change libraries/%s" % (p, lib)))
            if not low.endswith(DATA_EXT):
                problems.append(err("%s: only .json, .jsonl and .png files in contributor paths" % p))
            continue
        gid = p.split("/")[1].split("~")[0].lower() if p.startswith("games/") and p.count("/") >= 2 else None
        if gid is not None and gid in reserved and not any(x.startswith("games/%s/" % p.split("/")[1]) for x in base_paths):
            problems.append(err("%s: %r is a reserved id (community/reserved-ids.txt)" % (p, gid)))
            continue
        if p.endswith("/package/manifest.json") and st != "D":
            det = (jload(show(repo, head, p)) or {}).get("detect")
            win = det.get("window") if isinstance(det, dict) else None
            exes = win.get("exe") if isinstance(win, dict) and isinstance(win.get("exe"), list) else []
            for e in exes:
                if isinstance(e, str) and e.replace("\\", "/").rsplit("/", 1)[-1].lower() in exe_deny:
                    problems.append(err("%s: detect.exe %r is not a game executable (community/nongame-exe-denylist.txt)" % (p, e)))
        if not any(r.fullmatch(p) for r in CONTRIB):
            problems.append(err("%s: outside the contributor paths (games/<id>/(package|strings|langs|evidence)/**, games/<id>~<variant>/(package|evidence)/**, libraries/<id>/**)" % p))
            continue
        if not low.endswith(DATA_EXT):
            problems.append(err("%s: only .json, .jsonl and .png files in contributor paths" % p))
    # package namespaces (design 8.3): `c.<publisher>.*` only from its bound publisher or maintainers;
    # `vt.*` is the owner's, so a contributor may not start a new `vt.*` package
    if not is_owner:
        for root, ids in sorted(package_ids(repo, base, head, ch).items()):
            base_man = jload(show(repo, base, root + "/manifest.json"))
            for i in ids:
                if i.startswith("c."):
                    bound, people = namespace_people(pub, i)
                    if bound and author not in people:
                        problems.append(err("%s: %s is in namespace %s, bound to another publisher (community/publishers.json); only its publisher or maintainers may change it" % (root, i, ".".join(i.split(".")[:2]))))
                elif i.startswith("vt.") and not isinstance(base_man, dict):
                    problems.append(err("%s: %s: the vt namespace is the owner's; a community package id is c.<publisher>.<slug>" % (root, i)))
    # case collisions over the whole head tree
    seen = {}
    for p in tree_paths(repo, head):
        k = p.lower()
        if k in seen and seen[k] != p:
            problems.append(err("%s and %s differ only in case" % (seen[k], p)))
        seen[k] = p
    return problems, [{"status": s, "path": p} for s, p, _ in ch]


# ------------------------------------------------------------------------------------------- route

PLACEHOLDER = re.compile(r"\{[0-9a-z_]*\}|<c[0-9]+>|</c[0-9]*>|%[0-9]*\$?[sd]|[0-9]+")
DETECT = [
    ("url", re.compile(r"(https?://|www\.)\S+|\b[a-z0-9-]+\.(com|net|org|io|gg|xyz|ru|cn|ly)\b", re.I)),
    ("email", re.compile(r"[^\s@]+@[^\s@]+\.[a-z]{2,}", re.I)),
    ("handle", re.compile(r"(^|\s)@[A-Za-z0-9_]{2,}")),
    ("invisible", re.compile("[​-‏‪-‮⁠-⁩﻿-]")),
    ("phone", re.compile(r"\+?\d[\d \-]{8,}\d")),
]


def text_of(v):
    if isinstance(v, str):
        return v
    if isinstance(v, dict) and isinstance(v.get("t"), str):
        return v["t"]
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


def detector_hits(s):
    return [name for name, rx in DETECT if rx.search(s)]


def critical_ids(repo, rev, game):
    ids = set()
    for p in tree_paths(repo, rev):
        if p.startswith("games/%s/strings/" % game) and p.endswith(".jsonl"):
            for line in (show(repo, rev, p) or b"").decode("utf-8", "replace").splitlines():
                v = jload(line.encode())
                if isinstance(v, dict) and v.get("critical") is True and isinstance(v.get("id"), str):
                    ids.add(v["id"])
    return ids


def lang_parts(p):
    m = re.fullmatch(r"games/(" + GAME_DIR + r")/langs/([A-Za-z0-9-]{2,16})/(.+)", p)
    return (m.group(1), m.group(2), m.group(3)) if m else None


REVERT_LINE = re.compile(r"^Revert-line:[ \t]*(" + GAME_DIR + r"(?:~[a-z0-9][a-z0-9_-]{0,31})?)/([A-Za-z0-9-]{2,16})/(\S+)[ \t]+(\S.{2,})$", re.M)
HISTORY_COMMITS = 500


def revert_reasons(repo, base, head):
    """{(game, lang, id): reason} from `Revert-line: <game>/<lang>/<id> <reason>` lines in the PR's commit
    messages (base..head; GitHub's web upload puts the description into the commit message)."""
    out = {}
    for m in REVERT_LINE.finditer(git(repo, "log", "--format=%B", "%s..%s" % (base, head))):
        out[(m.group(1), m.group(2), m.group(3))] = m.group(4).strip()
    return out


def older_texts(repo, revs, path, cache):
    """{id: {text: commit}} of every text a shard had in the first-parent history of `revs` (the base
    branch and main, the release history), newest first, up to HISTORY_COMMITS commits each."""
    if path in cache:
        return cache[path]
    seen, texts = set(), {}
    for rev in revs:
        for c in git(repo, "rev-list", "--first-parent", "-n", str(HISTORY_COMMITS), rev, "--", path).split():
            for at in (c, c + "^1"):
                v = jload(show(repo, at, path))
                blob = json.dumps(v, sort_keys=True) if isinstance(v, dict) else None
                if blob is None or blob in seen:
                    continue
                seen.add(blob)
                for k, t in v.items():
                    texts.setdefault(k, {}).setdefault(json.dumps(t, sort_keys=True, ensure_ascii=False), c[:12])
    cache[path] = texts
    return texts


def route(repo, base, head, release_base, author, owner, routes, pub):
    """Labels for a PR (design 10.2), the approvals each needs, and the contributor-field refusals.

    Stale copies (plan Phase 4 gaps, L37a finding 4): a contributor's shard line that goes back to a text
    the line had earlier in the base branch's or main's history, over the different text the base has now,
    is refused: typically a web upload of a file exported before another contributor's change, which
    would silently undo it. A commit-message line `Revert-line: <game>/<lang>/<id> <reason>` accepts an
    intended revert (the reviewer sees the reason)."""
    rows = routes["rows"]
    for r in rows:
        r["_rx"] = re.compile(r["match"])
    problems, labels, why = [], {}, []
    ch = changes(repo, base, head)
    main_dirs = {p.split("/")[1] for p in tree_paths(repo, release_base) if p.startswith("games/")}
    lines_per_lang, hits = {}, []
    crit_cache, hist_cache = {}, {}
    reasons = revert_reasons(repo, base, head) if author != owner else {}
    reverted = []

    def add(label, reason):
        labels.setdefault(label, [])
        if reason not in labels[label]:
            labels[label].append(reason)

    for st, p, _ in ch:
        if p.lower().endswith((".js", ".mjs", ".cjs")):
            problems.append(err("%s: .js is rejected for every PR" % p))
            continue
        if is_owner_path(p):
            add("owner", p)
            continue
        named = False
        for r in rows:
            if r["label"] == "owner-catch-all" or r.get("decided") or not r["_rx"].fullmatch(p):
                continue
            named = True
            add(r["label"], p)
        if p.startswith("games/"):
            d = p.split("/")[1]
            if d not in main_dirs:
                add("new-game", "games/%s" % d)
                named = True
        if not named and re.fullmatch(r"(games|libraries)/.+", p):
            add("owner", p + " (no row names this file kind)")
        lp = lang_parts(p)
        if lp:
            game, lang, rest = lp
            old = jload(show(repo, base, p))
            new = jload(show(repo, head, p)) if st != "D" else None
            if rest in ("lang.json",) and author != owner and isinstance(old, dict) and isinstance(new, dict):
                for k in ("series", "version", "max_status"):
                    if old.get(k) != new.get(k):
                        problems.append(err("%s: contributors may not change %r (release tooling and owner only)" % (p, k)))
            if rest == "status.json" and author != owner and isinstance(new, dict):
                old = old if isinstance(old, dict) else {}
                for k, v in new.items():
                    if (v == "reviewed" or old.get(k) == "reviewed") and old.get(k) != v:
                        problems.append(err("%s: %s: only vtpkg publish sets or clears `reviewed`" % (p, k)))
            if "/" in rest and isinstance(new, dict):
                old = old if isinstance(old, dict) else {}
                if game not in crit_cache:
                    crit_cache[game] = critical_ids(repo, release_base, game) | critical_ids(repo, head, game)
                n = 0
                for k, v in new.items():
                    if old.get(k) == v:
                        continue
                    n += 1
                    if author != owner and k in old:
                        was = older_texts(repo, [base, release_base], p, hist_cache).get(k, {}).get(json.dumps(v, sort_keys=True, ensure_ascii=False))
                        if was and (game, lang, k) in reasons:
                            reverted.append({"game": game, "lang": lang, "id": k, "text_of": was, "reason": reasons[(game, lang, k)]})
                        elif was:
                            problems.append(err(
                                "%s: %s goes back to an older text (the line's text at %s), undoing a later change on the base "
                                "branch: the file was probably exported before someone else's edit. Export it again from the "
                                "current staging branch and redo your edits; if the older text is intended, add the line "
                                "`Revert-line: %s/%s/%s <reason>` to the commit message (the PR description of a web upload)"
                                % (p, k, was, game, lang, k)))
                    t, o = text_of(v), text_of(old.get(k)) if k in old else ""
                    h = detector_hits(t)
                    if h:
                        hits.append({"lang": lang, "id": k, "kinds": h})
                    if k in crit_cache[game] or (k in old and PLACEHOLDER.findall(t) != PLACEHOLDER.findall(o)):
                        add("critical", "%s/%s %s" % (game, lang, k))
                n += sum(1 for k in old if k not in new)
                lines_per_lang[(game, lang)] = lines_per_lang.get((game, lang), 0) + n
        if p.endswith("/package/manifest.json"):
            old, new = jload(show(repo, base, p)) or {}, jload(show(repo, head, p)) or {}
            for f in next(r for r in rows if r["label"] == "owner")["manifest_fields"]:
                if old.get(f) != new.get(f):
                    add("owner", "%s#%s" % (p, f))
    if author != owner:
        for root, ids in sorted(package_ids(repo, base, head, ch).items()):
            for i in ids:
                if i.startswith("c.") and not namespace_people(pub, i)[0]:
                    add("owner", "%s: new publisher %s (the first approval records the binding in community/publishers.json)" % (root, ".".join(i.split(".")[:2])))
    # language lines per release: the PR's lines plus what main..base already holds for that language
    threshold = next(r for r in rows if r["label"] == "lang-high")["threshold_lines"]
    per_release = {}
    for (game, lang), n in lines_per_lang.items():
        total = n
        if release_base != base:
            for st, p, _ in changes(repo, release_base, base):
                lp = lang_parts(p)
                if lp and lp[:2] == (game, lang) and "/" in lp[2]:
                    a, b = jload(show(repo, release_base, p)) or {}, jload(show(repo, base, p)) or {}
                    total += sum(1 for k in set(a) | set(b) if a.get(k) != b.get(k))
        per_release["%s/%s" % (game, lang)] = total
        if total > threshold or any(h["lang"] == lang for h in hits):
            add("lang-high", "%s/%s: %d changed line(s) this release%s" % (game, lang, total, ", detector hit" if any(h["lang"] == lang for h in hits) else ""))
    if "lang-high" in labels:
        labels.pop("lang-low", None)
    # pages-decl needs test frames in the package. When the owner changes a package of their own (`vt.`),
    # its frames, the game's pictures, may stay off the public repo: no public frames, an owner item to tick. So it is for a package that asks for assets.private_source (owner-only, design 6.6)
    if "pages-decl" in labels:
        head_paths = tree_paths(repo, head)
        private = {}
        for reason in labels["pages-decl"]:
            root = reason.split("/package/")[0]
            pkg = root + "/package/tests/frames/"
            if any(x.startswith(pkg) and x.endswith(".png") for x in head_paths):
                continue
            if root not in private:
                man = jload(show(repo, head, root + "/package/manifest.json"))
                asked = man.get("requests_grants") if isinstance(man, dict) else None
                private[root] = (author == owner and isinstance(man, dict) and str(man.get("id", "")).startswith("vt.")) or (
                    isinstance(asked, list) and any(isinstance(g, dict) and g.get("grant") == "assets.private_source" for g in asked))
            if private[root]:
                add("owner", "%s/package: no public test frames (the frames are held privately)" % root)
            else:
                problems.append(err("%s: tier D pages, recipes and images need test frames under %s" % (reason, pkg)))
    approvals = {}
    for lab in labels:
        row = next((r for r in rows if r["label"] == lab), None) or next(r for r in rows if r["label"] == "owner")
        approvals[lab] = row.get("approve", {"owner": True})
    return problems, {"labels": {k: sorted(v) for k, v in sorted(labels.items())}, "approvals": approvals,
                      "lines_per_release": per_release, "detector_hits": hits, "reverted_lines": reverted, "author": author}


def coverage(routes):
    rows = routes["rows"]
    problems = []
    for kind, v in routes["file_kinds"].items():
        if kind == "about":
            continue
        sample, want = v
        if want == "none":
            continue
        if want == "owner-only-path":
            if not is_owner_path(sample):
                problems.append(err("file kind %s: %s is not an owner-only path" % (kind, sample)))
            continue
        got = [r["label"] for r in rows if r["label"] != "owner-catch-all" and re.fullmatch(r["match"], sample)]
        if want not in got:
            problems.append(err("file kind %s: %s is routed to %s, not %s" % (kind, sample, got or "only the catch-all", want)))
    return problems


# ------------------------------------------------------------------------------------------- dco

SIGNOFF = re.compile(r"^Signed-off-by: (.+) <([^<>\s]+)>\s*$", re.M)


def dco(repo, base, head):
    problems = []
    log = git(repo, "log", "--no-merges", "--format=%H%x00%an%x00%ae%x00%B%x01", "%s..%s" % (base, head))
    for rec in [r for r in log.split("\x01") if r.strip()]:
        sha, name, email, body = rec.strip("\n").split("\x00", 3)
        offs = SIGNOFF.findall(body)
        if not any(e.lower() == email.lower() for _, e in offs):
            problems.append(err("commit %s: no `Signed-off-by: %s <%s>` (DCO; a pseudonym and the GitHub noreply email are fine)" % (sha[:12], name, email)))
    return problems


# ------------------------------------------------------------------------------------------- png

FRAME_MAX = (960, 540)
FRAME_BYTES = 2 << 20
FRAMES_PER_PACKAGE = 20
ALLOWED_CHUNKS = {b"IHDR", b"IDAT", b"IEND"}


def png_chunks(b):
    if not b or not b.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a PNG")
    at, out = 8, []
    while at + 8 <= len(b):
        n, t = struct.unpack(">I4s", b[at:at + 8])
        out.append((t, b[at + 8:at + 8 + n]))
        at += 12 + n
        if t == b"IEND":
            break
    return out


def png_decode(b, max_w=3840, max_h=2160):
    """8-bit grey or RGBA only (design 4.10). Returns (w, h, channels, rows)."""
    ch = png_chunks(b)
    if ch[0][0] != b"IHDR":
        raise ValueError("no IHDR first")
    w, h, depth, ct, _, _, il = struct.unpack(">IIBBBBB", ch[0][1])
    if w == 0 or h == 0 or w > max_w or h > max_h:
        raise ValueError("%dx%d is over %dx%d" % (w, h, max_w, max_h))
    if depth != 8 or ct not in (0, 6) or il != 0:
        raise ValueError("only 8-bit grey or RGBA, not interlaced")
    n = 1 if ct == 0 else 4
    data = zlib.decompressobj().decompress(b"".join(d for t, d in ch if t == b"IDAT"), w * h * n + h + 1)
    stride = w * n
    if len(data) < (stride + 1) * h:
        raise ValueError("short image data")
    rows, prev = [], bytearray(stride)
    for y in range(h):
        f = data[y * (stride + 1)]
        cur = bytearray(data[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = cur[i - n] if i >= n else 0
            up = prev[i]
            c = prev[i - n] if i >= n else 0
            if f == 1:
                cur[i] = (cur[i] + a) & 255
            elif f == 2:
                cur[i] = (cur[i] + up) & 255
            elif f == 3:
                cur[i] = (cur[i] + ((a + up) >> 1)) & 255
            elif f == 4:
                p = a + up - c
                pa, pb, pc = abs(p - a), abs(p - up), abs(p - c)
                cur[i] = (cur[i] + (a if pa <= pb and pa <= pc else up if pb <= pc else c)) & 255
            elif f != 0:
                raise ValueError("bad filter")
        rows.append(bytes(cur))
        prev = cur
    return w, h, n, rows


def grey(w, h, n, rows):
    if n == 1:
        return rows
    return [bytes((r[i] * 30 + r[i + 1] * 59 + r[i + 2] * 11) // 100 for i in range(0, len(r), 4)) for r in rows]


def write_pgm(path, w, h, rows, x0, y0, x1, y1):
    with open(path, "wb") as f:
        f.write(b"P5\n%d %d\n255\n" % (x1 - x0, y1 - y0))
        for y in range(y0, y1):
            f.write(rows[y][x0:x1])


def load_patterns(path):
    with open(path, encoding="utf-8") as f:
        return [re.compile(l.strip(), re.I) for l in f if l.strip() and not l.startswith("#")]


SEQUENCE = re.compile(r"games/[^/]+/package/tests/sequences/[^/]+\.json")
SEQUENCE_BYTES = 1 << 20


def texts(v, key=""):
    """Every string of a JSON value, but for the names of files, instances and events."""
    if isinstance(v, dict):
        for k, x in v.items():
            yield from texts(x, k)
    elif isinstance(v, list):
        for x in v:
            yield from texts(x, key)
    elif isinstance(v, str) and key not in ("frame", "instance", "event"):
        yield v


def sequence_text(repo, head, path, patterns):
    """A sequence (9.1.10) holds what was read on its frames, on places its own pictures need not show:
    the same system-UI text is refused in its words. (Other players' slots are vtpkg check's.)"""
    b = show(repo, head, path)
    if len(b) > SEQUENCE_BYTES:
        return [err("%s: %d bytes, at most %d" % (path, len(b), SEQUENCE_BYTES))]
    try:
        v = json.loads(b.decode("utf-8"))
        lines = list(texts(v))
        # (an engine may give a line word by word)
        for e in v.get("entries", []) if isinstance(v, dict) else []:
            ocr = e.get("ocr") if isinstance(e, dict) else None
            for words in ocr.values() if isinstance(ocr, dict) else []:
                lines.append(" ".join(texts(words)))
    except (ValueError, RecursionError, AttributeError, TypeError) as e:
        return [err("%s: not JSON a sequence can be (%s)" % (path, type(e).__name__))]
    hits = sorted({rx.pattern for rx in patterns for l in lines if rx.search(l)})
    return [err("%s: system-UI text in the recorded words (%s); record the span again without it (design 4.10 privacy)" % (path, "; ".join(hits)))] if hits else []


def frames(repo, base, head, tesseract, patterns):
    """Frame privacy (10.3 step 4; 4.10): metadata-free 8-bit grey/RGBA PNGs within the caps, and no
    system-UI text in the notification band or the gamertag plates (OCR), nor in the words a
    sequence recorded."""
    problems, report = [], []
    frame_rx = re.compile(r"(games/[^/]+/package/tests/frames/[^/]+|(games|libraries)/[^/]+/evidence/.+)\.png")
    head_paths = tree_paths(repo, head)
    per_pkg = {}
    for p in head_paths:
        m = re.fullmatch(r"(games/[^/]+/package)/tests/frames/[^/]+\.png", p)
        if m:
            per_pkg[m.group(1)] = per_pkg.get(m.group(1), 0) + 1
    for pkg, n in per_pkg.items():
        if n > FRAMES_PER_PACKAGE:
            problems.append(err("%s: %d committed frames, at most %d" % (pkg, n, FRAMES_PER_PACKAGE)))
    for st, p, _ in changes(repo, base, head):
        if st != "D" and SEQUENCE.fullmatch(p):
            problems.extend(sequence_text(repo, head, p, patterns))
        if st == "D" or not frame_rx.fullmatch(p):
            continue
        b = show(repo, head, p)
        if len(b) > FRAME_BYTES:
            problems.append(err("%s: %d bytes, at most %d" % (p, len(b), FRAME_BYTES)))
            continue
        try:
            extra = sorted({t.decode("latin-1") for t, _ in png_chunks(b)} - {c.decode() for c in ALLOWED_CHUNKS})
            if extra:
                problems.append(err("%s: metadata or extra chunks %s (re-encode the frame; the Studio export does)" % (p, ", ".join(extra))))
                continue
            w, h, n, rows = png_decode(b, *FRAME_MAX)
        except ValueError as e:
            problems.append(err("%s: %s" % (p, e)))
            continue
        if tesseract == "none":
            report.append({"frame": p, "ocr": "skipped"})
            continue
        g = grey(w, h, n, rows)
        regions = {"notification band": (0, 0, w, max(1, h * 15 // 100)), "top-right plate": (w * 70 // 100, 0, w, max(1, h * 25 // 100)), "bottom-left plate": (0, h * 85 // 100, w * 30 // 100, h)}
        found = []
        with tempfile.TemporaryDirectory() as td:
            for name, (x0, y0, x1, y1) in regions.items():
                pg = os.path.join(td, "crop.pgm")
                write_pgm(pg, w, h, g, x0, y0, x1, y1)
                r = subprocess.run([tesseract, pg, "-", "--psm", "6"], capture_output=True, check=False)
                if r.returncode != 0:
                    problems.append(err("%s: tesseract failed: %s" % (p, r.stderr.decode("utf-8", "replace").strip()[:200])))
                    break
                text = r.stdout.decode("utf-8", "replace")
                for rx in patterns:
                    if rx.search(text):
                        found.append("%s: %r" % (name, rx.pattern))
        if found:
            problems.append(err("%s: system-UI text in the frame (%s); crop or redact it (design 4.10 privacy)" % (p, "; ".join(found))))
        report.append({"frame": p, "ocr": "checked", "hits": found})
    return problems, report


# ------------------------------------------------------------------------------------------- images

EMOJI_CP = re.compile("^(?:[©®‼-㊙\U0001F000-\U0001FAFF\U0001F1E6-\U0001F1FF‍️⃣#*0-9\U0001F3FB-\U0001F3FF\U000E0020-\U000E007F])+$")


def images(repo, base, head, zxing_mode):
    """Image lint (10.3 step 5): QR/barcode rejection (zxing-cpp), the NSFW flag hook, and the emoji
    `char` single-RGI shape check. Glyph-override correlation and margin are vtpkg check (4.9.2)."""
    problems, notes = [], []
    try:
        import zxingcpp  # noqa: PLC0415 (installed by check.yml, pinned)
    except ImportError:
        zxingcpp = None
        if zxing_mode == "required":
            problems.append(err("zxing-cpp is not installed (check.yml installs the pinned version)"))
        else:
            notes.append("QR/barcode lint skipped: zxing-cpp not installed")
    img_rx = re.compile(r"(games/[^/]+/package|libraries/[^/]+)/images/.+\.png")
    for st, p, _ in changes(repo, base, head):
        if st == "D":
            continue
        if img_rx.fullmatch(p):
            b = show(repo, head, p)
            try:
                # (a store picture is as large as the store asks for: the Studio's widest is 1280x720)
                w, h, n, rows = png_decode(b, 1280 if "/images/marketing/" in p else 1024, 1024)
            except ValueError as e:
                problems.append(err("%s: %s" % (p, e)))
                continue
            if zxingcpp is not None:
                g = b"".join(grey(w, h, n, rows))
                view = memoryview(bytearray(g)).cast("B", [h, w])
                found = zxingcpp.read_barcodes(view)
                if found:
                    problems.append(err("%s: decodes as a QR code or barcode (%s); not accepted" % (p, found[0].format)))
            notes.append("%s: NSFW classifier not configured (owner picks the model, B-item); flagged for Review mode" % p)
        if p.endswith("/package/emoji.json"):
            v = jload(show(repo, head, p))
            for e in (v or {}).get("refs", []) if isinstance(v, dict) else []:
                c = e.get("char") if isinstance(e, dict) else None
                if not isinstance(c, str) or not c or len(c) > 16 or not EMOJI_CP.match(c) or c.count("️") > 4:
                    problems.append(err("%s: char %r is not a single RGI emoji" % (p, c)))
    return problems, notes


# ------------------------------------------------------------------------------------------- summary

def clean(s, n=200):
    """A contributor string for the bot's JSON: printable, no backticks or @, at most n chars."""
    s = "".join(c if (c.isprintable() and c not in "`@" and not ("​" <= c <= "‏" or "‪" <= c <= "‮" or "⁠" <= c <= "⁩")) else "\\u%04x" % ord(c) for c in str(s))
    return s if len(s) <= n else s[:n] + "…"


def summary(repo, base, head, routed, pr, renders):
    ch = changes(repo, base, head)
    size = 0
    strings = {}
    new_images, emoji, grants = [], [], []
    for st, p, _ in ch:
        a = show(repo, base, p)
        b = show(repo, head, p) if st != "D" else None
        size += len(b or b"") - len(a or b"")
        lp = lang_parts(p)
        if lp and "/" in lp[2]:
            old, new = jload(a) or {}, jload(b) or {}
            k = "%s/%s" % lp[:2]
            s = strings.setdefault(k, {"added": 0, "changed": 0, "removed": 0})
            for i, v in new.items():
                if i not in old:
                    s["added"] += 1
                elif old[i] != v:
                    s["changed"] += 1
            s["removed"] += sum(1 for i in old if i not in new)
        if st != "D" and "/images/" in p and p.endswith(".png"):
            (emoji if "/images/emoji/" in p else new_images).append(clean(p))
        if p.endswith("/package/manifest.json"):
            o, n = (jload(a) or {}).get("requests_grants"), (jload(b) or {}).get("requests_grants")
            if o != n:
                grants.append({"manifest": clean(p), "requests_grants": clean(json.dumps(n, sort_keys=True), 400)})
    rend = []
    if renders and os.path.isdir(renders):
        for d, _, files in os.walk(renders):
            rend += [os.path.relpath(os.path.join(d, f), renders).replace(os.sep, "/") for f in files]
        rend.sort()
    return {
        "kind": "check-summary", "pr": int(pr),
        "labels": {clean(k): [clean(x) for x in v] for k, v in routed["labels"].items()},
        "approvals": routed["approvals"],
        "strings": strings, "size_delta_bytes": size,
        "new_images": new_images, "emoji_refs": emoji, "grants": grants,
        "flagged_lines": [{"lang": clean(h["lang"]), "id": clean(h["id"]), "kinds": h["kinds"]} for h in routed["detector_hits"]][:200],
        "cost_delta": "see the vtpkg cost report step (pages-decl)",
        "renders": [clean(r) for r in rend if r.endswith(".png")][:20],
    }


# ------------------------------------------------------------------------------------------- main

def arg(argv, k, default=None):
    if k in argv:
        i = argv.index(k)
        if i + 1 < len(argv):
            return argv[i + 1]
    if default is None:
        raise SystemExit(err("%s is required" % k))
    return default


def finish(problems, out_obj=None, out=None, ok="ok"):
    if out and out_obj is not None:
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(out_obj, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
    for p in problems:
        print(p)
    if problems:
        return 1
    print(ok)
    return 0


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    cmd, a = argv[0], argv[1:]
    routes_default = os.path.join(ROOT_DEFAULT, "tools", "risk-routes.json")
    if cmd == "coverage":
        with open(arg(a, "--routes", routes_default), encoding="utf-8") as f:
            return finish(coverage(json.load(f)), ok="coverage: every file kind maps to a row")
    repo, base, head = arg(a, "--repo"), arg(a, "--base"), arg(a, "--head")
    if cmd == "paths":
        probs, ch = check_paths(repo, base, head, int(arg(a, "--author-id")), int(arg(a, "--owner-id")), publishers(arg(a, "--publishers", os.devnull)),
                                word_list(arg(a, "--reserved", os.devnull)), word_list(arg(a, "--exe-denylist", os.devnull)),
                                reviewer_ids(arg(a, "--reviewers")) if "--reviewers" in a else frozenset())
        return finish(probs, ch, arg(a, "--out", ""), "paths: %d file(s), ok" % len(ch))
    if cmd == "route":
        with open(arg(a, "--routes", routes_default), encoding="utf-8") as f:
            routes = json.load(f)
        probs, r = route(repo, base, head, arg(a, "--release-base", base), int(arg(a, "--author-id")), int(arg(a, "--owner-id")), routes, publishers(arg(a, "--publishers", os.devnull)))
        return finish(probs, r, arg(a, "--out", ""), "route: labels %s" % ", ".join(r["labels"]) if r["labels"] else "route: no label")
    if cmd == "dco":
        return finish(dco(repo, base, head), ok="dco: every commit signed off")
    if cmd == "frames":
        pats = load_patterns(arg(a, "--patterns"))
        probs, rep = frames(repo, base, head, arg(a, "--tesseract", "tesseract"), pats)
        return finish(probs, rep, arg(a, "--out", ""), "frames: %d frame(s) checked" % len(rep))
    if cmd == "images":
        probs, notes = images(repo, base, head, arg(a, "--zxing", "required"))
        for n in notes:
            print("::notice::" + n)
        return finish(probs, ok="images: ok")
    if cmd == "summary":
        with open(arg(a, "--route"), encoding="utf-8") as f:
            routed = json.load(f)
        s = summary(repo, base, head, routed, arg(a, "--pr"), arg(a, "--renders", ""))
        return finish([], s, arg(a, "--out"), "summary: written")
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

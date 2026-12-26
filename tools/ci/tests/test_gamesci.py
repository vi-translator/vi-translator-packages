"""Tests for tools/ci/gamesci.py (plan L30). Standard library only; needs git on PATH.

    python -m unittest discover -s tools/ci/tests
"""

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
CI = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(CI))
sys.path.insert(0, CI)

import gamesci  # noqa: E402

OWNER, ALICE, BOB, CAROL = 1194488, 5001, 5002, 5003
ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Alice", GIT_AUTHOR_EMAIL="alice@example.invalid",
           GIT_COMMITTER_NAME="Alice", GIT_COMMITTER_EMAIL="alice@example.invalid", HOME=tempfile.gettempdir())


def png(w, h, colour=0, extra=b""):
    """An 8-bit greyscale PNG, optionally with an extra chunk before IDAT."""
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes([colour]) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)) + extra
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def text_chunk():
    d = b"Comment\x00secret"
    return struct.pack(">I", len(d)) + b"tEXt" + d + struct.pack(">I", zlib.crc32(b"tEXt" + d) & 0xFFFFFFFF)


class Repo:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="gamesci-")
        self.git("init", "-q", "-b", "main")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "core.protectNTFS", "false")  # commit_index writes Windows-reserved names on purpose

    def git(self, *a, check=True):
        r = subprocess.run(["git", "-C", self.dir] + list(a), env=ENV, capture_output=True, check=False)
        if check and r.returncode:
            raise AssertionError(r.stderr.decode())
        return r.stdout.decode().strip()

    def write(self, files):
        for p, v in files.items():
            f = os.path.join(self.dir, p)
            if v is None:
                os.remove(f)
                continue
            os.makedirs(os.path.dirname(f), exist_ok=True)
            if isinstance(v, (dict, list)):
                v = json.dumps(v, ensure_ascii=False, indent=1).encode() + b"\n"
            elif isinstance(v, str):
                v = v.encode()
            with open(f, "wb") as fh:
                fh.write(v)

    def commit(self, files, msg="change", signoff=True):
        self.write(files)
        self.git("add", "-A")
        if signoff:
            msg += "\n\nSigned-off-by: Alice <alice@example.invalid>"
        self.git("commit", "-q", "--allow-empty", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def commit_index(self, files, msg="change"):
        """Commit through the index only (names Windows cannot create: con.json, case twins)."""
        for p, v in files.items():
            r = subprocess.run(["git", "-C", self.dir, "hash-object", "-w", "--stdin"], input=json.dumps(v).encode(),
                               env=ENV, capture_output=True, check=True)
            self.git("update-index", "--add", "--cacheinfo", "100644,%s,%s" % (r.stdout.decode().strip(), p))
        self.git("commit", "-q", "-m", msg + "\n\nSigned-off-by: Alice <alice@example.invalid>")
        return self.git("rev-parse", "HEAD")

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def routes():
    with open(os.path.join(ROOT, "tools", "risk-routes.json"), encoding="utf-8") as f:
        return json.load(f)


BASE_FILES = {
    "README.md": "x\n",
    "catalog/owner-state.json": {"owner_github_id": OWNER},
    "games/g1/package/manifest.json": {"id": "vt.g1", "game": "g1"},
    "games/g1/strings/catalog.jsonl": '{"id":"a","text":"Start"}\n',
    "games/g1/langs/fr/lang.json": {"lang": "fr", "series": 1, "version": "1.0.0", "max_status": "community"},
    "games/g1/langs/fr/status.json": {"a": "community"},
    "games/g1/langs/fr/menu/main.json": {"a": "Commencer"},
    "libraries/lib1/recipes/r.json": {"x": 1},
}


class Base(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.base = self.r.commit(BASE_FILES, "base")
        self.pub = {"namespaces": {"acme": {"github_user_id": BOB, "libraries": ["lib1"]}}}

    def tearDown(self):
        self.r.close()

    def paths(self, files, author=ALICE, **kw):
        head = self.r.commit(files)
        return gamesci.check_paths(self.r.dir, self.base, head, author, OWNER, self.pub, **kw)

    def route(self, files, author=ALICE):
        head = self.r.commit(files)
        return gamesci.route(self.r.dir, self.base, head, self.base, author, OWNER, routes(), self.pub)


class Paths(Base):
    def test_translation_ok(self):
        probs, ch = self.paths({"games/g1/langs/fr/menu/main.json": {"a": "Demarrer"}})
        self.assertEqual(probs, [])
        self.assertEqual(ch, [{"status": "M", "path": "games/g1/langs/fr/menu/main.json"}])

    def test_owner_paths_refused_for_contributors_only(self):
        probs, _ = self.paths({"tools/x.json": {}, "catalog/owner-state.json": {"owner_github_id": ALICE}})
        self.assertEqual(len(probs), 2)
        self.assertTrue(all("owner-only path" in p for p in probs))
        self.r.git("reset", "-q", "--hard", self.base)
        probs, _ = self.paths({"tools/x.json": {}}, author=OWNER)
        self.assertEqual(probs, [])

    def test_review_exceptions_are_a_reviewers(self):
        f = gamesci.EXCEPTIONS
        e = lambda by, sha="a": {"folder": "g1", "code": "text_link", "sha256": sha * 64, "at": "x", "reason": "the game's own words", "by": by}
        doc = lambda *l: {"kind": "review-exceptions", "exceptions": list(l)}
        self.base = self.r.commit({f: doc(e(OWNER))})
        def says(files, author, word):
            probs, _ = self.paths(files, author=author, reviewers=frozenset([BOB]))
            self.r.git("reset", "-q", "--hard", self.base)
            self.assertEqual([word in p for p in probs], [True] if word else [], probs)
        says({f: doc(e(OWNER), e(BOB, "b"))}, BOB, None)
        says({f: doc(e(OWNER), e(ALICE, "b"))}, ALICE, "only a reviewer")
        says({f: doc(e(OWNER), e(OWNER, "b"))}, BOB, "your own id")
        says({f: doc()}, BOB, "another reviewer")
        says({f: doc(e(OWNER), e(BOB, "b")), "games/g1/package/areas.json": {}}, BOB, "of its own")
        says({f: "x"}, BOB, "not a list")
        says({f: doc()}, OWNER, None)

    def test_code_archives_exec_bits(self):
        probs, _ = self.paths({
            "games/g1/package/x.js": "1",
            "games/g1/package/data.zip": b"PK\x03\x04rest",
            "games/g1/package/fake.json": b"MZ\x90\x00binary",
            "games/g1/package/shebang.json": "#!/bin/sh\necho\n",
        })
        text = "\n".join(probs)
        self.assertIn("x.js: code files", text)
        self.assertIn("data.zip: archives", text)
        self.assertIn("fake.json: an executable", text)
        self.assertIn("shebang.json: a script", text)

    def test_exec_bit(self):
        self.r.write({"games/g1/package/a.json": {}})
        self.r.git("add", "-A")
        self.r.git("update-index", "--chmod=+x", "games/g1/package/a.json")
        self.r.git("commit", "-q", "-m", "x")
        probs, _ = gamesci.check_paths(self.r.dir, self.base, "HEAD", ALICE, OWNER, self.pub)
        self.assertTrue(any("executable bit" in p for p in probs), probs)

    def test_outside_allow_list_and_extensions(self):
        probs, _ = self.paths({"games/g1/notes.json": {}, "games/g1/langs/fr/readme.txt": "x", "other/x.json": {}})
        text = "\n".join(probs)
        self.assertIn("games/g1/notes.json: outside the contributor paths", text)
        self.assertIn("readme.txt: only .json", text)
        self.assertIn("other/x.json: outside", text)

    def test_variant_folders(self):
        probs, _ = self.paths({"games/g1~dlc/package/manifest.json": {"id": "c.alice.g1-dlc"}, "games/g1~dlc/evidence/cost.json": {}})
        self.assertEqual(probs, [])
        self.r.git("reset", "-q", "--hard", self.base)
        probs, _ = self.paths({"games/g1~dlc/langs/fr/x/y.json": {}})
        self.assertTrue(any("outside the contributor paths" in p for p in probs))

    def test_windows_names_and_case(self):
        head = self.r.commit_index({"games/g1/package/con.json": {}, "games/g1/package/Tables.json": {}, "games/g1/package/tables.json": {}})
        probs, _ = gamesci.check_paths(self.r.dir, self.base, head, ALICE, OWNER, self.pub)
        text = "\n".join(probs)
        self.assertIn("reserved name on Windows", text)
        self.assertIn("differ only in case", text)

    def test_library_publisher(self):
        probs, _ = self.paths({"libraries/lib1/recipes/r.json": {"x": 2}})
        self.assertTrue(any("publisher or maintainers" in p for p in probs))
        self.r.git("reset", "-q", "--hard", self.base)
        probs, _ = self.paths({"libraries/lib1/recipes/r.json": {"x": 2}}, author=BOB)
        self.assertEqual(probs, [])

    def test_reserved_ids_and_exe_denylist(self):
        probs, _ = self.paths({"games/official/package/manifest.json": {}}, reserved={"official"})
        self.assertTrue(any("reserved id" in p for p in probs), probs)
        self.r.git("reset", "-q", "--hard", self.base)
        probs, _ = self.paths({"games/g1/package/manifest.json": {"id": "vt.g1", "detect": {"window": {"exe": ["Explorer.exe"]}}}},
                              exe_deny={"explorer.exe"})
        self.assertTrue(any("not a game executable" in p for p in probs), probs)


class Namespaces(Base):
    """c.<publisher>.* only from its bound publisher or maintainers; vt.* is the owner's (design 8.3; plan L37a)."""

    def setUp(self):
        super().setUp()
        self.pub["namespaces"]["c.alice"] = {"github_user_id": ALICE, "maintainers": [ALICE, {"id": CAROL, "scope": ["c.alice.other"]}]}

    def test_bound_publisher_ok_and_others_refused(self):
        man = {"games/g2/package/manifest.json": {"id": "c.alice.g2", "game": "g2"}}
        probs, _ = self.paths(man)
        self.assertEqual(probs, [])
        self.r.git("reset", "-q", "--hard", self.base)
        probs, _ = self.paths(man, author=BOB)
        self.assertTrue(any("bound to another publisher" in p for p in probs), probs)

    def test_scoped_maintainer(self):
        probs, _ = self.paths({"games/g2/package/manifest.json": {"id": "c.alice.g2"}}, author=CAROL)
        self.assertTrue(any("bound to another publisher" in p for p in probs), probs)
        self.r.git("reset", "-q", "--hard", self.base)
        probs, _ = self.paths({"games/g2/package/manifest.json": {"id": "c.alice.other"}}, author=CAROL)
        self.assertEqual(probs, [])

    def test_any_file_of_a_bound_package_counts(self):
        head = self.r.commit({"games/g2/package/manifest.json": {"id": "c.alice.g2"}})
        self.base = head
        probs, _ = self.paths({"games/g2/package/pages/p.json": {"id": "p"}}, author=BOB)
        self.assertTrue(any("bound to another publisher" in p for p in probs), probs)

    def test_new_vt_package_is_the_owners(self):
        probs, _ = self.paths({"games/g3/package/manifest.json": {"id": "vt.g3"}})
        self.assertTrue(any("the vt namespace is the owner's" in p for p in probs), probs)
        self.r.git("reset", "-q", "--hard", self.base)
        probs, _ = self.paths({"games/g3/package/manifest.json": {"id": "vt.g3"}}, author=OWNER)
        self.assertEqual(probs, [])
        self.r.git("reset", "-q", "--hard", self.base)
        probs, _ = self.paths({"games/g1/package/manifest.json": {"id": "vt.g1", "game": "g1", "about": "x"}})
        self.assertEqual(probs, [])  # an existing vt package: contributors may propose changes (routed)

    def test_unbound_namespace_is_an_owner_item(self):
        probs, r = self.route({"games/g2/package/manifest.json": {"id": "c.dave.g2"}}, author=BOB)
        self.assertTrue(any("new publisher c.dave" in x for x in r["labels"].get("owner", [])), r["labels"])
        self.r.git("reset", "-q", "--hard", self.base)
        probs, _ = self.paths({"games/g2/package/manifest.json": {"id": "c.dave.g2"}}, author=BOB)
        self.assertEqual(probs, [])


class Route(Base):
    def test_lang_low(self):
        probs, r = self.route({"games/g1/langs/fr/menu/main.json": {"a": "Demarrer"}})
        self.assertEqual(probs, [])
        self.assertEqual(list(r["labels"]), ["lang-low"])
        self.assertEqual(r["approvals"]["lang-low"]["language_reviewers"], 1)

    def test_lang_high_over_threshold(self):
        big = {"k%d" % i: "v%d" % i for i in range(501)}
        probs, r = self.route({"games/g1/langs/fr/menu/big.json": big})
        self.assertIn("lang-high", r["labels"])
        self.assertNotIn("lang-low", r["labels"])

    def test_new_game_and_owner(self):
        probs, r = self.route({"games/g2/package/manifest.json": {"id": "vt.g2"}})
        self.assertIn("new-game", r["labels"])
        self.assertIn("owner", r["labels"])  # id/game/detect in a manifest are owner-routed fields

    def test_contributor_field_refusals(self):
        probs, _ = self.route({
            "games/g1/langs/fr/lang.json": {"lang": "fr", "series": 2, "version": "1.0.0", "max_status": "community"},
            "games/g1/langs/fr/status.json": {"a": "reviewed"},
        })
        text = "\n".join(probs)
        self.assertIn("'series'", text)
        self.assertIn("only vtpkg publish sets or clears `reviewed`", text)

    def test_owner_may_change_series(self):
        probs, _ = self.route({"games/g1/langs/fr/lang.json": {"lang": "fr", "series": 2, "version": "1.0.0", "max_status": "community"}}, author=OWNER)
        self.assertEqual(probs, [])

    def test_pages_decl_needs_frames(self):
        probs, r = self.route({"games/g1/package/pages/menu.json": {"page": "menu"}})
        if "pages-decl" in r["labels"]:
            self.assertTrue(any("test frames" in p for p in probs), probs)

    def test_the_owners_frames_are_an_owner_item(self):
        asks = [{"grant": "assets.private_source", "reason": "r"}]
        for man, author, fine in (({"id": "vt.g1"}, OWNER, True), ({"id": "vt.g1", "requests_grants": asks}, OWNER, True), ({"id": "c.alice.g1"}, OWNER, False), ({"id": "vt.g1"}, ALICE, False)):
            probs, r = self.route({"games/g1/package/manifest.json": man, "games/g1/package/pages/menu.json": {"page": "menu"}}, author=author)
            self.assertIn("pages-decl", r["labels"])
            self.assertEqual(any("test frames" in p for p in probs), not fine, probs)
            self.assertEqual(any("no public test frames" in x for x in r["labels"].get("owner", [])), fine, r["labels"])


class StaleCopies(Base):
    """A web upload of a shard exported before another contributor's change (L37a finding 4)."""

    def setUp(self):
        super().setUp()
        sh = "games/g1/langs/fr/menu/main.json"
        self.sh = sh
        self.r.commit({sh: {"a": "Commencer", "b": "Quitter"}}, "two lines")
        # carol's change, merged on the base branch
        self.base = self.r.commit({sh: {"a": "Lancer", "b": "Quitter"}}, "carol: a")

    def test_reverting_another_change_fails(self):
        probs, _ = self.route({self.sh: {"a": "Commencer", "b": "Sortir"}})
        text = "\n".join(probs)
        self.assertIn("a goes back to an older text", text)
        self.assertIn("Revert-line: g1/fr/a <reason>", text)
        self.assertNotIn(": b goes back", text)

    def test_a_reason_accepts_it(self):
        self.r.write({self.sh: {"a": "Commencer", "b": "Sortir"}})
        self.r.git("add", "-A")
        self.r.git("commit", "-q", "-m", "fix\n\nRevert-line: g1/fr/a the old wording matches the in-game button\n\nSigned-off-by: A <a@example.invalid>")
        head = self.r.git("rev-parse", "HEAD")
        probs, r = gamesci.route(self.r.dir, self.base, head, self.base, ALICE, OWNER, routes(), self.pub)
        self.assertEqual(probs, [])
        self.assertEqual([x["id"] for x in r["reverted_lines"]], ["a"])

    def test_new_text_and_owner_pass(self):
        probs, _ = self.route({self.sh: {"a": "Demarrer", "b": "Quitter"}})
        self.assertEqual(probs, [])
        self.r.git("reset", "-q", "--hard", self.base)
        probs, _ = self.route({self.sh: {"a": "Commencer", "b": "Quitter"}}, author=OWNER)
        self.assertEqual(probs, [])

    def test_release_history_on_main(self):
        # main published "Ouvrir" earlier; the base (staging) now has "Lancer": going back to it fails too
        self.r.git("checkout", "-q", "-b", "staging")
        main = self.r.git("rev-parse", "main")
        head = self.r.commit({self.sh: {"a": "Commencer", "b": "Quitter"}})
        probs, _ = gamesci.route(self.r.dir, self.base, head, main, ALICE, OWNER, routes(), self.pub)
        self.assertTrue(any("goes back to an older text" in p for p in probs), probs)


class Coverage(unittest.TestCase):
    def test_every_kind_routed(self):
        self.assertEqual(gamesci.coverage(routes()), [])

    def test_missing_row_fails(self):
        rt = routes()
        rt["rows"] = [r for r in rt["rows"] if r["label"] != "catalog"]
        self.assertTrue(gamesci.coverage(rt))


class Dco(Base):
    def test_signed_and_unsigned(self):
        self.r.commit({"games/g1/langs/fr/menu/main.json": {"a": "1"}})
        head = self.r.commit({"games/g1/langs/fr/menu/main.json": {"a": "2"}}, signoff=False)
        probs = gamesci.dco(self.r.dir, self.base, head)
        self.assertEqual(len(probs), 1)
        self.assertIn("no `Signed-off-by: Alice", probs[0])


class Frames(Base):
    F = "games/g1/package/tests/frames/f1.png"

    def test_clean_frame(self):
        head = self.r.commit({self.F: png(64, 36)})
        probs, rep = gamesci.frames(self.r.dir, self.base, head, "none", [])
        self.assertEqual(probs, [])
        self.assertEqual(rep[0]["ocr"], "skipped")

    def test_metadata_and_caps(self):
        head = self.r.commit({self.F: png(8, 8, extra=text_chunk()), "games/g1/package/tests/frames/big.png": png(961, 10)})
        probs, _ = gamesci.frames(self.r.dir, self.base, head, "none", [])
        text = "\n".join(probs)
        self.assertIn("metadata or extra chunks tEXt", text)
        self.assertIn("big.png", text)

    def test_too_many_frames(self):
        files = {"games/g1/package/tests/frames/f%02d.png" % i: png(4, 4) for i in range(21)}
        head = self.r.commit(files)
        probs, _ = gamesci.frames(self.r.dir, self.base, head, "none", [])
        self.assertTrue(any("21 committed frames" in p for p in probs))

    @unittest.skipUnless(shutil.which("tesseract") or os.path.exists(r"C:\Program Files\Tesseract-OCR\tesseract.exe"), "tesseract not installed")
    def test_ocr_runs_on_blank_frame(self):
        exe = shutil.which("tesseract") or r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        head = self.r.commit({self.F: png(320, 180, colour=255)})
        listed = os.path.join(self.r.dir, "patterns.txt")
        with open(listed, "w", encoding="utf-8") as f:
            f.write("# as `vtpkg system-ui` prints it\n\\bis now (online|offline)\\b\n")
        pats = gamesci.load_patterns(listed)
        self.assertEqual(len(pats), 1)
        probs, rep = gamesci.frames(self.r.dir, self.base, head, exe, pats)
        self.assertEqual(probs, [])
        self.assertEqual(rep[0]["ocr"], "checked")


class Sequences(Base):
    F = "games/g1/package/tests/sequences/talk.seq.json"

    def check(self, seq, name=F):
        head = self.r.commit({name: seq if isinstance(seq, bytes) else json.dumps(seq).encode()})
        listed = os.path.join(self.r.dir, "patterns.txt")
        with open(listed, "w", encoding="utf-8") as f:
            f.write("# as `vtpkg system-ui` prints it\n\\bis\\s+now\\s+online\\b\n\\bfriend\\s+request\\b\n\\bPSN\\b\n")
        pats = gamesci.load_patterns(listed)
        return gamesci.frames(self.r.dir, self.base, head, "none", pats)[0]

    @staticmethod
    def seq(*words):
        return {"entries": [{"t_ms": 0, "frame": "tests/frames/psn.png", "ocr": {"windows": [{"rect": [0.1, 0.8, 0.1, 0.05], "text": w, "line": 0} for w in words]}}], "events": [], "payloads": []}

    def test_a_games_own_words_pass(self):
        self.assertEqual(self.check(self.seq("Meet me at", "the old harbour.")), [])

    def test_system_ui_words_are_refused_whole_or_word_by_word(self):
        for words in (["Tom is now online"], ["is", "now", "online"], ["PSN"]):
            probs = self.check(self.seq(*words))
            self.assertEqual(len(probs), 1, words)
            self.assertIn("system-UI text in the recorded words", probs[0])
        s = self.seq("fine")
        s["payloads"] = [{"entry": 0, "instance": "a", "payload": {"text": "a friend request"}}]
        self.assertEqual(len(self.check(s)), 1)

    def test_what_is_no_sequence_is_refused_not_raised(self):
        for b in (b"{", b"\xff", b"[" * 100000, b'{"entries": 3}', b'{"entries": [{"ocr": {"windows": 3}}, 4]}', b" " * ((1 << 20) + 1)):
            for p in self.check(b):
                self.assertTrue(p.startswith("::error::"), p)
        self.assertEqual(len(self.check(b" " * ((1 << 20) + 1))), 1)


class Images(Base):
    def test_emoji_and_optional_zxing(self):
        head = self.r.commit({
            "games/g1/package/images/logo.png": png(16, 16),
            "games/g1/package/emoji.json": {"refs": [{"char": "\U0001F600", "img": "images/emoji/1f600_1.png"}, {"char": "ab", "img": "images/emoji/x.png"}]},
        })
        probs, notes = gamesci.images(self.r.dir, self.base, head, "optional")
        self.assertEqual(len(probs), 1)
        self.assertIn("'ab'", probs[0])
        self.assertTrue(any("NSFW" in n for n in notes))

    def test_a_store_picture_may_be_as_wide_as_the_store_asks(self):
        head = self.r.commit({"games/g1/package/images/marketing/gate.png": png(1280, 720)})
        self.assertEqual(gamesci.images(self.r.dir, self.base, head, "optional")[0], [])
        head = self.r.commit({"games/g1/package/images/marketing/big.png": png(1920, 1080), "games/g1/package/images/templates/gate.png": png(1280, 720)})
        probs = gamesci.images(self.r.dir, self.base, head, "optional")[0]
        self.assertEqual(sorted(p.split("/")[-1].split(":")[0] for p in probs), ["big.png", "gate.png"])
        self.assertTrue(all("is over" in p for p in probs), probs)


class Summary(Base):
    def test_summary_is_sanitised(self):
        head = self.r.commit({"games/g1/langs/fr/menu/main.json": {"a": "Demarrer", "b": "x"},
                              "games/g1/package/images/`@evil.png": png(4, 4)})
        _, routed = gamesci.route(self.r.dir, self.base, head, self.base, ALICE, OWNER, routes(), self.pub)
        s = gamesci.summary(self.r.dir, self.base, head, routed, "7", "")
        self.assertEqual(s["pr"], 7)
        self.assertEqual(s["strings"]["g1/fr"], {"added": 1, "changed": 1, "removed": 0})
        blob = json.dumps(s)
        self.assertNotIn("`", blob)
        self.assertNotIn("@evil", blob)


if __name__ == "__main__":
    unittest.main()

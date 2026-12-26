"""tools/evidence/grant_evidence.py on synthetic inputs: a stand-in `vtpkg cost-report`, made-up calibration
tables and a made-up labels summary (no game data). Checks that build writes every evidence file, that
check reproduces them byte for byte and catches an edit or a stray file, and that the grants request
stays a pending request. Also: the canonical (`vtpkg fmt`) output, the CI form of check without the
private labels summary, and the binding check against the package folder.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import grant_evidence as ge  # noqa: E402

# a stand-in for `vtpkg cost-report` (the memo spacing in the recipe decides the OCR rate) and for
# `vtpkg fmt` (rewrites the file in a fixed form, as the real one does)
FAKE_VTPKG = r'''
import json, re, sys
if sys.argv[1] == "fmt":
    obj = json.load(open(sys.argv[2], encoding="utf-8"))
    open(sys.argv[2], "w", encoding="utf-8", newline="\n").write(json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    sys.exit(0)
src = open(sys.argv[2], encoding="utf-8").read()
m = re.search(r'"min_interval_ms": (\d+)', src)
ms = int(m.group(1)) if m else 250
rows = []
limits = {"desktop": 11, "phone": 7, "tv": 7, "low": 4}
for c in ("desktop", "phone", "tv", "low"):
    for col in ("standard", "extended"):
        ocr = -(-13 * 1000 // ms)
        lim = limits[c] if col == "extended" else 2
        v = [] if (col == "extended" and ocr <= lim) else ["TotalOcr { load: %d, limit: %d }" % (ocr, lim)]
        if col == "standard":
            v.append("Firing { kind: Frame, ocr: 13 }")
        rows.append({"class": c, "column": col, "tier_extended": col == "extended",
                     "grants": ["budget.extended:" + c] if col == "extended" else [],
                     "per_frame_u": 10, "per_second": {"u": 100, "ocr": ocr}, "bodies": [],
                     "firings": [], "stages": [{"stage": "frame", "u": 1000, "ocr": 13}],
                     "state_instance_bytes": 0, "state_package_bytes": 0, "scratch_bytes": 0,
                     "async_jobs_per_s_instance": 0, "async_jobs_per_s_package": 0,
                     "fits": not v, "violations": v})
print(json.dumps({"kind": "vtpkg-cost-report", "v": 1, "recipe": "r", "version": "1.0.0",
                  "recipe_sha256": "0" * 64, "params": {}, "area_frac": None, "instances": 1,
                  "binder_grants": [], "rows": rows}))
'''

RECIPE = '{"recipe": "r", "stages": {"frame": [{"memo": {"ttl_ms": 2000 }}]}}\n'


def table(cls):
    row = {"device_class": cls, "emulator_profile": "emu-" + cls, "measured_at": "2026-01-01T00:00:00Z",
           "core_ref": "test", "source_set": "main", "reader_fps": 5.0, "memory_peak_mb_measured": 100.0,
           "memory_cap_mb": 150.0, "ocr_latency_factor": 3.0,
           "ocr_latency_ms": {"<=256k": {"n": 4, "p50": 100.0, "p95": 200.0, "p99": 200.0}},
           "step_family": "predicate", "budget_class": "Standard", "units_per_ms_measured": 30.0,
           "units_per_ms_budget": 10.0, "rolling_budget_units": {"frame_share": 0.5, "per_frame": 1.0, "per_second": 2.0}}
    return {"kind": "vt-calibration", "v": 1, "frames": 8, "factors": {"time": 3.0}, "rows": [row]}


class GrantEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ge-test-")
        p = lambda n: os.path.join(self.tmp, n)  # noqa: E731
        with open(p("fake_vtpkg.py"), "w", encoding="utf-8") as f:
            f.write(FAKE_VTPKG)
        # a launcher the generator can call as one executable
        if os.name == "nt":
            vt = p("vtpkg.cmd")
            with open(vt, "w", encoding="utf-8") as f:
                f.write('@"%s" -I "%s" %%*\n' % (sys.executable, p("fake_vtpkg.py")))
        else:
            vt = p("vtpkg")
            with open(vt, "w", encoding="utf-8") as f:
                f.write('#!/bin/sh\nexec "%s" -I "%s" "$@"\n' % (sys.executable, p("fake_vtpkg.py")))
            os.chmod(vt, 0o755)
        with open(p("recipe.json"), "w", encoding="utf-8") as f:
            f.write(RECIPE)
        self.args = ["--vtpkg", vt, "--recipe", p("recipe.json"), "--labels-summary", p("labels.json"),
                     "--core-ref", "test@0", "--package", "c.test.game", "--out", p("evidence"),
                     "--grants-request", p("grants-request.json")]
        for c in ge.CLASSES:
            with open(p(c + ".json"), "w", encoding="utf-8") as f:
                json.dump(table(c), f)
            self.args += ["--table", "%s=%s" % (c, p(c + ".json"))]
        with open(p("labels.json"), "w", encoding="utf-8") as f:
            json.dump({"frames": 100, "label_fps": 2, "labels_sha256": "1" * 64,
                       "per_page_frames": {"reader:area:subtitles": 40, "reader:speaker": 5, "menu": 50}}, f)
        self.p = p

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cmd(self, cmd):
        return ge.main([cmd] + self.args)

    def test_build_then_check(self):
        self.assertEqual(self.run_cmd("build"), 0)
        ev = self.p("evidence")
        for c in ge.CLASSES:
            d = json.load(open(os.path.join(ev, "budget.extended.%s.json" % c), encoding="utf-8"))
            self.assertEqual(d["grant"], "budget.extended:" + c)
            self.assertFalse(d["need"]["standard_fits_at_any_spacing"])
            self.assertEqual(d["need"]["frame_firing_ocr"], 13)
            self.assertTrue(d["status"].startswith("draft"))
        # the fake's limits: 13000/ms <= limit -> desktop 1200, phone/tv 2000, low 4000
        fits = {c: json.load(open(os.path.join(ev, "budget.extended.%s.json" % c), encoding="utf-8"))["need"]["extended_fits_from_memo_ms"] for c in ge.CLASSES}
        self.assertEqual(fits, {"desktop": 1200, "phone": 2000, "tv": 2000, "low": 4000})
        sd = json.load(open(os.path.join(ev, "strikes.degrade.json"), encoding="utf-8"))
        self.assertEqual(sd["core_use"]["subtitle_frames"], 40)
        self.assertEqual(sd["core_use"]["rank_among_pages"], 2)
        gr = json.load(open(self.p("grants-request.json"), encoding="utf-8"))
        self.assertEqual(gr["package"], "c.test.game")
        self.assertTrue(all(r["decision"] == "pending" and "decided" not in r for r in gr["requests"]))
        self.assertTrue(all(len(r["reason"]) <= 200 and len(r["evidence"]) <= 16 for r in gr["requests"]))
        self.assertLessEqual(len(gr["requests"]), 8)
        self.assertEqual(self.run_cmd("check"), 0)
        # the owner's decision is no difference; another request is
        gr["version"] = "9.9.9"
        gr["requests"][0].update(decision="granted", decided="2026-12-24T00:00:00Z")
        for reason, rc in ((gr["requests"][0]["reason"], 0), ("another", 1)):
            gr["requests"][0]["reason"] = reason
            with open(self.p("grants-request.json"), "w", encoding="utf-8") as h:
                json.dump(gr, h)
            self.assertEqual(self.run_cmd("check"), rc)

    def test_check_catches_edits_and_strays(self):
        self.assertEqual(self.run_cmd("build"), 0)
        f = os.path.join(self.p("evidence"), "strikes.degrade.json")
        with open(f, "ab") as h:
            h.write(b" ")
        self.assertEqual(self.run_cmd("check"), 1)
        self.assertEqual(self.run_cmd("build"), 0)
        with open(os.path.join(self.p("evidence"), "stray.json"), "w") as h:
            h.write("{}")
        self.assertEqual(self.run_cmd("check"), 1)

    def test_deterministic(self):
        self.assertEqual(self.run_cmd("build"), 0)
        first = open(os.path.join(self.p("evidence"), "index.json"), "rb").read()
        self.assertEqual(self.run_cmd("build"), 0)
        self.assertEqual(first, open(os.path.join(self.p("evidence"), "index.json"), "rb").read())

    def test_output_is_formatted(self):
        self.assertEqual(self.run_cmd("build"), 0)
        for name in ("inputs.json", "strikes.degrade.json", "profiling/low.table.json"):
            raw = open(os.path.join(self.p("evidence"), name), "rb").read()
            self.assertEqual(raw, (json.dumps(json.loads(raw), indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))

    def test_check_without_the_private_summary(self):
        self.assertEqual(self.run_cmd("build"), 0)
        args = [a for a in self.args]
        i = args.index("--labels-summary")
        del args[i:i + 2]
        self.assertEqual(ge.main(["check"] + args), 0)
        # a cost report edit is still caught; the corpus-derived file is taken as given
        f = os.path.join(self.p("evidence"), "cost", "subtitle_stack.memo-floor.json")
        with open(f, "ab") as h:
            h.write(b" ")
        self.assertEqual(ge.main(["check"] + args), 1)
        with self.assertRaises(SystemExit):
            ge.main(["build"] + args)

    def test_binding_must_match_the_package(self):
        pkg = self.p("package")
        os.makedirs(pkg)
        grants = ["budget.extended:" + c for c in ("phone", "tv", "low", "desktop")] + [
            "strikes.degrade"]
        def write_pkg(max_bands=4, h=0.118, asked=grants):
            json.dump({"id": "c.test.game", "instances": "instances.json", "areas": "areas.json",
                       "requests_grants": [{"grant": g, "reason": "r"} for g in asked]}, open(os.path.join(pkg, "manifest.json"), "w"))
            sub = {"passes": ["brightest", "white_or_colour", "outlined"]}
            if max_bands is not None:
                sub["max_bands"] = max_bands
            json.dump({"subtitles": sub}, open(os.path.join(pkg, "instances.json"), "w"))
            json.dump({"areas": [{"id": "subtitles", "w": 0.8, "h": h}]}, open(os.path.join(pkg, "areas.json"), "w"))
        args = self.args + ["--package-dir", pkg]
        # (max_bands is costed at its worst case: the binding may use fewer bands, or the recipe's default)
        for ok in ({}, {"max_bands": 1}, {"max_bands": None}):
            write_pkg(**ok)
            self.assertEqual(ge.main(["build"] + args), 0)
        for bad in ({"max_bands": 5}, {"max_bands": 0}, {"max_bands": "4"}, {"h": 0.2}, {"asked": grants[:-1]}):
            write_pkg(**bad)
            with self.assertRaises(SystemExit):
                ge.main(["build"] + args)

    def test_missing_table(self):
        args = [a for a in self.args]
        i = args.index("--table")
        del args[i:i + 2]
        with self.assertRaises(SystemExit):
            ge.main(["build"] + args)


if __name__ == "__main__":
    unittest.main()

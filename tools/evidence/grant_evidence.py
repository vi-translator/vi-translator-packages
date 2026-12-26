#!/usr/bin/env python3
"""Grant evidence for a package (design §6.6, §10.3 step 5b): requested, never decided or signed here.

    python tools/evidence/grant_evidence.py build --vtpkg <vtpkg> --recipe <subtitle_stack@1.recipe.json>
        --table <class>=<table.json>... --labels-summary <summary.json> --core-ref <ref>
        [--package vt.gta6] [--version 1.0.0] [--out games/gta6/evidence]
        [--grants-request games/gta6/package/grants-request.json] [--package-dir games/gta6/package]
    python tools/evidence/grant_evidence.py check  (the same arguments; --labels-summary optional)

`build` writes the evidence files; `check` rebuilds them in a temporary folder and fails unless every
file is byte-identical, which is what owner CI (`evidence.yml`) reproduces before the owner decides.
Every file is written in `vtpkg fmt` canonical form (the pinned vtpkg formats it), so the PR's
`vtpkg fmt --check` passes on the evidence as it does on the package.

`--package-dir` checks that the binding costed here covers the one the package ships (the subtitles
instance's `passes` and the subtitles area's size as costed; its `max_bands` at most the costed worst case, or
left to the recipe's default) and that the manifest requests every
grant the request file lists. `check` without `--labels-summary` is the CI form: the labelled corpus
is private game data and never in the repo, so `strikes.degrade.json` is taken from the evidence as
given and listed as not reproduced; the owner reproduces it locally with the summary.

Ported from the packs repo's tools/grant_evidence.py (plan L18) for the games repo (plan L33).

Inputs (none is committed by this tool except as the derived evidence):
- the `vtpkg cost-report` of the package's subtitle binding (the extended-budget "cost report"),
  run once per memo spacing in MEMO_SWEEP_MS so the owner sees where each class starts to fit;
- one vt-bench calibration table per device class (the "profiling run on the reference device of
  that class": emulators only in Phase 0, `int-corpus-notes`), copied under `profiling/`;
- the labelled-corpus summary (aggregate frame counts per page, no game text) for `strikes.degrade`.

Everything here is a request: `grants-request.json` gets `decision: pending` for each grant and no
`decided` time. The owner writes the decision there, for one version of the package (`check` leaves that part
alone), and `vtpkg publish` puts what is granted in the CATALOG-signed detail blob (§6.6).
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction

CLASSES = ("desktop", "phone", "tv", "low")
GENERATOR = "tools/evidence/grant_evidence.py"
RECIPE_SOURCE = ("core crates/vtpkg-validate/schema/examples/subtitle_stack@1.recipe.json, frozen at "
                 "tools/evidence/frozen/recipes/ (the §4.6.9 example; not yet core.recipes/subtitle_stack@1)")
GRANTS_X_STATUS = ("prepared in Phase 2 (L18); filed in Phase 4 (L33) through the Release PR; "
                   "every decision pending (the owner's); nothing signed")
CORPUS_FILES = ("strikes.degrade.json",)
# the recipe's memo as written (no min_interval_ms: the 250 ms floor), then spaced variants
MEMO_SWEEP_MS = (None, 1000, 1200, 1500, 2000, 2500, 3000, 4000)
MEMO_ANCHOR = '"ttl_ms": 2000 }'
# the package's subtitle binding (gta6.instances.json `subtitle_stack`): the params the cost depends on
BINDING_PARAMS = (
    ("max_bands", "4"),
    ("passes", '["brightest", "white_or_colour", "outlined"]'),
)
# the params costed at their worst case: the package may bind less (or leave them to the recipe's default, 1 band)
UPPER_BOUND_PARAMS = ("max_bands",)
# gta6.areas.json `subtitles`: 0.80 x 0.118 of the frame
AREA_FRAC = "4/5x59/500"
EVIDENCE_KIND = "vt-grant-evidence"
STATUS = "draft: not calibration grade"
CAVEATS = [
    "Profiling ran on emulators (Phase 0 rule: no real devices); the reference-device runs of §6.6 are still to do.",
    "The host was loaded while the tables were measured (int-corpus-notes: 72-91%; desktop table: a 24 h fuzz batch was running). Re-run on an idle host before filing.",
    "8 frames (clip01 0-4 s) per table; the calibration table is to be published from a longer GTA set and the non-GTA set (q47 open).",
    "OCR latency in every table is the host record pass's (ocr_source: host): no device OCR build yet, so the four classes show the same OCR numbers and ocr_throughput is not per device.",
    "The safety factors are the proposed defaults; the owner sets them after R0.",
    "The static check uses vt-budget's class params, which are PLACEHOLDER_R0 until the calibration table replaces them.",
    "The cost report covers the subtitle binding only: screen_chat and the hub map read use heavy steps whose costs are PLACEHOLDER_R0 and core.recipes (L09) is not on this core ref.",
]


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(p):
    with open(p, "rb") as f:
        return sha256_bytes(f.read())


def dump(obj):
    return (json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def canonical(vtpkg, name, data, tmp):
    """`data` as `vtpkg fmt` writes it (the file name decides the kind, so it is kept)."""
    d = os.path.join(tmp, "canon")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, os.path.basename(name))
    with open(path, "wb") as f:
        f.write(data)
    out = subprocess.run([vtpkg, "fmt", path], capture_output=True, check=False)
    if out.returncode != 0:
        raise SystemExit("vtpkg fmt %s failed: %s" % (name, out.stderr.decode("utf-8", "replace").strip()))
    with open(path, "rb") as f:
        res = f.read()
    os.remove(path)
    return res


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def spaced(src, ms):
    if ms is None:
        return src
    text = src.decode("utf-8")
    if text.count(MEMO_ANCHOR) != 1:
        raise SystemExit("recipe: the memo anchor %r is not there exactly once" % MEMO_ANCHOR)
    return text.replace(MEMO_ANCHOR, '"ttl_ms": 2000, "min_interval_ms": %d }' % ms, 1).encode("utf-8")


def cost_report(vtpkg, recipe_bytes, tmp):
    path = os.path.join(tmp, "recipe-%s.json" % sha256_bytes(recipe_bytes)[:16])
    write(path, recipe_bytes)
    args = [vtpkg, "cost-report", path, "--area-frac", AREA_FRAC]
    for k, v in BINDING_PARAMS:
        args += ["--param", "%s=%s" % (k, v)]
    out = subprocess.run(args, capture_output=True, check=False)
    if out.returncode != 0:
        raise SystemExit("vtpkg cost-report failed: %s" % out.stderr.decode("utf-8", "replace").strip())
    report = json.loads(out.stdout.decode("utf-8"))
    if report.get("kind") != "vtpkg-cost-report" or report.get("v") != 1:
        raise SystemExit("vtpkg cost-report: unexpected output kind")
    return report


def row(report, cls, column):
    for r in report["rows"]:
        if r["class"] == cls and r["column"] == column:
            return r
    raise SystemExit("cost report: no %s/%s row" % (cls, column))


def frame_ocr(r):
    for s in r["stages"]:
        if s["stage"] == "frame":
            return s["ocr"]
    return 0


def table_summary(table):
    rows = table.get("rows") or []
    if not rows:
        raise SystemExit("calibration table without rows")
    if table.get("kind") != "vt-calibration":
        raise SystemExit("not a vt-calibration table")
    first = rows[0]
    fams = {}
    for r in rows:
        fams.setdefault(r["step_family"], {})[r["budget_class"]] = {
            "units_per_ms_measured": r["units_per_ms_measured"],
            "units_per_ms_budget": r["units_per_ms_budget"],
            "rolling_budget_units": r["rolling_budget_units"],
        }
    ocr = first.get("ocr_latency_ms") or {}
    # sequential OCR throughput the measured p50/p95 allow, before and after the latency factor
    factor = first.get("ocr_latency_factor") or 1.0
    throughput = {}
    for bucket, v in sorted(ocr.items()):
        if v.get("p50"):
            throughput[bucket] = {
                "ocr_per_s_at_p50": round(1000.0 / v["p50"], 3),
                "ocr_per_s_at_p95": round(1000.0 / v["p95"], 3),
                "ocr_per_s_at_p95_with_factor": round(1000.0 / (v["p95"] * factor), 3),
            }
    return {
        "device_class": first["device_class"],
        "emulator_profile": first["emulator_profile"],
        "measured_at": first["measured_at"],
        "core_ref": first["core_ref"],
        "source_set": first["source_set"],
        "frames": table.get("frames"),
        "step_ms_p95": table.get("step_ms_p95"),
        "factors": table.get("factors"),
        "ocr_source": table.get("ocr_source", "device"),
        "reader_fps": first["reader_fps"],
        "memory_peak_mb_measured": first["memory_peak_mb_measured"],
        "memory_cap_mb": first["memory_cap_mb"],
        "ocr_latency_ms": ocr,
        "ocr_throughput": throughput,
        "step_families": fams,
    }


def check_binding(pkg_dir, requests):
    """The package ships the binding this evidence costs, and its manifest requests every grant."""
    def load(n):
        with open(os.path.join(pkg_dir, n), "rb") as f:
            return json.loads(f.read().decode("utf-8"))
    man = load("manifest.json")
    inst = load(man.get("instances", "instances.json")).get("subtitles") or {}
    for k, v in BINDING_PARAMS:
        got, costed = inst.get(k), json.loads(v)
        if k in UPPER_BOUND_PARAMS:
            # (the evidence costs the param's worst case: a binding at or under it, or the recipe's own default when
            # the instance leaves it out, costs no more; vt.gta6 1.3.0 leaves max_bands out, plan L43)
            if got is None or (isinstance(got, int) and not isinstance(got, bool) and 1 <= got <= costed):
                continue
        elif got == costed:
            continue
        raise SystemExit("%s: instances subtitles.%s is %r, the evidence costs %s" % (pkg_dir, k, got, v))
    areas = load(man.get("areas", "areas.json")).get("areas") or []
    sub = [x for x in areas if x.get("id") == "subtitles"]
    if len(sub) != 1:
        raise SystemExit("%s: no single subtitles area" % pkg_dir)
    w, _, h = AREA_FRAC.partition("x")
    if Fraction(str(sub[0].get("w"))) != Fraction(w) or Fraction(str(sub[0].get("h"))) != Fraction(h):
        raise SystemExit("%s: the subtitles area is %sx%s, the evidence costs %s" % (pkg_dir, sub[0].get("w"), sub[0].get("h"), AREA_FRAC))
    asked = {g.get("grant") for g in man.get("requests_grants") or []}
    missing = [g for g in requests if g not in asked]
    if missing:
        raise SystemExit("%s: manifest requests_grants lacks %s" % (pkg_dir, ", ".join(missing)))


def generate(a, out, tmp, given=None):
    """Writes every evidence file under `out`; returns {relative path: sha256}. `given` is the
    evidence folder whose corpus-derived files are taken as they are (check without the summary)."""
    files = {}

    def put(rel, data):
        if os.path.basename(rel) in CORPUS_FILES and given is not None:
            with open(os.path.join(given, rel), "rb") as f:
                data = f.read()
        else:
            data = canonical(a.vtpkg, rel, data, tmp)
        write(os.path.join(out, rel), data)
        files[rel] = sha256_bytes(data)

    with open(a.recipe, "rb") as f:
        recipe = f.read()
    tables = {}
    for t in a.table:
        cls, _, path = t.partition("=")
        if cls not in CLASSES or not path:
            raise SystemExit("--table wants <class>=<table.json>, class one of %s" % ", ".join(CLASSES))
        if cls in tables:
            raise SystemExit("--table %s given twice" % cls)
        tables[cls] = path
    missing = [c for c in CLASSES if c not in tables]
    if missing:
        raise SystemExit("--table missing for: %s" % ", ".join(missing))

    # cost reports
    reports = {}
    for ms in MEMO_SWEEP_MS:
        src = spaced(recipe, ms)
        rep = cost_report(a.vtpkg, src, tmp)
        name = "cost/subtitle_stack.memo-%s.json" % ("floor" if ms is None else "%dms" % ms)
        put(name, dump(rep))
        reports[ms] = (name, rep)

    # profiling tables, copied as they are
    summaries = {}
    for cls in CLASSES:
        with open(tables[cls], "rb") as f:
            data = f.read()
        put("profiling/%s.table.json" % cls, data)
        summaries[cls] = table_summary(json.loads(data.decode("utf-8")))

    if a.labels_summary:
        with open(a.labels_summary, "rb") as f:
            labels_raw = f.read()
        labels = json.loads(labels_raw.decode("utf-8"))
        labels_in = {"labels_sha256": labels.get("labels_sha256"), "summary_sha256": sha256_bytes(labels_raw),
                     "frames": labels.get("frames"), "label_fps": labels.get("label_fps")}
    else:
        # CI form: the corpus summary is private; its fingerprint comes from the evidence as given
        with open(os.path.join(given, "inputs.json"), "rb") as f:
            labels_in = json.loads(f.read().decode("utf-8"))["labels"]
        labels = {}

    inputs = {
        "kind": "vt-grant-evidence-inputs",
        "v": 1,
        "package": a.package,
        "version": a.version,
        "core_ref": a.core_ref,
        "generator": GENERATOR,
        "recipe": {"sha256": sha256_bytes(recipe), "source": RECIPE_SOURCE},
        "binding": {"params": {k: json.loads(v) for k, v in BINDING_PARAMS}, "area_frac": AREA_FRAC,
                    "memo_sweep_ms": ["floor" if m is None else m for m in MEMO_SWEEP_MS],
                    "memo_variant": "min_interval_ms added to the read memo; 'floor' is the recipe as written (250 ms)"},
        "tables": {cls: {"sha256": files["profiling/%s.table.json" % cls], "copy": "profiling/%s.table.json" % cls} for cls in CLASSES},
        "labels": labels_in,
        "reproduce": "python tools/evidence/grant_evidence.py check --vtpkg <pinned vtpkg> (same arguments as build; evidence.yml runs it without the private labels summary)",
        "caveats": CAVEATS,
    }
    put("inputs.json", dump(inputs))

    # budget.extended:<class>
    floor_name, floor = reports[None]
    evidence_for = {}
    for cls in CLASSES:
        std = row(floor, cls, "standard")
        ext = row(floor, cls, "extended")
        sweep = []
        fits_from = None
        for ms in MEMO_SWEEP_MS:
            name, rep = reports[ms]
            e = row(rep, cls, "extended")
            s = row(rep, cls, "standard")
            sweep.append({"memo_min_interval_ms": "floor" if ms is None else ms, "report": name,
                          "standard_fits": s["fits"], "extended_fits": e["fits"],
                          "per_second": e["per_second"], "extended_violations": e["violations"]})
            if fits_from is None and e["fits"]:
                fits_from = "floor" if ms is None else ms
        prof = summaries[cls]
        need = {
            "frame_firing_ocr": frame_ocr(ext),
            "standard_frame_firing_limit_ocr": 4,
            "extended_frame_firing_limit_ocr": 16,
            "standard_fits_at_any_spacing": any(x["standard_fits"] for x in sweep),
            "extended_fits_from_memo_ms": fits_from,
            "standard_violations_as_written": std["violations"],
        }
        # what one worst firing costs in measured OCR time on this class's reference profile
        firing_ms = {}
        for bucket, v in sorted(prof["ocr_latency_ms"].items()):
            if v.get("p95"):
                firing_ms[bucket] = {"p50_ms": round(need["frame_firing_ocr"] * v["p50"], 1),
                                     "p95_ms": round(need["frame_firing_ocr"] * v["p95"], 1)}
        need["worst_firing_sequential_ocr_ms"] = firing_ms
        doc = {
            "kind": EVIDENCE_KIND,
            "v": 1,
            "package": a.package,
            "version": a.version,
            "grant": "budget.extended:%s" % cls,
            "status": STATUS,
            "device_class": cls,
            "instance": "subtitles (subtitle_stack@1: 1 rows read + 4 bands x 3 passes)",
            "cost_report": {"as_written": floor_name, "sweep": sweep},
            "need": need,
            "profiling": {"table": "profiling/%s.table.json" % cls, "summary": prof},
            "caveats": CAVEATS,
        }
        rel = "budget.extended.%s.json" % cls
        put(rel, dump(doc))
        evidence_for["budget.extended:%s" % cls] = [rel, floor_name, "profiling/%s.table.json" % cls]

    # strikes.degrade: the reader whose loss breaks the core use, plus the same profiling
    ppf = labels.get("per_page_frames", {})
    frames = labels.get("frames") or 0
    sub = ppf.get("reader:area:subtitles", 0)
    spk = ppf.get("reader:speaker", 0)
    doc = {
        "kind": EVIDENCE_KIND,
        "v": 1,
        "package": a.package,
        "version": a.version,
        "grant": "strikes.degrade",
        "status": STATUS,
        "reader": "subtitles (subtitle_stack@1) and the speaker line on it",
        "core_use": {
            "labelled_frames": frames,
            "label_fps": labels.get("label_fps"),
            "subtitle_frames": sub,
            "speaker_frames": spk,
            "subtitle_share": round(sub / frames, 4) if frames else None,
            "rank_among_pages": 1 + sum(1 for k, v in ppf.items() if v > sub),
            "labels_sha256": labels.get("labels_sha256"),
            "why": "Subtitles are the most-labelled page of the corpus and the app's core use; a strike-off leaves dialogue untranslated for the rest of the session, so they must degrade (lowest priority first) instead.",
        },
        "profiling": {cls: "budget.extended.%s.json" % cls for cls in CLASSES},
        "hard_stop_unchanged": "30 s at >=1.5x the class budget or 10 throttled windows still switch the instance off (§4.8.2)",
        "caveats": CAVEATS,
    }
    put("strikes.degrade.json", dump(doc))
    evidence_for["strikes.degrade"] = ["strikes.degrade.json"] + ["budget.extended.%s.json" % c for c in CLASSES]

    files_index = {"kind": "vt-grant-evidence-index", "v": 1, "package": a.package, "version": a.version,
                   "files": dict(sorted(files.items()))}
    put("index.json", dump(files_index))

    if a.grants_request:
        reasons = {
            "budget.extended:phone": "screen_chat upright crop + whole-screen OCR; subtitle firing 13 OCR (cost report); hub map read ~18 OCR",
            "budget.extended:tv": "as phone",
            "budget.extended:low": "as phone; if declined, reduced params and an N ledger entry (§4.6.9)",
            "budget.extended:desktop": "subtitle firing worst case: 1 rows read + 4 bands x 3 passes = 13 OCR",
            "strikes.degrade": "subtitles must degrade, not switch off",
        }
        reqs = []
        for g in ("budget.extended:phone", "budget.extended:tv", "budget.extended:low", "budget.extended:desktop",
                  "strikes.degrade"):
            reqs.append({"grant": g, "reason": reasons[g], "decision": "pending",
                         "evidence": ["evidence/" + p for p in evidence_for[g]] + ["evidence/index.json"]})
        if a.package_dir:
            check_binding(a.package_dir, [r["grant"] for r in reqs])
        gr = {"package": a.package, "version": a.version, "requests": reqs, "x-status": GRANTS_X_STATUS}
        write(a.grants_request, canonical(a.vtpkg, "grants-request.json", dump(gr), tmp))
    return files


def asked(path):
    """What a request file asks for: the owner's part (decision, day, the version it was decided for) is not the generator's."""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return d.get("package"), [{k: v for k, v in r.items() if k not in ("decision", "decided")} for r in d.get("requests", [])]


def args_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=("build", "check"))
    p.add_argument("--vtpkg", required=True)
    p.add_argument("--recipe", required=True)
    p.add_argument("--table", action="append", default=[])
    p.add_argument("--labels-summary", default=None)
    p.add_argument("--core-ref", required=True)
    p.add_argument("--package", default="vt.gta6")
    p.add_argument("--version", default="1.0.0")
    p.add_argument("--out", default=os.path.join("games", "gta6", "evidence"))
    p.add_argument("--grants-request", default=None)
    p.add_argument("--package-dir", default=None)
    return p


def main(argv=None):
    a = args_parser().parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="vt-evidence-") as tmp:
        if a.cmd == "build":
            if not a.labels_summary:
                raise SystemExit("build needs --labels-summary")
            if os.path.isdir(a.out):
                shutil.rmtree(a.out)
            files = generate(a, a.out, tmp)
            print("wrote %d evidence files to %s" % (len(files), a.out))
            return 0
        fresh = os.path.join(tmp, "out")
        gr = a.grants_request
        a.grants_request = os.path.join(tmp, "grants-request.json") if gr else None
        if not a.labels_summary and not os.path.isfile(os.path.join(a.out, "inputs.json")):
            raise SystemExit("%s: no inputs.json (check without --labels-summary reads its labels fingerprint)" % a.out)
        files = generate(a, fresh, tmp, given=None if a.labels_summary else a.out)
        bad = []
        for rel, digest in sorted(files.items()):
            p = os.path.join(a.out, rel)
            if not os.path.isfile(p) or sha256_file(p) != digest:
                bad.append(rel)
        have = set()
        for root, _, names in os.walk(a.out):
            for n in names:
                have.add(os.path.relpath(os.path.join(root, n), a.out).replace(os.sep, "/"))
        extra = sorted(have - set(files))
        if gr and (not os.path.isfile(gr) or asked(gr) != asked(a.grants_request)):
            bad.append(gr)
        for rel in bad:
            print("differs: %s" % rel)
        for rel in extra:
            print("not produced by the generator: %s" % rel)
        if bad or extra:
            return 1
        skipped = [] if a.labels_summary else sorted(r for r in files if os.path.basename(r) in CORPUS_FILES)
        print("reproduced: %d files byte-identical" % (len(files) - len(skipped)))
        for rel in skipped:
            print("not reproduced (needs the private labelled corpus; the owner runs check with --labels-summary): %s" % rel)
        return 0


if __name__ == "__main__":
    sys.exit(main())

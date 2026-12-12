#!/usr/bin/env python3
"""Score vitals-mon detections against MIT-BIH reference annotations.

Scoring rules - FIXED BEFORE ANY REAL-DATA RUN (2026-12-12), not
adjusted after seeing results:
  - Match window: a detection matches a reference beat if their
    times differ by at most +/-150 ms (the AAMI EC57 convention).
    Matching is greedy in annotation time order; each annotation
    takes the nearest still-unmatched detection inside the window.
  - Scoring region starts at t = 2.0 s. PulseGuard's detector has
    a documented 2 s Pan-Tompkins learning phase in which beats
    are learned but not counted (same rule the synthetic soak is
    scored by: "the first 2 fall inside the learning phase and are
    not counted, by design"). Reference beats before 2.0 s are
    excluded from TP/FN and reported separately as n_prelearn.
    Detections before 2.0 s cannot occur (the gate is in the
    detector), but any that did would count as FP.
  - Every converted record is scored, in full. No record or
    segment is excluded for any other reason.

Inputs:  realdata/<rec>.ann.json (ground truth, from
         mitbih_convert.py) and verification/realdata/<rec>.log
         (guest console capture of the tap monitor; lines
         "BEAT <sample_idx_250Hz> <from_searchback>").
Outputs: verification/realdata/scores.csv and scores.json, plus a
         Markdown table on stdout.

Heart-rate error is reported two ways, both computed over the
scored region only: gross rate (beats / scored minutes) and
median-RR rate (60 / median RR), reference vs detected.
"""
import csv
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
REAL = os.path.join(ROOT, "realdata")
VER = os.path.join(ROOT, "verification", "realdata")

WINDOW_S = 0.150
LEARN_S = 2.0
FS_OUT = 250

RECORDS = ["100", "101", "103", "105", "106", "108", "112", "113",
           "115", "117", "119", "121", "122", "123", "200", "201",
           "203", "205", "207", "208", "209", "212", "213", "215",
           "219", "220", "221", "222", "223", "228", "230", "231",
           "232", "233", "234"]


def load_annotations(rec):
    with open(os.path.join(REAL, f"{rec}.ann.json")) as f:
        meta = json.load(f)
    beats = [a["t"] for a in meta["annotations"] if a["is_beat"]]
    return meta, sorted(beats)


def load_detections(rec):
    path = os.path.join(VER, f"{rec}.log")
    beats, final = [], None
    sb = 0
    with open(path) as f:
        for line in f:
            m = re.match(r"BEAT (\d+) (\d)", line)
            if m:
                beats.append(int(m.group(1)) / FS_OUT)
                sb += int(m.group(2))
                continue
            m = re.search(r"FINAL samples=(\d+) beats=(\d+) bpm=([\d.]+)", line)
            if m:
                final = {"samples": int(m.group(1)),
                         "beats": int(m.group(2)),
                         "bpm": float(m.group(3))}
    return sorted(beats), sb, final


def match(ann, det):
    """Greedy in annotation order; nearest unmatched detection in window."""
    used = [False] * len(det)
    tp = 0
    j0 = 0
    import bisect
    for a in ann:
        lo = bisect.bisect_left(det, a - WINDOW_S)
        best, bestd = -1, None
        j = lo
        while j < len(det) and det[j] <= a + WINDOW_S:
            if not used[j]:
                d = abs(det[j] - a)
                if bestd is None or d < bestd:
                    best, bestd = j, d
            j += 1
        if best >= 0:
            used[best] = True
            tp += 1
    fp = used.count(False)
    return tp, fp


def median_rr_bpm(times):
    if len(times) < 2:
        return 0.0
    rr = [b - a for a, b in zip(times, times[1:])]
    return 60.0 / statistics.median(rr)


def score_record(rec):
    meta, ann_all = load_annotations(rec)
    det_all, sb, final = load_detections(rec)
    t_end = meta["n_out"] / FS_OUT
    ann = [t for t in ann_all if t >= LEARN_S]
    det = [t for t in det_all if t >= LEARN_S]
    n_pre = len(ann_all) - len(ann)
    tp, fp = match(ann, det)
    fn = len(ann) - tp
    se = tp / (tp + fn) if tp + fn else 0.0
    ppv = tp / (tp + fp) if tp + fp else 0.0
    dur_min = (t_end - LEARN_S) / 60.0
    ann_gross = len(ann) / dur_min
    det_gross = len(det) / dur_min
    ann_med = median_rr_bpm(ann)
    det_med = median_rr_bpm(det)
    return {"record": rec, "lead": meta["lead"],
            "n_ann_total": len(ann_all), "n_prelearn": n_pre,
            "n_ann": len(ann), "n_det": len(det), "sb_beats": sb,
            "tp": tp, "fp": fp, "fn": fn,
            "se": round(se, 4), "ppv": round(ppv, 4),
            "ann_bpm_gross": round(ann_gross, 1),
            "det_bpm_gross": round(det_gross, 1),
            "hr_err_gross": round(abs(det_gross - ann_gross), 1),
            "ann_bpm_medrr": round(ann_med, 1),
            "det_bpm_medrr": round(det_med, 1),
            "hr_err_medrr": round(abs(det_med - ann_med), 1),
            "mon_final_bpm": final["bpm"] if final else None,
            "mon_final_beats": final["beats"] if final else None}


def main():
    rows = []
    for rec in RECORDS:
        if not os.path.exists(os.path.join(VER, f"{rec}.log")):
            print(f"{rec}: no guest log, skipped", file=sys.stderr)
            continue
        rows.append(score_record(rec))
    if not rows:
        print("no records scored", file=sys.stderr)
        return 1
    keys = list(rows[0].keys())
    with open(os.path.join(VER, "scores.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    tp = sum(r["tp"] for r in rows)
    fp = sum(r["fp"] for r in rows)
    fn = sum(r["fn"] for r in rows)
    agg = {"records": len(rows), "tp": tp, "fp": fp, "fn": fn,
           "se": round(tp / (tp + fn), 4), "ppv": round(tp / (tp + fp), 4),
           "mean_hr_err_gross": round(
               sum(r["hr_err_gross"] for r in rows) / len(rows), 2),
           "mean_hr_err_medrr": round(
               sum(r["hr_err_medrr"] for r in rows) / len(rows), 2)}
    with open(os.path.join(VER, "scores.json"), "w") as f:
        json.dump({"aggregate": agg, "per_record": rows}, f, indent=1)
    print("| Record | Ann | Det | TP | FP | FN | Se | PPV | "
          "HR gross (ann->det) | HR err |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['record']} | {r['n_ann']} | {r['n_det']} | {r['tp']} "
              f"| {r['fp']} | {r['fn']} | {r['se']:.4f} | {r['ppv']:.4f} "
              f"| {r['ann_bpm_gross']}->{r['det_bpm_gross']} "
              f"| {r['hr_err_gross']} |")
    print(f"\nAGGREGATE ({agg['records']} records): TP={tp} FP={fp} "
          f"FN={fn} Se={agg['se']:.4f} PPV={agg['ppv']:.4f} "
          f"mean HR err (gross)={agg['mean_hr_err_gross']} BPM "
          f"(median-RR)={agg['mean_hr_err_medrr']} BPM")
    return 0


if __name__ == "__main__":
    sys.exit(main())

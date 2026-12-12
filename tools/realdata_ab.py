#!/usr/bin/env python3
"""Host-replica A/B of standard Pan-Tompkins parameter variants on
the MIT-BIH records, used to choose ONE tuning change before
re-measuring in the QNX guest (the guest remains the evidence of
record; this script is design iteration, the same role
tests/replica.py already has in this project).

Variants (fixed before running):
  A  shipped detector: MWI window 25 samples (100 ms),
     noise_peak decay 0.9995/sample
  B  textbook MWI window: 38 samples (~150 ms, Pan-Tompkins' own
     integration width), decay unchanged
  C  faster noise forgetting: decay 0.9990/sample (time constant
     8 s -> 4 s), window unchanged
  D  B + C combined

The detector is tests/replica.py's Detector("sb4"), verified
against the shipped C code (split search-back thresholds, recency
and position gates, median RR). The decay constant lives inside
replica.py's detect(), so variant C/D run a source-patched copy
in memory; tests/replica.py itself is never modified.
Scoring uses the identical pre-registered rules as
tools/score_beats.py (+/-150 ms, scoring from t = 2.0 s).

Usage: realdata_ab.py [variant ...] [record ...]
"""
import importlib.util
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from score_beats import load_annotations, match, LEARN_S  # noqa: E402

REPLICA = os.path.join(ROOT, "tests", "replica.py")

AB_RECORDS = ["106", "203", "208", "228",          # worst Se in guest run 1
              "200", "233", "119", "105", "221",  # mid
              "100", "117", "122"]                # clean controls

VARIANTS = {"A": {"win": 25, "decay": "0.9995"},
            "B": {"win": 38, "decay": "0.9995"},
            "C": {"win": 25, "decay": "0.9990"},
            "D": {"win": 38, "decay": "0.9990"}}


def load_detector_cls(decay):
    with open(REPLICA) as f:
        src = f.read()
    if decay != "0.9995":
        assert "self.noise_peak *= 0.9995" in src
        src = src.replace("self.noise_peak *= 0.9995",
                          f"self.noise_peak *= {decay}")
    mod = type(sys)("replica_variant")
    mod.__file__ = REPLICA
    exec(compile(src, REPLICA, "exec"), mod.__dict__)
    return mod.Detector


def run_variant(name, records):
    cfg = VARIANTS[name]
    det_cls = load_detector_cls(cfg["decay"])
    beats_by_rec = {}

    class Rec(det_cls):
        def _register_beat(self, beat_idx, mwi, from_sb=False):
            beats_by_rec.setdefault("cur", []).append(beat_idx / 250.0)
            super()._register_beat(beat_idx, mwi, from_sb)

    agg = {"tp": 0, "fp": 0, "fn": 0}
    per = {}
    for rec in records:
        sig = np.fromfile(os.path.join(ROOT, "realdata", f"{rec}.f32"),
                          dtype="<f4")
        beats_by_rec["cur"] = []
        det = Rec("sb4")
        if cfg["win"] != 25:
            det.win = cfg["win"]
            det.ring = [0.0] * cfg["win"]
            det.ring_sum = 0.0
            det.ring_i = 0
        det.run(sig)
        det_t = sorted(t for t in beats_by_rec["cur"] if t >= LEARN_S)
        _, ann_all = load_annotations(rec)
        ann = [t for t in ann_all if t >= LEARN_S]
        tp, fp = match(ann, det_t)
        fn = len(ann) - tp
        per[rec] = (tp, fp, fn)
        agg["tp"] += tp
        agg["fp"] += fp
        agg["fn"] += fn
    se = agg["tp"] / (agg["tp"] + agg["fn"])
    ppv = agg["tp"] / (agg["tp"] + agg["fp"])
    print(f"variant {name} (win={cfg['win']}, decay={cfg['decay']}): "
          f"TP={agg['tp']} FP={agg['fp']} FN={agg['fn']} "
          f"Se={se:.4f} PPV={ppv:.4f}")
    for rec in records:
        tp, fp, fn = per[rec]
        print(f"    {rec}: Se={tp / (tp + fn):.4f} PPV="
              f"{tp / (tp + fp) if tp + fp else 1:.4f} (FN={fn}, FP={fp})")
    return agg


def main():
    args = sys.argv[1:]
    variants = [a for a in args if a in VARIANTS] or list(VARIANTS)
    records = [a for a in args if a not in VARIANTS] or AB_RECORDS
    for v in variants:
        run_variant(v, records)


if __name__ == "__main__":
    main()

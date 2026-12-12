#!/usr/bin/env python3
"""Per-record MIT-BIH results chart, generated only from the committed
score CSVs (no new measurement):
  verification/realdata/scores-run1-shipped.csv  (run 1, as shipped)
  verification/realdata/scores.csv               (run 2, tuned)
Output: verification/realdata/per-record-results.png
"""
import csv
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RD = os.path.join(ROOT, "verification", "realdata")


def load(name):
    with open(os.path.join(RD, name), newline="") as f:
        return {r["record"]: r for r in csv.DictReader(f)}


run1 = load("scores-run1-shipped.csv")
run2 = load("scores.csv")
records = sorted(run2, key=lambda r: float(run2[r]["se"]))

se2 = [float(run2[r]["se"]) for r in records]
ppv2 = [float(run2[r]["ppv"]) for r in records]
se1 = [float(run1[r]["se"]) for r in records]

agg_tp = sum(int(run2[r]["tp"]) for r in records)
agg_fp = sum(int(run2[r]["fp"]) for r in records)
agg_fn = sum(int(run2[r]["fn"]) for r in records)
agg_se = agg_tp / (agg_tp + agg_fn)
agg_ppv = agg_tp / (agg_tp + agg_fp)

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.2))

x = range(len(records))
ax1.bar([i - 0.2 for i in x], se2, width=0.4, color="#2b6cb0", label="Sensitivity (run 2)")
ax1.bar([i + 0.2 for i in x], ppv2, width=0.4, color="#9bc1e5", label="PPV (run 2)")
ax1.axhline(agg_se, color="#c53030", ls="--", lw=1,
            label=f"Aggregate Se = {agg_se:.4f}")
ax1.axhline(agg_ppv, color="#2f855a", ls=":", lw=1,
            label=f"Aggregate PPV = {agg_ppv:.4f}")
ax1.set_xticks(list(x))
ax1.set_xticklabels(records, rotation=90, fontsize=7)
ax1.set_ylim(0.65, 1.02)
ax1.set_xlabel("MIT-BIH record (MLII, full 30 min each)")
ax1.set_ylabel("Score")
ax1.set_title("Per-record sensitivity and PPV — run 2 (tuned detector)\n"
              "80,750 scored beats, +/-150 ms AAMI window", fontsize=10)
ax1.legend(fontsize=8, loc="lower left")
ax1.grid(axis="y", alpha=0.3)

for i, r in enumerate(records):
    ax2.plot([se1[i], se2[i]], [i, i], color="#a0aec0", lw=1, zorder=1)
    ax2.plot(se1[i], i, "o", color="#c53030", ms=4, zorder=2,
             label="Run 1 (as shipped)" if i == 0 else None)
    ax2.plot(se2[i], i, "o", color="#2b6cb0", ms=4, zorder=2,
             label="Run 2 (noise decay 0.9995 -> 0.9990)" if i == 0 else None)
ax2.set_yticks(list(x))
ax2.set_yticklabels(records, fontsize=7)
ax2.set_xlim(0.65, 1.02)
ax2.set_xlabel("Sensitivity")
ax2.set_title("Effect of the one-constant tuning change\n"
              "every record improved or held", fontsize=10)
ax2.legend(fontsize=8, loc="lower right")
ax2.grid(axis="x", alpha=0.3)

fig.tight_layout()
out = os.path.join(RD, "per-record-results.png")
fig.savefig(out, dpi=200)
print("wrote", out)
print(f"aggregate check: Se={agg_se:.4f} PPV={agg_ppv:.4f} "
      f"(TP {agg_tp} / FP {agg_fp} / FN {agg_fn})")

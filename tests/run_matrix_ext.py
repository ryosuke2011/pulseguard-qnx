#!/usr/bin/env python3
"""PulseGuard extended verification matrix (brush-up wave 2).

Adds, on top of tests/run_matrix.py (the canonical 32-run matrix):
  - seed robustness: the five harshest noise cells x seeds 1..5
  - more rhythms: 100 and 150 BPM under clean / white0.3 / combined
  - more white-noise levels: 0.2 and 0.5 mV
  - noisy arrest: asystole window carrying 0.3 mV white noise -
    the classification must stay ASYSTOLE and search-back must not
    invent beats in a noisy flatline

Raw captures land in verification/ext-raw-<name>.txt, the summary
in verification/ext-results.json. Guest evidence of record, same
harness style as run_matrix.py.
"""
import json, os, re, socket, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_matrix import Console, parse_gen, parse_mon, PROJECT, OUTDIR

PORT = 8908

RUNS = []
# seed robustness on the harsh cells (seed 7 is the canonical run)
for seed in (1, 2, 3, 4, 5):
    RUNS.append(("white0.3-tachy-s%d" % seed, "128 20 tachy burst seed=%d noise=0.3" % seed))
    RUNS.append(("white0.3-brady-s%d" % seed, "42 20 brady burst seed=%d noise=0.3" % seed))
    RUNS.append(("white0.3-normal-s%d" % seed, "72 20 normal burst seed=%d noise=0.3" % seed))
    RUNS.append(("combined-tachy-s%d" % seed, "128 20 tachy burst seed=%d noise=0.1 wander=0.3 hum=0.15 muscle=0.2" % seed))
    RUNS.append(("muscle0.2-tachy-s%d" % seed, "128 20 tachy burst seed=%d muscle=0.2" % seed))
# more rhythms (scenario normal keeps the requested bpm)
for bpm in (100, 150):
    RUNS.append(("clean-%d" % bpm, "%d 20 normal burst seed=7" % bpm))
    RUNS.append(("white0.3-%d" % bpm, "%d 20 normal burst seed=7 noise=0.3" % bpm))
    RUNS.append(("combined-%d" % bpm, "%d 20 normal burst seed=7 noise=0.1 wander=0.3 hum=0.15 muscle=0.2" % bpm))
# more white levels
for scen, bpm in (("normal", 72), ("tachy", 128), ("brady", 42)):
    RUNS.append(("white0.2-%s" % scen, "%d 20 %s burst seed=7 noise=0.2" % (bpm, scen)))
for scen, bpm in (("normal", 72), ("tachy", 128)):
    RUNS.append(("white0.5-%s" % scen, "%d 20 %s burst seed=7 noise=0.5" % (bpm, scen)))
# noisy arrest (flatline window carries the patient-side noise)
for seed in (1, 2, 3):
    RUNS.append(("arrest-noise0.3-s%d" % seed, "72 20 arrest burst seed=%d noise=0.3" % seed))

def parse_sb(text):
    m = re.search(r"sb_beats=(\d+)", text)
    return int(m.group(1)) if m else None

def main():
    os.makedirs(OUTDIR, exist_ok=True)
    server = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT),
                               "--bind", "0.0.0.0"], cwd=PROJECT,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    results = {}
    try:
        time.sleep(1)
        con = Console()
        for attempt in range(40):
            con.s.sendall(b"\n")
            try:
                con.read_until("#", 8)
                break
            except TimeoutError:
                if attempt == 39:
                    raise
                print("console busy, waiting (attempt %d)" % attempt, flush=True)
        dep = con.cmd("mkdir -p /data/pgtest && cd /data/pgtest && "
                      "curl -s -O http://10.0.2.2:%d/build/ecg-gen && "
                      "curl -s -O http://10.0.2.2:%d/build/vitals-mon && "
                      "chmod +x ecg-gen vitals-mon && ls -la" % (PORT, PORT),
                      "DEPLOY", timeout=60)
        print(dep[-300:])
        for name, args in RUNS:
            out = con.cmd("cd /data/pgtest && slay vitals-mon 2>/dev/null; "
                          "rm -f mon.out gen.out && "
                          "nohup ./vitals-mon > mon.out 2>&1 & sleep 1 && "
                          "./ecg-gen %s > gen.out 2>&1; sleep 2; "
                          "echo GENOUT; cat gen.out; echo MONOUT; cat mon.out" % args,
                          "RUN", timeout=180)
            out = out.replace("\r\n", "\n").replace("\r", "\n")
            gtxt = out.split("\nGENOUT\n", 1)[1].split("\nMONOUT\n", 1)[0] if "\nGENOUT\n" in out else ""
            mtxt = out.split("\nMONOUT\n", 1)[1] if "\nMONOUT\n" in out else ""
            rec = {"args": args, "gen": parse_gen(gtxt), "mon": parse_mon(mtxt),
                   "sb_beats": parse_sb(mtxt)}
            results[name] = rec
            with open(os.path.join(OUTDIR, "ext-raw-%s.txt" % name), "w") as f:
                f.write("ARGS: %s\n=== GEN ===\n%s\n=== MON ===\n%s\n" % (args, gtxt, mtxt))
            fin = rec["mon"]["final"]
            print("%-24s gen=%s mon=%s sb=%s" % (name, rec["gen"], fin, rec["sb_beats"]), flush=True)
            with open(os.path.join(OUTDIR, "ext-results.json"), "w") as f:
                json.dump(results, f, indent=2)
        con.s.close()
    finally:
        server.terminate()
    print("wrote", os.path.join(OUTDIR, "ext-results.json"))

if __name__ == "__main__":
    main()

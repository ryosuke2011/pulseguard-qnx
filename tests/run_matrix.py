#!/usr/bin/env python3
"""PulseGuard verification matrix driver (host side).

Deploys ecg-gen + vitals-mon to the QNX guest (/data/pgtest) over
the serial console, runs the classification + noise scenario
matrix, and records raw outputs + parsed metrics as JSON.

Usage: run_matrix.py [class|noise|all]   (default all)
"""
import json, os, re, socket, subprocess, sys, time

SERIAL_SOCK = "/tmp/qnx-serial.sock"
PROJECT = os.path.expanduser("~/workspace/hackathon-relate/qnx-pulseguard")
PORT = 8907
OUTDIR = os.path.join(PROJECT, "verification")

class Console:
    def __init__(self):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.connect(SERIAL_SOCK)
        self.s.settimeout(2.0)
        self.buf = b""
    def read_until(self, needle, timeout):
        end = time.time() + timeout
        while needle.encode() not in self.buf:
            if time.time() > end:
                raise TimeoutError("waiting for %r; tail: %r" % (needle, self.buf[-300:]))
            try:
                data = self.s.recv(4096)
                if data:
                    self.buf += data
            except socket.timeout:
                pass
        idx = self.buf.index(needle.encode()) + len(needle)
        out, self.buf = self.buf[:idx], self.buf[idx:]
        return out.decode(errors="replace")
    def cmd(self, command, tag, timeout=120):
        self.buf = b""
        line = 'echo "PG-BEGIN-""%s"; %s; echo "PG-END-""%s" rc=$?\n' % (tag, command, tag)
        self.s.sendall(line.encode())
        text = self.read_until("PG-END-%s" % tag, timeout)
        try:
            text += self.read_until("\n", 5)
        except TimeoutError:
            pass
        return text

def parse_gen(text):
    m = re.search(r"beats_emitted=(\d+) beats_countable=(\d+)", text)
    return {"emitted": int(m.group(1)) if m else None,
            "countable": int(m.group(2)) if m else None,
            "events": re.findall(r"EVENT (\S+)", text)}

def parse_mon(text):
    m = re.search(r"FINAL samples=(\d+) beats=(\d+) bpm=([\d.]+) lat_mean=(\d+) ns lat_max=(\d+) ns alarm=(\d+) asys_events=(\d+) leadoff_events=(\d+)", text)
    d = {"final": None}
    if m:
        d["final"] = {"samples": int(m.group(1)), "beats": int(m.group(2)),
                      "bpm": float(m.group(3)), "lat_mean_ns": int(m.group(4)),
                      "lat_max_ns": int(m.group(5)), "alarm": int(m.group(6)),
                      "asys_events": int(m.group(7)), "leadoff_events": int(m.group(8))}
    d["asys_samples"] = [int(x) for x in re.findall(r"ALARM: ASYSTOLE .*\(sample (\d+)\)", text)]
    d["leadoff_samples"] = [int(x) for x in re.findall(r"LEAD OFF .*\(sample (\d+)\)", text)]
    d["restored_samples"] = [int(x) for x in re.findall(r"LEAD RESTORED .*\(sample (\d+)\)", text)]
    d["tachy"] = "ALARM: TACHYCARDIA" in text
    d["brady"] = "ALARM: BRADYCARDIA" in text
    return d

CLASS_RUNS = []
for s in (1, 2, 3):
    CLASS_RUNS.append(("arrest-s%d" % s, "72 20 arrest burst seed=%d" % s))
CLASS_RUNS.append(("arrest-paced-s1", "72 20 arrest seed=1"))
for s in (1, 2, 3):
    CLASS_RUNS.append(("leadoff-s%d" % s, "72 24 leadoff burst seed=%d" % s))
for s in (1, 2):
    CLASS_RUNS.append(("leadoffrail-s%d" % s, "72 24 leadoffrail burst seed=%d" % s))
CLASS_RUNS.append(("leadoff-paced-s1", "72 24 leadoff seed=1"))
CLASS_RUNS.append(("normal-ctl-s1", "72 20 normal burst seed=1"))

NOISE_CONDITIONS = [
    ("clean", ""),
    ("white0.1", "noise=0.1"),
    ("white0.3", "noise=0.3"),
    ("wander0.3", "wander=0.3"),
    ("hum0.15", "hum=0.15"),
    ("muscle0.2", "muscle=0.2"),
    ("combined", "noise=0.1 wander=0.3 hum=0.15 muscle=0.2"),
]
NOISE_RUNS = []
for cond, extra in NOISE_CONDITIONS:
    for scen, bpm in (("normal", 72), ("tachy", 128), ("brady", 42)):
        NOISE_RUNS.append(("%s-%s" % (cond, scen),
                           "%d 20 %s burst seed=7 %s" % (bpm, scen, extra), scen))

def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    os.makedirs(OUTDIR, exist_ok=True)
    server = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT),
                               "--bind", "0.0.0.0"], cwd=PROJECT,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    results = {}
    try:
        time.sleep(1)
        con = Console()
        # The serial socket serves one client at a time; other
        # agents' sessions queue us. Wait patiently for a prompt.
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
        print(dep[-400:])
        runs = []
        if which in ("class", "all"):
            runs += [(n, a, None) for n, a in CLASS_RUNS]
        if which in ("noise", "all"):
            runs += NOISE_RUNS
        for name, args, scen in runs:
            out = con.cmd("cd /data/pgtest && slay vitals-mon 2>/dev/null; "
                          "rm -f mon.out gen.out && "
                          "nohup ./vitals-mon > mon.out 2>&1 & sleep 1 && "
                          "./ecg-gen %s > gen.out 2>&1; sleep 2; "
                          "echo GENOUT; cat gen.out; echo MONOUT; cat mon.out" % args,
                          "RUN", timeout=180)
            out = out.replace("\r\n", "\n").replace("\r", "\n")
            gtxt = out.split("\nGENOUT\n", 1)[1].split("\nMONOUT\n", 1)[0] if "\nGENOUT\n" in out else ""
            mtxt = out.split("\nMONOUT\n", 1)[1] if "\nMONOUT\n" in out else ""
            rec = {"args": args, "gen": parse_gen(gtxt), "mon": parse_mon(mtxt)}
            if scen:
                rec["scenario"] = scen
            results[name] = rec
            with open(os.path.join(OUTDIR, "matrix-raw-%s.txt" % name), "w") as f:
                f.write("ARGS: %s\n=== GEN ===\n%s\n=== MON ===\n%s\n" % (args, gtxt, mtxt))
            fin = rec["mon"]["final"]
            print("%-22s gen=%s mon=%s" % (name, rec["gen"], fin))
            with open(os.path.join(OUTDIR, "matrix-results.json"), "w") as f:
                json.dump(results, f, indent=2)
        con.s.close()
    finally:
        server.terminate()
    print("wrote", os.path.join(OUTDIR, "matrix-results.json"))

if __name__ == "__main__":
    main()

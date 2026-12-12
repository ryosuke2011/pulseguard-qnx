#!/usr/bin/env python3
"""Run the MIT-BIH real-data validation inside the QNX 8.0 guest.

Drives the guest exactly the way QNX Forge does (serial console +
guest curl from a host http.server), reusing Forge's Console and
boot code. For each converted record:
  vitals-mon-tap (detector + BEAT tap) is started in the guest,
  ecg-file replays realdata/<rec>.f32 into it, and the monitor's
  console output is captured to verification/realdata/<rec>.log.

Guest discipline: the shared guest is used only while holding
<vm-dir>/guest.lock (an atomic mkdir; removed on exit, including
on failure). The guest is left running for a following Forge run;
the lock is what serializes lines, not the guest's lifetime.

Usage: run_realdata.py [--vm-dir DIR] [record ...]
       (default: all converted records; deploy is skipped for
        records whose .f32 is already in the guest when --fast)
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
FORGE = os.path.expanduser("~/workspace/hackathon-relate/qnx-forge")
VM_DIR = os.path.expanduser("~/workspace/hackathon-relate/qnx-env/vm")
PORT = 8902
# Guest work dir is /system/pulseguard-real, not /data: the
# shared guest's 63 MB /data partition was 100% full with other
# projects' data (measured 2026-12-12; a batch deploy died there
# with curl rc=23), and /dev/shmem does not support mkdir on this
# image. /system had 19 MB free - enough for one 1.8 MB record at
# a time, deployed just-in-time and deleted after each run. The
# directory is removed again when the validation is over.
GUEST_DIR = "/system/pulseguard-real"

sys.path.insert(0, FORGE)
import qnxforge  # noqa: E402  (Console, stage_boot)

RECORDS = ["100", "101", "103", "105", "106", "108", "112", "113",
           "115", "117", "119", "121", "122", "123", "200", "201",
           "203", "205", "207", "208", "209", "212", "213", "215",
           "219", "220", "221", "222", "223", "228", "230", "231",
           "232", "233", "234"]


class Lock:
    def __init__(self, vm_dir):
        self.path = os.path.join(vm_dir, "guest.lock")

    def __enter__(self):
        try:
            os.mkdir(self.path)
        except FileExistsError:
            raise SystemExit(f"guest.lock held ({self.path}); "
                             "another line is using the guest")
        return self

    def __exit__(self, *exc):
        os.rmdir(self.path)
        return False


def deploy(con, records):
    con.cmd(f"mkdir -p {GUEST_DIR}", "RDMK", timeout=60)
    bins = ["build/ecg-file", "build/vitals-mon-tap"]
    for b in bins:
        out = con.cmd(f"cd {GUEST_DIR} && curl -s -O "
                      f"http://10.0.2.2:{PORT}/{b}", "RDBIN", timeout=120)
        assert "rc=0" in out, out[-300:]
    con.cmd(f"cd {GUEST_DIR} && chmod +x ecg-file vitals-mon-tap",
            "RDCH", timeout=60)
    for i in range(0, len(records), 6):
        chunk = records[i:i + 6]
        cmd = f"cd {GUEST_DIR} && " + " && ".join(
            f"curl -s -O http://10.0.2.2:{PORT}/realdata/{r}.f32"
            for r in chunk)
        out = con.cmd(cmd, f"RDD{i // 6}", timeout=300)
        assert "rc=0" in out, out[-300:]
        print(f"deployed data chunk {i // 6}: {chunk}", flush=True)


def run_record(con, rec):
    con.cmd(f"slay vitals-mon-tap 2>/dev/null; sleep 1", "RDSL", timeout=30)
    t0 = time.time()
    out = con.cmd(
        f"cd {GUEST_DIR} && nohup ./vitals-mon-tap > mon-{rec}.out 2>&1 & "
        f"sleep 1; ./ecg-file {rec}.f32; sleep 2",
        f"RDRUN{rec}", timeout=1200)
    assert "ecg-file: done" in out, out[-500:]
    cap = con.cmd(f"cat {GUEST_DIR}/mon-{rec}.out", f"RDCAT{rec}",
                  timeout=300)
    logdir = os.path.join(ROOT, "verification", "realdata")
    os.makedirs(logdir, exist_ok=True)
    with open(os.path.join(logdir, f"{rec}.log"), "w") as f:
        f.write(cap)
    n_beats = cap.count("BEAT ")
    print(f"{rec}: guest run {time.time() - t0:.0f}s, "
          f"captured {n_beats} BEAT lines", flush=True)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    records = args or RECORDS
    with Lock(VM_DIR):
        boot = qnxforge.stage_boot(VM_DIR)
        print("boot:", boot, flush=True)
        if not boot["ok"]:
            return 1
        server = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(PORT),
             "--bind", "0.0.0.0"],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(1)
            con = qnxforge.Console()
            con.s.sendall(b"\n")
            con.read_until("#", 15)
            # Just-in-time deploy, one record at a time, and delete
            # each .f32 from the guest right after its run: the
            # guest disk is small (a 6-record batch deploy filled
            # it - curl rc=23 - during the first attempt; the
            # per-record flow below is the fix, and the failure is
            # recorded in RESULTS.md).
            out = con.cmd(f"rm -f {GUEST_DIR}/*.f32; df -h {GUEST_DIR}",
                          "RDCLEAN", timeout=60)
            print("guest disk before runs:", out.strip().splitlines()[-2:],
                  flush=True)
            for rec in records:
                deploy(con, [rec])
                run_record(con, rec)
                con.cmd(f"rm -f {GUEST_DIR}/{rec}.f32", "RDRM", timeout=30)
            con.s.close()
        finally:
            server.terminate()
    print("all guest runs done; lock released")
    return 0


if __name__ == "__main__":
    sys.exit(main())

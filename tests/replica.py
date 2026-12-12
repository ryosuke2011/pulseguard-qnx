#!/usr/bin/env python3
"""Host-side replica of the PulseGuard detector + generator.

Mirrors src/ecg_gen.c (signal model) and src/vitals_mon.c (Pan-
Tompkins chain) sample-for-sample in structure, so detector design
changes can be iterated on the host in seconds. The guest runs
(tests/run_matrix.py) remain the evidence of record; this replica
is validated against the guest matrix (verification/matrix-
results.json) and is used only for design iteration.

Usage: replica.py [--variant NAME] [cell ...]
Variants: baseline (exact copy of the shipped detector),
          searchback (baseline + Pan-Tompkins search-back + median RR),
          sb-win25 (searchback with a 100 ms MWI window).
Cells: condition-scenario, e.g. white0.3-tachy. Default: full matrix.
"""
import math, sys
import numpy as np

FS = 250
WIN = 38
REFRACTORY = 60

# ---------------- generator (mirror of ecg_gen.c) ----------------

def ecg_wave(phase):
    v = 0.0
    v += 0.15 * math.exp(-(((phase - 0.16) / 0.025) ** 2))
    v += -0.12 * math.exp(-(((phase - 0.295) / 0.008) ** 2))
    v += 1.00 * math.exp(-(((phase - 0.310) / 0.010) ** 2))
    v += -0.25 * math.exp(-(((phase - 0.325) / 0.008) ** 2))
    v += 0.30 * math.exp(-(((phase - 0.55) / 0.045) ** 2))
    return v

def gen_signal(bpm, seconds, scenario, seed=7, noise=0.01, wander=0.0,
               wanderhz=0.25, hum=0.0, humhz=50.0, muscle=0.0):
    if scenario == "tachy":
        bpm = 128
    if scenario == "brady":
        bpm = 42
    rr = 60.0 / bpm
    total = seconds * FS
    dt = 1.0 / FS
    rng = np.random.RandomState(seed)
    wunit_all = 2.0 * rng.rand(total) - 1.0
    sig = np.zeros(total)
    emitted = 0
    countable = 0
    prev_phase = 0.0
    prev_white = 0.0
    is_arrest = scenario == "arrest"
    is_leadoff = scenario == "leadoff"
    is_rail = scenario == "leadoffrail"
    for n in range(total):
        t = n * dt
        wunit = wunit_all[n]
        white = noise * wunit
        env = white + wander * math.sin(2 * math.pi * wanderhz * t) \
                    + hum * math.sin(2 * math.pi * humhz * t)
        r = 0
        if is_arrest and 10.0 <= t < 14.0:
            r = 1
        if (is_leadoff or is_rail) and 10.0 <= t < 16.0:
            r = 2
        if r == 2:
            v = 2.0 if is_rail else 0.0
        elif r == 1:
            v = env
        else:
            phase = (t % rr) / rr
            if phase < prev_phase - 0.5:
                cyc = t - phase * rr
                emitted += 1
                if cyc + 0.31 * rr > 2.0:
                    countable += 1
            prev_phase = phase
            v = ecg_wave(phase) + env + muscle * 0.5 * (wunit - prev_white)
        prev_white = wunit
        sig[n] = v
    return sig, emitted, countable

# ---------------- detector (mirror of vitals_mon.c) ----------------

class Biquad:
    def __init__(self, f, kind, Q):
        w = 2 * math.pi * f / FS
        cw, sw = math.cos(w), math.sin(w)
        alpha = sw / (2 * Q)
        a0 = 1 + alpha
        if kind == 1:      # HP
            self.b0 = ((1 + cw) / 2) / a0; self.b1 = (-(1 + cw)) / a0; self.b2 = ((1 + cw) / 2) / a0
        elif kind == 0:    # LP
            self.b0 = ((1 - cw) / 2) / a0; self.b1 = (1 - cw) / a0; self.b2 = ((1 - cw) / 2) / a0
        else:              # notch
            self.b0 = 1 / a0; self.b1 = (-2 * cw) / a0; self.b2 = 1 / a0
        self.a1 = (-2 * cw) / a0; self.a2 = (1 - alpha) / a0
        self.x1 = self.x2 = self.y1 = self.y2 = 0.0
    def run(self, x):
        y = self.b0 * x + self.b1 * self.x1 + self.b2 * self.x2 \
            - self.a1 * self.y1 - self.a2 * self.y2
        self.x2 = self.x1; self.x1 = x; self.y2 = self.y1; self.y1 = y
        return y
    def reset(self):
        self.x1 = self.x2 = self.y1 = self.y2 = 0.0

class Detector:
    def __init__(self, variant="baseline"):
        self.variant = variant
        self.win = WIN
        self.thr2_classic = False
        if variant == "sb-win25":
            self.win = 25
        elif variant == "sb2":
            self.win = 25
            self.thr2_classic = True
        elif variant == "sb3":
            self.win = 19
            self.thr2_classic = True
        elif variant == "sb4":
            self.win = 25
        self.hp = Biquad(5.0, 1, 0.7071)
        self.notch = Biquad(50.0, 2, 10.0)
        self.lp = Biquad(30.0, 0, 0.7071)
        self.ring = [0.0] * self.win
        self.ring_i = 0
        self.ring_sum = 0.0
        self.prev_x = 0.0
        self.prev_d = 0.0
        self.signal_peak = 0.0
        self.noise_peak = 0.0
        self.threshold = 0.0
        self.sample_idx = 0
        self.last_beat_idx = -1000000
        self.last_primary_idx = -1
        self.beat_count = 0
        self.rr = []
        self.alarm_code = 0
        self.asys_events = 0
        self.leadoff_events = 0
        self.last_raw = 0.0
        self.const_run = 0
        self.lead_off = False
        self.watch_epoch = 0
        self.learn_until = 2 * FS
        self.alarm_raised_for_flat = False
        self.sb_beats = 0
        # search-back MWI history (variant >= searchback)
        self.mwi_hist = [0.0] * 2048

    def _register_beat(self, beat_idx, mwi, from_sb=False):
        if self.last_beat_idx > 0:
            rr = (beat_idx - self.last_beat_idx) / FS
            if rr <= 2.0:
                self.rr.append(rr)
                if len(self.rr) > 16:
                    self.rr.pop(0)
        self.last_beat_idx = beat_idx
        self.beat_count += 1
        # Pan-Tompkins leaky peak estimates (mirror of the C code):
        # full replacement let one noise-level search-back beat
        # collapse signal_peak and the threshold with it.
        if self.signal_peak <= 0.0:
            self.signal_peak = mwi
        elif from_sb:
            self.signal_peak = 0.25 * mwi + 0.75 * self.signal_peak
        else:
            self.signal_peak = 0.125 * mwi + 0.875 * self.signal_peak
        self.alarm_raised_for_flat = False

    def _mean_rr(self):
        if not self.rr:
            return 0.0
        return sum(self.rr) / len(self.rr)

    def _searchback(self, idx, force=False):
        """Pan-Tompkins search-back: if the gap since the last beat
        exceeds 1.66x the running median RR, scan the buffered MWI
        for the largest peak above the lowered second threshold
        and register it. force=True (used by the asystole watch
        before it may fire) scans the whole gap regardless of the
        1.66x trigger. The scan never reaches back into a learning
        window: beats there are uncounted by design, and recovering
        them would corrupt the post-restore re-acquisition."""
        if len(self.rr) < 2 or self.last_beat_idx < 0:
            return False
        s = sorted(self.rr)
        n = len(s)
        med_rr = s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])
        if med_rr <= 0:
            return False
        gap = idx - self.last_beat_idx
        if not force and gap <= max(1.66 * med_rr * FS, REFRACTORY + self.win):
            return False
        med_s = int(med_rr * FS + 0.5)
        if self.variant == "sb4":
            # split design: the rate-path scan stays permissive
            # (classic half-threshold) but only while a primary
            # detection is recent - it patches a live rhythm, it
            # does not resurrect a silent one. The watch's pre-fire
            # scan uses the noise-anchored strict threshold.
            if force:
                thr2 = self.noise_peak + 0.125 * (self.signal_peak - self.noise_peak)
            else:
                if self.last_primary_idx < 0 or \
                        idx - self.last_primary_idx > max(2.5 * med_s, 500):
                    return False
                thr2 = 0.5 * self.threshold
        elif self.thr2_classic:
            thr2 = 0.5 * self.threshold
        else:
            thr2 = self.noise_peak + 0.125 * (self.signal_peak - self.noise_peak)
        lo = max(self.last_beat_idx + REFRACTORY, self.learn_until)
        hi = idx - 1
        if hi < lo:
            return False
        # position gate: only near predicted beat positions
        med_s = int(med_rr * FS + 0.5)
        win = max(1, med_s * 3 // 10)
        best_i, best_v = -1, thr2
        k = 1
        while True:
            center = self.last_beat_idx + k * med_s
            if center - win > hi:
                break
            for j in range(max(lo, center - win), min(hi, center + win) + 1):
                v = self.mwi_hist[j % 2048]
                if v > best_v:
                    best_v, best_i = v, j
            k += 1
        if best_i < 0:
            return False
        self._register_beat(best_i, best_v, from_sb=True)
        self.sb_beats += 1
        return True

    def detect(self, x, idx):
        transition = False
        if x == self.last_raw:
            self.const_run += 1
        else:
            self.const_run = 0
        self.last_raw = x
        if not self.lead_off and self.const_run >= 124:
            self.lead_off = True
            self.leadoff_events += 1
            transition = True
            if self.alarm_code == 0:
                self.alarm_code = 4
        elif self.lead_off and self.const_run == 0:
            transition = True
            self.lead_off = False
            self.watch_epoch = idx
            self.learn_until = idx + 2 * FS
            self.alarm_raised_for_flat = False
            self.signal_peak = 0.0
            self.noise_peak = 0.0
            self.threshold = 0.0
        if transition:
            self.hp.reset(); self.notch.reset(); self.lp.reset()
            self.prev_x = 0.0; self.prev_d = 0.0
            return
        self.noise_peak *= 0.9990  # mirror of vitals_mon.c (MIT-BIH A/B, 2026-12-12)
        xf = self.lp.run(self.notch.run(self.hp.run(x)))
        d = xf - self.prev_x
        self.prev_x = xf
        sq = d * d
        self.ring_sum -= self.ring[self.ring_i]
        self.ring[self.ring_i] = sq
        self.ring_sum += sq
        self.ring_i = (self.ring_i + 1) % self.win
        mwi = self.ring_sum / self.win
        self.mwi_hist[idx % 2048] = mwi
        if mwi > self.signal_peak:
            self.signal_peak = mwi
        self.threshold = self.noise_peak + 0.25 * (self.signal_peak - self.noise_peak)
        beat = (idx > self.learn_until and mwi > self.threshold
                and (idx - self.last_beat_idx) > REFRACTORY
                and d < self.prev_d and self.prev_d > 0)
        if beat:
            self._register_beat(idx - 1, mwi)
            self.last_primary_idx = idx - 1
        elif mwi <= self.threshold:
            if mwi > self.noise_peak:
                self.noise_peak = mwi
            self.signal_peak *= 0.999
        self.prev_d = d
        # search-back runs before the asystole watch: a beat the
        # primary threshold missed must be recovered before the
        # watch may declare the channel silent.
        if self.variant != "baseline" and not self.lead_off \
                and idx > self.learn_until:
            self._searchback(idx)
        ref = self.last_beat_idx if self.last_beat_idx > self.watch_epoch \
            else self.watch_epoch
        armed = (self.last_beat_idx > 0) or (idx > self.learn_until + 4 * FS)
        if (not self.lead_off and armed and not self.alarm_raised_for_flat
                and (idx - ref) > 2 * FS and idx > self.learn_until + FS):
            # pre-fire scan: the watch may only declare silence
            # after the lowered search-back threshold has also
            # found nothing in the gap - a beat the primary
            # threshold missed under noise is a detection gap,
            # not an arrest.
            if self.variant != "baseline" and self._searchback(idx, force=True):
                return
            self.alarm_code = 3
            self.alarm_raised_for_flat = True
            self.asys_events += 1

    def bpm(self):
        if not self.rr:
            return 0.0
        if self.variant != "baseline":
            s = sorted(self.rr)
            n = len(s)
            med = s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])
            return 60.0 / med
        return 60.0 / (sum(self.rr) / len(self.rr))

    def run(self, sig):
        pend_t = pend_b = 0
        for n, x in enumerate(sig):
            self.detect(float(x), n)
            self.sample_idx = n + 1
            if (n + 1) % 25 == 0 and self.alarm_code == 0 and len(self.rr) >= 4:
                b = self.bpm()
                if self.variant == "baseline":
                    if b > 110.0:
                        self.alarm_code = 2
                    elif 0 < b < 50.0:
                        self.alarm_code = 1
                else:
                    # rate alarms latch only after the estimate
                    # stays beyond the threshold at two consecutive
                    # batch checks (200 ms) - a single transient
                    # estimate from a still-filling RR buffer must
                    # not latch a wrong-direction alarm.
                    if b > 110.0:
                        pend_t += 1; pend_b = 0
                    elif 0 < b < 50.0:
                        pend_b += 1; pend_t = 0
                    else:
                        pend_t = pend_b = 0
                    if pend_t >= 2:
                        self.alarm_code = 2
                    elif pend_b >= 2:
                        self.alarm_code = 1
        return self

CONDITIONS = [
    ("clean", {}),
    ("white0.1", {"noise": 0.1}),
    ("white0.3", {"noise": 0.3}),
    ("wander0.3", {"wander": 0.3}),
    ("hum0.15", {"hum": 0.15}),
    ("muscle0.2", {"muscle": 0.2}),
    ("combined", {"noise": 0.1, "wander": 0.3, "hum": 0.15, "muscle": 0.2}),
]
SCENARIOS = [("normal", 72), ("tachy", 128), ("brady", 42)]

def main():
    args = sys.argv[1:]
    variant = "baseline"
    if "--variant" in args:
        i = args.index("--variant")
        variant = args[i + 1]
        args = args[:i] + args[i + 2:]
    cells = args or None
    print("variant=%s" % variant)
    hdr = "%-18s %5s %5s %7s %6s %5s %5s" % ("cell", "true", "det", "bpm", "alarm", "asys", "sb")
    print(hdr)
    for cond, kw in CONDITIONS:
        for scen, bpm in SCENARIOS:
            name = "%s-%s" % (cond, scen)
            if cells and name not in cells:
                continue
            sig, emitted, countable = gen_signal(bpm, 20, scen, seed=7, **kw)
            det = Detector(variant).run(sig)
            print("%-18s %5d %5d %7.1f %6d %5d %5d" % (
                name, countable, det.beat_count, det.bpm(),
                det.alarm_code, det.asys_events, det.sb_beats))

if __name__ == "__main__":
    main()

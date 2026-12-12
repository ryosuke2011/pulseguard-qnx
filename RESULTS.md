# PulseGuard - guest verification results (QNX 8.0, QEMU x86_64)
Runs 2026-12-11. Three processes (ecg-gen / vitals-mon / vitals-log)
connected by QNX message passing (name_attach / MsgSend / MsgReceive).

## Scenario results (final build)
| Scenario | Ground truth | Detected | Samples | Latency mean | Alarm |
|---|---|---|---|---|---|
| normal | 72 BPM | **72.0 BPM** | 5,000 | 226 us | none (correct) |
| tachy | 128 BPM | **128.0 BPM** | 3,750 | 240 us | TACHYCARDIA (correct) |
| brady | 42 BPM | **42.3 BPM** | 3,750 | 226 us | BRADYCARDIA (correct) |
| arrest (flatline at t=10-14 s) | 72 then 0 | alarm ~1.4 s after last QRS | 5,000 | 342 us | ASYSTOLE (correct) |
| leadoff (dead channel t=10-16 s) | 72, off, 72 | LEAD OFF at +0.50 s, restored, **72.2 BPM** | 6,000 | - | LEAD OFF (correct, no ASYSTOLE) |
| leadoffrail (+2.0 mV rail t=10-16 s) | 72, off, 72 | LEAD OFF at +0.50 s, restored, **75.5 BPM** | 6,000 | - | LEAD OFF (correct, no ASYSTOLE) |
| soak (burst, no pacing) | 72 BPM | **72.0 BPM**, 478 beats* | 100,000 | 116 us | none (correct) |

The leadoff rows and the two brush-up sections at the end of this
file are the 2026-12-11 follow-up (lead classification + noise
robustness). Everything was re-verified end-to-end with the final
detector: the headline scenarios above still read exactly (brady
now reads 42.0-42.3 depending on the run; the soak still detects
478 beats at 72.0 with zero false alarms - its re-run latency
under a busier host was mean 167 us, 96.4% of batches < 250 us,
vs 116 us / 98.3% in the original quiet-host run; both sets of
numbers stand, neither is hidden).

*480 beats in the stream; the first 2 fall inside the detector's
2 s learning phase and are not counted, by design.

## Soak latency histogram (4,000 batches of 25 samples, burst mode)
<100 us: 2,670 | <250 us: 1,260 | <500 us: 44 | <1 ms: 14 |
<2 ms: 6 | <5 ms: 4 | >=5 ms: 2 (max 16.4 ms, QEMU host jitter)
=> 98.3% of batches under 250 us end-to-end, mean 116 us.

## The bug the soak caught (and the fix)
The first 100k-sample soak FAILED: from ~sample 84k the detector
began missing beats and raised 9 false ASYSTOLE alarms (425 beats,
final "BPM" 20.9). Root cause: noise_peak only ever rose - one
noise excursion ratcheted it up permanently until the adaptive
threshold strangled detection. The first brady run failed softer
for a related reason (13 beats, 45.6 vs 42): with the threshold
still unlearned in the first samples, P/T waves counted as beats.
Fixes (Pan-Tompkins standard practice):
1. noise_peak now decays (x0.9995 per sample) - the noise level
   forgets, so the threshold cannot be poisoned permanently.
2. A 2 s learning phase: peaks are learned from sample 0, but no
   beat is counted until the threshold is established.
Re-run after the fix: brady 42.3 BPM / 10 beats with the correct
alarm; soak 72.0 BPM / 478 beats / zero false alarms (table above).

## Notes
- BPM = median of the last 16 RR intervals (mean before the
  2026-12-12 brush-up; the median is what makes the noisy-rate
  readings below hold). Brady reads 42.0-42.3 vs 42 ground
  truth; steady-state 72/128 read exactly.
- Latency = generator ClockCycles stamp -> monitor receipt.

## Brush-up 1: lead off vs asystole - "fix the sensor" is not "treat the patient"

The audit's sharpest point: a flatline was always ASYSTOLE, but a
flat trace has two opposite causes - the patient's heart stopped
(physiological alarm: act on the patient) or the lead came off
(technical fault: act on the sensor). Conflating them is how
monitors cry wolf and how real arrests get silenced as "just a
lead problem".

**The discriminator** (in vitals-mon, on the RAW signal, before
any filtering): a connected electrode on a real chest never
produces a bit-identical signal - baseline noise, wander and hum
always leave micro-variation. A disconnected channel does: it
sits at exactly 0.0 mV (dead input) or pinned at the ADC rail.
So 125 consecutive bit-identical samples (0.5 s) = LEAD OFF
(alarm code 4, a TECHNICAL event). While the lead is off, the
asystole watch is suspended - what happens behind a dead channel
is unknowable, not asystole. On restore, the detector restarts
its Pan-Tompkins learning phase and the asystole watch restarts
from the restore point. The generator models the two states
honestly: the arrest window keeps patient-side noise (a live
channel on a stopped heart), the leadoff windows are exactly
constant (a device-side state, immune to the noise options).

**Measured classification matrix** (guest, final detector;
burst mode except the two paced runs; raw logs in
verification/matrix-raw-*.txt):

| Episode (truth) | Runs | Classified ASYSTOLE | Classified LEAD OFF | Silent |
|---|---|---|---|---|
| true asystole (noisy flatline) | 4 (3 seeds + 1 paced) | **4** | 0 | 0 |
| lead off, dead-zero channel | 4 (3 seeds + 1 paced) | 0 | **4** | 0 |
| lead off, railed channel | 2 | 0 | **2** | 0 |
| normal rhythm (control) | 1 | 0 | 0 | **1** |

11/11 episodes classified correctly, zero cross-classification.
Detection delays, identical across seeds: LEAD OFF raised
0.50 s after disconnect (sample 2624 vs disconnect at 2500);
ASYSTOLE raised 2.0 s after the last QRS (sample 2866) - the
watch window itself, same as before the brush-up. After a
restore at t=16 s the rate estimate recovered to 72.2 BPM
(dead-zero) / 75.5 BPM (rail; one interval shortened by the
disconnect step edge). Beat counts after restore: 17 of 19
countable (dead-zero - the two beats inside the post-restore
re-learning window are not counted, by the same rule as
startup) and 19 of 19 (rail).

**Two bugs this work caught in itself** (both fixed, both would
have been invisible without the matrix):
1. First classification run: every leadoff episode ALSO raised
   ASYSTOLE, at restore + 501 samples - the asystole watch and
   the post-restore learning gate both used 2 s, and the watch
   won the race by one sample. Fix: the watch gets a 1 s
   post-learning grace (mirrors the startup bound exactly).
2. The rail step (0 -> +2.0 mV) poisoned the learned signal
   peak through the integrator and cost ~4 beats (13 detected,
   74.8 BPM). Fix: the detector blanks the single transition
   sample on any lead event, as real monitors do. After the
   fix the rail runs count 19/19.
A third, related fix came from the noise matrix below: the
asystole watch is now only *armed* once a rhythm has been
acquired (or 4 s past learning with no beat at all). At 42 BPM
the first countable beat registers at ~3.3 s, and the unguarded
watch fired a false ASYSTOLE at 3.0 s in clean bradycardia -
"no beat for 2 s" is only meaningful once beats exist.

## Brush-up 2: noise robustness - the derivative chain drowns, the front end fixes most of it

The original detector was exercised only on near-clean synthetic
ECG (baseline noise +/-0.01 mV). The brush-up adds a noise model
to the generator (white noise, baseline wander 0.25 Hz, 50 Hz
mains hum, muscle artifact as differentiated white noise - all
amplitudes in mV, all seeded) and measures 7 conditions x 3
rhythms, 20 s each. "Countable" = beats the generator emitted
with R peaks after the 2 s learning phase; the detector is
scored against it.

**Before (no filter front end)** - the failure mode is
hallucination: the squared derivative of the noise itself crosses
the threshold at the refractory limit (~250 BPM):

| Condition | normal (21) | tachy (39) | brady (12) |
|---|---|---|---|
| clean | 22, 72.0, none | 39, 128.0, TACHY | 13, 42.2, BRADY |
| white 0.1 | 22, 72.0, none | 39, 128.0, TACHY | 14, 45.9, BRADY |
| white 0.3 | **74, 245.4, false TACHY** | 74, 247.2, TACHY* | **74, 245.4, false TACHY** |
| wander 0.3 | 22, 72.0, none | 39, 128.0, TACHY | 13, 42.2, BRADY |
| hum 0.15 | **75, 250.0, false TACHY** | **24, 75.9, NO ALARM** | **75, 248.7, false TACHY** |
| muscle 0.2 | **65, 166.2, false TACHY** | 36, 120.5, TACHY | **74, 245.4, false TACHY** |
| combined | **75, 247.7, false TACHY** | 74, 245.4, TACHY* | **75, 246.9, false TACHY** |

(*alarm text correct, numbers behind it meaningless.) The worst
cell was hum-tachy: a true 128 BPM read as 75.9 with no alarm.

**First fix attempt, measured and rejected**: the canonical
Pan-Tompkins 5-15 Hz bandpass. It cured the flooding (normal and
brady went perfect in every condition) but blinded tachycardia:
clean tachy detected **0/39** and raised a false ASYSTOLE. Cause:
in this synthetic model the QRS width scales with the cycle, so
at 128 BPM the R spike is ~5 ms wide and a 15 Hz low-pass removes
the very thing being detected. A textbook answer, wrong for this
signal - kept in the record, not in the code.

**Final front end**: HP 5 Hz (wander) + 50 Hz notch, Q=10
(mains) + LP 30 Hz (HF noise) - each element aimed at one named
interference class, the standard trio in real ECG front ends.
Lead classification is untouched by it (raw signal).

**After (final detector)** - the failure mode flips from
hallucination to blindness, and only at the extremes:

| Condition | normal (21) | tachy (39) | brady (12) |
|---|---|---|---|
| clean | 22, 72.0, none | 39, 128.0, TACHY | 12, 42.0, BRADY |
| white 0.1 | 22, 72.0, none | 26, 85.3, TACHY | 13, 42.3, BRADY |
| white 0.3 | 19, 60.7, none | **19, 68.4, NO ALARM** | 12, 42.3, **1 false ASYSTOLE** |
| wander 0.3 | 22, 72.0, none | 39, 128.0, TACHY | 12, 42.0, BRADY |
| hum 0.15 | 22, 72.0, none | 39, 128.0, TACHY | 12, 42.0, BRADY |
| muscle 0.2 | 22, 72.0, none | 31, 107.8, TACHY | 13, 42.3, BRADY |
| combined | 22, 72.0, none | 29, 89.0, TACHY | 13, 42.3, BRADY |

No cell over-counts by more than the +1 learning-boundary edge;
hum is fully cured (128.0 exact where it previously hid a
tachycardia); wander stays perfect. **Remaining defects, stated
plainly**: (1) white noise 0.3 mV at 128 BPM is the worst cell -
19/39 beats, reads 68.4, and the tachycardia alarm never fires;
heavy in-band noise lifts the MWI floor until the adaptive
threshold strangles detection at high rates. (2) White 0.3 at
42 BPM produced one false ASYSTOLE (sample 4552): a > 2 s
detection gap mid-run - the watch truthfully reported a blind
detector; final count and rate still landed (12/12, 42.3).
(3) Tachycardia under-reads under white/muscle/combined noise
(26-31 of 39, rate 85-108) though the TACHY alarm stays correct
in those cells. A candidate-based exponential (textbook
Pan-Tompkins) threshold estimator was evaluated in a host-side
replica of the detector and rejected: it over-detects under the
same noise (up to 73 vs 39 true). The max-tracking estimator
stays; its failure mode is missing beats, not inventing them.

Raw evidence: verification/ (driver tests/run_matrix.py,
per-run guest captures, before/after JSON). Forge's guest test
now also covers the classification (6 checks, PASS - see
forge-report/).

## Brush-up 3 (2026-12-12): search-back - the worst cell and the false ASYSTOLE are both fixed

The audit's named remaining defects were the two bold cells in
the Brush-up 2 table: white 0.3 mV x 128 BPM (19/39, reads
68.4, **no tachycardia alarm**) and white 0.3 x 42 BPM (**one
false ASYSTOLE**). Both are now fixed in the guest, by the
Pan-Tompkins mechanism that was missing: **search-back**. When
the gap since the last beat exceeds 1.66x the median RR, the
detector rescans its buffered MWI at a lowered second
threshold and recovers the beat the primary threshold missed;
the rate estimate is the **median** RR (a mean lets one
poisoned interval drag the reading), and the rate alarms latch
only on two consecutive evaluations with >= 7 RR intervals on
record. Three supporting changes came from failures measured
along the way, all kept in the code comments:

1. **MWI window 38 -> 25 samples (152 -> 100 ms).** The wider
   integrator smears a 128 BPM QRS into the noise floor.
2. **Leaky peak estimates** (primary beat: signal_peak moves
   1/8 toward the peak; search-back beat: 1/4). Full
   replacement let one noise-level recovered "beat" collapse
   signal_peak - and the threshold with it - inside a flatline.
3. **Split second thresholds + position gate.** Recovered
   peaks are accepted only near predicted beat positions
   (last beat + k x median RR, +-30%). The rate path uses the
   classic 0.5 x threshold, but only while a primary detection
   is recent (<= max(2.5 x median RR, 2 s)) - it patches a live
   rhythm, it must not resurrect a silent one. The asystole
   watch's pre-fire scan uses a strict noise-anchored threshold
   (noise_peak + 0.125 x (signal_peak - noise_peak)): the
   classic form evaluates *below* noise_peak at this
   MWI-domain SNR, so in a noise-only gap the largest noise
   excursion passes it and the scan invents the beats that
   veto a true ASYSTOLE. Measured iterations: classic-only
   fixed tachycardia but vetoed asystole in 2/3 noisy-arrest
   seeds; anchored-only fixed asystole but lost the
   tachycardia alarm in the worst tachy seed (24 beats,
   reads 120.0 - and 21 beats / 85.0 in one intermediate
   build); the split design passes both.

**Canonical matrix, final detector (guest, seed 7)** - every
cell's alarm is now correct; the previously failing cells:

| Condition | normal (21) | tachy (39) | brady (12) |
|---|---|---|---|
| clean | 22, 72.1, none | 39, 128.2, TACHY | 12, 42.0, BRADY |
| white 0.1 | 22, 72.1, none | **39, 128.2, TACHY** | 12, 42.0, BRADY |
| white 0.3 | 22, 72.1, none | **34, 128.8, TACHY** | **12, 42.0, BRADY, no false ASYSTOLE** |
| wander 0.3 | 22, 72.1, none | 39, 128.2, TACHY | 12, 42.0, BRADY |
| hum 0.15 | 22, 72.1, none | 39, 128.2, TACHY | 12, 42.0, BRADY |
| muscle 0.2 | 22, 72.1, none | **39, 128.2, TACHY** | 12, 42.0, BRADY |
| combined | 22, 71.9, none | 38, 128.2, TACHY | 12, 42.0, BRADY |

**Extended matrix (guest, tests/run_matrix_ext.py, 39 runs)**:
white 0.3 tachy across seeds 1-5 detects 30/37/30/37/24,
reads 127.7/128.2/128.2/127.1/120.0 - **TACHY alarm in 6/6
seeds** including seed 7; white 0.3 brady is 12/12 with no
false ASYSTOLE in 6/6 seeds; combined tachy is 38-39/39 in
5/5 seeds; new rhythms read exactly (100 BPM: 100.0, no
alarm, all conditions; 150 BPM: 42-45/45, ~150, TACHY);
white 0.2 is fully correct; at white 0.5 (beyond the design
envelope) the tachy alarm still fires (24/39, 125.5) and the
normal cell stays silent. **Noisy arrest** (asystole window
carrying 0.3 mV white noise, the case the split thresholds
exist for): **ASYSTOLE correctly raised in 3/3 seeds**, beat
counts 16-18 vs 16 countable - no phantom beats.

**Regression checks**: the classification matrix is unchanged
(11/11, zero cross-classification; the railed lead-off now
also recovers to 72.1 BPM instead of 75.5 - the median RR
ignores the disconnect-edge interval). The 100,000-sample
soak still detects **478 beats at 72.1 BPM with zero false
alarms** (verification/soak-2026-12-12.txt; lat_mean 171 us
under a busy host). Forge's guest test grew to 9 checks,
adding noisy-tachy-alarm and noisy-arrest-asystole - **9/9
PASS** (forge-report/).

**Remaining limits, stated plainly**: at white 0.3 the tachy
beat count is still incomplete (24-37 of 39 depending on
seed) - the rate and the alarm are right, the count is not
perfect; at white 0.5 the count degrades further (24/39)
while the alarm holds. The evidence is still synthetic ECG
only - no real-patient data, no clinical validation.

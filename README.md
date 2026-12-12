# PulseGuard - a patient-monitor core that proves its timing on QNX 8.0

A three-process vital-signs monitor built the QNX way: separate
processes connected by message passing, a ground-truth-verified QRS
detector, and an end-to-end latency budget that is *measured*, not
asserted - including a 100,000-sample soak test that caught a real
detector bug (documented in RESULTS.md, fixed, and re-verified).

## Architecture

| Process | Role |
|---|---|
| `ecg-gen` | Synthetic ECG source with known ground truth (P/QRS/T waveform, scenarios: normal / tachy / brady / arrest). Stamps every 100 ms batch with `ClockCycles()`. |
| `vitals-mon` | Pan-Tompkins QRS detection (HP 5 Hz + 50 Hz notch + LP 30 Hz front end), heart-rate estimation (last-16 RR median), alarm engine (tachycardia / bradycardia / asystole), **lead-status classification** (a dead channel is a technical fault, not asystole), per-batch latency accounting with histogram. |
| `vitals-log` | Live ground-truth-vs-detected display fed by both processes. |

Transport is QNX native IPC throughout (`name_attach` / `MsgSend` /
`MsgReceive`) - no sockets, no shared files.

## Verified results (QNX 8.0, QEMU x86_64 guest)

| Scenario | Truth | Detected | Alarm |
|---|---|---|---|
| normal | 72 BPM | **72.0** | none |
| tachycardia | 128 BPM | **128.0** | TACHYCARDIA |
| bradycardia | 42 BPM | **42.3** | BRADYCARDIA |
| arrest (flatline 10-14 s) | 72 -> 0 | alarm ~1.4 s after last QRS | ASYSTOLE |
| lead off (dead channel 10-16 s) | 72 -> off -> 72 | flagged at +0.50 s, restored, 72.2 | LEAD OFF (technical) |
| lead off (railed +2.0 mV) | 72 -> off -> 72 | flagged at +0.50 s, restored, 75.5 | LEAD OFF (technical) |
| soak, 100,000 samples | 72 BPM | **72.0**, zero false alarms | none |

Lead off vs asystole is classified on the raw signal (a live
channel always shows micro-variation; a disconnected one is
bit-identical): 11/11 episodes classified correctly, zero
cross-classification. Noise robustness was measured across
7 conditions x 3 rhythms: wander and 50 Hz hum are fully
handled. Heavy white noise (0.3 mV) at 128 BPM originally
blinded the detector (19/39 beats, no alarm); the 2026-12-12
brush-up added Pan-Tompkins search-back (split thresholds,
position gate, median-RR rate) and that cell now reads
34/39 beats, 128.8 BPM, with the tachycardia alarm firing in
6/6 seeds - and a noisy flatline still raises ASYSTOLE in
3/3 seeds. See RESULTS.md ("Brush-up 3") for the full
before/after matrices, including the textbook filter that
was measured and rejected.

Latency (generator stamp -> monitor receipt): mean 116 us over
4,000 batches in burst mode; 98.3% of batches < 250 us.
Full data, the histogram, and the soak-bug post-mortem: RESULTS.md.

## Build & run (QNX SDP 8.0)

```sh
. $QNX_ENV/qnxsdp-env.sh   # your SDP 8.0 environment
make                       # ntox86_64 qcc -> build/
# on the target (the three binaries, copied from build/):
./vitals-log & ./vitals-mon &
./ecg-gen 72 20 normal     # or: 128 15 tachy / 42 15 brady / 72 20 arrest
./ecg-gen 72 24 leadoff    # lead disconnects t=10-16 s (also: leadoffrail)
./ecg-gen 72 20 normal burst noise=0.3   # noise model: noise/wander/hum/muscle, seed=
./ecg-gen 72 400 normal burst   # the 100k-sample soak
```

## Honest limits

Synthetic ECG, QEMU guest (host scheduling jitter appears in the
latency tail), no clinical claims. Known detector limits, all
measured in RESULTS.md: tachycardia under-reads under heavy
in-band noise, and at 0.3 mV white noise / 128 BPM it misses the
alarm entirely; one false ASYSTOLE occurred under 0.3 mV white
noise at 42 BPM (a detection gap, honestly reported by the
watch). The lead-off model is signal-only (no impedance
measurement, which is how physical monitors confirm it). The
point of the entry is the engineering method: ground truth
first, budgets measured, failures published with their fixes.

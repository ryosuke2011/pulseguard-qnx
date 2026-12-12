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

```mermaid
flowchart LR
    subgraph SRC["Sample sources (ground truth known)"]
        GEN["ecg-gen<br/>synthetic ECG, scenarios<br/>normal / tachy / brady / arrest / lead-off"]
        FIL["ecg-file<br/>MIT-BIH replay (.f32)<br/>real patient ECG"]
    end
    MON["vitals-mon<br/>filter front end (HP 5 Hz, notch 50 Hz, LP 30 Hz)<br/>Pan-Tompkins + search-back QRS detection<br/>HR = median of last 16 RR<br/>alarm engine: TACHY / BRADY / ASYSTOLE<br/>lead-status classification (fault != asystole)<br/>per-batch latency accounting + histogram"]
    LOG["vitals-log<br/>live display:<br/>ground truth vs detected"]
    GEN -->|"MsgSend, 100 ms batches<br/>ClockCycles() stamp per batch"| MON
    FIL -->|"MsgSend, same 100 ms batches"| MON
    MON -->|"MsgSend, stats copies"| LOG
    GEN -->|"MsgSend, truth"| LOG
```

### Why QNX is load-bearing here (not decoration)

- **The latency budget exists because the transport is synchronous
  message passing.** `MsgSend` blocks until `vitals-mon` has taken
  the batch, so back-pressure is structural - there is no socket
  buffer or queue that can silently fill while the monitor falls
  behind. Every batch carries a `ClockCycles()` stamp taken at the
  source, which is what makes the end-to-end budget (mean 116 us,
  98.3% of batches < 250 us over 4,000 batches) auditable per
  batch instead of estimated.
- **Priority follows the message.** In Neutrino message passing
  the receiving thread runs at the sender's priority while it
  handles the message (priority inheritance is a property of the
  kernel's IPC, not an add-on). The alarm path's timeliness
  therefore does not depend on hand-tuned thread priorities
  staying consistent across three processes.
- **The display cannot take the detector down with it.**
  `vitals-log` is a separate process that receives *copies* of the
  stats; the processes share no memory. A fault in the display
  path cannot corrupt detector state - for a patient monitor, the
  alarm path has to be isolated from the presentation path, and
  here that isolation is the process model itself, not a coding
  convention.
- **The microkernel keeps the timing surface small.** No part of
  this pipeline runs in kernel space; the measured latency above
  is the whole story - source stamp to monitor receipt - with no
  monolithic-kernel subsystem in between.

### Evidence of QNX use

Every QNX mechanism this project relies on, and the source file
that uses it. This table is the whole QNX surface of the project:
there are no sockets, no shared memory, and no resource-manager
framework anywhere in `src/`.

| QNX area | API / mechanism | Where |
|---|---|---|
| Message passing (send side) | `MsgSend()` - blocks until the receiver replies, so back-pressure is structural | [src/ecg_gen.c](src/ecg_gen.c#L132), [src/ecg_file.c](src/ecg_file.c#L55) (ECG batches); [src/vitals_mon.c](src/vitals_mon.c#L375) (stats copies to the display) |
| Message passing (receive side) | `MsgReceive()` / `MsgReply()` server loops | [src/vitals_mon.c](src/vitals_mon.c#L338), [src/vitals_log.c](src/vitals_log.c#L16) |
| Global name service | `name_attach()` registers `vitals-mon` / `vitals-log`; `name_open()` looks them up (names defined in [src/pulseguard.h](src/pulseguard.h#L13)) | [src/vitals_mon.c](src/vitals_mon.c#L331), [src/vitals_log.c](src/vitals_log.c#L10); lookups in [src/ecg_gen.c](src/ecg_gen.c#L73), [src/ecg_file.c](src/ecg_file.c#L41), [src/vitals_mon.c](src/vitals_mon.c#L364) |
| Real-time clock | `ClockCycles()` stamps the first sample of every batch at the source and timestamps receipt in the monitor - the per-batch latency accounting | [src/ecg_gen.c](src/ecg_gen.c#L130), [src/ecg_file.c](src/ecg_file.c#L53), [src/vitals_mon.c](src/vitals_mon.c#L342); stamp field in [src/pulseguard.h](src/pulseguard.h#L25) |
| System page | `SYSPAGE_ENTRY(qtime)->cycles_per_sec` converts cycle stamps to microseconds | [src/vitals_mon.c](src/vitals_mon.c#L333) |
| Priority inheritance | A property of Neutrino synchronous IPC, not a separate call: while `vitals-mon` handles a message it runs at the sender's priority. It applies to every `MsgSend` / `MsgReceive` pair above | (all message-passing rows) |
| Microkernel process model | Three separate processes (`ecg-gen` / `ecg-file`, `vitals-mon`, `vitals-log`) with no shared memory; the display receives copies and cannot corrupt detector state | [src/ecg_gen.c](src/ecg_gen.c), [src/ecg_file.c](src/ecg_file.c), [src/vitals_mon.c](src/vitals_mon.c), [src/vitals_log.c](src/vitals_log.c) |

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

## Real-data validation (MIT-BIH)

The detector has also been run, inside the same QNX guest,
against real patient ECG: 35 records of the MIT-BIH Arrhythmia
Database (PhysioNet), fixed in advance, full 30 minutes each,
scored beat-by-beat against the cardiologist annotations
(+/-150 ms window, AAMI convention). Aggregate over 80,750
scored beats: **sensitivity 0.9512, positive predictive value
0.9939**, mean heart-rate error 3.6 BPM (1.3 BPM by median RR).
19 of 35 records score Se >= 0.99; the hardest noisy/ectopic
records (203, 208, 228, 106) sit at 0.74-0.81 and are reported
as-is. The validation caught one real defect - the noise-level
memory (8 s) strangled detection after noise bursts - fixed by
a single standard-parameter change (decay 0.9995 -> 0.9990)
chosen by a documented A/B, after which the synthetic suite
was re-verified (Forge 9/9, soak unchanged). Full method,
both runs' tables, and the failure analysis: RESULTS.md,
"Real-data validation (MIT-BIH)".

![Per-record MIT-BIH sensitivity and PPV, run 1 vs run 2](verification/realdata/per-record-results.png)

*Every record, no cherry-picking: per-record sensitivity / PPV
for the tuned detector (left) and the effect of the single
tuning constant (right). Generated from the committed score
CSVs by `tools/plot_realdata.py`; the hard records (203, 208,
106, 228) are the ones on the left of both panels.*

Reproduce it:

```sh
# host: download + convert (needs a venv with wfdb, numpy, scipy)
python3 -m venv .venv && .venv/bin/pip install wfdb scipy
for r in 100 101 103 105 106 108 112 113 115 117 119 121 122 123 \
         200 201 203 205 207 208 209 212 213 215 219 220 221 222 \
         223 228 230 231 232 233 234; do
  for e in dat hea atr; do
    curl -sL -o realdata/raw/$r.$e \
      https://physionet.org/files/mitdb/1.0.0/$r.$e; done; done
.venv/bin/python tools/mitbih_convert.py   # -> realdata/*.f32 + *.ann.json
make                                        # -> build/ecg-file, build/vitals-mon-tap
python3 tools/run_realdata.py               # guest runs -> verification/realdata/*.log
python3 tools/score_beats.py                # -> scores.csv/json + table
```

## Verify it yourself

- **Fastest path:** the committed QNX Forge guest report -
  `forge-report/report.html` in this repository (9/9 PASS:
  normal-72-exact, no-false-alarm, arrest-asystole,
  arrest-not-leadoff, leadoff-detected, leadoff-not-asystole,
  noisy-tachy-alarm, noisy-arrest-asystole,
  noisy-arrest-not-leadoff). `./guest-test.sh` re-runs the same
  suite on a guest.
- **Synthetic claims:** `make`, then the run commands under
  "Build & run" above; every scenario's expected output is the
  table under "Verified results".
- **Real-data claims:** the download / convert / replay / score
  pipeline under "Real-data validation (MIT-BIH)" above
  regenerates `verification/realdata/scores.csv`, and
  `python3 tools/plot_realdata.py` regenerates the chart from
  the committed CSVs.

## How AI was used

This project was designed and directed by the human entrant and
implemented with an AI coding agent (Claude, Anthropic). The
split, stated plainly:

**Decided by the human**

- The system design: the three-process split, the message
  protocol (100 ms batches, each stamped with `ClockCycles()`
  at the source), and the alarm semantics - including the rule
  that a dead channel is a technical fault (LEAD OFF), never
  asystole.
- The verification protocol, fixed in advance: the scenario set
  with known ground truth, and for the real-data run the list
  of 35 MIT-BIH records and the AAMI +/-150 ms scoring window
  were all fixed before the first real-data run. Both runs are
  published.
- The judgment calls: a detector change was accepted only when
  the full synthetic suite re-verified afterwards (Forge 9/9,
  soak unchanged); the one tuning change after the MIT-BIH run
  (noise-memory decay 0.9995 -> 0.9990) is a single
  standard-parameter change chosen by a documented A/B, not
  fitted per record.
- The publication policy: failures are published with their
  diagnoses and fixes - the soak-test threshold bug, the false
  ASYSTOLE cell, the hard MIT-BIH records at Se 0.74-0.81 -
  not edited out.

**Done by the AI agent, under that direction**

- Implementation: the C sources in `src/`, the build and guest
  test scripts (`guest-test.sh`), the scoring and charting
  tools (`tools/score_beats.py`, `tools/plot_realdata.py`),
  and the documentation drafts.
- Every number in this README is machine output: measured by
  running the code on the QNX 8.0 guest, or produced by the
  committed scoring pipeline for the MIT-BIH run. Nothing is
  estimated.
- The demo video's narration is text-to-speech; its frames are
  captures of real guest runs.

## Honest limits

Synthetic ECG plus the MIT-BIH validation above, QEMU guest
(host scheduling jitter appears in the latency tail), no
clinical claims. Known detector limits, all
measured in RESULTS.md: tachycardia under-reads under heavy
in-band noise (at 0.3 mV white noise / 128 BPM the beat count
is incomplete, 24-37 of 39 by seed, though the rate reads
~128 and the TACHYCARDIA alarm fires in 6/6 seeds); one false
ASYSTOLE occurred under 0.3 mV white noise at 42 BPM in an
early build (a detection gap, honestly reported by the watch)
- the split-threshold search-back has since closed that cell
(0 false ASYSTOLE in 6/6 seeds, re-verified after the MIT-BIH
tuning). The lead-off model is signal-only (no impedance
measurement, which is how physical monitors confirm it). The
point of the entry is the engineering method: ground truth
first, budgets measured, failures published with their fixes.

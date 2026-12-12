# PulseGuard — Deterministic Vital-Signs Monitor on QNX 8.0
Category: Robotics & Medical. Entry #2 for QNX Global Hackathon (multi-entry allowed by official rules; each entry substantially different).

## Architecture (all QNX-native, message passing)
- ecg-gen: synthetic ECG generator. Known ground-truth BPM (configurable, incl. arrhythmia scenario). Emits samples at 250 Hz via QNX timer + MsgSend pulses.
- vitals-mon: QRS detector (bandpass front end + derivative + adaptive threshold), BPM computation, alarm engine (brady/tachy/asystole), lead-status classification (lead-off is a technical fault, never reported as asystole). Measures per-sample end-to-end latency.
- vitals-log: receives stats, prints latency histogram + accuracy report (detected BPM vs ground truth).

## Proof artifacts (the score)
- Accuracy: detected BPM vs ground truth across 60/72/120 BPM + arrhythmia run.
- Determinism: latency mean / p99 / max over >=100k samples on QEMU guest.
- Alarm latency: threshold crossing -> alarm raised, measured.

## 100-point checklist (design target: saturate all 4 criteria x 25)
- Technological Implementation: multi-process QNX IPC design, priority inheritance, hard measured numbers, guest logs committed.
- Design: <3 min video (real guest session), architecture diagram, gallery images, polished Devpost text.
- Potential Impact: medical monitoring is QNX's core market; quantified safety argument (bounded latency = certifiable behaviour).
- Innovation & AI Creativity: fault-injection scenarios + self-verifying ground-truth harness (the monitor grades itself); AI-built, human-directed development story.

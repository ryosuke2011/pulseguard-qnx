# PulseGuard — SCORE-100 Checklist
- Category: Robotics & Medical
- Audit v2: **75 = Tech 22 / Design 15 / Impact 19 / Innovation 19** (+6, largest gain in portfolio)
- Rule: numbers only from README.md / RESULTS.md / forge-report/report.json / verification/*.json.

## 1. Technological Implementation (25) — audit 22
### Evidence needed
- Scenario table with ground-truth vs detected, classification matrix with raw logs per episode, noise matrix before/after, soak histogram, Forge report with hashes.
### Present
- RESULTS.md scenario table: normal 72.0 BPM (5,000 samples, 226 us), tachy 128.0, brady 42.3, arrest ASYSTOLE, leadoff LEAD OFF +0.50 s / 72.2 BPM, soak 100,000 samples / 478 beats / 72.0 BPM, 98.3% batches <250 us, mean 116 us.
- Classification matrix RESULTS.md Brush-up 1: **11/11 correct, zero cross-classification** (asystole 4/4, leadoff-zero 4/4, leadoff-rail 2/2, normal silent 1/1); raw logs `verification/matrix-raw-*.txt`, `verification/class-final.json`.
- Noise matrix Brush-up 2: 7 conditions × 3 rhythms, before/after JSON in `verification/` (`matrix-results.json`, `noise-final.json`, `before-filter/noise-matrix-before.json`); rejected 5–15 Hz bandpass documented with reason (clean tachy 0/39).
- Forge: `forge-report/report.json` verdict PASS, 6 checks (normal-72-exact, no-false-alarm, arrest-asystole, arrest-not-leadoff, leadoff-detected, leadoff-not-asystole), test 71.69 s, artifact SHA-256s.
### Missing / deductions (audit, most important remaining defect)
- **White noise 0.3 mV × 128 BPM: 19/39 beats, reads 68.4, tachycardia alarm does NOT fire** — a missed alarm, weighted heavier than a false alarm for this device class. Disclosed in RESULTS.md, not fixed.
- White 0.3 × 42 BPM: 1 false ASYSTOLE remains.
- Tachy under-reads under white/muscle/combined (26–31 of 39, rate 85–108) even where TACHY alarm stays correct.
- [ ] Fix or bound the white-0.3 tachy miss and re-run the full matrix; keep raw logs.

## 2. Design (25) — audit 15
### Evidence needed
- Live Devpost page, published video, gallery, judge-touchable dashboard replaying real episodes.
### Present
- README.md / DESIGN.md / RESULTS.md complete; NEW `dashboard/index.html` (sortable scenario table, Forge checks, soak/classification log tabs + replay).
### Missing
- **Not submitted** (audit: video reportedly produced but unpublished; Devpost/GitHub publication not done) — effective score 0 until submitted, per audit §0.
- [ ] Publish video + Devpost + link dashboard.

## 3. Potential Impact (25) — audit 19
### Evidence needed
- Connection to a real clinical problem with evidence beyond synthetic ECG: real / public ECG data evaluation, clinician-relevant alarm-fatigue metrics.
### Present
- RESULTS.md frames the real problem: asystole vs lead-off conflation drives alarm fatigue; discriminator is on RAW signal (125 bit-identical samples = LEAD OFF, code 4), asystole watch suspended while lead is off.
- Hum fully cured (128.0 exact where it previously hid tachycardia at 75.9 with no alarm).
### Missing
- All data is synthetic (generator in `src/ecg_gen.c`); no real ECG dataset, no real hardware, no clinical validation in this folder.
- Scale / statistical depth still below king QNX-PLC (audit: 6 processes, ~7,000 LOC, 10/10 attack rejection, 220 ms recovery — competitor figures from audit, for gap context only).

## 4. Innovation & AI Creativity (25) — audit 19
### Evidence needed
- Show the novel question and the rejected alternatives with measurements, not just a working detector.
### Present
- Novel discriminator (bit-identity on raw signal) + learning-phase restart on restore; two self-caught bugs documented (watch/learning race at restore+501 samples; rail-step peak poisoning, 13 detected → 19/19 after blanking fix).
- Textbook bandpass measured and rejected with data; candidate-based threshold estimator evaluated in host replica and rejected (over-detects up to 73 vs 39 true).
### Missing
- Innovation does not yet cover the remaining white-noise blindness — a candidate method that fixes tachy under heavy in-band noise without re-introducing hallucination is the open innovation item.

## Brush-up wave 2026-12-12 — status
- **RESOLVED (the audit's #1 defect)**: white 0.3 mV x 128 BPM now 34/39 beats, reads 128.8, TACHYCARDIA alarm fires (6/6 seeds). Mechanism: Pan-Tompkins search-back with split thresholds + position gate + median-RR + 100 ms MWI + leaky peak estimates (RESULTS.md "Brush-up 3").
- **RESOLVED**: white 0.3 x 42 BPM false ASYSTOLE — 0 occurrences in 6/6 seeds; noisy arrest (0.3 mV-noise flatline) raises ASYSTOLE in 3/3 seeds with no phantom beats.
- **EXTENDED**: matrix grew from 32 to 71 guest runs (extra seeds, 100/150 BPM rhythms, white 0.2/0.5 levels, noisy arrest). Forge guest test 6 -> 9 checks, 9/9 PASS.
- **REMAINING**: beat count at white 0.3 is still incomplete (24-37/39 by seed; rate+alarm correct); white 0.5 count degrades further (alarm holds). Evidence is synthetic ECG only — no real-patient data or clinical validation. Not yet submitted (submission itself is outside this wave).

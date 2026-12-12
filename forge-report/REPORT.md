# QNX Forge report - qnx-pulseguard
Verdict: **PASS** (all stages passed)
Started: 2026-12-11T18:51:04+0000

## build: OK
- build/ecg-gen (13904 B) sha256 `6e4f8ae54baa5f57...`
- build/vitals-log (9432 B) sha256 `51148c0b1ba0e451...`
- build/vitals-mon (19192 B) sha256 `140315c3cbff0dae...`

## boot: OK

## deploy: OK

## test: OK
- PASS: normal-72-exact
- PASS: no-false-alarm
- PASS: arrest-asystole
- PASS: arrest-not-leadoff
- PASS: leadoff-detected
- PASS: leadoff-not-asystole
- PASS: noisy-tachy-alarm
- PASS: noisy-arrest-asystole
- PASS: noisy-arrest-not-leadoff

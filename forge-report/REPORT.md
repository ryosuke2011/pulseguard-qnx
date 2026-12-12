# QNX Forge report - qnx-pulseguard
Verdict: **PASS** (all stages passed)
Started: 2026-12-12T10:23:55+0000

## build: OK
- build/ecg-file (13784 B) sha256 `c9e2eb0d8dc59831...`
- build/ecg-gen (13904 B) sha256 `6e4f8ae54baa5f57...`
- build/vitals-log (9432 B) sha256 `51148c0b1ba0e451...`
- build/vitals-mon (19192 B) sha256 `099513c4caabc114...`
- build/vitals-mon-tap (19256 B) sha256 `3a32f5e9ee11cce1...`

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

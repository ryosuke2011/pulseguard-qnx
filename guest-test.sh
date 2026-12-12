#!/bin/sh
# QNX Forge guest test for PulseGuard.
cd /data/qnx-pulseguard || exit 1

run() {  # $1 = monitor output file, rest = ecg-gen args
  out=$1; shift
  nohup ./vitals-mon > "$out" 2>&1 &
  sleep 1
  ./ecg-gen "$@"
  sleep 1
}

run forge-mon.out 72 20 normal
# The rate estimate is the median RR; at 72 BPM the RR quantizes to
# 208/209 samples, so 72.0-72.1 are the same reading.
grep -Eq "bpm=72\.[01]" forge-mon.out && echo "FORGE-RESULT: PASS normal-72-exact" || echo "FORGE-RESULT: FAIL normal-72-exact"
grep -q "alarm=0" forge-mon.out && echo "FORGE-RESULT: PASS no-false-alarm" || echo "FORGE-RESULT: FAIL no-false-alarm"

run forge-arrest.out 72 20 arrest
grep -q "asys_events=1" forge-arrest.out && echo "FORGE-RESULT: PASS arrest-asystole" || echo "FORGE-RESULT: FAIL arrest-asystole"
grep -q "leadoff_events=0" forge-arrest.out && echo "FORGE-RESULT: PASS arrest-not-leadoff" || echo "FORGE-RESULT: FAIL arrest-not-leadoff"

run forge-leadoff.out 72 24 leadoff
grep -q "leadoff_events=1" forge-leadoff.out && echo "FORGE-RESULT: PASS leadoff-detected" || echo "FORGE-RESULT: FAIL leadoff-detected"
grep -q "asys_events=0" forge-leadoff.out && echo "FORGE-RESULT: PASS leadoff-not-asystole" || echo "FORGE-RESULT: FAIL leadoff-not-asystole"

# Brush-up wave: the two failure modes the noise matrix exposed.
run forge-tachynoise.out 128 20 tachy burst seed=7 noise=0.3
grep -q "alarm=2" forge-tachynoise.out && echo "FORGE-RESULT: PASS noisy-tachy-alarm" || echo "FORGE-RESULT: FAIL noisy-tachy-alarm"
run forge-arrestnoise.out 72 20 arrest burst seed=1 noise=0.3
grep -q "asys_events=1" forge-arrestnoise.out && echo "FORGE-RESULT: PASS noisy-arrest-asystole" || echo "FORGE-RESULT: FAIL noisy-arrest-asystole"
grep -q "leadoff_events=0" forge-arrestnoise.out && echo "FORGE-RESULT: PASS noisy-arrest-not-leadoff" || echo "FORGE-RESULT: FAIL noisy-arrest-not-leadoff"
exit 0

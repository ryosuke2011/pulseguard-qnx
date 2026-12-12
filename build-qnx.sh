#!/bin/sh
# One-shot build for QNX SDP 8.0 (x86_64).
set -e
: "${QNX_TARGET:?source qnxsdp-env.sh first}"
make clean && make
echo "built: build/ecg-gen build/vitals-mon build/vitals-log"

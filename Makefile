# PulseGuard - QNX 8.0 (x86_64) build. Source the SDP env first:
#   . ~/qnx800/qnxsdp-env.sh && make
CC = qcc -Vgcc_ntox86_64
CFLAGS = -Wall -O2 -Isrc
LDFLAGS = -lm
BINS = build/ecg-gen build/vitals-mon build/vitals-log build/ecg-file build/vitals-mon-tap
all: $(BINS)
build/ecg-gen: src/ecg_gen.c src/pulseguard.h
	@mkdir -p build
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)
build/ecg-file: src/ecg_file.c src/pulseguard.h
	@mkdir -p build
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)
# Real-data validation build of the monitor: identical detector,
# plus a per-beat measurement tap (see PG_TAP_BEATS in vitals_mon.c).
build/vitals-mon-tap: src/vitals_mon.c src/pulseguard.h
	@mkdir -p build
	$(CC) $(CFLAGS) -DPG_TAP_BEATS -o $@ $< $(LDFLAGS)
build/vitals-mon: src/vitals_mon.c src/pulseguard.h
	@mkdir -p build
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)
build/vitals-log: src/vitals_log.c src/pulseguard.h
	@mkdir -p build
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)
clean:
	rm -rf build

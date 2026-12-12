# PulseGuard - QNX 8.0 (x86_64) build. Source the SDP env first:
#   . ~/qnx800/qnxsdp-env.sh && make
CC = qcc -Vgcc_ntox86_64
CFLAGS = -Wall -O2 -Isrc
LDFLAGS = -lm
BINS = build/ecg-gen build/vitals-mon build/vitals-log
all: $(BINS)
build/ecg-gen: src/ecg_gen.c src/pulseguard.h
	@mkdir -p build
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)
build/vitals-mon: src/vitals_mon.c src/pulseguard.h
	@mkdir -p build
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)
build/vitals-log: src/vitals_log.c src/pulseguard.h
	@mkdir -p build
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)
clean:
	rm -rf build

/* ecg-file: replay a recorded ECG file into vitals-mon.
 * Usage: ecg-file <file.f32>
 * The file is little-endian float32 samples in millivolts at
 * PG_SAMPLE_RATE_HZ (250 Hz) - the exact format tools/
 * mitbih_convert.py writes from MIT-BIH records. Samples are
 * sent to vitals-mon in the same 100 ms batches ecg-gen uses,
 * as fast as the message passing carries them (burst: detection
 * in vitals-mon is a pure function of the sample stream and its
 * sample indices, never of wall-clock pacing, so replay speed
 * cannot change the result). A short final batch is padded with
 * the last sample value (at most 24 samples - far below the
 * 125-identical-sample lead-off threshold, and the pad sits past
 * the last real beat). Ends with PG_MSG_STOP, like ecg-gen. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include "pulseguard.h"

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: ecg-file <file.f32>\n"); return 2; }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    fseek(f, 0, SEEK_END);
    long bytes = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (bytes <= 0 || (bytes % 4) != 0) {
        fprintf(stderr, "ecg-file: %s: bad size %ld\n", argv[1], bytes);
        return 1;
    }
    long n = bytes / 4;
    float *buf = malloc(bytes);
    if (!buf || fread(buf, 4, n, f) != (size_t)n) {
        fprintf(stderr, "ecg-file: read failed\n"); return 1;
    }
    fclose(f);

    int mon = -1;
    for (int i = 0; i < 50 && mon < 0; i++) {
        mon = name_open(PG_MON_NAME, 0);
        if (mon < 0) delay(100);
    }
    if (mon < 0) { fprintf(stderr, "ecg-file: vitals-mon not found\n"); return 1; }

    uint32_t seq = 0;
    for (long base = 0; base < n; base += PG_BATCH_SAMPLES) {
        pg_samples_msg_t m; memset(&m, 0, sizeof m);
        m.type = PG_MSG_SAMPLES; m.seq = seq++;
        for (int i = 0; i < PG_BATCH_SAMPLES; i++) {
            long idx = base + i;
            m.samples[i] = buf[idx < n ? idx : n - 1];
            if (i == 0) m.t_first_cycle = ClockCycles();
        }
        if (MsgSend(mon, &m, sizeof m, NULL, 0) < 0) { perror("MsgSend"); break; }
    }
    pg_stop_msg_t stop; stop.type = PG_MSG_STOP; stop.reserved = 0;
    MsgSend(mon, &stop, sizeof stop, NULL, 0);
    printf("ecg-file: done file=%s samples=%ld batches=%u\n", argv[1], n, seq);
    free(buf);
    return 0;
}

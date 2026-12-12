/* ecg-gen: synthetic ECG source with known ground truth.
 * Usage: ecg-gen [bpm] [seconds] [scenario] [burst] [key=value ...]
 *   scenario: normal | tachy | brady | arrest (asystole at t=10s for 4s)
 *             leadoff     (lead disconnects at t=10s: dead-constant
 *                          0.0 mV signal until t=16s, then reconnects)
 *             leadoffrail (same window, but the channel rails at
 *                          +2.0 mV - a saturated ADC input)
 *   keys: seed=N     rand() seed (default 12345)
 *         noise=A    white-noise amplitude, mV (default 0.01)
 *         wander=A   baseline-wander amplitude, mV (default 0)
 *         wanderhz=F wander frequency, Hz (default 0.25)
 *         hum=A      mains-hum amplitude, mV (default 0)
 *         humhz=F    hum frequency, Hz (default 50)
 *         muscle=A   muscle-artifact amplitude, mV (default 0;
 *                    differentiated white noise)
 * Sends 100 ms batches to vitals-mon via QNX message passing and
 * 1 Hz ground-truth stats to vitals-log. Prints how many beats it
 * emitted (total, and countable = R peak after the detector's 2 s
 * learning phase) so the monitor's count can be scored.
 *
 * Modelling note: the noise terms are patient-side. A disconnected
 * lead is a device-side state, so the leadoff windows are exactly
 * constant no matter which noise options are set - that is the
 * property a lead-status classifier has to work with. The arrest
 * window keeps the patient-side noise: a connected electrode on a
 * non-beating heart still shows micro-variation. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include <unistd.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include "pulseguard.h"

static double ecg_wave(double phase) {
    /* one beat, phase in [0,1): P wave, QRS complex, T wave (Gaussians) */
    double v = 0.0;
    v += 0.15 * exp(-pow((phase - 0.16) / 0.025, 2.0));   /* P */
    v += -0.12 * exp(-pow((phase - 0.295) / 0.008, 2.0)); /* Q */
    v += 1.00 * exp(-pow((phase - 0.310) / 0.010, 2.0));  /* R */
    v += -0.25 * exp(-pow((phase - 0.325) / 0.008, 2.0)); /* S */
    v += 0.30 * exp(-pow((phase - 0.55) / 0.045, 2.0));   /* T */
    return v;
}

int main(int argc, char **argv) {
    int bpm = (argc > 1) ? atoi(argv[1]) : 72;
    int seconds = (argc > 2) ? atoi(argv[2]) : 30;
    const char *scenario = (argc > 3) ? argv[3] : "normal";
    int burst = 0;
    unsigned seed = 12345;
    double noise_amp = 0.01, wander_amp = 0.0, wander_hz = 0.25;
    double hum_amp = 0.0, hum_hz = 50.0, muscle_amp = 0.0;
    for (int i = 4; i < argc; i++) {
        if (strcmp(argv[i], "burst") == 0) burst = 1;
        else if (strncmp(argv[i], "seed=", 5) == 0) seed = (unsigned)atoi(argv[i] + 5);
        else if (strncmp(argv[i], "noise=", 6) == 0) noise_amp = atof(argv[i] + 6);
        else if (strncmp(argv[i], "wanderhz=", 9) == 0) wander_hz = atof(argv[i] + 9);
        else if (strncmp(argv[i], "wander=", 7) == 0) wander_amp = atof(argv[i] + 7);
        else if (strncmp(argv[i], "humhz=", 6) == 0) hum_hz = atof(argv[i] + 6);
        else if (strncmp(argv[i], "hum=", 4) == 0) hum_amp = atof(argv[i] + 4);
        else if (strncmp(argv[i], "muscle=", 7) == 0) muscle_amp = atof(argv[i] + 7);
    }
    if (strcmp(scenario, "tachy") == 0) bpm = 128;
    if (strcmp(scenario, "brady") == 0) bpm = 42;
    const int is_arrest = strcmp(scenario, "arrest") == 0;
    const int is_leadoff = strcmp(scenario, "leadoff") == 0;
    const int is_rail = strcmp(scenario, "leadoffrail") == 0;

    int mon = -1, logc = -1;
    for (int i = 0; i < 50 && mon < 0; i++) { mon = name_open(PG_MON_NAME, 0); if (mon < 0) delay(100); }
    if (mon < 0) { fprintf(stderr, "ecg-gen: vitals-mon not found\n"); return 1; }
    logc = name_open(PG_LOG_NAME, 0); /* optional */

    const double rr = 60.0 / bpm;                 /* seconds per beat */
    const int total = seconds * PG_SAMPLE_RATE_HZ;
    const double dt = 1.0 / PG_SAMPLE_RATE_HZ;
    uint32_t seq = 0;
    srand(seed);

    int beats_emitted = 0, beats_countable = 0;
    double prev_phase = 0.0, prev_white = 0.0;
    int region = 0; /* 0 beats, 1 flat (arrest), 2 lead off */

    printf("ecg-gen: ground truth %d BPM, %ds, scenario=%s seed=%u noise=%.3f wander=%.3f hum=%.3f muscle=%.3f\n",
           bpm, seconds, scenario, seed, noise_amp, wander_amp, hum_amp, muscle_amp);
    fflush(stdout);
    for (int base = 0; base < total; base += PG_BATCH_SAMPLES) {
        pg_samples_msg_t m; memset(&m, 0, sizeof m);
        m.type = PG_MSG_SAMPLES; m.seq = seq++;
        for (int i = 0; i < PG_BATCH_SAMPLES; i++) {
            double t = (base + i) * dt;
            double wunit = 2.0 * (rand() / (double)RAND_MAX) - 1.0; /* [-1,1] */
            double white = noise_amp * wunit;
            double env = white
                       + wander_amp * sin(2.0 * M_PI * wander_hz * t)
                       + hum_amp * sin(2.0 * M_PI * hum_hz * t);
            int r = 0;
            if (is_arrest && t >= 10.0 && t < 14.0) r = 1;
            if ((is_leadoff || is_rail) && t >= 10.0 && t < 16.0) r = 2;
            if (r != region) {
                if (r == 1) printf("ecg-gen: EVENT flatline_start t=%.1f\n", t);
                if (r == 2) printf("ecg-gen: EVENT lead_off t=%.1f\n", t);
                if (r == 0 && region != 0) printf("ecg-gen: EVENT signal_restored t=%.1f\n", t);
                fflush(stdout);
                region = r;
            }
            double v;
            if (r == 2) {
                v = is_rail ? 2.0 : 0.0;   /* dead channel: exactly constant */
            } else if (r == 1) {
                v = env;                   /* asystole: baseline noise only */
            } else {
                double phase = fmod(t, rr) / rr;
                if (phase < prev_phase - 0.5) {
                    /* a new cycle began at t - phase*rr */
                    double cyc = t - phase * rr;
                    beats_emitted++;
                    if (cyc + 0.31 * rr > 2.0) beats_countable++;
                }
                prev_phase = phase;
                /* muscle artifact: differentiated white noise, so it
                   stays high-frequency even at large amplitudes */
                v = ecg_wave(phase) + env + muscle_amp * 0.5 * (wunit - prev_white);
            }
            prev_white = wunit;
            m.samples[i] = (float)v;
            if (i == 0) m.t_first_cycle = ClockCycles();
        }
        if (MsgSend(mon, &m, sizeof m, NULL, 0) < 0) { perror("MsgSend"); break; }
        if (logc >= 0 && (seq % 10) == 0) {
            pg_stats_msg_t s; memset(&s, 0, sizeof s);
            s.type = PG_MSG_STATS; s.ground_truth_bpm = (uint32_t)bpm;
            MsgSend(logc, &s, sizeof s, NULL, 0);
        }
        /* pace at real time: 100 ms per batch (burst mode skips pacing) */
        if (!burst) {
            struct timespec req = {0, 100 * 1000 * 1000L};
            nanosleep(&req, NULL);
        }
    }
    pg_stop_msg_t stop; stop.type = PG_MSG_STOP; stop.reserved = 0;
    MsgSend(mon, &stop, sizeof stop, NULL, 0);
    printf("ecg-gen: done (%u batches) beats_emitted=%d beats_countable=%d\n",
           seq, beats_emitted, beats_countable);
    return 0;
}

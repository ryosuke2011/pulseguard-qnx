/* vitals-log: statistics sink. Prints the running proof table:
 * ground truth vs detected BPM, batch latency mean/max. */
#include <stdio.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include "pulseguard.h"

int main(void) {
    name_attach_t *na = name_attach(NULL, PG_LOG_NAME, 0);
    if (!na) { perror("name_attach"); return 1; }
    printf("vitals-log: listening\n");
    uint32_t gt = 0;
    for (;;) {
        union { pg_stats_msg_t st; pg_stop_msg_t sp; uint8_t raw[512]; } u;
        int rcvid = MsgReceive(na->chid, &u, sizeof u, NULL);
        if (rcvid < 0) continue;
        if (u.st.type == PG_MSG_STATS) {
            if (u.st.ground_truth_bpm) gt = u.st.ground_truth_bpm;
            MsgReply(rcvid, 0, NULL, 0);
            if (u.st.samples_seen)
                printf("t: samples=%u beats=%u detected=%.1f BPM (truth=%u) lat_mean=%llu ns lat_max=%llu ns alarm=%u\n",
                       u.st.samples_seen, u.st.beats_detected,
                       u.st.detected_bpm / 10.0, gt,
                       (unsigned long long)u.st.lat_mean_ns,
                       (unsigned long long)u.st.lat_max_ns, u.st.alarm_code);
        } else if (u.st.type == PG_MSG_STOP) {
            MsgReply(rcvid, 0, NULL, 0); break;
        } else MsgReply(rcvid, 0, NULL, 0);
    }
    return 0;
}

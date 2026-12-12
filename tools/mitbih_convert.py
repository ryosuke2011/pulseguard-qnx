#!/usr/bin/env python3
"""Convert MIT-BIH Arrhythmia Database records to PulseGuard inputs.

For each record <r> in realdata/raw/ (<r>.dat/.hea/.atr, WFDB):
  - read signal channel 0 (MLII on nearly every record; the header's
    description field is copied into the metadata so the choice is
    auditable) with the wfdb library, in physical units (mV);
  - resample 360 Hz -> 250 Hz with scipy.signal.resample_poly
    (polyphase anti-aliased, up=25, down=36) - PulseGuard's detector
    is specified at 250 Hz (PG_SAMPLE_RATE_HZ);
  - write realdata/<r>.f32 : little-endian float32, mV, 250 Hz;
  - write realdata/<r>.ann.json : the reference annotations as
    ground truth - every annotation with its sample index at
    360 Hz, its time in seconds, and its symbol; beat annotations
    (AAMI beat classes, symbol set below) are flagged is_beat=1.

No samples are dropped and no record is shortened: the full
30-minute record is converted. The record list is fixed in
RECORDS below (decided before any results were seen).

Usage: mitbih_convert.py [record ...]   (default: all RECORDS)
Requires: wfdb, numpy, scipy (see README "Real-data validation").
"""
import json
import os
import sys

import numpy as np
from scipy.signal import resample_poly

HERE = os.path.dirname(os.path.abspath(__file__))
REAL = os.path.join(HERE, "..", "realdata")
RAW = os.path.join(REAL, "raw")

# Fixed record set (task specification, chosen before measurement):
# a mix of normal sinus rhythm and arrhythmia-heavy records.
RECORDS = ["100", "101", "103", "105", "106", "108", "112", "113",
           "115", "117", "119", "121", "122", "123", "200", "201",
           "203", "205", "207", "208", "209", "212", "213", "215",
           "219", "220", "221", "222", "223", "228", "230", "231",
           "232", "233", "234"]

FS_IN = 360
FS_OUT = 250

# WFDB annotation symbols that denote heartbeats (AAMI beat classes:
# N, SVEB, VEB, F, Q/paced). Non-beat symbols (rhythm '"', comment,
# artifact '~', ST/T changes, etc.) are kept in the JSON but flagged 0.
BEAT_SYMBOLS = set("NLRB" "AaJS" "VreF" "j" "n" "E" "/" "f" "Q")


def convert(rec):
    import wfdb
    base = os.path.join(RAW, rec)
    record = wfdb.rdrecord(base, channels=[0])
    sig = record.p_signal[:, 0].astype(np.float64)  # mV, 360 Hz
    assert record.fs == FS_IN, (rec, record.fs)
    assert len(sig) == record.sig_len, (rec, len(sig), record.sig_len)
    res = resample_poly(sig, FS_OUT, FS_IN)  # 360 -> 250 Hz
    out_f32 = os.path.join(REAL, f"{rec}.f32")
    res.astype("<f4").tofile(out_f32)

    ann = wfdb.rdann(base, "atr")
    entries = []
    n_beats = 0
    for samp, sym in zip(ann.sample, ann.symbol):
        is_beat = sym in BEAT_SYMBOLS
        n_beats += is_beat
        entries.append({"sample360": int(samp), "t": int(samp) / FS_IN,
                        "symbol": sym, "is_beat": int(is_beat)})
    meta = {"record": rec, "fs_in": FS_IN, "fs_out": FS_OUT,
            "channel": 0, "lead": record.sig_name[0],
            "units": record.units[0], "n_in": int(len(sig)),
            "n_out": int(len(res)), "n_annotations": len(entries),
            "n_beats": int(n_beats), "annotations": entries}
    with open(os.path.join(REAL, f"{rec}.ann.json"), "w") as f:
        json.dump(meta, f)
    print(f"{rec}: lead={record.sig_name[0]} n_in={len(sig)} "
          f"n_out={len(res)} beats={n_beats} -> {rec}.f32")
    return meta


def main():
    recs = sys.argv[1:] or RECORDS
    tot_beats = 0
    for rec in recs:
        tot_beats += convert(rec)["n_beats"]
    print(f"converted {len(recs)} records, {tot_beats} reference beats")


if __name__ == "__main__":
    main()

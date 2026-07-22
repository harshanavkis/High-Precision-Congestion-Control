#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Generate the synthetic DCT (DMA Completion Time) benchmark trace.

DCT is the device-operation analog of flow completion time (FCT, as
reported by the DCQCN/HPCC lineage) and of Homa's RPC-completion
slowdown: the time from the first MMIO setup write of one device
operation to the delivery of its completing status-poll response. Every
sample therefore INCLUDES the operation's MMIO control round trips
(setup writes, trigger, status polls) — that dependent chain is what
distinguishes a DCT from a bare flow.

Operation classes:
  mmio      BUNDLE with no payload and 0 cycles — pure register-access /
            doorbell round trips (the 64 B class)
  h2d_<S>   BULK_H2D of S bytes
  d2h_<S>   BULK_D2H of S bytes
with S in 4K..1M (the guest driver's 1 MiB chunk cap).

The trace holds one "app" per repetition (rep_00, rep_01, ...), each
containing one event of every class, so classes round-robin through the
background traffic and every class samples all congestion phases (a
grouped layout would give each class one contiguous time window).
Classes are recovered at analysis time from the (kind, h2d, d2h)
columns of events.txt; python2/3 compatible like the other generators.
"""
import argparse

SIZES = [4096, 16384, 65536, 262144, 1048576]

# (kind, h2d, d2h): kind 0 = BULK_H2D, 1 = BULK_D2H, 2 = BUNDLE
CLASSES = [(2, 0, 0)] + [(0, s, 0) for s in SIZES] + [(1, 0, s) for s in SIZES]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-r", "--reps", type=int, default=50,
                    help="repetitions per class (default 50)")
    ap.add_argument("-o", "--out", default="simulation/mix/jigsaw/trace_dct.txt")
    args = ap.parse_args()

    with open(args.out, "w") as f:
        f.write("%d\n" % args.reps)
        for r in range(args.reps):
            f.write("rep_%02d %d\n" % (r, len(CLASSES)))
            for kind, h2d, d2h in CLASSES:
                f.write("%d %d %d 0\n" % (kind, h2d, d2h))
    print("wrote %s: %d reps x %d classes = %d events" %
          (args.out, args.reps, len(CLASSES), args.reps * len(CLASSES)))


if __name__ == "__main__":
    main()

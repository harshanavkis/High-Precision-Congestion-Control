#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Generate a periodic incast background for the PFC-pressure experiment.

M senders each send a burst of SIZE bytes to the target host every PERIOD,
synchronized — the classic incast pattern that fills the target ToR port's
buffer and triggers PFC pause propagation. The target (default host 14)
shares its ToR with the JigSaw device (host 15), so pause frames hit the
device's ingress path without any background flow touching the JigSaw
nodes themselves.

Flow file format: "src dst pg dport size start_time", dport 100 (below the
JigSaw port floor).

Usage: python gen_incast.py [-m 8] [-s 1048576] [-p 0.001] [-t 2.0]
                            [-d 0.2] [--target 14] -o incast.txt
"""
from optparse import OptionParser

parser = OptionParser()
parser.add_option("-m", dest="senders", default="8", help="number of senders")
parser.add_option("-s", dest="size", default="1048576", help="burst size per sender (bytes)")
parser.add_option("-p", dest="period", default="0.001", help="burst period (s)")
parser.add_option("-t", dest="start", default="2.0", help="first burst time (s)")
parser.add_option("-d", dest="duration", default="0.2", help="total duration (s)")
parser.add_option("--target", dest="target", default="14", help="incast target host")
parser.add_option("-o", dest="output", default="incast.txt", help="output file")
opts, _ = parser.parse_args()

m = int(opts.senders)
size = int(opts.size)
period = float(opts.period)
start = float(opts.start)
duration = float(opts.duration)
target = int(opts.target)

# senders: hosts 1..m from pods 0-2, skipping the JigSaw host (0) and the
# target's pod-mates; with defaults (m=8) this is hosts 1-8
senders = [h for h in range(1, 16) if h != target and h != 15][:m]

flows = []
t = start
while t < start + duration:
    for s in senders:
        flows.append((s, target, size, t))
    t += period

with open(opts.output, "w") as f:
    f.write("%d\n" % len(flows))
    for s, d, sz, t in flows:
        f.write("%d %d 3 100 %d %.9f\n" % (s, d, sz, t))
print("wrote %s: %d flows (%d senders x %d bursts of %d B every %g s)" %
      (opts.output, len(flows), len(senders), len(flows) // len(senders), size, period))

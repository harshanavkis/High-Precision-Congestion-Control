#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Seeded background-traffic generator for the JigSaw experiments.

Same model as traffic_gen/traffic_gen.py (per-host Poisson arrivals, flow
sizes drawn from a CDF, uniform destinations), with two fixes for our use:

- deterministic: --seed makes flow files reproducible (upstream never
  seeds the RNG);
- explicit host set: flows are generated among exactly the given hosts, so
  the JigSaw nodes carry only JigSaw traffic and "load X%" honestly means
  each background host injects X% of its link capacity. (Upstream
  generates over all hosts; post-filtering flows that touch the JigSaw
  nodes silently dilutes the effective load to ~76% of nominal on a
  16-host topology.)

Usage:
  python2 experiments/gen_background.py -c traffic_gen/WebSearch_distribution.txt \
      --hosts 1,2,3,4,5,6,7,8,9,10,11,12,13,14 -l 0.3 -b 100G -t 0.2 \
      --seed 1 -o bg_load30_s1.txt
"""
import heapq
import math
import os
import random
import sys
from optparse import OptionParser

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "traffic_gen"))
from custom_rand import CustomRand

BASE_T = 2000000000  # ns; same origin as upstream (background starts at t=2s)


def poisson(lam):
    return -math.log(1 - random.random()) * lam


def translate_bandwidth(b):
    if b[-1] == 'G':
        return float(b[:-1]) * 1e9
    if b[-1] == 'M':
        return float(b[:-1]) * 1e6
    if b[-1] == 'K':
        return float(b[:-1]) * 1e3
    return float(b)


parser = OptionParser()
parser.add_option("-c", dest="cdf_file", help="flow size CDF file")
parser.add_option("--hosts", dest="hosts",
                  help="comma-separated host ids that generate/receive traffic")
parser.add_option("-l", dest="load", default="0.3",
                  help="fraction of each host's link capacity")
parser.add_option("-b", dest="bandwidth", default="100G", help="host link bandwidth")
parser.add_option("-t", dest="time", default="0.2", help="duration (s)")
parser.add_option("--seed", dest="seed", default="1", help="RNG seed")
parser.add_option("-o", dest="output", default="bg.txt", help="output file")
opts, _ = parser.parse_args()

hosts = [int(h) for h in opts.hosts.split(",")]
load = float(opts.load)
bandwidth = translate_bandwidth(opts.bandwidth)
duration = float(opts.time) * 1e9  # ns
random.seed(int(opts.seed))

cdf = []
for line in open(opts.cdf_file):
    x, y = map(float, line.strip().split(' '))
    cdf.append([x, y])
customRand = CustomRand()
if not customRand.setCdf(cdf):
    sys.exit("invalid cdf")

# same load math as upstream: per-host Poisson with mean inter-arrival such
# that avg_flow_size / inter_arrival = load * bandwidth
avg = customRand.getAvg()
avg_inter_arrival = 1 / (bandwidth * load / 8. / avg) * 1e9  # ns

flows = []
heap = [(BASE_T + int(poisson(avg_inter_arrival)), h) for h in hosts]
heapq.heapify(heap)
while heap:
    t, src = heap[0]
    if t > BASE_T + duration:
        heapq.heappop(heap)
        continue
    dst = src
    while dst == src:
        dst = random.choice(hosts)
    size = max(1, int(customRand.rand()))
    flows.append((t, src, dst, size))
    heapq.heapreplace(heap, (t + int(poisson(avg_inter_arrival)), src))

flows.sort()
with open(opts.output, "w") as f:
    f.write("%d\n" % len(flows))
    for t, src, dst, size in flows:
        f.write("%d %d 3 100 %d %.9f\n" % (src, dst, size, t * 1e-9))
total_bytes = sum(fl[3] for fl in flows)
print("wrote %s: %d flows, %.2f GB over %.3f s (seed %s, %d hosts at %.0f%% each)" %
      (opts.output, len(flows), total_bytes / 1e9, duration / 1e9,
       opts.seed, len(hosts), load * 100))

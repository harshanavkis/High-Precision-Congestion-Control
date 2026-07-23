#!/usr/bin/env python3
"""Analyze the A.2 topology-delta / RTT-curve runs (run_a2.sh).

All scenarios are idle-fabric app batteries with compute at the
Vortex-ASIC clock. Reports per-app end-to-end times and their ratios:

  topology delta: e2e_load0 (k=4 fat-tree, 1 us links) / a2_1sw
                  (1-switch) — the cost of moving the device from
                  next-door to a 3-tier cross-pod path.
  RTT curve:      a2_rtt500 / e2e_load0 (=1000ns) / a2_rtt2500 /
                  a2_rtt5000 — e2e vs. per-link propagation delay.

Ratios are sim-vs-sim only (endpoint costs are 0 everywhere, so they
cancel); the zero endpoint costs UNDERSTATE the communication share and
therefore OVERSTATE the RTT penalty — conservative upper bounds.

Usage: python3 experiments/analyze_a2.py [--dir simulation/mix/jigsaw]
"""
import argparse
import os
import statistics
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze import read_events

EXCLUDE_APPS = {'oclprintf'}  # not part of the paper's 19-app suite

# scenario -> (label, per-link delay ns); e2e_load0 is the 1000 ns point
SCENARIOS = [
    ("a2_1sw", "1-switch (2n1s)", None),
    ("a2_rtt500", "fat-tree 0.5 us/link", 500),
    ("e2e_load0", "fat-tree 1 us/link", 1000),
    ("a2_rtt2500", "fat-tree 2.5 us/link", 2500),
    ("a2_rtt5000", "fat-tree 5 us/link", 5000),
]


def app_totals(path):
    """{app: total_us} averaged over runs"""
    ev = read_events(path)
    tot, runs = {}, set()
    for (a, r, _e), d in ev.items():
        if a in EXCLUDE_APPS:
            continue
        tot[a] = tot.get(a, 0) + d
        runs.add(r)
    n = max(len(runs), 1)
    return {a: t / 1e3 / n for a, t in tot.items()}


def gmean(vals):
    return float(np.exp(np.mean(np.log(np.asarray(vals)))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="simulation/mix/jigsaw")
    args = ap.parse_args()

    totals = {}
    for sc, label, _d in SCENARIOS:
        p = os.path.join(args.dir, "exp_%s_events.txt" % sc)
        if os.path.exists(p):
            totals[sc] = app_totals(p)
        else:
            print("missing %s — skipping %s" % (os.path.basename(p), label))

    if "a2_1sw" in totals and "e2e_load0" in totals:
        base = totals["a2_1sw"]
        ft = totals["e2e_load0"]
        apps = sorted(set(base) & set(ft))
        ratios = {a: ft[a] / base[a] for a in apps}
        print("\nTOPOLOGY DELTA — fat-tree (3-tier cross-pod, 1 us/link)"
              " vs 1-switch, per-app e2e ratio:")
        for a in sorted(apps, key=lambda a: ratios[a]):
            print("  %-13s %8.2f -> %8.2f ms   %.3fx" %
                  (a, base[a] / 1e3, ft[a] / 1e3, ratios[a]))
        print("  geomean %.3fx   worst %s %.3fx" %
              (gmean(list(ratios.values())),
               max(ratios, key=ratios.get), max(ratios.values())))

    curve = [(sc, label, d) for sc, label, d in SCENARIOS
             if d is not None and sc in totals]
    if len(curve) >= 2:
        ref = totals[curve[0][0]]
        apps = sorted(set(ref).intersection(*[set(totals[sc])
                                              for sc, _l, _d in curve]))
        print("\nRTT CURVE — geomean e2e ratio vs the %s point:"
              % curve[0][1])
        for sc, label, d in curve:
            rs = [totals[sc][a] / ref[a] for a in apps]
            print("  %-22s geomean %.3fx   worst %.3fx" %
                  (label, gmean(rs), max(rs)))


if __name__ == "__main__":
    main()

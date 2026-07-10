#!/usr/bin/env python3
"""Analyze JigSaw congestion-experiment outputs.

Joins each scenario's per-event durations against the uncongested fat-tree
baseline (exp_load0) by (app, run, event) and reports per-event slowdowns:
overall median/p95/p99 per scenario, plus per-app medians for the loaded
scenarios. Also counts PFC pause events from the pfc logs as evidence that
congestion actually engaged the lossless machinery.

Usage: python3 experiments/analyze.py [--dir simulation/mix/jigsaw]
       [--scenarios load0,load30,load50,load70,load90,incast]
"""
import argparse
import os
import statistics
import sys


def read_events(path):
    """{(app, run, event): duration_ns}"""
    out = {}
    with open(path) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            p = line.split()
            out[(p[0], int(p[1]), int(p[2]))] = int(p[9])
    return out


def pfc_pauses(path):
    """count of PFC pause events (type 1 = pause) in the log, if present"""
    if not os.path.exists(path):
        return None
    n = 0
    with open(path) as f:
        for line in f:
            p = line.split()
            if len(p) >= 5 and p[4] == "1":
                n += 1
    return n


def pct(sorted_vals, q):
    if not sorted_vals:
        return float("nan")
    i = min(len(sorted_vals) - 1, int(q * (len(sorted_vals) - 1) + 0.5))
    return sorted_vals[i]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="simulation/mix/jigsaw")
    ap.add_argument("--scenarios",
                    default="load0,load30,load50,load70,load90,incast")
    args = ap.parse_args()

    scenarios = args.scenarios.split(",")
    if "load0" not in scenarios:
        sys.exit("need the load0 baseline in --scenarios")

    base = read_events(os.path.join(args.dir, "exp_load0_events.txt"))
    print("baseline: %d events, total %.3f ms" %
          (len(base), sum(base.values()) / 1e6))

    print("\nscenario, events, median_slowdown, p95, p99, total_time_ms, pfc_pauses")
    per_app = {}
    for sc in scenarios:
        path = os.path.join(args.dir, "exp_%s_events.txt" % sc)
        if not os.path.exists(path):
            print("%s, MISSING" % sc)
            continue
        ev = read_events(path)
        slow = []
        for k, d in ev.items():
            if k in base and base[k] > 0:
                slow.append(d / base[k])
                per_app.setdefault(sc, {}).setdefault(k[0], []).append(d / base[k])
        slow.sort()
        pauses = pfc_pauses(os.path.join(args.dir, "exp_%s_pfc.txt" % sc))
        print("%s, %d, %.3f, %.3f, %.3f, %.3f, %s" %
              (sc, len(ev),
               statistics.median(slow) if slow else float("nan"),
               pct(slow, 0.95), pct(slow, 0.99),
               sum(ev.values()) / 1e6,
               pauses if pauses is not None else "-"))

    print("\nper-app median slowdown:")
    apps = sorted({a for sc in per_app for a in per_app[sc]})
    header = ["app"] + [sc for sc in scenarios if sc in per_app]
    print(", ".join(header))
    for a in apps:
        row = [a]
        for sc in scenarios:
            if sc not in per_app:
                continue
            vals = per_app[sc].get(a, [])
            row.append("%.3f" % statistics.median(vals) if vals else "-")
        print(", ".join(row))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Analyze JigSaw congestion-experiment outputs.

Discovers exp_<scenario>_events.txt files, groups seeded scenarios into
families (load30_s1/s2/s3 -> load30), joins each run's per-event durations
against the uncongested baseline (exp_load0) by (app, run, event), and
reports per-family slowdown statistics: pooled median/p95/p99 over all
seeds, the across-seed spread of the medians/p99s, and PFC pause counts
(evidence the lossless machinery engaged). Also per-app pooled medians.

Usage: python3 experiments/analyze.py [--dir simulation/mix/jigsaw]
"""
import argparse
import glob
import os
import re
import statistics
import sys


def read_event_kinds(path):
    """{(app, run, event): kind} — kind: 0=BULK_H2D 1=BULK_D2H 2=BUNDLE"""
    out = {}
    with open(path) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            p = line.split()
            if len(p) < 11:
                continue  # truncated line (in-flight or killed run)
            out[(p[0], int(p[1]), int(p[2]))] = int(p[3])
    return out


KIND_NAMES = {0: "bulk_h2d", 1: "bulk_d2h", 2: "bundle"}


def read_events(path):
    """{(app, run, event): duration_ns}"""
    out = {}
    with open(path) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            p = line.split()
            if len(p) < 11:
                continue  # truncated line (in-flight or killed run)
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


def family_of(scenario):
    m = re.match(r"^(.*)_s\d+$", scenario)
    return m.group(1) if m else scenario


def family_sort_key(fam):
    m = re.match(r"^load(\d+)$", fam)
    return (0, int(m.group(1))) if m else (1, fam)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="simulation/mix/jigsaw")
    ap.add_argument("--prefix", default="",
                    help="scenario prefix (e.g. 'e2e_' for the "
                         "with-compute app sweep); baseline is "
                         "exp_<prefix>load0")
    ap.add_argument("--bg-end", type=float, default=None,
                    help="background end time (s); warn about events "
                         "ending after it (steady-state guard; use 2.9 "
                         "for the e2e_ sweep)")
    args = ap.parse_args()

    paths = sorted(glob.glob(os.path.join(args.dir, "exp_*_events.txt")))
    scenarios = [re.match(r"^exp_(.*)_events\.txt$", os.path.basename(p)).group(1)
                 for p in paths]
    # keep only this prefix's scenarios: other families (dct_*, e2e_*)
    # share (app, run, event) keys and would silently join the wrong
    # baseline
    scenarios = [sc for sc in scenarios
                 if sc.startswith(args.prefix) and
                 re.match(r"^(load|incast)", sc[len(args.prefix):])]
    baseline = args.prefix + "load0"
    if baseline not in scenarios:
        sys.exit("need the %s baseline (exp_%s_events.txt)" %
                 (baseline, baseline))

    base = read_events(os.path.join(args.dir, "exp_%s_events.txt" % baseline))
    kinds = read_event_kinds(os.path.join(args.dir, "exp_%s_events.txt" % baseline))
    print("baseline: %d events, total %.3f ms" %
          (len(base), sum(base.values()) / 1e6))

    families = {}
    for sc in scenarios:
        families.setdefault(family_of(sc), []).append(sc)

    print("\nfamily, seeds, pooled_median, pooled_p95, pooled_p99, "
          "median_range, p99_range, pfc_pauses")
    per_app = {}
    per_class = {}
    for fam in sorted(families, key=family_sort_key):
        pooled = []
        medians, p99s = [], []
        pauses_total = 0
        pauses_seen = False
        for sc in families[fam]:
            if args.bg_end is not None and fam != baseline:
                late = 0
                with open(os.path.join(args.dir,
                                       "exp_%s_events.txt" % sc)) as f:
                    for line in f:
                        if line.startswith("#") or not line.strip():
                            continue
                        if int(line.split()[8]) > args.bg_end * 1e9:
                            late += 1
                if late:
                    print("WARNING: %s: %d events end after the background "
                          "window (%.1f s) — tail contaminated with "
                          "uncongested samples" % (sc, late, args.bg_end))
            ev = read_events(os.path.join(args.dir, "exp_%s_events.txt" % sc))
            slow = sorted(ev[k] / base[k] for k in ev if k in base and base[k] > 0)
            if not slow:
                continue
            pooled += slow
            medians.append(statistics.median(slow))
            p99s.append(pct(slow, 0.99))
            for k in ev:
                if k in base and base[k] > 0:
                    per_app.setdefault(fam, {}).setdefault(k[0], []).append(
                        ev[k] / base[k])
                    per_class.setdefault(fam, {}).setdefault(
                        KIND_NAMES[kinds[k]], []).append(ev[k] / base[k])
            p = pfc_pauses(os.path.join(args.dir, "exp_%s_pfc.txt" % sc))
            if p is not None:
                pauses_total += p
                pauses_seen = True
        if not pooled:
            # scenario family doesn't join the load0 baseline (e.g. the
            # dct_* synthetic benchmark, which has its own baseline and
            # analyzer: analyze_dct.py)
            continue
        pooled.sort()
        print("%s, %d, %.3f, %.3f, %.3f, [%.3f-%.3f], [%.3f-%.3f], %s" %
              (fam, len(families[fam]),
               statistics.median(pooled), pct(pooled, 0.95), pct(pooled, 0.99),
               min(medians), max(medians), min(p99s), max(p99s),
               pauses_total if pauses_seen else "-"))

    print("\nper-class pooled slowdown (median / p95 / p99) — the two"
          " congestion mechanisms (bulk transfers: DCQCN/queueing of"
          " many-packet flows; bundles: 64 B MMIO round-trip latency):")
    print("family, " + ", ".join("%s(med/p95/p99)" % KIND_NAMES[k]
                                 for k in sorted(KIND_NAMES)))
    for fam in sorted(per_class, key=family_sort_key):
        row = [fam]
        for k in sorted(KIND_NAMES):
            vals = sorted(per_class[fam].get(KIND_NAMES[k], []))
            row.append("%.3f/%.3f/%.3f" % (statistics.median(vals),
                                           pct(vals, 0.95), pct(vals, 0.99))
                       if vals else "-")
        print(", ".join(row))

    print("\nper-app pooled median slowdown:")
    fams = sorted(per_app, key=family_sort_key)
    apps = sorted({a for f in per_app.values() for a in f})
    print(", ".join(["app"] + fams))
    for a in apps:
        row = [a]
        for f in fams:
            vals = per_app[f].get(a, [])
            row.append("%.3f" % statistics.median(vals) if vals else "-")
        print(", ".join(row))


if __name__ == "__main__":
    main()

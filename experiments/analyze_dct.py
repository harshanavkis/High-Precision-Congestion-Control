#!/usr/bin/env python3
"""Analyze the DCT (DMA Completion Time) benchmark outputs.

DCT slowdown follows the FCT-slowdown convention of the DCQCN/HPCC
lineage (and Homa's RPC-completion slowdown): each operation's completion
time under load divided by the completion time of the SAME operation
(rep, run, event) on the uncongested fabric (exp_dct_load0). Reported
per operation class (mmio ping, h2d/d2h x 4K..1M) and scenario family:
median, avg, p95, p99 — median+p99 are the figure; avg matches
ConWeave-style tables.

Also verifies the steady-state invariant: every measured operation must
END while the background is still running (loads: background covers
t=2.0..2.5 s; incast bursts until 2.8 s) — a battery that outlives its
background would silently mix uncongested samples into the tail.

Usage: python3 experiments/analyze_dct.py [--dir simulation/mix/jigsaw]
"""
import argparse
import glob
import os
import re
import statistics
import sys

SIZES = [4096, 16384, 65536, 262144, 1048576]
# background end per family prefix (longest prefix wins): the steady-state
# guard flags ops that end after their scenario's background stopped.
# dct_incast = periodic incast with gaps (bursts until 2.4 s);
# dct_incastsat = saturating storm (bursts until 2.8 s) — expected to trip
# the guard massively: the storm blacks out the wire, so the battery
# mostly completes after it; its per-op percentiles are NOT meaningful,
# only the blackout/stall characterization is.
BG_END_NS = {"dct_load": int(2.5e9),
             "dct_incast": int(2.8e9),
             "dct_incastsat": int(2.8e9)}


def class_of(kind, h2d, d2h):
    if kind == 2:
        return "mmio"
    if kind == 0:
        return "h2d_%dK" % (h2d // 1024)
    return "d2h_%dK" % (d2h // 1024)


CLASS_ORDER = (["mmio"] + ["h2d_%dK" % (s // 1024) for s in SIZES] +
               ["d2h_%dK" % (s // 1024) for s in SIZES])


def read_events(path):
    """{(rep, run, event): (class, dur_ns, end_ns)}"""
    out = {}
    with open(path) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            p = line.split()
            if len(p) < 11:
                # truncated final line (killed run) — skip, don't crash
                continue
            out[(p[0], int(p[1]), int(p[2]))] = (
                class_of(int(p[3]), int(p[4]), int(p[5])),
                int(p[9]), int(p[8]))
    return out


def base_lookup(base):
    """{(rep, event): dur_ns} from the baseline's run 0.

    The idle fabric is deterministic (per-class min == max across all
    reps and runs — verified), so joining by (rep, event) is exact and
    lets a scenario replay the battery MORE times than the baseline did
    (e.g. the 12-run periodic incast for denser tail sampling)."""
    return {(k[0], k[2]): v[1] for k, v in base.items() if k[1] == 0}


def pfc_pauses(path):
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
    m = re.match(r"^dct_load(\d+)$", fam)
    return (0, int(m.group(1))) if m else (1, fam)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="simulation/mix/jigsaw")
    args = ap.parse_args()

    paths = sorted(glob.glob(os.path.join(args.dir, "exp_dct_*_events.txt")))
    scenarios = [re.match(r"^exp_(.*)_events\.txt$", os.path.basename(p)).group(1)
                 for p in paths]
    if "dct_load0" not in scenarios:
        sys.exit("need the dct_load0 baseline (exp_dct_load0_events.txt)")

    base = read_events(os.path.join(args.dir, "exp_dct_load0_events.txt"))
    print("baseline: %d ops, total %.3f ms" %
          (len(base), sum(v[1] for v in base.values()) / 1e6))
    print("baseline DCT per class (us):")
    for c in CLASS_ORDER:
        durs = sorted(v[1] for v in base.values() if v[0] == c)
        if durs:
            print("  %-9s median %8.1f" % (c, statistics.median(durs) / 1e3))

    families = {}
    for sc in scenarios:
        if sc != "dct_load0":
            families.setdefault(family_of(sc), []).append(sc)

    base0 = base_lookup(base)
    per_class = {}   # {family: {class: [slowdowns]}}
    pooled = {}      # {family: [slowdowns]}
    pauses = {}
    for fam in sorted(families, key=family_sort_key):
        pauses[fam] = 0
        for sc in families[fam]:
            ev = read_events(os.path.join(args.dir, "exp_%s_events.txt" % sc))
            bg_end = next((v for k, v in sorted(BG_END_NS.items(),
                                                key=lambda kv: -len(kv[0]))
                           if fam.startswith(k)), None)
            late = sum(1 for v in ev.values() if bg_end and v[2] > bg_end)
            if late:
                print("WARNING: %s: %d ops end after the background window "
                      "(%.1f s) — tail is contaminated with uncongested "
                      "samples" % (sc, late, bg_end / 1e9))
            for k, (cls, dur, _) in ev.items():
                b = base0.get((k[0], k[2]), 0)
                if b > 0:
                    s = dur / b
                    per_class.setdefault(fam, {}).setdefault(cls, []).append(s)
                    pooled.setdefault(fam, []).append(s)
            p = pfc_pauses(os.path.join(args.dir, "exp_%s_pfc.txt" % sc))
            if p is not None:
                pauses[fam] += p

    print("\nDCT slowdown per class (median / avg / p95 / p99):")
    fams = sorted(per_class, key=family_sort_key)
    print(", ".join(["class"] + fams))
    for c in CLASS_ORDER:
        row = [c]
        for fam in fams:
            vals = sorted(per_class[fam].get(c, []))
            row.append("%.2f/%.2f/%.1f/%.1f" %
                       (statistics.median(vals), statistics.mean(vals),
                        pct(vals, 0.95), pct(vals, 0.99)) if vals else "-")
        print(", ".join(row))

    print("\npooled (all classes): family, n, median, p95, p99, pfc_pauses")
    for fam in fams:
        vals = sorted(pooled[fam])
        print("%s, %d, %.3f, %.2f, %.2f, %d" %
              (fam, len(vals), statistics.median(vals),
               pct(vals, 0.95), pct(vals, 0.99), pauses[fam]))


if __name__ == "__main__":
    main()

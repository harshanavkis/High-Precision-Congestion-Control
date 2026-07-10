#!/usr/bin/env python3
"""Plot the JigSaw congestion-experiment figure (two panels).

(a) per-event slowdown (median/p95/p99) vs. background load — statistics
    are computed per seed and drawn as the across-seed mean with min-max
    error bars;
(b) CDF of per-event slowdowns (pooled over seeds) for selected scenario
    families, incl. the PFC incast.

Style follows jigsaw-overall/plot_benchmarks.py (fonts, line/marker
conventions, dual png+pdf output).

Usage: python3 experiments/plot_experiments.py [--dir simulation/mix/jigsaw]
       [--loads 0,30,50,70,90] [--cdf load30,load90,incast]
       [--out experiments/fig_congestion]
"""
import argparse
import glob
import os
import re
import statistics
import sys

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze import read_events, pct, family_of

# ===== FONT AND STYLE SETTINGS (as in jigsaw-overall/plot_benchmarks.py) =====
FONT_SIZE = 10
PERFORMANCE_FONT_SIZES = {
    'label': 20,
    'tick': 18,
    'legend': 14,
    'annotation': 18,
}
PANEL_FIGURE_SIZE = (10, 5)

plt.rcParams['mathtext.fontset'] = 'cm'
plt.rcParams['font.size'] = FONT_SIZE


def family_members(directory, family):
    """scenario names belonging to a family (seeded or not)"""
    out = []
    for p in glob.glob(os.path.join(directory, "exp_*_events.txt")):
        sc = re.match(r"^exp_(.*)_events\.txt$",
                      os.path.basename(p)).group(1)
        if family_of(sc) == family:
            out.append(sc)
    return sorted(out)


def slowdowns(base, ev):
    return sorted(ev[k] / base[k] for k in ev if k in base and base[k] > 0)


def per_seed_slowdowns(directory, base, family):
    """[sorted slowdown list per seed/member]"""
    out = []
    for sc in family_members(directory, family):
        ev = read_events(os.path.join(directory, "exp_%s_events.txt" % sc))
        out.append(slowdowns(base, ev))
    if not out:
        sys.exit("no scenarios found for family %s" % family)
    return out


def style_axis(ax, fs):
    ax.tick_params(axis='both', labelsize=fs['tick'])
    ax.grid(True, which='both', linestyle=':', linewidth=0.8, alpha=0.6)


def plot_load_sweep(ax, directory, base, loads, fs):
    series = [
        ('median', lambda s: statistics.median(s), 'tab:blue', 'o'),
        ('p95',    lambda s: pct(s, 0.95),         'tab:orange', 's'),
        ('p99',    lambda s: pct(s, 0.99),         'tab:red', '^'),
    ]
    per_load = {l: per_seed_slowdowns(directory, base, 'load%d' % l)
                for l in loads}
    for name, f, color, marker in series:
        means, lo, hi = [], [], []
        for l in loads:
            vals = [f(s) for s in per_load[l]]
            m = statistics.mean(vals)
            means.append(m)
            lo.append(m - min(vals))
            hi.append(max(vals) - m)
        ax.errorbar(range(len(loads)), means, yerr=[lo, hi], label=name,
                    color=color, linestyle='-', marker=marker, markersize=12,
                    linewidth=2, markeredgecolor='k', alpha=0.9,
                    capsize=5, capthick=2)
    ax.set_xticks(range(len(loads)))
    ax.set_xticklabels(['%d%%' % l for l in loads])
    ax.set_xlabel('Background load', fontsize=fs['label'])
    ax.set_ylabel('Event slowdown', fontsize=fs['label'])
    ax.set_yscale('log')
    style_axis(ax, fs)
    ax.legend(loc='upper left', frameon=True, fontsize=fs['legend'])


def plot_cdf(ax, directory, base, families, fs):
    colors = {'load30': 'tab:blue', 'load50': 'tab:cyan',
              'load70': 'tab:orange', 'load90': 'tab:purple',
              'incast': 'tab:red'}
    labels = {'incast': 'incast (PFC)'}
    for fam in families:
        pooled = sorted(sum(per_seed_slowdowns(directory, base, fam), []))
        y = np.arange(1, len(pooled) + 1) / len(pooled)
        ax.plot(pooled, y,
                label=labels.get(fam, fam.replace('load', 'load ') + '%'),
                color=colors.get(fam, 'gray'), linewidth=2, alpha=0.9)
    ax.set_xscale('log')
    ax.set_xlabel('Event slowdown', fontsize=fs['label'])
    ax.set_ylabel('CDF', fontsize=fs['label'])
    ax.set_ylim(0, 1.02)
    style_axis(ax, fs)
    ax.legend(loc='lower right', frameon=True, fontsize=fs['legend'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="simulation/mix/jigsaw")
    ap.add_argument("--loads", default="0,30,50,70,90")
    ap.add_argument("--cdf", default="load30,load90,incast")
    ap.add_argument("--out", default="experiments/fig_congestion")
    args = ap.parse_args()

    loads = [int(l) for l in args.loads.split(",")]
    base = read_events(os.path.join(args.dir, "exp_load0_events.txt"))

    fs = PERFORMANCE_FONT_SIZES
    fig, (ax_a, ax_b) = plt.subplots(
        1, 2, figsize=(2 * PANEL_FIGURE_SIZE[0], PANEL_FIGURE_SIZE[1]))

    plot_load_sweep(ax_a, args.dir, base, loads, fs)
    plot_cdf(ax_b, args.dir, base, args.cdf.split(","), fs)

    ax_a.set_title('(a) Slowdown vs. background load', fontsize=fs['annotation'])
    ax_b.set_title('(b) Slowdown distribution', fontsize=fs['annotation'])

    plt.tight_layout()
    plt.savefig(args.out + ".png", dpi=300, bbox_inches='tight')
    plt.savefig(args.out + ".pdf", bbox_inches='tight')
    print("wrote %s.{png,pdf}" % args.out)


if __name__ == "__main__":
    main()

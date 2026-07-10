#!/usr/bin/env python3
"""Plot the JigSaw congestion-experiment figure (two panels).

(a) per-event slowdown (median/p95/p99) vs. background load
(b) CDF of per-event slowdowns for selected scenarios, incl. incast

Style follows jigsaw-overall/plot_benchmarks.py (fonts, line/marker
conventions, dual png+pdf output).

Usage: python3 experiments/plot_experiments.py [--dir simulation/mix/jigsaw]
       [--loads 0,30,50,70,90] [--cdf load30,load90,incast]
       [--out experiments/fig_congestion]
"""
import argparse
import os
import statistics
import sys

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze import read_events, pct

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


def slowdowns(base, ev):
    return sorted(ev[k] / base[k] for k in ev if k in base and base[k] > 0)


def style_axis(ax, fs):
    ax.tick_params(axis='both', labelsize=fs['tick'])
    ax.grid(True, which='both', linestyle=':', linewidth=0.8, alpha=0.6)


def plot_load_sweep(ax, base, loads, data, fs):
    series = [
        ('median', lambda s: statistics.median(s), 'tab:blue', 'o', '-'),
        ('p95',    lambda s: pct(s, 0.95),         'tab:orange', 's', '-'),
        ('p99',    lambda s: pct(s, 0.99),         'tab:red', '^', '-'),
    ]
    for name, f, color, marker, ls in series:
        ys = [f(slowdowns(base, data['load%d' % l])) for l in loads]
        ax.plot(range(len(loads)), ys, label=name,
                color=color, linestyle=ls, marker=marker, markersize=12,
                linewidth=2, markeredgecolor='k', alpha=0.9)
    ax.set_xticks(range(len(loads)))
    ax.set_xticklabels(['%d%%' % l for l in loads])
    ax.set_xlabel('Background load', fontsize=fs['label'])
    ax.set_ylabel('Event slowdown', fontsize=fs['label'])
    ax.set_yscale('log')
    style_axis(ax, fs)
    ax.legend(loc='upper left', frameon=True, fontsize=fs['legend'])


def plot_cdf(ax, base, scenarios, data, fs):
    colors = {'load30': 'tab:blue', 'load50': 'tab:cyan',
              'load70': 'tab:orange', 'load90': 'tab:purple',
              'incast': 'tab:red'}
    labels = {'incast': 'incast (PFC)'}
    for sc in scenarios:
        s = slowdowns(base, data[sc])
        y = np.arange(1, len(s) + 1) / len(s)
        ax.plot(s, y, label=labels.get(sc, sc.replace('load', 'load ') + '%'),
                color=colors.get(sc, 'gray'), linewidth=2, alpha=0.9)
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
    cdf_scenarios = args.cdf.split(",")
    needed = set('load%d' % l for l in loads) | set(cdf_scenarios) | {'load0'}
    data = {sc: read_events(os.path.join(args.dir, "exp_%s_events.txt" % sc))
            for sc in needed}
    base = data['load0']

    fs = PERFORMANCE_FONT_SIZES
    fig, (ax_a, ax_b) = plt.subplots(
        1, 2, figsize=(2 * PANEL_FIGURE_SIZE[0], PANEL_FIGURE_SIZE[1]))

    plot_load_sweep(ax_a, base, loads, data, fs)
    plot_cdf(ax_b, base, cdf_scenarios, data, fs)

    ax_a.set_title('(a) Slowdown vs. background load', fontsize=fs['annotation'])
    ax_b.set_title('(b) Slowdown distribution', fontsize=fs['annotation'])

    plt.tight_layout()
    plt.savefig(args.out + ".png", dpi=300, bbox_inches='tight')
    plt.savefig(args.out + ".pdf", bbox_inches='tight')
    print("wrote %s.{png,pdf}" % args.out)


if __name__ == "__main__":
    main()

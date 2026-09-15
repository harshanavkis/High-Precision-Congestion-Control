#!/usr/bin/env python3
"""Plot the DCT (DMA Completion Time) congestion figure — three panels.

(a) H2D DCT slowdown vs. operation size (mmio ping at the 64 B position),
(b) D2H DCT slowdown vs. size,
(c) pooled DCT slowdown CDF: worst realistic load vs. the PFC incast.

Panels (a)/(b) follow the FCT-slowdown convention of the DCQCN/HPCC
lineage (median solid, p99 dashed, one color per background load, log-log);
DCT is the RPC-style analog: setup MMIO writes -> payload -> trigger ->
status polls, timed first write to completing poll response.

Usage: python3 experiments/plot_dct.py [--dir simulation/mix/jigsaw]
       [--out experiments/fig_dct]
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
from analyze_dct import (SIZES, class_of, read_events, base_lookup, pct,
                         family_of, family_sort_key)

FONT_SIZE = 10
FS = {
    'label': 19,
    'tick': 16,
    'legend': 14,
    'annotation': 14,
}
FIGURE_SIZE = (21.0, 2.4)

LOAD_COLORS = {30: 'tab:blue', 50: 'tab:green', 70: 'tab:orange',
               90: 'tab:red'}

plt.rcParams['mathtext.fontset'] = 'cm'
plt.rcParams['font.size'] = FONT_SIZE

MMIO_X = 64  # plot position (bytes) of the no-payload mmio ping


def family_members(directory, family):
    out = []
    for p in glob.glob(os.path.join(directory, "exp_dct_*_events.txt")):
        sc = re.match(r"^exp_(.*)_events\.txt$", os.path.basename(p)).group(1)
        if sc != "dct_load0" and family_of(sc) == family:
            out.append(sc)
    return sorted(out)


def class_slowdowns(directory, base, family):
    """{class: sorted slowdowns pooled over the family's seeds}"""
    base0 = base_lookup(base)
    out = {}
    for sc in family_members(directory, family):
        ev = read_events(os.path.join(directory, "exp_%s_events.txt" % sc))
        for k, (cls, dur, _) in ev.items():
            b = base0.get((k[0], k[2]), 0)
            if b > 0:
                out.setdefault(cls, []).append(dur / b)
    return {c: sorted(v) for c, v in out.items()}


def plot_direction(ax, per_load, loads, prefix, with_mmio, title):
    # categorical size buckets (FCT-slowdown figures bucket by size; the
    # 4K..1M grid is log-uniform anyway and a raw log axis would leave a
    # dead span between the 64 B mmio ping and 4K)
    classes = ((['mmio'] if with_mmio else []) +
               ['%s_%dK' % (prefix, s // 1024) for s in SIZES])
    labels = ((['mmio'] if with_mmio else []) +
              ['%dK' % (s // 1024) if s < 1048576 else '1M' for s in SIZES])
    xs = range(len(classes))
    top = 1.0
    for l in loads:
        cls_slow = per_load[l]
        for stat, f, ls, mk in [('median', statistics.median, '-', 'o'),
                                ('p99', lambda v: pct(v, 0.99), '--', '^')]:
            ys = [f(cls_slow[c]) for c in classes]
            top = max(top, max(ys))
            ax.plot(xs, ys, label='%d%% %s' % (l, stat),
                    color=LOAD_COLORS[l], linestyle=ls, marker=mk,
                    markersize=9, linewidth=2, markeredgecolor='k',
                    alpha=0.9)
    ax.axhline(1.0, color='gray', linewidth=1, zorder=0)
    ax.set_yscale('log')
    ax.set_ylim(top=top * 3.5)
    ax.set_xticks(list(xs))
    ax.set_xticklabels(labels, fontsize=FS['tick'])
    ax.minorticks_off()
    ax.tick_params(axis='y', labelsize=FS['tick'])
    ax.set_xlabel('Operation size', fontsize=FS['label'])
    ax.set_ylabel('DCT slowdown', fontsize=FS['label'])
    ax.grid(True, which='major', linestyle=':', linewidth=0.8, alpha=0.6)
    ax.set_axisbelow(True)
    ax.set_title(title, fontsize=FS['label'])


SIZE_COLORS = {4096: 'tab:blue', 16384: 'tab:green', 65536: 'tab:orange',
               262144: 'tab:red', 1048576: 'tab:purple'}


def plot_cdf(ax, directory, base, title):
    """Full per-class split of the periodic-incast CDF: one curve per
    operation class — mmio black; color = size, solid = H2D,
    dashed = D2H."""
    cls_slow = class_slowdowns(directory, base, 'dct_incast')

    def curve(cls, color, ls, label, lw=2):
        vals = cls_slow.get(cls, [])
        if not vals:
            return
        y = np.arange(1, len(vals) + 1) / len(vals)
        ax.plot(vals, y, label=label, color=color, linestyle=ls,
                linewidth=lw, alpha=0.9)

    curve('mmio', 'black', '-', 'mmio', lw=2.5)
    for s in SIZES:
        lbl = '%dK' % (s // 1024) if s < 1048576 else '1M'
        curve('h2d_%dK' % (s // 1024), SIZE_COLORS[s], '-', 'h2d %s' % lbl)
        curve('d2h_%dK' % (s // 1024), SIZE_COLORS[s], '--', 'd2h %s' % lbl)

    ax.set_xscale('log')
    ax.set_xlabel('DCT slowdown', fontsize=FS['label'])
    ax.set_ylabel('CDF', fontsize=FS['label'])
    ax.set_ylim(0, 1.02)
    ax.tick_params(axis='both', labelsize=FS['tick'])
    ax.grid(True, which='both', linestyle=':', linewidth=0.8, alpha=0.6)
    ax.set_axisbelow(True)
    ax.legend(loc='lower right', frameon=True, fontsize=FS['legend'] - 3,
              ncol=2, columnspacing=0.8, handlelength=1.6,
              labelspacing=0.25)
    ax.set_title(title, fontsize=FS['label'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="simulation/mix/jigsaw")
    ap.add_argument("--loads", default="30,50,70,90")
    ap.add_argument("--out", default="experiments/fig_dct")
    args = ap.parse_args()

    loads = [int(l) for l in args.loads.split(",")]
    base = read_events(os.path.join(args.dir, "exp_dct_load0_events.txt"))

    per_load = {l: class_slowdowns(args.dir, base, 'dct_load%d' % l)
                for l in loads}

    fig, (ax_a, ax_b, ax_c) = plt.subplots(
        1, 3, figsize=FIGURE_SIZE,
        gridspec_kw={'width_ratios': [1.2, 1, 1], 'wspace': 0.22})
    plot_direction(ax_a, per_load, loads, 'h2d', True,
                   '(a) H2D slowdown under constant load')
    plot_direction(ax_b, per_load, loads, 'd2h', False,
                   '(b) D2H slowdown under constant load')
    # one shared legend: colors = loads, linestyle + marker = stat
    handles = [plt.Line2D([], [], color=LOAD_COLORS[l], linewidth=2,
                          label='%d%% load' % l) for l in loads]
    handles += [plt.Line2D([], [], color='gray', linestyle='-', linewidth=2,
                           marker='o', markeredgecolor='k', label='median'),
                plt.Line2D([], [], color='gray', linestyle='--', linewidth=2,
                           marker='^', markeredgecolor='k', label='p99')]
    ax_a.legend(handles=handles, loc='upper left', frameon=True,
                fontsize=FS['legend'] - 3, ncol=3, columnspacing=0.6,
                handlelength=1.1, borderaxespad=0.2, labelspacing=0.2,
                handletextpad=0.4)
    plot_cdf(ax_c, args.dir, base, '(c) DCT slowdown under periodic incast')
    plt.savefig(args.out + ".png", dpi=300, bbox_inches='tight')
    plt.savefig(args.out + ".pdf", bbox_inches='tight')
    print("wrote %s.{png,pdf}" % args.out)


if __name__ == "__main__":
    main()

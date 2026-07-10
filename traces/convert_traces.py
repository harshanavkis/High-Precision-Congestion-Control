#!/usr/bin/env python3
"""Convert the JigSaw Vortex trace set (traces.hpp from
Coyote/examples/jigsaw_host_controller/sw_no_vm) into the simulator's trace
format, or generate a synthetic bulk sweep (for calibration against the
testbed microbenchmarks).

Output format (read by JigsawParseTraceFile in jigsaw-replay.cc):

    <n_apps>
    <app_name> <n_events>
    <kind> <h2d> <d2h> <cycles>       # kind: 0=BULK_H2D 1=BULK_D2H 2=BUNDLE
    ...

Sizes are clamped and 64B-rounded exactly like clamp_dma() in the sw_no_vm
harness, so the simulated events match what the testbed actually transfers.

Usage:
    ./convert_traces.py traces path/to/traces.hpp -o jigsaw_traces.txt [--app bfs ...]
    ./convert_traces.py sweep -o jigsaw_sweep.txt [--min 4096] [--max 1048576]
        [--iters 10] [--dir both|h2d|d2h]
"""
import argparse
import re
import sys

MIN_DMA_BYTES = 64
# payload region: 16 MiB ivshmem minus the 4 KiB control page
DMA_CAPACITY = (16 << 20) - (1 << 12)


def clamp_dma(raw, cap=DMA_CAPACITY):
    sz = min(raw, cap)
    if sz != 0:
        sz = (sz + MIN_DMA_BYTES - 1) & ~(MIN_DMA_BYTES - 1)
        if sz > cap:
            sz = cap & ~(MIN_DMA_BYTES - 1)
    return sz


def parse_traces_hpp(path):
    """Returns list of (app_name, [(kind, h2d, d2h, cycles), ...])."""
    text = open(path).read()

    arrays = {}
    for m in re.finditer(
            r"static const struct trace_event (tr_\w+)\[\]\s*=\s*\{(.*?)\};",
            text, re.S):
        name, body = m.group(1), m.group(2)
        events = []
        for e in re.finditer(
                r"\{\s*(\d+)\s*,\s*(\d+)ULL\s*,\s*(\d+)ULL\s*,\s*(\d+)ULL\s*,\s*(-?\d+)\s*\}",
                body):
            kind, h2d, d2h, cycles = (int(e.group(1)), int(e.group(2)),
                                      int(e.group(3)), int(e.group(4)))
            events.append((kind, h2d, d2h, cycles))
        arrays[name] = events

    apps = []
    for m in re.finditer(r'\{\s*"(\w+)"\s*,\s*(tr_\w+)\s*,', text):
        app, arr = m.group(1), m.group(2)
        if arr not in arrays:
            sys.exit("app %s references unknown array %s" % (app, arr))
        apps.append((app, arrays[arr]))
    if not apps:
        sys.exit("no trace apps found in %s" % path)
    return apps


def write_output(path, apps):
    with open(path, "w") as f:
        f.write("%d\n" % len(apps))
        for name, events in apps:
            f.write("%s %d\n" % (name, len(events)))
            for kind, h2d, d2h, cycles in events:
                f.write("%d %d %d %d\n" %
                        (kind, clamp_dma(h2d), clamp_dma(d2h), cycles))
    total = sum(len(e) for _, e in apps)
    print("wrote %s: %d apps, %d events" % (path, len(apps), total))


def cmd_traces(args):
    apps = parse_traces_hpp(args.traces_hpp)
    if args.app:
        keep = set(args.app)
        apps = [a for a in apps if a[0] in keep]
        missing = keep - set(a[0] for a in apps)
        if missing:
            sys.exit("unknown apps: %s" % ", ".join(sorted(missing)))
    write_output(args.output, apps)


def cmd_sweep(args):
    events_h2d, events_d2h = [], []
    size = args.min
    while size <= args.max:
        for _ in range(args.iters):
            events_h2d.append((0, clamp_dma(size), 0, 0))
            events_d2h.append((1, 0, clamp_dma(size), 0))
        size *= 2
    apps = []
    if args.dir in ("both", "d2h"):
        apps.append(("sweep_d2h", events_d2h))
    if args.dir in ("both", "h2d"):
        apps.append(("sweep_h2d", events_h2d))
    write_output(args.output, apps)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("traces", help="convert traces.hpp")
    t.add_argument("traces_hpp")
    t.add_argument("-o", "--output", required=True)
    t.add_argument("--app", action="append",
                   help="only include this app (repeatable)")
    t.set_defaults(func=cmd_traces)

    s = sub.add_parser("sweep", help="generate a bulk size sweep")
    s.add_argument("-o", "--output", required=True)
    s.add_argument("--min", type=int, default=4096)
    s.add_argument("--max", type=int, default=1 << 20)
    s.add_argument("--iters", type=int, default=10)
    s.add_argument("--dir", choices=["both", "h2d", "d2h"], default="both")
    s.set_defaults(func=cmd_sweep)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

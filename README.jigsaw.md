# JigSaw congestion simulation — running log

This repo is a clone of the DCQCN authors' ns-3 simulator as released with
HPCC (alibaba-edu/High-Precision-Congestion-Control), extended to replay
JigSaw's dependent device-interaction traffic (MMIO writes, payload
transfers, blocking status polls) under PFC/DCQCN congestion. Motivation:
our FPGA RoCE stack lacks correct PFC support, so congestion behavior is
evaluated here instead; see `NS3_SIM_PLAN.md` in the parent directory for
the full methodology.

Everything JigSaw-specific is an auditable diff on top of the unmodified
upstream history (`git log --author` or diff against upstream master).

## Status log (newest first)

### 1 — Pinned build environment
- `shell.nix` pins gcc 5.5 + python 2.7 from nixpkgs 19.03 (the simulator
  is ns-3.17-based; upstream README requires gcc ≤ 5).
- Vanilla build verified:
  ```
  nix-shell
  cd simulation
  python2 ./waf configure
  python2 ./waf build -j16
  ```
  builds `build/scratch/third` (the stock flow-driven main) successfully.

## Roadmap

1. **[done] Build environment** — pinned toolchain, vanilla build verified.
2. **Receiver-side delivery hook in RdmaHw** — the stock simulator only
   reports flow completion at the *sender*; a request-response application
   needs to know when a message has fully arrived at the *receiver*.
3. **JigSaw replay application pair** — client (host) and server (device)
   apps that replay trace events with real dependencies: pipelined 64 B
   control writes → payload transfer → blocking status-poll RTTs. All
   endpoint-local costs (staging copies, device DMA, compute cycles, poll
   gap, per-message processing) are configurable parameters **defaulting
   to 0** — they get filled in from testbed measurements later.
4. **Trace input + topologies** — converter from the Vortex trace set
   (`traces.hpp`) to a simulator input file; calibration topology (2 hosts,
   1 switch) and fat-tree configs; background traffic via the stock
   `traffic_gen/` CDFs.
5. **Calibration run** — reproduce the uncongested testbed baseline before
   any congestion experiments.

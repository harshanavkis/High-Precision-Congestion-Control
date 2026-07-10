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

### 4 — Trace input, calibration topology, first end-to-end run
- `traces/convert_traces.py` converts the Vortex trace set (`traces.hpp`
  from `jigsaw_host_controller/sw_no_vm`) into the simulator's input format
  (`traces` subcommand; 20 apps / 384 events → committed as
  `simulation/mix/jigsaw/trace_vortex.txt`) and generates synthetic bulk
  sweeps for calibration (`sweep` subcommand). Sizes are clamped/64B-rounded
  exactly like the testbed harness (`clamp_dma`).
- Calibration setup: `mix/jigsaw/topo_2n1s.txt` (2 servers, 1 switch, 100G,
  1 µs links), `mix/jigsaw/config_calib.txt` (DCQCN, no background flows),
  `mix/jigsaw/trace_smoke.txt` (6 mixed events).
- First end-to-end run works:
  ```
  nix-shell
  cd simulation
  python2 ./waf --run 'scratch/jigsaw mix/jigsaw/config_calib.txt'
  cat mix/jigsaw/calib_events.txt
  ```
  Sanity (all local costs 0, pure network): 4 KiB H2D ≈ 12.5 µs
  (≈3 dependency RTTs at maxRtt 4.16 µs), 1 MiB H2D ≈ 99 µs (≈84 µs
  line-rate serialization + RTTs), 1 MiB D2H ≈ 95 µs with 22 polls
  overlapping the payload — matches the intended model.

### 3 — Replay applications + jigsaw main
- `src/applications/model/jigsaw-replay.{h,cc}`: `JigsawHostApp` /
  `JigsawDeviceApp` replay trace events with real dependencies (setup
  writes + trigger as one in-order flow; strictly serialized 64 B status
  polls; D2H payload pushed before any done response). All endpoint-local
  costs are attributes **defaulting to 0** (host/dev staging copies, DMA
  per-byte/fixed, compute per cycle, MMIO processing, poll gap).
- Same-QP ordering of the real system is reproduced by posting dependent
  flows only after the predecessor's ACK (payload → trigger → first poll;
  D2H payload → done response): one conservative extra RTT per dependency,
  identical across compared configurations.
- `scratch/jigsaw.cc` = stock `third.cc` + `JIGSAW_*` config keys + app
  installation; topology/CC/PFC/background-traffic machinery untouched.

### 2 — Receiver-side delivery hook
- `RdmaHw` gains an optional callback (sip, sport, dport, pg, in-order
  bytes delivered), fired when the delivery frontier advances; plumbed
  through `RdmaDriver`. The stock simulator only reports completion at the
  sender, which is insufficient for request-response traffic.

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
2. **[done] Receiver-side delivery hook in RdmaHw.**
3. **[done] JigSaw replay application pair** — all local costs default 0.
4. **[done] Trace input + calibration topology + smoke run.**
5. **Calibration against the testbed** — fill the `JIGSAW_*_NS_*` cost
   parameters from the C.1 measurements, tune link/NIC delays until the
   uncongested sweep matches measured Figs. 1a/1b, then freeze.
6. **Congestion experiments** — fat-tree topologies (2-/3-tier), background
   load from `traffic_gen/` CDFs at 30/50/70/90 %, incast and PFC
   pause-storm scenarios; JigSaw-hw vs. sw-forwarder cost parameterizations.

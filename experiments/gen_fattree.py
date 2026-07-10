#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Generate a k=4 fat-tree topology file for the simulator.

16 hosts (nodes 0-15), 20 switches (16-35): per pod p in 0..3, edge
switches 16+2p / 17+2p and aggregation 24+2p / 25+2p; cores 32-35. All
links 100Gbps / 1us / no loss. 1:1 oversubscription.

JigSaw placement used by the experiment configs: host = node 0 (pod 0),
device = node 15 (pod 3) -> the traffic crosses edge-agg-core-agg-edge,
i.e., a full 3-tier (cross-rack, cross-pod) path.

Usage: python gen_fattree.py > ../simulation/mix/jigsaw/topo_fat_k4.txt
"""

K = 4
NHOST = 16

links = []
for p in range(4):
    e0, e1 = 16 + 2 * p, 17 + 2 * p
    a0, a1 = 24 + 2 * p, 25 + 2 * p
    h = 4 * p
    links += [(h, e0), (h + 1, e0), (h + 2, e1), (h + 3, e1)]
    links += [(e0, a0), (e0, a1), (e1, a0), (e1, a1)]
    links += [(a0, 32), (a0, 33), (a1, 34), (a1, 35)]

switches = list(range(16, 36))
print("%d %d %d" % (NHOST + len(switches), len(switches), len(links)))
print(" ".join(str(s) for s in switches))
for a, b in links:
    print("%d %d 100Gbps 1000ns 0.000000" % (a, b))

#!/usr/bin/env bash
# JigSaw congestion experiments — fat-tree load sweep + incast (PFC pressure).
#
# Run inside nix-shell (needs python2 for waf/traffic_gen):
#   nix-shell --run "experiments/run_experiments.sh [loads...]"
#
# Scenarios (JigSaw host = node 0, device = node 15, cross-pod 3-tier path;
# background traffic never touches the JigSaw nodes):
#   load0                 uncongested fat-tree baseline
#   load30/50/70/90       WebSearch CDF background at that % of link capacity
#   incast                8-to-1 periodic incast into the device's ToR
#
# Outputs per scenario: mix/jigsaw/exp_<scenario>_events.txt (+ fct/pfc logs).
# Analyze with: python3 experiments/analyze.py
set -e
cd "$(dirname "$0")/.."
SIM=simulation
MIX=$SIM/mix/jigsaw
LOADS="${@:-30 50 70 90}"

# --- topology (generated, idempotent) ---
python2 experiments/gen_fattree.py > $MIX/topo_fat_k4.txt

# --- background flow files ---
gen_bg () { # $1 = load percent
	python2 traffic_gen/traffic_gen.py -c traffic_gen/WebSearch_distribution.txt \
		-n 16 -b 100G -l 0.$1 -t 0.2 -o $MIX/bg_load$1_raw.txt
	# exclude flows touching the JigSaw nodes (0 and 15)
	python2 - $MIX/bg_load$1_raw.txt $MIX/bg_load$1.txt <<'EOF'
import sys
lines = open(sys.argv[1]).read().splitlines()
kept = [l for l in lines[1:] if l.split()[0] not in ("0","15") and l.split()[1] not in ("0","15")]
open(sys.argv[2], "w").write("%d\n%s\n" % (len(kept), "\n".join(kept)))
print("%s: kept %d/%d flows" % (sys.argv[2], len(kept), len(lines)-1))
EOF
	rm -f $MIX/bg_load$1_raw.txt
}

# 12 senders x 4 MiB = 48 MiB aggregate per burst > the 32 MB shared switch
# buffer, so PFC pause propagation genuinely engages (8 x 1 MiB stays under
# the dynamic thresholds and only exercises ECN/DCQCN)
python2 experiments/gen_incast.py -m 12 -s 4194304 -p 0.004 -t 2.0 -d 0.4 \
	--target 14 -o $MIX/bg_incast.txt

# --- config generation ---
write_config () { # $1 = scenario name, $2 = flow file
	sed -e "s|TOPOLOGY_FILE .*|TOPOLOGY_FILE mix/jigsaw/topo_fat_k4.txt|" \
	    -e "s|FLOW_FILE .*|FLOW_FILE $2|" \
	    -e "s|TRACE_OUTPUT_FILE .*|TRACE_OUTPUT_FILE mix/jigsaw/exp_$1_mix.tr|" \
	    -e "s|FCT_OUTPUT_FILE .*|FCT_OUTPUT_FILE mix/jigsaw/exp_$1_fct.txt|" \
	    -e "s|PFC_OUTPUT_FILE .*|PFC_OUTPUT_FILE mix/jigsaw/exp_$1_pfc.txt|" \
	    -e "s|QLEN_MON_FILE .*|QLEN_MON_FILE mix/jigsaw/exp_$1_qlen.txt|" \
	    -e "s|JIGSAW_TRACE_FILE .*|JIGSAW_TRACE_FILE mix/jigsaw/trace_vortex.txt|" \
	    -e "s|JIGSAW_OUTPUT_FILE .*|JIGSAW_OUTPUT_FILE mix/jigsaw/exp_$1_events.txt|" \
	    -e "s|JIGSAW_HOST_NODE .*|JIGSAW_HOST_NODE 0|" \
	    -e "s|JIGSAW_DEVICE_NODE .*|JIGSAW_DEVICE_NODE 15|" \
	    -e "s|JIGSAW_RUNS .*|JIGSAW_RUNS 3|" \
	    -e "s|JIGSAW_START_S .*|JIGSAW_START_S 2.01|" \
	    -e "s|SIMULATOR_STOP_TIME .*|SIMULATOR_STOP_TIME 4.00|" \
	    $MIX/config_calib.txt > $MIX/config_exp_$1.txt
}

run_one () { # $1 = scenario name
	echo "=== scenario $1 ==="
	(cd $SIM && python2 ./waf --run "scratch/jigsaw mix/jigsaw/config_exp_$1.txt" 2>&1 | tail -2)
}

# baseline: no background
write_config load0 mix/jigsaw/flow_none.txt
run_one load0

for L in $LOADS; do
	gen_bg $L
	write_config load$L mix/jigsaw/bg_load$L.txt
	run_one load$L
done

write_config incast mix/jigsaw/bg_incast.txt
run_one incast

echo "=== done; analyze with: python3 experiments/analyze.py ==="

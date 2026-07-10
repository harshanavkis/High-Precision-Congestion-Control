/*
 * JigSaw replay applications
 *
 * Replays JigSaw's dependent device-interaction traffic inside the
 * simulator: per trace event, the host posts the MMIO setup writes and the
 * trigger, pushes/receives the DMA payload, and then issues blocking 64 B
 * status-poll round trips until the device reports completion. The device
 * side mirrors the software replayer: it acts on the trigger, spends the
 * endpoint-local costs (staging copies, DMA, compute) as scheduled delays,
 * pushes D2H payloads, and answers polls.
 *
 * RC QP model. The real system uses ONE long-lived RC QP; RC ordering is
 * per direction, i.e., two independent ordered channels. The simulation
 * mirrors this with two persistent byte-stream QPs:
 *
 *   host -> device stream:  [h2d payload][setup+trigger][poll][poll]... per
 *       event, appended back-to-back with no artificial waits — exactly the
 *       real send-queue order (a poll queues behind an in-flight payload
 *       and shares its congestion-control state, and can never overtake
 *       the trigger or the status-clear write).
 *   device -> host stream:  D2H payloads.
 *
 * Persistent QPs keep DCQCN/CC state across events, like the real
 * connection. One thing cannot ride the streams: the VALUE of a poll
 * response (done/pending), because simulated packets carry no data. Each
 * response is a separate 64 B one-shot QP whose dport encodes done vs
 * pending; the host additionally joins on the D2H stream frontier before
 * finishing an event, so "done" is never acted upon before the payload has
 * arrived (the semantics the real same-QP placement ordering provides).
 * Residual approximation: response packets do not queue behind in-flight
 * D2H payload bytes (64 B vs. megabytes; identical across configurations).
 *
 * All endpoint-local costs are attributes DEFAULTING TO 0 — they are filled
 * in from testbed measurements. With all costs 0, the simulation isolates
 * pure network behavior.
 *
 * The streams rotate per (run, trace-app) so the uint32 packet sequence
 * space is never exhausted; both sides rotate at the same script position.
 */

#ifndef JIGSAW_REPLAY_H
#define JIGSAW_REPLAY_H

#include <stdint.h>
#include <string>
#include <vector>

#include "ns3/application.h"
#include "ns3/ipv4-address.h"
#include "ns3/ptr.h"

namespace ns3 {

class RdmaQueuePair;

// Trace event kinds — same encoding as traces.hpp / the trace converter
enum JigsawEventKind {
	JIGSAW_BULK_H2D = 0,
	JIGSAW_BULK_D2H = 1,
	JIGSAW_BUNDLE   = 2,
};

struct JigsawTraceEvent {
	uint8_t kind;
	uint64_t h2d;
	uint64_t d2h;
	uint64_t cycles;
};

struct JigsawTraceApp {
	std::string name;
	std::vector<JigsawTraceEvent> events;
};

// Shared port scheme. Background-traffic flow files must keep their ports
// below JIGSAW_PORT_FLOOR.
static const uint16_t JIGSAW_PORT_FLOOR       = 900;
static const uint16_t JIGSAW_DPORT_RESP_PEND  = 997;  // device -> host, "not done"
static const uint16_t JIGSAW_DPORT_RESP_DONE  = 996;  // device -> host, "done"
static const uint16_t JIGSAW_DPORT_STREAM_H2D = 993;  // persistent host -> device stream
static const uint16_t JIGSAW_DPORT_STREAM_D2H = 992;  // persistent device -> host stream

static const uint16_t JIGSAW_SPORT_RESP_BASE    = 10000;
static const uint16_t JIGSAW_SPORT_RESP_RANGE   = 10000;
static const uint16_t JIGSAW_SPORT_STREAM_BASE  = 61000;
static const uint16_t JIGSAW_SPORT_STREAM_RANGE = 3000;

static const uint32_t JIGSAW_MMIO_BYTES = 64;

// sport of the persistent streams for the (run, app) with this sequence
// number — both sides derive it from the same script position
inline uint16_t JigsawStreamSport(uint32_t appRunSeq) {
	return JIGSAW_SPORT_STREAM_BASE + (appRunSeq % JIGSAW_SPORT_STREAM_RANGE);
}

// Number of 64 B MMIO messages in the setup+trigger group, per event kind
// (mirrors jigsaw_host_controller/sw_no_vm: SRC,DST,LEN,STATUS,CMD for bulk;
// SRC,DST,H2D_LEN,D2H_LEN,STATUS,START for bundles).
uint32_t JigsawCtrlBytes(uint8_t kind);

// Parse a trace file (format produced by traces/convert_traces.py).
// Returns false on parse failure.
bool JigsawParseTraceFile(const std::string &path, std::vector<JigsawTraceApp> &out);

class JigsawHostApp : public Application {
public:
	static TypeId GetTypeId(void);
	JigsawHostApp();
	virtual ~JigsawHostApp();

private:
	virtual void StartApplication(void);
	virtual void StopApplication(void);

	// event pipeline
	void StartEvent();
	void PostEventBytes();  // payload (if any) + ctrl + first poll, in stream order
	void PostPoll();
	void RxDelivered(uint32_t sip, uint16_t sport, uint16_t dport, uint16_t pg, uint64_t delivered);
	void TryFinish();
	void FinishEvent();
	void NextEvent();
	void RotateStream();

	static void NopThunk();

	// configuration
	Ipv4Address m_localIp, m_peerIp;
	uint16_t m_pg;
	uint32_t m_win;
	uint64_t m_baseRtt;
	std::string m_traceFile, m_outFile;
	uint32_t m_runs;
	double m_hostCopyNsPerByte; // ivshmem <-> NIC buffer staging copy (sw forwarder)
	double m_pollGapNs;         // host delay between poll response and next poll

	// trace state
	std::vector<JigsawTraceApp> m_apps;
	uint32_t m_run, m_appIdx, m_evIdx;

	// persistent host->device stream
	Ptr<RdmaQueuePair> m_h2dQp;
	uint32_t m_appRunSeq;

	// device->host stream tracking (join before finishing a D2H event)
	uint64_t m_d2hFrontier; // in-order bytes delivered on the current stream
	uint64_t m_d2hConsumed; // payload bytes belonging to already-finished events

	// per-event state
	uint64_t m_eventStartNs;
	uint32_t m_eventPolls;
	bool m_doneSeen;
	bool m_finishing;

	FILE *m_out;
	bool m_running;
};

class JigsawDeviceApp : public Application {
public:
	static TypeId GetTypeId(void);
	JigsawDeviceApp();
	virtual ~JigsawDeviceApp();

private:
	virtual void StartApplication(void);
	virtual void StopApplication(void);

	void RxDelivered(uint32_t sip, uint16_t sport, uint16_t dport, uint16_t pg, uint64_t delivered);
	void Process();       // interpret the h2d stream against the script position
	void Trigger();       // setup+trigger group fully delivered
	void LocalDone();     // endpoint-local costs spent; D2H payload appended
	void AnswerPoll();
	bool DoAnswer();      // answer current poll unit; true iff answered done
	void AdvanceEvent();  // after the done answer: next script position

	static void NopThunk();

	const JigsawTraceEvent *CurrentEvent() const;

	// configuration
	Ipv4Address m_localIp, m_peerIp;
	uint16_t m_pg;
	uint32_t m_win;
	uint64_t m_baseRtt;
	std::string m_traceFile;
	uint32_t m_runs;
	double m_devCopyNsPerByte;  // NIC buffer <-> device buffer staging copy (sw forwarder)
	double m_dmaNsPerByte;      // device DMA engine, per byte
	double m_dmaFixedNs;        // device DMA engine, fixed per transfer
	double m_computeNsPerCycle; // compute simulator, per cycle
	double m_mmioProcNs;        // per-MMIO processing before answering a poll

	// trace state (device processes events strictly in order)
	std::vector<JigsawTraceApp> m_apps;
	uint32_t m_run, m_appIdx, m_evIdx;
	bool m_finished;

	// persistent device->host stream
	Ptr<RdmaQueuePair> m_d2hQp;
	uint32_t m_appRunSeq;

	// host->device stream parsing
	uint64_t m_h2dFrontier;  // in-order bytes delivered on the current stream
	uint64_t m_eventBase;    // stream offset where the current event starts
	uint32_t m_pollUnits;    // 64 B poll units seen for the current event

	// per-event state
	bool m_triggered;
	bool m_done;             // status register: current event complete
	bool m_answerScheduled;  // an MmioProcNs-delayed answer is in flight

	uint32_t m_respSeq;
	bool m_running;
};

} // namespace ns3

#endif /* JIGSAW_REPLAY_H */

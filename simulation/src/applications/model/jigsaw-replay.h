/*
 * JigSaw replay applications
 *
 * Replays JigSaw's dependent device-interaction traffic inside the
 * simulator: per trace event, the host posts the MMIO setup writes and the
 * trigger (modeled as one in-order flow, matching the real system's single
 * QP), pushes/receives the DMA payload, and then issues blocking 64 B
 * status-poll round trips until the device reports completion. The device
 * side mirrors the software replayer: it acts on the trigger, spends the
 * endpoint-local costs (staging copies, DMA, compute) as scheduled delays,
 * pushes D2H payloads, and answers polls.
 *
 * All endpoint-local costs are attributes DEFAULTING TO 0 — they are filled
 * in from testbed measurements. With all costs 0, the simulation isolates
 * pure network behavior.
 *
 * Modeling choices (kept conservative, identical across compared configs):
 *  - The real system's same-QP ordering guarantees are reproduced either by
 *    putting ordered messages in one flow (setup writes + trigger) or by
 *    posting a dependent flow only after the predecessor's sender
 *    completion (payload -> trigger -> first poll, D2H payload -> done
 *    response). Each such dependency is observed at the ACK, i.e., one
 *    conservative extra RTT versus the real same-QP pipelining — identical
 *    across compared configurations.
 *  - Status polling is strictly serialized: one outstanding poll, next poll
 *    only after the previous response (like the guest's blocking MMIO
 *    reads).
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
static const uint16_t JIGSAW_DPORT_CTRL       = 999;  // host -> device, setup+trigger flow
static const uint16_t JIGSAW_DPORT_POLL       = 998;  // host -> device, 64B status read
static const uint16_t JIGSAW_DPORT_RESP_PEND  = 997;  // device -> host, "not done"
static const uint16_t JIGSAW_DPORT_RESP_DONE  = 996;  // device -> host, "done"
static const uint16_t JIGSAW_DPORT_PAYLOAD    = 995;  // either direction, bulk payload

static const uint16_t JIGSAW_SPORT_CTRL_BASE    = 30000;
static const uint16_t JIGSAW_SPORT_CTRL_RANGE   = 20000;
static const uint16_t JIGSAW_SPORT_POLL_BASE    = 50000;
static const uint16_t JIGSAW_SPORT_POLL_RANGE   = 10000;
static const uint16_t JIGSAW_SPORT_RESP_BASE    = 10000;
static const uint16_t JIGSAW_SPORT_RESP_RANGE   = 10000;
static const uint16_t JIGSAW_SPORT_PAYLOAD_BASE = 60000;
static const uint16_t JIGSAW_SPORT_PAYLOAD_RANGE= 5000;

static const uint32_t JIGSAW_MMIO_BYTES = 64;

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
	void PostPayload();
	void PayloadSent();
	void PostCtrl();
	void CtrlSent();
	void PostPoll();
	void RxDelivered(uint32_t sip, uint16_t sport, uint16_t dport, uint16_t pg, uint64_t delivered);
	void FinishEvent();
	void NextEvent();

	static void PayloadSentThunk(JigsawHostApp *app);
	static void CtrlSentThunk(JigsawHostApp *app);
	static void NopThunk();

	void SendFlow(uint64_t size, uint16_t sport, uint16_t dport, Callback<void> done);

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

	// per-event state
	uint64_t m_eventStartNs;
	uint32_t m_eventPolls;
	bool m_eventDone;

	// message counters
	uint32_t m_ctrlSeq, m_pollSeq, m_payloadSeq;
	uint32_t m_respSeen; // responses delivered so far (for dedup)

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
	void Trigger();       // setup+trigger flow fully delivered
	void LocalDone();     // endpoint-local costs spent
	void PayloadSent();   // D2H payload fully acknowledged
	void AnswerPoll();

	static void PayloadSentThunk(JigsawDeviceApp *app);
	static void NopThunk();

	void SendFlow(uint64_t size, uint16_t sport, uint16_t dport, Callback<void> done);
	const JigsawTraceEvent *CurrentEvent() const;
	void AdvanceEvent();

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

	// per-event state
	bool m_done;       // status register: current event complete
	bool m_busy;       // between trigger and done
	uint32_t m_pendingPolls; // polls that arrived and await an answer (0 or 1)

	uint32_t m_respSeq, m_payloadSeq;
	bool m_running;
};

} // namespace ns3

#endif /* JIGSAW_REPLAY_H */

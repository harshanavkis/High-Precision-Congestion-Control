/*
 * JigSaw replay applications — implementation. See jigsaw-replay.h for the
 * traffic and ordering model.
 */
#include "jigsaw-replay.h"

#include <stdio.h>
#include <fstream>
#include <sstream>

#include "ns3/boolean.h"
#include "ns3/double.h"
#include "ns3/log.h"
#include "ns3/nstime.h"
#include "ns3/simulator.h"
#include "ns3/string.h"
#include "ns3/uinteger.h"
#include <ns3/rdma-driver.h>

NS_LOG_COMPONENT_DEFINE("JigsawReplay");

namespace ns3 {

uint32_t JigsawCtrlBytes(uint8_t kind)
{
	// bulk: SRC, DST, LEN, STATUS, CMD; bundle: SRC, DST, H2D_LEN, D2H_LEN,
	// STATUS, START (mirrors jigsaw_host_controller/sw_no_vm's timed window)
	return (kind == JIGSAW_BUNDLE ? 6 : 5) * JIGSAW_MMIO_BYTES;
}

bool JigsawParseTraceFile(const std::string &path, std::vector<JigsawTraceApp> &out)
{
	std::ifstream f(path.c_str());
	if (!f.is_open())
		return false;
	uint32_t napps;
	if (!(f >> napps))
		return false;
	out.clear();
	out.resize(napps);
	for (uint32_t a = 0; a < napps; a++) {
		uint32_t nev;
		if (!(f >> out[a].name >> nev))
			return false;
		out[a].events.resize(nev);
		for (uint32_t i = 0; i < nev; i++) {
			uint32_t kind;
			JigsawTraceEvent &ev = out[a].events[i];
			if (!(f >> kind >> ev.h2d >> ev.d2h >> ev.cycles))
				return false;
			ev.kind = kind;
		}
	}
	return true;
}

// ---------------------------------------------------------------------------
// Host application
// ---------------------------------------------------------------------------
TypeId JigsawHostApp::GetTypeId(void)
{
	static TypeId tid = TypeId("ns3::JigsawHostApp")
		.SetParent<Application>()
		.AddConstructor<JigsawHostApp>()
		.AddAttribute("LocalIp", "Local (host node) IP", Ipv4AddressValue(),
				MakeIpv4AddressAccessor(&JigsawHostApp::m_localIp), MakeIpv4AddressChecker())
		.AddAttribute("PeerIp", "Device node IP", Ipv4AddressValue(),
				MakeIpv4AddressAccessor(&JigsawHostApp::m_peerIp), MakeIpv4AddressChecker())
		.AddAttribute("Pg", "Priority group", UintegerValue(3),
				MakeUintegerAccessor(&JigsawHostApp::m_pg), MakeUintegerChecker<uint16_t>())
		.AddAttribute("Win", "Flow window bound (0 = unbounded)", UintegerValue(0),
				MakeUintegerAccessor(&JigsawHostApp::m_win), MakeUintegerChecker<uint32_t>())
		.AddAttribute("BaseRtt", "Base RTT in ns (for CC)", UintegerValue(0),
				MakeUintegerAccessor(&JigsawHostApp::m_baseRtt), MakeUintegerChecker<uint64_t>())
		.AddAttribute("TraceFile", "JigSaw trace input file", StringValue(""),
				MakeStringAccessor(&JigsawHostApp::m_traceFile), MakeStringChecker())
		.AddAttribute("OutputFile", "Per-event results output file", StringValue("jigsaw_events.txt"),
				MakeStringAccessor(&JigsawHostApp::m_outFile), MakeStringChecker())
		.AddAttribute("Runs", "Number of runs over the whole trace file", UintegerValue(1),
				MakeUintegerAccessor(&JigsawHostApp::m_runs), MakeUintegerChecker<uint32_t>())
		.AddAttribute("HostCopyNsPerByte",
				"Host staging copy cost (app buffer <-> NIC buffer), ns per byte; 0 = no copy",
				DoubleValue(0.0),
				MakeDoubleAccessor(&JigsawHostApp::m_hostCopyNsPerByte), MakeDoubleChecker<double>())
		.AddAttribute("PollGapNs",
				"Host delay between a pending poll response and the next poll, ns",
				DoubleValue(0.0),
				MakeDoubleAccessor(&JigsawHostApp::m_pollGapNs), MakeDoubleChecker<double>());
	return tid;
}

JigsawHostApp::JigsawHostApp()
	: m_run(0), m_appIdx(0), m_evIdx(0),
	  m_eventStartNs(0), m_eventPolls(0), m_eventDone(false),
	  m_ctrlSeq(0), m_pollSeq(0), m_payloadSeq(0), m_respSeen(0),
	  m_out(NULL), m_running(false)
{
}

JigsawHostApp::~JigsawHostApp()
{
	if (m_out)
		fclose(m_out);
}

void JigsawHostApp::NopThunk() {}
void JigsawHostApp::PayloadSentThunk(JigsawHostApp *app) { app->PayloadSent(); }
void JigsawHostApp::CtrlSentThunk(JigsawHostApp *app) { app->CtrlSent(); }

void JigsawHostApp::SendFlow(uint64_t size, uint16_t sport, uint16_t dport, Callback<void> done)
{
	Ptr<RdmaDriver> rdma = GetNode()->GetObject<RdmaDriver>();
	rdma->AddQueuePair(size, m_pg, m_localIp, m_peerIp, sport, dport, m_win, m_baseRtt, done);
}

void JigsawHostApp::StartApplication(void)
{
	if (!JigsawParseTraceFile(m_traceFile, m_apps) || m_apps.empty()) {
		NS_FATAL_ERROR("JigsawHostApp: cannot parse trace file " << m_traceFile);
	}
	m_out = fopen(m_outFile.c_str(), "w");
	if (!m_out) {
		NS_FATAL_ERROR("JigsawHostApp: cannot open output file " << m_outFile);
	}
	fprintf(m_out, "# app run event kind h2d d2h cycles start_ns end_ns dur_ns polls\n");
	GetNode()->GetObject<RdmaDriver>()->SetRxDeliveredCallback(
			MakeCallback(&JigsawHostApp::RxDelivered, this));
	m_running = true;
	StartEvent();
}

void JigsawHostApp::StopApplication(void)
{
	m_running = false;
}

void JigsawHostApp::StartEvent()
{
	if (!m_running)
		return;
	const JigsawTraceEvent &ev = m_apps[m_appIdx].events[m_evIdx];
	m_eventStartNs = Simulator::Now().GetNanoSeconds();
	m_eventPolls = 0;
	m_eventDone = false;

	if (ev.h2d > 0) {
		// staging copy into the NIC buffer, then push the payload; the
		// trigger follows only once the payload is fully acknowledged
		// (stand-in for the real system's same-QP ordering)
		double copy = m_hostCopyNsPerByte * (double)ev.h2d;
		Simulator::Schedule(NanoSeconds(copy), &JigsawHostApp::PostPayload, this);
	} else {
		PostCtrl();
	}
}

void JigsawHostApp::PostPayload()
{
	const JigsawTraceEvent &ev = m_apps[m_appIdx].events[m_evIdx];
	uint16_t sport = JIGSAW_SPORT_PAYLOAD_BASE + (m_payloadSeq++ % JIGSAW_SPORT_PAYLOAD_RANGE);
	SendFlow(ev.h2d, sport, JIGSAW_DPORT_PAYLOAD,
			MakeBoundCallback(&JigsawHostApp::PayloadSentThunk, this));
}

void JigsawHostApp::PayloadSent()
{
	PostCtrl();
}

void JigsawHostApp::PostCtrl()
{
	const JigsawTraceEvent &ev = m_apps[m_appIdx].events[m_evIdx];
	uint16_t sport = JIGSAW_SPORT_CTRL_BASE + (m_ctrlSeq++ % JIGSAW_SPORT_CTRL_RANGE);
	// The first poll starts only after the ctrl flow is acknowledged: in the
	// real system the status-clear write travels on the same QP as the
	// trigger and is therefore ordered before any poll — a poll must never
	// observe the previous event's done status.
	SendFlow(JigsawCtrlBytes(ev.kind), sport, JIGSAW_DPORT_CTRL,
			MakeBoundCallback(&JigsawHostApp::CtrlSentThunk, this));
}

void JigsawHostApp::CtrlSent()
{
	PostPoll();
}

void JigsawHostApp::PostPoll()
{
	if (!m_running || m_eventDone)
		return;
	m_eventPolls++;
	uint16_t sport = JIGSAW_SPORT_POLL_BASE + (m_pollSeq++ % JIGSAW_SPORT_POLL_RANGE);
	SendFlow(JIGSAW_MMIO_BYTES, sport, JIGSAW_DPORT_POLL,
			MakeCallback(&JigsawHostApp::NopThunk));
}

void JigsawHostApp::RxDelivered(uint32_t sip, uint16_t sport, uint16_t dport, uint16_t pg, uint64_t delivered)
{
	if (!m_running)
		return;
	if (dport == JIGSAW_DPORT_RESP_PEND) {
		m_respSeen++;
		if (m_pollGapNs > 0)
			Simulator::Schedule(NanoSeconds(m_pollGapNs), &JigsawHostApp::PostPoll, this);
		else
			PostPoll();
	} else if (dport == JIGSAW_DPORT_RESP_DONE) {
		m_respSeen++;
		if (m_eventDone)
			return; // stale duplicate — cannot happen with serialized polls, be safe
		m_eventDone = true;
		const JigsawTraceEvent &ev = m_apps[m_appIdx].events[m_evIdx];
		// D2H payload is in the NIC buffer once "done" is visible (the
		// device pushes it before the done response); stage it out.
		double copy = m_hostCopyNsPerByte * (double)ev.d2h;
		Simulator::Schedule(NanoSeconds(copy), &JigsawHostApp::FinishEvent, this);
	}
	// payload deliveries (JIGSAW_DPORT_PAYLOAD) and background traffic are ignored
}

void JigsawHostApp::FinishEvent()
{
	const JigsawTraceEvent &ev = m_apps[m_appIdx].events[m_evIdx];
	uint64_t end = Simulator::Now().GetNanoSeconds();
	fprintf(m_out, "%s %u %u %u %lu %lu %lu %lu %lu %lu %u\n",
			m_apps[m_appIdx].name.c_str(), m_run, m_evIdx, ev.kind,
			ev.h2d, ev.d2h, ev.cycles,
			m_eventStartNs, end, end - m_eventStartNs, m_eventPolls);
	NextEvent();
}

void JigsawHostApp::NextEvent()
{
	m_evIdx++;
	if (m_evIdx >= m_apps[m_appIdx].events.size()) {
		m_evIdx = 0;
		m_appIdx++;
		if (m_appIdx >= m_apps.size()) {
			m_appIdx = 0;
			m_run++;
			if (m_run >= m_runs) {
				fflush(m_out);
				printf("JIGSAW HOST: all %u runs finished at %lu ns\n",
						m_runs, Simulator::Now().GetNanoSeconds());
				Simulator::Stop();
				return;
			}
		}
	}
	StartEvent();
}

// ---------------------------------------------------------------------------
// Device application
// ---------------------------------------------------------------------------
TypeId JigsawDeviceApp::GetTypeId(void)
{
	static TypeId tid = TypeId("ns3::JigsawDeviceApp")
		.SetParent<Application>()
		.AddConstructor<JigsawDeviceApp>()
		.AddAttribute("LocalIp", "Local (device node) IP", Ipv4AddressValue(),
				MakeIpv4AddressAccessor(&JigsawDeviceApp::m_localIp), MakeIpv4AddressChecker())
		.AddAttribute("PeerIp", "Host node IP", Ipv4AddressValue(),
				MakeIpv4AddressAccessor(&JigsawDeviceApp::m_peerIp), MakeIpv4AddressChecker())
		.AddAttribute("Pg", "Priority group", UintegerValue(3),
				MakeUintegerAccessor(&JigsawDeviceApp::m_pg), MakeUintegerChecker<uint16_t>())
		.AddAttribute("Win", "Flow window bound (0 = unbounded)", UintegerValue(0),
				MakeUintegerAccessor(&JigsawDeviceApp::m_win), MakeUintegerChecker<uint32_t>())
		.AddAttribute("BaseRtt", "Base RTT in ns (for CC)", UintegerValue(0),
				MakeUintegerAccessor(&JigsawDeviceApp::m_baseRtt), MakeUintegerChecker<uint64_t>())
		.AddAttribute("TraceFile", "JigSaw trace input file (same as host's)", StringValue(""),
				MakeStringAccessor(&JigsawDeviceApp::m_traceFile), MakeStringChecker())
		.AddAttribute("Runs", "Number of runs over the whole trace file", UintegerValue(1),
				MakeUintegerAccessor(&JigsawDeviceApp::m_runs), MakeUintegerChecker<uint32_t>())
		.AddAttribute("DevCopyNsPerByte",
				"Device staging copy cost (NIC buffer <-> device buffer), ns per byte; 0 = no copy",
				DoubleValue(0.0),
				MakeDoubleAccessor(&JigsawDeviceApp::m_devCopyNsPerByte), MakeDoubleChecker<double>())
		.AddAttribute("DmaNsPerByte", "Device DMA engine cost, ns per byte", DoubleValue(0.0),
				MakeDoubleAccessor(&JigsawDeviceApp::m_dmaNsPerByte), MakeDoubleChecker<double>())
		.AddAttribute("DmaFixedNs", "Device DMA engine fixed cost per transfer, ns", DoubleValue(0.0),
				MakeDoubleAccessor(&JigsawDeviceApp::m_dmaFixedNs), MakeDoubleChecker<double>())
		.AddAttribute("ComputeNsPerCycle", "Compute cost, ns per trace cycle", DoubleValue(0.0),
				MakeDoubleAccessor(&JigsawDeviceApp::m_computeNsPerCycle), MakeDoubleChecker<double>())
		.AddAttribute("MmioProcNs", "Per-MMIO processing before answering a poll, ns", DoubleValue(0.0),
				MakeDoubleAccessor(&JigsawDeviceApp::m_mmioProcNs), MakeDoubleChecker<double>());
	return tid;
}

JigsawDeviceApp::JigsawDeviceApp()
	: m_run(0), m_appIdx(0), m_evIdx(0),
	  m_done(false), m_busy(false), m_pendingPolls(0),
	  m_respSeq(0), m_payloadSeq(0), m_running(false)
{
}

JigsawDeviceApp::~JigsawDeviceApp() {}

void JigsawDeviceApp::NopThunk() {}
void JigsawDeviceApp::PayloadSentThunk(JigsawDeviceApp *app) { app->PayloadSent(); }

void JigsawDeviceApp::SendFlow(uint64_t size, uint16_t sport, uint16_t dport, Callback<void> done)
{
	Ptr<RdmaDriver> rdma = GetNode()->GetObject<RdmaDriver>();
	rdma->AddQueuePair(size, m_pg, m_localIp, m_peerIp, sport, dport, m_win, m_baseRtt, done);
}

const JigsawTraceEvent *JigsawDeviceApp::CurrentEvent() const
{
	return &m_apps[m_appIdx].events[m_evIdx];
}

void JigsawDeviceApp::AdvanceEvent()
{
	m_evIdx++;
	if (m_evIdx >= m_apps[m_appIdx].events.size()) {
		m_evIdx = 0;
		m_appIdx++;
		if (m_appIdx >= m_apps.size()) {
			m_appIdx = 0;
			m_run++;
		}
	}
}

void JigsawDeviceApp::StartApplication(void)
{
	if (!JigsawParseTraceFile(m_traceFile, m_apps) || m_apps.empty()) {
		NS_FATAL_ERROR("JigsawDeviceApp: cannot parse trace file " << m_traceFile);
	}
	GetNode()->GetObject<RdmaDriver>()->SetRxDeliveredCallback(
			MakeCallback(&JigsawDeviceApp::RxDelivered, this));
	m_busy = false;
	m_done = false;
	m_running = true;
}

void JigsawDeviceApp::StopApplication(void)
{
	m_running = false;
}

void JigsawDeviceApp::RxDelivered(uint32_t sip, uint16_t sport, uint16_t dport, uint16_t pg, uint64_t delivered)
{
	if (!m_running)
		return;
	if (dport == JIGSAW_DPORT_CTRL) {
		if (delivered >= JigsawCtrlBytes(CurrentEvent()->kind) && !m_busy)
			Trigger();
	} else if (dport == JIGSAW_DPORT_POLL) {
		m_pendingPolls++;
		if (m_mmioProcNs > 0)
			Simulator::Schedule(NanoSeconds(m_mmioProcNs), &JigsawDeviceApp::AnswerPoll, this);
		else
			AnswerPoll();
	}
	// H2D payload deliveries need no action: the trigger is ordered after
	// the payload by construction on the host side.
}

void JigsawDeviceApp::Trigger()
{
	const JigsawTraceEvent *ev = CurrentEvent();
	m_busy = true;
	m_done = false;

	// Endpoint-local costs, spent as one scheduled delay: staging copy in,
	// DMA in, compute, DMA out, staging copy out (terms are 0 for phases the
	// event doesn't have; all parameters default to 0).
	double delay = 0;
	if (ev->h2d > 0)
		delay += m_devCopyNsPerByte * (double)ev->h2d
		       + m_dmaFixedNs + m_dmaNsPerByte * (double)ev->h2d;
	if (ev->kind == JIGSAW_BUNDLE)
		delay += m_computeNsPerCycle * (double)ev->cycles;
	if (ev->d2h > 0)
		delay += m_dmaFixedNs + m_dmaNsPerByte * (double)ev->d2h
		       + m_devCopyNsPerByte * (double)ev->d2h;

	Simulator::Schedule(NanoSeconds(delay), &JigsawDeviceApp::LocalDone, this);
}

void JigsawDeviceApp::LocalDone()
{
	const JigsawTraceEvent *ev = CurrentEvent();
	if (ev->d2h > 0) {
		// Push the result; "done" only becomes visible after the payload is
		// fully acknowledged, so a done response can never overtake it.
		uint16_t sport = JIGSAW_SPORT_PAYLOAD_BASE + (m_payloadSeq++ % JIGSAW_SPORT_PAYLOAD_RANGE);
		SendFlow(ev->d2h, sport, JIGSAW_DPORT_PAYLOAD,
				MakeBoundCallback(&JigsawDeviceApp::PayloadSentThunk, this));
	} else {
		PayloadSent();
	}
}

void JigsawDeviceApp::PayloadSent()
{
	m_done = true;
	m_busy = false;
	AdvanceEvent();
}

void JigsawDeviceApp::AnswerPoll()
{
	if (m_pendingPolls == 0)
		return;
	m_pendingPolls--;
	uint16_t sport = JIGSAW_SPORT_RESP_BASE + (m_respSeq++ % JIGSAW_SPORT_RESP_RANGE);
	SendFlow(JIGSAW_MMIO_BYTES, sport,
			m_done ? JIGSAW_DPORT_RESP_DONE : JIGSAW_DPORT_RESP_PEND,
			MakeCallback(&JigsawDeviceApp::NopThunk));
}

} // namespace ns3

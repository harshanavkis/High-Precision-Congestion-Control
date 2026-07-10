/*
 * JigSaw replay applications — implementation. See jigsaw-replay.h for the
 * traffic and RC-QP model.
 */
#include "jigsaw-replay.h"

#include <stdio.h>
#include <fstream>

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
	  m_appRunSeq(0), m_d2hFrontier(0), m_d2hConsumed(0),
	  m_eventStartNs(0), m_eventPolls(0), m_doneSeen(false), m_finishing(false),
	  m_out(NULL), m_running(false)
{
}

JigsawHostApp::~JigsawHostApp()
{
	if (m_out)
		fclose(m_out);
}

void JigsawHostApp::NopThunk() {}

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
	Ptr<RdmaDriver> rdma = GetNode()->GetObject<RdmaDriver>();
	rdma->SetRxDeliveredCallback(MakeCallback(&JigsawHostApp::RxDelivered, this));
	m_h2dQp = rdma->m_rdma->CreatePersistentQp(m_pg, m_localIp, m_peerIp,
			JigsawStreamSport(m_appRunSeq), JIGSAW_DPORT_STREAM_H2D, m_win, m_baseRtt);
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
	m_doneSeen = false;
	m_finishing = false;

	if (ev.h2d > 0) {
		// staging copy into the NIC buffer, then everything goes onto the
		// stream back-to-back — the stream's in-order delivery is the real
		// system's same-QP ordering
		double copy = m_hostCopyNsPerByte * (double)ev.h2d;
		Simulator::Schedule(NanoSeconds(copy), &JigsawHostApp::PostEventBytes, this);
	} else {
		PostEventBytes();
	}
}

void JigsawHostApp::PostEventBytes()
{
	const JigsawTraceEvent &ev = m_apps[m_appIdx].events[m_evIdx];
	Ptr<RdmaDriver> rdma = GetNode()->GetObject<RdmaDriver>();
	if (ev.h2d > 0)
		rdma->m_rdma->PostBytes(m_h2dQp, ev.h2d);
	rdma->m_rdma->PostBytes(m_h2dQp, JigsawCtrlBytes(ev.kind));
	PostPoll();
}

void JigsawHostApp::PostPoll()
{
	if (!m_running || m_doneSeen)
		return;
	m_eventPolls++;
	GetNode()->GetObject<RdmaDriver>()->m_rdma->PostBytes(m_h2dQp, JIGSAW_MMIO_BYTES);
}

void JigsawHostApp::RxDelivered(uint32_t sip, uint16_t sport, uint16_t dport, uint16_t pg, uint64_t delivered)
{
	if (!m_running)
		return;
	if (dport == JIGSAW_DPORT_RESP_PEND) {
		if (m_pollGapNs > 0)
			Simulator::Schedule(NanoSeconds(m_pollGapNs), &JigsawHostApp::PostPoll, this);
		else
			PostPoll();
	} else if (dport == JIGSAW_DPORT_RESP_DONE) {
		if (m_doneSeen)
			return;
		m_doneSeen = true;
		TryFinish();
	} else if (dport == JIGSAW_DPORT_STREAM_D2H) {
		if (sport == JigsawStreamSport(m_appRunSeq) && delivered > m_d2hFrontier) {
			m_d2hFrontier = delivered;
			if (m_doneSeen)
				TryFinish();
		}
	}
}

void JigsawHostApp::TryFinish()
{
	if (m_finishing)
		return;
	const JigsawTraceEvent &ev = m_apps[m_appIdx].events[m_evIdx];
	// join: "done" must never be acted upon before the D2H payload has fully
	// arrived (real RC placement guarantees this; here the response travels
	// outside the stream, so join explicitly)
	if (ev.d2h > 0 && m_d2hFrontier < m_d2hConsumed + ev.d2h)
		return;
	m_finishing = true;
	// stage the payload out of the NIC buffer
	double copy = m_hostCopyNsPerByte * (double)ev.d2h;
	Simulator::Schedule(NanoSeconds(copy), &JigsawHostApp::FinishEvent, this);
}

void JigsawHostApp::FinishEvent()
{
	const JigsawTraceEvent &ev = m_apps[m_appIdx].events[m_evIdx];
	uint64_t end = Simulator::Now().GetNanoSeconds();
	fprintf(m_out, "%s %u %u %u %lu %lu %lu %lu %lu %lu %u\n",
			m_apps[m_appIdx].name.c_str(), m_run, m_evIdx, ev.kind,
			ev.h2d, ev.d2h, ev.cycles,
			m_eventStartNs, end, end - m_eventStartNs, m_eventPolls);
	m_d2hConsumed += ev.d2h;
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
		RotateStream();
	}
	StartEvent();
}

void JigsawHostApp::RotateStream()
{
	// fresh streams per (run, app) keep the uint32 sequence space bounded;
	// the device rotates at the same script position
	m_appRunSeq++;
	m_d2hFrontier = 0;
	m_d2hConsumed = 0;
	m_h2dQp = GetNode()->GetObject<RdmaDriver>()->m_rdma->CreatePersistentQp(
			m_pg, m_localIp, m_peerIp,
			JigsawStreamSport(m_appRunSeq), JIGSAW_DPORT_STREAM_H2D, m_win, m_baseRtt);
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
	: m_run(0), m_appIdx(0), m_evIdx(0), m_finished(false),
	  m_appRunSeq(0), m_h2dFrontier(0), m_eventBase(0), m_pollUnits(0),
	  m_triggered(false), m_done(false), m_answerScheduled(false),
	  m_respSeq(0), m_running(false)
{
}

JigsawDeviceApp::~JigsawDeviceApp() {}

void JigsawDeviceApp::NopThunk() {}

const JigsawTraceEvent *JigsawDeviceApp::CurrentEvent() const
{
	return &m_apps[m_appIdx].events[m_evIdx];
}

void JigsawDeviceApp::StartApplication(void)
{
	if (!JigsawParseTraceFile(m_traceFile, m_apps) || m_apps.empty()) {
		NS_FATAL_ERROR("JigsawDeviceApp: cannot parse trace file " << m_traceFile);
	}
	Ptr<RdmaDriver> rdma = GetNode()->GetObject<RdmaDriver>();
	rdma->SetRxDeliveredCallback(MakeCallback(&JigsawDeviceApp::RxDelivered, this));
	m_d2hQp = rdma->m_rdma->CreatePersistentQp(m_pg, m_localIp, m_peerIp,
			JigsawStreamSport(m_appRunSeq), JIGSAW_DPORT_STREAM_D2H, m_win, m_baseRtt);
	m_running = true;
}

void JigsawDeviceApp::StopApplication(void)
{
	m_running = false;
}

void JigsawDeviceApp::RxDelivered(uint32_t sip, uint16_t sport, uint16_t dport, uint16_t pg, uint64_t delivered)
{
	if (!m_running || m_finished)
		return;
	if (dport != JIGSAW_DPORT_STREAM_H2D || sport != JigsawStreamSport(m_appRunSeq))
		return;
	if (delivered <= m_h2dFrontier)
		return;
	m_h2dFrontier = delivered;
	Process();
}

// Interpret the h2d stream against the script position. Re-evaluates all
// state each iteration: answering "done" advances the event and shifts the
// framing, so nothing computed before the answer may be reused after it.
void JigsawDeviceApp::Process()
{
	while (!m_finished) {
		const JigsawTraceEvent *ev = CurrentEvent();
		uint64_t triggerAt = m_eventBase + ev->h2d + JigsawCtrlBytes(ev->kind);

		if (!m_triggered) {
			if (m_h2dFrontier < triggerAt)
				return;
			Trigger();
		}

		// next unanswered 64 B poll unit beyond the trigger point, if fully
		// delivered (host polling is serialized: at most one at a time)
		if (m_answerScheduled ||
		    m_h2dFrontier < triggerAt + (uint64_t)(m_pollUnits + 1) * JIGSAW_MMIO_BYTES)
			return;
		m_pollUnits++;
		if (m_mmioProcNs > 0) {
			m_answerScheduled = true;
			Simulator::Schedule(NanoSeconds(m_mmioProcNs), &JigsawDeviceApp::AnswerPoll, this);
			return;
		}
		if (!DoAnswer())
			return; // answered "pending": wait for the next unit
		// answered "done": event advanced — re-parse what already arrived
	}
}

void JigsawDeviceApp::Trigger()
{
	const JigsawTraceEvent *ev = CurrentEvent();
	m_triggered = true;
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
		// append the result to the device->host stream; the host joins on
		// the stream frontier before acting on "done"
		GetNode()->GetObject<RdmaDriver>()->m_rdma->PostBytes(m_d2hQp, ev->d2h);
	}
	m_done = true;
}

void JigsawDeviceApp::AnswerPoll()
{
	m_answerScheduled = false;
	if (m_finished)
		return;
	if (DoAnswer())
		Process(); // event advanced — re-parse what already arrived
}

// Answers the current poll unit; returns true iff it answered "done" (and
// therefore advanced to the next event).
bool JigsawDeviceApp::DoAnswer()
{
	bool done = m_done;
	uint16_t sport = JIGSAW_SPORT_RESP_BASE + (m_respSeq++ % JIGSAW_SPORT_RESP_RANGE);
	GetNode()->GetObject<RdmaDriver>()->AddQueuePair(
			JIGSAW_MMIO_BYTES, m_pg, m_localIp, m_peerIp, sport,
			done ? JIGSAW_DPORT_RESP_DONE : JIGSAW_DPORT_RESP_PEND,
			m_win, m_baseRtt, MakeCallback(&JigsawDeviceApp::NopThunk));
	if (done)
		AdvanceEvent();
	return done;
}

void JigsawDeviceApp::AdvanceEvent()
{
	// polling is serialized, so the done-answered poll is the last 64 B unit
	// of this event; the next stream bytes belong to the next event
	const JigsawTraceEvent *ev = CurrentEvent();
	m_eventBase += ev->h2d + JigsawCtrlBytes(ev->kind)
	             + (uint64_t)m_pollUnits * JIGSAW_MMIO_BYTES;
	m_pollUnits = 0;
	m_triggered = false;
	m_done = false;

	m_evIdx++;
	if (m_evIdx >= m_apps[m_appIdx].events.size()) {
		m_evIdx = 0;
		m_appIdx++;
		if (m_appIdx >= m_apps.size()) {
			m_appIdx = 0;
			m_run++;
			if (m_run >= m_runs) {
				m_finished = true;
				return;
			}
		}
		// stream rotation, mirroring the host
		m_appRunSeq++;
		m_h2dFrontier = 0;
		m_eventBase = 0;
		m_d2hQp = GetNode()->GetObject<RdmaDriver>()->m_rdma->CreatePersistentQp(
				m_pg, m_localIp, m_peerIp,
				JigsawStreamSport(m_appRunSeq), JIGSAW_DPORT_STREAM_D2H, m_win, m_baseRtt);
	}
}

} // namespace ns3

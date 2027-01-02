// Fuzz target: no CAN traffic, timing, bus fault or answer of the bound object breaks
// kb::canopen::DeviceNode (components/lib/canopen/fuzz/README.md has the rules it checks).
// Runs CANopenNode, so it runs in the build container and on the CI runners only.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 The kb-core authors
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <span>

#include "kb/canopen/device_node.hpp"
#include "kb/interfaces/host/host.hpp"

namespace {

namespace c = kb::canopen;
namespace i = kb::iface;
using kb::Status;

constexpr uint8_t kNode = 5U;
constexpr uint32_t kHeartbeatId = 0x700U + kNode;
constexpr uint32_t kSdoRequest = 0x600U + kNode;
constexpr uint32_t kSdoResponse = 0x580U + kNode;
constexpr uint32_t kEmergency = 0x080U + kNode;
constexpr uint32_t kVendor = 0x4B4F4B45U;
// More than the transmit objects the stack has: a count above it has wrapped.
constexpr uint32_t kTxObjectsBound = 8U;

void Require(bool condition) {
  if (!condition) {
    std::abort();
  }
}

// The fuzz input, read front to back; zeros after its end.
class Input {
public:
  Input(const uint8_t* data, std::size_t size) : rest_(data, size) {}
  [[nodiscard]] bool Empty() const {
    return rest_.empty();
  }
  uint8_t Next() {
    uint8_t value = 0U;
    if (!rest_.empty()) {
      value = rest_.front();
      rest_ = rest_.subspan(1U);
    }
    return value;
  }

private:
  std::span<const uint8_t> rest_;
};

// The host controller, with a check of every frame the node offers it.
class CheckedController {
public:
  i::host::FakeCanController bus{3U}; // transmit slots
  i::CanFrame last_sdo{};
  uint32_t sdo_replies{0U};

  [[nodiscard]] Status Configure(const i::CanControllerConfig& config,
                                 std::span<const i::CanFilter> filters,
                                 i::CanRxSinkRef sink) noexcept {
    return bus.Configure(config, filters, sink);
  }
  [[nodiscard]] Status Start() noexcept {
    return bus.Start();
  }
  [[nodiscard]] Status Stop() noexcept {
    return bus.Stop();
  }
  [[nodiscard]] Status TrySend(const i::CanFrame& frame) noexcept {
    Require((!frame.extended) && (!frame.remote));
    Require((frame.id == kHeartbeatId)
                ? (frame.dlc == 1U)
                : (((frame.id == kSdoResponse) || (frame.id == kEmergency)) && (frame.dlc == 8U)));
    const Status status = bus.TrySend(frame);
    if ((status == Status::Ok) && (frame.id == kSdoResponse)) {
      last_sdo = frame;
      ++sdo_replies;
    }
    return status;
  }
  [[nodiscard]] uint32_t TxFree() const noexcept {
    return bus.TxFree();
  }
  [[nodiscard]] i::CanControllerStatus BusStatus() const noexcept {
    return bus.BusStatus();
  }
  [[nodiscard]] Status StartRecovery() noexcept {
    return bus.StartRecovery();
  }
};

// The product's object behind 0x2000: any answer, called only from inside Step.
struct Object {
  uint32_t value{0U};
  c::OdAccess read_answer{c::OdAccess::Ok};
  c::OdAccess write_answer{c::OdAccess::Ok};
  bool in_step{false};
  c::OdAccess Read(uint32_t& out) const noexcept {
    Require(in_step);
    out = value;
    return read_answer;
  }
  c::OdAccess Write(uint32_t in) noexcept {
    Require(in_step);
    if (write_answer == c::OdAccess::Ok) {
      value = in;
    }
    return write_answer;
  }
};

struct Rig {
  CheckedController controller{};
  i::CanRxRing<128U> ring{};
  Object object{};
  c::OdBinding binding{.identity = {.vendor_id = kVendor},
                       .heartbeat_ms = 100U,
                       .manufacturer = c::OdU32Ref{object}};
  c::DeviceNode node{c::NodeConfig{.node_id = kNode, .bit_rate = 500000U},
                     i::CanControllerRef{controller}, ring, binding};
  uint64_t now_us{0U};
  bool start_commanded{false}; // an NMT "start" for this node was offered since the last Start

  void Start() {
    start_commanded = false;
    Require(node.Start(kb::Instant{now_us}) == Status::Ok);
  }

  // From the bus (filtered), or straight into the ring as a controller that widens its filters
  // does.
  void Offer(const i::CanFrame& frame, bool filtered) {
    const bool for_this_node = (frame.data[1] == 0U) || (frame.data[1] == kNode);
    if ((frame.id == 0U) && (frame.data[0] == 1U) && for_this_node) {
      start_commanded = true;
    }
    if (filtered) {
      static_cast<void>(controller.bus.Deliver(frame, kb::Instant{now_us}));
    } else {
      static_cast<void>(ring.Push(i::CanRxFrame{.frame = frame, .at = kb::Instant{now_us}}));
    }
  }

  void Step(uint64_t elapsed_us) {
    now_us += elapsed_us;
    object.in_step = true;
    const Status status = node.Step(kb::Instant{now_us});
    object.in_step = false;
    Require(status == Status::Ok);
    const c::NodeStatus seen = node.Snapshot();
    Require((seen.nmt == c::NmtState::Initializing) || (seen.nmt == c::NmtState::Stopped) ||
            (seen.nmt == c::NmtState::PreOperational) || (seen.nmt == c::NmtState::Operational));
    Require((seen.nmt != c::NmtState::Operational) || start_commanded);
    Require(seen.owner_violations == 0U);
    Require(seen.tx_waiting <= kTxObjectsBound);
  }

  // An expedited upload of four bytes on a healthy node: answered in one round, with this value.
  void RequireUpload(uint16_t index, uint8_t sub, uint32_t expected) {
    const uint32_t replies = controller.sdo_replies;
    i::CanFrame request{};
    request.id = kSdoRequest;
    request.dlc = 8U;
    request.data = {0x40U, static_cast<uint8_t>(index & 0xFFU), static_cast<uint8_t>(index >> 8U),
                    sub};
    Offer(request, true);
    Step(1000U);
    static_cast<void>(controller.bus.Transmit());
    Require(controller.sdo_replies == (replies + 1U));
    const i::CanFrame& reply = controller.last_sdo;
    uint32_t value = 0U;
    for (std::size_t k = 0U; k < 4U; ++k) {
      value |= static_cast<uint32_t>(reply.data[4U + k]) << (8U * k);
    }
    Require((reply.data[0] == 0x43U) && (value == expected));
  }
};

i::CanFrame FrameFrom(Input& in, uint32_t id, uint8_t dlc) {
  i::CanFrame frame{};
  frame.id = id;
  frame.dlc = dlc;
  for (std::size_t k = 0U; (k < dlc) && (k < frame.data.size()); ++k) {
    frame.data[k] = in.Next();
  }
  return frame;
}

// Any frame: every identifier, 29-bit and remote frames, a length above 8.
i::CanFrame AnyFrame(Input& in) {
  const uint8_t low = in.Next();
  const uint8_t high = in.Next();
  const auto dlc = static_cast<uint8_t>((static_cast<uint32_t>(high) >> 3U) & 0x0FU);
  i::CanFrame frame = FrameFrom(in, ((high & 0x07U) * 256U) + low, dlc);
  const uint8_t kind = in.Next();
  frame.extended = (kind & 0x01U) != 0U;
  frame.remote = (kind & 0x02U) != 0U;
  return frame;
}

c::OdAccess AnyAnswer(uint8_t value) {
  constexpr std::array<c::OdAccess, 4U> kAnswers{c::OdAccess::Ok, c::OdAccess::NoData,
                                                 c::OdAccess::Refused, c::OdAccess::InvalidValue};
  return kAnswers[value % kAnswers.size()];
}

void BusEvent(i::host::FakeCanController& bus, uint8_t event, uint8_t argument) {
  switch (event % 4U) {
  case 0U:
    static_cast<void>(bus.Transmit(argument));
    break;
  case 1U: // transmit counter 0 to 510: active, warning, passive and bus-off
    bus.SetErrorCounters(static_cast<uint16_t>(argument * 2U), argument);
    break;
  case 2U:
    bus.FinishRecovery();
    break;
  default:
    bus.LoseFrames(argument);
    break;
  }
}

void Restart(Rig& rig, bool fail_first) {
  Require(rig.node.Stop() == Status::Ok);
  Require(rig.node.Step(kb::Instant{rig.now_us}) == Status::NotReady);
  if (fail_first) {
    rig.controller.bus.FailStart(Status::Fault);
    Require(rig.node.Start(kb::Instant{rig.now_us}) == Status::Fault);
    rig.controller.bus.FailStart(Status::Ok);
  }
  rig.Start();
}

void RunOperation(Rig& rig, Input& in) {
  const auto operation = static_cast<uint8_t>(in.Next() % 8U);
  switch (operation) {
  case 0U:
    rig.Offer(FrameFrom(in, kSdoRequest, 8U), true);
    break;
  case 1U:
    rig.Offer(FrameFrom(in, 0x000U, 2U), true); // NMT command
    break;
  case 2U:
    rig.Offer(AnyFrame(in), true);
    break;
  case 3U:
    rig.Offer(AnyFrame(in), false);
    break;
  case 4U: { // 0 us to 31 * 2^28 us, above the 32-bit range of the stack's clock
    const uint8_t time = in.Next();
    rig.Step(static_cast<uint64_t>(time & 0x1FU) << ((time >> 5U) * 4U));
    break;
  }
  case 5U:
    rig.object.read_answer = AnyAnswer(in.Next());
    rig.object.write_answer = AnyAnswer(in.Next());
    break;
  case 6U: {
    const uint8_t event = in.Next();
    BusEvent(rig.controller.bus, event, in.Next());
    break;
  }
  default:
    Restart(rig, (in.Next() & 1U) != 0U);
    break;
  }
}

} // namespace

extern "C" int LLVMFuzzerTestOneInput(const uint8_t* data, std::size_t size) {
  Input in(data, size);
  Rig rig{};
  rig.Start();
  while (!in.Empty()) {
    RunOperation(rig, in);
  }
  // Whatever came before, a restarted node is a fresh one: it boots, it answers, and nothing a
  // master wrote is left in the communication objects.
  Restart(rig, false);
  rig.object = Object{.value = 0x11223344U};
  rig.Step(0U);
  static_cast<void>(rig.controller.bus.Transmit());
  rig.RequireUpload(0x1018U, 1U, kVendor);
  rig.RequireUpload(0x1014U, 0U, kEmergency);
  rig.RequireUpload(0x1016U, 1U, 0U);
  rig.RequireUpload(0x2000U, 0U, 0x11223344U);
  return 0;
}

/**
 * @file device_node.cpp
 * @brief `kb::canopen::DeviceNode` over CANopenNode (ADR-0038 points 2 to 5): builds the stack's
 * global objects, binds the object dictionary's manufacturer object, and runs one owner-context
 * round per `Step`.
 *
 * The stack's objects are global statics (CO_USE_GLOBALS, no heap), so one node of an image owns
 * them at a time. Only files of `boundary/` include CANopenNode headers
 * (deviations/boundary-files.yml).
 *
 * SPDX-License-Identifier: MIT
 * Copyright (c) 2026 The kb-core authors
 */
#include "kb/canopen/device_node.hpp"

#include <array>
#include <cstdint>
#include <limits>
#include <optional>

#include "CANopen.h"
#include "OD.h"
#include "co_driver_kb.hpp"
#include "kb/utils/time.hpp"

namespace kb::canopen {
namespace {

constexpr uint32_t kNoTimer = std::numeric_limits<uint32_t>::max();
constexpr uint32_t kTxRetryUs =
    1000U; // a frame the controller had no slot for is tried again after this
constexpr uint32_t kMaxRxPerStep =
    64U; // frames taken from the ring in one Step; more wait for the next one

// "false" in the stack's own boolean type.
constexpr bool_t kNo = 0U;
constexpr uint16_t kFirstHeartbeatMs = 500U;
constexpr uint16_t kSdoTimeoutMs = 1000U;
// Master heartbeat lost or bus-off: leave Operational (CiA 301 default behaviour).
constexpr uint16_t kNmtControl = CO_NMT_ERR_ON_BUSOFF_HB;

// Everything the one node of an image owns: the boundary port, whether a node is started and the
// manufacturer object. It holds no address of the node itself.
struct Stack {
  boundary::CanPort port{};
  bool in_use{false}; ///< A node is started.
  CO_t* co{nullptr};
  OD_extension_t manufacturer_extension{};
  std::optional<OdU32Ref> manufacturer;
  /// The communication objects (0x1000 to 0x1FFF) as the image holds them before the first start.
  std::optional<OD_PERSIST_COMM_t> power_on;
};

Stack& TheStack() noexcept {
  static Stack stack{}; // codeql::misra_deviation(DEV-KBC-006)
  return stack;
}

// True inside Start and Step: the stack's lock macros check it (debug builds).
class OwnerScope {
public:
  explicit OwnerScope(boundary::CanPort& port) noexcept : port_(port) {
    port_.owner_active = true;
  }
  ~OwnerScope() {
    port_.owner_active = false;
  }
  OwnerScope(const OwnerScope&) = delete;
  OwnerScope& operator=(const OwnerScope&) = delete;

private:
  boundary::CanPort& port_;
};

ODR_t ToOdr(OdAccess access) noexcept {
  ODR_t result = ODR_GENERAL;
  switch (access) {
  case OdAccess::Ok:
    result = ODR_OK;
    break;
  case OdAccess::NoData:
    result = ODR_NO_DATA;
    break;
  case OdAccess::Refused:
    result = ODR_DATA_DEV_STATE;
    break;
  case OdAccess::InvalidValue:
    result = ODR_INVALID_VALUE;
    break;
  default:
    break;
  }
  return result;
}

constexpr OD_size_t kU32Bytes = 4U;

// 0x2000 read: the bound object's value, little endian. The object has one sub-index, so the stream
// (whose type the stack fixes) is not needed here or in the write.
ODR_t KbOd2000Read(OD_stream_t* /*stream*/, void* buf, OD_size_t count, OD_size_t* count_read) {
  Stack& stack = TheStack();
  if ((buf == nullptr) || (count_read == nullptr) || !stack.manufacturer.has_value()) {
    return ODR_DEV_INCOMPAT;
  }
  if (count < kU32Bytes) {
    return ODR_DEV_INCOMPAT;
  }
  uint32_t value = 0U;
  const ODR_t result = ToOdr(stack.manufacturer->Read(value));
  if (result == ODR_OK) {
    static_cast<void>(CO_setUint32(buf, value));
    *count_read = kU32Bytes;
  }
  return result;
}

// 0x2000 write: one whole 32-bit value to the bound object.
ODR_t KbOd2000Write(OD_stream_t* /*stream*/, const void* buf, OD_size_t count,
                    OD_size_t* count_written) {
  Stack& stack = TheStack();
  if ((buf == nullptr) || (count_written == nullptr) || !stack.manufacturer.has_value()) {
    return ODR_DEV_INCOMPAT;
  }
  if (count < kU32Bytes) {
    return ODR_DATA_SHORT;
  }
  if (count > kU32Bytes) {
    return ODR_DATA_LONG;
  }
  const ODR_t result = ToOdr(stack.manufacturer->Write(CO_getUint32(buf)));
  if (result == ODR_OK) {
    *count_written = kU32Bytes;
  }
  return result;
}

// The communication objects go back to their power-on values (CiA 301, reset communication), so
// nothing a master wrote outlives the node, and the values of the binding go on top. False when the
// dictionary has no 0x2000 to bind the manufacturer object to.
[[nodiscard]] bool LoadBinding(const OdBinding& od) noexcept {
  Stack& stack = TheStack();
  if (stack.power_on.has_value()) {
    OD_PERSIST_COMM = *stack.power_on;
  } else {
    stack.power_on = OD_PERSIST_COMM; // the first start of the image: nothing has written them yet
  }
  OD_PERSIST_COMM.x1000_deviceType = od.identity.device_type;
  OD_PERSIST_COMM.x1018_identity.vendor_ID = od.identity.vendor_id;
  OD_PERSIST_COMM.x1018_identity.productCode = od.identity.product_code;
  OD_PERSIST_COMM.x1018_identity.revisionNumber = od.identity.revision;
  OD_PERSIST_COMM.x1018_identity.serialNumber = od.identity.serial;
  OD_PERSIST_COMM.x1017_producerHeartbeatTime = od.heartbeat_ms;
  OD_RAM.x1001_errorRegister = 0U;
  stack.manufacturer = od.manufacturer;
  stack.manufacturer_extension.object = &stack;
  stack.manufacturer_extension.read = &KbOd2000Read;
  stack.manufacturer_extension.write = &KbOd2000Write;
  return OD_extension_init(OD_ENTRY_H2000, &stack.manufacturer_extension) == ODR_OK;
}

// Gives the stack back: it keeps no reference to anything the node or its binding refers to.
void ReleaseStack() noexcept {
  Stack& stack = TheStack();
  CO_delete(stack.co);
  stack.co = nullptr;
  stack.port.can.reset();
  stack.manufacturer.reset();
  stack.in_use = false;
}

// The stack's objects, built from the binding (a start, or a reset of communication).
kb::Status BuildStack(const NodeConfig& config, const OdBinding& od) noexcept {
  Stack& stack = TheStack();
  const bool bound = LoadBinding(od);
  CO_t* const co = CO_new(nullptr, nullptr);
  stack.co = co;
  uint32_t err_info = 0U;
  const uint32_t kbit = config.bit_rate / 1000U;
  CO_ReturnError_t err = bound ? CO_ERROR_NO : CO_ERROR_OD_PARAMETERS;
  if (err == CO_ERROR_NO) {
    err = CO_CANinit(co, &stack.port, static_cast<uint16_t>((kbit > 0xFFFFU) ? 0xFFFFU : kbit));
  }
  if (err == CO_ERROR_NO) {
    err = CO_CANopenInit(co, nullptr, nullptr, OD, nullptr, kNmtControl, kFirstHeartbeatMs,
                         kSdoTimeoutMs, 0U, kNo, config.node_id, &err_info);
  }
  if (err == CO_ERROR_NO) {
    err = CO_CANopenInitPDO(co, co->em, OD, config.node_id, &err_info);
  }
  if (err == CO_ERROR_NO) {
    CO_CANsetNormalMode(co->CANmodule);
  }
  kb::Status status = kb::Status::Ok;
  if (err == CO_ERROR_ILLEGAL_ARGUMENT) {
    status = kb::Status::InvalidArgument;
  } else if (err != CO_ERROR_NO) {
    status = kb::Status::Fault;
  } else {
    // built
  }
  return status;
}

// The standard identifiers the node listens to; the stack checks them again (the controller may
// widen).
std::array<kb::iface::CanFilter, 6U> FiltersFor(uint8_t node_id) noexcept {
  constexpr uint32_t kExact = 0x7FFU;
  return {{
      {.id = CO_CAN_ID_NMT_SERVICE, .mask = kExact, .extended = false},
      {.id = CO_CAN_ID_SYNC, .mask = kExact, .extended = false},
      {.id = CO_CAN_ID_SDO_CLI + node_id, .mask = kExact, .extended = false},
      {.id = CO_CAN_ID_HEARTBEAT, .mask = 0x780U, .extended = false}, // master liveness
      {.id = CO_CAN_ID_RPDO_1, .mask = 0x600U, .extended = false},    // 0x200 to 0x3FF
      {.id = CO_CAN_ID_RPDO_3, .mask = 0x600U, .extended = false},    // 0x400 to 0x5FF
  }};
}

NmtState NmtOf(CO_NMT_internalState_t state) noexcept {
  NmtState result = NmtState::Initializing;
  switch (state) {
  case CO_NMT_PRE_OPERATIONAL:
    result = NmtState::PreOperational;
    break;
  case CO_NMT_OPERATIONAL:
    result = NmtState::Operational;
    break;
  case CO_NMT_STOPPED:
    result = NmtState::Stopped;
    break;
  case CO_NMT_UNKNOWN:
  case CO_NMT_INITIALIZING:
  default:
    break;
  }
  return result;
}

// When the next round is due: the stack's own timer `next`, earlier while frames wait on either
// side.
uint32_t NextWake(uint32_t next, uint32_t taken, const CO_CANmodule_t& module) noexcept {
  uint32_t due = next;
  if (taken == kMaxRxPerStep) {
    due = 0U; // the ring may hold more
  }
  if ((module.CANtxCount != 0U) && (due > kTxRetryUs)) {
    due = kTxRetryUs;
  }
  return due;
}

} // namespace

DeviceNode::~DeviceNode() {
  static_cast<void>(Stop());
}

kb::Status DeviceNode::Start(kb::Instant now) noexcept {
  Stack& stack = TheStack();
  if (started_) {
    return kb::Status::AlreadyStarted;
  }
  if (stack.in_use) {
    return kb::Status::Busy;
  }
  if ((config_.node_id < 1U) || (config_.node_id > 127U)) {
    return kb::Status::InvalidArgument;
  }
  kb::Status status = can_.Stop();
  if (status == kb::Status::Ok) {
    // Frames left in the ring by an earlier run are stale: the new stack must not see them.
    kb::iface::CanRxFrame stale{};
    while (rx_pop_(rx_self_, stale)) {
      // discarded
    }
    const auto filters = FiltersFor(config_.node_id);
    const kb::iface::CanControllerConfig can_config{
        .bitrate = config_.bit_rate,
        .mode = kb::iface::CanMode::Normal,
        .bus_off = kb::iface::CanBusOffPolicy::Automatic};
    status = can_.Configure(can_config, filters, sink_);
  }
  if (status == kb::Status::Ok) {
    status = can_.Start();
  }
  if (status == kb::Status::Ok) {
    stack.port.can = can_;
    stack.port.tx_refused = 0U;
    stack.port.owner_violations = 0U;
    const OwnerScope scope(stack.port);
    status = BuildStack(config_, *od_);
    if (status != kb::Status::Ok) {
      ReleaseStack();
      static_cast<void>(can_.Stop());
    }
  }
  if (status == kb::Status::Ok) {
    stack.in_use = true;
    started_ = true;
    application_reset_ = false;
    last_ = now;
    status_ = NodeStatus{};
    status_.bus = can_.BusStatus().state;
    status_.next_wake_us = 0U;
  }
  return status;
}

kb::Status DeviceNode::Step(kb::Instant now) noexcept {
  Stack& stack = TheStack();
  if (!started_) {
    return kb::Status::NotReady;
  }
  if (stack.port.owner_active) {
    ++stack.port.owner_violations; // Step ran from inside a stack callback or another owner context
    return kb::Status::Busy;
  }
  const OwnerScope scope(stack.port);
  CO_t* const co = stack.co;
  const uint64_t elapsed64 = kb::utils::ElapsedUs(now, last_);
  const uint32_t elapsed = (elapsed64 > kNoTimer) ? kNoTimer : static_cast<uint32_t>(elapsed64);
  last_ = now;

  // 1. Frames the interrupt left in the ring go to the stack's receive objects.
  uint32_t taken = 0U;
  kb::iface::CanRxFrame frame{};
  while ((taken < kMaxRxPerStep) && rx_pop_(rx_self_, frame)) {
    boundary::DeliverRx(*co->CANmodule, frame);
    ++taken;
  }

  // 2. The stack's timers, SYNC and PDO.
  uint32_t next = kNoTimer;
  const CO_NMT_reset_cmd_t reset = CO_process(co, kNo, elapsed, &next);
  const bool_t sync = CO_process_SYNC(co, elapsed, &next);
  CO_process_RPDO(co, sync, elapsed, &next);
  CO_process_TPDO(co, sync, elapsed, &next);

  kb::Status status = kb::Status::Ok;
  if (reset == CO_RESET_APP) {
    application_reset_ = true;
  } else if (reset == CO_RESET_COMM) {
    status = BuildStack(config_, *od_); // boot-up goes out again in the next round
    next = 0U;
    if (status != kb::Status::Ok) {
      // The stack is gone: leave the bus and free the owner, as Stop does, and say so.
      static_cast<void>(Stop());
      return kb::Status::Fault;
    }
  } else {
    // no reset asked
  }

  // 3. The snapshot.
  const kb::iface::CanControllerStatus bus = can_.BusStatus();
  status_.nmt = NmtOf(CO_NMT_getInternalState(co->NMT));
  status_.error_register = CO_getErrorRegister(co->em);
  status_.bus = bus.state;
  status_.rx_lost = bus.rx_lost;
  status_.tx_refused = stack.port.tx_refused;
  status_.tx_waiting = co->CANmodule->CANtxCount;
  status_.owner_violations = stack.port.owner_violations;
  status_.next_wake_us = NextWake(next, taken, *co->CANmodule);
  return status;
}

kb::Status DeviceNode::Stop() noexcept {
  kb::Status status = kb::Status::Ok;
  if (started_) {
    ReleaseStack();
    status = can_.Stop();
    started_ = false;
    status_.nmt = NmtState::Initializing;
    status_.bus = kb::iface::CanBusState::Stopped;
    status_.next_wake_us = kNoTimer;
  }
  return status;
}

NodeStatus DeviceNode::Snapshot() const noexcept {
  return status_;
}

bool DeviceNode::TakeApplicationReset() noexcept {
  const bool pending = application_reset_;
  application_reset_ = false;
  return pending;
}

} // namespace kb::canopen

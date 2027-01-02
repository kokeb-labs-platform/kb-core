// The values other code relies on without calling anything: the numbers of the enumerators (they
// appear in logs, records and snapshots), what a default-constructed record says, and the sizes
// each template accepts. SPDX-License-Identifier: MIT Copyright (c) 2026 The kb-core authors
#include <cstddef>
#include <cstdint>

#include "handler_test_support.hpp"
#include "kb_test.hpp"

using kbt::Command;
using kbt::Reply;
namespace h = kb::handlers;

namespace {

template <typename E>
constexpr uint32_t Number(E e) noexcept {
  return static_cast<uint32_t>(e);
}

template <std::size_t N>
concept ChannelDepth = requires { typename h::RequestChannel<Command, Reply, N>; };
template <std::size_t N>
concept MonitorSize = requires { typename h::LivenessMonitor<N>; };

struct NullSink {
  // cppcheck-suppress functionStatic ; the FaultSink contract calls it on an object
  [[nodiscard]] kb::Result<uint32_t> Append(const kb::utils::FaultRecord& /*r*/) noexcept {
    return kb::Result<uint32_t>::Success(0U);
  }
};
template <std::size_t N>
concept JournalSize = requires { typename h::HealthJournal<NullSink, N>; };

/// Trivially copyable, but with no default value.
struct NoDefault {
  explicit constexpr NoDefault(uint32_t v) noexcept : value(v) {}
  uint32_t value;
};

} // namespace

KB_TEST("values: the numbers of the bus kinds and health states") {
  KB_CHECK_EQ(Number(h::BusKind::I2c), 0U);
  KB_CHECK_EQ(Number(h::BusKind::Spi), 1U);
  KB_CHECK_EQ(Number(h::BusKind::Uart), 2U);
  KB_CHECK_EQ(Number(h::BusKind::Adc), 3U);
  KB_CHECK_EQ(Number(h::BusKind::Can), 4U);
  KB_CHECK_EQ(Number(h::BusKind::Pio), 5U);
  KB_CHECK_EQ(Number(h::HealthState::Unknown), 0U);
  KB_CHECK_EQ(Number(h::HealthState::Starting), 1U);
  KB_CHECK_EQ(Number(h::HealthState::Ready), 2U);
  KB_CHECK_EQ(Number(h::HealthState::Degraded), 3U);
  KB_CHECK_EQ(Number(h::HealthState::Faulted), 4U);
  KB_CHECK_EQ(Number(h::HealthState::Recovering), 5U);
  KB_CHECK_EQ(h::detail::kHealthStateNames.size(), 6U); // one name per state
}

KB_TEST("values: the numbers of the request kinds, slot states and read-back proofs") {
  KB_CHECK_EQ(Number(h::RequestKind::Stop), 4U);
  KB_CHECK_EQ(Number(h::SlotState::Free), 0U);
  KB_CHECK_EQ(Number(h::SlotState::Claimed), 1U);
  KB_CHECK_EQ(Number(h::SlotState::Posted), 2U);
  KB_CHECK_EQ(Number(h::SlotState::Running), 3U);
  KB_CHECK_EQ(Number(h::SlotState::Done), 4U);
  KB_CHECK_EQ(Number(h::SlotState::Abandoned), 5U);
  KB_CHECK_EQ(Number(h::ReadBackProof::None), 0U);
  KB_CHECK_EQ(Number(h::ReadBackProof::Identity), 1U);
  KB_CHECK_EQ(Number(h::ReadBackProof::StatusBits), 2U);
  KB_CHECK_EQ(Number(h::ReadBackProof::EnableBit), 3U);
  KB_CHECK_EQ(Number(h::ReadBackProof::Measurement), 4U);
}

KB_TEST("values: new statistics are zero") {
  const h::BusStats bus{};
  KB_CHECK_EQ(bus.holds, 0U);
  KB_CHECK_EQ(bus.lock_timeouts, 0U);
  KB_CHECK_EQ(bus.max_hold_us, 0U);
  KB_CHECK_EQ(bus.recoveries, 0U);
  const h::OwnerStats owner{};
  KB_CHECK_EQ(owner.passes, 0U);
  KB_CHECK_EQ(owner.violations, 0U);
  KB_CHECK_EQ(owner.holds, 0U);
  const h::ChannelStats channel{};
  KB_CHECK_EQ(channel.posted, 0U);
  KB_CHECK_EQ(channel.busy, 0U);
  KB_CHECK_EQ(channel.timeouts, 0U);
  KB_CHECK_EQ(channel.completed, 0U);
  KB_CHECK_EQ(channel.skipped, 0U);
  KB_CHECK_EQ(h::AsyncStats{}.max_latency_us, 0U);
}

KB_TEST("values: new records claim nothing") {
  const h::HealthRecord health{};
  KB_CHECK_EQ(health.last_error_us, 0U);
  KB_CHECK_EQ(health.last_good_us, 0U);
  KB_CHECK_EQ(health.last_detail, 0U);
  KB_CHECK(!health.has_good);
  KB_CHECK(!health.has_error);
  KB_CHECK_EQ(h::StartupReport{}.kinds, 0U);
  KB_CHECK_EQ(h::StartupReport{}.reserved.size(), 2U);
  KB_CHECK_EQ(h::ProvedRead<uint32_t>{}.detail, 0U);
  KB_CHECK_EQ(h::StopReadBack{}.detail, 0U);
  KB_CHECK(!h::LivenessVerdict{}.kick);
  const h::LivenessWatch watch{};
  KB_CHECK_EQ(watch.window_us, 0U);
  KB_CHECK_EQ(watch.seen, 0U);
  KB_CHECK_EQ(watch.since_us, 0U);
}

KB_TEST("values: new requests, stages and placeholders are zero") {
  const h::RequestSlot<Command, Reply> slot{};
  KB_CHECK_EQ(slot.detail, 0U);
  KB_CHECK_EQ(h::TakenRequest<Command>{}.slot, 0U);
  KB_CHECK(!h::Stage{}.optional);
  KB_CHECK_EQ(h::StageCall{}.index, 0U);
  KB_CHECK_EQ(h::StageCall{}.calls, 0U);
  KB_CHECK_EQ(h::NoSnapshot{}.unused, 0U);
  KB_CHECK_EQ(h::NoCommand{}.unused, 0U);
  KB_CHECK_EQ(h::NoReply{}.unused, 0U);
}

KB_TEST("values: a recovery waits 10 ms first and at most 1 s unless the board says otherwise") {
  KB_CHECK_EQ(h::RecoveryPolicy{}.backoff.Count(), 10U);
  KB_CHECK_EQ(h::RecoveryPolicy{}.max_backoff.Count(), 1000U);
}

KB_TEST("values: each template takes exactly its documented sizes") {
  KB_CHECK(!ChannelDepth<0U> && ChannelDepth<1U> && ChannelDepth<24U> && !ChannelDepth<25U>);
  KB_CHECK(!MonitorSize<0U> && MonitorSize<1U> && MonitorSize<32U> && !MonitorSize<33U>);
  KB_CHECK(!JournalSize<0U> && JournalSize<1U> && JournalSize<64U> && !JournalSize<65U>);
}

KB_TEST("values: a seqlock refuses a type without a default value") {
  KB_CHECK(h::SnapshotValue<Reply>);
  KB_CHECK(!h::SnapshotValue<NoDefault>);
}

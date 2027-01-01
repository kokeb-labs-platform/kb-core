// kb::handlers read-back types (common/read_back.hpp): only a read that worked and carried a proof
// is Confirmed; a stop is Confirmed only when it is also safe; failed requests carry their status.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 The kb-core authors
#include <array>
#include <cstdint>

#include "kb/handlers/common/read_back.hpp"
#include "kb_test.hpp"

namespace {

using kb::handlers::ProvedRead;
using kb::handlers::ReadBackProof;
using kb::handlers::ReadBackState;
using kb::handlers::StopReadBack;

/// A reply with the fields a read-back command carries.
struct Reply {
  uint32_t value{0U};
  bool safe{false};
  ReadBackProof proof{ReadBackProof::None};
  kb::Status read_status{kb::Status::Ok};
  uint32_t read_detail{0U};
};

} // namespace

KB_TEST("read_back: a zero without proof is Unconfirmed; with a proof it is Confirmed") {
  ProvedRead<uint8_t> p{};
  KB_CHECK(p.State() == ReadBackState::Unconfirmed); // the default proves nothing
  p.status = kb::Status::Ok;
  KB_CHECK(!p.IsConfirmed());
  p.proof = ReadBackProof::StatusBits;
  KB_CHECK(p.IsConfirmed());
  p.status = kb::Status::BusError;
  KB_CHECK(!p.IsConfirmed()); // a proof from a failed call counts for nothing
}

KB_TEST("read_back: a stop is Confirmed only when safe, read without error and proved") {
  StopReadBack s{};
  s.status = kb::Status::Ok;
  s.proof = ReadBackProof::EnableBit;
  KB_CHECK(!s.IsConfirmed()); // proved but not safe: still energised
  s.safe = true;
  KB_CHECK(s.IsConfirmed());
  s.proof = ReadBackProof::None;
  KB_CHECK(!s.IsConfirmed());
}

KB_TEST("read_back: ProvedReply keeps a failure a failure and a reply without proof a reply") {
  const kb::Result<Reply> failed = kb::handlers::ProvedReply(Reply{}, ReadBackProof::StatusBits,
                                                             kb::Status::BusError, 7U, false);
  KB_CHECK(failed.Error() == kb::Status::BusError);
  KB_CHECK_EQ(failed.Detail(), 7U);
  const kb::Result<Reply> na = kb::handlers::ProvedReply(Reply{}, ReadBackProof::Measurement,
                                                         kb::Status::NotReady, 3U, true);
  KB_REQUIRE(na.IsOk());
  KB_CHECK(na.Value().proof == ReadBackProof::None); // a failure never carries a proof
  KB_CHECK_EQ(na.Value().read_detail, 3U);           // the driver code travels with the reply
  const ProvedRead<uint32_t> p =
      kb::handlers::ToProvedRead<uint32_t>(na, [](const Reply& r) noexcept { return r.value; });
  KB_CHECK(p.status == kb::Status::NotReady);
  KB_CHECK_EQ(p.detail, 3U);
  KB_CHECK(!p.IsConfirmed());
  const StopReadBack refused =
      kb::handlers::ToStopReadBack(kb::Result<Reply>::Failure(kb::Status::NotReady));
  KB_CHECK(refused.status == kb::Status::NotReady);
  KB_CHECK(!refused.IsConfirmed());
  Reply ok{};
  ok.safe = true;
  const kb::Result<Reply> done =
      kb::handlers::ProvedReply(ok, ReadBackProof::StatusBits, kb::Status::Ok, 0U, false);
  KB_CHECK(kb::handlers::ToStopReadBack(done).IsConfirmed());
}

KB_TEST("read_back: ProvedReply over every status and as_reply, and what the caller then sees") {
  struct Case {
    kb::Status status;
    bool as_reply;
    bool is_reply;  ///< The command succeeds.
    bool confirmed; ///< Of a safe reply with a proof.
  };
  const std::array<Case, 4> cases{{
      {.status = kb::Status::Ok, .as_reply = false, .is_reply = true, .confirmed = true},
      {.status = kb::Status::Ok, .as_reply = true, .is_reply = true, .confirmed = true},
      {.status = kb::Status::BusError, .as_reply = false, .is_reply = false, .confirmed = false},
      {.status = kb::Status::BusError, .as_reply = true, .is_reply = true, .confirmed = false},
  }};
  for (const Case& c : cases) {
    Reply reply{};
    reply.value = 42U;
    reply.safe = true;
    const kb::Result<Reply> r =
        kb::handlers::ProvedReply(reply, ReadBackProof::StatusBits, c.status, 5U, c.as_reply);
    KB_CHECK_EQ(r.IsOk(), c.is_reply);
    const ProvedRead<uint32_t> read =
        kb::handlers::ToProvedRead<uint32_t>(r, [](const Reply& v) noexcept { return v.value; });
    KB_CHECK(read.status == c.status);
    KB_CHECK_EQ(read.detail, 5U);
    KB_CHECK_EQ(read.value, c.is_reply ? 42U : 0U);
    KB_CHECK_EQ(read.IsConfirmed(), c.confirmed);
    const StopReadBack stop = kb::handlers::ToStopReadBack(r);
    KB_CHECK(stop.status == c.status);
    KB_CHECK_EQ(stop.safe, c.is_reply);
    KB_CHECK_EQ(stop.IsConfirmed(), c.confirmed);
  }
}

KB_TEST("read_back: a safe, proved stop whose read failed is Unconfirmed") {
  StopReadBack s{};
  s.safe = true;
  s.proof = ReadBackProof::EnableBit;
  s.status = kb::Status::BusError;
  KB_CHECK(!s.IsConfirmed());
}

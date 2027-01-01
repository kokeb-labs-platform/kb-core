// A poller with a buffer of 257 bytes does not compile.
// EXPECT: Bytes: 1 to 256
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 The kb-core authors
#include "kb/handlers/common/async_poller.hpp"
#include "toy_handler.hpp"

bool Use(kb::iface::host::FakeAsyncI2c& async) {
  kb::handlers::AsyncPoller<kb::iface::host::FakeAsyncI2c, 257U> poller{async};
  return poller.InFlight();
}

// An owner facade with 0 request slots does not compile.
// EXPECT: Depth: 1 to 24 request slots
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 The kb-core authors
#include "toy_handler.hpp"

bool Use(OwnerDomain& domain) {
  kb::handlers::OwnerAccess<Toy<false>, OwnerDomain, 0U> io{domain};
  return io.Create().IsOk();
}

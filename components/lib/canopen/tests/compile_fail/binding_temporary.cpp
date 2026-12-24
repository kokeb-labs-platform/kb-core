// The node keeps a reference to the object dictionary binding and reads it at every start, so a
// temporary binding, gone after the constructor, is refused.
//
// EXPECT: (deleted|use of deleted)
//
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 The kb-core authors
#include "kb/canopen/device_node.hpp"
#include "kb/interfaces/can_controller.hpp"

void Make(kb::iface::CanControllerRef can, kb::iface::CanRxRing<4U>& ring,
          kb::canopen::OdU32Ref object) {
  const kb::canopen::DeviceNode node{
      kb::canopen::NodeConfig{}, can, ring,
      kb::canopen::OdBinding{.identity = {}, .heartbeat_ms = 0U, .manufacturer = object}};
  static_cast<void>(node);
}

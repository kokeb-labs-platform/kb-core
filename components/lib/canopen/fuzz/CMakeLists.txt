# Fuzz target of kb::canopen (components/lib/canopen/fuzz/README.md): the device node over CANopenNode. Only when the
# stack is built (../CMakeLists.txt); like the node tests, its corpus replay runs in the build container and on the CI
# runners and is built, not run, elsewhere (../tests/CMakeLists.txt sets KB_RUN_CANOPEN_NODE_TESTS).
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
kb_add_fuzz_targets(canopen "${CMAKE_CURRENT_SOURCE_DIR}" TARGETS fuzz_canopen_node
  LIBS kb_canopen_stack kb_interfaces_host kb_rtos_backend_none)
if(NOT KB_RUN_CANOPEN_NODE_TESTS)
  set_tests_properties(kb_canopen_fuzz_canopen_node_corpus PROPERTIES DISABLED TRUE)
endif()
if(KB_BUILD_FUZZERS)
  # The input is parsed inside the library, not in the target's own file: without this the fuzzer is blind there.
  # Everything else that links the library needs the sanitizer runtimes then.
  target_compile_options(kb_canopen_stack PRIVATE -fsanitize=fuzzer-no-link,address,undefined
                         -fno-sanitize-recover=all -g -O1)
  target_link_options(kb_canopen_stack INTERFACE -fsanitize=address,undefined)
endif()

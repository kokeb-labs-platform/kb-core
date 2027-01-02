# components/lib/canopen/fuzz/

`fuzz_canopen_node`: the input is a list of operations on one started `DeviceNode` over the host controller: SDO
requests, NMT commands, any other frame (every identifier, 29-bit, remote, a length above 8), rounds after any time,
bus errors, bus-off and lost frames, the answers of the object behind 0x2000, and stops and restarts. It checks that

- `Step` always answers `Ok`, and calls the bound object only from inside itself;
- every frame the node sends is a heartbeat, an SDO reply or an EMCY of this node, with the right length;
- the node is operational only after an NMT start command;
- no frame is lost from the waiting count, and no stack call runs outside the owner context;
- at the end, a restarted node answers SDO uploads, and nothing a master wrote is left in the communication objects.

CANopenNode itself is compiled with the sanitizers and the coverage feedback, so a memory error in the stack is found
too. The target runs in the build container and on the CI runners only, like the node tests
([tests/](../tests/README.md)). `corpus/fuzz_canopen_node/` holds the seeds, replayed as a CTest.

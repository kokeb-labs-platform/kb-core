# components/lib/rtos/tests/

Host tests on the `none` backend (fake clock: at-least sleeps, drift-free periodic waits, bounded try-lock), the
FreeRTOS and ThreadX boundaries over fake kernels, and the threaded suite on the `std::thread` backend, which CI also
runs under ThreadSanitizer (`ci-tsan.yml`).

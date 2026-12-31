# Review of the advisories open on 2026-12-31

Prepared 2026-12-31. Approval: open.

This is the review of the 18 advisories of issue #26 (scan of 2026-12-31), read at osv.dev and in the code: kb-core
`d2d147e`, port-esp32 `0377c95`, port-stm32 `6aaf08a`, ESP-IDF v5.5.6. It says what was changed and what stays open.

**Later on the same day ESP-IDF moved to v5.5.7.** The results below say what that changed. The evidence for cJSON was
read in v5.5.6 and checked again for v5.5.7.

## Result

| Component | Advisories | Exposed through kb-core or the ports | Change | State |
| --- | --- | --- | --- | --- |
| python-devicetree | 13 | No: the affected files are not in this repository | Pin moved from Zephyr v4.5.0 to v4.5.1 | Closed |
| cJSON (in ESP-IDF) | 5 | No call found. A product can be exposed through its own code | None: no release has the fixes | **Open** |
| Mbed TLS (in ESP-IDF) | 23, 2 of them in OSV | Not reviewed one by one | ESP-IDF moved to v5.5.7 with Mbed TLS 3.6.8 | 19 closed, **4 open** |

The scan and the SBOMs first moved to ESP-IDF **v5.5.6**, the release of the container in `ci-exports.yml`. They said v5.5.
`tools/vuln/idf_pin.py` fails when the two differ again. The change has two effects on the list of open advisories:

- **The five cJSON advisories leave it, but they are not fixed.** This page keeps them as open.
- **The Mbed TLS advisories enter it.** They are not in issue #26.

No entry was added to `tools/vuln/reviewed.json`: no advisory here is patched in the version that is pinned, which is
what the review rule asks for.

## cJSON: 5 advisories, open

ESP-IDF v5.5.6 and v5.5.7 hold cJSON `b2890c8d76bb`, four commits after v1.7.19, the newest release.

| Advisory | Affected part | Exposed | Evidence | Fixed upstream | State |
| --- | --- | --- | --- | --- | --- |
| [CVE-2026-29036](https://osv.dev/vulnerability/CVE-2026-29036) | `cJSON_Utils.c`, JSON Pointer in JSON Patch | No call found | C1, C2, C3 | No | Open |
| [CVE-2026-67215](https://osv.dev/vulnerability/CVE-2026-67215) | JSON Patch `add` and `copy`; recursion in `cJSON_Delete` and `cJSON_Duplicate` | No call of JSON Patch found. ESP-IDF's `wifi_provisioning` calls the two recursive functions (C3) | C1, C2, C3 | No fix found | Open |
| [CVE-2026-67216](https://osv.dev/vulnerability/CVE-2026-67216) | `cJSON_Compare` in `cJSON.c` | No call found | C1, C2, C3 | No | Open |
| [CVE-2026-67217](https://osv.dev/vulnerability/CVE-2026-67217) | `cJSON_Utils.c`, `apply_patch` | No call found | C1, C2, C3 | No fix found | Open |
| [CVE-2026-87933](https://osv.dev/vulnerability/CVE-2026-87933) | `cJSON_Utils.c`, `cJSONUtils_MergePatch` | No call found | C1, C2, C3 | On the main branch only (`6d9f2443ab`, 2026-09-16), in no release | Open |

- **C1, own code:** no source file of kb-core, port-esp32 or port-stm32 names cJSON (`git grep -i cjson`: only the
  records of the scan, the licence list and their tests). A GitHub code search in the drivers organisation found
  nothing. port-esp32 does not require the `json` component (`CMakeLists.txt:50-51`).
- **C2, compiled:** yes. ESP-IDF's `components/json/CMakeLists.txt:1-2` compiles `cJSON.c` **and `cJSON_Utils.c`**,
  and our example projects do not limit the components. The code is built into a library, but we found nothing that
  refers to it. A link map was not read.
- **C3, inside ESP-IDF v5.5.6:** one component requires `json`: `wifi_provisioning` (`CMakeLists.txt:42`). Neither it
  nor `protocomm` calls `cJSON_Utils` or `cJSON_Compare`. It does call `cJSON_Duplicate` and `cJSON_Delete`, on data
  it builds itself as far as the call names show. Managed components outside ESP-IDF were not read.
  In v5.5.7 the same component requires `json`, and the two components make the same cJSON calls.

**Why the scan does not list them.** OSV's ranges end with `last_affected` at v1.7.19, and the commit in ESP-IDF is
later. From the commit in v5.5 (`8f2beb57ddad`) to this one, `cJSON_Utils.c` changed in one line, which is another fix (below).
`cJSON_Compare` still recurses in both directions, and the MergePatch fix came later. They stay open here until a cJSON
release has the fixes and ESP-IDF ships it.

**[CVE-2025-57052](https://osv.dev/vulnerability/CVE-2025-57052) is fixed in v5.5.6.** It is an out-of-bounds access
in `decode_array_index_from_pointer` (`cJSON_Utils.c`). It applied to the commit in v5.5, and the scan never listed it:
OSV's range ends at v1.7.18, 13 commits earlier. The fix is upstream commit `74e1ff4994`.

## Mbed TLS: 19 closed, 4 open

ESP-IDF v5.5.6 held Mbed TLS 3.6.7. OSV lists two advisories for it, both fixed in 3.6.8:

| Advisory | Affected part | Severity (upstream) | When it applies, as upstream says | State |
| --- | --- | --- | --- | --- |
| [CVE-2026-115489](https://osv.dev/vulnerability/CVE-2026-115489) | `mbedtls_x509_dn_gets()` | High | The application calls it with a buffer that is not cleared | Closed: 3.6.8 |
| [CVE-2026-115493](https://osv.dev/vulnerability/CVE-2026-115493) | AES and GCM with a software fallback | Medium (the scan computes critical from the CVSS vector) | Processors with speculative execution and AESNI or AESCE | Closed: 3.6.8 |

**The database shows only a part.** The [upstream list](https://mbed-tls.readthedocs.io/en/latest/security-advisories/)
has 22 advisories of November 2026. 21 of them name 3.6.7 as affected; several are rated high and concern TLS. The scan
also listed nothing for 3.6.3, the version in v5.5, which upstream names as affected too. **The scan therefore reads the
upstream list as well since this review**, and finds 23 advisories that name 3.6.7: these 21 and two older ones.

- **Fix:** kb-core now names ESP-IDF v5.5.7 (2026-12-16). It holds Mbed TLS 3.6.8, which fixes 19 of the 23. The other
  four have no fixed release and stay open; the next table has their workarounds.
- **Use:** kb-core, port-esp32 and port-stm32 do not name Mbed TLS in their source. driver-se05x has an optional crypto
  port over its PSA interface, in the examples. A product that uses TLS or certificates of ESP-IDF is exposed as upstream
  describes.

| Advisory without a fixed release | Affected part | Severity (upstream) | Workaround, as upstream says | State |
| --- | --- | --- | --- | --- |
| [CVE-2026-115492](https://mbed-tls.readthedocs.io/en/latest/security-advisories/mbedtls-security-advisory-2026-11-aes-rom-tables/) | Software AES with its tables in flash: the time of the reads can leak the key | Medium | Keep `MBEDTLS_AES_ROM_TABLES` off, or use a hardware AES that is protected against this, or ChaCha20-Poly1305 | Open |
| [CVE-2026-116462](https://mbed-tls.readthedocs.io/en/latest/security-advisories/mbedtls-security-advisory-2026-11-crl-name-matching/) | A certificate revocation list is ignored when it spells the name of the CA differently | Medium | The CA name in the revocation list must have the same encoding as in the certificates | Open |
| [CVE-2025-66442](https://mbed-tls.readthedocs.io/en/latest/security-advisories/mbedtls-security-advisory-2026-03-compiler-induced-constant-time-violations/) | Padding checks that Clang with `select-optimize` makes depend on the data | Low | Build with the usual optimisation options only | Open |
| [2020-09-3](https://mbed-tls.readthedocs.io/en/latest/security-advisories/mbedtls-security-advisory-2020-09-3/) (no CVE) | TLS cipher suites with DHE-PSK can show the length of the key | Low | Treat the length of the pre-shared key as public, or use keys of one length | Open |

Which of the first two applies to a product depends on its configuration and its certificates. For the
first one, ESP-IDF defines `MBEDTLS_AES_ROM_TABLES` for every build (`components/mbedtls/port/include/mbedtls/esp_config.h`)
and uses the hardware AES by default (`CONFIG_MBEDTLS_HARDWARE_AES`), so **a product must not turn the hardware AES off**.
Whether the hardware AES itself is free of this effect was not checked.

## python-devicetree: 13 advisories, closed

| Advisory | Affected part | Exposed | Evidence | State |
| --- | --- | --- | --- | --- |
| [CVE-2026-120020](https://osv.dev/vulnerability/CVE-2026-120020) | TCP sockets: `zephyr/subsys/net/lib/sockets/sockets_inet.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120021](https://osv.dev/vulnerability/CVE-2026-120021) | shell: `zephyr/subsys/shell/shell_ops.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120022](https://osv.dev/vulnerability/CVE-2026-120022) | kernel, Xtensa: `zephyr/arch/xtensa/core/vector_handlers.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120023](https://osv.dev/vulnerability/CVE-2026-120023) | Bluetooth driver: `zephyr/drivers/bluetooth/hci/h4.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120024](https://osv.dev/vulnerability/CVE-2026-120024) | IPv4: `zephyr/subsys/net/ip/utils.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120025](https://osv.dev/vulnerability/CVE-2026-120025) | Bluetooth Classic host: `zephyr/subsys/bluetooth/host/classic/l2cap_br.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120026](https://osv.dev/vulnerability/CVE-2026-120026) | DHCPv4 client: `zephyr/subsys/net/lib/dhcpv4/dhcpv4.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120027](https://osv.dev/vulnerability/CVE-2026-120027) | Bluetooth driver: `zephyr/drivers/bluetooth/hci/h4.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120028](https://osv.dev/vulnerability/CVE-2026-120028) | eSPI system calls: `zephyr/drivers/espi/espi_handlers.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120029](https://osv.dev/vulnerability/CVE-2026-120029) | kernel pipes: `zephyr/kernel/pipe.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120030](https://osv.dev/vulnerability/CVE-2026-120030) | kernel, arm64 MMU: `zephyr/arch/arm64/core/mmu.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120031](https://osv.dev/vulnerability/CVE-2026-120031) | NXP USB device driver: `zephyr/drivers/usb/udc/udc_mcux_*.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |
| [CVE-2026-120669](https://osv.dev/vulnerability/CVE-2026-120669) | QUIC: `zephyr/subsys/net/lib/quic/quic_packet.c` | No | Z1, Z2 | Closed: the pin is v4.5.1 |

- **Z1:** `third_party/python-devicetree/` holds `LICENSE`, `VENDOR.yml` and five Python files
  (`scripts/dts/python-devicetree/src/devicetree` of Zephyr). None of the affected files is among them.
  `tools/kb/dtload.py` loads them on the host; no firmware target uses them.
- **Z2:** `kb dt fetch` takes only the paths of `tools/kb/data/dt/zephyr-paths.txt`: devicetree sources, `dt-bindings`
  headers and eight utility headers. No affected file is among them, and nothing fetched is built.
- **Fixed version:** each of the 13 OSV records has `fixed` at `4e66dbffab0d56bca34990519c5d1cdcc98dcf36`, the commit
  of tag v4.5.1. OSV lists no advisory for that commit.
- **What the move changed:** the five files and `LICENSE` have the same SHA-256 in both tags. Of the paths of
  `kb dt fetch`, only `include/zephyr/dt-bindings/gpio/renesas-ra-gpio-ioport.h` differs; kb-core has no Renesas part.

## Not checked

- A link map of an ESP32 image, so it is not proven that the affected cJSON code is absent from an image.
- Managed components from outside ESP-IDF.
- The Mbed TLS advisories that 3.6.8 fixes, one by one.
- The ESP32 examples of this repository build with the moving branch `release/v5.5` (`app_config.yml`), not with a
  pinned release; `idf_pin.py` compares only the series there.

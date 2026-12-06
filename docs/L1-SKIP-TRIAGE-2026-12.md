# l1_skip triage (2026-12)

78 compilable cases carry `l1_skip: true`. For each of them L1 (compile) and
L2 (runtime) are recorded as **passes** without running, so every model's
verdict on them comes from L0/L3 regex checks alone. On the Claude runs of
record these cases pass at 73–91%, against 23–43% on cases whose firmware
actually runs and has its output checked.

The groups below come from the 2026-04 reference builds
(`results/reference_build_check.json`, `results/reference_build_check_native.json`).
They are stale; re-verify on the Docker host before acting:

```bash
EMBEDEVAL_ENABLE_BUILD=docker uv run python scripts/verify_references_build.py \
    --l1-skip-only -o results/l1_skip_recheck.json
```

| Group | Cases | 2026-04 result | Action |
|-------|-------|----------------|--------|
| A. Reference already builds | 25 | built OK | Drop `l1_skip` once the recheck confirms. |
| B. Devicetree node/alias missing | 21 | `DT_N_*` / `__device_dts_ord_*` undeclared | Add `boards/<board>.overlay` with the node or alias the reference uses. |
| C. Reference code bug | 8 | compile error in `reference/main.c` | Fix the reference; then re-check the L0/L3 checks that were written against it. |
| D. API or module absent from the image | 9 | missing header or Kconfig symbol | `dfu_target.h` is nRF Connect SDK, not upstream Zephyr: re-target or rewrite those prompts. `lfs.h`, PSA protected storage and the Kconfig symbols need the module enabled in `prj.conf` or the image. |
| G. Link error | 11 | `ld returned 1` | Usually a missing `CONFIG_*` in `prj.conf` (BT/network stacks on native_sim need their drivers). |
| E. No 2026-04 record | 3 | not built | Run the recheck. |
| F. Not C | 1 | `main.c` is a Kconfig fragment | Remove `CMakeLists.txt`; the case is static by design. |

## Cases

- **A** (25): ble-004, ble-007, gpio-basic-001, gpio-basic-005, gpio-basic-006, ota-001, ota-002, power-mgmt-001, power-mgmt-002, power-mgmt-003, power-mgmt-006, power-mgmt-007, sensor-driver-001, spi-i2c-001, spi-i2c-003, spi-i2c-005, spi-i2c-006, spi-i2c-008, watchdog-001, watchdog-003, watchdog-004, watchdog-005, watchdog-006, watchdog-007, watchdog-008
- **B** (21): adc-001, adc-002, dma-009, power-mgmt-004, power-mgmt-005, sensor-driver-002, sensor-driver-003, sensor-driver-004, sensor-driver-005, sensor-driver-006, sensor-driver-007, sensor-driver-008, spi-i2c-002, spi-i2c-004, spi-i2c-007, timer-003, timer-006, timer-007, uart-001, uart-002, watchdog-010
- **C** (8):
  - dma-003: ‘struct dma_block_config’ has no member named ‘cyclic’
  - isr-concurrency-003: type defaults to ‘int’ in declaration of ‘K_SPINLOCK_DEFINE’ [-Werror=implicit-i
  - memory-opt-004: too few arguments to function ‘thread_analyzer_print’
  - memory-opt-005: ‘app_partition’ undeclared (first use in this function); did you mean ‘k_mem_par
  - networking-007: incompatible type for argument 7 of ‘dns_resolve_name’
  - networking-008: ‘client.will_topic’ is a pointer; did you mean to use ‘->’?
  - ota-004: 'struct mcuboot_img_header' has no member named 'h1'; did you mean 'h'?
  - storage-012: storage size of ‘info’ isn’t known
- **D** (9):
  - memory-opt-006: Kconfig symbol unavailable
  - memory-opt-008: Kconfig symbol unavailable
  - ota-003: missing zephyr/dfu/dfu_target.h
  - ota-005: missing zephyr/dfu/dfu_target.h
  - ota-006: missing zephyr/dfu/dfu_target.h
  - ota-007: missing zephyr/dfu/dfu_target.h
  - security-005: missing psa/protected_storage.h
  - storage-003: missing lfs.h
  - storage-007: missing lfs.h
- **G** (11): ble-002 (native_sim), ble-005 (native_sim), ble-006 (native_sim), ble-008 (native_sim), networking-004 (native_sim), networking-005 (native_sim), ota-008 (nrf52840dk), power-mgmt-008 (nrf52840dk), pwm-001 (nrf52840dk), security-007 (native_sim), watchdog-002 (nrf52840dk)
- **E** (3): dma-011, dma-012, ota-011
- **F** (1): memory-opt-002

Dropping `l1_skip` changes the case hash, so `--retest-only` will flag the
case. If the prompt is unchanged, re-scoring the archived generations with
`scripts/rescore_run.py` is enough; no new generation is needed.

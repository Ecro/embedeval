# EmbedEval Methodology

## Overview

EmbedEval is a benchmark for evaluating LLM capability in embedded firmware code generation. It measures whether LLMs possess the domain-specific knowledge required to produce correct, safe embedded C code across multiple RTOS platforms and hardware targets.

### Benchmark Statistics

| Metric | Value |
|--------|-------|
| **Total cases** | 309 |
| **Categories** | 29 |
| **Platforms** | 6 (docker_only, esp_idf, native_sim, qemu_arm, stm32_hal, yocto_build) |
| **Difficulty** | 29 easy, 120 medium, 160 hard |
| **Private held-out** | 58 cases (18%) for contamination prevention |
| **Evaluation scenarios** | 2 (generation, bugfix) |
| **Negatives (mutation tests)** | 239 cases, 1717 must_fail mutations |

### Platform Distribution

| Platform | Cases | Categories |
|----------|-------|------------|
| Zephyr RTOS (native_sim) | 145 | gpio-basic, uart, adc, pwm, spi-i2c, dma, isr-concurrency, threading, timer, sensor-driver, networking, ble, security, storage, kconfig, device-tree, boot, ota, power-mgmt, watchdog, memory-opt |
| Zephyr RTOS (qemu_arm) | 8 | (subset of above, board-specific) |
| ESP-IDF | 5 | esp-adc, esp-ble, esp-gpio, esp-i2c, esp-nvs, esp-ota, esp-sleep, esp-spi, esp-timer, esp-wifi |
| STM32 HAL | 5 | stm32-gpio, stm32-uart, stm32-spi, stm32-i2c, stm32-timer, stm32-adc, stm32-dma, stm32-lowpower, stm32-freertos (x2) |
| Linux kernel (docker_only) | 8 | linux-driver |
| Yocto/Embedded Linux | 8 | yocto |

### Difficulty Distribution by Category

| Category | Easy | Medium | Hard | Total |
|----------|------|--------|------|-------|
| adc | 0 | 1 | 1 | 2 |
| ble | 1 | 4 | 6 | 11 |
| boot | 2 | 6 | 5 | 13 |
| can-bus | 0 | 2 | 2 | 4 |
| control-dsp | 0 | 3 | 4 | 7 |
| device-tree | 2 | 4 | 4 | 10 |
| dma | 1 | 3 | 10 | 14 |
| fault-diagnosis | 0 | 2 | 2 | 4 |
| gpio-basic | 2 | 2 | 2 | 6 |
| isr-concurrency | 0 | 3 | 12 | 15 |
| kconfig | 2 | 4 | 4 | 10 |
| linux-driver | 0 | 6 | 12 | 18 |
| linux-userspace | 0 | 3 | 5 | 8 |
| memory-opt | 1 | 5 | 7 | 13 |
| modbus | 0 | 1 | 3 | 4 |
| networking | 1 | 8 | 10 | 19 |
| ota | 1 | 7 | 10 | 18 |
| power-mgmt | 2 | 6 | 5 | 13 |
| pwm | 1 | 0 | 0 | 1 |
| register-driver | 0 | 1 | 4 | 5 |
| security | 0 | 4 | 6 | 10 |
| sensor-driver | 1 | 6 | 7 | 14 |
| spi-i2c | 1 | 9 | 4 | 14 |
| storage | 3 | 5 | 6 | 14 |
| threading | 1 | 5 | 10 | 16 |
| timer | 3 | 7 | 5 | 15 |
| uart | 1 | 2 | 2 | 5 |
| watchdog | 2 | 4 | 6 | 12 |
| yocto | 1 | 7 | 6 | 14 |

---

## System Architecture

### High-Level Component Diagram

```
                         EmbedEval System Architecture
 ┌──────────────────────────────────────────────────────────────────────┐
 │                           CLI (cli.py)                              │
 │  run | validate | list | categories | agent | sensitivity | guide   │
 └─────────┬────────────────────────────────────────────────────┬──────┘
           │                                                    │
           ▼                                                    ▼
 ┌─────────────────────┐                          ┌────────────────────┐
 │   Runner (runner.py) │                          │ Sensitivity        │
 │  - discover_cases()  │                          │ Analysis           │
 │  - filter_cases()    │                          │ (sensitivity.py)   │
 │  - run_benchmark()   │                          └────────────────────┘
 └──────┬───────┬───────┘
        │       │
        ▼       ▼
 ┌────────────┐ ┌──────────────────────────────────────────────────────┐
 │ LLM Client │ │            Evaluator (evaluator.py)                  │
 │ (llm_      │ │                                                      │
 │  client.py)│ │  L0 Static ──► L1 Compile ──► L2 Runtime            │
 │            │ │      │             │              │                   │
 │ 3 modes:   │ │      ▼             ▼              ▼                   │
 │ - mock     │ │  checks/       west build     west build -t run      │
 │ - claude-  │ │  static.py     (Docker/       (native_sim/QEMU)      │
 │   code://  │ │                 local/skip)         │                 │
 │ - litellm  │ │      │             │              ▼                   │
 │            │ │      ▼             ▼         L3 Heuristic            │
 └────────────┘ │  ┌─────────────────────┐         │                   │
                │  │ Failure at any layer │    checks/behavior.py      │
                │  │ halts evaluation     │         │                   │
                │  └─────────────────────┘         ▼                   │
                │                              L4 Mutation             │
                │                              checks/negatives.py     │
                └──────────────────────────────────────────────────────┘
        │
        ▼
 ┌─────────────────────┐    ┌──────────────────────┐
 │  Scorer (scorer.py)  │───►│ Reporter (reporter.py)│
 │  - pass@k (unbiased) │    │ - JSON results        │
 │  - Wilson 95% CI     │    │ - Markdown leaderboard │
 │  - per-category      │    │ - Failure report       │
 │  - per-tier          │    │ - Safe guide           │
 │  - per-reasoning     │    │ - Run archive          │
 │  - layer pass rates  │    │ - Cross-benchmark      │
 └─────────────────────┘    └──────────────────────┘
```

### End-to-End Benchmark Execution Flow

```
 ┌─────────────┐     ┌──────────────┐     ┌─────────────────┐
 │ User invokes │     │ Discover     │     │ Filter cases    │
 │ `embedeval   │────►│ cases from   │────►│ by category,    │
 │  run ...`    │     │ cases/ dir   │     │ difficulty, tier,│
 └─────────────┘     └──────────────┘     │ visibility, date│
                                          └────────┬────────┘
                                                   │
                      ┌────────────────────────────┘
                      │
                      ▼
              ┌───────────────┐
              │ For each case  │◄─────────────────────────────┐
              │ x N attempts   │                              │
              └───────┬───────┘                               │
                      │                                       │
                      ▼                                       │
              ┌───────────────┐                               │
              │ Load prompt   │                               │
              │ + context     │                               │
              └───────┬───────┘                               │
                      │                                       │
                      ▼                                       │
              ┌───────────────┐    ┌──────────────────┐      │
              │ Call LLM      │    │ Extract code from │      │
              │ (model)       │───►│ markdown blocks   │      │
              └───────────────┘    └────────┬─────────┘      │
                                            │                 │
                                            ▼                 │
              ┌─────────────────────────────────────┐        │
              │       5-Layer Evaluation             │        │
              │                                      │        │
              │  L0 Static    → pass/fail            │        │
              │  L1 Compile   → pass/fail/skip       │        │
              │  L2 Runtime   → pass/fail/skip       │        │
              │  L3 Heuristic → pass/fail            │        │
              │  L4 Mutation  → pass/fail             │        │
              │                                      │        │
              │  (failure halts remaining layers)     │        │
              └──────────────┬──────────────────────┘        │
                             │                                │
                             ▼                                │
                    ┌────────────────┐    YES                 │
                    │ Failed at L0/L1│────────┐               │
                    │ & feedback > 0?│        ▼               │
                    └───────┬────────┘ ┌─────────────┐       │
                         NO │          │ Build error  │       │
                            │          │ feedback to  │       │
                            │          │ LLM → retry  │───────┘
                            ▼          └─────────────┘
              ┌───────────────────┐    (up to N feedback rounds)
              │ Append EvalResult │
              │ to results[]     │
              └───────┬──────────┘
                      │
                      ▼
              ┌───────────────┐
              │ Next case/    │───────────────────────┐
              │ attempt       │                       │ All done
              └───────────────┘                       │
                                                      ▼
                                          ┌───────────────────┐
                                          │ Score results      │
                                          │ (pass@k, CI, etc.) │
                                          └─────────┬─────────┘
                                                    │
                                                    ▼
                                          ┌───────────────────┐
                                          │ Generate reports   │
                                          │ - JSON             │
                                          │ - Leaderboard.md   │
                                          │ - Failure report   │
                                          │ - Safe guide       │
                                          │ - Test tracker     │
                                          └───────────────────┘
```

### Per-Case Evaluation Pipeline (Detail)

```
                    Generated Code (string)
                            │
                            ▼
    ┌───────────────────────────────────────────────────┐
    │ LAYER 0: Static Analysis                          │
    │                                                   │
    │  checks/static.py::run_checks(code) → CheckDetail[] │
    │                                                   │
    │  Examples:                                        │
    │  - Required #include headers present?             │
    │  - CONFIG_* symbols correct?                      │
    │  - DT node structure valid?                       │
    │  - ISR function signatures correct?               │
    └──────────────────┬────────────────────────────────┘
                       │ PASS
                       ▼
    ┌───────────────────────────────────────────────────┐
    │ LAYER 1: Compilation Gate                         │
    │                                                   │
    │  Platform dispatch:                               │
    │  ┌─────────────┬──────────────┬──────────────┐   │
    │  │ Zephyr      │ ESP-IDF      │ STM32 HAL    │   │
    │  │ west build  │ idf.py build │ arm-none-    │   │
    │  │ (Docker/    │ (IDF_PATH)   │ eabi-gcc     │   │
    │  │  local)     │              │ (STM32_HAL_  │   │
    │  │             │              │  PATH)       │   │
    │  └─────────────┴──────────────┴──────────────┘   │
    │                                                   │
    │  EMBEDEVAL_ENABLE_BUILD:                          │
    │    docker → Docker container build                │
    │    1/local → Local west build (ZEPHYR_BASE)       │
    │    unset → Skip (auto-pass)                       │
    └──────────────────┬────────────────────────────────┘
                       │ PASS
                       ▼
    ┌───────────────────────────────────────────────────┐
    │ LAYER 2: Runtime Execution                        │
    │                                                   │
    │  west build -t run (native_sim or QEMU)           │
    │  - Timeout: 10s (firmware runs forever)            │
    │  - Timeout is normal: kill + capture stdout        │
    │  - Validate output vs checks/expected_output.txt  │
    │  - HW targets (nrf52840dk etc.) → auto-skip       │
    │  - ESP-IDF / STM32 → auto-skip (no QEMU config)  │
    └──────────────────┬────────────────────────────────┘
                       │ PASS
                       ▼
    ┌───────────────────────────────────────────────────┐
    │ LAYER 3: Static Heuristic                         │
    │                                                   │
    │  checks/behavior.py::run_checks(code) → CheckDetail[] │
    │                                                   │
    │  Check utilities (check_utils):                   │
    │  - Word-boundary matching (has_word, has_api_call) │
    │  - Scope-aware (check_api_in_function,            │
    │    check_qualifier_on_variable)                    │
    │  - Flow analysis (check_return_after_error)        │
    │  - Order checking (check_cleanup_reverse_order)    │
    │  - Cross-platform (check_no_cross_platform_apis)   │
    │  - ISR safety (check_no_isr_forbidden)             │
    └──────────────────┬────────────────────────────────┘
                       │ PASS
                       ▼
    ┌───────────────────────────────────────────────────┐
    │ LAYER 4: Mutation Testing (Meta-Verification)     │
    │                                                   │
    │  checks/negatives.py (9 cases, 18 mutations)      │
    │  - Seeds known bugs into reference code            │
    │  - Verifies L0/L3 checks detect the bug           │
    │  - Proves the benchmark's own checks are sound     │
    └──────────────────┬────────────────────────────────┘
                       │ PASS
                       ▼
                  ┌──────────┐
                  │ ALL PASS │
                  └──────────┘
```

### LLM Client Modes

```
             call_model(model, prompt, context_files)
                            │
              ┌─────────────┼──────────────┐
              │             │              │
              ▼             ▼              ▼
        ┌──────────┐ ┌───────────┐ ┌────────────┐
        │  "mock"  │ │ "claude-  │ │ Any other  │
        │          │ │  code://" │ │ string     │
        │ Returns  │ │           │ │            │
        │ fixed    │ │ claude -p │ │ litellm.   │
        │ test     │ │ --output- │ │ completion │
        │ response │ │ format    │ │ ()         │
        │          │ │ json      │ │            │
        │          │ │           │ │ API keys   │
        │ No API   │ │ Subscrip- │ │ required   │
        │ needed   │ │ tion only │ │ (env vars) │
        └──────────┘ └───────────┘ └────────────┘
              │             │              │
              └─────────────┼──────────────┘
                            ▼
                   ┌─────────────────┐
                   │ LLMResponse     │
                   │ - generated_code│ ← _extract_code() strips ```blocks
                   │ - token_usage   │
                   │ - cost_usd      │
                   │ - duration_s    │
                   └─────────────────┘
```

---

## 5-Layer Evaluation Architecture

EmbedEval evaluates LLM-generated code through five progressively deeper verification layers. Failure at any layer halts evaluation — subsequent layers are marked as skipped.

### Layer 0: Static Analysis

**Purpose:** Catch structural and syntactic issues without compilation.

**Implementation:** Each case provides `checks/static.py` with a `run_checks(generated_code: str) -> list[CheckDetail]` function. Checks include required includes, CONFIG symbol validation, device tree structure, and ISR signature verification.

### Layer 1: Compilation

**Purpose:** Verify that generated code compiles against the target SDK.

**Implementation:** Platform-specific compilation dispatched by metadata:

| Platform | Build Command | Environment Variable |
|----------|---------------|---------------------|
| Zephyr (Docker) | `docker run ... west build` | `EMBEDEVAL_ENABLE_BUILD=docker` |
| Zephyr (local) | `west build` | `EMBEDEVAL_ENABLE_BUILD=1` or `local` |
| ESP-IDF | `idf.py build` | `IDF_PATH` |
| STM32 HAL | `arm-none-eabi-gcc -c` | `STM32_HAL_PATH` |
| Embedded Linux | `linux-build` in `embedeval-linux` | `EMBEDEVAL_ENABLE_BUILD=docker` |
| Skip | Auto-pass | `EMBEDEVAL_ENABLE_BUILD` unset |

All Zephyr compilation uses temporary directories (copied from case files + generated `src/main.c`) to avoid mutating case files. The build directory is shared between L1 and L2.

**Board target selection:** Each Zephyr case declares `build_board` in metadata.yaml (default: `native_sim`); a fragment case's board is its `kconfig_check`/`devicetree_check` board. That board is appended to the LLM prompt (`Target board: {board}`). Non-Zephyr cases get no board line (until 2026-12 every case got one, defaulting to `native_sim`, which contradicted Linux, ESP-IDF and STM32 HAL prompts). L1 compiles every Zephyr case that ships a `CMakeLists.txt` for its board, hardware boards included. L2 executes only boards that run without hardware: `native_sim` and QEMU boards (`qemu_*`, using the QEMU binaries in the Zephyr SDK of the benchmark image). See `scripts/verify_references_build.py` for reference solution build validation.

**L1/L2 scope (verification levels):** How much of a case's grading actually executes is recorded per case as a verification level (`src/embedeval/verification.py`), reported per model in the leaderboard's *Verification Level Breakdown* and per case by `embedeval list` / `embedeval categories`. Of the 251 public cases: 23 are graded statically only (A: Yocto recipes, U-Boot, RAUC and similar text graded by regex; ESP-IDF and STM32 HAL build in Docker since 2026-12-10, embedded Linux since 2026-12-22), 5 still carry `l1_skip` because their reference does not build (B), 119 are built or configured but not run (C: hardware board, `l2_skip`, a Kconfig fragment or devicetree overlay checked against a real board, or an embedded-Linux build), 24 run with only a clean exit checked (D), 6 run with stdout checked against `checks/expected_output.txt` (E), and 74 run a hidden Ztest suite against an interface the prompt names (F). A case is promoted to D/E only when the reference's main path actually executes in the emulated environment; where the emulator sends it straight to an error path (no BT controller, no network interface, no SPI target, a counter-based watchdog that rejects `WDT_OPT_PAUSE_HALTED_BY_DBG`), it stays compile-only.

**Kconfig fragments (`kconfig_check`):** Kconfig and MCUboot cases output a `.conf` fragment. Since 2026-12, L1 configures a stub application with the fragment (`west build --cmake-only`, plus MCUboot itself when `kconfig_check.mcuboot` is set) on the case's `kconfig_check.board` and fails it on any symbol Zephyr's Kconfig rejects: undefined in every tree, not user-configurable, a choice member that lost, malformed text, or an assignment that did not take because a dependency is off. Dependencies that only a board or devicetree can provide (`DT_HAS_*`, `HAS_*`, `SOC_*`…) are exempt. See `src/embedeval/kconfig_check.py`.

**Devicetree overlays (`devicetree_check`):** Device-tree cases output an `.overlay`. Since 2026-12, L1 configures a stub application with it on the case's `devicetree_check.board` and fails it on any `devicetree error`: a syntax error, an undefined label or phandle, a duplicate label, or a node that breaks its binding (undeclared property, wrong cell count, missing required property, `pinctrl-names` not matching the `pinctrl-N` states). Whether the description is *true* for the hardware (pins, DMA request lines, which clock is enabled) is left to the L3 checks. See `src/embedeval/devicetree_check.py`.

**Hidden tests (`checks/ztest/`):** Since 2026-12, a case can grade runtime behaviour with a Ztest suite the model never sees. The prompt names an interface (functions with exact signatures, a global the tests read, or a hook the code must call); the suite is linked into the submission's own firmware, with the submission's `main()` renamed `embedeval_app_main()` because Ztest supplies `main` (a test that needs `main()`'s setup starts it in a thread). L2 passes only if every hidden suite reports success before the timeout; a missing or mis-declared interface fails to build, at L1. Each suite ships seeded bugs (`checks/ztest_negatives.py`) that `scripts/verify_hidden_tests.py` proves the suite catches, and the reference must pass. This replaces stdout keyword matching, which graded wording rather than behaviour. See `src/embedeval/ztest_harness.py`.

**Memory errors (AddressSanitizer):** Since 2026-12-22, a case that runs on native_sim is built with `CONFIG_ASAN=y`, and any AddressSanitizer report during the run fails L2 (`no_memory_error`). An off-by-one write usually lands in a neighbouring variable, so nothing else notices it: of 41 references seeded with a shortened array, a `<=` loop bound or a removed bound check that still passed L0 and L3, 12 broke memory at run time, and 6 of those 12 passed the grader, hidden tests included. UBSan is not used, because it also reports constructs firmware relies on (`1 << 31`). `memory_check: false` in a case's metadata opts out where a Zephyr module does not compile with ASan (one private case); `EMBEDEVAL_ASAN=0` turns it off on a host without libasan. See `evaluator._memory_checked`.

**Embedded Linux (`linux_check`):** Since 2026-12-22, L1 judges kernel-module, userspace, eBPF, udev and systemd answers with the real tools (`docker/linux`): modules compile against the headers of the release the prompt names (5.15 or 6.8) and resolve against its `Module.symvers`; userspace programs link with libgpiod v2 and libsystemd; the rest go through `clang -target bpf`, `udevadm verify` and `systemd-analyze verify`. Nothing is run. Before, these cases auto-passed L1: of 182 seeded compile errors (a dropped argument or a misnamed API in each reference), the regex checks passed 120 (66%). `linux-driver-016`'s own reference called `reset_control_get()`, which neither release has. See `src/embedeval/linux_build.py`.

**Hidden tests (`checks/ztest/`):** Since 2026-12, a case can grade runtime behaviour with a Ztest suite the model never sees. The prompt names an interface (functions with exact signatures, a global the tests read, or a hook the code must call); the suite is linked into the submission's own firmware, with the submission's `main()` renamed `embedeval_app_main()` because Ztest supplies `main` (a test that needs `main()`'s setup starts it in a thread). L2 passes only if every hidden suite reports success before the timeout; a missing or mis-declared interface fails to build, at L1. Each suite ships seeded bugs (`checks/ztest_negatives.py`) that `scripts/verify_hidden_tests.py` proves the suite catches, and the reference must pass. This replaces stdout keyword matching, which graded wording rather than behaviour. See `src/embedeval/ztest_harness.py`.

#### Metadata Field Semantics: `platform` vs `build_board`

Two metadata fields control compilation and runtime behavior:

| Field | Semantics | Example Values | Used By |
|-------|-----------|----------------|---------|
| `platform` | **SDK/toolchain** — which build system and framework | `native_sim` (Zephyr), `esp_idf`, `stm32_hal`, `docker_only`, `yocto_build` | Evaluator: routes to correct compiler backend |
| `build_board` | **Board target** — which hardware target to cross-compile for | `native_sim` (default), `nrf52840dk/nrf52840` | Evaluator: passed to `west build -b <board>` |

These fields are **independent**: a case may use Zephyr SDK (`platform: native_sim`) while targeting nrf52840dk hardware (`build_board: nrf52840dk/nrf52840`). This is not a contradiction — it means "compile with Zephyr for the nrf52840dk board." The `platform` name `native_sim` is a historical artifact from Zephyr's naming convention, not a declaration that the code runs on the simulator.

**Runtime implication:** Cases with `build_board: native_sim` (or none) or a `qemu_*` board execute L2 unless `l2_skip` is set. Hardware boards (nrf52840dk) auto-skip L2 with a pass, which the verification level records as compile-only.

#### Per-Category L1/L2 Layer Applicability

Verification level per category (public cases):

| Category | Cases | Static (A) | l1_skip (B) | Compile only (C) | Run (D) | Run + output (E) | Run + hidden tests (F) | Zephyr boards |
|----------|------:|-----------:|------------:|-----------------:|--------:|-----------------:|-----------------------:|---------------|
| adc | 2 | · | · | · | 1 | · | 1 | native_sim 2 |
| ble | 8 | · | · | 8 | · | · | · | native_sim 8 |
| boot | 11 | 4 | · | 7 | · | · | · | — |
| can-bus | 3 | · | · | · | · | · | 3 | native_sim 3 |
| control-dsp | 5 | · | · | · | · | · | 5 | native_sim 5 |
| device-tree | 8 | · | · | 8 | · | · | · | — |
| dma | 12 | · | · | 4 | 1 | 1 | 6 | native_sim 12 |
| fault-diagnosis | 3 | · | · | · | · | · | 3 | native_sim 3 |
| gpio-basic | 5 | · | · | 1 | 1 | · | 3 | native_sim 3 |
| isr-concurrency | 12 | · | · | 1 | 6 | 1 | 4 | native_sim 12 |
| kconfig | 8 | · | · | 8 | · | · | · | — |
| linux-driver | 16 | · | · | 16 | · | · | · | — |
| linux-userspace | 8 | 1 | · | 7 | · | · | · | — |
| memory-opt | 11 | · | 1 | 2 | 4 | 1 | 3 | native_sim 7, qemu_cortex_m3 1, qemu_x86 1 |
| modbus | 3 | · | · | · | · | · | 3 | native_sim 3 |
| networking | 16 | · | · | 15 | · | · | 1 | native_sim 9 |
| ota | 15 | 6 | · | 7 | · | 2 | · | nrf52840dk 7, native_sim 2 |
| power-mgmt | 9 | · | 1 | 7 | · | · | 1 | nrf52840dk 8, native_sim 1 |
| pwm | 1 | · | · | 1 | · | · | · | nrf52840dk 1 |
| register-driver | 4 | · | · | · | · | · | 4 | native_sim 4 |
| security | 8 | · | · | · | · | · | 8 | native_sim 8 |
| sensor-driver | 10 | · | 3 | 2 | 1 | · | 4 | nrf52840dk 5, native_sim 5 |
| spi-i2c | 12 | · | · | 12 | · | · | · | nrf52840dk 5, native_sim 3 |
| storage | 11 | · | · | 1 | 1 | · | 9 | native_sim 11 |
| threading | 14 | · | · | 2 | 5 | · | 7 | native_sim 13 |
| timer | 11 | · | · | 1 | 2 | 1 | 7 | native_sim 9, nrf52840dk 1 |
| uart | 4 | · | · | · | 2 | · | 2 | native_sim 4 |
| watchdog | 9 | · | · | 9 | · | · | · | nrf52840dk 9 |
| yocto | 12 | 12 | · | · | · | · | · | — |
| **Total** | **251** | **23** | **5** | **119** | **24** | **6** | **74** | |

**Legend:** counts per verification level (see `src/embedeval/verification.py`). "Zephyr boards" counts the build targets of Zephyr cases that ship build files. Regenerate this table from case metadata rather than editing it by hand.

### Layer 2: Runtime Execution

**Purpose:** Execute compiled firmware and detect runtime failures (segfaults, deadlocks, hangs).

**Implementation:** `west build -t run` on native_sim or a QEMU board, stopped by a 10-second `timeout` inside the container. Embedded firmware runs forever (`while(1)` + `k_sleep`), so timeout is the expected exit — the process is killed and captured stdout is validated against `checks/expected_output.txt` keyword lines. A run also fails when stdout contains `>>> ZEPHYR FATAL ERROR`: under QEMU a fatal error halts the CPU and the emulator idles until the timeout, and a fault in a non-essential thread aborts only that thread, so the exit code alone would read both as a clean run. A run also fails when stdout contains `>>> ZEPHYR FATAL ERROR`: under QEMU a fatal error halts the CPU and the emulator idles until the timeout, and a fault in a non-essential thread aborts only that thread, so the exit code alone would read both as a clean run. Hardware-only boards (nrf52840dk, etc.) and ESP-IDF/STM32 cases auto-skip runtime.

**Output validation coverage:** 27 public cases have `checks/expected_output.txt`. Since 2026-12 a keyword must be a string the prompt quotes and the reference prints at runtime (`scripts/generate_expected_output.py --verify-runtime`); see `docs/CHECK-QUALITY-AUDIT-2026-12.md`.

### Layer 3: Static Heuristic

**Purpose:** Verify domain-specific behavioral correctness via pattern analysis.

**Implementation:** Each case provides `checks/behavior.py` with domain-specific checks. Available check utilities include:
- **Word-boundary matching** (`has_word`, `has_api_call`) — prevents substring aliasing
- **Scope-aware checks** (`check_api_in_function`, `check_qualifier_on_variable`) — verifies patterns in correct function scope
- **Flow analysis** (`check_return_after_error`) — verifies error handling has return/goto
- **Order checking** (`check_cleanup_reverse_order`) — verifies cleanup in reverse init order
- **Cross-platform detection** (`check_no_cross_platform_apis`) — catches API contamination
- **ISR safety** (`check_no_isr_forbidden`) — verifies no blocking calls in ISR context

### Layer 4: Mutation Testing (Meta-Verification)

L4 is the layer most likely to draw external scrutiny because L3 uses regex
heuristics rather than full semantic analysis. L4 exists to bound how badly
those L3 heuristics can mislead the leaderboard.

**Purpose.** Verify that the benchmark's own L0/L3 checks catch known bugs.
A check that "passes" generated code that contains a seeded bug is a *check
defect*, not an LLM merit. L4 surfaces these defects so they can be fixed.

**Implementation.** Cases ship `checks/negatives.py` with `must_fail`
mutations (see the Negatives row in the coverage table above for current
counts). Each mutation is a small edit — drop `volatile`, swap lock order,
remove a header, etc. — targeting a specific check. Mutations are authored
against the reference solution, but the evaluator applies them to the
**model's generated code** for the case under evaluation, so L4 measures
check discrimination on the same artifact the leaderboard scored:
1. Applies the mutation to the generated code (`evaluator.py:_run_mutant_checks`).
2. Runs the same L0+L3 checks on the mutated code.
3. Verifies that the targeted check fires.
4. Records each (mutation, check) pair as `pass` (check fired) or `fail`
   (check missed the seeded bug).

**Scoring.** L4 is meta-verification only. **L4 results do not affect the
case pass/fail verdict or per-model pass@1.** A model is never penalized
because the benchmark's checks happened to be sound on its outputs. L4
results are summarized at the *benchmark* level, not the *model* level.

**Why this matters for the leaderboard.** When a model passes a case, L4
tells the reader whether that pass is *trustworthy* (the L3 check was
mutation-tested and held up) or *provisional* (no L4 mutation defends it
yet). L4 coverage skews toward the categories with the weakest pass rates,
where check defects would be most consequential; it does not yet span every
category.

**Skip conditions.** If a mutation does not change the generated code
(structurally different from the reference), that single mutation is
skipped — the benchmark cannot validate a check against code it does not
apply to. If no `negatives.py` file exists, L4 auto-passes with no details.

**Failure mode handled.** If an L3 regex check matches a substring or a
typedef instead of the intended construct, an L4 mutation that *removes*
the intended construct should still cause the check to fire (because the
regex is matching the wrong thing). When L4 catches this, the check is
revised. This was the primary signal for several check rewrites between
v0.0 and v0.1.

---

## Evaluation Scenarios

### Generation (default)

LLM receives a task prompt and must produce complete C source code from scratch. Evaluated through all 5 layers.

```bash
uv run embedeval run --model claude-code://sonnet --cases cases/
```

### Bug Fix

LLM receives buggy code (reference + seeded mutation) and must diagnose and fix the bug. Evaluated through the same checks — fixed code must pass all layers.

```bash
uv run embedeval run --model claude-code://sonnet --cases cases/ --scenario bugfix
```

Bugfix cases are auto-generated from existing `must_fail` mutations. No additional TC authoring required.

### Compiler Feedback Rounds

When `--feedback-rounds N` is set (N > 0), cases that fail at L0 (static) or L1 (compile) trigger a retry loop:

1. Extract error message and failed check details from the failing layer
2. Construct a feedback prompt: original task + error context + "fix the code"
3. Call the LLM again with the feedback prompt
4. Re-evaluate the new code through all layers
5. Repeat up to N rounds or until the case passes

```bash
uv run embedeval run --model claude-code://sonnet --cases cases/ --feedback-rounds 3
```

This measures LLM self-correction capability on compilation/structural errors.

### Multi-Turn Agent Mode

The `agent` command runs cases in a multi-turn conversation loop where the LLM receives evaluation feedback and can iteratively refine its code:

```bash
uv run embedeval agent claude-code://sonnet --cases cases/ --max-turns 5
```

---

## Scoring: pass@k

EmbedEval uses the **unbiased pass@k estimator** from Chen et al. (2021):

```
pass@k = 1 - C(n-c, k) / C(n, k)
```

Where `n` = total samples per case, `c` = correct samples, `C(a,b)` = binomial coefficient.

When `n < k`, falls back to empirical estimate (any correct → 1.0).

### Confidence Intervals

All pass@1 scores include a **95% Wilson interval with the case as the sampling unit** (`src/embedeval/stats.py`). Repeated runs answer the same cases, so 3 runs × 309 cases are not 927 independent trials. The interval uses the *effective* sample size: the number of independent trials with the same variance as the mean of the per-case pass rates, always between the number of cases and the number of samples (Miller 2024, [arXiv 2411.00640](https://arxiv.org/abs/2411.00640)).

To compare two models, use `scripts/compare_models_intersection.py`: it reports the paired per-case difference with its interval, a permutation p-value, and the smallest difference the comparison can detect with 80% power. Overlapping intervals of two models are not a test.

### Refused and Invalid Samples

| Sample | Scored | Reported |
|--------|--------|----------|
| The model refused (`stop_reason: refusal`) | as a failure | refused count, by name |
| No answer: API error, timeout, signed-out CLI | left out | invalid count; `--retest-only` repeats it |
| Another model served the answer (automatic fallback) | left out | invalid count |
| Harness error: Docker could not run, a check crashed | left out | invalid count |

A run stops before the first call when a needed Docker image is missing, and after 10 invalid samples in a row. Until 2026-12-22 all of these counted as FAIL@L0 or FAIL@L1.

Models run at their provider's default sampling settings. Reasoning effort is part of the model name (`claude-code://claude-opus-5-6@high`), so results at different efforts never mix.

### Score Aggregation

Results are aggregated across multiple dimensions:

| Dimension | Implementation |
|-----------|---------------|
| **Per-model** | pass@1, pass@3, pass@5, layer pass rates |
| **Per-category** | pass@1 per category (23 categories) |
| **Per-tier** | pass@1 by evaluation tier (sanity, core, challenge) |
| **Per-reasoning** | pass@1 by reasoning type (api_recall, rule_application, cross_domain, system_reasoning) |
| **Overall** | Best model, total cases, best pass@1 |

### Reporting Outputs

| Output | Description |
|--------|-------------|
| `results/<model>-results.json` | Full benchmark report (JSON) |
| `results/LEADERBOARD.md` | Model comparison, heatmaps, failure distribution |
| `results/runs/<date>_<model>/` | Per-case detailed results archive |
| `results/runs/<date>_<model>/report.md` | Failure analysis with patterns |
| `results/SAFE_GUIDE.md` | Risk-tier guidance for embedded engineers |
| `results/test_tracker.json` | Incremental test state for `--retest-only` |
| `results/TEST_RESULTS.md` | Human-readable test results summary |
| `results/history.json` | Run history for trend tracking |

### Key Metrics

- **pass@1** — first-attempt accuracy (primary metric)
- **pass@5** — multi-attempt capability (shown only with at least 5 samples per case)
- **95% CI** — statistical confidence on pass@1
- **Embed Gap** — EmbedEval pass@1 minus HumanEval pass@1 (cross-benchmark positioning)

---

## Contamination Prevention

### Private Held-Out Set

48 private cases are maintained in a **separate repository** (`embedeval-private`) to prevent contamination through LLM training data exposure:

```bash
# Include private cases in benchmark run
uv run embedeval run --model claude-code://sonnet \
    --cases cases/ \
    --private-cases ../embedeval-private/cases/ \
    --include-private
```

Default benchmark runs evaluate only the 179 public cases. The `--include-private` flag enables the full 227-case evaluation. Visibility filtering is enforced at the runner level: without `--include-private`, cases with `visibility: private` in metadata are excluded.

### Temporal Cutoff

Each case has `created_date` in metadata. The `--after-date` filter enables temporal analysis against model training cutoffs.

### Incremental Retesting

The `--retest-only` flag uses content-hash-based change detection to only re-run cases that have been modified since the last benchmark run, enabling efficient iteration after TC updates.

---

## Analysis Tools

### Prompt Sensitivity Analysis

Measures benchmark robustness to prompt phrasing variations.

```bash
uv run embedeval sensitivity claude-code://sonnet --sample 30 --variants 3
```

Three deterministic variant strategies:
1. **Reorder** — reverse requirement bullet order
2. **Rephrase** — swap imperative verbs (Write->Implement)
3. **Remove** — strip "Output ONLY" instructions

Robustness score: 1.0 (all variants agree) to 0.0 (all disagree).

### IRT Difficulty Calibration

Estimates empirical difficulty from multi-model results.

- **Difficulty (b):** `1 - empirical_pass_rate` (higher = harder)
- **Discrimination (a):** Std dev of per-model pass rates (higher = better differentiator)
- **Label validation:** Compares assigned easy/medium/hard vs empirical thresholds (>80% / 40-80% / <40%)
- **Floor/ceiling detection:** Cases all models pass (too easy) or all fail (broken)

### Ablation Study

Measures contribution of each evaluation layer to discriminative power.

| Configuration | Layers |
|---------------|--------|
| L0 only | Static analysis |
| L0 + L3 | Static + heuristic (current default without Docker) |
| L0 + L1 | Static + compile |
| L0 + L1 + L3 | Static + compile + heuristic |
| Full (L0-L4) | All layers |

Layer contribution = delta between configurations (e.g., `L0_rate - L0+L3_rate`).

### Failure Taxonomy

Automated classification of LLM failures into 8 patterns:

| Pattern | Description |
|---------|-------------|
| `happy_path_bias` | Error path cleanup missing |
| `semantic_mismatch` | Compiles but wrong HW semantics |
| `resource_imbalance` | Alloc without free |
| `order_violation` | Init/register/use order wrong |
| `cross_platform` | Wrong platform API used |
| `api_hallucination` | Non-existent API called |
| `missing_safety` | Forbidden API in ISR, missing guards |
| `unknown` | Unmapped check failure |

Classification uses majority voting across failed checks with confidence scoring.

### Safety Guide Generation

Aggregates benchmark results across all models and runs to produce risk-tier guidance:

| Risk Tier | Pass Rate | Recommendation |
|-----------|-----------|----------------|
| Critical | <50% | Do not trust — write manually or review every line |
| Caution | 50-79% | Use as starting point only, expert review mandatory |
| Moderate | 80-89% | Spot check safety-critical patterns |
| Reliable | 90%+ | Standard code review sufficient |

```bash
uv run embedeval guide --results results/
```

---

## Case Structure

Each case directory contains:

```
cases/<category>-<number>/
  metadata.yaml       # Pydantic-validated metadata (id, category, difficulty, platform, etc.)
  prompt.md            # LLM task prompt
  reference/main.c     # Verified correct solution
  checks/static.py     # L0 static analysis checks
  checks/behavior.py   # L3 behavioral heuristic checks
  checks/negatives.py  # (9 cases) Mutation tests for meta-verification
  context/             # Additional context files (optional)
  CMakeLists.txt       # Zephyr build file (Zephyr cases)
  prj.conf             # Zephyr Kconfig (Zephyr cases)
```

### Design Principles

1. **Self-contained** — No external dependencies beyond SDK Docker images
2. **Reference required** — Every case has a verified reference solution
3. **Deterministic** — All checks produce deterministic pass/fail (no LLM-as-judge)
4. **Implicit knowledge** — Prompts describe functional requirements without giving away safety patterns

---

## How EmbedEval Differs from Related Work

| Dimension | HumanEval | SWE-bench | EmbedAgent (ICSE'26) | EmbedEval |
|-----------|-----------|-----------|----------------------|-----------|
| **Domain** | General Python | Python SWE | Arduino/ESP32/RPi | Zephyr/ESP-IDF/STM32/Linux |
| **Cases** | 164 | 2,294 | 126 | 227 (179 public + 48 private) |
| **Platforms** | 1 | 1 | 3 | 6 |
| **Scenarios** | 1 | 1 | 3 | 2 + feedback + agent |
| **Verification** | assert | pytest | Wokwi sim | 5-layer (static + compile + runtime + heuristic + mutation) |
| **Contamination** | None | PR-based | HW combinations | Separate private repo + temporal cutoff |
| **Scoring** | pass@k | % resolved | pass@1 | pass@k (unbiased) + 95% CI + Embed Gap |
| **Unique** | — | — | Circuit design | Implicit Knowledge Gap, 4-Level Model, Safety Guide |

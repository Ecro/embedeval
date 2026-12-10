# EmbedEval

Professional-grade LLM benchmark for embedded firmware development (Zephyr RTOS, FreeRTOS, ESP-IDF, STM32 HAL, Linux kernel drivers, Yocto/Embedded Linux).

## Project Context

- **Vault Project:** embedeval
- **Repository:** /home/noel/embedeval
- **TODO Sync:** Enabled
- **GitHub:** https://github.com/Ecro/embedeval
- **Private Cases:** https://github.com/Ecro/embedeval-private (48 held-out TCs)

## Tech Stack

| Layer | Technology | Version |
|-------|-----------|---------|
| Language | Python | 3.12+ |
| Package Manager | uv | latest |
| LLM Client | litellm | latest |
| CLI | typer | latest |
| Models | pydantic | v2 |
| Container | Docker | latest |
| Target SDKs | Zephyr RTOS, FreeRTOS, ESP-IDF, STM32 HAL, Linux kernel, Yocto | various |
| CI | GitHub Actions | - |

## Project Structure

```
embedeval/
├── src/embedeval/       # Core library
│   ├── models.py        # Pydantic models (EvalResult, BenchmarkReport, etc.)
│   ├── evaluator.py     # 5-layer evaluation pipeline (L0-L4)
│   ├── runner.py        # Benchmark runner orchestration
│   ├── scorer.py        # Score aggregation (pass@1, pass@5, layer rates)
│   ├── reporter.py      # JSON + Markdown report generation
│   ├── llm_client.py    # LiteLLM wrapper with retry logic
│   └── cli.py           # Typer CLI (run, list, validate, report)
├── cases/               # Public test cases (179 TCs)
│   ├── kconfig-001/
│   ├── device-tree-001/
│   └── isr-concurrency-001/
│                        # Private cases in separate repo: ../embedeval-private/cases/
├── tests/               # pytest test suite
├── docs/                # METHODOLOGY.md, CONTRIBUTING.md
└── .github/workflows/   # CI, case validation, benchmark dispatch
```

## Commands

| Command | Purpose |
|---------|---------|
| `uv run pytest` | Run all tests |
| `uv run ruff check src/ tests/` | Lint |
| `uv run ruff format src/ tests/` | Format |
| `uv run mypy src/` | Type check |
| `uv run embedeval --help` | CLI help |
| `uv run embedeval list --cases cases/` | List cases (with verification level) |
| `uv run embedeval leaderboard --cases cases/ --private-cases ../embedeval-private/cases/` | Rebuild LEADERBOARD.md from tracker (no run) |
| `uv run embedeval validate --cases cases/` | Validate cases |
| `uv run embedeval run ... --private-cases ../embedeval-private/cases/ --include-private` | Include private cases |

## Available Workflow Commands

- `/research` - Gather best practices, explore options
- `/myplan [task]` - Analyze, design, and plan implementation
- `/execute [task]` - Implement and test
- `/review [task]` - Code review and quality check
- `/wrapup [task]` - Finalize, commit, PR, and complete

## Documentation Auto-Sync (MANDATORY)

**At `/wrapup` or before any commit that changes `cases/`, `src/`, or `tests/`:**

```bash
uv run python scripts/sync_docs.py
```

This auto-updates:
- `docs/METHODOLOGY.md` — TC count, platform/difficulty distribution, negatives count
- `README.md` — test count, module count, case count, insights count

**Always commit the updated docs together with code changes.**

If `sync_docs.py` output shows "already up to date", no action needed.

## 29 Evaluation Categories

Platform-agnostic: `gpio-basic`, `uart`, `adc`, `pwm`, `spi-i2c`, `dma`, `isr-concurrency`, `threading`, `timer`, `sensor-driver`, `networking`, `ble`, `security`, `storage`

System-level: `kconfig`, `device-tree`, `boot`, `ota`, `power-mgmt`, `watchdog`

Platform-specific: `yocto`, `linux-driver`, `linux-userspace`, `memory-opt`

Added 2026-12 (graded by hidden Ztest suites on native_sim): `can-bus`, `modbus`, `control-dsp`, `fault-diagnosis`, `register-driver`

## 5-Layer Evaluation Architecture

- **L0 Static**: Pattern matching, required includes, structure checks
- **L1 Compile**: Docker-based SDK compilation (west build, idf.py, make)
- **L2 Runtime**: QEMU/native_sim execution with timeout
- **L3 Behavioral**: Output validation against expected patterns
- **L4 Mutation**: Robustness testing with code mutations

## Boundaries

- NO placeholder code or TODO comments
- NO skipping tests
- NO adding dependencies without justification
- All new test cases must include reference solutions that pass all layers

## Quality Gates (MANDATORY before commit)

1. **Self-review `git diff`** — Read every changed line before committing. Check:
   - API contracts: does the function I'm calling return what I expect?
   - Redundant calls: am I calling a function that was already called upstream?
   - Edge cases: what happens with empty input, None, malformed data?

2. **New feature = new tests** — Every new CLI option, module, or code path needs at least 3 tests:
   - Happy path
   - Edge case (empty, None, boundary)
   - Error case (invalid input, timeout)

3. **Check function signatures before calling** — Read the function definition before using it.
   Don't assume what it returns. Don't wrap it in "defensive" double-processing.

## Pre-commit Hook (one-time setup per clone)

CI's Lint job (`ruff format --check src/` + `ruff check src/`) is mirrored in
`.githooks/pre-commit`. Activate it once per clone:

```bash
git config core.hooksPath .githooks
```

`core.hooksPath` is a local-only git config, so it is **not** inherited on clone
— every fresh clone must run the command above, or CI will keep catching
format drift after push.

## Learned Corrections

### 2026
- 2026-12-10: [embedeval] **Changing the task format did not discriminate either: Sonnet 5.5 passed 66/66 on 22 fix / implicit / extend cases** (bug reports with two independent bugs, operating conditions instead of listed safeguards, modules added to a project whose headers carry the conventions), though their authors expected several to trip strong models. At single-file scale the benchmark has hit this model's ceiling; the cases were written by Claude agents, so they may only contain traps Claude can imagine. Before building more cases to "make it harder", measure a weaker model or another family on them, or change the scale (multi-thousand-line codebases, agentic debugging). Mechanics added: `task_format` in metadata (results and leaderboard report it); `_prepare_build_dir` copies `context/*.c|*.h` into `src/`, so an extend case's provided modules build with the answer and a fix case's `context/main.c` is replaced by it. A valid answer using `k_poll()` failed only because the case's `prj.conf` lacked `CONFIG_POLL` — check the prj.conf against every kernel facility a correct answer may reach for.
- 2026-12-10: [embedeval] **New domains with explicit prompts did not discriminate: Sonnet 5.5 passed 59/60 answers on 20 new hidden-test cases** (CAN/ISO-TP/DBC, Modbus RTU/TCP, PID/Q15 FIR/EMA, Cortex-M fault decoding, register drivers against simulated peripherals), even with tests probing boundaries, rounding, byte order and W1C rules. Its remaining failures are toolchain/SDK surface (Kconfig, clock macros, a `sign_extend()` clashing with `sys/util.h`), not domain knowledge. Coverage cases are still worth having, but to discriminate, change the task format (implicit requirements, edit/debug existing code, multi-file). Authoring recipe that worked: platform functions the hidden suite implements (register accessors, `spi_xfer`, motor model) so the suite is a behavioural model of the hardware; `CONFIG_SYS_CLOCK_TICKS_PER_SEC=10000` (native_sim's 100 Hz tick breaks ms-level timeouts); `CONFIG_NATIVE_SIM_SLOWDOWN_TO_REAL_TIME=n` in `ztest.conf` for long simulated waits; CAN loopback delivers frames only in `CAN_MODE_LOOPBACK` and RTR needs `CONFIG_CAN_ACCEPT_RTR`; two deliberately different correct solutions per case must pass before the case ships.
- 2026-12-10: [embedeval] **Real builds for ESP-IDF and STM32 caught no held-out violation the regexes had missed** (ESP-IDF 34.6% → 34.6% of 130, STM32 45.5% → 45.5% of 132). Before, both auto-passed L1/L2 because no run had `IDF_PATH`/`STM32_HAL_PATH`; now `EMBEDEVAL_ENABLE_BUILD=docker` builds ESP-IDF in `espressif/idf:v5.4.1` (`esp_idf.py`, 3 cases also run in its QEMU) and STM32 in `embedeval-stm32` (`docker/stm32`, compile + link, no run). Worth having — a correct score needs code that builds — but requirement violations compile and don't crash, so detection needs behavioural checks, not more toolchains. Measure before building more infrastructure. Two traps: the old ESP path wrote the answer into the case directory (`main/main.c`); and an SDK image's version must be stated in the prompt (`runner._target_line`) and match the metadata (`sdk_version` said 5.3 for a 5.4 image).
- 2026-12-10: [embedeval] **Measure the grader on violations it was not hardened against.** The seeded set from the false-pass audit said 68.5%; a held-out set written by agents that never saw the checks (3,223 review-confirmed violations) said 57.8% — about 11 points lower, though safety-rule detection did carry over (78.8% vs 42.5% before the audit). Keep such a set unspent: closing its holes turns it into a training set. Four traps from that round: (1) **blind review verdicts are not ground truth** — of 22 "not a violation" variants the grader rejected, 8 were reviewer mistakes the hidden tests confirmed (dma no_sem_reset, threading-003), so judge each one before relaxing a check; (2) **`l1_skip` can hide a reference that never builds** (power-mgmt-005 used devices it never defined); (3) **`subprocess.run(text=True)` without `errors="replace"` crashes `evaluate()`** when native_sim prints a split UTF-8 byte — every call in `evaluator.py` now passes it (`tests/test_evaluator_decoding.py`); (4) **state-machine checks that scan `case STATE:` text also scan the state-name lookup table** (`switch (s) { case OTA_IDLE: return "OTA_IDLE"; ...}`) — ota-005 read it as the IDLE handler. Strip `case` labels before looking for transitions, accept one-shot flag guards, and when locating "the cleanup after X" take the last occurrence, not the first (power-mgmt-008 stopped at the error branch's `k_timer_stop`).
- 2026-12-09: [embedeval] **A check that passes is not evidence until a seeded bug fails it.** The false-pass audit seeded one violation per explicit prompt requirement into every reference (2,628 in all): 1,402 (53%) passed the whole grader, and a blind-calibrated review found 25 of 776 passing Sonnet 5.5 answers that broke their prompt. Weak spots: rules the regexes never looked at (error paths, ordering inside helpers, ISR-only producers, purging a queue from an ISR), STM32/ESP-IDF cases with no build step, and checks that pass the bug they name. Closing holes: hidden Ztest suites where the case runs, else a regex plus a `negatives.py` entry that fails; run the review-clean stored answers through every new check so it cannot fail correct code. Two traps came up while closing them. (1) **Never run model-generated code on the host from a check** — one agent wrote an ota-004 check that compiled and ran the answer with host `gcc`; it executed untrusted code outside Docker and passed whenever `gcc` was missing. Runtime evidence belongs in L2. (2) **A rule the prompt states ambiguously is not a hole** — ota-009 named `slot_id = FIXED_PARTITION_ID(...)` and asked to "print the slot number", so printing the partition ID was a fair reading; the check was dropped. Also: `check_utils.blank_comments` used to treat `//` inside a string (`"https://..."`) as a comment and blank the rest of the line, which shifted `function_bodies` and `ordered_in_call_flow`; it now skips string and character literals.
- 2026-12-08: [embedeval] **Before reading a case's failures as difficulty, read them.** Stage 5 meant to relabel easy/medium/hard from Sonnet 5.5's pass rates. Of the 37 cases it failed in all 3 runs, 34 were case defects: 12 private references had never built (prompts naming APIs Zephyr lacks — `flash_area_get_size`, nRF Connect SDK `dfu_target`; PM APIs on nRF52, which has no `HAS_PM`; missing DT aliases), 22 were checks or prj.conf. Of 37 cases it passed 1–2 of 3 times, 22 more were defects. Fixing them took the n=3 score from 79.4% to 96.5–97%. Recurring causes, all still present after earlier audits: whole-file offsets instead of `ordered_in_call_flow`, fixed-size text windows or first-`}` regexes instead of `extract_function_body`, unresolved `#define`s and helper arguments, one API variant only (`k_sleep` but not `k_msleep`), checks for things the prompt never asks, and prj.conf missing what valid single-file code needs (UART driver, entropy, `IRQ_OFFLOAD`, `REBOOT`, stack info). Two harness-level traps: `_extract_code` keeps only C-tagged blocks, so a prompt asking for Kconfig lines *and* C silently loses the Kconfig block; and prompts did not state the SDK version, so answers used Zephyr 4.2's two-argument `mqtt_disconnect` against the pinned 4.1 image. Also run `verify_results.py`-style replays only as a preview: a failure fixed at L1 exposes the next one at L3 (3 private cases did exactly that).
- 2026-12-07: [embedeval] **Giving a case a hidden Ztest suite leaves its old L0/L3 regexes fighting the new interface.** In the stage-3 re-score, 20 of 801 Sonnet 5.5 answers passed the hidden suite (or would have) and were failed by regexes that test the same behaviour one implementation's way: literal `K_MSEC(100)` against `#define`d periods (timer-005), whole-file call order when `config_init()` also reads/writes/deletes (storage-008), `k_sem` demanded for a correct mutex+condvar rwlock (private threading-010), `return NULL` / pointer-comparison text for exhaustion and bounds checks (memory-opt-007), `sys_cache_data_flush_and_invd_range` and Zephyr's `barrier_dmem_fence_full` not recognised (dma-005, isr-concurrency-008), unresolved `KEY_BITS` (private security-010). When converting a case, delete or rescope every regex the suite supersedes, and run the stored answers through L0/L3 as well as L1/L2 before re-scoring. Also: adc-001's prompt named `K_MSLEEP`, which Zephyr does not have, so every answer that obeyed it failed L1 in every run; scan the kernel symbols a prompt names against the Zephyr tree.
- 2026-12-07: [embedeval] **`Target board: native_sim` was appended to every prompt that had no `build_board`** — all 75 Linux/ESP-IDF/STM32 HAL/FreeRTOS cases and every Kconfig/devicetree fragment, including kconfig-001 whose prompt names a NUCLEO-F429ZI. `runner._target_board()` now uses `build_board`, else the fragment check's board, else `native_sim`, and returns None (no line) for non-Zephyr cases. Changing it changed ~106 prompts, so their stored generations had to be regenerated. When a check depends on a board, make sure the prompt states that same board.
- 2026-12-07: [embedeval] **Device-tree references were wrong in 7 of 10 cases** and every model scored 100% by repeating them. When the references were merged into a real board devicetree (`devicetree_check`), Zephyr rejected: `int-gpios` on a BME280 (no interrupt pin, so the binding has no such property), a `flash0` label that collides with the SoC's internal flash, `pinctrl-names = "default"` where the board already defines a sleep state, a CAN transceiver child the binding does not allow, and labels no single board has (`can0`, `dma0`, `&rcc` together with `uart0`). One reference also gave `jedec,spi-nor` `size` in bytes; the binding wants bits. Overlays are board-specific: each case now names its board and is judged on it. Check helpers for overlays live in `check_utils` (`dt_node_bodies`, `dt_iter_nodes`, `dt_property_cells`, `dt_int`, `dt_node_status_okay`). Unit addresses are hex without `0x`.
- 2026-12-07: [embedeval] **Regex-graded Kconfig/boot references were wrong in 12 of 21 cases**, and every model "passed" them by repeating the same mistakes — the categories scored ~100% for all four models. Configuring a stub app with each reference (`west build --cmake-only`, plus MCUboot for boot cases) found: symbols Zephyr does not have (`CONFIG_SPI_DMA`, `CONFIG_BT_COEX`, `CONFIG_IMGMGR_VERBOSE_ERR`, `CONFIG_BOOT_IMAGE_NUMBER`), nRF Connect SDK–only symbols (`SECURE_BOOT`, `FW_INFO`, `PCD_APP`, `PM_EXTERNAL_FLASH_*`, `*_CC3XX`), a hidden symbol (`BOOT_ENCRYPT_RSA`), and silently dropped assignments (`BT_MESH` without `BT_OBSERVER`/`BT_BROADCASTER`, `MCUBOOT_IMG_MANAGER` without `FLASH_MAP`, `BOOT_MAX_IMG_SECTORS` with `_AUTO` still on, `LTO` without `ISR_TABLES_LOCAL_DECLARATION`). Zephyr only *aborts* on undefined symbols; unmet dependencies are warnings, so "it built" is not "it's valid" — parse the warnings (`embedeval.kconfig_check`). Never write a config/DT reference from memory: run it through `kconfig_check` (or a real DT build) first. Also: **`../embedeval-private` is one clone shared by every worktree** — editing private metadata from a feature worktree edits the cases a running re-score in main is reading. Stage private edits as copies and apply them between runs.
- 2026-12-07: [embedeval] **Changing a case's `build_board` changes its prompt.** `runner._inject_board_target` appends `Target board: <board>`, so moving a case between nrf52840dk/native_sim/QEMU invalidates every stored generation for it — re-scoring them grades code written for a different prompt. Regenerate those cases (stage 2b regenerated 19 + networking-007, whose prompt text changed), and only re-score cases whose prompt bytes are unchanged (metadata flags, prj.conf, overlays and checks are not part of the prompt).
- 2026-12-07: [embedeval] **`verify_results.py` never runs a reference through L1/L2** — it replays L0/L3 checks only. dma-002's reference segfaulted on native_sim (the prompt fixes a peripheral register at 0x40012400; the DMA emulator memcpy()s from it), so no submission could pass L2 and nobody noticed. After touching boards, overlays, prj.conf or L2 logic, evaluate every executed-level reference with Docker builds. Also: the image's Zephyr SDK already ships QEMU, so L2 runs `qemu_*` boards (thread analyzer is `!ARCH_POSIX`; userspace needs qemu_x86), and a run fails on `>>> ZEPHYR FATAL ERROR` because a QEMU fatal error idles until the timeout (exit 137) and a thread fault on native_sim does not end the process. Promote a case to executed only if the reference's main path runs in the emulator — an emulator that sends it straight to an error path (no BT controller, no netif, no SPI target, counter watchdog rejecting `WDT_OPT_PAUSE_HALTED_BY_DBG`) proves nothing beyond compile.
- 2026-12-07: [embedeval] **Docker build trees leaked into /tmp until it filled, and every build after that "failed to compile".** `west build` in the container writes `build/` as root; `shutil.rmtree(build_dir, ignore_errors=True)` silently left all of them (~13 MB each). After ~600 builds the 7.7 GB `/tmp` tmpfs was full and the n3 re-score recorded six consecutive isr-concurrency cases as FAIL@L1 (`No space left on device`) before dying. `evaluator._remove_build_dir()` now deletes residue from inside a container and logs anything left; `verify_references_build.py` uses it too. Symptoms: a run of FAIL@L1 on cases that passed in earlier runs, `df -h /tmp` near 100%, `ls -d /tmp/embedeval_build_* | wc -l` in the hundreds. Before a long run, check `df -h /tmp`; before trusting a burst of L1 failures, grep their errors for `No space left` (but storage cases print the firmware's own NVS `-ENOSPC`, which is not this).
- 2026-12-06: [embedeval] **L2 `expected_output.txt` keywords must be quoted by the prompt.** They had been generated from the reference's `printk` strings: 60% of keywords appeared nowhere in the prompt, and 14 of Sonnet 5.5's 16 L2 failures (n1) were correct firmware printing the right thing in other words (`HMAC OK` vs demanded `HMAC OK:`). `scripts/generate_expected_output.py` now keeps only prompt-quoted strings the reference prints at runtime (`--verify-runtime` is required to write). Deleting a keyword file drops the case from level E to D — L2 then only proves the firmware didn't crash — so the real fix is hidden Ztest assertions, not a better wordlist. Also: `tests/test_expected_output.py` globbed `cases/*/checks/` and ran **0 tests** after the SDK-bucket migration; a glob-driven suite needs a "discovers ≥ N cases" guard.
- 2026-12-06: [embedeval] **The first round of L3 failures hides a second.** Fixing L2 wording let 10 more Sonnet 5.5 cases reach L3, and all 10 failed there on check artifacts (reference variable names in threading-011/013, `#define`-ed priorities in threading-001, `printk("k_heap_alloc failed")` counted as a call, a `goto fail:` cleanup label invisible to an if-block scan). After fixing any layer, re-diff per-case outcomes and inspect every case whose failing layer *moved*. Order/repetition across helpers: `ordered_in_call_flow()` (with `second_anywhere_after=True` for "also checked later"), `api_called_repeatedly()`, `reached_in_same_loop()`. A check can also pass for the wrong reason — dma-009 `dma_config_after_stop` matched `printk("dma_config failed")`; seed the bug and confirm it fails *before* trusting a pass.
- 2026-12-06: [embedeval] **Never edit `cases/` or `src/` (or `git stash`) while `rescore_run.py` runs** — each run imports the checks fresh, so a mid-run edit silently mixes check versions inside one result set. Do check fixes in between runs, or in a separate worktree. Also, the Dockerfile's `west update ... || true` once produced an image without cmsis-dsp and Nordic blobs; the step now retries and fails loudly. After building the image, run `scripts/verify_references_build.py` before any benchmark.
- 2026-09-09: [embedeval] **L2 leaks a Docker container per runtime case.** `west build -t run` executes firmware that loops forever; `subprocess(timeout=...)` kills only the local `docker run` client, so the container survives. Past ~100 orphans the host OOMs and kills the benchmark mid-run (no checkpointing in `rescore_run.py`, so progress is lost). Fix in place: the container command carries `timeout --signal=KILL <RUNTIME_TIMEOUT>` and exit codes 124/137 count as a normal firmware stop. When adding any long-running container step, put the timeout **inside** the container. Symptom: `docker ps` showing many `west build -t run` containers "Up About an hour", and L2 cases getting slower as the run proceeds.
- 2026-09-09: [embedeval] **Tracker-merged results archive as empty detail stubs.** `_build_comprehensive_results` synthesises the not-re-run cases with `generated_code=""`, and `generate_run_archive` used to write a detail file for each — indistinguishable from a real submission. Copying such a directory into a re-score input set overwrote 219 real details and produced pass@1 10.1% / 223 L0 failures that read as a model collapse. `generate_run_archive` now skips detail files for results with no submission and `rescore_run.py` aborts on one. When assembling a re-score input set from multiple archives, filter on non-empty `generated_code`.
- 2026-09-09: [embedeval] Private held-out slice: **12 of the 48 cases cannot be passed by any model** in the standard `embedeval-zephyr` image — reference solutions fail L1 (nrf52840dk DT aliases absent for sensor-driver-009/010, spi-i2c-009, uart-003; `zephyr/dfu/dfu_target.h` missing for ota-010; link failures for ble-009/010, gpio-basic-010, networking-009, power-mgmt-009, storage-009, isr-concurrency-009). Only 16/28 compilable private cases have a building reference. Run `scripts/verify_references_build.py --cases ../embedeval-private/cases` before reading a private-slice number as capability, and consider `l1_skip` markers.
- 2026-09-08: [embedeval] Running the benchmark on an **aarch64 host** needs `EMBEDEVAL_NATIVE_SIM_BOARD=native_sim/native/64` — the plain 32-bit `native_sim` target aborts at CMake configure ("target native_sim/native/64 instead") because the arm64 Zephyr CI image has no 32-bit toolchain. Two follow-on traps came with the remap: (1) Zephyr resolves board overlays as `boards/<board with / as _>.overlay`, so `boards/native_sim.overlay` is silently ignored for the qualified board and every DT node vanishes — `_alias_native_sim_overlay` copies it to `boards/native_sim_native_64.overlay`; (2) L2's `board != "native_sim"` test classified the remapped board as hardware and **auto-passed runtime for ~60 cases** — use `_is_native_sim_board()`. Symptom to watch for: a model showing 0 L2 failures where another model had ~18.
- 2026-09-09: [embedeval] Check-authoring helpers that came out of the L3 audit (`docs/CHECK-QUALITY-AUDIT-2026-09.md`) — use them instead of hand-rolling: `find_in_code()` for ordering (never `generated_code.find()`; comments read as calls), `find_in_yocto()` for recipes, `ordered_in_same_function()` when helper extraction would invert a whole-file offset comparison, `expand_string_defines()` before matching a literal string argument, `resolve_define()`/`extract_numeric()` for numbers, `has_sleep_call()`/`has_any_api_call()` for API variants. Count call sites (`api\s*\(`) rather than token occurrences — `case FOO:` labels and `printk("foo failed")` inflate counts. Any relaxation needs a seeded bug proving the check still fails; put it in `negatives.py` so the oracle guards it.
- 2026-09-08: [embedeval] L3 (`static_heuristic`) pass rates are **not** model-comparable until the failures are inspected — 8/8 spot-checked cases where opus5 failed L3 but claude-sonnet-5 passed were check artifacts, not code defects. Two recurring root causes: (a) ordering checks using `generated_code.find(...)` on **raw text including comments** invert when a model documents the API in a header comment (ota-001 `check_before_confirm`, power-mgmt-004, ota-006, yocto-006 `no_manual_patch_in_do_compile` tripped by a comment saying "never invoke patch here"); (b) checks demanding a literal idiom reject valid or better variants — `atomic_t`+`atomic_set` instead of `volatile` (dma-008, watchdog-007), `#define` constants instead of literal digits (timer-008 `bounded_loop`), `open(SPI_DEVICE, ...)` instead of `open("/dev/spidev0.0", ...)` (linux-userspace-006). Fix ordering checks with `scope='code_only'` and resolve macros before matching.
- 2026-09-08: [embedeval] `scripts/sync_docs.py` counts cases from `cases/` **plus** `../embedeval-private/cases/`; without the private clone it silently rewrote METHODOLOGY.md to "Total cases 219" and "Private held-out 0 cases (0%)". Since CLAUDE.md mandates running it before every commit that touches `cases/`/`src/`/`tests/`, that regression was one `git commit -a` away from shipping. The script now aborts unless `--allow-missing-private` is passed.
- 2026-09-09: [embedeval] A **partial run silently guts per-check data for that model**. `publish_run_results` merges the run with the tracker via `_build_comprehensive_results`, which synthesises the not-re-run cases from stored `passed`/`failed_at_layer` — the tracker holds **no CheckDetails**, so the synthesised EvalResults carry empty `layers[].details`. Everything derived from check details is then rebuilt from only the cases that actually ran: `per_check_stats` in `<model>-results.json` + `summary.json` (opus5: 2204 → 540 entries) and `results/LEADERBOARD_PER_CHECK.md` (3084 → 588 rows). pass@1 / category / tier / layer aggregates are fine — those come from `passed`, which the tracker does store. This hits any `--retest-only` or `--visibility`-filtered run, not just this one. Until the tracker stores check details, after a partial run **merge the prior full run's per-check data back in** (the slices are disjoint case sets, so `total_runs`/`fail_count` are additive and `failing_tc_ids` unions). Symptom to watch for: `<model>-results.json` shrinking by thousands of lines in a run that added cases.
- 2026-09-08: [embedeval] `claude -p --output-format json` returns a single result **object** (CLI 2.1.x), not the list of events the parser assumed. Iterating a dict yields key strings → `AttributeError: 'str' object has no attribute 'get'`, which the runner's blanket `except Exception` converted into a silent FAIL@L0 for *every* case — a benchmark run that burns real API spend and reports 0% instead of crashing. `_parse_claude_code_json` now accepts both shapes and flags `is_error`/non-success `subtype` for retry. Lesson: any provider-output parser needs a unit test pinning the payload shape (there were none for `_call_claude_code`), and a run whose first ~10 cases all fail at the same layer must be killed and diagnosed, not left running.
- 2026-04-19: [embedeval] udev rule keys `ATTR{foo}` (singular) and `ENV{foo}` are DUAL-USE — they support both `==` match AND `=`/`+=` assignment (writing to sysfs attribute / setting env var). `ATTRS` (plural, walks parent chain) is strictly match-only — the kernel cannot write to a parent device attribute. Any match-only-vs-assign-only classification helper must exclude dual-use keys. Prior incident: Phase B `_UDEV_MATCH_ONLY_KEYS` initially included `ATTR`, causing false positives on valid `ATTR{brightness}="200"` style rules until `/review` caught it.
- 2026-04-19: [embedeval] TC prompts must NOT state byte counts / struct sizes / numeric constants that the reference implementation doesn't actually match. Writing "Push a 48-byte event struct" when the reference declares a ~24-byte struct produces a silent spec/reference drift — discriminating value is lost either way (LLM matching the reference fails the stated spec; LLM matching the spec fails the check). Either verify the numeric claim matches the reference, or phrase the requirement qualitatively + add a field-completeness check. Prior incident: linux-userspace-008 prompt claimed "48-byte" but reference was 24 bytes; fix was to drop the numeric claim and add `event_struct_has_pid_and_comm_fields` check.
- 2026-04-19: [embedeval] TC check regexes must NOT hardcode variable names from the reference. Extract the LHS from the assignment pattern (`(\w+)\s*=\s*kmalloc\(`) and then search with that captured name — never inline the reference's variable letter (`r`, `dev`, `priv`, `e`, `task`). A correct LLM submission using `rec`, `record`, `entry`, `event`, `t` silently fails checks that anchor on the reference spelling. **Recurring incidents**: linux-driver-009 (`isr_null_checks_alloc_result` hardcoded `r`), linux-userspace-007 (`error_propagation_r_lt_0` hardcoded `r`), linux-userspace-008 (`ringbuf_reserve_null_checked` hardcoded `e`, `no_raw_task_struct_deref` hardcoded `task`) — all caught only by `/review`. When authoring any check that matches `<var>->` / `if (!<var>)` / `if (<var> < 0)`, extract the LHS first via `(\w+)\s*=\s*<factory-call>`; don't inline a single-letter anchor.
- 2026-04-19: [embedeval] Implicit-prompt discipline — prompts authored for TC families that measure the 35%p explicit/implicit gap must NOT name target APIs (`devm_kzalloc`, `IRQF_ONESHOT`, `kthread_run`, `workqueue`, `INIT_WORK`, `IS_ERR`, `PTR_ERR`, `GFP_ATOMIC`). Describe the behavior / constraint / kernel facility class instead. Yocto recipes (directive-heavy: PACKAGECONFIG, FILESEXTRAPATHS, BBFILE_COLLECTIONS) and DTS preamble (`/dts-v1/;`) are category-level exempt — the directive names ARE the language surface being tested. Prior incident: 4 linux-driver TCs shipped with API names in prompts (015 named `devm_kzalloc` + `devm_platform_ioremap_resource` outright) until `/review` caught the violation.
- 2026-04-19: [embedeval] Public TC references/prompts/checks must NOT carry vendor prefixes from `~/EDGE/sources/meta-qcells-*` (the local BSP layer) into `cases/`. Use neutral identifiers like `vendor,*` or `embedeval,*` for DT compatible strings and driver names. Prior incident: linux-driver-013 pilot shipped `qcells,example-sensor` DT compatible + `qcells-example-sensor` driver name into public repo until `/review` caught it. Kernel/Yocto *versions* may track the user's BSP (5.15, kirkstone) — only *namespaces* must stay neutral.
- 2026-04-19: [embedeval] `scoped_contains` default scope is `stripped` (strips comments AND string literals), NOT what REQ-03 scope migration wants. When converting `"x" in generated_code` to `scoped_contains`, ALWAYS pass `scope='code_only'` explicitly — otherwise `#include "driver/gpio.h"` and similar patterns that match inside string literals break silently.
- 2026-04-19: [embedeval] `cases/` is now 2-level: `cases/<sdk>/<case-id>/metadata.yaml` with 5 SDK buckets (zephyr, embedded-linux, freertos, esp-idf, stm32-hal). Use `embedeval.runner.iter_case_dirs(cases_root)` in scripts instead of `cases_root.iterdir()`; the helper walks both SDK buckets and the legacy flat layout for transitional safety. Every `metadata.yaml` carries a required `sdk:` field matching its parent bucket dir.
- 2026-04-19: [embedeval] SDK-bucket migration rewrote every `metadata.yaml` (added `sdk:`, reordered keys). This changes `case_git_hash` for all 185 public + 48 private cases, so the first post-migration `--retest-only` run will flag 100% of cases for retest regardless of tracker state. Intentional — the hash reflects the new on-disk bytes. Callers managing API spend should expect one full re-run and can re-snapshot the tracker with a plain `run` on a cheap model first.
- 2026-04-19: [embedeval] `strip_comments` is C-specific and mis-treats `file://`, `git://`, `http://` in Yocto .bb refs as `//` line comments, silently deleting identifiers after the URL. Use `scope='raw'` for Yocto cases; .bb files use `#` comments which strip_comments doesn't touch anyway.
- 2026-04-19: [embedeval] Run-scoped artifacts (per_check_metrics.json, per-model details) MUST go under `run_dir/` not `output_dir/` — an n=3 benchmark invocation silently overwrites flat-root artifacts, clobbering n1 and n2 data. Contract consumers like Hiloop rely on `runs/<dir>/<artifact>` path convention.
- 2026-04-18: [embedeval] Context pack "harmful" effects are 2-class — real attention trade-off vs benchmark check brittleness. N=14 Haiku trade-off analysis: 1/2 harmful cases were dma_config vs dma_configure (valid API variants the check rejects), not actual capability degradation. Always inspect generated code before concluding pack hurt; check brittleness can masquerade as pack failure. See REVIEW-context-quality-mode Addendum 2.
- 2026-04-18: [embedeval] Context pack effect on LLM is NOT uniformly positive — empirical Haiku 5-TC × n=3 showed cases with +100pp, −100pp, and 0pp swings (mechanism: pack adds missing principles in some cases, distracts attention from structural correctness in others). Don't assume "expert > bare" in docs/UX; surface per-case effect direction explicitly. R8 in PLAN-context-quality-mode.md.
- 2026-04-18: [embedeval] Pydantic v2 plain `@property` is NOT serialized by `model_dump_json()` — use `@computed_field` + `@property` for derived fields exposed in JSON output. Plain `@property` works in code but silently drops from JSON, breaking CI integrations.
- 2026-04-18: [embedeval] When adding an optional CLI flag (e.g. `--context-pack`), audit ALL scenario branches AND every other subcommand for plumbing gaps. `run --scenario bugfix` and `agent` both silently dropped the flag in initial PR; fix is to either thread it through or reject the combination at the CLI boundary, never accept-and-ignore.
- 2026-03-30: [embedeval] L1/L2 must skip for non-compilable cases (no CMakeLists.txt) — kconfig/device-tree/boot/yocto generate config fragments, not C code
- 2026-03-30: [embedeval] L4 mutation lambdas must not hardcode literal values from reference — LLM may use #define macros instead
- 2026-03-30: [embedeval] Build error logs: extract `error:` lines first, then tail — raw truncation loses the actual compiler diagnostics
- 2026-03-29: [embedeval] Check regexes must accept API variants (k_msleep=k_sleep, printf=printk=LOG_*) — use shared check_utils utilities
- 2026-03-29: [embedeval] Check regexes must resolve #define macros — use extract_numeric/resolve_define, not bare \d+ patterns
- 2026-03-29: [embedeval] Use find("func(") not find("func") — avoids matching typedefs like esp_timer_create_args_t
- 2026-03-29: [embedeval] Content hashing must use file bytes, not st_mtime — mtime resets on git clone
- 2026-03-26: [embedeval] call_model() already extracts code — don't call _extract_code() again on generated_code
- 2026-03-26: [embedeval] L0 check failures have error=None, details in .details — must include failed check details in feedback prompts
- 2026-03-26: [embedeval] String date comparison needs format validation — use date.fromisoformat() before comparing
- 2026-03-25: [embedeval] Docker Zephyr CI image has toolchain only, not Zephyr source — need west init + west update
- 2026-03-25: [embedeval] native_sim has no DMA/WDT/sensor nodes — need DT overlays or nrf52840dk board target
- 2026-03-24: [embedeval] L3 "behavioral_assertion" is actually regex pattern matching — renamed to "static_heuristic"

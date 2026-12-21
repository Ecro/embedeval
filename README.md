# EmbedEval

[![CI](https://github.com/Ecro/embedeval/actions/workflows/ci.yml/badge.svg)](https://github.com/Ecro/embedeval/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue)]()
[![Cases](https://img.shields.io/badge/cases-309-orange)]()
[![Tests](https://img.shields.io/badge/tests-3912-green)]()

**LLM Embedded Domain Knowledge Probe** — Do LLMs actually understand embedded firmware, or do they just pattern-match?

EmbedEval measures whether LLMs possess the **implicit domain knowledge** to write safe embedded C code. It covers Zephyr RTOS, ESP-IDF, STM32 HAL, FreeRTOS, Linux kernel drivers, and Yocto recipes across 309 test cases (219 public + 48 private held-out).

![pass@1 heatmap by category](assets/launch/heatmap.png)

Unlike [HumanEval](https://github.com/openai/human-eval) or [SWE-bench](https://www.swebench.com/) which test general coding, EmbedEval tests knowledge that only embedded engineers would have: interrupt safety, cache coherency, DMA alignment, power management, and real-time constraints — **without telling the LLM what to check**.

[Live leaderboard](https://huggingface.co/spaces/ecro/embedeval) · [Methodology](https://github.com/Ecro/embedeval/blob/main/docs/METHODOLOGY.md) · [Roadmap](https://github.com/Ecro/embedeval/blob/main/ROADMAP.md) · [Contribute](https://github.com/Ecro/embedeval/blob/main/docs/CONTRIBUTING.md)

Result write-ups are published on [EdgeLog][edgelog], the maintainer's embedded and edge engineering blog. Start with [what the firmware benchmark actually measured][benchmark], then [what breaks outside the function][patterns].

<!-- Reference-style on purpose. Inline links put the URL next to a closing
     paren, and crawlers that read this file raw (not the rendered page) grab
     the punctuation too, then request /blog/<slug>/). Reference definitions
     end at a newline, so there is nothing to over-grab. -->

[edgelog]: https://edgelog.dev/
[benchmark]: https://edgelog.dev/blog/llm-firmware-benchmark/
[patterns]: https://edgelog.dev/blog/llm-firmware-failure-patterns/

---

## Key Insight: The Implicit Knowledge Gap

Most benchmarks tell the LLM exactly what to do. EmbedEval tells the LLM **what** to build but not **how** to make it safe:

```
Prompt:  "Implement DMA transfer from src to dst buffer.
          Use a callback to signal completion."

What an embedded engineer knows (not in prompt):
  - Buffer must be cache-line aligned (__aligned(32))
  - Cache flush before DMA start
  - Cache invalidate after DMA complete
  - Completion flag must be volatile (shared with ISR)
  - Flag checked AFTER synchronization, not before
```

**Measured impact:** Explicit prompts ("use volatile") pass at ~95%. Implicit prompts (derive from domain knowledge) pass at ~60%. This **35%p gap** means current benchmarks overestimate LLM capability in embedded domains.

![Implicit knowledge gap](assets/launch/implicit-gap.png)

---

## Leaderboard

Aggregate pass@1 over the full public + private held-out case set. **Scores are only comparable within one check version** — each audit fixed checks that had been failing correct code, and a model's score can only be re-computed while its generated code is kept (`results/runs/*/details/`, local only):

| Model | pass@1 | Samples | 95% CI | Stability | Weakest Category | Strongest | Cases | Checks |
|-------|--------|---------|--------|-----------|------------------|-----------|-------|--------|
| **Sonnet 5.5** | **98.1%** | n=3 mean | [96.1%, 99.0%] | 98.4% | can-bus (75%), boot (85%), device-tree (90%) | 21 categories at 100% | 309 (2026-12-11) | 2026-12 |
| **Haiku 5.5** | **86.7%** | n=3 mean | [83.2%, 89.6%] | 85.1% | can-bus (33%), device-tree (53%), kconfig (57%) | 10 categories at 100% | 309 (2026-12-11) | 2026-12 |
| Opus 5 | 70.0% | n=1 | [64.3%, 75.2%] | — | isr-concurrency (31%), dma (38%), threading (40%) | boot, device-tree, pwm (100%) | 267 (2026-09-08) | 2026-09 |
| Sonnet 4.6 | 68.0% | n=3 mean | [64.4%, 71.3%] | 87.1% | isr-concurrency (23%), dma (31%), threading (33%) | adc, device-tree, pwm (100%) | 233 (2026-04-12) | pre-audit |
| Sonnet 5 | 67.0% | n=3 mean | [63.7%, 70.2%] | 82.1% | dma (31%), isr-concurrency (41%), threading (49%) | boot, adc, pwm (100%) | 263 (2026-07-19) | pre-audit |
| Haiku 4.5 | 56.9% | n=3 mean | [53.2%, 60.6%] | 73.0% | dma (8%), isr-concurrency (38%), memory-opt (33%) | boot, device-tree, pwm (100%) | 233 (2026-04-12) | pre-audit |

The two 5.5 rows were generated on 2026-12-11 with `claude -p` isolated from this repository (empty working directory, no tools, no settings, no system prompt). **Every row below them was generated with `claude -p` running inside the repository**, where it read CLAUDE.md and auto-memory and, when it used tools, the cases themselves: some of those answers were copied from references. They are kept for reference only and are not comparable.

**Isolated re-run — Sonnet 5.5 98.1%, Haiku 5.5 86.7% (n=3, 309 cases).** Session logs showed that `claude -p` benchmark calls had run inside the repository: of 1,282 Sonnet 5.5 and 1,089 Haiku 5.5 sessions, 177 and 80 used tools, and 5 and 18 read reference solutions or check code. A second harness bug was found the same way: a retry meant for prose answers appended "Respond with ONLY the complete C source file" to Kconfig, overlay, udev and recipe answers and kept the retry. Both are fixed; every answer was regenerated in isolation and the raw reply is now kept beside the extracted code. The earlier Sonnet 5.5 figures (95.7% and before) come from the contaminated setup. Running a weaker model paid off for the grader: judging every failure of both models over three rounds found about 200 more checks that rejected valid answers (helpers and aliases not followed, comments or log strings read as calls, loop forms not parsed, one API spelling only); a weaker model writes valid code in forms the Sonnet-only audits never met. Every relaxed check has a seeded bug that still fails it. Two rules the grader applies were missing from prompts and are now stated: every Kconfig symbol set must take effect, and an MCUboot fragment is applied to both the application and the MCUboot image. Sonnet 5.5 now fails 9 of 309 cases at least once, nearly all on toolchain surface (a Kconfig symbol left without effect, a hidden symbol assigned, an overlay Zephyr rejects, a name clashing with an SDK header). Haiku 5.5 fails 67 cases at least once (21 in every run), mostly at the build: Zephyr 4.1 API signatures (`counter_get_value`, `thread_analyzer_print`, `flash_area_close`), `DEVICE_NAME_GET` without `&`, symbols that do not exist. By verification level, Sonnet 5.5 / Haiku 5.5: regex-only 100% / 99.4%, compile only 96.4% / 78.8%, run 100% / 85.3%, hidden tests 98.1% / 91.3%. Both models pass all 22 fix / implicit / extend cases; the gap between them is in the generate cases (97.9% / 85.7%).

**New task formats — 66 of 66.** Twenty-two cases (2026-12-10) stop listing the requirements: 8 *fix* cases give a plausible firmware file and a field bug report (four with two independent bugs, such as a W1C read-modify-write plus a FIFO-pop ordering bug, or a torn 64-bit timestamp that a retry loop fixes in threads but not in an ISR); 8 *implicit* cases state operating conditions — power cut at any flash step, a noisy and hostile serial link, a probe hot-swapped without bus errors, a 32-bit µs counter and outages longer than a wrap, hours of heater saturation — and test the safeguards those conditions make necessary, not a mechanism; 6 *extend* cases add a module to a small project whose headers document ownership, locking, ISR and units conventions that the provided code checks at run time. All are graded by hidden suites; each reference passes, each of 132 seeded bugs (including every unfixed original) fails, and two different correct solutions per case pass. Sonnet 5.5 passed all 66 answers (one first failed only because a case's `prj.conf` lacked `CONFIG_POLL` for a valid `k_poll()`; fixed). With them the score is **95.7%** on 309 cases. The leaderboard's *Task Format Breakdown* reports these formats separately. Read this as a ceiling of what single-file tasks of this size can show for this model, not as proof the formats are easy: the cases were written by Claude agents, so traps a Claude model avoids are the ones they could imagine, and no other model family has been run against them.

**New domains — 59 of 60.** Twenty cases in five domains the benchmark had never covered (CAN bus incl. DBC signal packing and an ISO 15765-2 sender, Modbus RTU/TCP, PID/Q15 FIR/integer EMA and a periodic control loop, Cortex-M fault decoding and stack unwinding, register-level drivers written from a datasheet against a simulated peripheral) were added on 2026-12-10, all graded by hidden Ztest suites on native_sim. Each reference passes, each of 172 seeded bugs fails, and two deliberately different correct solutions per case pass. Sonnet 5.5 passed 59 of 60 answers; the one failure defined its own `sign_extend()`, which clashes with Zephyr's `sys/util.h`. With them the score was 95.4% on 287 cases (95.1% on the 267 before). Explicit prompts in these domains do not separate a strong model: what it gets wrong is mostly the toolchain and SDK surface (Kconfig, clock macros, name clashes), not protocol or control knowledge.

**Sonnet 5.5 — 95.1%, after a held-out check of the grader.** The 68.5% below was measured on the violations the hardening targeted, so a second, independent set was written by agents that never saw the checks: 3,335 violations, one per explicit requirement, each labelled safety, value, print or other, and a blind review kept the 3,223 that really break the prompt. The current grader catches **57.8%** of them (95% CI 56.1–59.5%), against 41.4% for the grader before the audit; for safety rules it is 78.8% against 42.5%, so the hardening carried over to bugs it never saw. Value (48.7%) and print-text (8.6%) holes stay open by design. That set is kept unused as a measuring stick: none of its holes were closed. Writing it turned up 34 more case defects (35 suspected, checked one by one), fixed, and 14 checks that rejected valid variants were relaxed (8 more were confirmed correct). Eleven prompts changed, so those cases were regenerated. Re-scoring moved 94.9% → 95.1%; two of the changed results were check bugs found in the re-score itself and fixed (ota-005 read a state-name lookup table as the IDLE handler; power-mgmt-008 stopped at the error-branch `k_timer_stop`). Details in [grader sensitivity](docs/GRADER-SENSITIVITY.md).

**Before that — 94.9%, after the passing answers were audited too.** Stage 5 read every failure and took the score to 96.9%, but a check that is too lenient fails nothing, so the false-pass audit (stage 5′) went the other way. For every explicit requirement in every prompt, an agent wrote one realistic violation into the reference (2,628 in all), and each one went through the whole grader. 1,367 of the 2,566 that still apply (53%) passed. A blind-calibrated review of the 776 passing Sonnet 5.5 answers found 25 that break their prompt (it caught 95% of seeded bugs and flagged none of 60 clean answers). The audit also turned up 59 case defects (references that broke their own prompt, prompts naming symbols that do not exist), now fixed; 15 prompts changed, so those cases were regenerated. Holes on rules that matter (error handling, ordering, concurrency, security, state machines) were then closed in two rounds, with hidden tests where the case runs and otherwise a regex plus a seeded negative; every clean answer from the review was run through each new check so none could fail correct code. The grader now catches 68.5% of the seeded violations, up from 46.7% ([grader sensitivity](docs/GRADER-SENSITIVITY.md)). That figure is measured on the same violations the hardening targeted, so it overstates how well the grader catches bugs it has not seen. Value and print-text holes were left open by design (534 of the 809 that remain). Re-scoring moved 96.9% → 94.9%; the final round of checks changed no result except one fixed false fail (ota-009). Of the 41 failed runs left, the largest groups are Kconfig settings Zephyr silently drops and a nonexistent STM32 clock macro, as before, plus the new requirement checks catching real violations (ota-003/005, dma-010, storage-012, networking-009).

- **Graded by regex vs. actually run.** Sonnet 5.5 scores 100% on the 60 cases graded by regex alone (no build files, or `l1_skip`), 92.6% on the 121 it only compiles or configures, and 96.6% on the 128 it compiles *and* runs on `native_sim` or QEMU (97.3% on the 88 judged by hidden tests). Since 2026-12-10 the 20 ESP-IDF and STM32 HAL cases build for real (3 ESP-IDF cases also run in QEMU); before, they counted as regex-only. A slice where nearly every sample passes cannot tell models apart; the regex-only slice is close to that, and it is also where the grader catches the fewest seeded violations.
- **Private vs public.** All 58 private references build. The private slice reads 93.1% against 96.3% for the public one (it read 64.6% when 12 of its references could not be passed by any model).

Raw and re-scored aggregates are in [`docs/BENCHMARK-n3-sonnet55.md`](docs/BENCHMARK-n3-sonnet55.md) and [`docs/BENCHMARK-n3-sonnet55-rescored.md`](docs/BENCHMARK-n3-sonnet55-rescored.md).

**Sonnet 5 vs Sonnet 4.6 — no measurable improvement.** On the 232 cases common to both runs (isolating model change from the case-set growth), majority-vote pass@1 is 68.1% → 67.2% = **−0.9%p**: statistically tied, inside 4.6's own 66.1–70.4% run range. Sonnet 5 is the most *stable* model measured (stdev 0.29%p) but not more capable on embedded firmware; the weakest categories (dma, isr-concurrency, threading) are unchanged.

**Opus 5 (2026-09 checks).** First published at 61.8%. Spot-checking the L3 failures where Opus 5 failed and Sonnet 5 passed found brittle checks, not code defects: ordering checks that scanned comments as code, and checks demanding one literal idiom over an equivalent. Re-scored with the fixed checks it reads 70.0%; see the [2026-09 audit](docs/CHECK-QUALITY-AUDIT-2026-09.md). It is n=1, so it still carries the run-to-run flakiness that n=3 averages out.

**Sonnet vs Haiku:** 11.1%p overall (CIs don't overlap — statistically significant).

See detailed comparison: [`docs/BENCHMARK-COMPARISON-2026-04-05.md`](docs/BENCHMARK-COMPARISON-2026-04-05.md) (§10 = Sonnet 5, §11 = Opus 5) · delta reports: [`docs/BENCHMARK-DELTA-sonnet5-vs-sonnet46.md`](docs/BENCHMARK-DELTA-sonnet5-vs-sonnet46.md) · [`docs/BENCHMARK-DELTA-opus5-vs-sonnet5.md`](docs/BENCHMARK-DELTA-opus5-vs-sonnet5.md)
See analysis & conclusions: [`docs/LLM-EMBEDDED-CONSIDERATIONS.md`](docs/LLM-EMBEDDED-CONSIDERATIONS.md)

### Category Heatmap

All 23 categories (Sonnet 4.6 vs Haiku, 233 cases, n=3 run, 2026-04-12). The later models track the same shape: Sonnet 5 and Opus 5 share the weakest three (dma, isr-concurrency, threading) and the strongest (boot, device-tree, pwm). Opus 5's largest category deficits vs Sonnet 5 are ota (44% vs 67%) and security (40% vs 53%) — see §11.3 of the comparison doc before reading those as capability:

```
Category          Sonnet   Haiku    Gap      What it tests
----------------  -------  -------  -------  --------------------------
adc               100%      50%    +50%p     ADC read, sampling patterns
ble                82%      45%    +37%p     BLE stack API, connection mgmt
boot               90%     100%    -10%p     Boot sequence + Kconfig
device-tree       100%     100%       0      DT syntax, node references
dma                31%       8%    +23%p     Cache alignment, DMA lifecycle
gpio-basic         67%      83%    -16%p     GPIO config, device_ready() checks
isr-concurrency    23%      38%    -15%p     ISR safety, volatile, barriers
kconfig            90%      60%    +30%p     Build config generation
linux-driver       70%      70%       0      Kernel module, syscall interfaces
memory-opt         67%      33%    +34%p     Memory domains, slab allocators
networking         75%      75%       0      Socket lifecycle, error paths
ota                67%      58%     +9%p     OTA update lifecycle
power-mgmt         75%      67%     +8%p     Sleep modes, power domains
pwm               100%     100%       0      PWM duty cycle, device binding (n=1)
security           50%      70%    -20%p     Crypto API, key management
sensor-driver      75%      67%     +8%p     Sensor API patterns
spi-i2c            79%      64%    +15%p     Bus protocol, transfer sequences
storage            54%      31%    +23%p     Flash lifecycle, NVS patterns
threading          33%      33%       0      Mutex ordering, thread safety
timer              83%      50%    +33%p     Timer callback safety
uart               33%      67%    -34%p     UART config, async TX/RX
watchdog           90%      60%    +30%p     WDT feed timing, reset handling
yocto              80%      70%    +10%p     Yocto recipe authoring
```

---

## Quick Start

```bash
# Prerequisites: Python 3.12+, uv
pip install uv  # if not installed

# Clone and install
git clone https://github.com/Ecro/embedeval.git
cd embedeval
uv sync

# Docker images for real builds (L1/L2, EMBEDEVAL_ENABLE_BUILD=docker)
docker build -t embedeval-zephyr:latest .
docker build -t embedeval-stm32:latest docker/stm32
docker build -t embedeval-linux:latest docker/linux
docker pull espressif/idf:v5.4.1

# Pin the reasoning effort (low|medium|high|xhigh|max); without a suffix the
# model's own default applies, which differs between models
uv run embedeval run --model claude-code://claude-opus-5-6@high --cases cases/

# Run benchmark (L0 + L3 static checks, no Docker needed)
uv run embedeval run --model claude-code://sonnet --cases cases/

# View results
cat results/LEADERBOARD.md
```

### LLM Connection Modes

| Mode | Example | Requirement |
|------|---------|-------------|
| Claude Code (subscription) | `--model claude-code://sonnet` | Claude Code CLI installed |
| LiteLLM (API key) | `--model anthropic/claude-sonnet-4-20250514` | `ANTHROPIC_API_KEY` env var |
| Mock (testing) | `--model mock` | None |

### Common Commands

```bash
# Filter by category or difficulty
uv run embedeval run --model claude-code://sonnet --cases cases/ -c isr-concurrency
uv run embedeval run --model claude-code://sonnet --cases cases/ -d hard

# Multiple attempts for pass@k
uv run embedeval run --model claude-code://sonnet --cases cases/ --attempts 5

# With compiler feedback (self-correction measurement)
uv run embedeval run --model claude-code://sonnet --cases cases/ --feedback-rounds 3

# Multi-turn agent mode
uv run embedeval agent claude-code://sonnet --cases cases/ --max-turns 5

# Bug fix scenario (LLM diagnoses + fixes seeded bugs)
uv run embedeval run --model claude-code://sonnet --cases cases/ --scenario bugfix

# Temporal filtering (contamination prevention)
uv run embedeval run --model claude-code://sonnet --cases cases/ --after-date 2026-01-01

# Include private held-out cases (separate repo)
uv run embedeval run --model claude-code://sonnet \
    --cases cases/ --private-cases ../embedeval-private/cases/ --include-private

# Only retest cases changed since last run
uv run embedeval run --model claude-code://sonnet --cases cases/ --retest-only

# Validate all reference solutions pass
uv run embedeval validate --cases cases/

# List cases with metadata and verification level (static … executed_output)
uv run embedeval list --cases cases/

# Rebuild LEADERBOARD.md for every tracked model from stored verdicts (no run)
uv run embedeval leaderboard --cases cases/ --private-cases ../embedeval-private/cases/

# Prompt sensitivity analysis
uv run embedeval sensitivity claude-code://sonnet --sample 30 --variants 3

# Generate safety guide from results
uv run embedeval guide --results results/
```

---

## 5-Layer Evaluation Architecture

Each case is evaluated through five progressive layers. Failure at any layer halts evaluation.

```
  Generated Code
       │
       ▼
  ┌─────────────┐
  │ L0 Static   │  checks/static.py — includes, CONFIG symbols, ISR signatures
  └──────┬──────┘
         ▼
  ┌─────────────┐
  │ L1 Compile  │  west build / idf.py / arm-gcc (Docker or local, skippable)
  └──────┬──────┘
         ▼
  ┌─────────────┐
  │ L2 Runtime  │  native_sim execution with 10s timeout + output validation
  └──────┬──────┘
         ▼
  ┌─────────────┐
  │ L3 Heuristic│  checks/behavior.py — domain-specific pattern analysis
  └──────┬──────┘
         ▼
  ┌─────────────┐
  │ L4 Mutation │  checks/negatives.py — meta-verification (30 cases)
  └─────────────┘
```

| Layer | Method | What it catches | Docker needed |
|-------|--------|-----------------|---------------|
| L0 | Static pattern matching | Missing headers, wrong CONFIG, bad ISR signatures | No |
| L1 | SDK compilation | Syntax errors, undefined symbols, type mismatches | Yes (or `ZEPHYR_BASE`) |
| L2 | QEMU/native_sim execution | Segfaults, deadlocks, wrong output | Yes |
| L3 | Domain heuristic checks | Missing volatile, wrong lock order, no error cleanup | No |
| L4 | Mutation testing | Validates that L0/L3 checks themselves are sound | No |

**Default mode (no Docker):** L0 + L3 provide strong discriminative power. L1/L2 auto-skip when `EMBEDEVAL_ENABLE_BUILD` is unset.

See [METHODOLOGY.md](docs/METHODOLOGY.md) for detailed architecture diagrams and implementation details.

---

## 24 Categories, 6 Platforms

### Platform Coverage

| Platform | Cases | Build System | Evaluation |
|----------|-------|-------------|------------|
| Zephyr RTOS (native_sim) | 145 | `west build` | Full (L0-L4) |
| Zephyr RTOS (qemu_arm) | 8 | `west build` | L0-L3 |
| ESP-IDF | 5 | `idf.py build` | L0-L1, L3 |
| STM32 HAL + FreeRTOS | 5 | `arm-none-eabi-gcc` | L0-L1, L3 |
| Linux kernel | 8 | `kbuild` | L0, L3 |
| Yocto/Embedded Linux | 8 | `bitbake` | L0, L3 |

### Categories

**Peripheral & Communication:** gpio-basic, uart, adc, pwm, spi-i2c, dma, ble, networking

**Concurrency & Timing:** isr-concurrency, threading, timer, watchdog

**System Configuration:** kconfig, device-tree, boot, ota, power-mgmt

**Safety & Resources:** security, storage, sensor-driver, memory-opt

**Platform-Specific:** yocto, linux-driver

---

## Scoring

### Metrics

| Metric | Description |
|--------|-------------|
| **pass@1** | First-attempt accuracy (primary metric) |
| **pass@k** | Unbiased estimator from Chen et al. (2021): `1 - C(n-c,k) / C(n,k)` |
| **95% CI** | Wilson score confidence interval on pass@1 |
| **Embed Gap** | EmbedEval pass@1 minus HumanEval pass@1 (negative = harder than general coding) |

### Aggregation Dimensions

Results are sliced by model, category (23), difficulty tier (easy/medium/hard), evaluation tier (sanity/core/challenge), and reasoning type (api_recall, rule_application, cross_domain, system_reasoning).

### Report Outputs

A single benchmark run generates:

| File | Content |
|------|---------|
| `results/LEADERBOARD.md` | Model comparison, category heatmap, layer pass rates |
| `results/<model>-results.json` | Full machine-readable report (model name is slug-sanitized) |
| `results/runs/<date>_<model>/report.md` | Per-case failure analysis with patterns |
| `results/SAFE_GUIDE.md` | Risk-tier guidance for embedded engineers (auto-generated by `run`) |
| `results/TEST_RESULTS.md` | Per-case test status tracker (incremental run history) |

---

## Evaluation Modes

| Mode | What it measures | CLI |
|------|-----------------|-----|
| **Single-shot** | Raw first-attempt accuracy | `embedeval run` |
| **Multi-attempt** | pass@k across N samples | `embedeval run --attempts 5` |
| **Feedback** | Self-correction on L0/L1 errors | `embedeval run --feedback-rounds 3` |
| **Agent** | Multi-turn iterative refinement | `embedeval agent --max-turns 5` |
| **Bug fix** | Diagnose + fix seeded mutations | `embedeval run --scenario bugfix` |
| **Context Quality** | Effect of team's CLAUDE.md / system prompt | `embedeval run --context-pack ./CLAUDE.md` + `embedeval context-compare` |
| **Harmful-case triage** | Distinguish real regressions from check brittleness | `embedeval harmful-inspect --bare X --expert Y` |

Context Quality Mode quantifies how much your team's implicit-context
files actually help the LLM and how much room is left to improve them.
`context-compare` reports per-case effect (`H/Hm/F/P`) and token cost;
`harmful-inspect` sub-classifies harmful cases by failure layer so you
know whether to edit the pack (L1+ = likely real) or the static checks
(L0 = likely brittleness). See [docs/CONTEXT-QUALITY-MODE.md](docs/CONTEXT-QUALITY-MODE.md)
for the workflow and metric interpretation.

---

## Case Structure

```
cases/isr-concurrency-003/
├── metadata.yaml           # id, category, difficulty, platform, reasoning_types, ...
├── prompt.md               # Task prompt (functional requirements, no safety hints)
├── reference/main.c        # Verified correct solution
├── src/main.c              # LLM-generated code goes here during evaluation
├── context/                # Additional context files (optional)
├── checks/
│   ├── static.py           # L0: required includes, struct layout, ISR signature
│   ├── behavior.py         # L3: volatile qualifiers, lock ordering, ISR safety
│   ├── expected_output.txt # L2: expected program output pattern (optional, 119/185)
│   └── negatives.py        # L4: mutation tests to validate checks (optional, 30/185)
├── CMakeLists.txt          # Zephyr build config
└── prj.conf                # Zephyr Kconfig
```

**Design principles:**
1. **Self-contained** — each case is a standalone Zephyr/ESP-IDF/STM32 project
2. **Deterministic** — all checks are regex/pattern-based, no LLM-as-judge
3. **Implicit knowledge** — prompts describe *what* to build, not *how* to make it safe
4. **Reference verified** — every case has a reference solution that passes all layers

---

## Contamination Prevention

- **48 private cases** in a [separate repository](https://github.com/Ecro/embedeval-private) — never exposed to LLM training data
- **Temporal cutoff** — `--after-date` filter for training data freshness analysis
- **Content-hash tracking** — `--retest-only` detects modified cases for efficient re-evaluation

---

## Project Structure

```
embedeval/
├── src/embedeval/           # Core library (29 modules)
│   ├── cli.py               # Typer CLI entry point
│   ├── runner.py            # Case discovery, filtering, benchmark orchestration
│   ├── llm_client.py        # LiteLLM + claude-code:// + mock providers
│   ├── evaluator.py         # 5-layer evaluation pipeline
│   ├── scorer.py            # pass@k (unbiased) + Wilson 95% CI
│   ├── reporter.py          # JSON, Markdown, failure analysis, safe guide
│   ├── models.py            # Pydantic models (EvalResult, BenchmarkReport, ...)
│   ├── check_utils.py       # Scope-aware check utilities
│   ├── agent.py             # Multi-turn agent evaluation
│   ├── bugfix.py            # Bug fix scenario (mutation-based)
│   ├── sensitivity.py       # Prompt sensitivity analysis
│   ├── difficulty.py        # IRT difficulty calibration
│   ├── ablation.py          # Layer contribution ablation study
│   ├── failure_taxonomy.py  # Automated failure classification (8 patterns)
│   ├── safety_guide.py      # Risk-tier safety guide generation
│   └── test_tracker.py      # Incremental retest tracking
├── cases/                   # 219 public test cases
├── tests/                   # 1277 pytest tests
├── docs/
│   ├── METHODOLOGY.md                    # Full benchmark methodology + architecture diagrams
│   ├── CONTRIBUTING.md                   # How to add new test cases
│   ├── LLM-EMBEDDED-CONSIDERATIONS.md    # Research insights + practical guidance
│   ├── LLM-EMBEDDED-FAILURE-FACTORS.md   # 42-factor failure taxonomy (6 categories)
│   ├── LLM-EMBEDDED-DEVELOPMENT-GUIDE.md # End-to-end workflow + knowledge base
│   └── BENCHMARK-COMPARISON-2026-04-05.md # Haiku vs Sonnet detailed comparison
├── scripts/
│   ├── sync_docs.py              # Auto-sync README/METHODOLOGY counts (mandatory at wrapup)
│   └── ...                       # Other analysis and verification scripts
├── external_benchmarks.yaml # HumanEval/SWE-bench reference scores
├── Dockerfile               # Zephyr SDK build image (embedeval-zephyr)
├── docker/stm32/            # STM32F407 HAL + FreeRTOS build image (embedeval-stm32)
├── docker/linux/            # Linux 5.15/6.8 module, userspace, eBPF, udev, systemd (embedeval-linux)
└── .github/workflows/       # CI + benchmark dispatch + case validation
```

---

## Development

```bash
uv run pytest                               # Run all tests
uv run ruff check src/ tests/              # Lint
uv run ruff format src/ tests/             # Format
uv run mypy src/                           # Type check
uv run embedeval validate --cases cases/        # Validate reference solutions
uv run embedeval validate-metadata --cases cases/  # Validate metadata consistency
uv run embedeval categories --cases cases/     # Show case counts per category
uv run python scripts/sync_docs.py         # Sync README/docs counts (run before commit)
```

---

## Key Research Findings

Documented in [LLM-EMBEDDED-CONSIDERATIONS.md](docs/LLM-EMBEDDED-CONSIDERATIONS.md):

1. **Implicit vs Explicit Gap** — 35%p pass rate drop when removing safety hints from prompts
2. **4-Level Implicit Knowledge Model** — C language → RTOS patterns → Hardware constraints → System safety
3. **Failure Distribution** — Sonnet: 31% L2 + 31% L3. Haiku: 43% L0 + 24% L1. Bigger models fail later (safety, not syntax).
4. **General vs Embedded** — 56% of failures are general SW problems (error paths), 44% are embedded-specific (HW constraints)
5. **Model Size Sensitivity** — Category-level gaps reach up to 50%p (e.g., adc); overall n=3 Sonnet–Haiku gap is 11.1%p (CIs non-overlapping)
6. **6 LLM Failure Patterns** — happy path bias, semantic mismatch, resource imbalance, order violation, cross-platform hallucination, missing safety guards
7. **"3AM Paranoia" Layer** — 8 categories of field knowledge (timer overflow, flash wear, sensor plausibility, radio corruption) that LLMs structurally cannot learn

---

## Known Limitations

- **Platform bias** — 72% Zephyr; ESP-IDF and STM32 HAL (incl. FreeRTOS) have 10 cases each
- **ESP-IDF / STM32 build since 2026-12-10, runtime only partly.** In Docker mode ESP-IDF answers build with `idf.py` in Espressif's image (`espressif/idf:v5.4.1`) and, for the 3 cases whose reference runs in Espressif's QEMU, run there (a panic fails L2); STM32 answers compile and link for an STM32F407VG in `embedeval-stm32` (`docker build -t embedeval-stm32:latest docker/stm32`) but are not run. Before that, both auto-passed L1 and L2, and older results for these cases are L0 + L3 results. On the held-out violation set the real builds caught no violation the regex checks had missed (ESP-IDF 34.6%, STM32 45.5% before and after): what these cases lack is behavioural checks, not a compiler.
- **Memory errors are checked on native_sim only.** Executed native_sim cases build with AddressSanitizer since 2026-12-22; published scores predate it.
- **Embedded Linux is built since 2026-12-22, not run.** Kernel modules compile against Linux 5.15 or 6.8 headers and resolve against `Module.symvers`; userspace C links with libgpiod v2 and libsystemd; eBPF, udev and systemd answers go through `clang -target bpf`, `udevadm verify` and `systemd-analyze verify` (`docker build -t embedeval-linux:latest docker/linux`). Published scores predate this and are L0 + L3 results for these 30 cases. Yocto, U-Boot and RAUC cases are still graded by regex.
- **L3 precision** — Static heuristic checks are regex-based; true semantic verification needs L1/L2
- **Single-file scope** — Cases test single-file code generation, not multi-file project scaffolding
- **Difficulty calibration** — Assigned labels may not match empirical difficulty (IRT calibration module in `src/embedeval/difficulty.py`)

See [METHODOLOGY.md](docs/METHODOLOGY.md) for our complete self-assessment.

---

## Comparison with Related Work

| Dimension | HumanEval | SWE-bench | EmbedAgent (ICSE'26) | **EmbedEval** |
|-----------|-----------|-----------|----------------------|---------------|
| Domain | General Python | Python SWE | Arduino/ESP32/RPi | **Embedded (Zephyr/ESP-IDF/STM32/FreeRTOS/Linux/Yocto)** |
| Cases | 164 | 2,294 | 126 | **233** |
| Platforms | 1 | 1 | 3 | **6** |
| Verification | assert | pytest | Wokwi sim | **5-layer pipeline** |
| Contamination | None | PR-based | HW combos | **Separate private repo + temporal** |
| Scoring | pass@k | % resolved | pass@1 | **pass@k + 95% CI + Embed Gap** |
| Unique | — | — | Circuit design | **Implicit Knowledge Gap** |

**vs EmbedAgent (ICSE'26).** Both target embedded LLM evaluation, but the focus is different. EmbedAgent measures cross-platform programming on hobbyist boards (Arduino / ESP32 / Raspberry Pi Pico) with Wokwi circuit simulation and bundles Programmer / Architect / Integrator role tasks. EmbedEval measures production embedded firmware on Zephyr RTOS, ESP-IDF, STM32 HAL, FreeRTOS, Linux kernel drivers, and Yocto, deliberately withholds safety hints from prompts (the "implicit knowledge gap"), and verifies through five layers including a mutation-testing meta-layer. They are complementary: EmbedAgent for breadth across hobbyist hardware, EmbedEval for depth on production RTOS/driver patterns.

---

## Roadmap

See [ROADMAP.md](ROADMAP.md) for the v0.2/v0.3 plan. Open an [issue](https://github.com/Ecro/embedeval/issues) to influence direction. Briefly: v0.2 broadens model coverage and adds FreeRTOS / Linux driver cases; v0.3 adds multi-file scaffolding and cross-platform migration; v1.0 freezes the schema.

---

## Contributing

See [CONTRIBUTING.md](docs/CONTRIBUTING.md) for case authoring. In brief:

- **New case:** create `cases/<category>-<NNN>/` with `metadata.yaml`, `prompt.md`, `reference/main.c`, plus `checks/static.py` and `checks/behavior.py`. Verify with `uv run embedeval validate --cases cases/ -c <category>`.
- **New model:** run `uv run embedeval run --model <litellm-id> --cases cases/` for n=3, then PR `results/runs/<date>_<model>/` along with an updated `LEADERBOARD.md`.
- **Methodology critique:** open an issue using the methodology-question template.
- **Interop contract:** see [HILOOP-HANDOFF.md](docs/HILOOP-HANDOFF.md) — producer-side schemas, stability tiers, and breaking-change protocol for every artifact consumed by downstream tools (Hiloop transpile, evidence injection).

Issue templates: model evaluation request, case contribution, methodology discussion (under `.github/ISSUE_TEMPLATE/`).

---

## Citation

If EmbedEval is useful for your work, please cite:

```bibtex
@misc{embedeval2026,
  title  = {EmbedEval: A Benchmark for LLM-Generated Embedded Firmware},
  author = {{EmbedEval Contributors}},
  year   = {2026},
  url    = {https://github.com/Ecro/embedeval},
  note   = {Open benchmark with 309 cases across Zephyr, ESP-IDF, STM32 HAL,
            FreeRTOS, Linux kernel drivers, and Yocto. Measures the implicit
            knowledge gap in LLM-generated embedded code.}
}
```

---

## License

Apache 2.0 — see [LICENSE](LICENSE).

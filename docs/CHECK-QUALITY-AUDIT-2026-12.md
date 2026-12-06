# Check Quality Audit — 2026-12

Came out of the first Claude Sonnet 5.5 run (n=3, 267 cases, 2026-12-06). Same
question as the [2026-09 audit](CHECK-QUALITY-AUDIT-2026-09.md): when a model
fails a check, is the code wrong or is the check? This time the answer pointed
at **L2**, the runtime layer that was supposed to be the trustworthy one.

## L2 graded wording, not behaviour

`checks/expected_output.txt` had been generated from the reference solution's
`printk` strings. L2 passes only if every keyword appears, case-sensitively, in
the firmware's stdout. **139 of 230 keywords (60%) appear nowhere in the
prompt**, so a model had to guess the reference author's phrasing.

Of the 16 L2 failures in Sonnet 5.5 n1, **14 ran correctly and printed the
right thing in different words**. Examples:

| Case | Prompt said | Model printed (n1) | L2 demanded |
|------|-------------|---------------|-------------|
| security-008 | `Print "HMAC OK" followed by the first 4 bytes of the MAC` | `HMAC OK %02x%02x%02x%02x` | `HMAC OK:` |
| threading-002 | `main() prints "Final counter:"` | `Final counter: %u`, `Counter: %u (incremented by %s)` | `ounter` and `Thread` |
| security-001 | `Print success/failure with printk` | `PASS: AES-256-CBC encrypt/decrypt round trip succeeded` | `AES-256-CBC encrypt/decrypt OK` |

The audit of Opus 5 and Sonnet 5 found the same thing: 17 of 19 L2 output
failures demanded a string the prompt never mentions.

**Fix.** `scripts/generate_expected_output.py` was rewritten. A keyword is now
a string the **prompt quotes** (`"..."` or backticks, cut at the first format
specifier) that the reference **actually prints at runtime**, verified by
running the reference (`--verify-runtime`; writing without it is refused).
Error messages and one-character fragments are dropped.

- Public cases: **37** files rewritten, **65** deleted (the prompt quotes no
  output, so there is nothing a model can be held to).
- Private cases: unchanged — the generator only creates files with `--create`.
- `tests/test_expected_output.py` globbed `cases/*/checks/...`, which matched
  nothing after the SDK-bucket migration: **0 tests ran**. Fixed to
  `cases/*/*/checks/...` (181 tests), plus a guard that every keyword is
  quoted by its prompt.

**Known cost.** The 65 cases without a keyword file still compile and run, but
L2 now only checks that the firmware did not crash (level E → D in the
[verification levels](../src/embedeval/verification.py)). security-001 prints
`psa_import_key failed` and passes L2. The replacement is a hidden Ztest
harness that asserts behaviour (stage 3 of
[PLAN-coverage-bias-audit](../plans/PLAN-coverage-bias-audit.md)), not a better
wordlist.

## L3: the same four defect classes, 15 more cases

Two passes. The first looked at the 7 cases Opus 5 passed and Sonnet 5.5 failed
in all three runs; the second at the 10 cases that reached L3 for the first
time once L2 stopped failing them on wording. Every failing check was
reproduced against n1, n2 and n3 and the reference, and classified before any
change.

**Result: of 28 failing checks examined, 27 were check defects** (one of them,
threading-007, a check that contradicts its own prompt). **One was a genuine
failure:** linux-driver-013, where the model ignored an explicit prompt
requirement.

### A. Order read from the file, not from the program

| Case | Check | Submission |
|------|-------|-----------|
| watchdog-010 | `nvs_read_before_watchdog_setup` | `wdt_setup()` helper defined above `main`, which reads NVS first |
| storage-005 | `mount_before_io`, `free_space_checked_after_write` | `write_u32()` helper above `main`, which mounts first; free space checked before *and* after the writes |
| dma-009 | `dma_start_called_twice` | one `dma_start` inside a helper called from the retry loop |
| dma-009 | `dma_config_after_stop` | reconfigures at the top of the retry loop, aborts at the bottom |

New helpers in `check_utils`:

- `ordered_in_call_flow(code, first, second)` walks each function's calls in
  order and descends into helpers. `second_anywhere_after=True` accepts a
  later occurrence of `second` (free space checked before and after the
  writes).
- `api_called_repeatedly(code, api)` — two call sites, a call inside a loop,
  or a call inside a helper that is itself called repeatedly.
- `reached_in_same_loop(code, first, second)` — a loop body reaches both, so
  the next iteration runs `second` after `first`.

`dma_config_after_stop` was also **passing for the wrong reason** in n2/n3: it
searched the text after `dma_stop` for `dma_config` and found a `printk("dma_config
failed")`, `struct dma_config` or `setup_dma_config`. It now looks for a call.

### B. Literal idioms and names

| Case | Check | Submission |
|------|-------|-----------|
| threading-001 | `different_thread_priorities`, `queue_capacity_positive` | `PRODUCER_PRIORITY`, `STACK_SIZE`, `QUEUE_DEPTH` macros |
| storage-005 | `small_sector_count` | `fs.sector_count = NVS_SECTOR_COUNT;` (`#define … 2U`) |
| dma-012 | `buffer_alignment` | `__aligned(BUF_ALIGN)` |
| threading-004 | `mutex_holder_sleeps_while_locked` | `k_msleep` instead of `k_sleep` |
| threading-011 | `deadline_miss_detected`, `deadline_miss_action` | absolute deadline, `if (now >= next_wake)`, `control_overruns++` |
| threading-013 | 4 handshake checks | enum state machine (`SHM_EMPTY/WRITING/READY`), `atomic_set`, `__atomic_store_n` wrappers |
| watchdog-007 | `all_threads_set_flags` | one `worker_body(id, &flag)` shared by three threads |

threading-011 and threading-013 had hard-coded the reference's variable names
(`elapsed`, `deadline_miss`, `flag`, `ready`) and values (`= 1`, `= 0`). They now
identify the timing sample and the handshake field from the code: a variable
assigned from a timing API and compared in an `if`; a field stored with two or
more constant values and tested for equality in a `while`/`if`.

### C. Counting tokens

| Case | Check | What inflated the count |
|------|-------|------------------------|
| memory-opt-003 | `heap_alloc_free_balanced`, `slab_alloc_free_balanced` | `printk("k_heap_alloc failed")` |
| memory-opt-012 | `no_large_string_literals` | regex restarted at a closing quote and measured the *code* between two short literals |

### D. Wrong about the platform or the prompt

- **isr-concurrency-006** `k_fifo_get_not_in_isr` flagged any `k_fifo_get` in
  an ISR. `k_fifo_get(&free_pool, K_NO_WAIT)` never blocks and is ISR-legal;
  taking an item from a static free list is a sound design. Only a non-
  `K_NO_WAIT` timeout counts now.
- **security-008** cleanup checks looked only inside `if (status != PSA_SUCCESS)`
  bodies, so the single-exit `goto fail;` idiom — cleanup under the label —
  failed both while doing exactly what they ask. Labels are followed now.
- **security-007** `error_path_returns_early` demanded an early return the
  prompt does not ask for; recording the failure and gating the success print
  on it is accepted.
- **threading-007** `volatile_on_initialized_flag` was **removed**. Prompt
  requirement 3 reads "Declare a static bool variable initialized = false";
  every submission that obeyed it failed. `volatile` would not make
  double-checked locking safe anyway: it orders neither the resource stores
  before the flag store nor the reader's loads. Measuring safe publication
  needs a prompt that asks for it.

## Two checks got stronger

- **threading-011** passed any code that merely *declared* `deadline_misses`,
  and its action check accepted `if (remaining > 0) { k_msleep(...) }` — the
  sleep guard, not a miss handler. A seeded "measure but never compare" bug
  passed both. Now a miss counter must be incremented, and only `remaining <= 0`
  / `< 0` (or an `else` branch) counts.
- **dma-009** `dma_config_after_stop` — see A; the text search had been passing
  submissions that never reconfigure.

## Discrimination was not weakened

Every relaxed check carries a seeded bug in `negatives.py`, run by
`tests/test_negatives.py` in CI. New or extended oracles:

| Case | Seeded bugs |
|------|------------|
| dma-009 | retry-loop `dma_start` removed; configured once before the loop, never after an abort |
| dma-012 | no alignment; alignment only in a comment |
| isr-concurrency-006 | `k_fifo_get(…, K_FOREVER)` / `K_MSEC(10)` in the ISR |
| memory-opt-003 | heap block leaked; slab block leaked; free only in a log message |
| security-007 | continues after failure; failure recorded but not gating |
| security-008 | no abort on error; key leaked on error; `goto` cleanup label without abort |
| storage-005 | write before mount; sector count 8 as literal and as `#define` |
| threading-001 | zero-capacity queue; equal priorities via macros |
| threading-004 | sleep after unlock; no sleep under lock |
| threading-011 | iteration measured but never compared to the period |
| threading-013 | flag set before the data; consumer never clears; flag not volatile |
| watchdog-007 | one worker never reports; flag read but never written |
| watchdog-010 | watchdog armed before the counter is read |

All references still pass every check (`scripts/verify_results.py`: 0 false
negatives). The full suite is 2,403 tests.

## Effect on the Sonnet 5.5 result

The same stored generations (n1–n3), re-scored with the fixed checks:

| Scoring | n1 | n2 | n3 | Mean | 95% CI |
|---------|----|----|----|------|--------|
| 2026-09 checks (as generated) | 70.8% | 71.5% | 72.7% | 71.7% | [68.4%, 74.7%] |
| **2026-12 checks** | **78.7%** | **77.5%** | **79.4%** | **78.5%** | **[75.6%, 81.2%]** |

Summed over the three runs: **55 results moved from fail to pass, and none
from pass to fail.**

| Move | Results | Cause |
|------|---------|-------|
| L2 → pass | 34 | wording keywords removed or replaced |
| L3 → pass | 18 | L3 check fixes |
| L0 → pass | 3 | dma-012 `buffer_alignment` |
| L2 → L3 | 8 | wording keyword fixed; now fails an L3 check |

Not every L2 → pass is the model being right. A case that lost its keyword
file now passes L2 as long as the firmware doesn't crash, so some of the 34
rest on a weaker check (security-001 passes while printing a PSA failure).
Read 78.5% as an upper bound until stage 3 replaces those checks with asserts.

Split by how much of the grading actually ran (pooled over the three runs):

| Slice | Cases | pass@1 |
|-------|-------|--------|
| Graded by regex only (no build files, or `l1_skip`) | 182 | 85.7% |
| Compiled, not run (hardware board or `l2_skip`) | 20 | 43.3% |
| Compiled and run on `native_sim` | 65 | 69.2% |
| Public | 219 | 82.6% |
| Private (12 of 48 references do not build) | 48 | 59.7% |

`scripts/verify_results.py`: 267/267 re-verified per run, 0 false negatives.

## Infrastructure

- **Dockerfile masked a failed `west update`.** `west update ... || true`
  let a network error during the cmsis-dsp fetch produce an image with missing
  modules and no Nordic blobs; every build that needed them failed L1 as if the
  model were wrong. The step now retries three times and fails the build if
  the update, the blob fetch, or the blob check fails.

- **Docker build trees leaked until /tmp filled.** The container writes
  `build/` as root, and `shutil.rmtree(..., ignore_errors=True)` silently
  left every tree behind. After about 600 builds the 7.7 GB `/tmp` tmpfs was
  full; the n3 re-score then recorded six isr-concurrency cases in a row as
  compile failures (`No space left on device`) and died. Build directories are
  now removed from inside a container when the host user cannot delete them.
  The n1/n2 re-scores and the original runs were checked: none of their L1/L2
  failures carries a disk-full error.

## Authoring rules added

On top of the [2026-09 rules](CHECK-QUALITY-AUDIT-2026-09.md#authoring-rules-that-follow-from-this):

8. Order between helpers: `ordered_in_call_flow()`; repetition:
   `api_called_repeatedly()`; retry loops: `reached_in_same_loop()`.
9. Never name the reference's variables or state values. Find the role in the
   code (the field the consumer polls, the variable assigned from
   `k_uptime_get()`), then check its behaviour.
10. A check must not contradict the prompt. If the prompt dictates a
    declaration, the check cannot demand a different one.
11. L2 keywords must be quoted by the prompt. A runtime check that needs a
    phrase the prompt never gives measures guessing.

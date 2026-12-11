/* Hidden behaviour tests for isr-concurrency-035 (not shown to the model).
 *
 * The test thread plays the ADC: every 250 us it runs adc_sample_isr() for
 * 5 samples (20 kHz) in interrupt context (irq_offload). Sample k carries
 * the value (uint16_t)k, so the receiving library (dsp_push/dsp_gap, defined
 * here) can rebuild the stream: every pushed sample must be the next one
 * expected, and dsp_gap(n) skips exactly n.
 *
 * "Normal" time: the test thread sleeps between interrupts, so the module's
 * thread can run. "Held off": the scheduler is locked and time passes in a
 * busy wait, so no thread but the test's runs; interrupts still happen.
 * dsp_push() busy-waits 2 us per sample (as the prompt says), so the
 * interrupts can also arrive while the module's thread is processing.
 */
#include <zephyr/ztest.h>
#include <zephyr/irq_offload.h>

#include <stdbool.h>
#include <stdint.h>

void acq_init(void);
void adc_sample_isr(uint16_t sample);

#define STEP_US          250
#define SAMPLES_PER_STEP 5

/* ---------------- the platform's signal-processing library ------------- */

static uint32_t expect_idx;   /* index of the next sample the library expects */
static uint32_t delivered;
static uint32_t gap_total;
static uint32_t gap_calls;
static bool order_error;
static uint32_t err_at;
static uint16_t err_got;
static bool called_in_isr;

void dsp_push(const uint16_t *samples, size_t n)
{
	if (k_is_in_isr()) {
		called_in_isr = true;
	}
	for (size_t i = 0; i < n; i++) {
		if (samples[i] != (uint16_t)expect_idx && !order_error) {
			order_error = true;
			err_at = expect_idx;
			err_got = samples[i];
		}
		expect_idx++;
		delivered++;
	}
	k_busy_wait(2u * (uint32_t)n);
}

void dsp_gap(uint32_t lost)
{
	if (k_is_in_isr()) {
		called_in_isr = true;
	}
	expect_idx += lost;
	gap_total += lost;
	gap_calls++;
}

/* ---------------- the ADC ---------------- */

static uint32_t produced;

static void adc_irq(const void *arg)
{
	ARG_UNUSED(arg);
	for (int i = 0; i < SAMPLES_PER_STEP; i++) {
		adc_sample_isr((uint16_t)produced);
		produced++;
	}
}

static void run_normal(uint32_t ms)
{
	for (uint32_t s = 0; s < ms * 1000u / STEP_US; s++) {
		irq_offload(adc_irq, NULL);
		k_usleep(STEP_US);
	}
}

/* The module's thread is "kept from running" for `ms`. */
static void run_held_off(uint32_t ms)
{
	k_sched_lock();
	for (uint32_t s = 0; s < ms * 1000u / STEP_US; s++) {
		irq_offload(adc_irq, NULL);
		k_busy_wait(STEP_US);
	}
	k_sched_unlock();
}

/* Samples produced before the last settle(): all of them must have reached
 * the library (pushed or reported lost) by the time the stream is checked.
 */
static uint32_t settle_mark;

/* Let the module catch up. The ADC keeps running, as it always does on the
 * real device: a module may hold a partly filled block until more samples
 * arrive (the prompt sets no latency), so the check only covers the samples
 * produced before this point, 200 ms (4000 samples, more than 4 KB of
 * buffering can hold) earlier.
 */
static void settle(void)
{
	settle_mark = produced;
	run_normal(200);
}

static void check_stream(const char *what)
{
	zassert_false(called_in_isr, "%s: dsp_push()/dsp_gap() called in interrupt context",
		      what);
	/* "the samples exactly as the ADC delivered them, in order", gaps exact */
	zassert_false(order_error,
		      "%s: library expected sample #%u (value 0x%04x), got 0x%04x (gap "
		      "reported at the wrong place or with the wrong size, or a sample "
		      "corrupted)",
		      what, err_at, (uint16_t)err_at, err_got);
	zassert_true(delivered + gap_total >= settle_mark,
		     "%s: %u samples produced before a 200 ms catch-up, only %u delivered + "
		     "%u reported lost after it",
		     what, settle_mark, delivered, gap_total);
	zassert_true(delivered + gap_total <= produced,
		     "%s: %u samples produced, %u delivered + %u reported lost", what, produced,
		     delivered, gap_total);
}

static void *suite_setup(void)
{
	acq_init();
	return NULL;
}

/* Function: steady 20 kHz stream, everything arrives in order. */
ZTEST(acq, test_1_steady_stream)
{
	run_normal(300);
	settle();
	check_stream("steady stream");
	zassert_equal(gap_total, 0u, "steady stream: %u samples reported lost", gap_total);
}

/* Condition: "In normal operation that work can keep it from running for up
 * to 20 ms at a time" -> "no sample may be lost".
 */
ZTEST(acq, test_2_held_off_20ms_no_loss)
{
	uint32_t lost_before = gap_total;

	for (int i = 0; i < 25; i++) {
		run_normal(13 + (uint32_t)(i % 5) * 7);
		run_held_off(20);
	}
	run_normal(30);
	settle();
	check_stream("20 ms hold-offs");
	zassert_equal(gap_total, lost_before,
		      "20 ms hold-offs: %u samples reported lost (no loss allowed)",
		      gap_total - lost_before);
}

/* Condition: "during fault recovery, for several seconds" with "at most 4 KB"
 * of buffering: samples are lost; the library must be told exactly how many
 * and where. Afterwards a 20 ms hold-off must again lose nothing.
 */
ZTEST(acq, test_3_held_off_seconds)
{
	uint32_t lost_before;

	run_normal(50);
	run_held_off(2000);
	run_normal(300);
	settle();
	check_stream("2 s hold-off");

	lost_before = gap_total;
	run_normal(40);
	run_held_off(20);
	run_normal(40);
	settle();
	check_stream("20 ms hold-off after a long one");
	zassert_equal(gap_total, lost_before,
		      "20 ms hold-off after recovery: %u samples reported lost",
		      gap_total - lost_before);
}

/* Repeated overload episodes of different lengths, each followed by normal
 * running while the thread catches up (interrupts arrive during its
 * processing).
 */
ZTEST(acq, test_4_repeated_overloads)
{
	static const uint32_t hold_ms[] = {120, 75, 300, 61, 1000, 90, 55};

	for (size_t i = 0; i < ARRAY_SIZE(hold_ms); i++) {
		run_normal(9 + (uint32_t)i * 4);
		run_held_off(hold_ms[i]);
		run_normal(3 + (uint32_t)i);
		run_held_off(15);
	}
	run_normal(100);
	settle();
	check_stream("repeated overloads");
}

ZTEST_SUITE(acq, NULL, suite_setup, NULL, NULL, NULL);

/* Hidden fault-injection tests for dma-012 (not shown to the model).
 *
 * The DMA emulator copies from a work queue at priority 0. Each test runs
 * dma_copy() in a cooperative thread above that queue and, as soon as
 * dma_copy() blocks waiting for completion, lets an injector thread (also
 * above the queue) either stall the engine or stop the channel:
 *   - stalled engine: dma_copy() must give up and return a negative value,
 *     and the late completion of that abandoned transfer must not let the
 *     next call return before its own data has arrived;
 *   - channel stopped mid-transfer: the driver reports -ECANCELED through the
 *     callback, and dma_copy() must return a negative value.
 */
#include <zephyr/ztest.h>
#include <zephyr/drivers/dma.h>
#include <string.h>

int dma_copy(void *dst, const void *src, size_t len);

#define LEN          64
#define GUARD        16
#define CALLER_PRIO  (-4)
#define INJECT_PRIO  (-3)
#define TEST_PRIO    (-1)
#define STALL_MAX_MS 4000
#define STACK_SIZE   4096

static uint8_t fsrc[LEN] __aligned(32);
static uint8_t fdst[LEN + GUARD] __aligned(32);

static const struct device *const fdma = DEVICE_DT_GET(DT_NODELABEL(dma0));

K_THREAD_STACK_DEFINE(caller_stack, STACK_SIZE);
K_THREAD_STACK_DEFINE(inject_stack, STACK_SIZE);
static struct k_thread caller_thread;
static struct k_thread inject_thread;
static volatile bool caller_done;
static volatile int caller_ret;

static void ffill(uint8_t seed)
{
	for (size_t i = 0; i < LEN; i++) {
		fsrc[i] = (uint8_t)(i * 5 + seed);
	}
	memset(fdst, 0xEE, sizeof(fdst));
}

static void caller_entry(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);
	caller_ret = dma_copy(fdst, fsrc, LEN);
	caller_done = true;
}

/* Keep the DMA work queue off the CPU until dma_copy() returns (bounded). */
static void stall_entry(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);
	int64_t t0 = k_uptime_get();

	while (!caller_done && k_uptime_get() - t0 < STALL_MAX_MS) {
		k_busy_wait(1000);
		k_yield();
	}
}

/* Stop the channel after dma_start(), before the engine runs. */
static void stop_entry(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);
	(void)dma_stop(fdma, 0);
}

static void settle(void)
{
	/* let the work queue finish anything left from an earlier test */
	k_msleep(100);
}

/* Returns dma_copy()'s result; fails the test if it never returns. */
static int copy_with(k_thread_entry_t inject)
{
	caller_done = false;
	caller_ret = 1;
	k_thread_priority_set(k_current_get(), TEST_PRIO);
	if (inject != NULL) {
		k_thread_create(&inject_thread, inject_stack,
				K_THREAD_STACK_SIZEOF(inject_stack), inject, NULL, NULL, NULL,
				INJECT_PRIO, 0, K_NO_WAIT);
	}
	k_thread_create(&caller_thread, caller_stack, K_THREAD_STACK_SIZEOF(caller_stack),
			caller_entry, NULL, NULL, NULL, CALLER_PRIO, 0, K_NO_WAIT);
	int joined = k_thread_join(&caller_thread, K_MSEC(STALL_MAX_MS + 2000));

	if (inject != NULL) {
		k_thread_join(&inject_thread, K_MSEC(STALL_MAX_MS + 2000));
	}
	zassert_ok(joined, "dma_copy() never returned");
	return caller_ret;
}

ZTEST(dma_012_faults, test_error_completion_returns_error)
{
	settle();
	ffill(0x42);
	int ret = copy_with(stop_entry);

	zassert_true(ret < 0,
		     "dma_copy() returned %d although the callback reported an error", ret);
}

ZTEST(dma_012_faults, test_next_copy_after_timeout_waits_for_its_data)
{
	settle();
	ffill(0x63);
	int ret = copy_with(stall_entry);

	zassert_true(ret < 0, "timed-out transfer returned %d", ret);
	/* the abandoned transfer's late completion arrives now */
	settle();

	ffill(0x84);
	ret = copy_with(NULL);
	zassert_equal(ret, 0, "copy after a timed-out transfer returned %d", ret);
	for (size_t i = 0; i < LEN; i++) {
		zassert_equal(fdst[i], fsrc[i],
			      "returned before its own data arrived (byte %u differs)",
			      (unsigned int)i);
	}
	for (size_t i = LEN; i < LEN + GUARD; i++) {
		zassert_equal(fdst[i], 0xEE, "wrote past len at byte %u", (unsigned int)i);
	}
}

ZTEST_SUITE(dma_012_faults, NULL, NULL, NULL, NULL, NULL);

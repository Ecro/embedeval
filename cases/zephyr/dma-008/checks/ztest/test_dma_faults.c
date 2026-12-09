/* Hidden error-path tests for dma-008 (not shown to the model).
 *
 * main() runs in a cooperative thread above the DMA emulator's work queue
 * (priority 0). For the error run, an injector thread stops the channel as
 * soon as main() blocks waiting for completion; the driver then reports
 * -ECANCELED through dma_callback().
 */
#include <zephyr/ztest.h>
#include <zephyr/drivers/dma.h>
#include <string.h>
#include "embedeval_harness.h"

extern volatile int dma_error;
extern uint8_t src_buf[64];
extern uint8_t dst_buf[64];
void dma_callback(const struct device *dev, void *user_data, uint32_t channel, int status);

#define MAIN_PRIO   (-4)
#define INJECT_PRIO (-3)
#define TEST_PRIO   (-1)
#define STACK_SIZE  4096

static const struct device *const fdma = DEVICE_DT_GET(DT_NODELABEL(dma0));

K_THREAD_STACK_DEFINE(fmain_stack, STACK_SIZE);
K_THREAD_STACK_DEFINE(finject_stack, STACK_SIZE);
static struct k_thread fmain_thread;
static struct k_thread finject_thread;
static volatile int fmain_ret;

static void fmain_entry(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);
	fmain_ret = embedeval_app_main();
}

static void stop_entry(void *a, void *b, void *c)
{
	ARG_UNUSED(a);
	ARG_UNUSED(b);
	ARG_UNUSED(c);
	(void)dma_stop(fdma, 0);
}

static void settle(void)
{
	k_msleep(100);
}

/* Run main() above the DMA work queue; returns main()'s return value. */
static int run_main(k_thread_entry_t inject)
{
	fmain_ret = 12345;
	k_thread_priority_set(k_current_get(), TEST_PRIO);
	if (inject != NULL) {
		k_thread_create(&finject_thread, finject_stack,
				K_THREAD_STACK_SIZEOF(finject_stack), inject, NULL, NULL, NULL,
				INJECT_PRIO, 0, K_NO_WAIT);
	}
	k_thread_create(&fmain_thread, fmain_stack, K_THREAD_STACK_SIZEOF(fmain_stack),
			fmain_entry, NULL, NULL, NULL, MAIN_PRIO, 0, K_NO_WAIT);
	int joined = k_thread_join(&fmain_thread, K_SECONDS(5));

	if (inject != NULL) {
		k_thread_join(&finject_thread, K_SECONDS(5));
	}
	zassert_ok(joined, "main() did not return");
	return fmain_ret;
}

ZTEST(dma_008_faults, test_callback_stores_each_nonzero_status)
{
	settle();
	dma_error = 0;
	dma_callback(fdma, NULL, 0, -EBUSY);
	zassert_equal(dma_error, -EBUSY, "status -EBUSY stored as %d", dma_error);
	dma_error = 0;
	dma_callback(fdma, NULL, 0, 2);
	zassert_equal(dma_error, 2, "non-zero status 2 stored as %d", dma_error);
	dma_error = 0;
}

ZTEST(dma_008_faults, test_error_completion_is_not_signalled)
{
	settle();
	/* an error completion must not count as a finished transfer later */
	dma_callback(fdma, NULL, 0, -EIO);
	dma_error = 0;
	settle();
	int ret = run_main(NULL);

	zassert_equal(ret, 0, "main() returned %d after a good transfer", ret);
	zassert_mem_equal(dst_buf, src_buf, 64, "main() finished before the data arrived");
}

ZTEST(dma_008_faults, test_error_during_transfer_fails_main)
{
	settle();
	dma_error = 0;
	int ret = run_main(stop_entry);

	zassert_not_equal(dma_error, 0, "error completion not recorded in dma_error");
	zassert_not_equal(ret, 0, "main() returned 0 after a DMA error");
	dma_error = 0;
}

ZTEST_SUITE(dma_008_faults, NULL, NULL, NULL, NULL, NULL);

/* Hidden behaviour tests for dma-008 (not shown to the model). */
#include <zephyr/ztest.h>
#include <zephyr/drivers/dma.h>
#include <string.h>
#include "embedeval_harness.h"

extern volatile int dma_error;
extern uint8_t src_buf[64];
extern uint8_t dst_buf[64];
void dma_callback(const struct device *dev, void *user_data, uint32_t channel, int status);

ZTEST(dma_008, test_main_transfers_and_reports_no_error)
{
	k_tid_t tid = embedeval_start_app_main(K_PRIO_PREEMPT(5));

	zassert_ok(k_thread_join(tid, K_SECONDS(3)), "main() did not return");
	zassert_equal(dma_error, 0, "error flag set after a good transfer");
	int nonzero = 0;

	for (int i = 0; i < 64; i++) {
		nonzero += src_buf[i] != 0;
	}
	zassert_true(nonzero > 0, "source buffer was never filled");
	zassert_mem_equal(dst_buf, src_buf, 64, "destination differs from source");

	/* an error completion: the callback must record the status */
	dma_callback(DEVICE_DT_GET(DT_NODELABEL(dma0)), NULL, 0, -EIO);
	zassert_equal(dma_error, -EIO, "callback did not record status -EIO (got %d)",
		      dma_error);
}

ZTEST_SUITE(dma_008, NULL, NULL, NULL, NULL, NULL);

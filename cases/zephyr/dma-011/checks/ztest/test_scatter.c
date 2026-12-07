/* Hidden behaviour tests for dma-011 (not shown to the model). */
#include <zephyr/ztest.h>
#include <string.h>
#include "embedeval_harness.h"

extern uint8_t src_a[64];
extern uint8_t src_b[64];
extern uint8_t src_c[64];
extern uint8_t dst_a[64];
extern uint8_t dst_b[64];
extern uint8_t dst_c[64];

ZTEST(dma_011, test_three_pairs_transferred)
{
	/* a sentinel the submission's own fill must replace */
	memset(dst_a, 0xEE, 64);
	memset(dst_b, 0xEE, 64);
	memset(dst_c, 0xEE, 64);

	k_tid_t tid = embedeval_start_app_main(K_PRIO_PREEMPT(5));

	zassert_ok(k_thread_join(tid, K_SECONDS(3)), "main() did not return");
	zassert_true(memcmp(src_a, src_b, 64) != 0 && memcmp(src_b, src_c, 64) != 0 &&
			     memcmp(src_a, src_c, 64) != 0,
		     "source buffers are not three different patterns");
	zassert_mem_equal(dst_a, src_a, 64, "dst_a differs from src_a");
	zassert_mem_equal(dst_b, src_b, 64, "dst_b differs from src_b");
	zassert_mem_equal(dst_c, src_c, 64, "dst_c differs from src_c");
}

ZTEST_SUITE(dma_011, NULL, NULL, NULL, NULL, NULL);

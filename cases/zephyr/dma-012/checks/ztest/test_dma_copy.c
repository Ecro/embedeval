/* Hidden behaviour tests for dma-012 (not shown to the model). */
#include <zephyr/ztest.h>
#include <string.h>

int dma_copy(void *dst, const void *src, size_t len);

#define GUARD 16
static uint8_t src[384] __aligned(32);
static uint8_t dst[384 + GUARD] __aligned(32);

static uint8_t pattern_seed;

static uint8_t pattern(size_t i)
{
	return (uint8_t)(i * 7 + pattern_seed);
}

static void fill(size_t len, uint8_t seed)
{
	pattern_seed = seed;
	for (size_t i = 0; i < len; i++) {
		src[i] = pattern(i);
	}
	memset(dst, 0xEE, sizeof(dst));
}

static void expect_copied(size_t len)
{
	for (size_t i = 0; i < len; i++) {
		zassert_equal(src[i], pattern(i), "source modified at byte %u", (unsigned)i);
		zassert_equal(dst[i], pattern(i), "destination wrong at byte %u (len %u)",
			      (unsigned)i, (unsigned)len);
	}
	for (size_t i = len; i < len + GUARD; i++) {
		zassert_equal(dst[i], 0xEE, "wrote past len %u at byte %u", (unsigned)len,
			      (unsigned)i);
	}
}

ZTEST(dma_012, test_copies_256_bytes)
{
	fill(256, 1);
	zassert_equal(dma_copy(dst, src, 256), 0);
	/* the transfer must be complete when dma_copy() returns */
	expect_copied(256);
}

ZTEST(dma_012, test_honours_len)
{
	fill(40, 2);
	zassert_equal(dma_copy(dst, src, 40), 0);
	expect_copied(40);
	fill(384, 3);
	zassert_equal(dma_copy(dst, src, 384), 0);
	expect_copied(384);
}

ZTEST(dma_012, test_back_to_back_transfers)
{
	/* channel reuse: every transfer configures, starts and waits again */
	for (uint8_t round = 0; round < 5; round++) {
		fill(256, (uint8_t)(10 + round));
		zassert_equal(dma_copy(dst, src, 256), 0, "transfer %u failed", round);
		expect_copied(256);
	}
}

ZTEST_SUITE(dma_012, NULL, NULL, NULL, NULL, NULL);

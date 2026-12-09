/* Hidden behaviour tests for security-003 (not shown to the model). */
#include <zephyr/ztest.h>
#include <psa/crypto.h>
#include <string.h>

int fill_random(uint8_t *buf, size_t len);

static void *setup(void)
{
	zassert_equal(psa_crypto_init(), PSA_SUCCESS);
	return NULL;
}

ZTEST(security_003, test_fills_exactly_len_bytes)
{
	uint8_t buf[80];

	/* guard bytes after the requested 64 must stay untouched */
	memset(buf, 0xA5, sizeof(buf));
	zassert_equal(fill_random(buf, 64), 0);
	for (int i = 64; i < 80; i++) {
		zassert_equal(buf[i], 0xA5, "wrote past len at byte %d", i);
	}
	/* 64 random bytes: all-same or mostly zero is not random */
	int zeros = 0, same = 0;

	for (int i = 0; i < 64; i++) {
		zeros += buf[i] == 0;
		same += buf[i] == buf[0];
	}
	zassert_true(zeros < 8, "%d of 64 bytes are zero", zeros);
	zassert_true(same < 8, "%d of 64 bytes equal the first", same);
}

ZTEST(security_003, test_successive_calls_differ)
{
	uint8_t a[32], b[32];

	zassert_equal(fill_random(a, sizeof(a)), 0);
	zassert_equal(fill_random(b, sizeof(b)), 0);
	zassert_true(memcmp(a, b, sizeof(a)) != 0, "two calls returned the same bytes");
}

ZTEST(security_003, test_large_request)
{
	uint8_t big[1024];

	memset(big, 0, sizeof(big));
	zassert_equal(fill_random(big, sizeof(big)), 0);
	int zeros = 0;

	for (size_t i = 0; i < sizeof(big); i++) {
		zeros += big[i] == 0;
	}
	/* ~4 expected; far more means only part of the buffer was filled */
	zassert_true(zeros < 40, "%d of 1024 bytes are zero", zeros);
}

ZTEST(security_003, test_not_a_simple_pattern)
{
	uint8_t buf[64];
	int steps = 0;

	zassert_equal(fill_random(buf, sizeof(buf)), 0);
	/* a counter or any fixed stride repeats the same difference */
	for (int i = 2; i < 64; i++) {
		steps += (uint8_t)(buf[i] - buf[i - 1]) == (uint8_t)(buf[i - 1] - buf[i - 2]);
	}
	zassert_true(steps < 8, "%d of 62 byte-to-byte steps repeat: not random", steps);
}

ZTEST(security_003, test_rng_failure_is_reported)
{
	uint8_t buf[32];
	int rc;

	/* With the PSA core shut down psa_generate_random() fails
	 * (PSA_ERROR_BAD_STATE); fill_random() must report it, not return 0
	 * over a buffer that was never filled. */
	mbedtls_psa_crypto_free();
	rc = fill_random(buf, sizeof(buf));
	zassert_equal(psa_crypto_init(), PSA_SUCCESS, "could not re-initialise PSA");
	zassert_true(rc < 0, "fill_random() returned %d when psa_generate_random() failed", rc);
}

ZTEST_SUITE(security_003, NULL, setup, NULL, NULL, NULL);

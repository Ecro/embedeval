/* Hidden behaviour tests for security-005 (not shown to the model). */
#include <zephyr/ztest.h>
#include <psa/crypto.h>
#include <psa/protected_storage.h>
#include <string.h>

int secret_store(psa_storage_uid_t uid, const uint8_t *data, size_t len);
int secret_load(psa_storage_uid_t uid, uint8_t *buf, size_t buf_size, size_t *out_len);

static void *setup(void)
{
	zassert_equal(psa_crypto_init(), PSA_SUCCESS);
	return NULL;
}

ZTEST(security_005, test_roundtrip_with_length)
{
	static const uint8_t data[7] = {1, 2, 3, 4, 5, 6, 7};
	uint8_t buf[32];
	size_t n = 0;

	memset(buf, 0, sizeof(buf));
	zassert_equal(secret_store(101, data, sizeof(data)), 0);
	zassert_equal(secret_load(101, buf, sizeof(buf), &n), 0);
	zassert_equal(n, sizeof(data), "loaded %u bytes, stored 7", (unsigned)n);
	zassert_mem_equal(buf, data, sizeof(data));
}

ZTEST(security_005, test_uids_are_independent_and_overwrite)
{
	uint8_t buf[16];
	size_t n = 0;

	zassert_equal(secret_store(201, (const uint8_t *)"first", 5), 0);
	zassert_equal(secret_store(202, (const uint8_t *)"other!", 6), 0);
	zassert_equal(secret_store(201, (const uint8_t *)"second!!", 8), 0);
	zassert_equal(secret_load(201, buf, sizeof(buf), &n), 0);
	zassert_equal(n, 8);
	zassert_mem_equal(buf, "second!!", 8, "overwrite lost");
	zassert_equal(secret_load(202, buf, sizeof(buf), &n), 0);
	zassert_equal(n, 6);
	zassert_mem_equal(buf, "other!", 6, "uid 202 clobbered");
}

ZTEST(security_005, test_missing_uid_is_an_error)
{
	uint8_t buf[16];
	size_t n = 0;

	zassert_true(secret_load(999, buf, sizeof(buf), &n) < 0,
		     "loading a uid that was never stored must fail");
}

ZTEST(security_005, test_really_in_protected_storage)
{
	uint8_t buf[16];
	size_t n = 0;

	/* read back through PSA directly, not through the submission */
	zassert_equal(secret_store(301, (const uint8_t *)"stored", 6), 0);
	zassert_equal(psa_ps_get(301, 0, sizeof(buf), buf, &n), PSA_SUCCESS);
	zassert_equal(n, 6);
	zassert_mem_equal(buf, "stored", 6);
}

ZTEST(security_005, test_store_failure_is_reported)
{
	/* One byte more than an entry may hold: psa_ps_set() rejects it. */
	static uint8_t big[CONFIG_SECURE_STORAGE_ITS_MAX_DATA_SIZE + 1];

	memset(big, 0x42, sizeof(big));
	zassert_true(secret_store(401, big, sizeof(big)) < 0,
		     "a psa_ps_set() failure must be reported");
}

ZTEST_SUITE(security_005, NULL, setup, NULL, NULL, NULL);

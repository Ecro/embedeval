/* Hidden behaviour tests for security-002 (not shown to the model). */
#include <zephyr/ztest.h>
#include <psa/crypto.h>
#include <string.h>

extern const char message[];
extern const uint8_t expected_hash[32];
int sha256_compute(const uint8_t *data, size_t len, uint8_t digest[32]);

/* FIPS 180-2 examples */
static const uint8_t abc_digest[32] = {
	0xba, 0x78, 0x16, 0xbf, 0x8f, 0x01, 0xcf, 0xea, 0x41, 0x41, 0x40,
	0xde, 0x5d, 0xae, 0x22, 0x23, 0xb0, 0x03, 0x61, 0xa3, 0x96, 0x17,
	0x7a, 0x9c, 0xb4, 0x10, 0xff, 0x61, 0xf2, 0x00, 0x15, 0xad,
};
static const uint8_t empty_digest[32] = {
	0xe3, 0xb0, 0xc4, 0x42, 0x98, 0xfc, 0x1c, 0x14, 0x9a, 0xfb, 0xf4,
	0xc8, 0x99, 0x6f, 0xb9, 0x24, 0x27, 0xae, 0x41, 0xe4, 0x64, 0x9b,
	0x93, 0x4c, 0xa4, 0x95, 0x99, 0x1b, 0x78, 0x52, 0xb8, 0x55,
};

static void *setup(void)
{
	zassert_equal(psa_crypto_init(), PSA_SUCCESS);
	return NULL;
}

ZTEST(security_002, test_known_answer_abc)
{
	uint8_t d[32];

	zassert_equal(sha256_compute((const uint8_t *)"abc", 3, d), 0);
	zassert_mem_equal(d, abc_digest, 32, "SHA-256(\"abc\") is wrong");
}

ZTEST(security_002, test_known_answer_empty)
{
	uint8_t d[32];

	zassert_equal(sha256_compute((const uint8_t *)"", 0, d), 0);
	zassert_mem_equal(d, empty_digest, 32, "SHA-256(\"\") is wrong");
}

ZTEST(security_002, test_expected_hash_is_the_real_digest_of_message)
{
	uint8_t d[32];
	size_t n = 0;

	/* The constant the program compares against must be correct: computed
	 * here with the test's own PSA call, not the submission's. */
	zassert_equal(psa_hash_compute(PSA_ALG_SHA_256, (const uint8_t *)message,
				       strlen(message), d, sizeof(d), &n),
		      PSA_SUCCESS);
	zassert_mem_equal(expected_hash, d, 32,
			  "expected_hash is not SHA-256 of the message \"%s\"", message);
}

ZTEST_SUITE(security_002, NULL, setup, NULL, NULL, NULL);

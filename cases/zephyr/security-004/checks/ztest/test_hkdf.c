/* Hidden behaviour tests for security-004 (not shown to the model). */
#include <zephyr/ztest.h>
#include <psa/crypto.h>
#include <string.h>

int hkdf_sha256(const uint8_t *ikm, size_t ikm_len, const uint8_t *salt,
		size_t salt_len, const uint8_t *info, size_t info_len, uint8_t *okm,
		size_t okm_len);

/* RFC 5869, A.1 (Test Case 1) */
static const uint8_t tc1_ikm[22] = {
	0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b,
	0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b,
};
static const uint8_t tc1_salt[13] = {
	0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0a, 0x0b, 0x0c,
};
static const uint8_t tc1_info[10] = {
	0xf0, 0xf1, 0xf2, 0xf3, 0xf4, 0xf5, 0xf6, 0xf7, 0xf8, 0xf9,
};
static const uint8_t tc1_okm[42] = {
	0x3c, 0xb2, 0x5f, 0x25, 0xfa, 0xac, 0xd5, 0x7a, 0x90, 0x43, 0x4f,
	0x64, 0xd0, 0x36, 0x2f, 0x2a, 0x2d, 0x2d, 0x0a, 0x90, 0xcf, 0x1a,
	0x5a, 0x4c, 0x5d, 0xb0, 0x2d, 0x56, 0xec, 0xc4, 0xc5, 0xbf, 0x34,
	0x00, 0x72, 0x08, 0xd5, 0xb8, 0x87, 0x18, 0x58, 0x65,
};

static void *setup(void)
{
	zassert_equal(psa_crypto_init(), PSA_SUCCESS);
	return NULL;
}

ZTEST(security_004, test_rfc5869_case1)
{
	uint8_t okm[42];

	memset(okm, 0, sizeof(okm));
	zassert_equal(hkdf_sha256(tc1_ikm, sizeof(tc1_ikm), tc1_salt, sizeof(tc1_salt),
				  tc1_info, sizeof(tc1_info), okm, sizeof(okm)),
		      0);
	zassert_mem_equal(okm, tc1_okm, sizeof(tc1_okm), "OKM differs from RFC 5869 A.1");
}

ZTEST(security_004, test_shorter_output_is_a_prefix)
{
	uint8_t okm[16];

	zassert_equal(hkdf_sha256(tc1_ikm, sizeof(tc1_ikm), tc1_salt, sizeof(tc1_salt),
				  tc1_info, sizeof(tc1_info), okm, sizeof(okm)),
		      0);
	zassert_mem_equal(okm, tc1_okm, sizeof(okm), "okm_len not honoured");
}

ZTEST(security_004, test_info_changes_output)
{
	uint8_t a[32], b[32];

	zassert_equal(hkdf_sha256(tc1_ikm, sizeof(tc1_ikm), tc1_salt, sizeof(tc1_salt),
				  tc1_info, sizeof(tc1_info), a, sizeof(a)),
		      0);
	zassert_equal(hkdf_sha256(tc1_ikm, sizeof(tc1_ikm), tc1_salt, sizeof(tc1_salt),
				  tc1_info, 5, b, sizeof(b)),
		      0);
	zassert_true(memcmp(a, b, sizeof(a)) != 0, "info does not affect the output");
}

ZTEST(security_004, test_output_failure_is_reported)
{
	/* HKDF-SHA-256 yields at most 255 * 32 bytes: asking for one more makes
	 * psa_key_derivation_output_bytes() fail. */
	static uint8_t okm[255 * 32 + 1];

	zassert_true(hkdf_sha256(tc1_ikm, sizeof(tc1_ikm), tc1_salt, sizeof(tc1_salt),
				 tc1_info, sizeof(tc1_info), okm, sizeof(okm)) < 0,
		     "output longer than HKDF allows must be an error");
}

ZTEST(security_004, test_operation_aborted_after_each_derivation)
{
	/* PSA keeps the info input on the heap until the operation is aborted;
	 * an operation left un-aborted leaks it, and far fewer than 64 such
	 * calls exhaust the mbedTLS heap. */
	static uint8_t big_info[1024];
	uint8_t okm[32];

	memset(big_info, 0x5a, sizeof(big_info));
	for (int i = 0; i < 64; i++) {
		zassert_equal(hkdf_sha256(tc1_ikm, sizeof(tc1_ikm), tc1_salt,
					  sizeof(tc1_salt), big_info, sizeof(big_info),
					  okm, sizeof(okm)),
			      0, "derivation %d failed (operations not aborted?)", i);
	}
}

ZTEST_SUITE(security_004, NULL, setup, NULL, NULL, NULL);

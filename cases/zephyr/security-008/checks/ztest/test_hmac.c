/* Hidden behaviour tests for security-008 (not shown to the model). */
#include <zephyr/ztest.h>
#include <psa/crypto.h>
#include <string.h>

int hmac_sha256(const uint8_t *key, size_t key_len, const uint8_t *msg,
		size_t msg_len, uint8_t mac[32]);

/* RFC 4231 test cases 1 and 2 */
static const uint8_t tc1_key[20] = {
	0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b,
	0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b, 0x0b,
};
static const uint8_t tc1_mac[32] = {
	0xb0, 0x34, 0x4c, 0x61, 0xd8, 0xdb, 0x38, 0x53, 0x5c, 0xa8, 0xaf,
	0xce, 0xaf, 0x0b, 0xf1, 0x2b, 0x88, 0x1d, 0xc2, 0x00, 0xc9, 0x83,
	0x3d, 0xa7, 0x26, 0xe9, 0x37, 0x6c, 0x2e, 0x32, 0xcf, 0xf7,
};
static const uint8_t tc2_mac[32] = {
	0x5b, 0xdc, 0xc1, 0x46, 0xbf, 0x60, 0x75, 0x4e, 0x6a, 0x04, 0x24,
	0x26, 0x08, 0x95, 0x75, 0xc7, 0x5a, 0x00, 0x3f, 0x08, 0x9d, 0x27,
	0x39, 0x83, 0x9d, 0xec, 0x58, 0xb9, 0x64, 0xec, 0x38, 0x43,
};

static void *setup(void)
{
	zassert_equal(psa_crypto_init(), PSA_SUCCESS);
	return NULL;
}

ZTEST(security_008, test_rfc4231_case1)
{
	uint8_t mac[32];

	zassert_equal(hmac_sha256(tc1_key, sizeof(tc1_key), (const uint8_t *)"Hi There", 8,
				  mac),
		      0);
	zassert_mem_equal(mac, tc1_mac, 32, "HMAC differs from RFC 4231 case 1");
}

ZTEST(security_008, test_rfc4231_case2_short_key)
{
	static const char data[] = "what do ya want for nothing?";
	uint8_t mac[32];

	zassert_equal(hmac_sha256((const uint8_t *)"Jefe", 4, (const uint8_t *)data,
				  sizeof(data) - 1, mac),
		      0);
	zassert_mem_equal(mac, tc2_mac, 32, "HMAC differs from RFC 4231 case 2");
}

ZTEST(security_008, test_no_key_slot_leak)
{
	uint8_t mac[32];

	/* more calls than PSA has key slots: a key leaked per call exhausts them */
	for (int i = 0; i < 40; i++) {
		zassert_equal(hmac_sha256(tc1_key, sizeof(tc1_key),
					  (const uint8_t *)"Hi There", 8, mac),
			      0, "call %d failed (key slots leaked?)", i);
	}
	zassert_mem_equal(mac, tc1_mac, 32);
}

ZTEST_SUITE(security_008, NULL, setup, NULL, NULL, NULL);

/* Hidden behaviour tests for security-006 (not shown to the model). */
#include <zephyr/ztest.h>
#include <psa/crypto.h>

int import_protected_aes_key(const uint8_t key[16], psa_key_id_t *key_id);

static const uint8_t k[16] = {
	0x2b, 0x7e, 0x15, 0x16, 0x28, 0xae, 0xd2, 0xa6,
	0xab, 0xf7, 0x15, 0x88, 0x09, 0xcf, 0x4f, 0x3c,
};

static void *setup(void)
{
	zassert_equal(psa_crypto_init(), PSA_SUCCESS);
	return NULL;
}

ZTEST(security_006, test_policy)
{
	psa_key_id_t id = PSA_KEY_ID_NULL;
	psa_key_attributes_t attr = PSA_KEY_ATTRIBUTES_INIT;
	uint8_t buf[48];
	size_t n = 0;

	zassert_equal(import_protected_aes_key(k, &id), 0);
	zassert_equal(psa_get_key_attributes(id, &attr), PSA_SUCCESS, "key id is not valid");
	zassert_equal(psa_get_key_type(&attr), PSA_KEY_TYPE_AES);
	zassert_equal(psa_get_key_bits(&attr), 128);
	zassert_equal(psa_get_key_algorithm(&attr), PSA_ALG_CBC_NO_PADDING);
	zassert_equal(psa_get_key_usage_flags(&attr) & PSA_KEY_USAGE_EXPORT, 0,
		      "key is exportable");
	psa_reset_key_attributes(&attr);

	zassert_equal(psa_export_key(id, buf, sizeof(buf), &n), PSA_ERROR_NOT_PERMITTED,
		      "export of key material was not denied");
	/* usable for what it is for: encryption */
	zassert_equal(psa_cipher_encrypt(id, PSA_ALG_CBC_NO_PADDING, k, 16, buf,
					 sizeof(buf), &n),
		      PSA_SUCCESS, "key cannot encrypt");
	/* and nothing else: encrypt-only usage */
	zassert_equal(psa_cipher_decrypt(id, PSA_ALG_CBC_NO_PADDING, buf, n, buf + 32,
					 16, &n),
		      PSA_ERROR_NOT_PERMITTED, "key may also decrypt");
	psa_destroy_key(id);
}

/* An import that PSA refuses must be reported as an error, not as a key id.
 * Fill every volatile key slot with the test's own keys so the next import
 * fails (PSA_ERROR_INSUFFICIENT_MEMORY), then call the submission. */
#define MAX_FILL 1024
static psa_key_id_t fill[MAX_FILL];

ZTEST(security_006, test_import_failure_reported)
{
	psa_key_attributes_t attr = PSA_KEY_ATTRIBUTES_INIT;
	psa_key_id_t id = PSA_KEY_ID_NULL;
	int n = 0;
	int ret;

	psa_set_key_type(&attr, PSA_KEY_TYPE_AES);
	psa_set_key_bits(&attr, 128);
	psa_set_key_algorithm(&attr, PSA_ALG_CBC_NO_PADDING);
	psa_set_key_usage_flags(&attr, PSA_KEY_USAGE_ENCRYPT);
	while (n < MAX_FILL && psa_import_key(&attr, k, sizeof(k), &fill[n]) == PSA_SUCCESS) {
		n++;
	}
	zassert_true(n < MAX_FILL, "key store never filled up");

	ret = import_protected_aes_key(k, &id);
	for (int i = 0; i < n; i++) {
		psa_destroy_key(fill[i]);
	}
	zassert_true(ret < 0, "failed psa_import_key() reported as success (%d)", ret);
}

ZTEST_SUITE(security_006, NULL, setup, NULL, NULL, NULL);

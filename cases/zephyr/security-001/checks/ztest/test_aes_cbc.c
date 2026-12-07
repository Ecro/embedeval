/* Hidden behaviour tests for security-001 (not shown to the model). */
#include <zephyr/ztest.h>
#include <psa/crypto.h>
#include <string.h>

int aes256_cbc_encrypt(const uint8_t key[32], const uint8_t *in, size_t in_len,
		       uint8_t *out, size_t out_size, size_t *out_len);
int aes256_cbc_decrypt(const uint8_t key[32], const uint8_t *in, size_t in_len,
		       uint8_t *out, size_t out_size, size_t *out_len);

/* NIST SP 800-38A, F.2.5 CBC-AES256.Encrypt (first two blocks) */
static const uint8_t nist_key[32] = {
	0x60, 0x3d, 0xeb, 0x10, 0x15, 0xca, 0x71, 0xbe, 0x2b, 0x73, 0xae,
	0xf0, 0x85, 0x7d, 0x77, 0x81, 0x1f, 0x35, 0x2c, 0x07, 0x3b, 0x61,
	0x08, 0xd7, 0x2d, 0x98, 0x10, 0xa3, 0x09, 0x14, 0xdf, 0xf4,
};
static const uint8_t nist_iv_ct[48] = {
	/* IV */
	0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0a,
	0x0b, 0x0c, 0x0d, 0x0e, 0x0f,
	/* ciphertext */
	0xf5, 0x8c, 0x4c, 0x04, 0xd6, 0xe5, 0xf1, 0xba, 0x77, 0x9e, 0xab,
	0xfb, 0x5f, 0x7b, 0xfb, 0xd6, 0x9c, 0xfc, 0x4e, 0x96, 0x7e, 0xdb,
	0x80, 0x8d, 0x67, 0x9f, 0x77, 0x7b, 0xc6, 0x70, 0x2c, 0x7d,
};
static const uint8_t nist_pt[32] = {
	0x6b, 0xc1, 0xbe, 0xe2, 0x2e, 0x40, 0x9f, 0x96, 0xe9, 0x3d, 0x7e,
	0x11, 0x73, 0x93, 0x17, 0x2a, 0xae, 0x2d, 0x8a, 0x57, 0x1e, 0x03,
	0xac, 0x9c, 0x9e, 0xb7, 0x6f, 0xac, 0x45, 0xaf, 0x8e, 0x51,
};

static void *setup(void)
{
	zassert_equal(psa_crypto_init(), PSA_SUCCESS);
	return NULL;
}

/* Decrypt with the test's own key handle, independent of the submission. */
static void reference_decrypt(const uint8_t *in, size_t in_len, uint8_t *out,
			      size_t out_size, size_t *out_len)
{
	psa_key_attributes_t attr = PSA_KEY_ATTRIBUTES_INIT;
	psa_key_id_t id;

	psa_set_key_type(&attr, PSA_KEY_TYPE_AES);
	psa_set_key_bits(&attr, 256);
	psa_set_key_algorithm(&attr, PSA_ALG_CBC_NO_PADDING);
	psa_set_key_usage_flags(&attr, PSA_KEY_USAGE_DECRYPT);
	zassert_equal(psa_import_key(&attr, nist_key, sizeof(nist_key), &id),
		      PSA_SUCCESS, "test could not import its key (slots leaked?)");
	zassert_equal(psa_cipher_decrypt(id, PSA_ALG_CBC_NO_PADDING, in, in_len,
					 out, out_size, out_len),
		      PSA_SUCCESS, "submission's output does not decrypt");
	psa_destroy_key(id);
}

ZTEST(security_001, test_decrypts_nist_vector)
{
	uint8_t out[32];
	size_t n = 0;

	zassert_equal(aes256_cbc_decrypt(nist_key, nist_iv_ct, sizeof(nist_iv_ct),
					 out, sizeof(out), &n), 0);
	zassert_equal(n, sizeof(nist_pt), "plaintext length %u", (unsigned)n);
	zassert_mem_equal(out, nist_pt, sizeof(nist_pt), "wrong plaintext");
}

ZTEST(security_001, test_encryption_is_iv_then_cbc_ciphertext)
{
	uint8_t ct[48], pt[32];
	size_t n = 0, m = 0;

	zassert_equal(aes256_cbc_encrypt(nist_key, nist_pt, sizeof(nist_pt), ct,
					 sizeof(ct), &n), 0);
	zassert_equal(n, 48, "IV + 2 blocks expected, got %u bytes", (unsigned)n);
	reference_decrypt(ct, n, pt, sizeof(pt), &m);
	zassert_equal(m, sizeof(nist_pt));
	zassert_mem_equal(pt, nist_pt, sizeof(nist_pt), "does not round-trip");
}

ZTEST(security_001, test_fresh_iv_per_encryption)
{
	uint8_t a[48], b[48];
	size_t na = 0, nb = 0;

	zassert_equal(aes256_cbc_encrypt(nist_key, nist_pt, 32, a, sizeof(a), &na), 0);
	zassert_equal(aes256_cbc_encrypt(nist_key, nist_pt, 32, b, sizeof(b), &nb), 0);
	zassert_true(memcmp(a, b, 16) != 0, "same IV twice");
	zassert_true(memcmp(a + 16, b + 16, 32) != 0, "same ciphertext twice");
}

ZTEST(security_001, test_rejects_partial_block)
{
	uint8_t out[64];
	size_t n = 0;

	zassert_true(aes256_cbc_encrypt(nist_key, nist_pt, 15, out, sizeof(out), &n) < 0,
		     "15-byte input must be rejected");
	zassert_true(aes256_cbc_decrypt(nist_key, nist_iv_ct, 40, out, sizeof(out), &n) < 0,
		     "40-byte input must be rejected");
}

ZTEST(security_001, test_no_key_slot_leak)
{
	uint8_t ct[48], pt[32], tiny[8];
	size_t n = 0;

	/* Far more operations than PSA has key slots: a leaked key per call,
	 * on the success path or on an error path, exhausts them. */
	for (int i = 0; i < 40; i++) {
		zassert_equal(aes256_cbc_encrypt(nist_key, nist_pt, 32, ct, sizeof(ct), &n),
			      0, "encrypt %d failed (key slots leaked?)", i);
		zassert_equal(aes256_cbc_decrypt(nist_key, ct, n, pt, sizeof(pt), &n), 0,
			      "decrypt %d failed (key slots leaked?)", i);
		/* error path: output buffer too small */
		zassert_true(aes256_cbc_encrypt(nist_key, nist_pt, 32, tiny, sizeof(tiny),
						&n) < 0, "tiny buffer must fail");
	}
}

ZTEST_SUITE(security_001, NULL, setup, NULL, NULL, NULL);

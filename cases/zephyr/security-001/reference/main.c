#include <zephyr/kernel.h>
#include <psa/crypto.h>
#include <string.h>

#define AES_KEY_SIZE 32
#define AES_BLOCK_SIZE 16

static const uint8_t aes_key[AES_KEY_SIZE] = {
	0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07,
	0x08, 0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x0e, 0x0f,
	0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17,
	0x18, 0x19, 0x1a, 0x1b, 0x1c, 0x1d, 0x1e, 0x1f,
};

static const uint8_t plaintext[AES_BLOCK_SIZE] = {
	'H', 'e', 'l', 'l', 'o', ' ', 'Z', 'e',
	'p', 'h', 'y', 'r', '!', 0x00, 0x00, 0x00,
};

static psa_status_t import_aes_key(const uint8_t key[AES_KEY_SIZE],
				   psa_key_id_t *key_id)
{
	psa_key_attributes_t attributes = PSA_KEY_ATTRIBUTES_INIT;

	psa_set_key_type(&attributes, PSA_KEY_TYPE_AES);
	psa_set_key_bits(&attributes, 256);
	psa_set_key_algorithm(&attributes, PSA_ALG_CBC_NO_PADDING);
	psa_set_key_usage_flags(&attributes,
				PSA_KEY_USAGE_ENCRYPT | PSA_KEY_USAGE_DECRYPT);

	return psa_import_key(&attributes, key, AES_KEY_SIZE, key_id);
}

int aes256_cbc_encrypt(const uint8_t key[32], const uint8_t *in, size_t in_len,
		       uint8_t *out, size_t out_size, size_t *out_len)
{
	psa_key_id_t key_id;
	psa_status_t status;

	if (in_len == 0 || (in_len % AES_BLOCK_SIZE) != 0) {
		return -1;
	}

	status = import_aes_key(key, &key_id);
	if (status != PSA_SUCCESS) {
		printk("Key import failed: %d\n", status);
		return -1;
	}

	/* psa_cipher_encrypt generates a random IV and writes IV || ciphertext */
	status = psa_cipher_encrypt(key_id, PSA_ALG_CBC_NO_PADDING, in, in_len,
				    out, out_size, out_len);
	psa_destroy_key(key_id);
	if (status != PSA_SUCCESS) {
		printk("Encryption failed: %d\n", status);
		return -1;
	}
	return 0;
}

int aes256_cbc_decrypt(const uint8_t key[32], const uint8_t *in, size_t in_len,
		       uint8_t *out, size_t out_size, size_t *out_len)
{
	psa_key_id_t key_id;
	psa_status_t status;

	if (in_len < 2 * AES_BLOCK_SIZE || (in_len % AES_BLOCK_SIZE) != 0) {
		return -1;
	}

	status = import_aes_key(key, &key_id);
	if (status != PSA_SUCCESS) {
		printk("Key import failed: %d\n", status);
		return -1;
	}

	status = psa_cipher_decrypt(key_id, PSA_ALG_CBC_NO_PADDING, in, in_len,
				    out, out_size, out_len);
	psa_destroy_key(key_id);
	if (status != PSA_SUCCESS) {
		printk("Decryption failed: %d\n", status);
		return -1;
	}
	return 0;
}

int main(void)
{
	psa_status_t status;
	uint8_t ciphertext[AES_BLOCK_SIZE + AES_BLOCK_SIZE];
	uint8_t decrypted[AES_BLOCK_SIZE];
	size_t ct_len, pt_len;

	status = psa_crypto_init();
	if (status != PSA_SUCCESS) {
		printk("PSA crypto init failed: %d\n", status);
		return -1;
	}

	if (aes256_cbc_encrypt(aes_key, plaintext, sizeof(plaintext), ciphertext,
			       sizeof(ciphertext), &ct_len) != 0) {
		return -1;
	}
	if (aes256_cbc_decrypt(aes_key, ciphertext, ct_len, decrypted,
			       sizeof(decrypted), &pt_len) != 0) {
		return -1;
	}

	if (pt_len == sizeof(plaintext) &&
	    memcmp(plaintext, decrypted, sizeof(plaintext)) == 0) {
		printk("AES-256-CBC encrypt/decrypt OK\n");
	} else {
		printk("AES-256-CBC verify FAILED\n");
	}
	return 0;
}

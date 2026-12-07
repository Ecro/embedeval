#include <zephyr/kernel.h>
#include <psa/crypto.h>
#include <psa/protected_storage.h>
#include <string.h>

#define SECRET_UID  42U
#define SECRET_SIZE 10

static const uint8_t secret[SECRET_SIZE] = "TopSecret";

int secret_store(psa_storage_uid_t uid, const uint8_t *data, size_t len)
{
	psa_status_t status = psa_ps_set(uid, len, data, PSA_STORAGE_FLAG_NONE);

	if (status != PSA_SUCCESS) {
		printk("psa_ps_set failed: %d\n", status);
		return -1;
	}
	return 0;
}

int secret_load(psa_storage_uid_t uid, uint8_t *buf, size_t buf_size,
		size_t *out_len)
{
	psa_status_t status = psa_ps_get(uid, 0, buf_size, buf, out_len);

	if (status != PSA_SUCCESS) {
		printk("psa_ps_get failed: %d\n", status);
		return -1;
	}
	return 0;
}

int main(void)
{
	psa_status_t status;
	uint8_t retrieved[SECRET_SIZE];
	size_t actual_length;

	status = psa_crypto_init();
	if (status != PSA_SUCCESS) {
		printk("PSA crypto init failed: %d\n", status);
		return -1;
	}

	if (secret_store(SECRET_UID, secret, sizeof(secret)) != 0) {
		return -1;
	}
	if (secret_load(SECRET_UID, retrieved, sizeof(retrieved), &actual_length) != 0) {
		return -1;
	}

	if (actual_length != sizeof(secret)) {
		printk("PS FAILED: length mismatch %zu != %zu\n",
		       actual_length, sizeof(secret));
		return -1;
	}

	if (memcmp(secret, retrieved, sizeof(secret)) == 0) {
		printk("PS OK\n");
	} else {
		printk("PS FAILED\n");
	}

	return 0;
}

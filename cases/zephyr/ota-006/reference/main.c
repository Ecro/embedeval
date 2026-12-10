#include <zephyr/kernel.h>
#include <zephyr/dfu/mcuboot.h>
#include <zephyr/dfu/flash_img.h>
#include <psa/crypto.h>
#include <string.h>
#include <errno.h>

#define IMAGE_SIZE  4096

static uint8_t image_buf[IMAGE_SIZE];
static struct flash_img_context ctx;

/* SHA-256 of the simulated image: image_buf[i] = i & 0xFF, 4096 bytes */
static const uint8_t expected_hash[32] = {
	0xc8, 0xf5, 0xd0, 0x34, 0x1d, 0x54, 0xd9, 0x51,
	0xa7, 0x1b, 0x13, 0x6e, 0x6e, 0x2a, 0xfc, 0xb1,
	0x4d, 0x11, 0xed, 0x84, 0x89, 0xa7, 0xae, 0x12,
	0x6a, 0x8f, 0xee, 0x0d, 0xf6, 0xec, 0xf1, 0x93,
};

static int compute_hash(const uint8_t *data, size_t len, uint8_t *out_hash)
{
	psa_status_t status;
	size_t hash_len = 0;

	status = psa_hash_compute(PSA_ALG_SHA_256, data, len,
				  out_hash, 32, &hash_len);
	if (status != PSA_SUCCESS) {
		printk("psa_hash_compute failed: %d\n", (int)status);
		return -EIO;
	}

	return 0;
}

static int verify_hash(const uint8_t *computed, const uint8_t *expected)
{
	if (memcmp(computed, expected, 32) != 0) {
		printk("Hash mismatch - aborting OTA\n");
		return -EBADMSG;
	}
	return 0;
}

int main(void)
{
	int ret;
	uint8_t computed_hash[32];

	printk("OTA hash verification demo\n");

	/* Step 1: Simulate download: populate image_buf */
	for (size_t i = 0; i < IMAGE_SIZE; i++) {
		image_buf[i] = (uint8_t)(i & 0xFF);
	}

	/* Step 2: Compute hash BEFORE any flash write */
	ret = compute_hash(image_buf, IMAGE_SIZE, computed_hash);
	if (ret < 0) {
		printk("Hash computation failed: %d\n", ret);
		return ret;
	}

	/* Step 3: Verify hash against known-good value */
	ret = verify_hash(computed_hash, expected_hash);
	if (ret < 0) {
		printk("Hash verification failed - not writing to flash\n");
		return ret;
	}

	printk("Hash verified OK - proceeding with flash write\n");

	/* Step 4: Only now write to the secondary slot */
	ret = flash_img_init(&ctx);
	if (ret < 0) {
		printk("flash_img_init failed: %d\n", ret);
		return ret;
	}

	ret = flash_img_buffered_write(&ctx, image_buf, IMAGE_SIZE, true);
	if (ret < 0) {
		printk("flash_img_buffered_write failed: %d\n", ret);
		return ret;
	}

	/* Step 5: only a verified, fully written image is offered to MCUboot */
	ret = boot_request_upgrade(BOOT_UPGRADE_TEST);
	if (ret < 0) {
		printk("boot_request_upgrade failed: %d\n", ret);
		return ret;
	}

	printk("OTA image written successfully\n");
	k_sleep(K_FOREVER);
	return 0;
}

#include <zephyr/kernel.h>
#include <zephyr/dfu/flash_img.h>
#include <zephyr/dfu/mcuboot.h>

#define CHUNK_SIZE        256
#define TOTAL_IMAGE_SIZE  65536

static uint8_t chunk[CHUNK_SIZE];
static struct flash_img_context ctx;

static void report_progress(size_t received, size_t total)
{
	if (total == 0) {
		printk("Progress: unknown (total size not set)\n");
		return;
	}

	uint8_t pct = (uint8_t)((received * 100U) / total);

	printk("OTA progress: %u%%\n", (unsigned int)pct);
}

static int ota_download(void)
{
	int ret;
	size_t bytes_received = 0;
	size_t num_chunks = TOTAL_IMAGE_SIZE / CHUNK_SIZE;

	ret = flash_img_init(&ctx);
	if (ret < 0) {
		printk("flash_img_init failed: %d\n", ret);
		return ret;
	}

	for (size_t i = 0; i < num_chunks; i++) {
		bool last = (i == num_chunks - 1);

		ret = flash_img_buffered_write(&ctx, chunk, CHUNK_SIZE, last);
		if (ret < 0) {
			printk("flash_img_buffered_write failed at chunk %zu: %d\n", i + 1, ret);
			(void)boot_erase_img_bank(flash_img_get_upload_slot());
			return ret;
		}

		bytes_received += CHUNK_SIZE;
		report_progress(bytes_received, TOTAL_IMAGE_SIZE);
	}

	ret = boot_request_upgrade(BOOT_UPGRADE_TEST);
	if (ret < 0) {
		printk("boot_request_upgrade failed: %d\n", ret);
		return ret;
	}

	return 0;
}

int main(void)
{
	int ret;

	printk("OTA progress reporting demo\n");

	ret = ota_download();
	if (ret < 0) {
		printk("OTA download failed: %d\n", ret);
		return ret;
	}

	printk("OTA download complete\n");
	k_sleep(K_FOREVER);
	return 0;
}

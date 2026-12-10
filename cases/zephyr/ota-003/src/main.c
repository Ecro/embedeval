#include <zephyr/kernel.h>
#include <zephyr/dfu/mcuboot.h>
#include <zephyr/dfu/flash_img.h>
#include <zephyr/sys/reboot.h>

#define CHUNK_SIZE  256
#define TOTAL_SIZE  4096
#define NUM_CHUNKS  (TOTAL_SIZE / CHUNK_SIZE)

static uint8_t chunk[CHUNK_SIZE];
static struct flash_img_context ctx;

static void abort_update(void)
{
	int err = boot_erase_img_bank(flash_img_get_upload_slot());

	if (err < 0) {
		printk("boot_erase_img_bank failed: %d\n", err);
	}
}

int main(void)
{
	int ret;
	int i;

	ret = flash_img_init(&ctx);
	if (ret < 0) {
		printk("flash_img_init failed: %d\n", ret);
		return ret;
	}

	for (i = 0; i < NUM_CHUNKS; i++) {
		bool last = (i == NUM_CHUNKS - 1);

		printk("Writing chunk %d/%d\n", i + 1, NUM_CHUNKS);
		ret = flash_img_buffered_write(&ctx, chunk, sizeof(chunk), last);
		if (ret < 0) {
			printk("flash_img_buffered_write failed at chunk %d: %d\n", i + 1, ret);
			abort_update();
			return ret;
		}
	}

	ret = boot_request_upgrade(BOOT_UPGRADE_TEST);
	if (ret < 0) {
		printk("boot_request_upgrade failed: %d\n", ret);
		abort_update();
		return ret;
	}

	printk("DFU complete, resetting\n");
	sys_reboot(SYS_REBOOT_COLD);

	return 0;
}

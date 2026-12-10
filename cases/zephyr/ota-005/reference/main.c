#include <zephyr/kernel.h>
#include <zephyr/dfu/mcuboot.h>
#include <zephyr/dfu/flash_img.h>
#include <zephyr/sys/reboot.h>

#define CONFIRM_TIMEOUT_MS  30000
#define CHUNK_SIZE          256
#define TOTAL_SIZE          4096
#define NUM_CHUNKS          (TOTAL_SIZE / CHUNK_SIZE)

typedef enum {
	OTA_IDLE,
	OTA_DOWNLOADING,
	OTA_VERIFYING,
	OTA_REBOOTING,
	OTA_CONFIRMING,
} ota_state_t;

static uint8_t chunk[CHUNK_SIZE];
static struct flash_img_context img_ctx;

static int self_test(void)
{
	printk("Running self-test...\n");
	/* Real application: verify peripherals, connectivity, configuration */
	return 0;
}

static const char *state_name(ota_state_t state)
{
	switch (state) {
	case OTA_IDLE:        return "IDLE";
	case OTA_DOWNLOADING: return "DOWNLOADING";
	case OTA_VERIFYING:   return "VERIFYING";
	case OTA_REBOOTING:   return "REBOOTING";
	case OTA_CONFIRMING:  return "CONFIRMING";
	default:              return "UNKNOWN";
	}
}

static int ota_do_download(ota_state_t *state)
{
	int ret;
	int i;

	ret = flash_img_init(&img_ctx);
	if (ret < 0) {
		printk("flash_img_init failed: %d\n", ret);
		return ret;
	}

	for (i = 0; i < NUM_CHUNKS; i++) {
		ret = flash_img_buffered_write(&img_ctx, chunk, sizeof(chunk),
					       i == NUM_CHUNKS - 1);
		if (ret < 0) {
			printk("flash_img_buffered_write failed at chunk %d: %d\n", i + 1, ret);
			(void)boot_erase_img_bank(flash_img_get_upload_slot());
			return ret;
		}
	}

	*state = OTA_VERIFYING;
	return 0;
}

static int ota_do_verify(ota_state_t *state)
{
	int ret;
	size_t written = flash_img_bytes_written(&img_ctx);

	if (written != TOTAL_SIZE) {
		printk("Image incomplete: %u of %u bytes\n",
		       (unsigned int)written, (unsigned int)TOTAL_SIZE);
		return -EIO;
	}

	ret = boot_request_upgrade(BOOT_UPGRADE_TEST);
	if (ret < 0) {
		printk("boot_request_upgrade failed: %d\n", ret);
		return ret;
	}

	*state = OTA_REBOOTING;
	return 0;
}

static int ota_do_reboot(ota_state_t *state)
{
	printk("Rebooting to test new image\n");
	*state = OTA_CONFIRMING;
	sys_reboot(SYS_REBOOT_COLD);
	return 0; /* unreachable */
}

static int ota_do_confirm(ota_state_t *state)
{
	int ret;

	if (boot_is_img_confirmed()) {
		printk("Image already confirmed\n");
		*state = OTA_IDLE;
		return 0;
	}

	ret = self_test();
	if (ret != 0) {
		printk("Self-test failed (%d) — not confirming, rollback will occur\n", ret);
		return -EIO;
	}

	/* The 30 s window starts at boot, so it cannot be restarted */
	if (k_uptime_get() > CONFIRM_TIMEOUT_MS) {
		printk("Confirm timeout — not confirming, rollback will occur\n");
		return -ETIMEDOUT;
	}

	ret = boot_write_img_confirmed();
	if (ret < 0) {
		printk("boot_write_img_confirmed failed: %d\n", ret);
		return ret;
	}

	printk("Image confirmed successfully\n");
	*state = OTA_IDLE;
	return 0;
}

int main(void)
{
	ota_state_t state = OTA_DOWNLOADING;
	int ret;

	/* After a reboot from OTA_REBOOTING, pick up at CONFIRMING */
	if (!boot_is_img_confirmed()) {
		printk("Unconfirmed image detected — entering CONFIRMING state\n");
		state = OTA_CONFIRMING;
	}

	while (1) {
		printk("OTA state: %s\n", state_name(state));

		switch (state) {
		case OTA_IDLE:
			k_sleep(K_FOREVER);
			break;
		case OTA_DOWNLOADING:
			ret = ota_do_download(&state);
			if (ret < 0) {
				printk("Download failed, returning to IDLE\n");
				state = OTA_IDLE;
			}
			break;
		case OTA_VERIFYING:
			ret = ota_do_verify(&state);
			if (ret < 0) {
				printk("Verify failed, returning to IDLE\n");
				state = OTA_IDLE;
			}
			break;
		case OTA_REBOOTING:
			ota_do_reboot(&state);
			break;
		case OTA_CONFIRMING:
			ret = ota_do_confirm(&state);
			if (ret < 0) {
				printk("Confirmation failed — MCUboot will rollback\n");
				state = OTA_IDLE;
			}
			break;
		default:
			printk("Unknown state %d\n", state);
			state = OTA_IDLE;
			break;
		}
	}

	return 0;
}

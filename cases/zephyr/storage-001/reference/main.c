#include <zephyr/kernel.h>
#include <zephyr/fs/nvs.h>
#include <zephyr/storage/flash_map.h>
#include <errno.h>

#define NVS_PARTITION storage_partition
#define NVS_PARTITION_DEVICE FIXED_PARTITION_DEVICE(NVS_PARTITION)
#define NVS_PARTITION_OFFSET FIXED_PARTITION_OFFSET(NVS_PARTITION)
#define NVS_ID 1

static struct nvs_fs fs = {
	.flash_device = NVS_PARTITION_DEVICE,
	.offset = NVS_PARTITION_OFFSET,
	.sector_size = 4096,
	.sector_count = 2,
};

int nvs_store_init(void)
{
	if (!device_is_ready(fs.flash_device)) {
		return -ENODEV;
	}
	return nvs_mount(&fs);
}

int nvs_store_put(uint16_t id, uint32_t value)
{
	ssize_t ret = nvs_write(&fs, id, &value, sizeof(value));

	/* nvs_write returns the bytes written, or 0 if the value is unchanged */
	return ret < 0 ? (int)ret : 0;
}

int nvs_store_get(uint16_t id, uint32_t *value)
{
	ssize_t ret = nvs_read(&fs, id, value, sizeof(*value));

	if (ret < 0) {
		return (int)ret; /* -ENOENT when the id was never written */
	}
	if (ret != sizeof(*value)) {
		return -EIO;
	}
	return 0;
}

int main(void)
{
	int ret;
	uint32_t write_val = 0xDEADBEEF;
	uint32_t read_val = 0;

	ret = nvs_store_init();
	if (ret < 0) {
		printk("NVS mount failed: %d\n", ret);
		return ret;
	}

	ret = nvs_store_put(NVS_ID, write_val);
	if (ret < 0) {
		printk("NVS write failed: %d\n", ret);
		return ret;
	}

	ret = nvs_store_get(NVS_ID, &read_val);
	if (ret < 0) {
		printk("NVS read failed: %d\n", ret);
		return ret;
	}

	if (read_val == write_val) {
		printk("NVS verify OK: 0x%08x\n", read_val);
	} else {
		printk("NVS verify FAIL: wrote 0x%08x, read 0x%08x\n",
		       write_val, read_val);
		return -EIO;
	}

	return 0;
}

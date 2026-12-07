#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/dma.h>
#include <zephyr/cache.h>
#include <string.h>

#define DMA_CHANNEL   0
#define TRANSFER_SIZE 64

static uint8_t src_buf[TRANSFER_SIZE] __aligned(32);
static uint8_t dst_buf[TRANSFER_SIZE] __aligned(32);
static K_SEM_DEFINE(dma_sem, 0, 1);
static volatile int dma_status;

static void dma_callback(const struct device *dev, void *user_data,
			 uint32_t channel, int status)
{
	ARG_UNUSED(dev);
	ARG_UNUSED(user_data);
	ARG_UNUSED(channel);
	dma_status = status;
	k_sem_give(&dma_sem);
}

int dma_copy(void *dst, const void *src, size_t len)
{
	const struct device *const dma_dev = DEVICE_DT_GET(DT_NODELABEL(dma0));
	int ret;

	if (!device_is_ready(dma_dev)) {
		return -ENODEV;
	}

	/* Flush the source so DMA reads what the CPU wrote; invalidate the
	 * destination so no dirty line is written back over the DMA data. */
	sys_cache_data_flush_range((void *)src, len);
	sys_cache_data_invd_range(dst, len);

	struct dma_block_config block_cfg = {
		.source_address = (uintptr_t)src,
		.dest_address = (uintptr_t)dst,
		.block_size = len,
	};

	struct dma_config dma_cfg = {
		.channel_direction = MEMORY_TO_MEMORY,
		.source_data_size = 1,
		.dest_data_size = 1,
		.source_burst_length = 1,
		.dest_burst_length = 1,
		.dma_callback = dma_callback,
		.block_count = 1,
		.head_block = &block_cfg,
	};

	k_sem_reset(&dma_sem);

	ret = dma_config(dma_dev, DMA_CHANNEL, &dma_cfg);
	if (ret < 0) {
		printk("DMA config failed: %d\n", ret);
		return ret;
	}

	ret = dma_start(dma_dev, DMA_CHANNEL);
	if (ret < 0) {
		printk("DMA start failed: %d\n", ret);
		return ret;
	}

	ret = k_sem_take(&dma_sem, K_SECONDS(1));
	if (ret < 0) {
		printk("DMA transfer timed out\n");
		dma_stop(dma_dev, DMA_CHANNEL);
		return ret;
	}
	if (dma_status < 0) {
		return dma_status;
	}

	/* Drop any line the CPU speculatively refetched during the transfer */
	sys_cache_data_invd_range(dst, len);
	return 0;
}

int main(void)
{
	const struct device *const dma_dev = DEVICE_DT_GET(DT_NODELABEL(dma0));

	if (!device_is_ready(dma_dev)) {
		printk("DMA device not ready\n");
		return -ENODEV;
	}

	for (int i = 0; i < TRANSFER_SIZE; i++) {
		src_buf[i] = (uint8_t)(i % 256);
	}
	memset(dst_buf, 0, sizeof(dst_buf));

	if (dma_copy(dst_buf, src_buf, TRANSFER_SIZE) != 0) {
		printk("DMA verify FAILED\n");
		return -EIO;
	}

	if (memcmp(src_buf, dst_buf, TRANSFER_SIZE) == 0) {
		printk("Cache-coherent DMA OK\n");
	} else {
		printk("DMA verify FAILED\n");
		return -EIO;
	}

	return 0;
}

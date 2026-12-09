#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/dma.h>
#include <string.h>

#define DMA_CHANNEL   0
#define TRANSFER_SIZE 64

uint8_t src_buf[TRANSFER_SIZE];
uint8_t dst_buf[TRANSFER_SIZE];
static K_SEM_DEFINE(dma_sem, 0, 1);

volatile int dma_error;

void dma_callback(const struct device *dev, void *user_data,
		  uint32_t channel, int status)
{
	if (status != 0) {
		dma_error = status;
		dma_stop(dev, channel);
	} else {
		k_sem_give(&dma_sem);
	}
}

int main(void)
{
	const struct device *const dma_dev = DEVICE_DT_GET(DT_NODELABEL(dma0));
	int ret;

	if (!device_is_ready(dma_dev)) {
		printk("DMA device not ready\n");
		return -ENODEV;
	}

	for (int i = 0; i < TRANSFER_SIZE; i++) {
		src_buf[i] = (uint8_t)(i % 256);
	}
	memset(dst_buf, 0, sizeof(dst_buf));

	struct dma_block_config block_cfg = {
		.source_address = (uint32_t)src_buf,
		.dest_address   = (uint32_t)dst_buf,
		.block_size     = TRANSFER_SIZE,
	};

	struct dma_config dma_cfg = {
		.channel_direction   = MEMORY_TO_MEMORY,
		.source_data_size    = 1,
		.dest_data_size      = 1,
		.source_burst_length = 1,
		.dest_burst_length   = 1,
		.dma_callback        = dma_callback,
		.block_count         = 1,
		.head_block          = &block_cfg,
	};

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

	/* On error the callback does not give the semaphore, so the wait times
	 * out: test the error flag first so the error is reported as such.
	 */
	if (dma_error != 0) {
		printk("DMA error: %d\n", dma_error);
		return dma_error;
	}

	if (ret < 0) {
		printk("DMA timed out\n");
		return ret;
	}

	if (memcmp(src_buf, dst_buf, TRANSFER_SIZE) == 0) {
		printk("DMA OK\n");
	} else {
		printk("DMA verify FAILED\n");
		return -EIO;
	}

	return 0;
}

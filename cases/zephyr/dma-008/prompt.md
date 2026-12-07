Write a Zephyr RTOS application that performs a DMA transfer with error detection in the completion callback.

Requirements:
1. Get the DMA controller device using DEVICE_DT_GET(DT_NODELABEL(dma0))
2. Verify the DMA device is initialized and available before use
3. Declare a global error flag named `dma_error` that can be safely shared between the DMA callback and main thread (0 = no error), and global 64-byte buffers named `src_buf` and `dst_buf`
4. Implement a DMA callback with signature: void dma_callback(const struct device *dev, void *user_data, uint32_t channel, int status)
5. In the callback:
   - Check the status parameter: if status != 0, store the status in `dma_error` and call dma_stop(dev, channel)
   - If status == 0, signal the completion semaphore
6. Configure DMA channel 0 for a 64-byte memory-to-memory transfer
7. Call dma_config() then dma_start(); wait with k_sem_take() timeout 1 second
8. After the wait, check the error flag: if non-zero, print "DMA error: %d" and return error
9. If no error, verify data with memcmp and print "DMA OK" or "DMA verify FAILED"

Give `dma_error`, `src_buf`, `dst_buf` and `dma_callback` external linkage (not `static`): the grader's tests read the buffers and the flag after main() returns, and call `dma_callback` directly with an error status. Use 1-byte data size and burst length, and channel 0.

Use the Zephyr DMA API: dma_config, dma_start, dma_stop.

Include proper headers: zephyr/kernel.h, zephyr/device.h, zephyr/drivers/dma.h, string.h.

Output ONLY the complete C source file.

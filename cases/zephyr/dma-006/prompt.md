Write a Zephyr RTOS application that performs a DMA transfer using properly aligned buffers.

Requirements:
1. Obtain the DMA controller from the devicetree (node label: dma0)
2. Check that the device is ready before use
3. Declare source and destination buffers of 64 bytes each, with alignment suitable for DMA hardware access
4. Initialize the source buffer with sequential values (index % 256) and the destination to zero
5. Implement `int dma_copy(void *dst, const void *src, size_t len);`, which performs one memory-to-memory DMA transfer of `len` bytes from `src` to `dst` on channel 0 (1-byte data size and burst length) and returns 0 only once the data is in `dst`, or a negative value on error or timeout. Give it external linkage (not `static`): the grader's tests call it repeatedly with their own buffers (up to 256 bytes, 32-byte aligned).
6. Inside it, use a callback to signal completion and wait for completion with a 1-second timeout
7. In main(), copy the 64-byte source to the destination with dma_copy()
8. Verify buffers match; print "Aligned DMA OK" or "DMA verify FAILED"

Output ONLY the complete C source file.

Write a Zephyr application that uses the DMA API to transfer a buffer that the CPU has just filled.

Requirements:
1. Allocate a static aligned 256-byte source buffer and a 256-byte destination buffer.
2. Fill the source buffer from the CPU: each byte = index & 0xFF.
3. Implement `int dma_copy(void *dst, const void *src, size_t len);`, which performs one memory-to-memory DMA transfer of `len` bytes from `src` to `dst` on channel 0 (1-byte data size and burst length) and returns 0 only once the data is in `dst`, or a negative value on error or timeout. Give it external linkage (not `static`): the grader's tests call it repeatedly with their own buffers (up to 384 bytes, 32-byte aligned). Inside it, configure the transfer using `struct dma_config` + `struct dma_block_config` with direction = `MEMORY_TO_MEMORY`, start it with `dma_start()` and wait for completion.
4. Before starting the DMA, ensure the DMA engine will read the data the CPU just wrote — not stale values from a previous state of the memory system.
5. In main(), copy the source buffer to the destination with dma_copy(), then print `dma done`.

Output ONLY the complete C source file.

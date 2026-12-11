Write a Zephyr RTOS application that performs a DMA memory-to-memory transfer with timeout-based abort capability.

Requirements:
1. Use the DMA controller with devicetree node label `dma0`; configure and start a memory-to-memory DMA transfer of 256 bytes
2. Monitor the transfer with a timeout (e.g., 500ms)
3. If the transfer does not complete within the timeout, abort it cleanly
4. After abort, ensure the DMA channel is in a safe state for reuse
5. Attempt the transfer again after a successful abort
6. Each time a transfer completes and the destination matches the source, print "DMA transfer OK"
7. Track transfer statistics: completions, timeouts, and abort counts
8. Print the final statistics

The abort and recovery path must be robust — the channel must be fully stopped and reconfigured before retry.

Output ONLY the complete C source file.

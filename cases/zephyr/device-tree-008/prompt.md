Write a Zephyr Device Tree overlay that gives usart1 DMA in both directions.

Requirements:
1. Route usart1 TX through DMAMUX channel 0 and RX through DMAMUX channel 1, using the DMAMUX request lines that belong to USART1 on this MCU.
2. Name the two DMA entries so that Zephyr's UART driver finds them.
3. Enable the DMA controller and the DMAMUX that serve these channels, and usart1 itself (status "okay").

Output ONLY the Device Tree overlay (.overlay file content).

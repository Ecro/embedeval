Write a Zephyr Device Tree overlay that clocks usart1 from the 16 MHz HSI oscillator, so its baud rate no longer depends on how the APB2 bus clock is configured.

Requirements:
1. Keep usart1's existing bus (register interface) clock and add HSI16 as its kernel clock source.
2. Make sure the HSI oscillator itself is enabled.
3. Enable usart1 (status "okay").

Output ONLY the Device Tree overlay (.overlay file content).

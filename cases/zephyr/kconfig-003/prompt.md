Write a Zephyr RTOS Kconfig fragment (.conf) that enables USB CDC ACM for serial console communication.

Requirements:
1. Enable the USB device stack
2. Enable the CDC ACM class driver for virtual serial port functionality
3. Enable UART line control support needed by CDC ACM
4. Do NOT enable any conflicting or mutually exclusive options

Every symbol you set must actually take effect in the build.

Output ONLY the Kconfig fragment as a plain text .conf file content.

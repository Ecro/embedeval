Write a Zephyr Device Tree overlay that moves uart0 to new pins: TX on P1.02 and RX on P1.01, with the internal pull-up enabled on RX.

Requirements:
1. Define the pin configuration in the pinctrl node and point uart0 at it.
2. uart0 must keep working with device power management, so give it both its active and its low-power (sleep) pin state; enable low-power mode for the pins in the sleep state.
3. Enable uart0 (status "okay").

Output ONLY the Device Tree overlay (.overlay file content).

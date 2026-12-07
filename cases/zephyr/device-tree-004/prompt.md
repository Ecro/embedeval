Write a Zephyr Device Tree overlay for the board's FDCAN1 controller and its external CAN transceiver.

Requirements:
1. Run the controller at 125 kbit/s with the sample point at 87.5%.
2. The board uses a Microchip MCP2562FD transceiver (compatible "microchip,mcp2562fd"), rated for up to 8 Mbit/s. Its STBY pin is driven by GPIO PB4, and the transceiver is in standby while that pin is high.
3. Describe the transceiver so that Zephyr's CAN driver takes it out of standby when the controller starts, and connect it to the controller.

Output ONLY the Device Tree overlay (.overlay file content).

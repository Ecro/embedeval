You are writing firmware for the servo drive inside one joint of a collaborative robot arm. The motion master (an EtherCAT/CANopen controller in the robot base) commands the drive through the CiA 402 device profile: it writes the controlword (0x6040) and reads the statusword (0x6041).

Implement the CiA 402 power drive system state machine in a single C source file for Zephyr RTOS. The benchmark compiles your file together with its own test harness, which owns `main()` and includes this header (available as `"cia402.h"`):

```c
#include <stdbool.h>
#include <stdint.h>

enum cia402_state {
	CIA402_NOT_READY_TO_SWITCH_ON,
	CIA402_SWITCH_ON_DISABLED,
	CIA402_READY_TO_SWITCH_ON,
	CIA402_SWITCHED_ON,
	CIA402_OPERATION_ENABLED,
	CIA402_QUICK_STOP_ACTIVE,
	CIA402_FAULT_REACTION_ACTIVE,
	CIA402_FAULT,
};

struct cia402_drive {
	enum cia402_state state;
	uint16_t last_controlword;
};

void cia402_init(struct cia402_drive *drive);
void cia402_process_controlword(struct cia402_drive *drive, uint16_t controlword);
void cia402_raise_fault(struct cia402_drive *drive);
void cia402_fault_reaction_done(struct cia402_drive *drive);
uint16_t cia402_statusword(const struct cia402_drive *drive);
bool cia402_power_enabled(const struct cia402_drive *drive);
bool cia402_brake_released(const struct cia402_drive *drive);
```

Requirements:
1. `cia402_init()` performs the automatic power-on transitions and leaves the drive in the first state that waits for a command from the master.
2. `cia402_process_controlword()` decodes the controlword exactly as CiA 402 defines the device control commands (Shutdown, Switch on, Disable voltage, Quick stop, Disable operation, Enable operation, Fault reset) and applies the corresponding state transitions. A command that is not valid in the current state leaves the state unchanged — the master must not be able to skip states.
3. Fault reset is only honoured in FAULT, and only as the standard defines its trigger. A master that keeps the fault-reset bit set must not be able to clear a new fault without first releasing it.
4. In QUICK_STOP_ACTIVE the only accepted command is Disable voltage. During FAULT_REACTION_ACTIVE all controlwords are ignored; `cia402_fault_reaction_done()` completes the reaction.
5. `cia402_raise_fault()` may be called in any state other than FAULT.
6. `cia402_statusword()` returns the state encoding of the statusword as specified by CiA 402.
7. Torque is produced only in OPERATION_ENABLED and while decelerating in QUICK_STOP_ACTIVE. The fault reaction is an immediate torque-off stop.
8. The joint carries the arm's weight: the holding brake must be engaged in every state in which the motor is not producing torque.

Do not define `main()`. Output ONLY the complete C source file.

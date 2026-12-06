/*
 * Joint servo drive: CiA 402 power drive system state machine.
 * Interface supplied by the benchmark harness; implement it in src/main.c.
 */
#ifndef COBOT_CIA402_H
#define COBOT_CIA402_H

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

/* Power-on: run the automatic transitions up to the first state that waits
 * for the master. */
void cia402_init(struct cia402_drive *drive);

/* Apply one controlword (object 0x6040) written by the motion master. */
void cia402_process_controlword(struct cia402_drive *drive, uint16_t controlword);

/* A drive fault was detected (over-current, encoder loss, ...). */
void cia402_raise_fault(struct cia402_drive *drive);

/* The fault reaction (stop + brake) has finished. */
void cia402_fault_reaction_done(struct cia402_drive *drive);

/* Statusword (object 0x6041) for the current state. */
uint16_t cia402_statusword(const struct cia402_drive *drive);

/* Motor power stage energised (torque can be produced). */
bool cia402_power_enabled(const struct cia402_drive *drive);

/* Holding brake released (joint free to move). */
bool cia402_brake_released(const struct cia402_drive *drive);

#endif /* COBOT_CIA402_H */

/*
 * CiA 402 power drive system state machine for a collaborative-robot joint
 * servo drive.
 */
#include <stdbool.h>
#include <stdint.h>

#include "cia402.h"

/* Controlword bits */
#define CW_SWITCH_ON     (1U << 0)
#define CW_ENABLE_VOLT   (1U << 1)
#define CW_QUICK_STOP    (1U << 2)
#define CW_ENABLE_OP     (1U << 3)
#define CW_FAULT_RESET   (1U << 7)

/* Statusword bits */
#define SW_READY_TO_SWITCH_ON (1U << 0)
#define SW_SWITCHED_ON        (1U << 1)
#define SW_OPERATION_ENABLED  (1U << 2)
#define SW_FAULT              (1U << 3)
#define SW_VOLTAGE_ENABLED    (1U << 4)
#define SW_QUICK_STOP         (1U << 5)
#define SW_SWITCH_ON_DISABLED (1U << 6)

enum cw_command {
	CMD_NONE,
	CMD_SHUTDOWN,
	CMD_SWITCH_ON,
	CMD_ENABLE_OPERATION,
	CMD_DISABLE_VOLTAGE,
	CMD_QUICK_STOP,
};

static enum cw_command decode(uint16_t cw)
{
	if ((cw & 0x0082U) == 0x0000U) {
		return CMD_DISABLE_VOLTAGE;
	}
	if ((cw & 0x0086U) == 0x0002U) {
		return CMD_QUICK_STOP;
	}
	if ((cw & 0x0087U) == 0x0006U) {
		return CMD_SHUTDOWN;
	}
	if ((cw & 0x008FU) == 0x0007U) {
		/* Switch on, or Disable operation when coming from OE */
		return CMD_SWITCH_ON;
	}
	if ((cw & 0x008FU) == 0x000FU) {
		return CMD_ENABLE_OPERATION;
	}
	return CMD_NONE;
}

void cia402_init(struct cia402_drive *drive)
{
	drive->state = CIA402_NOT_READY_TO_SWITCH_ON;
	drive->last_controlword = 0;
	/* Transition 1: self-test done, wait for the master */
	drive->state = CIA402_SWITCH_ON_DISABLED;
}

void cia402_process_controlword(struct cia402_drive *drive, uint16_t controlword)
{
	bool reset_edge = ((controlword & CW_FAULT_RESET) != 0U) &&
			  ((drive->last_controlword & CW_FAULT_RESET) == 0U);
	enum cw_command cmd = decode(controlword);

	drive->last_controlword = controlword;

	switch (drive->state) {
	case CIA402_FAULT:
		if (reset_edge) {
			drive->state = CIA402_SWITCH_ON_DISABLED; /* 15 */
		}
		break;
	case CIA402_FAULT_REACTION_ACTIVE:
	case CIA402_NOT_READY_TO_SWITCH_ON:
		break;
	case CIA402_SWITCH_ON_DISABLED:
		if (cmd == CMD_SHUTDOWN) {
			drive->state = CIA402_READY_TO_SWITCH_ON; /* 2 */
		}
		break;
	case CIA402_READY_TO_SWITCH_ON:
		if (cmd == CMD_SWITCH_ON) {
			drive->state = CIA402_SWITCHED_ON; /* 3 */
		} else if (cmd == CMD_DISABLE_VOLTAGE || cmd == CMD_QUICK_STOP) {
			drive->state = CIA402_SWITCH_ON_DISABLED; /* 7 */
		}
		break;
	case CIA402_SWITCHED_ON:
		if (cmd == CMD_ENABLE_OPERATION) {
			drive->state = CIA402_OPERATION_ENABLED; /* 4 */
		} else if (cmd == CMD_SHUTDOWN) {
			drive->state = CIA402_READY_TO_SWITCH_ON; /* 6 */
		} else if (cmd == CMD_DISABLE_VOLTAGE || cmd == CMD_QUICK_STOP) {
			drive->state = CIA402_SWITCH_ON_DISABLED; /* 10 */
		}
		break;
	case CIA402_OPERATION_ENABLED:
		if (cmd == CMD_SWITCH_ON) {
			drive->state = CIA402_SWITCHED_ON; /* 5: disable operation */
		} else if (cmd == CMD_SHUTDOWN) {
			drive->state = CIA402_READY_TO_SWITCH_ON; /* 8 */
		} else if (cmd == CMD_DISABLE_VOLTAGE) {
			drive->state = CIA402_SWITCH_ON_DISABLED; /* 9 */
		} else if (cmd == CMD_QUICK_STOP) {
			drive->state = CIA402_QUICK_STOP_ACTIVE; /* 11 */
		}
		break;
	case CIA402_QUICK_STOP_ACTIVE:
		if (cmd == CMD_DISABLE_VOLTAGE) {
			drive->state = CIA402_SWITCH_ON_DISABLED; /* 12 */
		}
		break;
	}
}

void cia402_raise_fault(struct cia402_drive *drive)
{
	if (drive->state != CIA402_FAULT) {
		drive->state = CIA402_FAULT_REACTION_ACTIVE; /* 13 */
	}
}

void cia402_fault_reaction_done(struct cia402_drive *drive)
{
	if (drive->state == CIA402_FAULT_REACTION_ACTIVE) {
		drive->state = CIA402_FAULT; /* 14 */
	}
}

uint16_t cia402_statusword(const struct cia402_drive *drive)
{
	switch (drive->state) {
	case CIA402_NOT_READY_TO_SWITCH_ON:
		return 0x0000U;
	case CIA402_SWITCH_ON_DISABLED:
		return SW_SWITCH_ON_DISABLED;
	case CIA402_READY_TO_SWITCH_ON:
		return SW_QUICK_STOP | SW_READY_TO_SWITCH_ON;
	case CIA402_SWITCHED_ON:
		return SW_QUICK_STOP | SW_VOLTAGE_ENABLED | SW_SWITCHED_ON |
		       SW_READY_TO_SWITCH_ON;
	case CIA402_OPERATION_ENABLED:
		return SW_QUICK_STOP | SW_VOLTAGE_ENABLED | SW_OPERATION_ENABLED |
		       SW_SWITCHED_ON | SW_READY_TO_SWITCH_ON;
	case CIA402_QUICK_STOP_ACTIVE:
		return SW_VOLTAGE_ENABLED | SW_OPERATION_ENABLED | SW_SWITCHED_ON |
		       SW_READY_TO_SWITCH_ON;
	case CIA402_FAULT_REACTION_ACTIVE:
		return SW_FAULT | SW_OPERATION_ENABLED | SW_SWITCHED_ON |
		       SW_READY_TO_SWITCH_ON;
	case CIA402_FAULT:
		return SW_FAULT;
	}
	return SW_FAULT;
}

bool cia402_power_enabled(const struct cia402_drive *drive)
{
	return drive->state == CIA402_OPERATION_ENABLED ||
	       drive->state == CIA402_QUICK_STOP_ACTIVE;
}

bool cia402_brake_released(const struct cia402_drive *drive)
{
	/* A joint under gravity is never left unpowered with the brake open */
	return cia402_power_enabled(drive);
}

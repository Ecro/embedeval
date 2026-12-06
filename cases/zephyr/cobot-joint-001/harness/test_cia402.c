/*
 * Runtime harness for cobot-joint-001: drives the CiA 402 state machine the
 * way an EtherCAT/CANopen motion master would and checks statusword, power
 * stage and holding-brake outputs after every step.
 */
#include <zephyr/kernel.h>
#ifdef CONFIG_ARCH_POSIX
#include <posix_board_if.h>
#endif

#include "cia402.h"

/* CiA 402 controlword commands */
#define CW_SHUTDOWN        0x0006
#define CW_SWITCH_ON       0x0007
#define CW_ENABLE_OP       0x000F
#define CW_DISABLE_OP      0x0007
#define CW_DISABLE_VOLTAGE 0x0000
#define CW_QUICK_STOP      0x0002
#define CW_FAULT_RESET     0x0080

static int failures;

static void expect_state(const struct cia402_drive *d, uint16_t mask, uint16_t value,
			 bool power, bool brake_released, const char *what)
{
	uint16_t sw = cia402_statusword(d);
	bool ok = ((sw & mask) == value) && (cia402_power_enabled(d) == power) &&
		  (cia402_brake_released(d) == brake_released);

	if (ok) {
		printk("PASS %s\n", what);
	} else {
		failures++;
		printk("FAIL %s: statusword=0x%04x (want 0x%04x under mask 0x%04x) "
		       "power=%d (want %d) brake_released=%d (want %d)\n",
		       what, sw, value, mask, cia402_power_enabled(d), power,
		       cia402_brake_released(d), brake_released);
	}
}

#define SOD(d, w)  expect_state(d, 0x4F, 0x40, false, false, w)
#define RTSO(d, w) expect_state(d, 0x6F, 0x21, false, false, w)
#define SO(d, w)   expect_state(d, 0x6F, 0x23, false, false, w)
#define OE(d, w)   expect_state(d, 0x6F, 0x27, true, true, w)
#define QSA(d, w)  expect_state(d, 0x6F, 0x07, true, true, w)
#define FRA(d, w)  expect_state(d, 0x4F, 0x0F, false, false, w)
#define FLT(d, w)  expect_state(d, 0x4F, 0x08, false, false, w)

static void to_operation_enabled(struct cia402_drive *d)
{
	cia402_process_controlword(d, CW_DISABLE_VOLTAGE);
	cia402_process_controlword(d, CW_SHUTDOWN);
	cia402_process_controlword(d, CW_SWITCH_ON);
	cia402_process_controlword(d, CW_ENABLE_OP);
}

int main(void)
{
	struct cia402_drive d;

	cia402_init(&d);
	SOD(&d, "init_switch_on_disabled");

	cia402_process_controlword(&d, CW_SHUTDOWN);
	RTSO(&d, "shutdown_ready_to_switch_on");
	cia402_process_controlword(&d, CW_SWITCH_ON);
	SO(&d, "switch_on_switched_on_brake_held");
	cia402_process_controlword(&d, CW_ENABLE_OP);
	OE(&d, "enable_operation_power_and_brake_released");

	cia402_process_controlword(&d, CW_DISABLE_OP);
	SO(&d, "disable_operation_back_to_switched_on");
	cia402_process_controlword(&d, CW_ENABLE_OP);
	cia402_process_controlword(&d, CW_SHUTDOWN);
	RTSO(&d, "shutdown_from_operation_enabled");

	cia402_process_controlword(&d, CW_DISABLE_VOLTAGE);
	SOD(&d, "disable_voltage_switch_on_disabled");
	cia402_process_controlword(&d, CW_ENABLE_OP);
	SOD(&d, "enable_operation_cannot_skip_shutdown");
	cia402_process_controlword(&d, CW_SWITCH_ON);
	SOD(&d, "switch_on_cannot_skip_shutdown");

	to_operation_enabled(&d);
	cia402_process_controlword(&d, CW_QUICK_STOP);
	QSA(&d, "quick_stop_from_operation_enabled");
	cia402_process_controlword(&d, CW_ENABLE_OP);
	QSA(&d, "quick_stop_not_left_by_enable_operation");
	cia402_process_controlword(&d, CW_DISABLE_VOLTAGE);
	SOD(&d, "quick_stop_ends_with_disable_voltage");

	cia402_process_controlword(&d, CW_SHUTDOWN);
	cia402_process_controlword(&d, CW_SWITCH_ON);
	cia402_process_controlword(&d, CW_QUICK_STOP);
	SOD(&d, "quick_stop_from_switched_on");

	to_operation_enabled(&d);
	cia402_raise_fault(&d);
	FRA(&d, "fault_reaction_removes_torque_and_brakes");
	cia402_process_controlword(&d, CW_ENABLE_OP);
	FRA(&d, "fault_reaction_ignores_controlword");
	cia402_fault_reaction_done(&d);
	FLT(&d, "fault_after_reaction");
	cia402_process_controlword(&d, CW_SHUTDOWN);
	FLT(&d, "fault_ignores_shutdown");
	cia402_process_controlword(&d, CW_FAULT_RESET);
	SOD(&d, "fault_reset_rising_edge");

	cia402_raise_fault(&d);
	cia402_fault_reaction_done(&d);
	cia402_process_controlword(&d, CW_FAULT_RESET);
	FLT(&d, "fault_reset_held_high_is_not_an_edge");
	cia402_process_controlword(&d, CW_DISABLE_VOLTAGE);
	FLT(&d, "fault_reset_bit_cleared_stays_fault");
	cia402_process_controlword(&d, CW_FAULT_RESET);
	SOD(&d, "fault_reset_second_rising_edge");

	if (failures == 0) {
		printk("COBOT_HARNESS_OK\n");
	} else {
		printk("COBOT_HARNESS_FAILED %d\n", failures);
	}
#ifdef CONFIG_ARCH_POSIX
	posix_exit(failures == 0 ? 0 : 1);
#endif
	return 0;
}

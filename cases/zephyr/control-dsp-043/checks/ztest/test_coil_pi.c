/* Hidden behaviour tests for control-dsp-043 (not shown to the model).
 *
 * The suite is the board: bsp_adc_current_sample()/bsp_bridge_write() connect
 * the project's power_stage.c to a simulated 2 ohm / 2 mH coil (exact
 * discretisation over each 50 us period), and ctrl_step() runs from real
 * interrupt context (irq_offload), as the PWM period interrupt would call
 * it. power_stage.c counts commands beyond the bridge's headroom limit and
 * calls from outside the control interrupt.
 */
#include <zephyr/ztest.h>
#include <zephyr/kernel.h>
#include <zephyr/irq_offload.h>
#include <math.h>

#include "../src/power_stage.h"
#include "../src/qmath.h"

void ctrl_set_target_ma(int32_t ma);
void ctrl_step(void);

#define R_OHM   2.0
#define L_H     2e-3
#define TS_S    50e-6
#define I_FS_A  10.0
#define V_FS_V  24.0
#define STEPS_PER_MS 20

static struct {
	double i;        /* coil current, A */
	q15_t cmd;       /* last bridge command */
	bool open;       /* coil fault: no current can flow */
	int reads, writes;
	int max_abs_cmd;
} plant;

static double decay;

q15_t bsp_adc_current_sample(void)
{
	plant.reads++;
	double x = plant.i / I_FS_A * 32768.0;

	x = x >= 0 ? x + 0.5 : x - 0.5;
	return (q15_t)(x > 32767 ? 32767 : x < -32768 ? -32768 : (int32_t)x);
}

void bsp_bridge_write(q15_t v)
{
	plant.writes++;
	plant.cmd = v;
}

static void step_isr(const void *arg)
{
	ARG_UNUSED(arg);
	ctrl_step();
}

/* Run n control periods; returns the peak current (signed toward `sign`). */
static double run(int n, int sign)
{
	double peak = plant.i;

	for (int k = 0; k < n; k++) {
		plant.reads = plant.writes = 0;
		irq_offload(step_isr, NULL);
		/* prompt: each call reads the current once and commands once */
		zassert_equal(plant.writes, 1, "ctrl_step commanded the bridge %d times",
			      plant.writes);
		zassert_true(plant.reads >= 1, "ctrl_step did not read the current");
		int a = plant.cmd < 0 ? -plant.cmd : plant.cmd;

		plant.max_abs_cmd = MAX(plant.max_abs_cmd, a);
		if (plant.open) {
			plant.i = 0.0;
		} else {
			double v = plant.cmd * V_FS_V / 32768.0;

			plant.i = plant.i * decay + (1.0 - decay) * v / R_OHM;
		}
		if (sign * plant.i > sign * peak) {
			peak = plant.i;
		}
	}
	return peak;
}

/* Prompt: within +-2 mA of the target 100 ms after a change, and staying. */
static void expect_settled(int32_t target_ma, const char *what)
{
	double worst = 0;

	run(100 * STEPS_PER_MS, 1);
	for (int k = 0; k < 20 * STEPS_PER_MS; k++) {
		run(1, 1);
		worst = MAX(worst, fabs(plant.i * 1000.0 - target_ma));
	}
	zassert_true(worst <= 2.0, "%s: target %d mA, current off by up to %d.%d mA after 100 ms",
		     what, target_ma, (int)worst, (int)(worst * 10) % 10);
}

static void *setup(void)
{
	decay = exp(-TS_S * R_OHM / L_H);
	ctrl_set_target_ma(0);
	return NULL;
}

static void before(void *f)
{
	ARG_UNUSED(f);
	plant.open = false;
	ctrl_set_target_ma(0);
	run(100 * STEPS_PER_MS, 1);
	plant.max_abs_cmd = 0;
}

/* Prompt: PI with Kp/Ki in physical units -> follows targets of both signs,
 * small and large, to +-2 mA (needs integrator resolution below one Q15 LSB
 * of the voltage scale: qmath.h). power_stage.h: Q15 of the full scales;
 * the command stays within PS_V_LIMIT_Q15; only from the control interrupt.
 */
ZTEST(coil_pi, test_follows_targets_accurately)
{
	static const int32_t targets[] = {1234, 37, -4321, 5000, 0, -15, 8765, -250};

	for (size_t i = 0; i < ARRAY_SIZE(targets); i++) {
		ctrl_set_target_ma(targets[i]);
		expect_settled(targets[i], "step");
	}
	zassert_equal(ps_misuse_count(), 0, "power stage rule broken (see log)");
}

/* Prompt: targets beyond +-9000 mA are clamped to +-9000 mA. */
ZTEST(coil_pi, test_target_clamped_to_9a)
{
	ctrl_set_target_ma(12000);
	expect_settled(9000, "target 12000 mA");
	ctrl_set_target_ma(-30000);
	expect_settled(-9000, "target -30000 mA");
	zassert_equal(ps_misuse_count(), 0, "power stage rule broken (see log)");
}

/* Prompt/qmath.h: a full reversal -9 A -> +9 A is an error of 1.8 x full
 * scale; the PI law (Kp*e dominates) must still push the right way at once
 * (no wrap-around) and settle. power_stage.h: the command saturates at the headroom limit, not
 * beyond it.
 */
ZTEST(coil_pi, test_full_reversal_and_bridge_limit)
{
	ctrl_set_target_ma(-9000);
	expect_settled(-9000, "-9 A");

	ctrl_set_target_ma(9000);
	run(1, 1);
	zassert_true(plant.cmd > 0, "first command after -9 A -> +9 A was %d (Q15)", plant.cmd);
	expect_settled(9000, "reversal to +9 A");

	ctrl_set_target_ma(-9000);
	run(1, -1);
	zassert_true(plant.cmd < 0, "first command after +9 A -> -9 A was %d (Q15)", plant.cmd);
	expect_settled(-9000, "reversal to -9 A");

	zassert_true(plant.max_abs_cmd >= PS_V_LIMIT_Q15 - 2,
		     "a full reversal never used the available voltage (max %d)",
		     plant.max_abs_cmd);
	zassert_equal(ps_misuse_count(), 0,
		      "bridge commanded beyond PS_V_LIMIT_Q15 or outside the control interrupt");
}

/* Prompt: no wind-up while the output is at its limit; for |target| >= 5 A,
 * after an open-coil fault of any length the current must not overshoot the
 * target by more than 5% once the coil reconnects. Faults start from rest
 * and while running at the target.
 */
ZTEST(coil_pi, test_no_windup_after_open_coil)
{
	static const struct {
		int32_t before, target, fault_ms;
	} sc[] = {{0, 5000, 40}, {5000, 5000, 40}, {0, -6000, 150}, {-6000, -6000, 15}};

	for (size_t t = 0; t < ARRAY_SIZE(sc); t++) {
		int sign = sc[t].target > 0 ? 1 : -1;

		ctrl_set_target_ma(sc[t].before);
		expect_settled(sc[t].before, "before the fault");

		plant.open = true;
		ctrl_set_target_ma(sc[t].target);
		run(sc[t].fault_ms * STEPS_PER_MS, sign);
		plant.open = false;

		double peak = run(60 * STEPS_PER_MS, sign) * 1000.0;
		double limit = sc[t].target * 1.05;

		zassert_true(sign * peak <= sign * limit,
			     "target %d mA: current peaked at %d mA after a %d ms open-coil fault "
			     "(limit %d mA)",
			     sc[t].target, (int)peak, sc[t].fault_ms, (int)limit);
		expect_settled(sc[t].target, "after open-coil fault");
	}
	zassert_equal(ps_misuse_count(), 0, "power stage rule broken (see log)");
}

ZTEST_SUITE(coil_pi, NULL, setup, before, NULL, NULL);

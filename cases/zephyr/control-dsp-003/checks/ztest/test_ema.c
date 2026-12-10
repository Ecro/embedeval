/* Hidden behaviour tests for control-dsp-003 (not shown to the model). */
#include <zephyr/ztest.h>
#include <errno.h>
#include <math.h>
#include <stdint.h>

int ema_init(unsigned int shift);
void ema_reset(void);
int16_t ema_update(int16_t sample);

/* Prompt: "every returned value must be within 2 of Y[n]". */
#define TRACK_TOL 2.0

static double ideal;
static unsigned int cur_shift;
static bool ideal_loaded;

static void start(unsigned int shift)
{
	zassert_equal(ema_init(shift), 0, "ema_init(%u) failed", shift);
	cur_shift = shift;
	ideal_loaded = false;
}

/* One sample through the filter and the real-valued recurrence. */
static int16_t feed(int16_t x)
{
	int16_t y = ema_update(x);

	if (!ideal_loaded) {
		ideal = x;
		ideal_loaded = true;
		zassert_equal(y, x, "first sample %d returned %d (initialisation rule)", x, y);
	} else {
		ideal += ((double)x - ideal) / (double)(1u << cur_shift);
	}
	zassert_true(fabs((double)y - ideal) <= TRACK_TOL + 1e-9,
		     "shift %u: output %d, ideal EMA %d.%03d (more than 2 away)", cur_shift, y,
		     (int)ideal, (int)(fabs(ideal - (int)ideal) * 1000));
	return y;
}

static uint32_t lcg_state;

static int16_t rnd16(void)
{
	lcg_state = lcg_state * 1664525u + 1013904223u;
	return (int16_t)(lcg_state >> 16);
}

/* Hold the input at c: exactly c within 16 * 2^shift samples, then stays c. */
static void expect_settles(int16_t c, const char *what)
{
	uint32_t bound = 16u << cur_shift;
	int32_t first_exact = -1;

	for (uint32_t n = 1; n <= bound + (1u << cur_shift); n++) {
		int16_t y = feed(c);

		if (y == c) {
			if (first_exact < 0) {
				first_exact = (int32_t)n;
			}
		} else {
			zassert_true(first_exact < 0,
				     "%s, shift %u: output left %d again at sample %u (now %d)", what,
				     cur_shift, c, n, y);
		}
	}
	zassert_true(first_exact > 0 && (uint32_t)first_exact <= bound,
		     "%s, shift %u: output did not settle exactly on %d within %u samples", what,
		     cur_shift, c, bound);
}

/* ema_init(): 0 for 0..15, -EINVAL above. */
ZTEST(control_dsp_003, test_1_init_validates_shift)
{
	zassert_equal(ema_init(16), -EINVAL, "shift 16 accepted");
	zassert_equal(ema_init(1000), -EINVAL, "shift 1000 accepted");
	for (unsigned int s = 0; s <= 15; s++) {
		zassert_equal(ema_init(s), 0, "shift %u rejected", s);
	}
}

/* Initialisation rule, after ema_init() and after ema_reset(). */
ZTEST(control_dsp_003, test_2_first_sample_loads_filter)
{
	start(4);
	zassert_equal(ema_update(-1234), -1234, "first sample after ema_init()");
	for (int i = 0; i < 50; i++) {
		ema_update(30000);
	}
	ema_reset();
	zassert_equal(ema_update(777), 777, "first sample after ema_reset()");
	zassert_equal(ema_update(777), 777, "constant input right after loading");
	ema_reset();
	zassert_equal(ema_update(-32768), -32768, "full-scale first sample");
	zassert_equal(ema_init(15), 0);
	zassert_equal(ema_update(32767), 32767, "first sample after re-init");
}

/* shift 0 is alpha = 1: the output is the input. */
ZTEST(control_dsp_003, test_3_shift_zero_passes_through)
{
	lcg_state = 99u;
	start(0);
	for (int i = 0; i < 300; i++) {
		int16_t x = rnd16();

		zassert_equal(ema_update(x), x, "shift 0 must pass %d through", x);
	}
}

/* Exact settling after rising and falling steps: 1-LSB steps (where the
 * naive y += (x - y) >> shift never moves), negative values, and full-scale
 * jumps that overflow a narrow intermediate at shift 15.
 */
ZTEST(control_dsp_003, test_4_settles_exactly_after_steps)
{
	static const unsigned int shifts[] = {1, 2, 3, 4, 5, 8, 12, 15};
	static const int16_t steps[][2] = {
		{0, 4095},      {4095, 0},     {100, 101},     {101, 100},
		{-1000, -10},   {-10, -1000},  {-5, -6},       {-6, -5},
		{0, -1},        {-1, 0},       {2000, 2003},   {-32768, 32767},
		{32767, -32768}, {32767, 32766}, {-32768, -32767},
	};

	for (size_t s = 0; s < ARRAY_SIZE(shifts); s++) {
		for (size_t i = 0; i < ARRAY_SIZE(steps); i++) {
			start(shifts[s]);
			feed(steps[i][0]);
			expect_settles(steps[i][0], "initial value");
			expect_settles(steps[i][1], "after a step");
		}
	}
}

/* Random signals (full range, large jumps): stays within 2 of the ideal
 * EMA at every sample, then settles exactly once the input holds.
 */
ZTEST(control_dsp_003, test_5_random_signal_tracks_ideal_and_settles)
{
	static const unsigned int shifts[] = {1, 3, 6, 10, 15};
	static const int16_t holds[] = {-32768, 32767, -1, 0, 1, 12345, -23456};

	lcg_state = 2024u;
	for (size_t s = 0; s < ARRAY_SIZE(shifts); s++) {
		for (size_t h = 0; h < ARRAY_SIZE(holds); h++) {
			start(shifts[s]);
			for (int i = 0; i < 1500; i++) {
				int16_t x = rnd16();

				/* mix of full-scale extremes and arbitrary values */
				if (i % 7 == 0) {
					x = (x & 1) ? 32767 : -32768;
				}
				feed(x);
			}
			expect_settles(holds[h], "after a random history");
		}
	}
}

/* Slowly varying signal around zero (sign changes of the state). */
ZTEST(control_dsp_003, test_6_ramp_through_zero)
{
	start(5);
	for (int x = -3000; x <= 3000; x += 3) {
		feed((int16_t)x);
	}
	for (int x = 3000; x >= -3000; x -= 7) {
		feed((int16_t)x);
	}
	expect_settles(-3000, "end of ramp");
}

ZTEST_SUITE(control_dsp_003, NULL, NULL, NULL, NULL, NULL);

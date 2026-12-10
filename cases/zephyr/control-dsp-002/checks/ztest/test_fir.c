/* Hidden behaviour tests for control-dsp-002 (not shown to the model).
 *
 * Every output is compared with an exact integer model of the prompt's
 * definition: y[n] = sat16(floor((sum h[k]*x[n-k] + 2^14) / 2^15)).
 */
#include <zephyr/ztest.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define FIR_MAX_TAPS 64

int fir_init(const int16_t *coeffs, size_t num_taps);
void fir_reset(void);
int16_t fir_process(int16_t sample);

/* ---- exact model ---- */
static int16_t m_h[FIR_MAX_TAPS];
static int16_t m_x[FIR_MAX_TAPS]; /* m_x[0] newest */
static size_t m_n;

static void model_init(const int16_t *h, size_t n)
{
	memcpy(m_h, h, n * sizeof(h[0]));
	memset(m_x, 0, sizeof(m_x));
	m_n = n;
}

static void model_reset(void)
{
	memset(m_x, 0, sizeof(m_x));
}

static int64_t floor_div_32768(int64_t v)
{
	int64_t q = v / 32768;

	if (v % 32768 != 0 && v < 0) {
		q--;
	}
	return q;
}

static int16_t model_process(int16_t x)
{
	int64_t acc = 0;
	int64_t r;

	memmove(&m_x[1], &m_x[0], (FIR_MAX_TAPS - 1) * sizeof(m_x[0]));
	m_x[0] = x;
	for (size_t k = 0; k < m_n; k++) {
		acc += (int64_t)m_h[k] * m_x[k];
	}
	r = floor_div_32768(acc + 16384);
	if (r > 32767) {
		r = 32767;
	}
	if (r < -32768) {
		r = -32768;
	}
	return (int16_t)r;
}

static uint32_t lcg_state;

static int16_t rnd16(void)
{
	lcg_state = lcg_state * 1664525u + 1013904223u;
	return (int16_t)(lcg_state >> 16);
}

/* Feed n samples from gen and compare every output with the model. */
static void run_and_compare(const char *what, const int16_t *in, size_t n)
{
	for (size_t i = 0; i < n; i++) {
		int16_t want = model_process(in[i]);
		int16_t got = fir_process(in[i]);

		zassert_equal(got, want, "%s: sample %u (x=%d): got %d, want %d", what,
			      (unsigned int)i, in[i], got, want);
	}
}

static void setup_filter(const int16_t *h, size_t n)
{
	zassert_equal(fir_init(h, n), 0, "fir_init(%u taps) failed", (unsigned int)n);
	model_init(h, n);
}

/* fir_init() argument checks: -EINVAL for NULL, 0 taps, > FIR_MAX_TAPS. */
ZTEST(control_dsp_002, test_1_init_validates_arguments)
{
	static const int16_t h[FIR_MAX_TAPS + 1] = {1000};

	zassert_equal(fir_init(NULL, 4), -EINVAL, "NULL coefficients accepted");
	zassert_equal(fir_init(h, 0), -EINVAL, "0 taps accepted");
	zassert_equal(fir_init(h, FIR_MAX_TAPS + 1), -EINVAL, "%d taps accepted",
		      FIR_MAX_TAPS + 1);
	zassert_equal(fir_init(h, FIR_MAX_TAPS), 0, "FIR_MAX_TAPS taps rejected");
	zassert_equal(fir_init(h, 1), 0, "1 tap rejected");
}

/* An impulse of -1.0 (-32768) returns -h[k], newest-sample tap first,
 * then zeros: h[0] multiplies the newest sample.
 */
ZTEST(control_dsp_002, test_2_impulse_response_is_coefficients)
{
	static const int16_t h[] = {1200, -3400, 16384, 32767, -32767, 5, -1, 0, 77};

	setup_filter(h, ARRAY_SIZE(h));
	for (size_t i = 0; i < ARRAY_SIZE(h) + 5; i++) {
		int16_t got = fir_process(i == 0 ? -32768 : 0);
		int16_t want = i < ARRAY_SIZE(h) ? (int16_t)-h[i] : 0;

		zassert_equal(got, want, "impulse response y[%u] = %d, want %d",
			      (unsigned int)i, got, want);
	}
}

/* A 0.25 step: y[n] = round(0.25 * sum h[0..n]) with the stated rounding,
 * which matters for the negative partial sums.
 */
ZTEST(control_dsp_002, test_3_step_response)
{
	static const int16_t h[] = {-3, 5, -7, 1001, -20003, 9, 3};
	int16_t in[20];

	for (size_t i = 0; i < ARRAY_SIZE(in); i++) {
		in[i] = 8192;
	}
	setup_filter(h, ARRAY_SIZE(h));
	run_and_compare("step 0.25", in, ARRAY_SIZE(in));
}

/* Rounding rule: floor(v + 1/2), ties toward +infinity, also for negatives. */
ZTEST(control_dsp_002, test_4_rounding_half_up)
{
	static const int16_t half[] = {16384}; /* 0.5 */
	static const struct {
		int16_t x;
		int16_t y;
	} cases[] = {
		{1, 1},   /* 0.5 -> 1 */
		{-1, 0},  /* -0.5 -> 0 */
		{3, 2},   /* 1.5 -> 2 */
		{-3, -1}, /* -1.5 -> -1 */
		{2, 1},
		{-2, -1},
		{-5, -2}, /* -2.5 -> -2 */
	};

	zassert_equal(fir_init(half, 1), 0);
	for (size_t i = 0; i < ARRAY_SIZE(cases); i++) {
		int16_t got = fir_process(cases[i].x);

		zassert_equal(got, cases[i].y, "0.5 * %d gave %d, want %d", cases[i].x, got,
			      cases[i].y);
	}

	/* 0.25-weighted negative values: -0.75 -> -1, -0.25 -> 0, 0.75 -> 1 */
	static const int16_t quarter[] = {8192};

	zassert_equal(fir_init(quarter, 1), 0);
	zassert_equal(fir_process(-3), -1, "0.25 * -3 = -0.75 must round to -1");
	zassert_equal(fir_process(-1), 0, "0.25 * -1 = -0.25 must round to 0");
	zassert_equal(fir_process(3), 1, "0.25 * 3 = 0.75 must round to 1");
}

/* Saturation instead of wraparound: coefficient sum > 1, the -1 * -1
 * corner, and 64 full-scale taps (overflows any 32-bit accumulator).
 */
ZTEST(control_dsp_002, test_5_saturation_at_full_scale)
{
	static const int16_t big[] = {20000, 20000, 20000};
	static const int16_t minus_one[] = {-32768};
	static int16_t full[FIR_MAX_TAPS];
	int16_t in[3 * FIR_MAX_TAPS];

	setup_filter(big, ARRAY_SIZE(big));
	for (int i = 0; i < 3; i++) {
		fir_process(32767);
	}
	zassert_equal(fir_process(32767), 32767, "positive overflow must saturate to 32767");
	for (int i = 0; i < 3; i++) {
		fir_process(-32768);
	}
	zassert_equal(fir_process(-32768), -32768, "negative overflow must saturate to -32768");

	zassert_equal(fir_init(minus_one, 1), 0);
	zassert_equal(fir_process(-32768), 32767, "-1.0 * -1.0 must saturate to 32767");
	zassert_equal(fir_process(32767), -32767,
		      "-1.0 * 32767 must give -32767");

	for (int i = 0; i < FIR_MAX_TAPS; i++) {
		full[i] = (i % 2) ? 32767 : -32768;
	}
	for (size_t i = 0; i < ARRAY_SIZE(in); i++) {
		/* full-scale square wave in phase with the coefficients, then constants */
		in[i] = (i < 2 * FIR_MAX_TAPS) ? ((i % 2) ? -32768 : 32767)
					       : ((i % 3) ? 32767 : -32768);
	}
	setup_filter(full, FIR_MAX_TAPS);
	run_and_compare("64 full-scale taps", in, ARRAY_SIZE(in));

	for (int i = 0; i < FIR_MAX_TAPS; i++) {
		full[i] = 32767;
	}
	setup_filter(full, FIR_MAX_TAPS);
	for (size_t i = 0; i < ARRAY_SIZE(in); i++) {
		in[i] = (i < 100) ? 32767 : -32768;
	}
	run_and_compare("64 taps of 32767", in, ARRAY_SIZE(in));
}

/* Long pseudo-random runs (many more samples than taps) with negative and
 * full-scale values, for several tap counts: exercises the circular delay
 * line across many wraparounds.
 */
ZTEST(control_dsp_002, test_6_random_signals_many_tap_counts)
{
	static const size_t counts[] = {1, 2, 3, 7, 16, 31, 63, 64};
	static int16_t h[FIR_MAX_TAPS];
	static int16_t in[700];

	lcg_state = 12345u;
	for (size_t c = 0; c < ARRAY_SIZE(counts); c++) {
		size_t n = counts[c];

		for (size_t k = 0; k < n; k++) {
			/* small taps keep most outputs unsaturated; a few large ones */
			h[k] = (k % 5 == 0) ? rnd16() : (int16_t)(rnd16() / 16);
		}
		for (size_t i = 0; i < ARRAY_SIZE(in); i++) {
			in[i] = (i % 97 == 0) ? -32768 : rnd16();
		}
		setup_filter(h, n);
		run_and_compare("random", in, ARRAY_SIZE(in));
	}
}

/* fir_reset() clears the delay line and keeps the coefficients;
 * fir_init() clears the delay line and copies the coefficients.
 */
ZTEST(control_dsp_002, test_7_reset_and_coefficient_copy)
{
	int16_t h[5] = {3000, -2000, 1000, 500, -250};
	int16_t in[40];

	lcg_state = 777u;
	for (size_t i = 0; i < ARRAY_SIZE(in); i++) {
		in[i] = rnd16();
	}
	setup_filter(h, ARRAY_SIZE(h));
	/* the caller reuses its array: the filter must have its own copy */
	h[0] = 0;
	h[1] = 0;
	h[2] = 0;
	h[3] = 0;
	h[4] = 0;
	run_and_compare("after caller changed its array", in, ARRAY_SIZE(in));

	fir_reset();
	model_reset();
	run_and_compare("after fir_reset", in, ARRAY_SIZE(in));

	static const int16_t h2[3] = {10000, 10000, 10000};

	setup_filter(h2, ARRAY_SIZE(h2));
	run_and_compare("after re-init with fewer taps", in, ARRAY_SIZE(in));
}

ZTEST_SUITE(control_dsp_002, NULL, NULL, NULL, NULL, NULL);

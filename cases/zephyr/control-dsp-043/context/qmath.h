/*
 * qmath.h - the project's fixed-point library.
 *
 * The control MCU has no FPU: all control arithmetic is fixed point and goes
 * through these helpers.
 *
 * FORMATS
 *   q15_t  int16_t, Q1.15   value = raw / 2^15, range [-1, 1 - 2^-15]
 *   q31_t  int32_t, Q1.31   value = raw / 2^31, range [-1, 1 - 2^-31]
 *   Use Q31 where Q15 resolution is not enough (integrators, filters with
 *   small coefficients): a Q15 accumulator stops moving once the increment
 *   rounds to zero.
 *
 * SIGNALS
 *   Physical signals cross module boundaries as Q15 fractions of their full
 *   scale (the full scales are defined by the module that owns the signal,
 *   e.g. power_stage.h). Convert to and from engineering units at the edges
 *   only.
 *
 * GAINS >= 1
 *   Q15 cannot hold 1.0 or more. A gain g >= 1 is stored as a Q15 mantissa m
 *   and a left shift s with g = m * 2^s (e.g. 2.5 = Q15(0.625) << 2), and
 *   applied with q15_mul_shl()/q31_mul_q15_shl().
 *
 * BEHAVIOUR
 *   Every function saturates to the range of its result type instead of
 *   wrapping, and products are rounded to nearest. Plain C operators on q
 *   types wrap silently; do not use them for arithmetic that can overflow.
 */
#ifndef QMATH_H
#define QMATH_H

#include <stdint.h>

typedef int16_t q15_t;
typedef int32_t q31_t;

#define Q15_MAX ((q15_t)0x7FFF)
#define Q15_MIN ((q15_t)-0x8000)
#define Q31_MAX ((q31_t)0x7FFFFFFF)
#define Q31_MIN ((q31_t)(-0x7FFFFFFF - 1))

/* Compile-time constant: Q15(0.5) == 16384. Saturates outside [-1, 1). */
#define Q15(x)                                                                             \
	((q15_t)((x) >= 1.0 ? 32767 : (x) <= -1.0 ? -32768                                  \
				: (int32_t)((x) * 32768.0 + ((x) >= 0 ? 0.5 : -0.5))))

q15_t q15_sat(int32_t x);
q15_t q15_add(q15_t a, q15_t b);
q15_t q15_sub(q15_t a, q15_t b);
q15_t q15_mul(q15_t a, q15_t b);
q15_t q15_mul_shl(q15_t a, q15_t m, unsigned int s); /* a * m * 2^s */

q31_t q31_sat(int64_t x);
q31_t q31_add(q31_t a, q31_t b);
q31_t q31_sub(q31_t a, q31_t b);
q31_t q31_mul_q15(q31_t a, q15_t b);                       /* Q31 * Q15 -> Q31 */
q31_t q31_mul_q15_shl(q31_t a, q15_t m, unsigned int s);   /* a * m * 2^s */
q31_t q31_from_q15(q15_t a);
q15_t q15_from_q31(q31_t a);                               /* rounded */
q31_t q31_clamp(q31_t x, q31_t lo, q31_t hi);

#endif /* QMATH_H */

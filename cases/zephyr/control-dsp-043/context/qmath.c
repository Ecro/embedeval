/* qmath.c - saturating, rounding fixed-point helpers. See qmath.h. */
#include "qmath.h"

q15_t q15_sat(int32_t x)
{
	return x > Q15_MAX ? Q15_MAX : x < Q15_MIN ? Q15_MIN : (q15_t)x;
}

q15_t q15_add(q15_t a, q15_t b)
{
	return q15_sat((int32_t)a + b);
}

q15_t q15_sub(q15_t a, q15_t b)
{
	return q15_sat((int32_t)a - b);
}

q15_t q15_mul(q15_t a, q15_t b)
{
	return q15_sat(((int32_t)a * b + (1 << 14)) >> 15);
}

q15_t q15_mul_shl(q15_t a, q15_t m, unsigned int s)
{
	int64_t p = (int64_t)a * m; /* Q30 */

	return q15_sat((int32_t)((p + (1LL << (14 - s))) >> (15 - s)));
}

q31_t q31_sat(int64_t x)
{
	return x > Q31_MAX ? Q31_MAX : x < Q31_MIN ? Q31_MIN : (q31_t)x;
}

q31_t q31_add(q31_t a, q31_t b)
{
	return q31_sat((int64_t)a + b);
}

q31_t q31_sub(q31_t a, q31_t b)
{
	return q31_sat((int64_t)a - b);
}

q31_t q31_mul_q15(q31_t a, q15_t b)
{
	return q31_sat(((int64_t)a * b + (1 << 14)) >> 15);
}

q31_t q31_mul_q15_shl(q31_t a, q15_t m, unsigned int s)
{
	int64_t p = (int64_t)a * m; /* Q46 */

	return q31_sat((p + (1LL << (14 - s))) >> (15 - s));
}

q31_t q31_from_q15(q15_t a)
{
	return (q31_t)a * 65536;
}

q15_t q15_from_q31(q31_t a)
{
	return q15_sat((int32_t)(((int64_t)a + (1 << 15)) >> 16));
}

q31_t q31_clamp(q31_t x, q31_t lo, q31_t hi)
{
	return x < lo ? lo : x > hi ? hi : x;
}

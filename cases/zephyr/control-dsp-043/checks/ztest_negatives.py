"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "q15_integrator",
        "description": "keeps the integrator in Q15: small errors stop moving it (steady-state error ~10 mA)",
        "mutation": lambda code: code.replace(
            "\tinteg = q31_add(integ, q31_mul_q15(err31, KI_TS));\n",
            "\tinteg = q31_from_q15(q15_add(q15_from_q31(integ), q15_mul(err, KI_TS)));\n",
        ),
    },
    {
        "name": "error_wraps",
        "description": "computes the error with a plain int16 subtraction, which wraps on a full reversal",
        "mutation": lambda code: code.replace(
            "\tq15_t err = q15_sub(target_q15, meas); /* saturates beyond full scale */\n",
            "\tq15_t err = (q15_t)(target_q15 - meas);\n",
        ),
    },
    {
        "name": "limit_at_full_scale",
        "description": "clamps the output at Q15 full scale (24 V) instead of the bridge's 22 V headroom limit",
        "mutation": lambda code: code.replace(
            "\tconst q31_t lim = q31_from_q15(PS_V_LIMIT_Q15);\n", "\tconst q31_t lim = Q31_MAX;\n"
        ),
    },
    {
        "name": "integrator_only_clamped_to_rail",
        "description": "bounds the integrator to the output limit only, so it still winds up to the rail",
        "mutation": lambda code: code.replace(
            "\tif (p < lim && p > -lim) {\n"
            "\t\tinteg = q31_clamp(integ, q31_sub(-lim, p), q31_sub(lim, p));\n\t}\n",
            "",
        ),
    },
    {
        "name": "kp_cast_wraps",
        "description": "stores Kp' = 1.25 directly in a q15_t, which wraps to a negative gain",
        "mutation": lambda code: code.replace(
            "#define KP_MANT  Q15(0.625) /* Kp' = 1.25 = 0.625 * 2^1 */",
            "#define KP_MANT  ((q15_t)(int32_t)(1.25 * 32768))",
        ).replace("#define KP_SHIFT 1", "#define KP_SHIFT 0"),
    },
    {
        "name": "target_scaled_by_voltage_full_scale",
        "description": "converts the mA target with the voltage full scale",
        "mutation": lambda code: code.replace("\t\t    PS_CURRENT_FS_MA;\n", "\t\t    PS_VOLTAGE_FS_MV;\n"),
    },
    {
        "name": "target_not_clamped",
        "description": "does not clamp targets beyond 9 A (12 A wraps in Q15)",
        "mutation": lambda code: code.replace(
            "\tif (ma > CTRL_TARGET_MAX_MA) {", "\tif (0) {"
        ).replace("\t} else if (ma < -CTRL_TARGET_MAX_MA) {", "\t} else if (0) {"),
    },
]

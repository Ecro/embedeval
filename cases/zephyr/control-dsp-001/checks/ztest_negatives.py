"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and make the hidden tests fail;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "no_anti_windup",
        "description": "integrates every sample and only clamps the output",
        "mutation": lambda code: code.replace(
            "\tif ((unclamped > pid.out_max && error > 0.0f) ||\n"
            "\t    (unclamped < pid.out_min && error < 0.0f)) {",
            "\tif (0) {",
        ),
    },
    {
        "name": "derivative_on_error",
        "description": "textbook D on the error: a setpoint step kicks the output",
        "mutation": lambda code: code.replace(
            "d_term = -pid.kd * (measurement - pid.prev_meas) / pid.dt;",
            "d_term = pid.kd * (error - pid.prev_meas) / pid.dt;",
        ).replace(
            "\tpid.prev_meas = measurement;\n\tpid.has_prev = true;",
            "\tpid.prev_meas = error;\n\tpid.has_prev = true;",
        ),
    },
    {
        "name": "ki_per_sample",
        "description": "integral grows by Ki*e per sample instead of Ki*e*dt",
        "mutation": lambda code: code.replace(
            "pid.integral + pid.ki * error * pid.dt;",
            "pid.integral + pid.ki * error;",
        ),
    },
    {
        "name": "reset_keeps_derivative_history",
        "description": "pid_reset() zeroes the integral but keeps using the old previous measurement",
        "mutation": lambda code: code.replace(
            "\tpid.prev_meas = 0.0f;\n\tpid.has_prev = false;\n", "\tpid.prev_meas = 0.0f;\n"
        ),
    },
    {
        "name": "first_derivative_from_zero",
        "description": "previous measurement starts at 0, so the first update after a reset kicks",
        "mutation": lambda code: code.replace("\tif (pid.has_prev) {\n", "\tif (1) {\n"),
    },
    {
        "name": "integral_kept_non_negative",
        "description": "low-side anti-windup written as 'never let the integral go negative' (assumes a unipolar output)",
        "mutation": lambda code: code.replace(
            "\tif ((unclamped > pid.out_max && error > 0.0f) ||\n"
            "\t    (unclamped < pid.out_min && error < 0.0f)) {",
            "\tif ((unclamped > pid.out_max && error > 0.0f) || new_integral < 0.0f) {",
        ),
    },
]

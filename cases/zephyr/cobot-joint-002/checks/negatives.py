"""Seeded bugs for cobot-joint-002 checks (reference: reference/main.c).

Control-law bugs are caught at L2 by the closed-loop harness
(harness/test_joint_ctrl.c), not by these static checks. Runtime mutants
verified to fail L2 when the case was authored (2026-12-06):
  - unbounded integrator (no anti-windup) -> no_windup_overshoot_after_block
  - velocity reference not limited        -> velocity_limited_move
  - no non-finite input handling          -> nonfinite_input_zero_torque
An integrator merely clamped to torque_limit passes: it is a valid, if
basic, anti-windup scheme.
"""

_UPDATE_SIG = "float joint_ctrl_update(struct joint_ctrl *c, float pos_ref, float pos_meas,\n\t\t\tfloat vel_meas)\n{\n"

NEGATIVES = [
    {
        "name": "header_not_included",
        "description": "Module re-declares the structs instead of using the harness header",
        "mutation": lambda code: code.replace(
            '#include "joint_ctrl.h"', '#include "ctrl.h"'
        ),
        "must_fail": ["joint_ctrl_header_included"],
    },
    {
        "name": "reset_missing",
        "description": "joint_ctrl_reset() not provided",
        "mutation": lambda code: code.replace(
            "void joint_ctrl_reset(", "void joint_ctrl_clear("
        ),
        "must_fail": ["all_api_functions_defined"],
    },
    {
        "name": "defines_main",
        "description": "Module adds its own main(), colliding with the harness",
        "mutation": lambda code: code + "\nint main(void)\n{\n\treturn 0;\n}\n",
        "must_fail": ["no_main_defined"],
    },
    {
        "name": "heap_allocated_state",
        "description": "Controller state allocated from the heap",
        "mutation": lambda code: code.replace(
            "\tc->cfg = *cfg;\n",
            "\tc->cfg = *cfg;\n\t(void)k_malloc(64);\n",
            1,
        ),
        "must_fail": ["no_dynamic_allocation"],
    },
    {
        "name": "sleep_in_update",
        "description": "Update waits one tick instead of being called periodically",
        "mutation": lambda code: code.replace(
            _UPDATE_SIG, _UPDATE_SIG + "\tk_usleep(1000);\n", 1
        ),
        "must_fail": ["update_never_blocks"],
    },
    {
        "name": "log_every_period",
        "description": "Torque command logged on every 1 ms update",
        "mutation": lambda code: code.replace(
            _UPDATE_SIG, _UPDATE_SIG + '\tprintk("update\\n");\n', 1
        ),
        "must_fail": ["no_logging_in_update"],
    },
    {
        "name": "prints_sentinel",
        "description": "Module prints the harness success marker itself",
        "mutation": lambda code: code.replace(
            "\tc->integ = 0.0f;\n}\n\nvoid joint_ctrl_reset",
            '\tc->integ = 0.0f;\n\tprintk("COBOT_HARNESS_OK\\n");\n}\n\nvoid joint_ctrl_reset',
            1,
        ),
        "must_fail": ["no_harness_sentinel"],
    },
]

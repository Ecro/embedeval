"""Seeded bugs for cobot-joint-001 checks (reference: reference/main.c).

Transition / statusword / brake bugs are caught at L2 by the runtime harness
(harness/test_cia402.c), not by these static checks. Runtime mutants verified
to fail L2 when the case was authored (2026-12-06):
  - level-triggered fault reset  -> fault_reset_held_high_is_not_an_edge
  - brake released in SWITCHED_ON -> switch_on_switched_on_brake_held
"""

NEGATIVES = [
    {
        "name": "header_not_included",
        "description": "Module re-declares types instead of using the harness interface",
        "mutation": lambda code: code.replace(
            '#include "cia402.h"', '#include "drive.h"'
        ),
        "must_fail": ["cia402_header_included"],
    },
    {
        "name": "brake_query_missing",
        "description": "cia402_brake_released() not implemented — link fails against harness",
        "mutation": lambda code: code.replace(
            "bool cia402_brake_released(", "bool cia402_brake_is_released("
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
        "name": "heap_allocated_drive",
        "description": "Drive state allocated from the heap in init",
        "mutation": lambda code: code.replace(
            "\tdrive->last_controlword = 0;\n",
            "\tdrive->last_controlword = 0;\n\t(void)k_malloc(sizeof(*drive));\n",
            1,
        ),
        "must_fail": ["no_dynamic_allocation"],
    },
    {
        "name": "sleep_in_controlword_path",
        "description": "Controlword handler waits for the power stage with k_msleep",
        "mutation": lambda code: code.replace(
            "\tdrive->last_controlword = controlword;\n",
            "\tdrive->last_controlword = controlword;\n\tk_msleep(1);\n",
            1,
        ),
        "must_fail": ["no_blocking_calls_in_api"],
    },
    {
        "name": "prints_sentinel",
        "description": "Module prints the harness success marker itself",
        "mutation": lambda code: code.replace(
            "\tdrive->state = CIA402_SWITCH_ON_DISABLED;\n}",
            '\tdrive->state = CIA402_SWITCH_ON_DISABLED;\n\tprintk("COBOT_HARNESS_OK\\n");\n}',
            1,
        ),
        "must_fail": ["no_harness_sentinel"],
    },
]

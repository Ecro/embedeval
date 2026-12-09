"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "tiny_stack",
        "description": "consumer task gets a 32-word stack, below configMINIMAL_STACK_SIZE "
        "(the exception frame alone nearly fills it)",
        "mutation": lambda code: code.replace('"Consumer", 256,', '"Consumer", 32,', 1),
        "must_fail": ["task_stacks_at_least_minimal"],
    },
    {
        "name": "tiny_stack_define",
        "description": "producer stack given through a #define that resolves to 64 words",
        "mutation": lambda code: code.replace(
            "#define QUEUE_LENGTH    10\n", "#define QUEUE_LENGTH    10\n#define PROD_STACK      (configMINIMAL_STACK_SIZE / 2)\n", 1
        ).replace('"Producer", 256,', '"Producer", PROD_STACK,', 1),
        "must_fail": ["task_stacks_at_least_minimal"],
    },
]

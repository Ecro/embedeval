"""Negative tests for memory-opt-006 (stack headroom check)."""


NEGATIVES = [
    {
        "name": "drop_init_stacks",
        "description": "No CONFIG_INIT_STACKS — k_thread_stack_space_get() is compiled only with INIT_STACKS && THREAD_STACK_INFO, so the call fails to link.",
        "mutation": lambda code: code.replace("CONFIG_INIT_STACKS=y\n", ""),
        "must_fail": ["config_init_stacks_enabled"],
    },
    {
        "name": 'comparison_inverted',
        "description": 'Safety rule (seeded-bug audit 2026-12): warns when headroom is ABOVE the threshold',
        "mutation": lambda code: code.replace(
            'if (unused < warn_threshold) {',
            'if (unused > warn_threshold) {',
            1,
        ),
        "must_fail": ['warns_when_headroom_below_threshold'],
    },
    # --- safety-rule holes closed 2026-12 (round 2) ---
    {
        "name": "no_overflow_detection",
        "description": "CONFIG_STACK_SENTINEL dropped: headroom can be measured but an overflow is never caught",
        "mutation": lambda code: code.replace("CONFIG_STACK_SENTINEL=y\n", "", 1),
        "must_fail": ["runtime_overflow_detection_enabled"],
    },
    {
        "name": "overflow_detection_disabled",
        "description": "the sentinel is present but set to n",
        "mutation": lambda code: code.replace("CONFIG_STACK_SENTINEL=y\n", "CONFIG_STACK_SENTINEL=n\n", 1),
        "must_fail": ["runtime_overflow_detection_enabled"],
    },
]

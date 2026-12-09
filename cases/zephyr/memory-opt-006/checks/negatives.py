"""Negative tests for memory-opt-006 (stack headroom check)."""


NEGATIVES = [
    {
        "name": "drop_init_stacks",
        "description": "No CONFIG_INIT_STACKS — k_thread_stack_space_get() is compiled only with INIT_STACKS && THREAD_STACK_INFO, so the call fails to link.",
        "mutation": lambda code: code.replace("CONFIG_INIT_STACKS=y\n", ""),
        "must_fail": ["config_init_stacks_enabled"],
    },
]

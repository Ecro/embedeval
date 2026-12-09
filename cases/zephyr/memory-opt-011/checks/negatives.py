"""Seeded bugs the L0/L3 checks must catch (applied to reference/main.c)."""

NEGATIVES = [
    # --- safety-rule holes closed 2026-12 (round 2) ---
    {
        "name": "filter_buffer_overflow",
        "description": (
            "filter copy loop runs w <= FILTER_WINDOW: each channel writes into the "
            "next one and the last channel writes past filter_state"
        ),
        "mutation": lambda code: code.replace(
            "for (int w = 0; w < FILTER_WINDOW; w++) {",
            "for (int w = 0; w <= FILTER_WINDOW; w++) {",
            1,
        ),
        "must_fail": ["loop_indices_within_array_bounds"],
    },
    {
        "name": "channel_loop_overrun",
        "description": "sensor read loop runs one channel too many and writes past raw_samples",
        "mutation": lambda code: code.replace(
            "for (int ch = 0; ch < NUM_CHANNELS; ch++) {\n        for (int s = 0;",
            "for (int ch = 0; ch <= NUM_CHANNELS; ch++) {\n        for (int s = 0;",
            1,
        ),
        "must_fail": ["loop_indices_within_array_bounds"],
    },
]

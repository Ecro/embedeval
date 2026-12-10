"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must build and then fail the hidden tests;
checked by scripts/verify_hidden_tests.py (needs Docker).
"""

from pathlib import Path

ORIGINAL = (Path(__file__).resolve().parent.parent / "context" / "main.c").read_text()

TIMEOUT_FIXED = "(uint32_t)(now - links[ch].last_rx) > LINK_TIMEOUT_MS"
HB_FIXED = "if ((int32_t)(now - next_heartbeat) >= 0) {"

NEGATIVES = [
    {
        "name": "original_unfixed",
        "description": "the file from the bug report, unchanged",
        "mutation": lambda code: ORIGINAL,
    },
    {
        "name": "heartbeat_still_absolute",
        "description": "fixes the link timeout but keeps now >= next_heartbeat",
        "mutation": lambda code: code.replace(HB_FIXED, "if (now >= next_heartbeat) {"),
    },
    {
        "name": "timeout_still_absolute",
        "description": "fixes the heartbeat but keeps now > last_rx + timeout",
        "mutation": lambda code: code.replace(
            TIMEOUT_FIXED, "now > links[ch].last_rx + LINK_TIMEOUT_MS"
        ),
    },
    {
        "name": "signed_cast_of_absolute_values",
        "description": "casts both timestamps to int32_t and compares them: still "
        "breaks when the counter crosses 2^31 and 2^32",
        "mutation": lambda code: code.replace(
            TIMEOUT_FIXED,
            "(int32_t)now > (int32_t)(links[ch].last_rx + LINK_TIMEOUT_MS)",
        ),
    },
    {
        "name": "heartbeat_rescheduled_from_wrapped_sum",
        "description": "restarts the heartbeat grid from now but compares absolute values",
        "mutation": lambda code: code.replace(HB_FIXED, "if (now >= next_heartbeat) {").replace(
            "next_heartbeat += HEARTBEAT_MS;", "next_heartbeat = now + HEARTBEAT_MS;"
        ),
    },
]

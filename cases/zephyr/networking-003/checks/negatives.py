"""Negative tests for the TCP client with connection retry.

Reference: cases/zephyr/networking-003/reference/main.c
Checks:    cases/zephyr/networking-003/checks/behavior.py

Mutation strategy
-----------------
* no_econnrefused_check : replaces the ``errno == ECONNREFUSED`` test with a
  bare errno print, so a refused connection is no longer distinguished.
  The check econnrefused_checked must fail.
"""

NEGATIVES = [
    {
        "name": "no_econnrefused_check",
        "description": (
            "errno is printed but never compared against ECONNREFUSED — "
            "the prompt asks the retry loop to check for a refused connection"
        ),
        "mutation": lambda code: code.replace(
            "if (errno == ECONNREFUSED) {", "if (errno != 0) {"
        ),
        "must_fail": ["econnrefused_checked"],
    },
]

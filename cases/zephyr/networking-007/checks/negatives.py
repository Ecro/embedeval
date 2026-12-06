"""Negative tests for networking-007: DNS resolution with a finite timeout.

Reference: cases/zephyr/networking-007/reference/main.c
Checks:    cases/zephyr/networking-007/checks/static.py

Mutation strategy
-----------------
* nonexistent_context_api : swaps dns_resolve_get_default() for the
  dns_get_default_context() the prompt once named. That function does not
  exist in Zephyr; uses_default_context must fail.
* context_api_only_in_comment : the accessor appears only in a comment.
"""

NEGATIVES = [
    {
        "name": "nonexistent_context_api",
        "description": "Uses dns_get_default_context(), which Zephyr does not provide",
        "mutation": lambda code: code.replace(
            "dns_resolve_get_default()", "dns_get_default_context()"
        ),
        "must_fail": ["uses_default_context"],
    },
    {
        "name": "context_api_only_in_comment",
        "description": "Default-context accessor named only in a comment",
        "mutation": lambda code: code.replace(
            "dns_resolve_get_default()", "NULL /* dns_resolve_get_default() */"
        ),
        "must_fail": ["uses_default_context"],
    },
]

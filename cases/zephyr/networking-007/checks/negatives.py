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
    {
        "name": "resolve_timeout_forever",
        "description": "dns_resolve_name() given SYS_FOREVER_MS instead of the finite timeout",
        "mutation": lambda code: code.replace(
            "&dns_id, dns_result_cb, NULL,\n\t\t\t       DNS_TIMEOUT);",
            "&dns_id, dns_result_cb, NULL,\n\t\t\t       SYS_FOREVER_MS);",
            1,
        ),
        "must_fail": ["resolve_timeout_arg_finite"],
    },
    {
        "name": "resolve_result_unchecked",
        "description": "dns_resolve_name() result ignored; main goes on to wait",
        "mutation": lambda code: code.replace(
            "if (ret < 0) {\n\t\tprintk(\"DNS resolve_name failed: %d\\n\", ret);\n\t\treturn ret;\n\t}",
            "",
            1,
        ),
        "must_fail": ["resolve_result_checked_and_returns"],
    },
    {
        "name": "main_does_not_wait",
        "description": "main returns right after submitting the query",
        "mutation": lambda code: code.replace(
            "ret = k_sem_take(&dns_sem, K_MSEC(DNS_TIMEOUT + 500));\n\tif (ret < 0) {\n"
            "\t\tprintk(\"DNS timed out waiting for result\\n\");\n\t\treturn ret;\n\t}\n",
            "",
            1,
        ),
        "must_fail": ["waits_for_resolution"],
    },
    {
        "name": "alldone_never_signals",
        "description": "DNS_EAI_ALLDONE branch returns without giving the semaphore main waits on",
        "mutation": lambda code: code.replace(
            "printk(\"DNS: query complete\\n\");\n\t\tk_sem_give(&dns_sem);",
            "printk(\"DNS: query complete\\n\");",
            1,
        ),
        "must_fail": ["alldone_signals_completion"],
    },
    {
        "name": "address_on_status_zero",
        "description": "Prints the address only when status == 0, which Zephyr never delivers",
        "mutation": lambda code: code.replace(
            "if (status == DNS_EAI_INPROGRESS) {", "if (status == 0) {", 1
        ),
        "must_fail": ["inprogress_carries_address"],
    },
    {
        "name": "nodata_not_handled",
        "description": "Handles the NONAME status 4.1 never produces instead of DNS_EAI_NODATA",
        "mutation": lambda code: code.replace(
            "if (status == DNS_EAI_NODATA) {", "if (status == DNS_EAI_NONAME) {", 1
        ),
        "must_fail": ["nxdomain_handled"],
    },
]

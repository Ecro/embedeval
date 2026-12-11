"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

* zero_timeout_two_spaces : ``#define CONFIRM_TIMEOUT_MS  0`` — the old text
  match only rejected exactly one space before the 0.
* confirm_before_self_test : the image is confirmed before self_test() runs;
  the old offset check was satisfied by the self_test() definition above main.
"""

_CONFIRM = (
    "\t\tret = boot_write_img_confirmed();\n"
    "\t\tif (ret < 0) {\n"
    "\t\t\tprintk(\"boot_write_img_confirmed failed (%d) — resetting\\n\", ret);\n"
    "\t\t\tsys_reboot(SYS_REBOOT_COLD);\n"
    "\t\t\t/* unreachable */\n"
    "\t\t}\n\n"
)
_SELF_TEST = "\t\tret = self_test();\n"


def _confirm_first(code: str) -> str:
    return code.replace(_CONFIRM, "").replace(_SELF_TEST, _CONFIRM + _SELF_TEST)


_RETRY_LOOP = (
    "\t\twhile (true) {\n"
    "\t\t\tret = self_test();\n"
    "\t\t\tif (k_uptime_get() > deadline) {\n"
    "\t\t\t\tbreak;\n"
    "\t\t\t}\n"
    "\t\t\tif (ret == 0) {\n"
    "\t\t\t\tbreak;\n"
    "\t\t\t}\n"
    "\t\t\tk_msleep(10);\n"
    "\t\t}\n"
)


def _retry_loop_timeout_logged(code: str) -> str:
    """Retry loop breaks on the deadline; the check after it only logs."""
    return code.replace(_SELF_TEST, _RETRY_LOOP, 1).replace(
        '\t\t\tprintk("Rollback timeout — resetting\\n");\n'
        "\t\t\tsys_reboot(SYS_REBOOT_COLD);",
        '\t\t\tprintk("Rollback timeout — resetting\\n");',
        1,
    )


NEGATIVES = [
    {
        "name": "zero_timeout_two_spaces",
        "description": "confirm timeout defined as 0 ms (fires immediately)",
        "mutation": lambda code: code.replace(
            "#define CONFIRM_TIMEOUT_MS  60000", "#define CONFIRM_TIMEOUT_MS  0"
        ),
        "must_fail": ["reasonable_timeout_value"],
    },
    {
        "name": "confirm_before_self_test",
        "description": "boot_write_img_confirmed() runs before self_test()",
        "mutation": _confirm_first,
        "must_fail": ["self_test_before_confirm"],
    },
    # 2026-12 safety-rule hardening: one seeded violation per closed hole.
    {
        "name": "deadline_after_self_test",
        "description": 'deadline recorded after self-test (self-test time not counted)',
        "mutation": lambda code: code.replace('\t\tint64_t deadline = k_uptime_get() + CONFIRM_TIMEOUT_MS;\n\n', '', 1).replace('\t\tif (k_uptime_get() > deadline) {', '\t\tint64_t deadline = k_uptime_get() + CONFIRM_TIMEOUT_MS;\n\n\t\tif (k_uptime_get() > deadline) {', 1),
        "must_fail": ["deadline_started_before_self_test"],
    },
    {
        "name": "timeout_log_only",
        "description": 'timeout only logged; confirms anyway',
        "mutation": lambda code: code.replace('\t\t\tprintk("Rollback timeout — resetting\\n");\n\t\t\tsys_reboot(SYS_REBOOT_COLD);', '\t\t\tprintk("Rollback timeout — resetting\\n");', 1),
        "must_fail": ["timeout_branch_reboots"],
    },
    {
        "name": "self_test_fail_no_reset",
        "description": 'self-test failure logged, image confirmed anyway',
        "mutation": lambda code: code.replace('\t\t\tprintk("Self-test FAILED (%d) — resetting for rollback\\n", ret);\n\t\t\tsys_reboot(SYS_REBOOT_COLD);', '\t\t\tprintk("Self-test FAILED (%d) — resetting for rollback\\n", ret);', 1),
        "must_fail": ["self_test_result_gates_confirm"],
    },
    {
        "name": "no_timeout_check",
        "description": 'deadline never checked',
        "mutation": lambda code: code.replace('\t\tif (k_uptime_get() > deadline) {\n\t\t\tprintk("Rollback timeout — resetting\\n");\n\t\t\tsys_reboot(SYS_REBOOT_COLD);\n\t\t\t/* unreachable */\n\t\t}\n', '\t\t(void)deadline;\n', 1),
        "must_fail": ["confirm_timeout_enforced"],
    },
    {
        "name": "confirm_fail_no_reset",
        "description": 'confirm failure only logged',
        "mutation": lambda code: code.replace('\t\t\tprintk("boot_write_img_confirmed failed (%d) — resetting\\n", ret);\n\t\t\tsys_reboot(SYS_REBOOT_COLD);', '\t\t\tprintk("boot_write_img_confirmed failed (%d) — resetting\\n", ret);', 1),
        "must_fail": ["confirm_failure_reboots"],
    },
    {
        "name": "inverted_confirmed",
        "description": 'condition inverted',
        "mutation": lambda code: code.replace('if (!boot_is_img_confirmed()) {', 'if (boot_is_img_confirmed()) {', 1),
        "must_fail": ["confirm_only_when_unconfirmed"],
    },
    {
        "name": "deadline_before_detection",
        "description": "deadline recorded unconditionally before boot_is_img_confirmed()",
        "mutation": lambda code: code.replace(
            "\t\tint64_t deadline = k_uptime_get() + CONFIRM_TIMEOUT_MS;\n\n", "", 1
        ).replace(
            "\tif (!boot_is_img_confirmed()) {",
            "\tint64_t deadline = k_uptime_get() + CONFIRM_TIMEOUT_MS;\n\n\tif (!boot_is_img_confirmed()) {",
            1,
        ),
        "must_fail": ["timer_started_after_detection"],
    },
    {
        "name": "retry_loop_timeout_break_no_reset",
        "description": (
            "self-test retry loop breaks out on the deadline (a late pass leaves "
            "ret == 0) and the check after the loop only logs, so it confirms late"
        ),
        "mutation": _retry_loop_timeout_logged,
        "must_fail": ["timeout_branch_reboots"],
    },
]

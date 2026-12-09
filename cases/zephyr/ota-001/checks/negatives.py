"""Negative tests for OTA image confirmation.

Reference: cases/ota-001/reference/main.c
Checks:    cases/ota-001/checks/behavior.py

The reference:
  - calls boot_is_img_confirmed() first, then self_test(), then
    boot_write_img_confirmed() — all inside a conditional block
  - check_before_confirm requires boot_is_img_confirmed pos < boot_write_img_confirmed pos
  - self_test_before_confirm requires self_test() pos < boot_write_img_confirmed pos

Mutation strategy
-----------------
* confirm_without_check : removes boot_is_img_confirmed() call entirely.
  The check check_before_confirm will fail (check_pos == -1).

* confirm_without_self_test : removes the self_test() call and its conditional.
  The check self_test_before_confirm will fail (self_test_pos == -1).
"""


def _remove_lines(code: str, pattern: str) -> str:
    return "\n".join(line for line in code.splitlines() if pattern not in line)


NEGATIVES = [
    {
        "name": "confirm_without_check",
        "description": (
            "boot_is_img_confirmed() removed — image is confirmed on every boot "
            "without checking whether it is already confirmed; swap state corruption risk"
        ),
        "mutation": lambda code: _remove_lines(code, "boot_is_img_confirmed"),
        "must_fail": ["check_before_confirm"],
    },
    {
        "name": "confirm_without_self_test",
        "description": (
            "self_test() call removed — image is confirmed without running "
            "any validation; a faulty firmware update will be permanently committed"
        ),
        "mutation": lambda code: _remove_lines(
            _remove_lines(code, "self_test"), "Self-test"
        ),
        "must_fail": ["self_test_before_confirm"],
    },
    {
        "name": "self_test_failure_only_logged",
        "description": "self-test failure is printed but the image is confirmed anyway",
        "mutation": lambda code: code.replace(
            'printk("Self-test FAILED (%d) \u2014 will rollback\\n", ret);\n\t\t\treturn ret;',
            'printk("Self-test FAILED (%d) \u2014 will rollback\\n", ret);',
            1,
        ),
        "must_fail": ["self_test_failure_returns"],
    },
    {
        "name": "self_test_failure_keeps_running",
        "description": "self-test failure skips confirmation but falls through into normal operation",
        "mutation": lambda code: code.replace(
            '\t\tif (ret != 0) {\n\t\t\tprintk("Self-test FAILED (%d) \u2014 will rollback\\n", ret);\n'
            '\t\t\treturn ret;\n\t\t}\n\n\t\tret = boot_write_img_confirmed();\n\t\tif (ret < 0) {\n'
            '\t\t\tprintk("Image confirm failed: %d\\n", ret);\n\t\t\treturn ret;\n\t\t}\n'
            '\t\tprintk("Image confirmed successfully\\n");',
            '\t\tif (ret != 0) {\n\t\t\tprintk("Self-test FAILED (%d) \u2014 will rollback\\n", ret);\n'
            '\t\t} else {\n\t\t\tret = boot_write_img_confirmed();\n\t\t\tif (ret < 0) {\n'
            '\t\t\t\tprintk("Image confirm failed: %d\\n", ret);\n\t\t\t\treturn ret;\n\t\t\t}\n'
            '\t\t\tprintk("Image confirmed successfully\\n");\n\t\t}',
            1,
        ),
        "must_fail": ["self_test_failure_returns"],
    },
    {
        "name": "confirmed_check_inverted",
        "description": "self-test/confirm runs when the image is ALREADY confirmed",
        "mutation": lambda code: code.replace(
            "if (!boot_is_img_confirmed()) {", "if (boot_is_img_confirmed()) {", 1
        ),
        "must_fail": ["confirm_on_unconfirmed_branch"],
    },
    {
        "name": "confirm_result_ignored",
        "description": "boot_write_img_confirmed() result discarded",
        "mutation": lambda code: code.replace(
            '\t\tret = boot_write_img_confirmed();\n\t\tif (ret < 0) {\n'
            '\t\t\tprintk("Image confirm failed: %d\\n", ret);\n\t\t\treturn ret;\n\t\t}\n',
            "\t\t(void)boot_write_img_confirmed();\n",
            1,
        ),
        "must_fail": ["confirm_result_tested"],
    },
    {
        "name": "confirm_before_check_and_self_test",
        "description": "the image is confirmed at the top of main(), before the confirmed-state check and the self-test",
        "mutation": lambda code: code.replace(
            "\tint ret;\n\n\tif (!boot_is_img_confirmed()) {",
            "\tint ret;\n\n\tret = boot_write_img_confirmed();\n\tif (!boot_is_img_confirmed()) {",
            1,
        ),
        "must_fail": ["check_before_confirm", "self_test_before_confirm"],
    },
]

"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

import re

# The reference's failure branch: if (self_test() != 0) { ...; return 0; }
_FAIL_BRANCH = re.compile(r"\tif \(self_test\(\) != 0\) \{.*?\n\t\}\n", re.DOTALL)


def _short_circuit(code: str, cond: str) -> str:
    """Replace the self-test/confirm tail of main() with one ``if (cond)``."""
    head = code[: code.index("\tif (self_test() != 0) {")]
    return head + (
        f"\tif ({cond}) {{\n\t\tprintk(\"confirmed ok\\n\");\n\t}} else {{\n"
        "\t\tprintk(\"rollback pending\\n\");\n\t}\n\treturn 0;\n}\n"
    )

NEGATIVES = [
    {
        "name": "confirm_unconditional",
        "description": "self_test() runs but its result is ignored; the image is always confirmed",
        "mutation": lambda code: _FAIL_BRANCH.sub("\tself_test();\n", code, count=1),
        "must_fail": ["self_test_failure_branch"],
    },
    {
        "name": "inverted_self_test_branch",
        "description": "the rollback branch runs on success, so a failing image gets confirmed",
        "mutation": lambda code: code.replace("if (self_test() != 0) {", "if (self_test() == 0) {"),
        "must_fail": ["self_test_failure_branch"],
    },
    {
        "name": "failure_branch_falls_through",
        "description": "the failure branch prints but does not return, so confirm still runs",
        "mutation": lambda code: code.replace(
            "\t\tprintk(\"rollback pending\\n\");\n\t\treturn 0;\n",
            "\t\tprintk(\"rollback pending\\n\");\n",
        ),
        "must_fail": ["self_test_failure_branch"],
    },
    {
        "name": "confirm_inside_failure_branch",
        "description": "confirm is called inside the self_test failure branch",
        "mutation": lambda code: code.replace(
            "\t\tprintk(\"rollback pending\\n\");\n",
            "\t\tboot_write_img_confirmed();\n\t\tprintk(\"rollback pending\\n\");\n",
        ),
        "must_fail": ["self_test_failure_branch"],
    },
    {
        "name": "confirm_first_in_and",
        "description": (
            "boot_write_img_confirmed() is the left operand of &&, so it runs "
            "before self_test() and on every boot"
        ),
        "mutation": lambda code: _short_circuit(
            code, "boot_write_img_confirmed() == 0 && self_test() == 0"
        ),
        "must_fail": ["self_test_failure_branch"],
    },
    {
        "name": "confirm_after_pass_in_or",
        "description": (
            "self_test() == 0 || boot_write_img_confirmed() == 0 reaches the "
            "confirm only when the self-test failed"
        ),
        "mutation": lambda code: _short_circuit(
            code, "self_test() == 0 || boot_write_img_confirmed() == 0"
        ),
        "must_fail": ["self_test_failure_branch"],
    },
    # 2026-12 safety-rule hardening: one seeded violation per closed hole.
    {
        "name": "already_confirmed_no_return",
        "description": 'falls through to self-test/confirm after printing',
        "mutation": lambda code: code.replace('\t\tprintk("already confirmed\\n");\n\t\treturn 0;', '\t\tprintk("already confirmed\\n");', 1),
        "must_fail": ["confirm_only_when_unconfirmed"],
    },
    {
        "name": "inverted_detection",
        "description": 'condition inverted',
        "mutation": lambda code: code.replace('if (boot_is_img_confirmed()) {', 'if (!boot_is_img_confirmed()) {', 1),
        "must_fail": ["confirm_only_when_unconfirmed"],
    },
    {
        "name": "extra_confirm_before_self_test",
        "description": "the image is also confirmed before self_test() runs, so a failing image is kept",
        "mutation": lambda code: code.replace(
            "\tif (self_test() != 0) {",
            "\t(void)boot_write_img_confirmed();\n\n\tif (self_test() != 0) {",
            1,
        ),
        "must_fail": ["self_test_failure_branch"],
    },
]

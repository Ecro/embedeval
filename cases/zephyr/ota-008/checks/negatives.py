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
]

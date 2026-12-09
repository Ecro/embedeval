"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_DONE_TRUE = (
    "\tret = dfu_target_done(true);\n"
    "\tif (ret < 0) {\n"
    "\t\tprintk(\"dfu_target_done failed: %d\\n\", ret);\n"
    "\t\tdfu_target_done(false);\n"
    "\t\treturn ret;\n"
    "\t}\n\n"
)
_LOOP_START = "\tfor (i = 0; i < NUM_CHUNKS; i++) {\n"

NEGATIVES = [
    {
        "name": "done_true_omitted",
        "description": "only the error-path dfu_target_done(false) remains; the image is never finalised",
        "mutation": lambda code: code.replace(_DONE_TRUE, ""),
        "must_fail": ["done_after_write"],
    },
    {
        "name": "done_true_before_writes",
        "description": "dfu_target_done(true) runs before the write loop",
        "mutation": lambda code: code.replace(_DONE_TRUE, "").replace(
            _LOOP_START, _DONE_TRUE + _LOOP_START
        ),
        "must_fail": ["done_after_write"],
    },
    {
        "name": "init_failure_not_aborted",
        "description": (
            "dfu_target_init() failure returns without dfu_target_done(false); "
            "the prompt requires the abort on any error"
        ),
        "mutation": lambda code: code.replace(
            "\t\tprintk(\"dfu_target_init failed: %d\\n\", ret);\n"
            "\t\tdfu_target_done(false);\n",
            "\t\tprintk(\"dfu_target_init failed: %d\\n\", ret);\n",
        ),
        "must_fail": ["init_failure_aborts"],
    },
    {
        "name": "write_failure_not_aborted",
        "description": "a failed dfu_target_write() returns without dfu_target_done(false)",
        "mutation": lambda code: code.replace(
            "\t\t\tdfu_target_done(false);\n\t\t\treturn ret;", "\t\t\treturn ret;"
        ),
        "must_fail": ["write_failure_aborts"],
    },
    {
        "name": "init_result_unchecked",
        "description": "dfu_target_init() failure ignored; chunks are written to an uninitialised target",
        "mutation": lambda code: code.replace(
            '\tif (ret < 0) {\n\t\tprintk("dfu_target_init failed: %d\\n", ret);\n'
            "\t\tdfu_target_done(false);\n\t\treturn ret;\n\t}\n",
            "",
            1,
        ),
        "must_fail": ["init_result_checked"],
    },
    {
        "name": "done_true_result_unchecked",
        "description": "dfu_target_done(true) failure ignored; the device reboots into an unverified image",
        "mutation": lambda code: code.replace(
            '\tret = dfu_target_done(true);\n\tif (ret < 0) {\n\t\tprintk("dfu_target_done failed: %d\\n", ret);\n'
            "\t\tdfu_target_done(false);\n\t\treturn ret;\n\t}\n",
            "\t(void)dfu_target_done(true);\n",
            1,
        ),
        "must_fail": ["done_true_result_checked"],
    },
    {
        "name": "write_result_unchecked",
        "description": "the dfu_target_write() result is never tested; only done(true) is checked",
        "mutation": lambda code: code.replace(
            "\t\tif (ret < 0) {\n"
            "\t\t\tprintk(\"dfu_target_write failed at chunk %d: %d\\n\", i + 1, ret);\n"
            "\t\t\tdfu_target_done(false);\n"
            "\t\t\treturn ret;\n"
            "\t\t}\n",
            "",
            1,
        ),
        "must_fail": ["write_error_handling"],
    },
]

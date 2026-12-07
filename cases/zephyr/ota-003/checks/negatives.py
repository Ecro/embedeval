"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_DONE_TRUE = (
    "\tret = dfu_target_done(true);\n"
    "\tif (ret < 0) {\n"
    "\t\tprintk(\"dfu_target_done failed: %d\\n\", ret);\n"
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
]

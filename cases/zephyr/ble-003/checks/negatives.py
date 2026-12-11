"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""


def _replace_all(code: str, *pairs: tuple[str, str]) -> str:
    """Apply every (old, new) replacement once, or none if any ``old`` is missing.

    Keeps the mutation a no-op on code that lacks the reference's text, so L4
    does not report a "missed" mutation that never seeded the bug.
    """
    if any(old not in code for old, _new in pairs):
        return code
    for old, new in pairs:
        code = code.replace(old, new, 1)
    return code


NEGATIVES = [
    {
        "name": "bt_enable_unchecked",
        "description": "ignores bt_enable() failure",
        "mutation": lambda code: code.replace("\terr = bt_enable(NULL);\n\tif (err) {\n\t\tprintk(\"Bluetooth init failed: %d\\n\", err);\n\t\treturn err;\n\t}\n", "\tbt_enable(NULL);\n", 1),
        "must_fail": ["bt_enable_error_checked"],
    },
    {
        "name": "notify_unchecked",
        "description": "ignores notify result",
        "mutation": lambda code: code.replace("\t\t\tif (err) {\n\t\t\t\tprintk(\"Notify failed: %d\\n\", err);\n\t\t\t}\n", "", 1),
        "must_fail": ["notify_return_checked"],
    },
    {
        "name": "disconnected_no_clear",
        "description": "leaves a dangling current_conn after unref",
        "mutation": lambda code: code.replace("\tbt_conn_unref(current_conn);\n\tcurrent_conn = NULL;\n", "\tbt_conn_unref(current_conn);\n", 1),
        "must_fail": ["current_conn_cleared_on_disconnect"],
    },
    {
        "name": "unref_moved_out_of_disconnected",
        "description": "disconnected() no longer releases the connection; the only bt_conn_unref() sits in main()",
        "mutation": lambda code: _replace_all(
            code,
            (
                "\tbt_conn_unref(current_conn);\n\tcurrent_conn = NULL;\n",
                "\tcurrent_conn = NULL;\n",
            ),
            ("\n\treturn 0;\n}", "\n\tbt_conn_unref(current_conn);\n\treturn 0;\n}"),
        ),
        "must_fail": ["conn_unref_in_disconnected_cb"],
    },
]

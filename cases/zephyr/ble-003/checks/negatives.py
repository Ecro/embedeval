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


_ENABLE_BLOCK = (
    "\terr = bt_enable(NULL);\n\tif (err) {\n"
    "\t\tprintk(\"Bluetooth init failed: %d\\n\", err);\n\t\treturn err;\n\t}\n"
)
_ADV_BLOCK = (
    "\terr = bt_le_adv_start(BT_LE_ADV_CONN, ad, ARRAY_SIZE(ad), NULL, 0);\n"
    "\tif (err) {\n\t\tprintk(\"Advertising failed: %d\\n\", err);\n"
    "\t\treturn err;\n\t}\n"
)


def _adv_before_enable(code: str) -> str:
    """main() starts advertising before bt_enable(); a restart helper that
    advertises is placed above main() so whole-file order looks harmless."""
    if _ENABLE_BLOCK not in code or _ADV_BLOCK not in code:
        return code
    code = code.replace(_ENABLE_BLOCK, "", 1)
    code = code.replace(_ADV_BLOCK, _ADV_BLOCK + "\n" + _ENABLE_BLOCK, 1)
    return code.replace(
        "int main(void)",
        "static int restart_adv(void)\n{\n\treturn bt_le_adv_start("
        "BT_LE_ADV_CONN, ad, ARRAY_SIZE(ad), NULL, 0);\n}\n\nint main(void)",
        1,
    )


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
    {
        "name": "adv_before_enable_in_main",
        "description": "main() advertises before bt_enable(); helper above main",
        "mutation": _adv_before_enable,
        "must_fail": ["enable_before_advertise"],
    },
    {
        "name": "notify_without_conn_guard",
        "description": "the loop notifies every second whether or not a peer is connected",
        "mutation": lambda code: code.replace("\t\tif (current_conn) {\n", "\t\t{\n", 1),
        "must_fail": ["notify_guarded_by_connection"],
    },
    {
        "name": "notify_helper_called_unguarded",
        "description": "notify moved into a helper that main() calls without a connection test",
        "mutation": lambda code: _replace_all(
            code,
            (
                "\t\tif (current_conn) {\n",
                "\t\tsend_notify();\n\t\tif (current_conn) {\n",
            ),
            (
                "int main(void)",
                "static void send_notify(void)\n{\n\tint err = bt_gatt_notify("
                "current_conn, &sensor_svc.attrs[2], &sensor_value, 1);\n\n"
                "\tif (err) {\n\t\tprintk(\"Notify failed: %d\\n\", err);\n\t}\n}\n\n"
                "int main(void)",
            ),
        ),
        "must_fail": ["notify_guarded_by_connection"],
    },
]

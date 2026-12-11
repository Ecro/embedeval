"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

BTEN = "\terr = bt_enable(NULL);\n\tif (err) {\n\t\tprintk(\"Bluetooth init failed: %d\\n\", err);\n\t\treturn err;\n\t}\n"
AUTHREG = "\terr = bt_conn_auth_cb_register(&auth_callbacks);\n\tif (err) {\n\t\tprintk(\"Failed to register auth callbacks: %d\\n\", err);\n\t\treturn err;\n\t}\n\n"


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
        "mutation": lambda code: code.replace(BTEN, "\tbt_enable(NULL);\n", 1),
        "must_fail": ["bt_enable_error_checked"],
    },
    {
        "name": "auth_reg_unchecked",
        "description": "ignores bt_conn_auth_cb_register() result",
        "mutation": lambda code: code.replace(AUTHREG, "\tbt_conn_auth_cb_register(&auth_callbacks);\n\n", 1),
        "must_fail": ["auth_registration_checked"],
    },
    {
        "name": "set_security_unchecked",
        "description": "ignores bt_conn_set_security() result",
        "mutation": lambda code: code.replace("\tret = bt_conn_set_security(conn, BT_SECURITY_L3);\n\tif (ret) {\n\t\tprintk(\"Failed to set security: %d\\n\", ret);\n\t}\n", "\t(void)ret;\n\tbt_conn_set_security(conn, BT_SECURITY_L3);\n", 1),
        "must_fail": ["set_security_result_checked"],
    },
    {
        "name": "no_passkey_display_cb",
        "description": "passkey_display not assigned (IO capability loses display, no MITM)",
        "mutation": lambda code: code.replace("\t.passkey_display = passkey_display,\n", "", 1),
        "must_fail": ["passkey_display_cb_assigned"],
    },
    {
        "name": "advertise_before_auth_register",
        "description": "auth callbacks registered only after advertising has started",
        "mutation": lambda code: _replace_all(
            code,
            (AUTHREG, ""),
            (
                "\tprintk(\"Advertising with security\\n\");\n",
                AUTHREG + "\tprintk(\"Advertising with security\\n\");\n",
            ),
        ),
        "must_fail": ["auth_cb_before_advertising"],
    },
    {
        "name": "auth_register_before_enable",
        "description": "auth callbacks registered before bt_enable()",
        "mutation": lambda code: _replace_all(
            code, (BTEN, ""), (AUTHREG, AUTHREG + BTEN + "\n")
        ),
        "must_fail": ["enable_before_auth_register"],
    },
]

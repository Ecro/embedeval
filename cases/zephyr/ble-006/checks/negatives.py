"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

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
    """main() starts advertising before bt_enable()."""
    if _ENABLE_BLOCK not in code or _ADV_BLOCK not in code:
        return code
    code = code.replace(_ENABLE_BLOCK, "", 1)
    return code.replace(_ADV_BLOCK, _ADV_BLOCK + "\n" + _ENABLE_BLOCK, 1)


def _pin_len_define_too_short(code: str) -> str:
    """PIN length tested against a #define that is not 4 bytes."""
    old = "if (len != sizeof(uint32_t)) {"
    if old not in code:
        return code
    code = code.replace(old, "if (len < PIN_MIN_LEN) {", 1)
    return code.replace("#define DFU_PIN ", "#define PIN_MIN_LEN 2\n#define DFU_PIN ", 1)


_CTRL_HANDLER = """static ssize_t write_dfu_ctrl(struct bt_conn *conn,
\t\t\t      const struct bt_gatt_attr *attr,
\t\t\t      const void *buf, uint16_t len,
\t\t\t      uint16_t offset, uint8_t flags)
{
\tif (!is_authenticated) {
\t\treturn BT_GATT_ERR(BT_ATT_ERR_AUTHORIZATION);
\t}
\tmemcpy(&firmware_buf[offset], buf, len);
\treturn len;
}

"""


def _unbounded_second_store_handler(code: str) -> str:
    """A third write characteristic also copies into firmware_buf, unbounded."""
    anchor = "BT_GATT_SERVICE_DEFINE(dfu_svc,"
    last = "\t\t\t\tNULL, write_dfu_data, NULL),\n"
    if anchor not in code or last not in code:
        return code
    code = code.replace(anchor, _CTRL_HANDLER + anchor, 1)
    return code.replace(
        last,
        last + "\tBT_GATT_CHARACTERISTIC(&dfu_data_uuid.uuid,\n"
        "\t\t\t\tBT_GATT_CHRC_WRITE,\n\t\t\t\tBT_GATT_PERM_WRITE,\n"
        "\t\t\t\tNULL, write_dfu_ctrl, NULL),\n",
        1,
    )


_AUTH_CHAR = (
    "\tBT_GATT_CHARACTERISTIC(&dfu_auth_uuid.uuid,\n\t\t\t\tBT_GATT_CHRC_WRITE,\n"
    "\t\t\t\tBT_GATT_PERM_WRITE,\n\t\t\t\tNULL, write_auth, NULL),\n"
)
_DATA_CHAR = (
    "\tBT_GATT_CHARACTERISTIC(&dfu_data_uuid.uuid,\n\t\t\t\tBT_GATT_CHRC_WRITE,\n"
    "\t\t\t\tBT_GATT_PERM_WRITE,\n\t\t\t\tNULL, write_dfu_data, NULL),\n"
)


def _data_first_sets_done_flag(code: str) -> str:
    """Data characteristic listed first; its handler sets its own flag true.

    The auth handler must still be the one comparing the PIN, not the first
    handler that sets some flag.
    """
    if _AUTH_CHAR + _DATA_CHAR not in code:
        return code
    code = code.replace(_AUTH_CHAR + _DATA_CHAR, _DATA_CHAR + _AUTH_CHAR, 1)
    code = code.replace(
        "static size_t firmware_len;",
        "static size_t firmware_len;\nstatic bool transfer_done;",
        1,
    )
    return code.replace(
        "\tfirmware_len = offset + len;\n",
        "\tfirmware_len = offset + len;\n"
        "\tif (firmware_len == sizeof(firmware_buf)) {\n"
        "\t\ttransfer_done = true;\n\t}\n",
        1,
    )


def _done_flag_and_no_auth_check(code: str) -> str:
    """As above, and the data handler no longer checks authentication."""
    code = _data_first_sets_done_flag(code)
    return code.replace(
        "\tif (!is_authenticated) {\n"
        "\t\tprintk(\"DFU write rejected: not authenticated\\n\");\n"
        "\t\treturn BT_GATT_ERR(BT_ATT_ERR_AUTHORIZATION);\n\t}\n",
        "",
        1,
    )


def _done_flag_and_wrong_pin_accepted(code: str) -> str:
    """As above, and a wrong PIN returns success."""
    code = _data_first_sets_done_flag(code)
    return code.replace(
        "wrong PIN\\n\");\n\treturn BT_GATT_ERR(BT_ATT_ERR_AUTHORIZATION);",
        "wrong PIN\\n\");\n\treturn len;",
        1,
    )


def _done_flag_and_unbounded(code: str) -> str:
    """As above, and the data handler copies with no bound."""
    code = _data_first_sets_done_flag(code)
    return code.replace(
        "\tif (offset + len > sizeof(firmware_buf)) {\n"
        "\t\treturn BT_GATT_ERR(BT_ATT_ERR_INVALID_OFFSET);\n\t}\n",
        "",
        1,
    )


NEGATIVES = [
    {
        "name": "data_no_auth_check",
        "description": "accepts firmware data from unauthenticated peers",
        "mutation": lambda code: code.replace("\tif (!is_authenticated) {\n\t\tprintk(\"DFU write rejected: not authenticated\\n\");\n\t\treturn BT_GATT_ERR(BT_ATT_ERR_AUTHORIZATION);\n\t}\n", "", 1),
        "must_fail": ["dfu_data_rejected_unless_authenticated"],
    },
    {
        "name": "data_unauth_silent_accept",
        "description": "drops data but reports success to the client",
        "mutation": lambda code: code.replace("printk(\"DFU write rejected: not authenticated\\n\");\n\t\treturn BT_GATT_ERR(BT_ATT_ERR_AUTHORIZATION);", "printk(\"DFU write rejected: not authenticated\\n\");\n\t\treturn len;", 1),
        "must_fail": ["dfu_data_rejected_unless_authenticated"],
    },
    {
        "name": "no_bounds_check",
        "description": "no offset+len bound: overflows firmware_buf",
        "mutation": lambda code: code.replace("\tif (offset + len > sizeof(firmware_buf)) {\n\t\treturn BT_GATT_ERR(BT_ATT_ERR_INVALID_OFFSET);\n\t}\n", "", 1),
        "must_fail": ["dfu_data_write_bounded"],
    },
    {
        "name": "pin_no_len_check",
        "description": "accepts short writes and reads 4 bytes past them",
        "mutation": lambda code: code.replace("if (len != sizeof(uint32_t)) {", "if (len == 0) {", 1),
        "must_fail": ["auth_pin_length_checked"],
    },
    {
        "name": "wrong_pin_accepted",
        "description": "wrong PIN still returns success",
        "mutation": lambda code: code.replace("printk(\"DFU authentication failed: wrong PIN\\n\");\n\treturn BT_GATT_ERR(BT_ATT_ERR_AUTHORIZATION);", "printk(\"DFU authentication failed: wrong PIN\\n\");\n\treturn len;", 1),
        "must_fail": ["wrong_pin_returns_error"],
    },
    {
        "name": "wrong_pin_sets_flag",
        "description": "flag set before comparing PIN",
        "mutation": lambda code: code.replace("\tmemcpy(&pin, buf, sizeof(pin));\n", "\tmemcpy(&pin, buf, sizeof(pin));\n\tis_authenticated = true;\n", 1),
        "must_fail": ["auth_flag_set_only_on_pin_match"],
    },
    {
        "name": "security_l1",
        "description": "requests L1",
        "mutation": lambda code: code.replace("bt_conn_set_security(conn, BT_SECURITY_L2)", "bt_conn_set_security(conn, BT_SECURITY_L1)", 1),
        "must_fail": ["security_level_l2_or_higher"],
    },
    {
        "name": "blank_check_inverted",
        "description": "pass/fail branches swapped",
        "mutation": lambda code: code.replace("if (firmware_buf[0] == 0xFF) {", "if (firmware_buf[0] != 0xFF) {", 1),
        "must_fail": ["blank_image_reported_failed"],
    },
    {
        "name": "pin_wrong_endian",
        "description": "PIN compared with the byte-swapped constant 0xEFBEADDE",
        "mutation": lambda code: code.replace("#define DFU_PIN 0xDEADBEEF", "#define DFU_PIN 0xEFBEADDE", 1),
        "must_fail": ["auth_pin_is_0xdeadbeef"],
    },
    {
        "name": "blank_check_wrong_value",
        "description": "blank-flash guard tests 0x00 instead of 0xFF",
        "mutation": lambda code: code.replace("if (firmware_buf[0] == 0xFF) {", "if (firmware_buf[0] == 0x00) {", 1),
        "must_fail": ["blank_guard_tests_0xff"],
    },
    {
        "name": "adv_before_enable_in_main",
        "description": "main() advertises before bt_enable()",
        "mutation": _adv_before_enable,
        "must_fail": ["bt_enable_before_adv"],
    },
    {
        "name": "pin_len_define_too_short",
        "description": "PIN length compared with a #define of 2, not 4 bytes",
        "mutation": _pin_len_define_too_short,
        "must_fail": ["auth_pin_length_checked"],
    },
    {
        "name": "second_store_handler_unbounded",
        "description": "an extra write handler copies into firmware_buf with no bound",
        "mutation": _unbounded_second_store_handler,
        "must_fail": ["dfu_data_write_bounded"],
    },
    {
        "name": "data_first_done_flag_no_auth_check",
        "description": "data handler (listed first) sets transfer_done; no auth check",
        "mutation": _done_flag_and_no_auth_check,
        "must_fail": ["dfu_data_rejected_unless_authenticated"],
    },
    {
        "name": "data_first_done_flag_wrong_pin_accepted",
        "description": "data handler (listed first) sets a flag; wrong PIN succeeds",
        "mutation": _done_flag_and_wrong_pin_accepted,
        "must_fail": ["wrong_pin_returns_error"],
    },
    {
        "name": "data_first_done_flag_unbounded",
        "description": "data handler (listed first) sets a flag; copy unbounded",
        "mutation": _done_flag_and_unbounded,
        "must_fail": ["dfu_data_write_bounded"],
    },
]

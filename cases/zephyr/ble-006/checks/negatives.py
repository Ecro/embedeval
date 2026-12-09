"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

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
]

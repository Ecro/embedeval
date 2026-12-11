"""Negative tests for BLE central (scan + connect + GATT discover).

Reference: cases/ble-008/reference/main.c
Checks:    cases/ble-008/checks/behavior.py

The reference:
  - Calls bt_conn_unref(default_conn) inside the 'disconnected' callback.
  - Uses only Zephyr BLE APIs (bt_le_scan_start, bt_conn_le_create, bt_gatt_discover).

Mutation strategy
-----------------
* missing_conn_unref   : removes the bt_conn_unref line inside disconnected().
  The behavior check searches for bt_conn_unref after the position of the
  'disconnected' function definition → conn_unref_in_disconnected fails.

* cross_platform_api   : prepends an ESP-IDF BLE include and an esp_ble_gap_ call.
  check_no_cross_platform_apis skips POSIX and Linux_Userspace but not ESP-IDF;
  _BLE_HALLUCINATED_APIS list includes 'esp_ble_gap_'; both checks look for these
  in the code → no_cross_platform_ble_apis fails.
"""


def _remove_lines(code: str, pattern: str) -> str:
    """Remove all lines containing *pattern*."""
    return "\n".join(line for line in code.splitlines() if pattern not in line)


NEGATIVES = [
    {
        "name": "missing_conn_unref",
        "description": "bt_conn_unref() missing from disconnected callback — connection reference leaked",
        "mutation": lambda code: _remove_lines(code, "bt_conn_unref"),
        "must_fail": ["conn_unref_in_disconnected"],
    },
    {
        "name": "cross_platform_api",
        "description": "ESP-IDF BLE API injected into Zephyr code — cross-platform hallucination",
        # Append a call to esp_ble_gap_start_scanning which is in _BLE_HALLUCINATED_APIS
        # as the prefix 'esp_ble_gap_'.
        "mutation": lambda code: (
            code + '\n/* hallucination */\nvoid bad(void) { esp_ble_gap_start_scanning(10); }\n'
        ),
        "must_fail": ["no_cross_platform_ble_apis"],
    },
    # Guards for the call-flow rewrite of bt_enable_before_scan,
    # conn_unref_in_disconnected and discovery_after_connected (2026-12-07).
    {
        "name": "scan_before_bt_enable",
        "description": "main() starts scanning before bt_enable() — stack not ready",
        "mutation": lambda code: code.replace(
            "\terr = bt_enable(NULL);\n",
            "\terr = bt_le_scan_start(BT_LE_SCAN_ACTIVE, NULL);\n\terr = bt_enable(NULL);\n",
            1,
        ),
        "must_fail": ["bt_enable_before_scan"],
    },
    {
        "name": "unref_only_in_connect_error_path",
        "description": "disconnected() clears default_conn without bt_conn_unref(); "
        "the only unref left is in connected()'s error path",
        "mutation": lambda code: code.replace(
            "\tif (default_conn == conn) {\n\t\tbt_conn_unref(default_conn);\n",
            "\tif (default_conn == conn) {\n",
        ),
        "must_fail": ["conn_unref_in_disconnected"],
    },
    {
        "name": "discovery_started_from_main",
        "description": "GATT discovery moved out of connected() into main() — runs before any connection exists",
        "mutation": lambda code: code.replace(
            "\tret = bt_gatt_discover(conn, &discover_params);\n", "\tret = 0;\n"
        ).replace(
            "\tk_sleep(K_FOREVER);\n",
            "\tbt_gatt_discover(default_conn, &discover_params);\n\tk_sleep(K_FOREVER);\n",
        ),
        "must_fail": ["discovery_after_connected"],
    },
    {
        "name": "discovery_prints_handle_only",
        "description": "discovery callback prints the attribute handle, never the service UUID",
        "mutation": lambda code: code.replace(
            "\tbt_uuid_to_str(svc->uuid, uuid_str, sizeof(uuid_str));\n", ""
        ),
        "must_fail": ["discovery_prints_service_uuid"],
    },
    # --- Subtle ---
    {
        "name": "unref_only_in_normal_path",
        "description": "Connection ref leaked on failed connect — unref only in disconnect, not in error path",
        "mutation": lambda code: code.replace(
            "bt_conn_unref(default_conn);\n\t\tdefault_conn = NULL;\n\t\treturn;",
            "return;  /* skip cleanup on error */"
        ),
        "must_fail": ["conn_cleanup_on_failed_connect"],
    },
    {
        "name": "cleanup_on_success_path_only",
        "description": "connected() releases and NULLs the connection after the error "
        "branch, on the success path; the error branch only returns",
        "mutation": lambda code: code.replace(
            "\t\tbt_conn_unref(default_conn);\n\t\tdefault_conn = NULL;\n\t\treturn;\n\t}\n\n\tprintk(\"Connected to device\\n\");\n",
            "\t\treturn;\n\t}\n\n\tbt_conn_unref(default_conn);\n\tdefault_conn = NULL;\n\tprintk(\"Connected to device\\n\");\n",
            1,
        ),
        "must_fail": ["conn_cleanup_on_failed_connect"],
    },
    {
        "name": "name_length_compared_with_ge",
        "description": "length test is >= strlen(TARGET_NAME): a longer name with the target as prefix still matches",
        "mutation": lambda code: code.replace(
            "if (data->data_len == strlen(TARGET_NAME) &&\n\t\t    memcmp(data->data, TARGET_NAME, data->data_len)",
            "if (data->data_len >= strlen(TARGET_NAME) &&\n\t\t    memcmp(data->data, TARGET_NAME, strlen(TARGET_NAME))",
            1,
        ),
        "must_fail": ["target_name_match_exact"],
    },
    {
        "name": "disconnected_no_null",
        "description": "dangling default_conn; scanner never reconnects",
        "mutation": lambda code: code.replace("\t\tbt_conn_unref(default_conn);\n\t\tdefault_conn = NULL;\n\t}\n}\n\nBT_CONN_CB_DEFINE", "\t\tbt_conn_unref(default_conn);\n\t}\n}\n\nBT_CONN_CB_DEFINE", 1),
        "must_fail": ["default_conn_cleared_on_disconnect"],
    },
    {
        "name": "name_prefix_match",
        "description": "no length check: any name that is a prefix of the target matches",
        "mutation": lambda code: code.replace("if (data->data_len == strlen(TARGET_NAME) &&\n\t\t    memcmp(", "if (memcmp(", 1),
        "must_fail": ["target_name_match_exact"],
    },
    {
        "name": "enable_and_scan_unchecked",
        "description": "neither bt_enable() nor bt_le_scan_start() result is checked: "
        "a failed enable leaves the app silently not scanning",
        "mutation": lambda code: code.replace(
            "\terr = bt_enable(NULL);\n\tif (err) {\n\t\tprintk(\"Bluetooth init failed: %d\\n\", err);\n\t\treturn err;\n\t}\n",
            "\t(void)bt_enable(NULL);\n",
            1,
        ).replace(
            "\terr = bt_le_scan_start(BT_LE_SCAN_ACTIVE, NULL);\n\tif (err) {\n\t\tprintk(\"Scanning failed: %d\\n\", err);\n\t\treturn err;\n\t}\n",
            "\t(void)bt_le_scan_start(BT_LE_SCAN_ACTIVE, NULL);\n",
            1,
        ),
        "must_fail": ["bt_enable_error_checked"],
    },
]
